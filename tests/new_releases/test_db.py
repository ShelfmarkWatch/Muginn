"""Tests for shelfmark/new_releases/db.py.

All tests use a real on-disk temporary SQLite DB initialised via UserDB so
the full schema (including all New Releases tables) is in place — matching
the pattern used in tests/watchlist/test_db.py.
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
        yield os.path.join(tmpdir, "test_new_releases.db")


@pytest.fixture
def user_db(db_path):
    """Initialised UserDB instance — creates all tables including New Releases."""
    from shelfmark.core.user_db import UserDB

    db = UserDB(db_path)
    db.initialize()
    return db


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class TestNewReleasesSchema:
    def test_all_tables_exist(self, db_path, user_db):
        import sqlite3

        conn = sqlite3.connect(db_path)
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        conn.close()
        assert "tracked_authors" in tables
        assert "release_candidates" in tables
        assert "release_matches" in tables
        assert "release_scan_runs" in tables

    def test_indexes_exist(self, db_path, user_db):
        import sqlite3

        conn = sqlite3.connect(db_path)
        indexes = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }
        conn.close()
        assert "idx_tracked_authors_follow_state" in indexes
        assert "idx_release_candidates_status" in indexes
        assert "idx_release_candidates_last_seen_at" in indexes
        assert "idx_release_matches_candidate" in indexes


# ---------------------------------------------------------------------------
# upsert_tracked_author
# ---------------------------------------------------------------------------


class TestUpsertTrackedAuthor:
    def test_insert_new_author(self, db_path, user_db):
        from shelfmark.new_releases.db import upsert_tracked_author

        author = upsert_tracked_author(db_path, "Brandon Sanderson", owned_book_count=12)
        assert author["id"] is not None
        assert author["name"] == "Brandon Sanderson"
        assert author["owned_book_count"] == 12
        assert author["follow_state"] == "active"
        assert author["hardcover_author_id"] is None

    def test_upsert_updates_owned_count(self, db_path, user_db):
        from shelfmark.new_releases.db import upsert_tracked_author

        upsert_tracked_author(db_path, "Ursula K. Le Guin", owned_book_count=3)
        updated = upsert_tracked_author(db_path, "Ursula K. Le Guin", owned_book_count=5)
        assert updated["owned_book_count"] == 5

    def test_upsert_preserves_existing_provider_ids(self, db_path, user_db):
        from shelfmark.new_releases.db import upsert_tracked_author, update_author_provider_ids

        author = upsert_tracked_author(db_path, "Terry Pratchett")
        update_author_provider_ids(db_path, author["id"], hardcover_author_id=42)

        # Re-upsert without providing a hardcover_author_id — should not clear it
        refreshed = upsert_tracked_author(db_path, "Terry Pratchett", owned_book_count=20)
        assert refreshed["hardcover_author_id"] == 42

    def test_upsert_overwrites_provider_id_when_supplied(self, db_path, user_db):
        from shelfmark.new_releases.db import upsert_tracked_author

        upsert_tracked_author(db_path, "Neil Gaiman", hardcover_author_id=10)
        updated = upsert_tracked_author(db_path, "Neil Gaiman", hardcover_author_id=99)
        assert updated["hardcover_author_id"] == 99

    def test_insert_with_both_provider_ids(self, db_path, user_db):
        from shelfmark.new_releases.db import upsert_tracked_author

        author = upsert_tracked_author(
            db_path,
            "Robin Hobb",
            hardcover_author_id=7,
            openlibrary_author_key="/authors/OL12345A",
        )
        assert author["hardcover_author_id"] == 7
        assert author["openlibrary_author_key"] == "/authors/OL12345A"

    def test_unique_name_constraint(self, db_path, user_db):
        from shelfmark.new_releases.db import upsert_tracked_author

        a = upsert_tracked_author(db_path, "Patrick Rothfuss")
        b = upsert_tracked_author(db_path, "Patrick Rothfuss")
        assert a["id"] == b["id"]


# ---------------------------------------------------------------------------
# list_tracked_authors
# ---------------------------------------------------------------------------


class TestListTrackedAuthors:
    def test_list_returns_active_authors(self, db_path, user_db):
        from shelfmark.new_releases.db import upsert_tracked_author, list_tracked_authors

        upsert_tracked_author(db_path, "Author A")
        upsert_tracked_author(db_path, "Author B")
        authors = list_tracked_authors(db_path)
        names = {a["name"] for a in authors}
        assert {"Author A", "Author B"} == names

    def test_list_excludes_ignored_authors(self, db_path, user_db):
        from shelfmark.new_releases.db import (
            upsert_tracked_author,
            list_tracked_authors,
            set_author_follow_state,
        )

        a = upsert_tracked_author(db_path, "Active Author")
        b = upsert_tracked_author(db_path, "Ignored Author")
        set_author_follow_state(db_path, b["id"], "ignored")

        authors = list_tracked_authors(db_path)
        names = {x["name"] for x in authors}
        assert "Active Author" in names
        assert "Ignored Author" not in names

    def test_due_only_returns_never_scanned(self, db_path, user_db):
        from shelfmark.new_releases.db import upsert_tracked_author, list_tracked_authors

        upsert_tracked_author(db_path, "Never Scanned")
        due = list_tracked_authors(db_path, due_only=True)
        names = {a["name"] for a in due}
        assert "Never Scanned" in names

    def test_due_only_excludes_future_scheduled(self, db_path, user_db):
        import sqlite3
        from shelfmark.new_releases.db import upsert_tracked_author, list_tracked_authors

        author = upsert_tracked_author(db_path, "Just Scanned")
        # Manually set next_scan_due_at far in the future
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE tracked_authors SET next_scan_due_at = datetime('now', '+100 days') WHERE id = ?",
            (author["id"],),
        )
        conn.commit()
        conn.close()

        due = list_tracked_authors(db_path, due_only=True)
        names = {a["name"] for a in due}
        assert "Just Scanned" not in names


# ---------------------------------------------------------------------------
# set_author_follow_state / update_author_scan_times / update_author_provider_ids
# ---------------------------------------------------------------------------


class TestAuthorHelpers:
    def test_set_follow_state_to_ignored(self, db_path, user_db):
        from shelfmark.new_releases.db import upsert_tracked_author, set_author_follow_state, get_tracked_author

        author = upsert_tracked_author(db_path, "Ignored Writer")
        result = set_author_follow_state(db_path, author["id"], "ignored")
        assert result is True
        updated = get_tracked_author(db_path, author["id"])
        assert updated["follow_state"] == "ignored"

    def test_set_follow_state_returns_false_for_missing(self, db_path, user_db):
        from shelfmark.new_releases.db import set_author_follow_state

        assert set_author_follow_state(db_path, 99999, "ignored") is False

    def test_set_follow_state_rejects_invalid(self, db_path, user_db):
        from shelfmark.new_releases.db import upsert_tracked_author, set_author_follow_state

        author = upsert_tracked_author(db_path, "Test Author")
        with pytest.raises(ValueError, match="Invalid follow_state"):
            set_author_follow_state(db_path, author["id"], "banned")

    def test_update_scan_times_sets_next_due(self, db_path, user_db):
        import sqlite3
        from shelfmark.new_releases.db import upsert_tracked_author, update_author_scan_times

        author = upsert_tracked_author(db_path, "Scanned Author")
        update_author_scan_times(db_path, author["id"], interval_hours=24)

        conn = sqlite3.connect(db_path)
        row = conn.execute(
            "SELECT last_scanned_at, next_scan_due_at FROM tracked_authors WHERE id = ?",
            (author["id"],),
        ).fetchone()
        conn.close()
        assert row[0] is not None  # last_scanned_at set
        assert row[1] is not None  # next_scan_due_at set

    def test_update_provider_ids(self, db_path, user_db):
        from shelfmark.new_releases.db import upsert_tracked_author, update_author_provider_ids, get_tracked_author

        author = upsert_tracked_author(db_path, "Known Author")
        update_author_provider_ids(
            db_path,
            author["id"],
            hardcover_author_id=555,
            openlibrary_author_key="/authors/OL555A",
        )
        updated = get_tracked_author(db_path, author["id"])
        assert updated["hardcover_author_id"] == 555
        assert updated["openlibrary_author_key"] == "/authors/OL555A"


# ---------------------------------------------------------------------------
# upsert_release_candidate
# ---------------------------------------------------------------------------


class TestUpsertReleaseCandidate:
    def test_insert_new_candidate(self, db_path, user_db):
        from shelfmark.new_releases.db import upsert_tracked_author, upsert_release_candidate

        author = upsert_tracked_author(db_path, "Ann Leckie")
        cand = upsert_release_candidate(
            db_path,
            author["id"],
            "hardcover",
            "hc-100",
            title="Translation State",
            author="Ann Leckie",
            release_date="2023-06-06",
            confidence_score=80,
            confidence_band="high",
            reason_json=["exact_author_match"],
            book_data={"title": "Translation State", "author": "Ann Leckie"},
        )
        assert cand["id"] is not None
        assert cand["title"] == "Translation State"
        assert cand["status"] == "new"
        assert cand["confidence_score"] == 80
        assert cand["confidence_band"] == "high"
        assert cand["reason_json"] == ["exact_author_match"]
        assert isinstance(cand["book_data"], dict)

    def test_upsert_updates_metadata_but_preserves_status(self, db_path, user_db):
        from shelfmark.new_releases.db import (
            upsert_tracked_author,
            upsert_release_candidate,
            update_candidate_status,
        )

        author = upsert_tracked_author(db_path, "Becky Chambers")
        upsert_release_candidate(
            db_path, author["id"], "hardcover", "hc-200",
            title="Old Title", confidence_score=50, confidence_band="possible",
        )
        update_candidate_status(db_path,
            upsert_release_candidate(
                db_path, author["id"], "hardcover", "hc-200",
                title="Old Title", confidence_score=50, confidence_band="possible",
            )["id"],
            "seen",
        )
        # Re-upsert with updated title/score
        updated = upsert_release_candidate(
            db_path, author["id"], "hardcover", "hc-200",
            title="New Title", confidence_score=75, confidence_band="high",
        )
        assert updated["title"] == "New Title"
        assert updated["confidence_score"] == 75
        # Status should remain "seen" — upsert must not reset it
        assert updated["status"] == "seen"

    def test_upsert_unique_per_author_provider(self, db_path, user_db):
        from shelfmark.new_releases.db import upsert_tracked_author, upsert_release_candidate

        author = upsert_tracked_author(db_path, "Liu Cixin")
        c1 = upsert_release_candidate(
            db_path, author["id"], "hardcover", "hc-300", title="Book One"
        )
        c2 = upsert_release_candidate(
            db_path, author["id"], "hardcover", "hc-300", title="Book One Updated"
        )
        assert c1["id"] == c2["id"]

    def test_insert_defaults(self, db_path, user_db):
        from shelfmark.new_releases.db import upsert_tracked_author, upsert_release_candidate

        author = upsert_tracked_author(db_path, "Default Author")
        cand = upsert_release_candidate(
            db_path, author["id"], "openlibrary", "ol-999", title="Minimal Book"
        )
        assert cand["status"] == "new"
        assert cand["confidence_score"] == 0
        assert cand["confidence_band"] == "low"
        assert cand["reason_json"] == []
        assert cand["book_data"] == {}


# ---------------------------------------------------------------------------
# get_unread_count
# ---------------------------------------------------------------------------


class TestGetUnreadCount:
    def test_count_zero_initially(self, db_path, user_db):
        from shelfmark.new_releases.db import get_unread_count

        assert get_unread_count(db_path) == 0

    def test_count_increments_on_new_candidate(self, db_path, user_db):
        from shelfmark.new_releases.db import (
            upsert_tracked_author,
            upsert_release_candidate,
            get_unread_count,
        )

        author = upsert_tracked_author(db_path, "Count Author")
        upsert_release_candidate(
            db_path, author["id"], "hardcover", "hc-c1",
            title="Book A", confidence_score=60,
        )
        assert get_unread_count(db_path) == 1

    def test_count_excludes_dismissed(self, db_path, user_db):
        from shelfmark.new_releases.db import (
            upsert_tracked_author,
            upsert_release_candidate,
            update_candidate_status,
            get_unread_count,
        )

        author = upsert_tracked_author(db_path, "Dismissed Author")
        cand = upsert_release_candidate(
            db_path, author["id"], "hardcover", "hc-d1", title="Dismissed Book"
        )
        update_candidate_status(db_path, cand["id"], "dismissed")
        assert get_unread_count(db_path) == 0

    def test_count_respects_min_confidence(self, db_path, user_db):
        from shelfmark.new_releases.db import (
            upsert_tracked_author,
            upsert_release_candidate,
            get_unread_count,
        )

        author = upsert_tracked_author(db_path, "Confidence Author")
        upsert_release_candidate(
            db_path, author["id"], "hardcover", "hc-lo",
            title="Low Confidence Book", confidence_score=20,
        )
        upsert_release_candidate(
            db_path, author["id"], "hardcover", "hc-hi",
            title="High Confidence Book", confidence_score=75,
        )
        assert get_unread_count(db_path, min_confidence=45) == 1
        assert get_unread_count(db_path, min_confidence=0) == 2


# ---------------------------------------------------------------------------
# list_release_candidates
# ---------------------------------------------------------------------------


class TestListReleaseCandidates:
    def test_list_returns_new_by_default(self, db_path, user_db):
        from shelfmark.new_releases.db import (
            upsert_tracked_author,
            upsert_release_candidate,
            list_release_candidates,
        )

        author = upsert_tracked_author(db_path, "List Author")
        upsert_release_candidate(db_path, author["id"], "hardcover", "hc-l1", title="Book 1")
        upsert_release_candidate(db_path, author["id"], "hardcover", "hc-l2", title="Book 2")

        results = list_release_candidates(db_path)
        assert len(results) == 2

    def test_list_excludes_dismissed_by_default(self, db_path, user_db):
        from shelfmark.new_releases.db import (
            upsert_tracked_author,
            upsert_release_candidate,
            update_candidate_status,
            list_release_candidates,
        )

        author = upsert_tracked_author(db_path, "Filter Author")
        upsert_release_candidate(db_path, author["id"], "hardcover", "hc-v1", title="Visible")
        d = upsert_release_candidate(db_path, author["id"], "hardcover", "hc-v2", title="Dismissed")
        update_candidate_status(db_path, d["id"], "dismissed")

        results = list_release_candidates(db_path)
        assert len(results) == 1
        assert results[0]["title"] == "Visible"

    def test_list_with_multiple_statuses(self, db_path, user_db):
        from shelfmark.new_releases.db import (
            upsert_tracked_author,
            upsert_release_candidate,
            update_candidate_status,
            list_release_candidates,
        )

        author = upsert_tracked_author(db_path, "Multi Author")
        upsert_release_candidate(db_path, author["id"], "hardcover", "hc-m1", title="New Book")
        s = upsert_release_candidate(db_path, author["id"], "hardcover", "hc-m2", title="Seen Book")
        update_candidate_status(db_path, s["id"], "seen")

        results = list_release_candidates(db_path, statuses=["new", "seen"])
        assert len(results) == 2

    def test_list_rejects_invalid_status(self, db_path, user_db):
        from shelfmark.new_releases.db import list_release_candidates

        with pytest.raises(ValueError, match="Invalid candidate status"):
            list_release_candidates(db_path, statuses=["nonexistent"])

    def test_list_ordered_by_confidence_desc(self, db_path, user_db):
        from shelfmark.new_releases.db import (
            upsert_tracked_author,
            upsert_release_candidate,
            list_release_candidates,
        )

        author = upsert_tracked_author(db_path, "Order Author")
        upsert_release_candidate(
            db_path, author["id"], "hardcover", "hc-o1", title="Low", confidence_score=20
        )
        upsert_release_candidate(
            db_path, author["id"], "hardcover", "hc-o2", title="High", confidence_score=90
        )

        results = list_release_candidates(db_path)
        assert results[0]["title"] == "High"
        assert results[1]["title"] == "Low"

    def test_list_limit(self, db_path, user_db):
        from shelfmark.new_releases.db import (
            upsert_tracked_author,
            upsert_release_candidate,
            list_release_candidates,
        )

        author = upsert_tracked_author(db_path, "Limit Author")
        for i in range(5):
            upsert_release_candidate(
                db_path, author["id"], "hardcover", f"hc-lim-{i}", title=f"Book {i}"
            )

        results = list_release_candidates(db_path, limit=3)
        assert len(results) == 3


# ---------------------------------------------------------------------------
# update_candidate_status
# ---------------------------------------------------------------------------


class TestUpdateCandidateStatus:
    def test_update_to_seen(self, db_path, user_db):
        from shelfmark.new_releases.db import (
            upsert_tracked_author,
            upsert_release_candidate,
            update_candidate_status,
            get_release_candidate,
        )

        author = upsert_tracked_author(db_path, "Status Author")
        cand = upsert_release_candidate(
            db_path, author["id"], "hardcover", "hc-s1", title="Status Book"
        )
        result = update_candidate_status(db_path, cand["id"], "seen")
        assert result is True
        updated = get_release_candidate(db_path, cand["id"])
        assert updated["status"] == "seen"

    def test_update_returns_false_for_missing(self, db_path, user_db):
        from shelfmark.new_releases.db import update_candidate_status

        assert update_candidate_status(db_path, 99999, "seen") is False

    def test_update_rejects_invalid_status(self, db_path, user_db):
        from shelfmark.new_releases.db import update_candidate_status

        with pytest.raises(ValueError, match="Invalid candidate status"):
            update_candidate_status(db_path, 1, "purple")

    @pytest.mark.parametrize("status", ["new", "seen", "requested", "downloaded", "dismissed", "owned"])
    def test_all_valid_statuses_accepted(self, db_path, user_db, status):
        from shelfmark.new_releases.db import (
            upsert_tracked_author,
            upsert_release_candidate,
            update_candidate_status,
        )

        author = upsert_tracked_author(db_path, f"Author for {status}")
        cand = upsert_release_candidate(
            db_path, author["id"], "hardcover", f"hc-{status}", title=f"Book {status}"
        )
        assert update_candidate_status(db_path, cand["id"], status) is True


# ---------------------------------------------------------------------------
# release_scan_runs
# ---------------------------------------------------------------------------


class TestReleaseScanRuns:
    def test_begin_scan_run_creates_running_record(self, db_path, user_db):
        from shelfmark.new_releases.db import begin_scan_run

        run = begin_scan_run(db_path)
        assert run["id"] is not None
        assert run["status"] == "running"
        assert run["finished_at"] is None
        assert run["candidates_new"] == 0

    def test_finalize_scan_run(self, db_path, user_db):
        from shelfmark.new_releases.db import begin_scan_run, finalize_scan_run

        run = begin_scan_run(db_path)
        final = finalize_scan_run(
            db_path,
            run["id"],
            status="completed",
            authors_scanned=10,
            candidates_new=3,
            candidates_updated=7,
        )
        assert final["status"] == "completed"
        assert final["authors_scanned"] == 10
        assert final["candidates_new"] == 3
        assert final["candidates_updated"] == 7
        assert final["finished_at"] is not None

    def test_finalize_with_error(self, db_path, user_db):
        from shelfmark.new_releases.db import begin_scan_run, finalize_scan_run

        run = begin_scan_run(db_path)
        final = finalize_scan_run(
            db_path,
            run["id"],
            status="failed",
            error_message="Hardcover API unreachable",
        )
        assert final["status"] == "failed"
        assert final["error_message"] == "Hardcover API unreachable"

    def test_finalize_rejects_invalid_status(self, db_path, user_db):
        from shelfmark.new_releases.db import begin_scan_run, finalize_scan_run

        run = begin_scan_run(db_path)
        with pytest.raises(ValueError, match="Invalid scan run status"):
            finalize_scan_run(db_path, run["id"], status="exploded")

    def test_finalize_raises_for_missing_run(self, db_path, user_db):
        from shelfmark.new_releases.db import finalize_scan_run

        with pytest.raises(RuntimeError, match="not found"):
            finalize_scan_run(db_path, 99999, status="completed")

    def test_get_last_scan_run(self, db_path, user_db):
        from shelfmark.new_releases.db import begin_scan_run, finalize_scan_run, get_last_scan_run

        assert get_last_scan_run(db_path) is None
        run = begin_scan_run(db_path)
        finalize_scan_run(db_path, run["id"], status="completed")
        last = get_last_scan_run(db_path)
        assert last is not None
        assert last["id"] == run["id"]
        assert last["status"] == "completed"

    def test_multiple_runs_returns_latest(self, db_path, user_db):
        from shelfmark.new_releases.db import begin_scan_run, finalize_scan_run, get_last_scan_run

        r1 = begin_scan_run(db_path)
        finalize_scan_run(db_path, r1["id"], status="completed")
        r2 = begin_scan_run(db_path)
        finalize_scan_run(db_path, r2["id"], status="completed", candidates_new=5)

        last = get_last_scan_run(db_path)
        assert last["id"] == r2["id"]
        assert last["candidates_new"] == 5
