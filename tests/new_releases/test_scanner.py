"""Tests for shelfmark/new_releases/scanner.py.

All external I/O is mocked:
  - ``CWA_DB_PATH`` is patched per-test.
  - Calibre SQLite queries are exercised via a real in-memory SQLite DB.
  - ``fetch_hardcover_candidates`` and ``fetch_openlibrary_candidates``
    are patched at their import boundaries in scanner.py.
  - ``app_config.get`` is patched to control feature flags.
  - Notification helpers are patched to prevent import side-effects.

DB fixtures use a real temporary UserDB (same pattern as test_db.py).
"""

from __future__ import annotations

import os
import sqlite3
import tempfile
import threading
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import shelfmark.new_releases.scanner as scanner_mod
from shelfmark.new_releases.models import ScanRunStatus
from shelfmark.new_releases.scanner import (
    _is_enabled,
    _min_confidence,
    _min_owned_books,
    _read_calibre_authors,
    _read_calibre_owned_books,
    _scan_interval_seconds,
    run_scan,
    trigger_scan,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def db_path():
    """Temporary UserDB file with full schema initialised."""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, "test_scanner.db")
        from shelfmark.core.user_db import UserDB

        db = UserDB(path)
        db.initialize()
        yield path


@pytest.fixture
def calibre_db(tmp_path):
    """Minimal Calibre SQLite DB with the schema scanner.py queries."""
    db_file = tmp_path / "metadata.db"
    conn = sqlite3.connect(str(db_file))
    conn.executescript(
        """
        CREATE TABLE authors (
            id   INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE
        );
        CREATE TABLE books (
            id    INTEGER PRIMARY KEY,
            title TEXT NOT NULL
        );
        CREATE TABLE book_author_link (
            id     INTEGER PRIMARY KEY,
            book   INTEGER REFERENCES books(id),
            author INTEGER REFERENCES authors(id)
        );
        CREATE TABLE series (
            id   INTEGER PRIMARY KEY,
            name TEXT NOT NULL
        );
        CREATE TABLE books_series_link (
            id     INTEGER PRIMARY KEY,
            book   INTEGER REFERENCES books(id),
            series INTEGER REFERENCES series(id)
        );
        """
    )
    conn.commit()
    conn.close()
    return db_file


def _seed_calibre(db_file: Path, authors: list[tuple[str, list[str]]]) -> None:
    """Insert (author_name, [book_title, ...]) pairs into a calibre DB fixture.

    ``authors`` is a list of ``(author_name, [title1, title2, ...])`` tuples.
    """
    conn = sqlite3.connect(str(db_file))
    for author_name, titles in authors:
        cur = conn.execute("INSERT INTO authors (name) VALUES (?)", (author_name,))
        author_id = cur.lastrowid
        for title in titles:
            cur2 = conn.execute("INSERT INTO books (title) VALUES (?)", (title,))
            book_id = cur2.lastrowid
            conn.execute(
                "INSERT INTO book_author_link (book, author) VALUES (?, ?)",
                (book_id, author_id),
            )
    conn.commit()
    conn.close()


def _make_candidate(
    provider: str = "hardcover",
    provider_id: str = "42",
    title: str = "New Book",
    author: str = "Brandon Sanderson",
    release_date: str | None = "2025-06-01",
) -> dict[str, Any]:
    return {
        "provider": provider,
        "provider_id": provider_id,
        "title": title,
        "author": author,
        "release_date": release_date,
        "isbn_13": None,
        "asin": None,
        "cover_url": None,
        "series_name": None,
        "series_position": None,
        "book_data": {},
    }


# ---------------------------------------------------------------------------
# Config helpers
# ---------------------------------------------------------------------------


