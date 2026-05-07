"""Author Watch API routes.

Registers the following endpoints:

    GET    /api/author-watch              — list watches for the current user
    POST   /api/author-watch              — add a new author watch
    DELETE /api/author-watch/<id>         — remove a watch (hard delete)
    PATCH  /api/author-watch/<id>         — update auto_action or enabled flag
    POST   /api/author-watch/<id>/scan    — trigger an immediate scan for one watch

Auth behaviour mirrors watchlist/routes.py:
  - ``auth_mode == "none"`` → user_id is None, treated as anonymous; all
    operations are allowed (single shared anonymous list).
  - Authenticated users → scoped to their ``db_user_id``.
  - Ownership checks on mutating routes: non-admin users can only touch their
    own watches.

Registration: ``register_author_watch_routes(app, user_db, resolve_auth_mode)``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from flask import Flask, Response, jsonify, request, session

from shelfmark.author_watch import db as watch_db
from shelfmark.core.logger import setup_logger
from shelfmark.core.request_helpers import normalize_optional_text, normalize_positive_int

if TYPE_CHECKING:
    from collections.abc import Callable

    from flask.typing import ResponseReturnValue

    from shelfmark.core.user_db import UserDB

logger = setup_logger(__name__)


# ---------------------------------------------------------------------------
# Shared auth / identity helpers
# ---------------------------------------------------------------------------


def _error(message: str, status_code: int, *, code: str | None = None) -> tuple[Response, int]:
    payload: dict[str, Any] = {"error": message}
    if code is not None:
        payload["code"] = code
    return jsonify(payload), status_code


def _resolve_user_id(
    resolve_auth_mode: Callable[[], str],
) -> tuple[int | None, tuple[Response, int] | None]:
    """Return ``(user_id, None)`` on success or ``(None, error_response)`` on failure.

    In no-auth mode ``user_id`` is ``None`` — callers must handle this as the
    anonymous single-user case, not as an error.
    """
    auth_mode = resolve_auth_mode()
    if auth_mode == "none":
        return None, None

    if "user_id" not in session:
        return None, _error("Unauthorized", 401)

    raw_db_user_id = session.get("db_user_id")
    db_user_id = normalize_positive_int(raw_db_user_id)
    if db_user_id is None:
        return None, _error(
            "User identity unavailable for author watch",
            403,
            code="user_identity_unavailable",
        )
    return db_user_id, None


def _check_watch_ownership(
    watch: dict[str, Any],
    *,
    acting_user_id: int | None,
    is_admin: bool,
    is_no_auth: bool,
) -> tuple[Response, int] | None:
    """Return an error response if the acting user doesn't own ``watch``."""
    if is_admin or is_no_auth:
        return None
    watch_user_id = normalize_positive_int(watch.get("user_id"))
    if watch_user_id != acting_user_id:
        return _error("Not found", 404)
    return None


# ---------------------------------------------------------------------------
# Route factory
# ---------------------------------------------------------------------------


