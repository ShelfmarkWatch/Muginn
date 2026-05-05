"""API route tests for /api/watchlist/*.

Follows the same pattern as tests/core/test_request_routes_api.py:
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


def _book(
    title: str = "The Midnight Library",
    author: str = "Matt Haig",
    provider: str = "hardcover",
    provider_id: str | None = None,
    **extra,
) -> dict:
    pid = provider_id or uuid.uuid4().hex[:8]
    return {
        "title": title,
        "author": author,
        "provider": provider,
        "provider_id": pid,
        **extra,
    }


def _auth_mode_patch(main_module, mode: str = "builtin"):
    return patch.object(main_module, "get_auth_mode", return_value=mode)


# ---------------------------------------------------------------------------
# GET /api/watchlist/summary
# ---------------------------------------------------------------------------


class TestWatchlistSummary:
    def test_summary_returns_zero_count_when_empty(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.get("/api/watchlist/summary")
        assert resp.status_code == 200
        data = resp.json
        assert data["count"] == 0
        assert data["feature_enabled"] is True

    def test_summary_reflects_saved_count(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            client.post("/api/watchlist", json={"book_data": _book(provider_id="s1")})
            client.post("/api/watchlist", json={"book_data": _book(provider_id="s2")})
            resp = client.get("/api/watchlist/summary")
        assert resp.status_code == 200
        assert resp.json["count"] == 2

    def test_summary_is_user_scoped(self, main_module, client):
        alice = _create_user(main_module, prefix="alice")
        bob = _create_user(main_module, prefix="bob")
        with _auth_mode_patch(main_module):
            _set_session(client, user_id=alice["username"], db_user_id=alice["id"])
            client.post("/api/watchlist", json={"book_data": _book()})
            _set_session(client, user_id=bob["username"], db_user_id=bob["id"])
            resp = client.get("/api/watchlist/summary")
        assert resp.json["count"] == 0

    def test_summary_unauthenticated_returns_zero_not_error(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module):
            resp = client.get("/api/watchlist/summary")
        assert resp.status_code == 200
        assert resp.json["count"] == 0

    def test_summary_no_auth_mode(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module, "none"):
            resp = client.get("/api/watchlist/summary")
        assert resp.status_code == 200
        assert "count" in resp.json


# ---------------------------------------------------------------------------
# GET /api/watchlist
# ---------------------------------------------------------------------------


class TestWatchlistList:
    def test_list_returns_empty_entries(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.get("/api/watchlist")
        assert resp.status_code == 200
        assert resp.json["entries"] == []

    def test_list_returns_saved_books(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            client.post("/api/watchlist", json={"book_data": _book(title="Book A", provider_id="la1")})
            client.post("/api/watchlist", json={"book_data": _book(title="Book B", provider_id="lb1")})
            resp = client.get("/api/watchlist")
        assert resp.status_code == 200
        titles = {e["title"] for e in resp.json["entries"]}
        assert titles == {"Book A", "Book B"}

    def test_list_requires_auth_in_auth_mode(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module):
            resp = client.get("/api/watchlist")
        assert resp.status_code == 401

    def test_list_status_filter(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            add_resp = client.post(
                "/api/watchlist",
                json={"book_data": _book(provider_id="lf1")},
            )
            entry_id = add_resp.json["id"]
            client.delete(f"/api/watchlist/{entry_id}")
            resp_saved = client.get("/api/watchlist")
            resp_removed = client.get("/api/watchlist?status=removed")
        assert resp_saved.json["entries"] == []
        assert len(resp_removed.json["entries"]) == 1

    def test_list_rejects_invalid_status(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.get("/api/watchlist?status=not-real")
        assert resp.status_code == 400


# ---------------------------------------------------------------------------
# POST /api/watchlist
# ---------------------------------------------------------------------------


class TestWatchlistAdd:
    def test_add_book_returns_201(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post("/api/watchlist", json={"book_data": _book()})
        assert resp.status_code == 201
        data = resp.json
        assert data["status"] == "saved"
        assert data["title"] == "The Midnight Library"
        assert data["user_id"] == user["id"]
        assert isinstance(data["book_data"], dict)

    def test_add_with_note_and_content_type(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post(
                "/api/watchlist",
                json={
                    "book_data": _book(provider_id="note1"),
                    "note": "Wait for the audiobook",
                    "content_type": "audiobook",
                },
            )
        assert resp.status_code == 201
        assert resp.json["note"] == "Wait for the audiobook"
        assert resp.json["content_type"] == "audiobook"

    def test_add_is_idempotent_returns_200(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        book = _book(provider_id="idem1")
        with _auth_mode_patch(main_module):
            first = client.post("/api/watchlist", json={"book_data": book})
            second = client.post("/api/watchlist", json={"book_data": book})
        assert first.status_code == 201
        assert second.status_code == 200
        assert first.json["id"] == second.json["id"]

    def test_add_rejects_missing_book_data(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post("/api/watchlist", json={"note": "no book"})
        assert resp.status_code == 400

    def test_add_rejects_non_object_book_data(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post("/api/watchlist", json={"book_data": "not a dict"})
        assert resp.status_code == 400

    def test_add_requires_auth(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module):
            resp = client.post("/api/watchlist", json={"book_data": _book()})
        assert resp.status_code == 401

    def test_add_no_auth_mode_uses_null_user_id(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module, "none"):
            resp = client.post("/api/watchlist", json={"book_data": _book(provider_id="na1")})
        assert resp.status_code == 201
        assert resp.json["user_id"] is None

    def test_add_reinstates_removed_entry(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        book = _book(provider_id="reinstate1")
        with _auth_mode_patch(main_module):
            first = client.post("/api/watchlist", json={"book_data": book})
            entry_id = first.json["id"]
            client.delete(f"/api/watchlist/{entry_id}")
            reinstated = client.post("/api/watchlist", json={"book_data": book})
        assert reinstated.status_code == 201
        assert reinstated.json["id"] == entry_id
        assert reinstated.json["status"] == "saved"


# ---------------------------------------------------------------------------
# DELETE /api/watchlist/<id>
# ---------------------------------------------------------------------------


class TestWatchlistRemove:
    def test_remove_returns_ok(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            add = client.post("/api/watchlist", json={"book_data": _book(provider_id="rm1")})
            entry_id = add.json["id"]
            resp = client.delete(f"/api/watchlist/{entry_id}")
        assert resp.status_code == 200
        assert resp.json["ok"] is True
        assert resp.json["id"] == entry_id

    def test_remove_makes_entry_disappear_from_list(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            add = client.post("/api/watchlist", json={"book_data": _book(provider_id="rm2")})
            entry_id = add.json["id"]
            client.delete(f"/api/watchlist/{entry_id}")
            list_resp = client.get("/api/watchlist")
        assert all(e["id"] != entry_id for e in list_resp.json["entries"])

    def test_remove_missing_entry_returns_404(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.delete("/api/watchlist/999999")
        assert resp.status_code == 404

    def test_remove_requires_ownership(self, main_module, client):
        alice = _create_user(main_module, prefix="own_alice")
        bob = _create_user(main_module, prefix="own_bob")
        with _auth_mode_patch(main_module):
            _set_session(client, user_id=alice["username"], db_user_id=alice["id"])
            add = client.post("/api/watchlist", json={"book_data": _book(provider_id="own1")})
            entry_id = add.json["id"]
            _set_session(client, user_id=bob["username"], db_user_id=bob["id"])
            resp = client.delete(f"/api/watchlist/{entry_id}")
        assert resp.status_code == 404

    def test_remove_requires_auth(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            add = client.post("/api/watchlist", json={"book_data": _book(provider_id="rma1")})
            entry_id = add.json["id"]
        _clear_session(client)
        with _auth_mode_patch(main_module):
            resp = client.delete(f"/api/watchlist/{entry_id}")
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# POST /api/watchlist/<id>/request
# ---------------------------------------------------------------------------


class TestWatchlistRequest:
    def test_request_returns_201_with_entry_and_request(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"], is_admin=True)
        with _auth_mode_patch(main_module):
            add = client.post(
                "/api/watchlist",
                json={"book_data": _book(provider_id="req1"), "content_type": "ebook"},
            )
            entry_id = add.json["id"]
            resp = client.post(f"/api/watchlist/{entry_id}/request")
        assert resp.status_code == 201
        body = resp.json
        assert "entry" in body
        assert "request" in body
        assert body["entry"]["status"] == "requested"
        assert body["request"]["id"] is not None

    def test_request_missing_entry_returns_404(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.post("/api/watchlist/999999/request")
        assert resp.status_code == 404

    def test_request_no_auth_mode_returns_403(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module, "none"):
            resp = client.post("/api/watchlist/1/request")
        assert resp.status_code == 403
        assert resp.json["code"] == "requests_unavailable"

    def test_request_requires_ownership(self, main_module, client):
        alice = _create_user(main_module, prefix="req_alice")
        bob = _create_user(main_module, prefix="req_bob")
        with _auth_mode_patch(main_module):
            _set_session(client, user_id=alice["username"], db_user_id=alice["id"])
            add = client.post("/api/watchlist", json={"book_data": _book(provider_id="reqown1")})
            entry_id = add.json["id"]
            _set_session(client, user_id=bob["username"], db_user_id=bob["id"])
            resp = client.post(f"/api/watchlist/{entry_id}/request")
        assert resp.status_code == 404

    def test_request_removed_entry_returns_410(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            add = client.post("/api/watchlist", json={"book_data": _book(provider_id="req410")})
            entry_id = add.json["id"]
            client.delete(f"/api/watchlist/{entry_id}")
            resp = client.post(f"/api/watchlist/{entry_id}/request")
        assert resp.status_code == 410


# ---------------------------------------------------------------------------
# PATCH /api/watchlist/<id>/note
# ---------------------------------------------------------------------------


class TestWatchlistNote:
    def test_update_note(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            add = client.post("/api/watchlist", json={"book_data": _book(provider_id="note_u1")})
            entry_id = add.json["id"]
            resp = client.patch(
                f"/api/watchlist/{entry_id}/note",
                json={"note": "Wait for paperback"},
            )
        assert resp.status_code == 200
        assert resp.json["note"] == "Wait for paperback"

    def test_clear_note_with_null(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            add = client.post(
                "/api/watchlist",
                json={"book_data": _book(provider_id="note_c1"), "note": "Some note"},
            )
            entry_id = add.json["id"]
            resp = client.patch(f"/api/watchlist/{entry_id}/note", json={"note": None})
        assert resp.status_code == 200
        assert resp.json["note"] is None

    def test_note_missing_field_returns_400(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            add = client.post("/api/watchlist", json={"book_data": _book(provider_id="note_m1")})
            entry_id = add.json["id"]
            resp = client.patch(f"/api/watchlist/{entry_id}/note", json={"something": "else"})
        assert resp.status_code == 400

    def test_note_requires_ownership(self, main_module, client):
        alice = _create_user(main_module, prefix="note_alice")
        bob = _create_user(main_module, prefix="note_bob")
        with _auth_mode_patch(main_module):
            _set_session(client, user_id=alice["username"], db_user_id=alice["id"])
            add = client.post("/api/watchlist", json={"book_data": _book(provider_id="note_own1")})
            entry_id = add.json["id"]
            _set_session(client, user_id=bob["username"], db_user_id=bob["id"])
            resp = client.patch(f"/api/watchlist/{entry_id}/note", json={"note": "sneaky"})
        assert resp.status_code == 404

    def test_note_missing_entry_returns_404(self, main_module, client):
        user = _create_user(main_module)
        _set_session(client, user_id=user["username"], db_user_id=user["id"])
        with _auth_mode_patch(main_module):
            resp = client.patch("/api/watchlist/999999/note", json={"note": "gone"})
        assert resp.status_code == 404

    def test_note_requires_auth(self, main_module, client):
        _clear_session(client)
        with _auth_mode_patch(main_module):
            resp = client.patch("/api/watchlist/1/note", json={"note": "anon"})
        assert resp.status_code == 401
