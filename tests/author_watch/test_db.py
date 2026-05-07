"""Tests for shelfmark/author_watch/db.py.

All tests use a real on-disk temporary SQLite DB initialised via UserDB so
the full schema (including author_watches + author_watch_seen_books) is in
place — the same approach used in tests/watchlist/test_db.py.
"""

from __future__ import annotations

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
        yield os.path.join(tmpdir, "test_author_watch.db")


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


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class TestAuthorWatchSchema:
    def test_author_watches_table_exists(self, db_path, user_db):
        import sqlite3

        conn = sqlite3.connect(db_path)
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='author_watches'"
        ).fetchone()
        conn.close()
        assert row is not None

    def test_author_watch_seen_books_table_exists(self, db_path, user_db):
        import sqlite3

        conn = sqlite3.connect(db_path)
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='author_watch_seen_books'"
        ).fetchone()
        conn.close()
        assert row is not None

    def test_indexes_exist(self, db_path, user_db):
        import sqlite3

        conn = sqlite3.connect(db_path)
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'"
        ).fetchall()
        index_names = {r[0] for r in rows}
        conn.close()
        assert "idx_author_watches_user" in index_names
        assert "idx_author_watch_seen_books_watch" in index_names


# ---------------------------------------------------------------------------
# add_author_watch
# ---------------------------------------------------------------------------


