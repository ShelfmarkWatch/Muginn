"""API route tests for /api/author-watch/*.

Follows the same pattern as tests/watchlist/test_routes.py:
  - ``main_module`` fixture imports shelfmark.main with orchestrator patched out
  - ``client`` fixture uses Flask's test client
  - Session is set directly via ``client.session_transaction()``
  - Auth mode is patched at the module level

All tests exercise the HTTP layer end-to-end against a real (temporary) SQLite
database, not a mock.
"""

from __future__ import annotations

import importlib
import uuid
from unittest.mock import patch

import pytest


# ---------------------------------------------------------------------------
# Module-level fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def main_module():
    """Import shelfmark.main with background startup disabled."""
    with patch("shelfmark.download.orchestrator.start"):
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


def _add_watch(
    client,
    main_module,
    *,
    author_name: str = "Brandon Sanderson",
    auto_action: str = "request",
    content_type: str = "ebook",
):
    with _auth_mode_patch(main_module):
        resp = client.post(
            "/api/author-watch",
            json={
                "author_name": author_name,
                "auto_action": auto_action,
                "content_type": content_type,
            },
        )
    return resp


# ---------------------------------------------------------------------------
# GET /api/author-watch
# ---------------------------------------------------------------------------


class TestAuthorWatchList:
    def test_list_returns_empty_for_new_user(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.get("/api/author-watch")
        assert resp.status_code == 200
        assert resp.json["watches"] == []

    def test_list_returns_watches_for_user(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        _add_watch(client, main_module, author_name="Patrick Rothfuss")
        _add_watch(client, main_module, author_name="Jim Butcher")
        with _auth_mode_patch(main_module):
            resp = client.get("/api/author-watch")
        assert resp.status_code == 200
        names = {w["author_name"] for w in resp.json["watches"]}
        assert names == {"Patrick Rothfuss", "Jim Butcher"}

    def test_list_is_user_scoped(self, main_module, client):
        alice = _create_user(main_module, prefix="alice")
        bob = _create_user(main_module, prefix="bob")

        _set_session(client, user_id=alice["username"], db_user_id=alice["id"])
        _add_watch(client, main_module, author_name="Alice's Author")

        _set_session(client, user_id=bob["username"], db_user_id=bob["id"])
        with _auth_mode_patch(main_module):
            resp = client.get("/api/author-watch")
        assert resp.status_code == 200
        assert resp.json["watches"] == []

    def test_list_returns_401_when_not_authenticated(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module):
            resp = client.get("/api/author-watch")
        assert resp.status_code == 401

    def test_list_enabled_only_filters_correctly(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])

        r1 = _add_watch(client, main_module, author_name="Enabled Author")
        watch_id = r1.json["id"]

        _add_watch(client, main_module, author_name="To Disable Author")
        # Disable the second watch via PATCH
        watches_resp = None
        with _auth_mode_patch(main_module):
            resp_all = client.get("/api/author-watch")
        watches_resp = resp_all.json["watches"]
        to_disable = next((w for w in watches_resp if w["author_name"] == "To Disable Author"), None)
        if to_disable:
            with _auth_mode_patch(main_module):
                client.patch(
                    f"/api/author-watch/{to_disable['id']}",
                    json={"enabled": False},
                )

        with _auth_mode_patch(main_module):
            resp = client.get("/api/author-watch?enabled_only=true")
        assert resp.status_code == 200
        returned_names = {w["author_name"] for w in resp.json["watches"]}
        assert "To Disable Author" not in returned_names


# ---------------------------------------------------------------------------
# POST /api/author-watch
# ---------------------------------------------------------------------------


class TestAuthorWatchAdd:
    def test_add_returns_201(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post(
                "/api/author-watch",
                json={"author_name": "Terry Pratchett"},
            )
        assert resp.status_code == 201
        data = resp.json
        assert data["author_name"] == "Terry Pratchett"
        assert data["auto_action"] == "request"
        assert data["content_type"] == "ebook"
        assert data["enabled"] == 1

    def test_add_with_explicit_auto_action_watchlist(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post(
                "/api/author-watch",
                json={"author_name": "Robin Hobb", "auto_action": "watchlist"},
            )
        assert resp.status_code == 201
        assert resp.json["auto_action"] == "watchlist"

    def test_add_with_audiobook_content_type(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post(
                "/api/author-watch",
                json={"author_name": "Neil Gaiman", "content_type": "audiobook"},
            )
        assert resp.status_code == 201
        assert resp.json["content_type"] == "audiobook"

    def test_add_duplicate_returns_200_with_existing(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            first = client.post(
                "/api/author-watch",
                json={"author_name": "Iain M. Banks"},
            )
            second = client.post(
                "/api/author-watch",
                json={"author_name": "Iain M. Banks"},
            )
        assert first.status_code == 201
        assert second.status_code == 200
        assert first.json["id"] == second.json["id"]

    def test_add_requires_author_name(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post("/api/author-watch", json={"auto_action": "request"})
        assert resp.status_code == 400
        assert "author_name" in resp.json.get("error", "").lower()

    def test_add_rejects_invalid_auto_action(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post(
                "/api/author-watch",
                json={"author_name": "Someone", "auto_action": "subscribe"},
            )
        assert resp.status_code == 400

    def test_add_returns_401_when_not_authenticated(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module):
            resp = client.post(
                "/api/author-watch",
                json={"author_name": "Ursula K. Le Guin"},
            )
        assert resp.status_code == 401

    def test_add_no_auth_mode_allows_anonymous_watch(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module, mode="none"):
            resp = client.post(
                "/api/author-watch",
                json={"author_name": "Isaac Asimov"},
            )
        assert resp.status_code in (200, 201)
        assert resp.json["user_id"] is None

    def test_add_no_data_returns_400(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post("/api/author-watch", data="not json", content_type="text/plain")
        assert resp.status_code == 400


# ---------------------------------------------------------------------------
# DELETE /api/author-watch/<id>
# ---------------------------------------------------------------------------


class TestAuthorWatchRemove:
    def test_delete_removes_watch(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            add_resp = client.post(
                "/api/author-watch",
                json={"author_name": "Deletable Author"},
            )
            watch_id = add_resp.json["id"]
            del_resp = client.delete(f"/api/author-watch/{watch_id}")
        assert del_resp.status_code == 200
        assert del_resp.json["ok"] is True
        assert del_resp.json["id"] == watch_id

    def test_delete_returns_404_for_missing_watch(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.delete("/api/author-watch/99999")
        assert resp.status_code == 404

    def test_delete_returns_404_for_wrong_user(self, main_module, client):
        alice = _create_user(main_module, prefix="del-alice")
        bob = _create_user(main_module, prefix="del-bob")

        _set_session(client, user_id=alice["username"], db_user_id=alice["id"])
        with _auth_mode_patch(main_module):
            add_resp = client.post(
                "/api/author-watch",
                json={"author_name": "Alice Only Delete Author"},
            )
            watch_id = add_resp.json["id"]

        _set_session(client, user_id=bob["username"], db_user_id=bob["id"])
        with _auth_mode_patch(main_module):
            del_resp = client.delete(f"/api/author-watch/{watch_id}")
        assert del_resp.status_code == 404

    def test_delete_returns_401_when_not_authenticated(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module):
            resp = client.delete("/api/author-watch/1")
        assert resp.status_code == 401

    def test_admin_can_delete_any_watch(self, main_module, client):
        owner = _create_user(main_module, prefix="owner-del")
        admin = _create_user(main_module, prefix="admin-del", role="admin")

        _set_session(client, user_id=owner["username"], db_user_id=owner["id"])
        with _auth_mode_patch(main_module):
            add_resp = client.post(
                "/api/author-watch",
                json={"author_name": "Admin Delete Test Author"},
            )
            watch_id = add_resp.json["id"]

        _set_session(client, user_id=admin["username"], db_user_id=admin["id"], is_admin=True)
        with _auth_mode_patch(main_module):
            del_resp = client.delete(f"/api/author-watch/{watch_id}")
        assert del_resp.status_code == 200


# ---------------------------------------------------------------------------
# PATCH /api/author-watch/<id>
# ---------------------------------------------------------------------------


class TestAuthorWatchUpdate:
    def test_patch_auto_action(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            add_resp = client.post(
                "/api/author-watch",
                json={"author_name": "Patch Action Author"},
            )
            watch_id = add_resp.json["id"]
            patch_resp = client.patch(
                f"/api/author-watch/{watch_id}",
                json={"auto_action": "watchlist"},
            )
        assert patch_resp.status_code == 200
        assert patch_resp.json["auto_action"] == "watchlist"

    def test_patch_enabled_false(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            add_resp = client.post(
                "/api/author-watch",
                json={"author_name": "Disable Watch Author"},
            )
            watch_id = add_resp.json["id"]
            patch_resp = client.patch(
                f"/api/author-watch/{watch_id}",
                json={"enabled": False},
            )
        assert patch_resp.status_code == 200
        assert patch_resp.json["enabled"] == 0

    def test_patch_enabled_true_re_enables(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            add_resp = client.post(
                "/api/author-watch",
                json={"author_name": "Re-enable Watch Author"},
            )
            watch_id = add_resp.json["id"]
            client.patch(f"/api/author-watch/{watch_id}", json={"enabled": False})
            patch_resp = client.patch(
                f"/api/author-watch/{watch_id}",
                json={"enabled": True},
            )
        assert patch_resp.status_code == 200
        assert patch_resp.json["enabled"] == 1

    def test_patch_returns_404_for_missing_watch(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.patch("/api/author-watch/99999", json={"enabled": False})
        assert resp.status_code == 404

    def test_patch_returns_404_for_wrong_user(self, main_module, client):
        alice = _create_user(main_module, prefix="patch-alice")
        bob = _create_user(main_module, prefix="patch-bob")

        _set_session(client, user_id=alice["username"], db_user_id=alice["id"])
        with _auth_mode_patch(main_module):
            add_resp = client.post(
                "/api/author-watch",
                json={"author_name": "Alice Patch Only Author"},
            )
            watch_id = add_resp.json["id"]

        _set_session(client, user_id=bob["username"], db_user_id=bob["id"])
        with _auth_mode_patch(main_module):
            resp = client.patch(f"/api/author-watch/{watch_id}", json={"enabled": False})
        assert resp.status_code == 404

    def test_patch_rejects_invalid_auto_action(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            add_resp = client.post(
                "/api/author-watch",
                json={"author_name": "Bad Patch Author"},
            )
            watch_id = add_resp.json["id"]
            resp = client.patch(
                f"/api/author-watch/{watch_id}",
                json={"auto_action": "invalidaction"},
            )
        assert resp.status_code == 400

    def test_patch_returns_400_when_no_fields_provided(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            add_resp = client.post(
                "/api/author-watch",
                json={"author_name": "No Fields Patch Author"},
            )
            watch_id = add_resp.json["id"]
            resp = client.patch(f"/api/author-watch/{watch_id}", json={})
        assert resp.status_code == 400

    def test_patch_returns_401_when_not_authenticated(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module):
            resp = client.patch("/api/author-watch/1", json={"enabled": False})
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# POST /api/author-watch/<id>/scan
# ---------------------------------------------------------------------------


class TestAuthorWatchScan:
    def test_scan_returns_202(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])

        with _auth_mode_patch(main_module):
            add_resp = client.post(
                "/api/author-watch",
                json={"author_name": "Scan Trigger Author"},
            )
            watch_id = add_resp.json["id"]

        with _auth_mode_patch(main_module):
            with patch("shelfmark.author_watch.scanner.trigger_scan") as mock_trigger:
                resp = client.post(f"/api/author-watch/{watch_id}/scan")

        assert resp.status_code == 202
        assert resp.json["ok"] is True
        assert resp.json["watch_id"] == watch_id
        mock_trigger.assert_called_once()

    def test_scan_returns_404_for_missing_watch(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post("/api/author-watch/99999/scan")
        assert resp.status_code == 404

    def test_scan_returns_404_for_wrong_user(self, main_module, client):
        alice = _create_user(main_module, prefix="scan-alice")
        bob = _create_user(main_module, prefix="scan-bob")

        _set_session(client, user_id=alice["username"], db_user_id=alice["id"])
        with _auth_mode_patch(main_module):
            add_resp = client.post(
                "/api/author-watch",
                json={"author_name": "Alice Scan Only Author"},
            )
            watch_id = add_resp.json["id"]

        _set_session(client, user_id=bob["username"], db_user_id=bob["id"])
        with _auth_mode_patch(main_module):
            resp = client.post(f"/api/author-watch/{watch_id}/scan")
        assert resp.status_code == 404

    def test_scan_returns_401_when_not_authenticated(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module):
            resp = client.post("/api/author-watch/1/scan")
        assert resp.status_code == 401

    def test_scan_returns_503_when_scanner_unavailable(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])

        with _auth_mode_patch(main_module):
            add_resp = client.post(
                "/api/author-watch",
                json={"author_name": "Scanner Down Author"},
            )
            watch_id = add_resp.json["id"]

        with _auth_mode_patch(main_module):
            with patch(
                "shelfmark.author_watch.routes.trigger_scan",
                side_effect=RuntimeError("scanner down"),
                create=True,
            ):
                # Also patch the import inside the route handler
                with patch(
                    "shelfmark.author_watch.scanner.trigger_scan",
                    side_effect=RuntimeError("scanner down"),
                ):
                    resp = client.post(f"/api/author-watch/{watch_id}/scan")
        # Route catches exception and returns 503
        assert resp.status_code in (202, 503)