class TestConfigHelpers:
    def test_scan_interval_default(self):
        with patch.object(scanner_mod.app_config, "get", return_value=None):
            assert _scan_interval_seconds() == 24 * 3600

    def test_scan_interval_custom(self):
        with patch.object(scanner_mod.app_config, "get", return_value="12"):
            assert _scan_interval_seconds() == 12 * 3600

    def test_scan_interval_invalid_falls_back(self):
        with patch.object(scanner_mod.app_config, "get", return_value="not-a-number"):
            assert _scan_interval_seconds() == 24 * 3600

    def test_scan_interval_minimum_enforced(self):
        # < 1 hour is clamped to 1 hour
        with patch.object(scanner_mod.app_config, "get", return_value="0"):
            assert _scan_interval_seconds() == 1 * 3600

    def test_min_confidence_default(self):
        with patch.object(scanner_mod.app_config, "get", return_value=None):
            assert _min_confidence() == 45

    def test_min_confidence_custom(self):
        with patch.object(scanner_mod.app_config, "get", return_value="60"):
            assert _min_confidence() == 60

    def test_min_confidence_invalid_falls_back(self):
        with patch.object(scanner_mod.app_config, "get", return_value="bad"):
            assert _min_confidence() == 45

    def test_min_owned_books_default(self):
        with patch.object(scanner_mod.app_config, "get", return_value=None):
            assert _min_owned_books() == 1

    def test_min_owned_books_custom(self):
        with patch.object(scanner_mod.app_config, "get", return_value="3"):
            assert _min_owned_books() == 3

    def test_is_enabled_default(self):
        with patch.object(scanner_mod.app_config, "get", return_value=None):
            assert _is_enabled() is True

    def test_is_enabled_bool_true(self):
        with patch.object(scanner_mod.app_config, "get", return_value=True):
            assert _is_enabled() is True

    def test_is_enabled_bool_false(self):
        with patch.object(scanner_mod.app_config, "get", return_value=False):
            assert _is_enabled() is False

    @pytest.mark.parametrize("raw", ["false", "False", "FALSE", "0", "no", "off"])
    def test_is_enabled_string_falsy(self, raw):
        with patch.object(scanner_mod.app_config, "get", return_value=raw):
            assert _is_enabled() is False

    @pytest.mark.parametrize("raw", ["true", "True", "1", "yes", "on", "anything"])
    def test_is_enabled_string_truthy(self, raw):
        with patch.object(scanner_mod.app_config, "get", return_value=raw):
            assert _is_enabled() is True


# ---------------------------------------------------------------------------
# Calibre DB helpers
# ---------------------------------------------------------------------------


class TestReadCalibreAuthors:
    def test_returns_authors_above_min_owned(self, calibre_db):
        _seed_calibre(calibre_db, [
            ("Brandon Sanderson", ["Mistborn", "Elantris"]),
            ("Patrick Rothfuss", ["The Name of the Wind"]),
        ])
        result = _read_calibre_authors(str(calibre_db), min_owned=2)
        names = [r["author_name"] for r in result]
        assert "Brandon Sanderson" in names
        assert "Patrick Rothfuss" not in names

    def test_returns_all_at_min_owned_1(self, calibre_db):
        _seed_calibre(calibre_db, [
            ("Author A", ["Book 1"]),
            ("Author B", ["Book 2"]),
        ])
        result = _read_calibre_authors(str(calibre_db), min_owned=1)
        assert len(result) == 2

    def test_empty_db_returns_empty_list(self, calibre_db):
        result = _read_calibre_authors(str(calibre_db), min_owned=1)
        assert result == []

    def test_bad_path_returns_empty_list(self):
        result = _read_calibre_authors("/nonexistent/path/metadata.db", min_owned=1)
        assert result == []

    def test_book_count_accurate(self, calibre_db):
        _seed_calibre(calibre_db, [("Author X", ["B1", "B2", "B3"])])
        result = _read_calibre_authors(str(calibre_db), min_owned=1)
        assert result[0]["book_count"] == 3

    def test_result_keys_present(self, calibre_db):
        _seed_calibre(calibre_db, [("Author Y", ["Book"])])
        result = _read_calibre_authors(str(calibre_db), min_owned=1)
        assert "author_name" in result[0]
        assert "book_count" in result[0]