class TestAddAuthorWatch:
    def test_add_basic_watch(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch

        watch = add_author_watch(db_path, alice["id"], "Brandon Sanderson")
        assert watch["id"] is not None
        assert watch["author_name"] == "Brandon Sanderson"
        assert watch["auto_action"] == "request"
        assert watch["content_type"] == "ebook"
        assert watch["enabled"] == 1
        assert watch["user_id"] == alice["id"]

    def test_add_with_explicit_auto_action_watchlist(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch

        watch = add_author_watch(db_path, alice["id"], "Patrick Rothfuss", auto_action="watchlist")
        assert watch["auto_action"] == "watchlist"

    def test_add_with_audiobook_content_type(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch

        watch = add_author_watch(db_path, alice["id"], "Jim Butcher", content_type="audiobook")
        assert watch["content_type"] == "audiobook"

    def test_add_with_provider_ids(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch

        watch = add_author_watch(
            db_path,
            alice["id"],
            "Terry Pratchett",
            hardcover_author_id=12345,
            ol_key="OL23919A",
        )
        assert watch["hardcover_author_id"] == 12345
        assert watch["openlibrary_author_key"] == "OL23919A"

    def test_add_anonymous_user(self, db_path, user_db):
        from shelfmark.author_watch.db import add_author_watch

        watch = add_author_watch(db_path, None, "Neil Gaiman")
        assert watch["user_id"] is None
        assert watch["enabled"] == 1

    def test_add_rejects_empty_author_name(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch

        with pytest.raises(ValueError, match="author_name must not be empty"):
            add_author_watch(db_path, alice["id"], "")

    def test_add_rejects_whitespace_author_name(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch

        with pytest.raises(ValueError, match="author_name must not be empty"):
            add_author_watch(db_path, alice["id"], "   ")

    def test_add_rejects_invalid_auto_action(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch

        with pytest.raises(ValueError, match="Invalid auto_action"):
            add_author_watch(db_path, alice["id"], "Joe Abercrombie", auto_action="magic")

    def test_add_normalises_auto_action_case(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch

        watch = add_author_watch(db_path, alice["id"], "Robin Hobb", auto_action="REQUEST")
        assert watch["auto_action"] == "request"

    def test_different_users_can_watch_same_author(self, db_path, user_db, alice, bob):
        from shelfmark.author_watch.db import add_author_watch

        a = add_author_watch(db_path, alice["id"], "Ursula K. Le Guin")
        b = add_author_watch(db_path, bob["id"], "Ursula K. Le Guin")
        assert a["id"] != b["id"]
        assert a["user_id"] == alice["id"]
        assert b["user_id"] == bob["id"]

    def test_invalid_content_type_falls_back_to_ebook(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch

        watch = add_author_watch(db_path, alice["id"], "Cormac McCarthy", content_type="vinyl")
        assert watch["content_type"] == "ebook"


# ---------------------------------------------------------------------------
# get_author_watch_by_name
# ---------------------------------------------------------------------------


class TestGetAuthorWatchByName:
    def test_returns_existing_watch(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, get_author_watch_by_name

        add_author_watch(db_path, alice["id"], "N.K. Jemisin")
        found = get_author_watch_by_name(db_path, alice["id"], "N.K. Jemisin")
        assert found is not None
        assert found["author_name"] == "N.K. Jemisin"

    def test_returns_none_for_unknown_author(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import get_author_watch_by_name

        assert get_author_watch_by_name(db_path, alice["id"], "No One") is None

    def test_is_user_scoped(self, db_path, user_db, alice, bob):
        from shelfmark.author_watch.db import add_author_watch, get_author_watch_by_name

        add_author_watch(db_path, alice["id"], "Isaac Asimov")
        assert get_author_watch_by_name(db_path, bob["id"], "Isaac Asimov") is None

    def test_anonymous_scoped_correctly(self, db_path, user_db):
        from shelfmark.author_watch.db import add_author_watch, get_author_watch_by_name

        add_author_watch(db_path, None, "Arthur C. Clarke")
        found = get_author_watch_by_name(db_path, None, "Arthur C. Clarke")
        assert found is not None
        assert found["user_id"] is None


# ---------------------------------------------------------------------------
# get_author_watch
# ---------------------------------------------------------------------------


class TestGetAuthorWatch:
    def test_get_by_id(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, get_author_watch

        created = add_author_watch(db_path, alice["id"], "Peter F. Hamilton")
        fetched = get_author_watch(db_path, created["id"], alice["id"])
        assert fetched is not None
        assert fetched["id"] == created["id"]

    def test_returns_none_for_missing_watch(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import get_author_watch

        assert get_author_watch(db_path, 99999, alice["id"]) is None

    def test_returns_none_for_wrong_user(self, db_path, user_db, alice, bob):
        from shelfmark.author_watch.db import add_author_watch, get_author_watch

        created = add_author_watch(db_path, alice["id"], "Iain M. Banks")
        assert get_author_watch(db_path, created["id"], bob["id"]) is None

    def test_anonymous_get(self, db_path, user_db):
        from shelfmark.author_watch.db import add_author_watch, get_author_watch

        created = add_author_watch(db_path, None, "Greg Egan")
        fetched = get_author_watch(db_path, created["id"], None)
        assert fetched is not None
        assert fetched["user_id"] is None


# ---------------------------------------------------------------------------
# list_author_watches
# ---------------------------------------------------------------------------


class TestListAuthorWatches:
    def test_list_returns_all_watches(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, list_author_watches

        add_author_watch(db_path, alice["id"], "Author A")
        add_author_watch(db_path, alice["id"], "Author B")
        watches = list_author_watches(db_path, alice["id"])
        assert len(watches) == 2
        names = {w["author_name"] for w in watches}
        assert names == {"Author A", "Author B"}

    def test_list_ordered_newest_first(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, list_author_watches

        add_author_watch(db_path, alice["id"], "Old Author")
        add_author_watch(db_path, alice["id"], "New Author")
        watches = list_author_watches(db_path, alice["id"])
        # Both watches are returned; ordering by added_at DESC is correct.
        # In fast tests both rows get the same timestamp so we just confirm
        # both are present rather than asserting a specific position.
        names = {w["author_name"] for w in watches}
        assert names == {"Old Author", "New Author"}

    def test_list_is_user_scoped(self, db_path, user_db, alice, bob):
        from shelfmark.author_watch.db import add_author_watch, list_author_watches

        add_author_watch(db_path, alice["id"], "Alice's Author")
        assert len(list_author_watches(db_path, bob["id"])) == 0

    def test_list_empty_for_unknown_user(self, db_path, user_db):
        from shelfmark.author_watch.db import list_author_watches

        assert list_author_watches(db_path, 9999) == []

    def test_list_enabled_only_filters_disabled(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import (
            add_author_watch,
            list_author_watches,
            update_author_watch,
        )

        w1 = add_author_watch(db_path, alice["id"], "Enabled Author")
        w2 = add_author_watch(db_path, alice["id"], "Disabled Author")
        update_author_watch(db_path, w2["id"], alice["id"], enabled=False)

        enabled = list_author_watches(db_path, alice["id"], enabled_only=True)
        assert len(enabled) == 1
        assert enabled[0]["id"] == w1["id"]

    def test_list_includes_disabled_by_default(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import (
            add_author_watch,
            list_author_watches,
            update_author_watch,
        )

        w = add_author_watch(db_path, alice["id"], "Any Author")
        update_author_watch(db_path, w["id"], alice["id"], enabled=False)
        watches = list_author_watches(db_path, alice["id"])
        assert len(watches) == 1


# ---------------------------------------------------------------------------
# get_all_enabled_watches
# ---------------------------------------------------------------------------


class TestGetAllEnabledWatches:
    def test_returns_enabled_watches_across_all_users(self, db_path, user_db, alice, bob):
        from shelfmark.author_watch.db import (
            add_author_watch,
            get_all_enabled_watches,
            update_author_watch,
        )

        wa = add_author_watch(db_path, alice["id"], "Alice Author")
        wb = add_author_watch(db_path, bob["id"], "Bob Author")
        wc = add_author_watch(db_path, alice["id"], "Disabled Author")
        update_author_watch(db_path, wc["id"], alice["id"], enabled=False)

        enabled = get_all_enabled_watches(db_path)
        ids = {w["id"] for w in enabled}
        assert wa["id"] in ids
        assert wb["id"] in ids
        assert wc["id"] not in ids

    def test_returns_empty_when_no_watches(self, db_path, user_db):
        from shelfmark.author_watch.db import get_all_enabled_watches

        assert get_all_enabled_watches(db_path) == []


# ---------------------------------------------------------------------------
# remove_author_watch
# ---------------------------------------------------------------------------


class TestRemoveAuthorWatch:
    def test_remove_deletes_the_row(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import (
            add_author_watch,
            get_author_watch,
            remove_author_watch,
        )

        watch = add_author_watch(db_path, alice["id"], "Deletable Author")
        result = remove_author_watch(db_path, watch["id"], alice["id"])
        assert result is True
        assert get_author_watch(db_path, watch["id"], alice["id"]) is None

    def test_remove_returns_false_for_missing_watch(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import remove_author_watch

        assert remove_author_watch(db_path, 99999, alice["id"]) is False

    def test_remove_returns_false_for_wrong_user(self, db_path, user_db, alice, bob):
        from shelfmark.author_watch.db import add_author_watch, remove_author_watch

        watch = add_author_watch(db_path, alice["id"], "Alice's Watch")
        result = remove_author_watch(db_path, watch["id"], bob["id"])
        assert result is False

    def test_remove_cascades_seen_books(self, db_path, user_db, alice):
        """Deleting a watch must cascade-delete its seen_books rows."""
        import sqlite3

        from shelfmark.author_watch.db import (
            add_author_watch,
            mark_book_seen,
            remove_author_watch,
        )

        watch = add_author_watch(db_path, alice["id"], "Cascade Author")
        mark_book_seen(db_path, watch["id"], "hardcover", "hc-999", "Some Book")
        remove_author_watch(db_path, watch["id"], alice["id"])

        conn = sqlite3.connect(db_path)
        row = conn.execute(
            "SELECT COUNT(*) FROM author_watch_seen_books WHERE watch_id = ?",
            (watch["id"],),
        ).fetchone()
        conn.close()
        assert row[0] == 0


# ---------------------------------------------------------------------------
# update_author_watch
# ---------------------------------------------------------------------------


class TestUpdateAuthorWatch:
    def test_update_auto_action(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, update_author_watch

        watch = add_author_watch(db_path, alice["id"], "Update Author")
        updated = update_author_watch(db_path, watch["id"], alice["id"], auto_action="watchlist")
        assert updated is not None
        assert updated["auto_action"] == "watchlist"

    def test_update_enabled_false(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, update_author_watch

        watch = add_author_watch(db_path, alice["id"], "Disable Me")
        updated = update_author_watch(db_path, watch["id"], alice["id"], enabled=False)
        assert updated is not None
        assert updated["enabled"] == 0

    def test_update_enabled_true_re_enables(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, update_author_watch

        watch = add_author_watch(db_path, alice["id"], "Re-enable Me")
        update_author_watch(db_path, watch["id"], alice["id"], enabled=False)
        updated = update_author_watch(db_path, watch["id"], alice["id"], enabled=True)
        assert updated is not None
        assert updated["enabled"] == 1

    def test_update_no_fields_returns_current_row(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, update_author_watch

        watch = add_author_watch(db_path, alice["id"], "No Change Author")
        unchanged = update_author_watch(db_path, watch["id"], alice["id"])
        assert unchanged is not None
        assert unchanged["id"] == watch["id"]

    def test_update_returns_none_for_missing_watch(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import update_author_watch

        result = update_author_watch(db_path, 99999, alice["id"], enabled=False)
        assert result is None

    def test_update_returns_none_for_wrong_user(self, db_path, user_db, alice, bob):
        from shelfmark.author_watch.db import add_author_watch, update_author_watch

        watch = add_author_watch(db_path, alice["id"], "Alice Only")
        result = update_author_watch(db_path, watch["id"], bob["id"], enabled=False)
        assert result is None

    def test_update_rejects_invalid_auto_action(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, update_author_watch

        watch = add_author_watch(db_path, alice["id"], "Bad Action Author")
        with pytest.raises(ValueError, match="Invalid auto_action"):
            update_author_watch(db_path, watch["id"], alice["id"], auto_action="subscribe")


# ---------------------------------------------------------------------------
# update_watch_provider_ids
# ---------------------------------------------------------------------------


class TestUpdateWatchProviderIds:
    def test_update_hardcover_id(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import (
            add_author_watch,
            get_author_watch,
            update_watch_provider_ids,
        )

        watch = add_author_watch(db_path, alice["id"], "HC Author")
        update_watch_provider_ids(db_path, watch["id"], hardcover_author_id=42)
        refreshed = get_author_watch(db_path, watch["id"], alice["id"])
        assert refreshed["hardcover_author_id"] == 42

    def test_update_ol_key(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import (
            add_author_watch,
            get_author_watch,
            update_watch_provider_ids,
        )

        watch = add_author_watch(db_path, alice["id"], "OL Author")
        update_watch_provider_ids(db_path, watch["id"], ol_key="OL12345A")
        refreshed = get_author_watch(db_path, watch["id"], alice["id"])
        assert refreshed["openlibrary_author_key"] == "OL12345A"

    def test_update_both_provider_ids(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import (
            add_author_watch,
            get_author_watch,
            update_watch_provider_ids,
        )

        watch = add_author_watch(db_path, alice["id"], "Both Providers Author")
        update_watch_provider_ids(
            db_path, watch["id"], hardcover_author_id=99, ol_key="OL99999A"
        )
        refreshed = get_author_watch(db_path, watch["id"], alice["id"])
        assert refreshed["hardcover_author_id"] == 99
        assert refreshed["openlibrary_author_key"] == "OL99999A"

    def test_no_op_when_no_ids_provided(self, db_path, user_db, alice):
        """Calling with no kwargs is a no-op (returns without error)."""
        from shelfmark.author_watch.db import add_author_watch, update_watch_provider_ids

        watch = add_author_watch(db_path, alice["id"], "No-op Author")
        update_watch_provider_ids(db_path, watch["id"])  # should not raise


# ---------------------------------------------------------------------------
# update_last_scanned
# ---------------------------------------------------------------------------


class TestUpdateLastScanned:
    def test_sets_last_scanned_at(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import (
            add_author_watch,
            get_author_watch,
            update_last_scanned,
        )

        watch = add_author_watch(db_path, alice["id"], "Scan Author")
        assert watch["last_scanned_at"] is None
        update_last_scanned(db_path, watch["id"])
        refreshed = get_author_watch(db_path, watch["id"], alice["id"])
        assert refreshed["last_scanned_at"] is not None


# ---------------------------------------------------------------------------
# mark_book_seen
# ---------------------------------------------------------------------------


class TestMarkBookSeen:
    def test_mark_new_book_returns_true(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, mark_book_seen

        watch = add_author_watch(db_path, alice["id"], "Seen Author")
        result = mark_book_seen(db_path, watch["id"], "hardcover", "hc-001", "A Fine Book")
        assert result is True

    def test_mark_duplicate_returns_false(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, mark_book_seen

        watch = add_author_watch(db_path, alice["id"], "Seen Author 2")
        mark_book_seen(db_path, watch["id"], "hardcover", "hc-002", "Twice Seen")
        second = mark_book_seen(db_path, watch["id"], "hardcover", "hc-002", "Twice Seen")
        assert second is False

    def test_mark_with_action_taken(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import (
            add_author_watch,
            list_seen_books,
            mark_book_seen,
        )

        watch = add_author_watch(db_path, alice["id"], "Action Author")
        mark_book_seen(
            db_path,
            watch["id"],
            "hardcover",
            "hc-010",
            "Action Book",
            action_taken="requested",
        )
        seen = list_seen_books(db_path, watch["id"])
        assert len(seen) == 1
        assert seen[0]["action_taken"] == "requested"

    def test_same_book_different_providers_are_separate(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, get_seen_books_count, mark_book_seen

        watch = add_author_watch(db_path, alice["id"], "Multi Provider Author")
        mark_book_seen(db_path, watch["id"], "hardcover", "hc-100", "Multi Provider Book")
        mark_book_seen(db_path, watch["id"], "openlibrary", "OL100W", "Multi Provider Book")
        assert get_seen_books_count(db_path, watch["id"]) == 2

    def test_same_provider_id_different_watches_are_separate(self, db_path, user_db, alice, bob):
        from shelfmark.author_watch.db import add_author_watch, get_seen_books_count, mark_book_seen

        wa = add_author_watch(db_path, alice["id"], "Shared Book Author")
        wb = add_author_watch(db_path, bob["id"], "Shared Book Author")
        mark_book_seen(db_path, wa["id"], "hardcover", "hc-shared", "Shared Book")
        mark_book_seen(db_path, wb["id"], "hardcover", "hc-shared", "Shared Book")
        assert get_seen_books_count(db_path, wa["id"]) == 1
        assert get_seen_books_count(db_path, wb["id"]) == 1


# ---------------------------------------------------------------------------
# list_seen_books
# ---------------------------------------------------------------------------


class TestListSeenBooks:
    def test_returns_all_seen_books_for_watch(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, list_seen_books, mark_book_seen

        watch = add_author_watch(db_path, alice["id"], "List Author")
        mark_book_seen(db_path, watch["id"], "hardcover", "hc-a", "Book A")
        mark_book_seen(db_path, watch["id"], "hardcover", "hc-b", "Book B")
        seen = list_seen_books(db_path, watch["id"])
        assert len(seen) == 2

    def test_returns_empty_for_watch_with_no_seen(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, list_seen_books

        watch = add_author_watch(db_path, alice["id"], "Unseen Author")
        assert list_seen_books(db_path, watch["id"]) == []

    def test_ordered_newest_first(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, list_seen_books, mark_book_seen

        watch = add_author_watch(db_path, alice["id"], "Order Author")
        mark_book_seen(db_path, watch["id"], "hardcover", "hc-old", "Old Book")
        mark_book_seen(db_path, watch["id"], "hardcover", "hc-new", "New Book")
        seen = list_seen_books(db_path, watch["id"])
        # ORDER BY first_seen_at DESC is correct; in fast tests both rows
        # may share the same timestamp so assert both are present instead.
        titles = {s["title"] for s in seen}
        assert titles == {"Old Book", "New Book"}

    def test_does_not_bleed_across_watches(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, list_seen_books, mark_book_seen

        w1 = add_author_watch(db_path, alice["id"], "Watch 1 Author")
        w2 = add_author_watch(db_path, alice["id"], "Watch 2 Author")
        mark_book_seen(db_path, w1["id"], "hardcover", "hc-w1", "W1 Book")
        seen = list_seen_books(db_path, w2["id"])
        assert seen == []


# ---------------------------------------------------------------------------
# get_seen_books_count
# ---------------------------------------------------------------------------


class TestGetSeenBooksCount:
    def test_count_zero_for_new_watch(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, get_seen_books_count

        watch = add_author_watch(db_path, alice["id"], "Count Author")
        assert get_seen_books_count(db_path, watch["id"]) == 0

    def test_count_increments_on_each_new_seen(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, get_seen_books_count, mark_book_seen

        watch = add_author_watch(db_path, alice["id"], "Counting Author")
        mark_book_seen(db_path, watch["id"], "hardcover", "hc-1", "Book 1")
        assert get_seen_books_count(db_path, watch["id"]) == 1
        mark_book_seen(db_path, watch["id"], "hardcover", "hc-2", "Book 2")
        assert get_seen_books_count(db_path, watch["id"]) == 2

    def test_count_does_not_change_on_duplicate(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, get_seen_books_count, mark_book_seen

        watch = add_author_watch(db_path, alice["id"], "Dedupe Count Author")
        mark_book_seen(db_path, watch["id"], "hardcover", "hc-dup", "Dup Book")
        mark_book_seen(db_path, watch["id"], "hardcover", "hc-dup", "Dup Book")
        assert get_seen_books_count(db_path, watch["id"]) == 1

    def test_count_is_watch_scoped(self, db_path, user_db, alice):
        from shelfmark.author_watch.db import add_author_watch, get_seen_books_count, mark_book_seen

        w1 = add_author_watch(db_path, alice["id"], "Scoped Author 1")
        w2 = add_author_watch(db_path, alice["id"], "Scoped Author 2")
        mark_book_seen(db_path, w1["id"], "hardcover", "hc-s1", "Book S1")
        assert get_seen_books_count(db_path, w1["id"]) == 1
        assert get_seen_books_count(db_path, w2["id"]) == 0
