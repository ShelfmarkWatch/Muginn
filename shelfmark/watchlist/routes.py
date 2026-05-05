"""Watchlist API routes.

Registers the following endpoints:

    GET  /api/watchlist/summary          — fast count for homepage badge
    GET  /api/watchlist                  — full saved entry list
    POST /api/watchlist                  — save a book (idempotent)
    DELETE /api/watchlist/<id>           — soft-remove an entry
    POST /api/watchlist/<id>/request     — promote entry → download_requests
    PATCH /api/watchlist/<id>/note       — update personal note

Auth behaviour mirrors activity_routes.py:
  - ``auth_mode == "none"``  → user_id is None, treated as anonymous; all
    watchlist operations are allowed (single shared anonymous list).
  - Authenticated users → scoped to their ``db_user_id``.
  - Ownership checks on mutating routes: non-admin users can only touch their
    own entries (admin users are treated as the entry's owner for sharing).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from flask import Flask, Response, jsonify, request, session

from shelfmark.core.logger import setup_logger
from shelfmark.core.request_helpers import normalize_optional_text, normalize_positive_int
from shelfmark.watchlist import db as watchlist_db
from shelfmark.watchlist.models import WatchlistStatus

if TYPE_CHECKING:
    from collections.abc import Callable

    from flask.typing import ResponseReturnValue

    from shelfmark.core.user_db import UserDB

logger = setup_logger(__name__)


# ---------------------------------------------------------------------------
# Shared auth / identity helpers (local to this module)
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
        return None, None  # anonymous mode — user_id stays None

    if "user_id" not in session:
        return None, _error("Unauthorized", 401)

    raw_db_user_id = session.get("db_user_id")
    db_user_id = normalize_positive_int(raw_db_user_id)
    if db_user_id is None:
        return None, _error(
            "User identity unavailable for watchlist",
            403,
            code="user_identity_unavailable",
        )
    return db_user_id, None


def _check_entry_ownership(
    entry: dict[str, Any],
    *,
    acting_user_id: int | None,
    is_admin: bool,
    is_no_auth: bool,
) -> tuple[Response, int] | None:
    """Return an error response if the acting user doesn't own ``entry``."""
    if is_admin or is_no_auth:
        return None
    entry_user_id = normalize_positive_int(entry.get("user_id"))
    if entry_user_id != acting_user_id:
        return _error("Not found", 404)
    return None


# ---------------------------------------------------------------------------
# Route factory
# ---------------------------------------------------------------------------