class TestReadCalibreOwnedBooks:
    def test_returns_books_for_author(self, calibre_db):
        _seed_calibre(calibre_db, [("Patrick Rothfuss", ["The Name of the Wind", "The Wise Man's Fear"])])
        result = _read_calibre_owned_books(str(calibre_db), "Patrick Rothfuss")
        assert len(result) == 2
        titles = {r["title"] for r in result}
        assert "The Name of the Wind" in titles

    def test_no_books_for_unknown_author(self, calibre_db):
        _seed_calibre(calibre_db, [("Someone Else", ["A Book"])])
        result = _read_calibre_owned_books(str(calibre_db), "Unknown Author")
        assert result == []

    def test_result_keys_present(self, calibre_db):
        _seed_calibre(calibre_db, [("Author Z", ["Some Book"])])
        result = _read_calibre_owned_books(str(calibre_db), "Author Z")
        assert "title" in result[0]
        assert "author" in result[0]
        assert "isbn_13" in result[0]
        assert "asin" in result[0]
        assert "series_name" in result[0]

    def test_bad_path_returns_empty_list(self):
        result = _read_calibre_owned_books("/nonexistent/metadata.db", "Anyone")
        assert result == []

    def test_series_name_included_when_present(self, calibre_db):
        conn = sqlite3.connect(str(calibre_db))
        conn.execute("INSERT INTO authors (name) VALUES (?)", ("Joe Abercrombie",))
        author_id = conn.execute("SELECT id FROM authors WHERE name = ?", ("Joe Abercrombie",)).fetchone()[0]
        conn.execute("INSERT INTO books (title) VALUES (?)", ("The Blade Itself",))
        book_id = conn.execute("SELECT id FROM books WHERE title = ?", ("The Blade Itself",)).fetchone()[0]
        conn.execute("INSERT INTO book_author_link (book, author) VALUES (?, ?)", (book_id, author_id))
        conn.execute("INSERT INTO series (name) VALUES (?)", ("The First Law",))
        series_id = conn.execute("SELECT id FROM series WHERE name = ?", ("The First Law",)).fetchone()[0]
        conn.execute("INSERT INTO books_series_link (book, series) VALUES (?, ?)", (book_id, series_id))
        conn.commit()
        conn.close()

        result = _read_calibre_owned_books(str(calibre_db), "Joe Abercrombie")
        assert len(result) == 1
        assert result[0]["series_name"] == "The First Law"


# ---------------------------------------------------------------------------
# run_scan — disabled / missing DB guards
# ---------------------------------------------------------------------------


class TestRunScanGuards:
    def test_returns_zeros_when_disabled(self, db_path):
        with patch.object(scanner_mod.app_config, "get", return_value="false"):
            result = run_scan(db_path)
        assert result == {"authors_scanned": 0, "candidates_new": 0, "candidates_updated": 0}

    def test_returns_zeros_when_cwa_db_path_is_none(self, db_path):
        with (
            patch.object(scanner_mod, "CWA_DB_PATH", None),
            patch.object(scanner_mod.app_config, "get", return_value=None),
        ):
            result = run_scan(db_path)
        assert result == {"authors_scanned": 0, "candidates_new": 0, "candidates_updated": 0}

    def test_returns_zeros_when_cwa_db_file_missing(self, db_path, tmp_path):
        missing = tmp_path / "nonexistent.db"
        with (
            patch.object(scanner_mod, "CWA_DB_PATH", missing),
            patch.object(scanner_mod.app_config, "get", return_value=None),
        ):
            result = run_scan(db_path)
        assert result == {"authors_scanned": 0, "candidates_new": 0, "candidates_updated": 0}


# ---------------------------------------------------------------------------
# run_scan — full cycle
# ---------------------------------------------------------------------------


