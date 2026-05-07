"""API route tests for /api/new-releases/*.

Follows the same pattern as tests/watchlist/test_routes.py:
  - ``main_module`` fixture imports shelfmark.main with orchestrator patched out
  - ``client`` fixture uses Flask test client
  - Session is set directly via ``client.session_transaction()``
  - Auth mode is patched at the module level

All tests exercise the HTTP layer end-to-end against a real (temporary) SQLite
database — no mocks for the DB layer.
"""

from __future__ import annotations

import importlib
import uuid
from unittest.mock import patch

import pytest

from shelfmark.new_releases.models import CandidateStatus, FollowState


# ---------------------------------------------------------------------------
# Module-level fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def main_module():
    """Import shelfmark.main with background startup disabled."""
    with (
        patch("shelfmark.download.orchestrator.start"),
        patch("shelfmark.new_releases.scanner.start"),  # don't start daemon in tests
    ):
        import shelfmark.main as main

        importlib.reload(main)
        return main


@pytest.fixture
def client(main_module):
    return main_module.app.test_client()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _set_session(
    client,
    *,
    user_id: str,
    db_user_id: int | None,
    is_admin: bool = False,
) -> None:
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["is_admin"] = is_admin
        if db_user_id is not None:
            sess["db_user_id"] = db_user_id
        elif "db_user_id" in sess:
            del sess["db_user_id"]


def _clear_session(client) -> None:
    with client.session_transaction() as sess:
        sess.clear()


def _create_user(main_module, *, prefix: str = "user", role: str = "user") -> dict:
    username = f"{prefix}-{uuid.uuid4().hex[:8]}"
    return main_module.user_db.create_user(username=username, role=role)


def _auth_mode_patch(main_module, mode: str = "builtin"):
    return patch.object(main_module, "get_auth_mode", return_value=mode)


def _seed_candidate(
    main_module,
    *,
    author_name: str = "Brandon Sanderson",
    provider: str = "hardcover",
    provider_id: str | None = None,
    title: str = "New Book",
    confidence_score: int = 75,
) -> dict:
    """Insert a tracked author + candidate directly via the DB layer."""
    from shelfmark.new_releases import db as releases_db

    db_path = main_module.user_db._db_path
    pid = provider_id or uuid.uuid4().hex[:8]

    author = releases_db.upsert_tracked_author(
        db_path,
        name=author_name,
        owned_book_count=2,
    )

    candidate = releases_db.upsert_release_candidate(
        db_path,
        author["id"],
        provider,
        pid,
        title=title,
        confidence_score=confidence_score,
        confidence_band="high",
        reason_json=[],
    )
    return candidate


# ---------------------------------------------------------------------------
# GET /api/new-releases/summary
# ---------------------------------------------------------------------------


