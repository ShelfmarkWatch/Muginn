"""New Releases API routes.

Registers the following endpoints:

    GET  /api/new-releases/summary             — fast status payload for homepage
    GET  /api/new-releases                     — full candidate list
    POST /api/new-releases/<id>/seen           — mark candidate as seen
    POST /api/new-releases/<id>/dismiss        — dismiss candidate
    POST /api/new-releases/<id>/mark-owned     — mark candidate as owned
    POST  /api/new-releases/<id>/ignore-author  — ignore author + dismiss their candidates
    PATCH /api/new-releases/<id>/status         — set candidate to any valid status (undo dismiss)
    POST  /api/new-releases/scan-now            — admin: trigger an immediate scan

Auth behaviour mirrors watchlist/routes.py:
  - ``auth_mode == "none"`` → anonymous / no-auth mode (user_id is None).
  - Authenticated users → identity from session.
  - ``scan-now`` requires admin in authenticated modes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from flask import Flask, Response, jsonify, request, session

from shelfmark.core.config import config as app_config
from shelfmark.core.logger import setup_logger
from shelfmark.core.request_helpers import normalize_positive_int
from shelfmark.new_releases import db as releases_db
from shelfmark.new_releases.models import CandidateStatus, FollowState

if TYPE_CHECKING:
    from collections.abc import Callable

    from flask.typing import ResponseReturnValue

    from shelfmark.core.user_db import UserDB

logger = setup_logger(__name__)

_DEFAULT_MIN_CONFIDENCE = 45


# ---------------------------------------------------------------------------
# Helpers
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

    In no-auth mode ``user_id`` is ``None`` — not an error.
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
            "User identity unavailable",
            403,
            code="user_identity_unavailable",
        )
    return db_user_id, None


def _effective_min_confidence() -> int:
    """Return the configured minimum confidence threshold."""
    try:
        return int(
            app_config.get("NEW_RELEASES_MIN_CONFIDENCE") or _DEFAULT_MIN_CONFIDENCE
        )
    except (TypeError, ValueError):
        return _DEFAULT_MIN_CONFIDENCE


def _is_scanner_enabled() -> bool:
    """Return True when the scanner feature is enabled."""
    raw = app_config.get("NEW_RELEASES_ENABLED")
    if raw is None:
        return True
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() not in ("false", "0", "no", "off")


# ---------------------------------------------------------------------------
# Route factory
# ---------------------------------------------------------------------------


def register_new_releases_routes(
    app: Flask,
    user_db: UserDB,
    *,
    resolve_auth_mode: Callable[[], str],
) -> None:
    """Register all ``/api/new-releases/*`` routes on ``app``."""

    db_path: str = user_db._db_path

    # ------------------------------------------------------------------
    # GET /api/new-releases/summary
    # ------------------------------------------------------------------
    @app.route("/api/new-releases/summary", methods=["GET"])
    def api_new_releases_summary() -> ResponseReturnValue:
        """Return scanner status and unread candidate count for the homepage badge.

        Always returns 200 — on error, count falls back to 0.
        No auth gate: the badge must render before any user interaction.

        Response body:
          ``enabled``       — bool; whether the scanner is turned on in settings
          ``unread_count``  — int; number of ``new`` candidates at or above min_confidence
          ``last_scan_at``  — str | null; ISO timestamp of the most recent scan run
        """
        enabled = _is_scanner_enabled()
        unread_count = 0
        last_scan_at = None

        if enabled:
            try:
                min_conf = _effective_min_confidence()
                unread_count = releases_db.get_unread_count(db_path, min_confidence=min_conf)
            except Exception as exc:  # noqa: BLE001
                logger.warning("new-releases summary: unread count failed: %s", exc)

            try:
                last_run = releases_db.get_last_scan_run(db_path)
                if last_run:
                    last_scan_at = last_run.get("finished_at") or last_run.get("started_at")
            except Exception as exc:  # noqa: BLE001
                logger.warning("new-releases summary: last scan run failed: %s", exc)

        return jsonify(
            {
                "enabled": enabled,
                "unread_count": unread_count,
                "last_scan_at": last_scan_at,
            }
        )

    # ------------------------------------------------------------------
    # GET /api/new-releases
    # ------------------------------------------------------------------
    @app.route("/api/new-releases", methods=["GET"])
    def api_new_releases_list() -> ResponseReturnValue:
        """Return release candidates.

        Query parameters:
          ``status``          — comma-separated list of statuses (default: ``new``)
          ``min_confidence``  — int; overrides the configured threshold when provided
        """
        _user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        raw_statuses = request.args.get("status")
        statuses: list[str] | None = None
        if raw_statuses:
            statuses = [s.strip() for s in raw_statuses.split(",") if s.strip()]

        raw_min_conf = request.args.get("min_confidence")
        if raw_min_conf is not None:
            try:
                min_conf = int(raw_min_conf)
            except (TypeError, ValueError):
                return _error("min_confidence must be an integer", 400)
        else:
            min_conf = _effective_min_confidence()

        try:
            candidates = releases_db.list_release_candidates(
                db_path,
                statuses=statuses,
                min_confidence=min_conf,
            )
        except ValueError as exc:
            return _error(str(exc), 400)

        return jsonify({"candidates": candidates})

    # ------------------------------------------------------------------
    # POST /api/new-releases/<id>/seen
    # ------------------------------------------------------------------
    @app.route("/api/new-releases/<int:candidate_id>/seen", methods=["POST"])
    def api_new_releases_mark_seen(candidate_id: int) -> ResponseReturnValue:
        """Mark a candidate as seen (transitions ``new`` → ``seen``)."""
        _user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        candidate = releases_db.get_release_candidate(db_path, candidate_id)
        if candidate is None:
            return _error("Not found", 404)

        try:
            updated = releases_db.update_candidate_status(
                db_path, candidate_id, CandidateStatus.SEEN
            )
        except ValueError as exc:
            return _error(str(exc), 400)

        if not updated:
            return _error("Not found", 404)

        return jsonify({"ok": True, "id": candidate_id, "status": CandidateStatus.SEEN})

    # ------------------------------------------------------------------
    # POST /api/new-releases/<id>/dismiss
    # ------------------------------------------------------------------
    @app.route("/api/new-releases/<int:candidate_id>/dismiss", methods=["POST"])
    def api_new_releases_dismiss(candidate_id: int) -> ResponseReturnValue:
        """Dismiss a candidate (permanently hides it from the default view)."""
        _user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        candidate = releases_db.get_release_candidate(db_path, candidate_id)
        if candidate is None:
            return _error("Not found", 404)

        try:
            updated = releases_db.update_candidate_status(
                db_path, candidate_id, CandidateStatus.DISMISSED
            )
        except ValueError as exc:
            return _error(str(exc), 400)

        if not updated:
            return _error("Not found", 404)

        return jsonify({"ok": True, "id": candidate_id, "status": CandidateStatus.DISMISSED})

    # ------------------------------------------------------------------
    # PATCH /api/new-releases/<id>/status
    # ------------------------------------------------------------------
    @app.route("/api/new-releases/<int:candidate_id>/status", methods=["PATCH"])
    def api_new_releases_update_status(candidate_id: int) -> ResponseReturnValue:
        """Transition a candidate to an arbitrary status.

        Request body (JSON):
          ``status`` — one of ``new``, ``seen``, ``dismissed``, ``owned``

        Used by the frontend to undo a dismiss (``new``) or for any other
        programmatic status transition not covered by the named action routes.
        """
        _user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        body = request.get_json(silent=True) or {}
        raw_status = body.get("status")
        if not raw_status:
            return _error("'status' field is required", 400)

        candidate = releases_db.get_release_candidate(db_path, candidate_id)
        if candidate is None:
            return _error("Not found", 404)

        try:
            updated = releases_db.update_candidate_status(
                db_path, candidate_id, raw_status
            )
        except ValueError as exc:
            return _error(str(exc), 400)

        if not updated:
            return _error("Not found", 404)

        from shelfmark.new_releases.models import normalize_candidate_status

        normalised = normalize_candidate_status(raw_status)
        return jsonify({"ok": True, "id": candidate_id, "status": normalised})

    # ------------------------------------------------------------------
    # POST /api/new-releases/<id>/mark-owned
    # ------------------------------------------------------------------
    @app.route("/api/new-releases/<int:candidate_id>/mark-owned", methods=["POST"])
    def api_new_releases_mark_owned(candidate_id: int) -> ResponseReturnValue:
        """Mark a candidate as owned (user already has this book)."""
        _user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        candidate = releases_db.get_release_candidate(db_path, candidate_id)
        if candidate is None:
            return _error("Not found", 404)

        try:
            updated = releases_db.update_candidate_status(
                db_path, candidate_id, CandidateStatus.OWNED
            )
        except ValueError as exc:
            return _error(str(exc), 400)

        if not updated:
            return _error("Not found", 404)

        return jsonify({"ok": True, "id": candidate_id, "status": CandidateStatus.OWNED})

    # ------------------------------------------------------------------
    # POST /api/new-releases/<id>/ignore-author
    # ------------------------------------------------------------------
    @app.route("/api/new-releases/<int:candidate_id>/ignore-author", methods=["POST"])
    def api_new_releases_ignore_author(candidate_id: int) -> ResponseReturnValue:
        """Ignore the author of this candidate.

        Sets ``tracked_authors.follow_state = 'ignored'`` and bulk-dismisses
        all existing candidates for that author.
        """
        _user_id, err = _resolve_user_id(resolve_auth_mode)
        if err is not None:
            return err

        candidate = releases_db.get_release_candidate(db_path, candidate_id)
        if candidate is None:
            return _error("Not found", 404)

        author_id: int | None = normalize_positive_int(candidate.get("tracked_author_id"))
        if author_id is None:
            return _error("Candidate has no tracked author", 500)

        try:
            releases_db.set_author_follow_state(db_path, author_id, FollowState.IGNORED)
        except ValueError as exc:
            return _error(str(exc), 400)

        # Bulk-dismiss all candidates for this author
        dismissed_count = 0
        try:
            author_candidates = releases_db.list_release_candidates(
                db_path,
                statuses=[
                    CandidateStatus.NEW,
                    CandidateStatus.SEEN,
                ],
                min_confidence=0,
            )
            for c in author_candidates:
                if normalize_positive_int(c.get("tracked_author_id")) == author_id:
                    releases_db.update_candidate_status(
                        db_path, c["id"], CandidateStatus.DISMISSED
                    )
                    dismissed_count += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "ignore-author: failed to bulk-dismiss candidates for author %d: %s",
                author_id,
                exc,
            )

        logger.info(
            "Author %d ignored; %d candidate(s) dismissed", author_id, dismissed_count
        )

        return jsonify(
            {
                "ok": True,
                "author_id": author_id,
                "dismissed_count": dismissed_count,
            }
        )

    # ------------------------------------------------------------------
    # POST /api/new-releases/scan-now
    # ------------------------------------------------------------------
    @app.route("/api/new-releases/scan-now", methods=["POST"])
    def api_new_releases_scan_now() -> ResponseReturnValue:
        """Trigger an immediate scan run.

        Admin-only in authenticated modes; allowed for anyone in no-auth mode.
        Returns immediately — the scan runs asynchronously in the daemon thread.
        """
        auth_mode = resolve_auth_mode()

        if auth_mode != "none":
            if "user_id" not in session:
                return _error("Unauthorized", 401)
            if not session.get("is_admin", False):
                return _error("Admin access required", 403)

        from shelfmark.new_releases.scanner import trigger_scan

        trigger_scan()

        return jsonify({"ok": True, "message": "Scan triggered"})