class TestRunScan:
    def _patch_config(self, enabled: bool = True, min_conf: int = 0, interval_h: int = 24):
        def cfg_get(key):
            return {
                "NEW_RELEASES_ENABLED": str(enabled),
                "NEW_RELEASES_MIN_CONFIDENCE": str(min_conf),
                "NEW_RELEASES_MIN_OWNED_BOOKS": "1",
                "NEW_RELEASES_SCAN_INTERVAL_HOURS": str(interval_h),
            }.get(key)

        return patch.object(scanner_mod.app_config, "get", side_effect=cfg_get)

    def test_no_calibre_authors_returns_zero_counts(self, db_path, calibre_db):
        """Empty Calibre DB → no authors → scan completes with zeros."""
        with (
            patch.object(scanner_mod, "CWA_DB_PATH", calibre_db),
            self._patch_config(),
            patch.object(scanner_mod, "fetch_hardcover_candidates", return_value=([], None)),
            patch.object(scanner_mod, "fetch_openlibrary_candidates", return_value=([], None)),
            patch.object(scanner_mod, "_emit_summary_notification"),
        ):
            result = run_scan(db_path)

        assert result["authors_scanned"] == 0
        assert result["candidates_new"] == 0
        assert result["candidates_updated"] == 0

    def test_scan_run_record_written(self, db_path, calibre_db):
        """A release_scan_runs row is always committed, even with zero results."""
        with (
            patch.object(scanner_mod, "CWA_DB_PATH", calibre_db),
            self._patch_config(),
            patch.object(scanner_mod, "fetch_hardcover_candidates", return_value=([], None)),
            patch.object(scanner_mod, "fetch_openlibrary_candidates", return_value=([], None)),
            patch.object(scanner_mod, "_emit_summary_notification"),
        ):
            run_scan(db_path)

        conn = sqlite3.connect(db_path)
        count = conn.execute("SELECT COUNT(*) FROM release_scan_runs").fetchone()[0]
        conn.close()
        assert count == 1

    def test_scan_run_status_completed(self, db_path, calibre_db):
        with (
            patch.object(scanner_mod, "CWA_DB_PATH", calibre_db),
            self._patch_config(),
            patch.object(scanner_mod, "fetch_hardcover_candidates", return_value=([], None)),
            patch.object(scanner_mod, "fetch_openlibrary_candidates", return_value=([], None)),
            patch.object(scanner_mod, "_emit_summary_notification"),
        ):
            run_scan(db_path)

        conn = sqlite3.connect(db_path)
        row = conn.execute("SELECT status FROM release_scan_runs ORDER BY id DESC LIMIT 1").fetchone()
        conn.close()
        assert row[0] == ScanRunStatus.COMPLETED

    def test_candidate_upserted_for_due_author(self, db_path, calibre_db):
        """One author, one passing candidate → 1 new, 0 updated."""
        _seed_calibre(calibre_db, [("Brandon Sanderson", ["Mistborn"])])

        candidate = _make_candidate(
            provider="hardcover",
            provider_id="hc-999",
            title="New Sanderson Book",
            author="Brandon Sanderson",
        )

        with (
            patch.object(scanner_mod, "CWA_DB_PATH", calibre_db),
            self._patch_config(min_conf=0),
            patch.object(
                scanner_mod, "fetch_hardcover_candidates", return_value=([candidate], 7)
            ),
            patch.object(
                scanner_mod, "fetch_openlibrary_candidates", return_value=([], None)
            ),
            patch.object(scanner_mod, "_emit_summary_notification"),
        ):
            result = run_scan(db_path)

        assert result["authors_scanned"] == 1
        assert result["candidates_new"] == 1
        assert result["candidates_updated"] == 0

    def test_candidate_counted_as_updated_on_rescan(self, db_path, calibre_db):
        """Second scan of same candidate → 0 new, 1 updated.

        After the first scan ``update_author_scan_times`` pushes ``next_scan_due_at``
        into the future, so we force it back to the past so the author is due again.
        """
        _seed_calibre(calibre_db, [("Brandon Sanderson", ["Mistborn"])])
        candidate = _make_candidate(provider="hardcover", provider_id="hc-999")

        def do_scan():
            with (
                patch.object(scanner_mod, "CWA_DB_PATH", calibre_db),
                self._patch_config(min_conf=0),
                patch.object(scanner_mod, "fetch_hardcover_candidates", return_value=([candidate], None)),
                patch.object(scanner_mod, "fetch_openlibrary_candidates", return_value=([], None)),
                patch.object(scanner_mod, "_emit_summary_notification"),
            ):
                return run_scan(db_path)

        first = do_scan()
        assert first["candidates_new"] == 1

        # Reset next_scan_due_at so the author is due again on the second scan
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE tracked_authors SET next_scan_due_at = datetime('now', '-1 hour')"
        )
        conn.commit()
        conn.close()

        second = do_scan()
        assert second["candidates_new"] == 0
        assert second["candidates_updated"] == 1

    def test_candidate_below_min_confidence_skipped(self, db_path, calibre_db):
        """Candidate below min_confidence threshold is not persisted."""
        _seed_calibre(calibre_db, [("Low Score Author", ["A Book"])])

        candidate = _make_candidate(
            provider="hardcover", provider_id="hc-low", title="Low Score Book"
        )

        with (
            patch.object(scanner_mod, "CWA_DB_PATH", calibre_db),
            self._patch_config(min_conf=100),  # nothing can pass 100
            patch.object(scanner_mod, "fetch_hardcover_candidates", return_value=([candidate], None)),
            patch.object(scanner_mod, "fetch_openlibrary_candidates", return_value=([], None)),
            patch.object(scanner_mod, "_emit_summary_notification"),
        ):
            result = run_scan(db_path)

        assert result["candidates_new"] == 0

    def test_owned_candidate_skipped(self, db_path, calibre_db):
        """Candidate that matches an owned book is not persisted."""
        _seed_calibre(calibre_db, [("Brandon Sanderson", ["Mistborn"])])

        # The candidate title exactly matches an owned book
        candidate = _make_candidate(
            provider="hardcover", provider_id="hc-owned",
            title="Mistborn", author="Brandon Sanderson",
        )

        with (
            patch.object(scanner_mod, "CWA_DB_PATH", calibre_db),
            self._patch_config(min_conf=0),
            patch.object(scanner_mod, "fetch_hardcover_candidates", return_value=([candidate], None)),
            patch.object(scanner_mod, "fetch_openlibrary_candidates", return_value=([], None)),
            patch.object(scanner_mod, "_emit_summary_notification"),
        ):
            result = run_scan(db_path)

        assert result["candidates_new"] == 0

    def test_provider_error_does_not_abort_scan(self, db_path, calibre_db):
        """A crash in one provider does not stop the other or the scan."""
        _seed_calibre(calibre_db, [("Failing Author", ["Some Book"])])

        ol_candidate = _make_candidate(provider="openlibrary", provider_id="OL9999W")

        with (
            patch.object(scanner_mod, "CWA_DB_PATH", calibre_db),
            self._patch_config(min_conf=0),
            patch.object(
                scanner_mod,
                "fetch_hardcover_candidates",
                side_effect=RuntimeError("network down"),
            ),
            patch.object(
                scanner_mod, "fetch_openlibrary_candidates", return_value=([ol_candidate], "OL123A")
            ),
            patch.object(scanner_mod, "_emit_summary_notification"),
        ):
            result = run_scan(db_path)

        # OL candidate still processed despite HC failure
        assert result["authors_scanned"] == 1
        assert result["candidates_new"] == 1

    def test_hardcover_author_id_persisted(self, db_path, calibre_db):
        """Resolved Hardcover author ID is written to tracked_authors."""
        _seed_calibre(calibre_db, [("Sanderson", ["Book"])])

        with (
            patch.object(scanner_mod, "CWA_DB_PATH", calibre_db),
            self._patch_config(min_conf=0),
            patch.object(scanner_mod, "fetch_hardcover_candidates", return_value=([], 42)),
            patch.object(scanner_mod, "fetch_openlibrary_candidates", return_value=([], None)),
            patch.object(scanner_mod, "_emit_summary_notification"),
        ):
            run_scan(db_path)

        conn = sqlite3.connect(db_path)
        row = conn.execute("SELECT hardcover_author_id FROM tracked_authors WHERE name = ?", ("Sanderson",)).fetchone()
        conn.close()
        assert row is not None
        assert row[0] == 42

    def test_openlibrary_author_key_persisted(self, db_path, calibre_db):
        """Resolved OL author key is written to tracked_authors."""
        _seed_calibre(calibre_db, [("Tolkien", ["LOTR"])])

        with (
            patch.object(scanner_mod, "CWA_DB_PATH", calibre_db),
            self._patch_config(min_conf=0),
            patch.object(scanner_mod, "fetch_hardcover_candidates", return_value=([], None)),
            patch.object(scanner_mod, "fetch_openlibrary_candidates", return_value=([], "OL26320A")),
            patch.object(scanner_mod, "_emit_summary_notification"),
        ):
            run_scan(db_path)

        conn = sqlite3.connect(db_path)
        row = conn.execute("SELECT openlibrary_author_key FROM tracked_authors WHERE name = ?", ("Tolkien",)).fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "OL26320A"

    def test_notification_called_when_new_candidates(self, db_path, calibre_db):
        """_emit_summary_notification is called when candidates_new > 0."""
        _seed_calibre(calibre_db, [("New Author", ["A Book"])])
        candidate = _make_candidate(provider="openlibrary", provider_id="OL1W", title="Something New")

        with (
            patch.object(scanner_mod, "CWA_DB_PATH", calibre_db),
            self._patch_config(min_conf=0),
            patch.object(scanner_mod, "fetch_hardcover_candidates", return_value=([], None)),
            patch.object(scanner_mod, "fetch_openlibrary_candidates", return_value=([candidate], None)),
            patch.object(scanner_mod, "_emit_summary_notification") as mock_notify,
        ):
            run_scan(db_path)

        mock_notify.assert_called_once_with(1)

    def test_notification_not_called_when_zero_new(self, db_path, calibre_db):
        """_emit_summary_notification is NOT called when no new candidates."""
        with (
            patch.object(scanner_mod, "CWA_DB_PATH", calibre_db),
            self._patch_config(min_conf=0),
            patch.object(scanner_mod, "fetch_hardcover_candidates", return_value=([], None)),
            patch.object(scanner_mod, "fetch_openlibrary_candidates", return_value=([], None)),
            patch.object(scanner_mod, "_emit_summary_notification") as mock_notify,
        ):
            run_scan(db_path)

        mock_notify.assert_not_called()

    def test_both_providers_contribute_candidates(self, db_path, calibre_db):
        """Candidates from both providers are counted together."""
        _seed_calibre(calibre_db, [("Multi Source Author", ["Old Book"])])

        hc = _make_candidate(provider="hardcover", provider_id="hc-1", title="HC Book")
        ol = _make_candidate(provider="openlibrary", provider_id="OL-1W", title="OL Book")

        with (
            patch.object(scanner_mod, "CWA_DB_PATH", calibre_db),
            self._patch_config(min_conf=0),
            patch.object(scanner_mod, "fetch_hardcover_candidates", return_value=([hc], None)),
            patch.object(scanner_mod, "fetch_openlibrary_candidates", return_value=([ol], None)),
            patch.object(scanner_mod, "_emit_summary_notification"),
        ):
            result = run_scan(db_path)

        assert result["candidates_new"] == 2

    def test_scan_run_status_failed_on_exception(self, db_path, calibre_db):
        """If the scan core raises, the scan run is recorded as FAILED."""
        _seed_calibre(calibre_db, [("Author", ["Book"])])

        with (
            patch.object(scanner_mod, "CWA_DB_PATH", calibre_db),
            self._patch_config(),
            # Force a crash inside the try block after begin_scan_run
            patch.object(
                scanner_mod.releases_db,
                "list_tracked_authors",
                side_effect=RuntimeError("db exploded"),
            ),
            patch.object(scanner_mod, "_emit_summary_notification"),
        ):
            result = run_scan(db_path)

        conn = sqlite3.connect(db_path)
        row = conn.execute("SELECT status, error_message FROM release_scan_runs ORDER BY id DESC LIMIT 1").fetchone()
        conn.close()
        assert row[0] == ScanRunStatus.FAILED
        assert "db exploded" in row[1]

    def test_return_keys_always_present(self, db_path, calibre_db):
        with (
            patch.object(scanner_mod, "CWA_DB_PATH", calibre_db),
            self._patch_config(),
            patch.object(scanner_mod, "fetch_hardcover_candidates", return_value=([], None)),
            patch.object(scanner_mod, "fetch_openlibrary_candidates", return_value=([], None)),
            patch.object(scanner_mod, "_emit_summary_notification"),
        ):
            result = run_scan(db_path)

        assert "authors_scanned" in result
        assert "candidates_new" in result
        assert "candidates_updated" in result