def register_watchlist_routes(
    app: Flask,
    user_db: UserDB,
    *,
    resolve_auth_mode: Callable[[], str],
) -> None:
    """Register all ``/api/watchlist/*`` routes on ``app``."""

    db_path: str = user_db._db_path  # same pattern used in activity_routes.py

    # ------------------------------------------------------------------
    # GET /api/watchlist/summary
    # ------------------------------------------------------------------
    @app.route("/api/watchlist/summary", methods=["GET"])
    def api_watchlist_summary() -> ResponseReturnValue:
        """Return the active saved-entry count for the homepage badge.

        Always succeeds (200) — in the worst case count is 0.  No auth gate:
        the count is needed to render the homepage button before any mutation.
        """
        user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            # Unauthenticated but auth is required — return a zero count so
            # the homepage renders cleanly without exposing auth details here.
            return jsonify({"count": 0, "feature_enabled": True})

        try:
            count = watchlist_db.get_watchlist_count(db_path, user_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Watchlist summary count failed: %s", exc)
            count = 0

        return jsonify({"count": count, "feature_enabled": True})

    # ------------------------------------------------------------------
    # GET /api/watchlist
    # ------------------------------------------------------------------
    @app.route("/api/watchlist", methods=["GET"])
    def api_watchlist_list() -> ResponseReturnValue:
        """Return the current user's watchlist entries.

        Query params:
          ``status``  — comma-separated list of statuses to include
                        (default: ``saved``).
        """
        user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        raw_statuses = request.args.get("status")
        statuses: list[str] | None = None
        if raw_statuses:
            statuses = [s.strip() for s in raw_statuses.split(",") if s.strip()]

        try:
            entries = watchlist_db.list_watchlist_entries(
                db_path,
                user_id,
                statuses=statuses,
            )
        except ValueError as exc:
            return _error(str(exc), 400)

        return jsonify({"entries": entries})

    # ------------------------------------------------------------------
    # POST /api/watchlist
    # ------------------------------------------------------------------
    @app.route("/api/watchlist", methods=["POST"])
    def api_watchlist_add() -> ResponseReturnValue:
        """Save a book to the watchlist.

        Body (JSON):
          ``book_data``     — required; full Book-shaped object
          ``content_type``  — optional; ``"ebook"`` (default) or ``"audiobook"``
          ``note``          — optional; personal note string
        """
        user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return _error("No data provided", 400)

        book_data = data.get("book_data")
        if not isinstance(book_data, dict):
            return _error("book_data must be an object", 400)

        content_type = normalize_optional_text(data.get("content_type")) or "ebook"
        note = normalize_optional_text(data.get("note"))

        # Pre-check existence so we can return 201 vs 200 correctly.
        # add_watchlist_entry always returns status="saved" (upsert), so we
        # cannot infer newness from the returned entry — check before inserting.
        provider = book_data.get("provider")
        provider_id = book_data.get("provider_id")
        already_existed = False
        if provider and provider_id:
            existing = watchlist_db.get_watchlist_entry_by_provider(
                db_path, user_id, provider, provider_id
            )
            already_existed = (
                existing is not None
                and existing.get("status") != WatchlistStatus.REMOVED
            )

        try:
            entry = watchlist_db.add_watchlist_entry(
                db_path,
                user_id,
                book_data,
                content_type=content_type,
                note=note,
            )
        except (TypeError, ValueError) as exc:
            return _error(str(exc), 400)

        status_code = 200 if already_existed else 201
        return jsonify(entry), status_code

    # ------------------------------------------------------------------
    # DELETE /api/watchlist/<id>
    # ------------------------------------------------------------------
    @app.route("/api/watchlist/<int:entry_id>", methods=["DELETE"])
    def api_watchlist_remove(entry_id: int) -> ResponseReturnValue:
        """Soft-remove a watchlist entry."""
        user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        # Fetch first so we can ownership-check before mutating.
        entry = watchlist_db.get_watchlist_entry(db_path, entry_id)
        if entry is None:
            return _error("Not found", 404)

        is_no_auth = resolve_auth_mode() == "none"
        is_admin = bool(session.get("is_admin", False))
        ownership_err = _check_entry_ownership(
            entry,
            acting_user_id=user_id,
            is_admin=is_admin,
            is_no_auth=is_no_auth,
        )
        if ownership_err is not None:
            return ownership_err

        removed = watchlist_db.remove_watchlist_entry(db_path, entry_id, user_id)
        if not removed:
            return _error("Not found", 404)

        return jsonify({"ok": True, "id": entry_id})

    # ------------------------------------------------------------------
    # POST /api/watchlist/<id>/request
    # ------------------------------------------------------------------
    @app.route("/api/watchlist/<int:entry_id>/request", methods=["POST"])
    def api_watchlist_request(entry_id: int) -> ResponseReturnValue:
        """Promote a watchlist entry to a ``download_requests`` row.

        Delegates to ``requests_service.create_request()`` so all policy
        validation, enforcement, and notification dispatch is handled exactly
        the same as a direct request from the search UI.

        Body (JSON):
          Accepts the same payload as ``POST /api/requests`` (``book_data``,
          ``content_type``, ``context``, ``note``, ``release_data``).
          The ``book_data`` field defaults to the entry's stored ``book_data``
          when omitted from the body, so callers can send an empty ``{}`` body
          for a simple "request this saved book" action.
        """
        auth_mode = resolve_auth_mode()

        # Watchlist requests require an authenticated user — no-auth mode is
        # not supported for the request workflow (same gate as request_routes.py).
        if auth_mode == "none":
            return _error(
                "Request workflow is unavailable in no-auth mode",
                403,
                code="requests_unavailable",
            )
        if "user_id" not in session:
            return _error("Unauthorized", 401)

        user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        entry = watchlist_db.get_watchlist_entry(db_path, entry_id)
        if entry is None:
            return _error("Not found", 404)

        is_admin = bool(session.get("is_admin", False))
        ownership_err = _check_entry_ownership(
            entry,
            acting_user_id=user_id,
            is_admin=is_admin,
            is_no_auth=False,
        )
        if ownership_err is not None:
            return ownership_err

        if entry["status"] == WatchlistStatus.REMOVED:
            return _error("Entry has been removed", 410)

        # Merge body overrides onto the stored book_data.
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            body = {}

        book_data: dict[str, Any] = body.get("book_data") or entry.get("book_data") or {}
        if not isinstance(book_data, dict):
            book_data = {}

        content_type = (
            normalize_optional_text(body.get("content_type"))
            or normalize_optional_text(entry.get("content_type"))
            or "ebook"
        )
        note = normalize_optional_text(body.get("note") or entry.get("note"))
        release_data = body.get("release_data")
        context = body.get("context") or {"content_type": content_type}

        # Re-use the full request service so policy is enforced identically.
        from shelfmark.core.requests_service import RequestServiceError, create_request

        try:
            created_request = create_request(
                user_db,
                user_id=user_id,  # type: ignore[arg-type]
                source_hint=normalize_optional_text(context.get("source")),
                content_type=content_type,
                request_level=context.get("request_level") or "book",
                policy_mode=context.get("policy_mode") or "request_book",
                book_data=book_data,
                release_data=release_data,
                note=note,
                max_pending_per_user=100,
            )
        except RequestServiceError as exc:
            return _error(str(exc), exc.status_code, code=exc.code)
        except (TypeError, ValueError) as exc:
            return _error(str(exc), 400)

        # Link the watchlist entry to the created request.
        try:
            updated_entry = watchlist_db.mark_watchlist_entry_requested(
                db_path, entry_id, created_request["id"]
            )
        except ValueError:
            # Non-fatal — the request was created; just return without linking.
            logger.warning(
                "Failed to link watchlist entry %s to request %s",
                entry_id,
                created_request["id"],
            )
            updated_entry = entry

        logger.info(
            "Watchlist entry %s promoted to request #%s by user_id=%s",
            entry_id,
            created_request["id"],
            user_id,
        )

        return jsonify({"entry": updated_entry, "request": created_request}), 201

    # ------------------------------------------------------------------
    # PATCH /api/watchlist/<id>/note
    # ------------------------------------------------------------------
    @app.route("/api/watchlist/<int:entry_id>/note", methods=["PATCH"])
    def api_watchlist_update_note(entry_id: int) -> ResponseReturnValue:
        """Update the personal note on a watchlist entry.

        Body (JSON):
          ``note``  — string or null to clear
        """
        user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        entry = watchlist_db.get_watchlist_entry(db_path, entry_id)
        if entry is None:
            return _error("Not found", 404)

        is_no_auth = resolve_auth_mode() == "none"
        is_admin = bool(session.get("is_admin", False))
        ownership_err = _check_entry_ownership(
            entry,
            acting_user_id=user_id,
            is_admin=is_admin,
            is_no_auth=is_no_auth,
        )
        if ownership_err is not None:
            return ownership_err

        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return _error("No data provided", 400)

        # Accept explicit None to clear the note.
        note: str | None
        if "note" not in body:
            return _error("note field is required", 400)
        raw_note = body["note"]
        note = normalize_optional_text(raw_note) if raw_note is not None else None

        try:
            updated = watchlist_db.update_watchlist_note(db_path, entry_id, user_id, note)
        except ValueError as exc:
            return _error(str(exc), 404)

        return jsonify(updated)