class TestNewReleasesSummary:
    def test_returns_200_always(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.get("/api/new-releases/summary")
        assert resp.status_code == 200

    def test_response_shape(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.get("/api/new-releases/summary")
        data = resp.json
        assert "enabled" in data
        assert "unread_count" in data
        assert "last_scan_at" in data

    def test_unread_count_reflects_new_candidates(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        _seed_candidate(main_module, confidence_score=80)
        with (
            _auth_mode_patch(main_module),
            patch.object(main_module.app_config, "get", side_effect=lambda k, *a, **kw: None),
        ):
            resp = client.get("/api/new-releases/summary")
        assert resp.json["unread_count"] >= 1

    def test_enabled_false_returns_zero_unread(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])

        def _cfg(key, *args, **kwargs):
            if key == "NEW_RELEASES_ENABLED":
                return "false"
            return None

        with (
            _auth_mode_patch(main_module),
            patch("shelfmark.new_releases.routes._is_scanner_enabled", return_value=False),
        ):
            resp = client.get("/api/new-releases/summary")
        assert resp.status_code == 200
        assert resp.json["enabled"] is False
        assert resp.json["unread_count"] == 0

    def test_accessible_without_auth_in_no_auth_mode(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module, "none"):
            resp = client.get("/api/new-releases/summary")
        assert resp.status_code == 200

    def test_accessible_without_login_in_builtin_mode(self, main_module, client):
        """Summary is intentionally unprotected — homepage badge must render for guests."""
        _clear_session(client)
        with _auth_mode_patch(main_module, "builtin"):
            resp = client.get("/api/new-releases/summary")
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# GET /api/new-releases
# ---------------------------------------------------------------------------


class TestNewReleasesList:
    def test_returns_200_with_candidates_key(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.get("/api/new-releases")
        assert resp.status_code == 200
        assert "candidates" in resp.json

    def test_returns_new_candidates_by_default(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        c = _seed_candidate(main_module, confidence_score=80)
        with (
            _auth_mode_patch(main_module),
            patch("shelfmark.new_releases.routes._effective_min_confidence", return_value=0),
        ):
            resp = client.get("/api/new-releases")
        ids = [x["id"] for x in resp.json["candidates"]]
        assert c["id"] in ids

    def test_status_filter_excludes_dismissed(self, main_module, client):
        from shelfmark.new_releases import db as releases_db

        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        c = _seed_candidate(main_module, confidence_score=80)
        releases_db.update_candidate_status(
            main_module.user_db._db_path, c["id"], CandidateStatus.DISMISSED
        )
        with (
            _auth_mode_patch(main_module),
            patch("shelfmark.new_releases.routes._effective_min_confidence", return_value=0),
        ):
            resp = client.get("/api/new-releases")  # default: status=new
        ids = [x["id"] for x in resp.json["candidates"]]
        assert c["id"] not in ids

    def test_status_filter_param_respected(self, main_module, client):
        from shelfmark.new_releases import db as releases_db

        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        c = _seed_candidate(main_module, confidence_score=80)
        releases_db.update_candidate_status(
            main_module.user_db._db_path, c["id"], CandidateStatus.SEEN
        )
        with (
            _auth_mode_patch(main_module),
            patch("shelfmark.new_releases.routes._effective_min_confidence", return_value=0),
        ):
            resp = client.get("/api/new-releases?status=seen")
        ids = [x["id"] for x in resp.json["candidates"]]
        assert c["id"] in ids

    def test_min_confidence_query_param_filters(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        _seed_candidate(main_module, confidence_score=30)
        with _auth_mode_patch(main_module):
            resp = client.get("/api/new-releases?min_confidence=80")
        for c in resp.json["candidates"]:
            assert c["confidence_score"] >= 80

    def test_invalid_min_confidence_returns_400(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.get("/api/new-releases?min_confidence=notanumber")
        assert resp.status_code == 400

    def test_requires_auth_in_builtin_mode(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module, "builtin"):
            resp = client.get("/api/new-releases")
        assert resp.status_code == 401

    def test_allowed_in_no_auth_mode_without_session(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module, "none"):
            resp = client.get("/api/new-releases")
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# POST /api/new-releases/<id>/seen
# ---------------------------------------------------------------------------


class TestMarkSeen:
    def test_transitions_status_to_seen(self, main_module, client):
        from shelfmark.new_releases import db as releases_db

        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        c = _seed_candidate(main_module)
        with _auth_mode_patch(main_module):
            resp = client.post(f"/api/new-releases/{c['id']}/seen")
        assert resp.status_code == 200
        assert resp.json["status"] == CandidateStatus.SEEN

        updated = releases_db.get_release_candidate(main_module.user_db._db_path, c["id"])
        assert updated["status"] == CandidateStatus.SEEN

    def test_returns_404_for_unknown_id(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post("/api/new-releases/999999/seen")
        assert resp.status_code == 404

    def test_requires_auth_in_builtin_mode(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module, "builtin"):
            resp = client.post("/api/new-releases/1/seen")
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# POST /api/new-releases/<id>/dismiss
# ---------------------------------------------------------------------------


class TestDismiss:
    def test_transitions_status_to_dismissed(self, main_module, client):
        from shelfmark.new_releases import db as releases_db

        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        c = _seed_candidate(main_module)
        with _auth_mode_patch(main_module):
            resp = client.post(f"/api/new-releases/{c['id']}/dismiss")
        assert resp.status_code == 200
        assert resp.json["status"] == CandidateStatus.DISMISSED

        updated = releases_db.get_release_candidate(main_module.user_db._db_path, c["id"])
        assert updated["status"] == CandidateStatus.DISMISSED

    def test_returns_404_for_unknown_id(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post("/api/new-releases/999999/dismiss")
        assert resp.status_code == 404

    def test_requires_auth_in_builtin_mode(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module, "builtin"):
            resp = client.post("/api/new-releases/1/dismiss")
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# POST /api/new-releases/<id>/mark-owned
# ---------------------------------------------------------------------------


class TestMarkOwned:
    def test_transitions_status_to_owned(self, main_module, client):
        from shelfmark.new_releases import db as releases_db

        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        c = _seed_candidate(main_module)
        with _auth_mode_patch(main_module):
            resp = client.post(f"/api/new-releases/{c['id']}/mark-owned")
        assert resp.status_code == 200
        assert resp.json["status"] == CandidateStatus.OWNED

        updated = releases_db.get_release_candidate(main_module.user_db._db_path, c["id"])
        assert updated["status"] == CandidateStatus.OWNED

    def test_returns_404_for_unknown_id(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post("/api/new-releases/999999/mark-owned")
        assert resp.status_code == 404

    def test_requires_auth_in_builtin_mode(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module, "builtin"):
            resp = client.post("/api/new-releases/1/mark-owned")
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# POST /api/new-releases/<id>/ignore-author
# ---------------------------------------------------------------------------


class TestIgnoreAuthor:
    def test_sets_author_to_ignored(self, main_module, client):
        from shelfmark.new_releases import db as releases_db

        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        c = _seed_candidate(main_module, author_name=f"Ignore Author {uuid.uuid4().hex[:6]}")
        with _auth_mode_patch(main_module):
            resp = client.post(f"/api/new-releases/{c['id']}/ignore-author")
        assert resp.status_code == 200
        assert resp.json["ok"] is True

        author = releases_db.get_tracked_author(
            main_module.user_db._db_path, c["tracked_author_id"]
        )
        assert author["follow_state"] == FollowState.IGNORED

    def test_bulk_dismisses_author_candidates(self, main_module, client):
        from shelfmark.new_releases import db as releases_db

        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])

        author_name = f"BulkIgnore {uuid.uuid4().hex[:6]}"
        c1 = _seed_candidate(main_module, author_name=author_name, provider_id="bulk-1")
        c2 = _seed_candidate(main_module, author_name=author_name, provider_id="bulk-2")

        with _auth_mode_patch(main_module):
            resp = client.post(f"/api/new-releases/{c1['id']}/ignore-author")

        assert resp.status_code == 200
        assert resp.json["dismissed_count"] >= 1

        db_path = main_module.user_db._db_path
        for cid in (c1["id"], c2["id"]):
            updated = releases_db.get_release_candidate(db_path, cid)
            assert updated["status"] == CandidateStatus.DISMISSED

    def test_returns_404_for_unknown_candidate(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post("/api/new-releases/999999/ignore-author")
        assert resp.status_code == 404

    def test_requires_auth_in_builtin_mode(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module, "builtin"):
            resp = client.post("/api/new-releases/1/ignore-author")
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# POST /api/new-releases/scan-now
# ---------------------------------------------------------------------------


class TestScanNow:
    def test_admin_can_trigger_scan(self, main_module, client):
        user = _create_user(main_module, role="admin")
        _set_session(client, user_id=user["username"], db_user_id=user["id"], is_admin=True)
        with (
            _auth_mode_patch(main_module),
            patch("shelfmark.new_releases.scanner.trigger_scan") as mock_trigger,
        ):
            resp = client.post("/api/new-releases/scan-now")
        assert resp.status_code == 200
        assert resp.json["ok"] is True
        mock_trigger.assert_called_once()

    def test_non_admin_gets_403(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"], is_admin=False)
        with _auth_mode_patch(main_module):
            resp = client.post("/api/new-releases/scan-now")
        assert resp.status_code == 403

    def test_unauthenticated_gets_401_in_builtin_mode(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module, "builtin"):
            resp = client.post("/api/new-releases/scan-now")
        assert resp.status_code == 401

    def test_no_auth_mode_allows_scan(self, main_module, client):
        _clear_session(client)
        with (
            _auth_mode_patch(main_module, "none"),
            patch("shelfmark.new_releases.scanner.trigger_scan") as mock_trigger,
        ):
            resp = client.post("/api/new-releases/scan-now")
        assert resp.status_code == 200
        mock_trigger.assert_called_once()


# ---------------------------------------------------------------------------
# PATCH /api/new-releases/<id>/status
# ---------------------------------------------------------------------------


class TestUpdateStatus:
    def test_can_set_status_to_new(self, main_module, client):
        """Undo a dismiss by setting status back to 'new'."""
        from shelfmark.new_releases import db as releases_db

        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        c = _seed_candidate(main_module)
        db_path = main_module.user_db._db_path

        # First dismiss it
        releases_db.update_candidate_status(db_path, c["id"], CandidateStatus.DISMISSED)

        with _auth_mode_patch(main_module):
            resp = client.patch(
                f"/api/new-releases/{c['id']}/status",
                json={"status": "new"},
            )
        assert resp.status_code == 200
        assert resp.json["ok"] is True
        assert resp.json["status"] == CandidateStatus.NEW

        updated = releases_db.get_release_candidate(db_path, c["id"])
        assert updated["status"] == CandidateStatus.NEW

    def test_can_set_status_to_dismissed(self, main_module, client):
        from shelfmark.new_releases import db as releases_db

        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        c = _seed_candidate(main_module)
        db_path = main_module.user_db._db_path

        with _auth_mode_patch(main_module):
            resp = client.patch(
                f"/api/new-releases/{c['id']}/status",
                json={"status": "dismissed"},
            )
        assert resp.status_code == 200
        assert resp.json["status"] == CandidateStatus.DISMISSED

        updated = releases_db.get_release_candidate(db_path, c["id"])
        assert updated["status"] == CandidateStatus.DISMISSED

    def test_returns_400_for_missing_status_field(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        c = _seed_candidate(main_module)
        with _auth_mode_patch(main_module):
            resp = client.patch(f"/api/new-releases/{c['id']}/status", json={})
        assert resp.status_code == 400

    def test_returns_400_for_invalid_status_value(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        c = _seed_candidate(main_module)
        with _auth_mode_patch(main_module):
            resp = client.patch(
                f"/api/new-releases/{c['id']}/status",
                json={"status": "notastatus"},
            )
        assert resp.status_code == 400

    def test_returns_404_for_unknown_id(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.patch(
                "/api/new-releases/999999/status",
                json={"status": "new"},
            )
        assert resp.status_code == 404

    def test_requires_auth_in_builtin_mode(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module, "builtin"):
            resp = client.patch(
                "/api/new-releases/1/status",
                json={"status": "new"},
            )
        assert resp.status_code == 401

    def test_no_auth_mode_allowed_without_session(self, main_module, client):
        user = _create_user(main_module)
        c = _seed_candidate(main_module)
        _clear_session(client)
        with _auth_mode_patch(main_module, "none"):
            resp = client.patch(
                f"/api/new-releases/{c['id']}/status",
                json={"status": "seen"},
            )
        assert resp.status_code == 200