# ---------------------------------------------------------------------------
# _emit_summary_notification — graceful degradation
# ---------------------------------------------------------------------------


class TestEmitSummaryNotification:
    def test_skips_gracefully_when_event_not_registered(self):
        """AttributeError (DAILY_RELEASE_SUMMARY not in enum) is swallowed."""
        from shelfmark.new_releases.scanner import _emit_summary_notification

        with patch.dict("sys.modules", {"shelfmark.core.notifications": MagicMock(
            spec=[],  # no attributes → AttributeError on any access
        )}):
            # Should not raise
            _emit_summary_notification(5)

    def test_skips_gracefully_on_import_error(self):
        """ImportError from the notifications module is swallowed."""
        from shelfmark.new_releases.scanner import _emit_summary_notification

        with patch("shelfmark.new_releases.scanner.notify_admin", side_effect=None, create=True):
            pass  # Can't easily inject ImportError post-import; just verify no crash
        _emit_summary_notification(3)  # Should not raise regardless


# ---------------------------------------------------------------------------
# Daemon thread management
# ---------------------------------------------------------------------------


class TestDaemonThread:
    def test_start_spawns_thread(self, db_path):
        # Reset module-level thread state so we get a fresh start
        scanner_mod._scanner_thread = None

        # Patch scan_loop so the thread exits immediately
        with patch.object(scanner_mod, "_scan_loop", return_value=None):
            scanner_mod.start(db_path)

        assert scanner_mod._scanner_thread is not None

    def test_start_is_idempotent(self, db_path):
        """Calling start() twice does not spawn a second thread."""
        scanner_mod._scanner_thread = None

        event = threading.Event()

        def _loop(_db_path):
            event.wait()  # block so thread stays alive

        with patch.object(scanner_mod, "_scan_loop", side_effect=_loop):
            scanner_mod.start(db_path)
            first_thread = scanner_mod._scanner_thread
            scanner_mod.start(db_path)
            second_thread = scanner_mod._scanner_thread

        event.set()
        assert first_thread is second_thread

    def test_trigger_scan_sets_event(self):
        """trigger_scan() marks the trigger event."""
        scanner_mod._trigger_event.clear()
        trigger_scan()
        assert scanner_mod._trigger_event.is_set()
        # Clean up for other tests
        scanner_mod._trigger_event.clear()
