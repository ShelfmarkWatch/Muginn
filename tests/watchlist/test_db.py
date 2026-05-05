"""Tests for shelfmark/watchlist/db.py.

All tests use a real on-disk temporary SQLite DB initialised via UserDB so
the full schema (including watchlist_entries) is in place — the same approach
used in tests/core/test_user_db.py.
"""

import os
import tempfile

import pytest


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def db_path():
    """Temporary DB file, removed after the test."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield os.path.join(tmpdir, "test_watchlist.db")


@pytest.fixture
def user_db(db_path):
    """Initialised UserDB instance."""
    from shelfmark.core.user_db import UserDB

    db = UserDB(db_path)
    db.initialize()
    return db


@pytest.fixture
def alice(user_db):
    """A test user."""
    return user_db.create_user(username="alice")


@pytest.fixture
def bob(user_db):
    """A second test user."""
    return user_db.create_user(username="bob")


def _book(
    title: str = "The Midnight Library",
    author: str = "Matt Haig",
    provider: str = "hardcover",
    provider_id: str = "hc-001",
    **extra,
) -> dict:
    return {
        "title": title,
        "author": author,
        "provider": provider,
        "provider_id": provider_id,
        "cover_url": "https://cdn.example.com/covers/hc-001.jpg",
        "isbn_13": "9780525559474",
        **extra,
    }


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class TestWatchlistSchema:
    def test_watchlist_entries_table_exists(self, db_path, user_db):
        import sqlite3

        conn = sqlite3.connect(db_path)
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='watchlist_entries'"
        ).fetchone()
        conn.close()
        assert row is not None

    def test_watchlist_entries_indexes_exist(self, db_path, user_db):
        import sqlite3

        conn = sqlite3.connect(db_path)
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='watchlist_entries'"
        ).fetchall()
        index_names = {r[0] for r in rows}
        conn.close()
        assert "idx_watchlist_entries_user_status" in index_names
        assert "idx_watchlist_entries_user_provider" in index_names


# ---------------------------------------------------------------------------
# add_watchlist_entry
# ---------------------------------------------------------------------------


class TestAddWatchlistEntry:
    def test_add_basic_entry(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import add_watchlist_entry

        entry = add_watchlist_entry(db_path, alice["id"], _book())
        assert entry["id"] is not None
        assert entry["status"] == "saved"
        assert entry["title"] == "The Midnight Library"
        assert entry["author"] == "Matt Haig"
        assert entry["provider"] == "hardcover"
        assert entry["provider_id"] == "hc-001"
        assert entry["user_id"] == alice["id"]
        assert isinstance(entry["book_data"], dict)
        assert entry["book_data"]["title"] == "The Midnight Library"

    def test_add_entry_with_note(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import add_watchlist_entry

        entry = add_watchlist_entry(db_path, alice["id"], _book(), note="Want the audiobook version")
        assert entry["note"] == "Want the audiobook version"

    def test_add_entry_with_content_type_audiobook(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import add_watchlist_entry

        entry = add_watchlist_entry(db_path, alice["id"], _book(), content_type="audiobook")
        assert entry["content_type"] == "audiobook"

    def test_add_entry_defaults_to_ebook_content_type(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import add_watchlist_entry

        entry = add_watchlist_entry(db_path, alice["id"], _book())
        assert entry["content_type"] == "ebook"

    def test_add_entry_without_provider_id(self, db_path, user_db, alice):
        """Books without a provider_id (e.g. AudiobookBay) can still be saved."""
        from shelfmark.watchlist.db import add_watchlist_entry

        book = {"title": "Raw Book", "author": "Someone"}
        entry = add_watchlist_entry(db_path, alice["id"], book)
        assert entry["status"] == "saved"
        assert entry["provider"] is None
        assert entry["provider_id"] is None

    def test_add_entry_anonymous_user(self, db_path, user_db):
        """No-auth mode: user_id=None entries are stored with NULL user_id."""
        from shelfmark.watchlist.db import add_watchlist_entry

        entry = add_watchlist_entry(db_path, None, _book())
        assert entry["user_id"] is None
        assert entry["status"] == "saved"

    def test_add_entry_rejects_missing_title(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import add_watchlist_entry

        with pytest.raises(ValueError, match="non-empty 'title'"):
            add_watchlist_entry(db_path, alice["id"], {"provider": "hardcover"})

    def test_add_entry_rejects_non_dict_book_data(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import add_watchlist_entry

        with pytest.raises(TypeError, match="book_data must be a dict"):
            add_watchlist_entry(db_path, alice["id"], "not a dict")  # type: ignore[arg-type]

    def test_add_is_idempotent_for_same_provider_book(self, db_path, user_db, alice):
        """Saving the same provider book twice returns the original entry."""
        from shelfmark.watchlist.db import add_watchlist_entry

        first = add_watchlist_entry(db_path, alice["id"], _book())
        second = add_watchlist_entry(db_path, alice["id"], _book())
        assert first["id"] == second["id"]

    def test_add_reinstates_removed_entry(self, db_path, user_db, alice):
        """Re-saving a removed book reinstates it rather than inserting a duplicate."""
        from shelfmark.watchlist.db import add_watchlist_entry, remove_watchlist_entry

        original = add_watchlist_entry(db_path, alice["id"], _book())
        remove_watchlist_entry(db_path, original["id"], alice["id"])

        reinstated = add_watchlist_entry(db_path, alice["id"], _book())
        assert reinstated["id"] == original["id"]
        assert reinstated["status"] == "saved"

    def test_different_users_can_save_same_book(self, db_path, user_db, alice, bob):
        from shelfmark.watchlist.db import add_watchlist_entry

        a = add_watchlist_entry(db_path, alice["id"], _book())
        b = add_watchlist_entry(db_path, bob["id"], _book())
        assert a["id"] != b["id"]
        assert a["user_id"] == alice["id"]
        assert b["user_id"] == bob["id"]

    def test_add_parses_series_info(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import add_watchlist_entry

        book = _book(series_name="His Dark Materials", series_position=1)
        entry = add_watchlist_entry(db_path, alice["id"], book)
        assert entry["series_name"] == "His Dark Materials"
        assert entry["series_position"] == 1.0


# ---------------------------------------------------------------------------
# get_watchlist_count
# ---------------------------------------------------------------------------


class TestGetWatchlistCount:
    def test_count_zero_for_empty_list(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import get_watchlist_count

        assert get_watchlist_count(db_path, alice["id"]) == 0

    def test_count_increments_on_add(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import add_watchlist_entry, get_watchlist_count

        add_watchlist_entry(db_path, alice["id"], _book("Book A", provider_id="hc-a"))
        assert get_watchlist_count(db_path, alice["id"]) == 1

        add_watchlist_entry(db_path, alice["id"], _book("Book B", provider_id="hc-b"))
        assert get_watchlist_count(db_path, alice["id"]) == 2

    def test_count_excludes_removed_entries(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import (
            add_watchlist_entry,
            get_watchlist_count,
            remove_watchlist_entry,
        )

        entry = add_watchlist_entry(db_path, alice["id"], _book())
        assert get_watchlist_count(db_path, alice["id"]) == 1
        remove_watchlist_entry(db_path, entry["id"], alice["id"])
        assert get_watchlist_count(db_path, alice["id"]) == 0

    def test_count_is_user_scoped(self, db_path, user_db, alice, bob):
        from shelfmark.watchlist.db import add_watchlist_entry, get_watchlist_count

        add_watchlist_entry(db_path, alice["id"], _book())
        assert get_watchlist_count(db_path, alice["id"]) == 1
        assert get_watchlist_count(db_path, bob["id"]) == 0

    def test_count_anonymous_user(self, db_path, user_db):
        from shelfmark.watchlist.db import add_watchlist_entry, get_watchlist_count

        add_watchlist_entry(db_path, None, _book())
        assert get_watchlist_count(db_path, None) == 1


# ---------------------------------------------------------------------------
# list_watchlist_entries
# ---------------------------------------------------------------------------


class TestListWatchlistEntries:
    def test_list_returns_saved_entries_by_default(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import add_watchlist_entry, list_watchlist_entries

        add_watchlist_entry(db_path, alice["id"], _book("Book A", provider_id="hc-a"))
        add_watchlist_entry(db_path, alice["id"], _book("Book B", provider_id="hc-b"))

        entries = list_watchlist_entries(db_path, alice["id"])
        assert len(entries) == 2
        titles = {e["title"] for e in entries}
        assert titles == {"Book A", "Book B"}

    def test_list_excludes_removed_by_default(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import (
            add_watchlist_entry,
            list_watchlist_entries,
            remove_watchlist_entry,
        )

        a = add_watchlist_entry(db_path, alice["id"], _book("Book A", provider_id="hc-a"))
        add_watchlist_entry(db_path, alice["id"], _book("Book B", provider_id="hc-b"))
        remove_watchlist_entry(db_path, a["id"], alice["id"])

        entries = list_watchlist_entries(db_path, alice["id"])
        assert len(entries) == 1
        assert entries[0]["title"] == "Book B"

    def test_list_with_explicit_statuses(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import (
            add_watchlist_entry,
            list_watchlist_entries,
            remove_watchlist_entry,
        )

        a = add_watchlist_entry(db_path, alice["id"], _book("Book A", provider_id="hc-a"))
        add_watchlist_entry(db_path, alice["id"], _book("Book B", provider_id="hc-b"))
        remove_watchlist_entry(db_path, a["id"], alice["id"])

        all_entries = list_watchlist_entries(
            db_path, alice["id"], statuses=["saved", "removed"]
        )
        assert len(all_entries) == 2

    def test_list_is_user_scoped(self, db_path, user_db, alice, bob):
        from shelfmark.watchlist.db import add_watchlist_entry, list_watchlist_entries

        add_watchlist_entry(db_path, alice["id"], _book())
        assert len(list_watchlist_entries(db_path, bob["id"])) == 0

    def test_list_ordered_newest_first(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import add_watchlist_entry, list_watchlist_entries

        add_watchlist_entry(db_path, alice["id"], _book("Old Book", provider_id="hc-old"))
        add_watchlist_entry(db_path, alice["id"], _book("New Book", provider_id="hc-new"))

        entries = list_watchlist_entries(db_path, alice["id"])
        # The most recently inserted entry should appear first.
        assert entries[0]["title"] == "New Book"
        assert entries[1]["title"] == "Old Book"

    def test_list_returns_empty_for_unknown_user(self, db_path, user_db):
        from shelfmark.watchlist.db import list_watchlist_entries

        assert list_watchlist_entries(db_path, 9999) == []

    def test_list_rejects_invalid_status(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import list_watchlist_entries

        with pytest.raises(ValueError, match="Invalid watchlist status"):
            list_watchlist_entries(db_path, alice["id"], statuses=["not-real"])


# ---------------------------------------------------------------------------
# get_watchlist_entry / get_watchlist_entry_by_provider
# ---------------------------------------------------------------------------


class TestGetWatchlistEntry:
    def test_get_by_id(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import add_watchlist_entry, get_watchlist_entry

        created = add_watchlist_entry(db_path, alice["id"], _book())
        fetched = get_watchlist_entry(db_path, created["id"])
        assert fetched is not None
        assert fetched["id"] == created["id"]

    def test_get_missing_returns_none(self, db_path, user_db):
        from shelfmark.watchlist.db import get_watchlist_entry

        assert get_watchlist_entry(db_path, 99999) is None

    def test_get_by_provider(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import (
            add_watchlist_entry,
            get_watchlist_entry_by_provider,
        )

        created = add_watchlist_entry(db_path, alice["id"], _book())
        found = get_watchlist_entry_by_provider(
            db_path, alice["id"], "hardcover", "hc-001"
        )
        assert found is not None
        assert found["id"] == created["id"]

    def test_get_by_provider_returns_none_for_removed(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import (
            add_watchlist_entry,
            get_watchlist_entry_by_provider,
            remove_watchlist_entry,
        )

        entry = add_watchlist_entry(db_path, alice["id"], _book())
        remove_watchlist_entry(db_path, entry["id"], alice["id"])

        found = get_watchlist_entry_by_provider(
            db_path, alice["id"], "hardcover", "hc-001"
        )
        assert found is None

    def test_get_by_provider_is_user_scoped(self, db_path, user_db, alice, bob):
        from shelfmark.watchlist.db import (
            add_watchlist_entry,
            get_watchlist_entry_by_provider,
        )

        add_watchlist_entry(db_path, alice["id"], _book())
        found = get_watchlist_entry_by_provider(db_path, bob["id"], "hardcover", "hc-001")
        assert found is None


# ---------------------------------------------------------------------------
# remove_watchlist_entry
# ---------------------------------------------------------------------------


class TestRemoveWatchlistEntry:
    def test_remove_sets_status_removed(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import (
            add_watchlist_entry,
            get_watchlist_entry,
            remove_watchlist_entry,
        )

        entry = add_watchlist_entry(db_path, alice["id"], _book())
        removed = remove_watchlist_entry(db_path, entry["id"], alice["id"])
        assert removed is True
        fetched = get_watchlist_entry(db_path, entry["id"])
        assert fetched["status"] == "removed"

    def test_remove_returns_false_for_missing_entry(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import remove_watchlist_entry

        assert remove_watchlist_entry(db_path, 99999, alice["id"]) is False

    def test_remove_returns_false_for_wrong_user(self, db_path, user_db, alice, bob):
        from shelfmark.watchlist.db import add_watchlist_entry, remove_watchlist_entry

        entry = add_watchlist_entry(db_path, alice["id"], _book())
        result = remove_watchlist_entry(db_path, entry["id"], bob["id"])
        assert result is False

    def test_remove_is_idempotent(self, db_path, user_db, alice):
        """Removing an already-removed entry returns False (no-op)."""
        from shelfmark.watchlist.db import add_watchlist_entry, remove_watchlist_entry

        entry = add_watchlist_entry(db_path, alice["id"], _book())
        remove_watchlist_entry(db_path, entry["id"], alice["id"])
        second = remove_watchlist_entry(db_path, entry["id"], alice["id"])
        assert second is False


# ---------------------------------------------------------------------------
# mark_watchlist_entry_requested
# ---------------------------------------------------------------------------


class TestMarkWatchlistEntryRequested:
    def test_mark_requested_transitions_status(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import add_watchlist_entry, mark_watchlist_entry_requested

        # Create a real download_request row so the FK constraint is satisfied.
        req = user_db.create_request(
            user_id=alice["id"],
            content_type="ebook",
            request_level="book",
            policy_mode="request_book",
            book_data={"title": "The Midnight Library", "author": "Matt Haig"},
        )
        entry = add_watchlist_entry(db_path, alice["id"], _book())
        updated = mark_watchlist_entry_requested(db_path, entry["id"], request_id=req["id"])
        assert updated["status"] == "requested"
        assert updated["request_id"] == req["id"]

    def test_mark_requested_raises_for_missing_entry(self, db_path, user_db):
        from shelfmark.watchlist.db import mark_watchlist_entry_requested

        with pytest.raises(ValueError, match="not found"):
            mark_watchlist_entry_requested(db_path, 99999, request_id=1)

    def test_mark_requested_raises_for_removed_entry(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import (
            add_watchlist_entry,
            mark_watchlist_entry_requested,
            remove_watchlist_entry,
        )

        entry = add_watchlist_entry(db_path, alice["id"], _book())
        remove_watchlist_entry(db_path, entry["id"], alice["id"])

        with pytest.raises(ValueError, match="removed"):
            mark_watchlist_entry_requested(db_path, entry["id"], request_id=1)


# ---------------------------------------------------------------------------
# update_watchlist_note
# ---------------------------------------------------------------------------


class TestUpdateWatchlistNote:
    def test_update_note(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import add_watchlist_entry, update_watchlist_note

        entry = add_watchlist_entry(db_path, alice["id"], _book())
        updated = update_watchlist_note(db_path, entry["id"], alice["id"], "Wait for paperback")
        assert updated["note"] == "Wait for paperback"

    def test_clear_note(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import add_watchlist_entry, update_watchlist_note

        entry = add_watchlist_entry(db_path, alice["id"], _book(), note="Some note")
        updated = update_watchlist_note(db_path, entry["id"], alice["id"], None)
        assert updated["note"] is None

    def test_update_note_raises_for_missing_entry(self, db_path, user_db, alice):
        from shelfmark.watchlist.db import update_watchlist_note

        with pytest.raises(ValueError, match="not found"):
            update_watchlist_note(db_path, 99999, alice["id"], "note")

    def test_update_note_raises_for_wrong_user(self, db_path, user_db, alice, bob):
        from shelfmark.watchlist.db import add_watchlist_entry, update_watchlist_note

        entry = add_watchlist_entry(db_path, alice["id"], _book())
        with pytest.raises(ValueError, match="not found"):
            update_watchlist_note(db_path, entry["id"], bob["id"], "sneaky note")