def register_author_watch_routes(
    app: Flask,
    user_db: UserDB,
    *,
    resolve_auth_mode: Callable[[], str],
) -> None:
    """Register all ``/api/author-watch/*`` routes on ``app``."""

    db_path: str = user_db._db_path

    # Unscoped watch lookup — used by mutating routes so admins can reach any watch.
    import sqlite3 as _sqlite3  # noqa: PLC0415

    def _get_watch_unscoped(path: str, wid: int) -> dict | None:
        conn = _sqlite3.connect(path)
        conn.row_factory = _sqlite3.Row
        try:
            row = conn.execute("SELECT * FROM author_watches WHERE id = ?", (wid,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # GET /api/author-watch
    # ------------------------------------------------------------------
    @app.route("/api/author-watch", methods=["GET"])
    def api_author_watch_list() -> ResponseReturnValue:
        """Return the current user's author watches.

        Query params:
          ``enabled_only`` — if ``"true"``, filter to enabled watches only.
        """
        user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        raw_enabled_only = request.args.get("enabled_only", "").strip().lower()
        enabled_only = raw_enabled_only == "true"

        try:
            watches = watch_db.list_author_watches(
                db_path,
                user_id,
                enabled_only=enabled_only,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to list author watches: %s", exc)
            return _error("Failed to retrieve author watches", 500)

        return jsonify({"watches": watches})

    # ------------------------------------------------------------------
    # POST /api/author-watch
    # ------------------------------------------------------------------
    @app.route("/api/author-watch", methods=["POST"])
    def api_author_watch_add() -> ResponseReturnValue:
        """Add a new author watch.

        Body (JSON):
          ``author_name``   — required; the author's display name
          ``auto_action``   — optional; ``"request"`` (default) or ``"watchlist"``
          ``content_type``  — optional; ``"ebook"`` (default) or ``"audiobook"``
        """
        user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return _error("No data provided", 400)

        author_name = normalize_optional_text(data.get("author_name"))
        if not author_name:
            return _error("author_name is required", 400)

        auto_action = normalize_optional_text(data.get("auto_action")) or "request"
        content_type = normalize_optional_text(data.get("content_type")) or "ebook"

        # Idempotency: if an identical watch already exists, return it with 200.
        existing = watch_db.get_author_watch_by_name(db_path, user_id, author_name)
        if existing is not None:
            return jsonify(existing), 200

        try:
            watch = watch_db.add_author_watch(
                db_path,
                user_id,
                author_name,
                auto_action=auto_action,
                content_type=content_type,
            )
        except ValueError as exc:
            return _error(str(exc), 400)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to add author watch: %s", exc)
            return _error("Failed to create author watch", 500)

        return jsonify(watch), 201

    # ------------------------------------------------------------------
    # DELETE /api/author-watch/<id>
    # ------------------------------------------------------------------
    @app.route("/api/author-watch/<int:watch_id>", methods=["DELETE"])
    def api_author_watch_remove(watch_id: int) -> ResponseReturnValue:
        """Hard-delete an author watch (and cascade-delete its seen-book ledger)."""
        user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        watch = _get_watch_unscoped(db_path, watch_id)
        if watch is None:
            return _error("Not found", 404)

        is_no_auth = resolve_auth_mode() == "none"
        is_admin = bool(session.get("is_admin", False))
        ownership_err = _check_watch_ownership(
            watch,
            acting_user_id=user_id,
            is_admin=is_admin,
            is_no_auth=is_no_auth,
        )
        if ownership_err is not None:
            return ownership_err

        # When admin acts on another user's watch, use the watch owner's
        # user_id so the DB WHERE clause matches correctly.
        effective_user_id = watch.get("user_id") if is_admin else user_id
        removed = watch_db.remove_author_watch(db_path, watch_id, effective_user_id)
        if not removed:
            return _error("Not found", 404)

        return jsonify({"ok": True, "id": watch_id})

    # ------------------------------------------------------------------
    # PATCH /api/author-watch/<id>
    # ------------------------------------------------------------------
    @app.route("/api/author-watch/<int:watch_id>", methods=["PATCH"])
    def api_author_watch_update(watch_id: int) -> ResponseReturnValue:
        """Update ``auto_action`` and/or ``enabled`` on an author watch.

        Body (JSON):
          ``auto_action``  — optional; ``"request"`` | ``"watchlist"``
          ``enabled``      — optional; boolean
        """
        user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        watch = _get_watch_unscoped(db_path, watch_id)
        if watch is None:
            return _error("Not found", 404)

        is_no_auth = resolve_auth_mode() == "none"
        is_admin = bool(session.get("is_admin", False))
        ownership_err = _check_watch_ownership(
            watch,
            acting_user_id=user_id,
            is_admin=is_admin,
            is_no_auth=is_no_auth,
        )
        if ownership_err is not None:
            return ownership_err

        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return _error("No data provided", 400)

        auto_action: str | None = normalize_optional_text(body.get("auto_action"))
        raw_enabled = body.get("enabled")
        enabled: bool | None = None
        if raw_enabled is not None:
            enabled = bool(raw_enabled)

        if auto_action is None and enabled is None:
            return _error("At least one of auto_action or enabled must be provided", 400)

        try:
            updated = watch_db.update_author_watch(
                db_path,
                watch_id,
                user_id,
                auto_action=auto_action,
                enabled=enabled,
            )
        except ValueError as exc:
            return _error(str(exc), 400)

        if updated is None:
            return _error("Not found", 404)

        return jsonify(updated)

    # ------------------------------------------------------------------
    # POST /api/author-watch/<id>/scan
    # ------------------------------------------------------------------
    @app.route("/api/author-watch/<int:watch_id>/scan", methods=["POST"])
    def api_author_watch_scan(watch_id: int) -> ResponseReturnValue:
        """Trigger an immediate scan for a single author watch.

        The scan runs asynchronously in the background scanner thread
        (via :func:`~shelfmark.author_watch.scanner.trigger_scan`).
        The response returns immediately with a ``202 Accepted``.
        """
        user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        watch = _get_watch_unscoped(db_path, watch_id)
        if watch is None:
            return _error("Not found", 404)

        is_no_auth = resolve_auth_mode() == "none"
        is_admin = bool(session.get("is_admin", False))
        ownership_err = _check_watch_ownership(
            watch,
            acting_user_id=user_id,
            is_admin=is_admin,
            is_no_auth=is_no_auth,
        )
        if ownership_err is not None:
            return ownership_err

        try:
            from shelfmark.author_watch.scanner import trigger_scan  # noqa: PLC0415

            trigger_scan()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to trigger author watch scan: %s", exc)
            return _error("Scanner unavailable", 503, code="scanner_unavailable")

        return jsonify({"ok": True, "watch_id": watch_id}), 202
