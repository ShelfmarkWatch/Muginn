"""New Releases scanner service.

``ReleaseScannerService`` is a daemon thread that periodically queries both
the Hardcover and OpenLibrary providers for new works by tracked authors, scores
each candidate against the user's Calibre library, and writes surviving
candidates to the ``release_candidates`` table.

Architecture
------------
- Mirrors the pattern used by ``shelfmark/download/orchestrator.py``:
  a module-level ``threading.Thread`` started from ``main.py`` via
  ``ReleaseScannerService.start()`` after ``backend.start()``.
- A ``threading.Event`` (``_trigger_event``) lets the ``/api/new-releases/scan-now``
  route wake the scanner immediately without waiting for the sleep interval.
- Author population: reads the Calibre/CWA SQLite DB at ``CWA_DB_PATH`` using
  the standard Calibre schema (``books`` → ``book_author_link`` → ``authors``).
  If ``CWA_DB_PATH`` is ``None`` or the file does not exist, the scan is skipped.
- Provider calls: both ``fetch_hardcover_candidates`` and
  ``fetch_openlibrary_candidates`` are attempted for each due author.
  A failure in one provider does not abort the other.
- Scoring: ``score_candidate()`` runs per candidate; ``is_likely_owned()``
  pre-screens against owned books to skip already-owned titles.
- Persistence: ``upsert_release_candidate()`` never resets a ``dismissed``
  status — intentional design, see db.py.
- Notifications: a ``DAILY_RELEASE_SUMMARY`` admin notification is emitted after
  each scan when at least one new candidate was found.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from typing import Any

from shelfmark.config.env import CWA_DB_PATH
from shelfmark.core.config import config as app_config
from shelfmark.core.logger import setup_logger
from shelfmark.new_releases import db as releases_db
from shelfmark.new_releases.models import ScanRunStatus
from shelfmark.new_releases.providers.hardcover import fetch_hardcover_candidates
from shelfmark.new_releases.providers.openlibrary import fetch_openlibrary_candidates
from shelfmark.new_releases.scoring import confidence_band, is_likely_owned, score_candidate

logger = setup_logger(__name__)

# ------------------------------------------------------------------
# Config helpers
# ------------------------------------------------------------------

_DEFAULT_SCAN_INTERVAL_HOURS = 24
_DEFAULT_MIN_CONFIDENCE = 45
_DEFAULT_MIN_OWNED_BOOKS = 1

# How long the loop sleeps between interval checks (seconds).
# Keeping this short lets the trigger event respond quickly.
_LOOP_POLL_SECONDS = 60


def _scan_interval_seconds() -> float:
    """Return the configured scan interval in seconds."""
    try:
        hours = float(app_config.get("NEW_RELEASES_SCAN_INTERVAL_HOURS") or _DEFAULT_SCAN_INTERVAL_HOURS)
        return max(1.0, hours) * 3600
    except (TypeError, ValueError):
        return _DEFAULT_SCAN_INTERVAL_HOURS * 3600


def _min_confidence() -> int:
    """Return the minimum confidence score for a candidate to be kept."""
    try:
        return int(app_config.get("NEW_RELEASES_MIN_CONFIDENCE") or _DEFAULT_MIN_CONFIDENCE)
    except (TypeError, ValueError):
        return _DEFAULT_MIN_CONFIDENCE


def _min_owned_books() -> int:
    """Return the minimum owned-book count for an author to be auto-tracked."""
    try:
        return int(app_config.get("NEW_RELEASES_MIN_OWNED_BOOKS") or _DEFAULT_MIN_OWNED_BOOKS)
    except (TypeError, ValueError):
        return _DEFAULT_MIN_OWNED_BOOKS


def _is_enabled() -> bool:
    """Return True when the scanner is enabled in config."""
    raw = app_config.get("NEW_RELEASES_ENABLED")
    if raw is None:
        return True  # default on
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() not in ("false", "0", "no", "off")


# ------------------------------------------------------------------
# Calibre DB helpers
# ------------------------------------------------------------------

# Standard Calibre schema query: distinct authors with book count.
# ``book_author_link`` is the many-to-many join table.
_CALIBRE_AUTHORS_QUERY = """
    SELECT
        a.name          AS author_name,
        COUNT(b.id)     AS book_count
    FROM authors a
    JOIN book_author_link bal ON bal.author = a.id
    JOIN books b              ON b.id       = bal.book
    GROUP BY a.id, a.name
    HAVING COUNT(b.id) >= ?
    ORDER BY a.name ASC
"""

# Owned-books query: minimal fields needed by the scorer.
_CALIBRE_OWNED_BOOKS_QUERY = """
    SELECT
        b.title         AS title,
        a.name          AS author,
        NULL            AS isbn_13,
        NULL            AS asin,
        s.name          AS series_name
    FROM books b
    JOIN book_author_link bal ON bal.book    = b.id
    JOIN authors a            ON a.id        = bal.author
    LEFT JOIN books_series_link bsl ON bsl.book = b.id
    LEFT JOIN series s          ON s.id     = bsl.series
    WHERE a.name = ?
"""


def _read_calibre_authors(cwa_db_path: str, min_owned: int) -> list[dict[str, Any]]:
    """Return distinct authors from the Calibre DB with at least ``min_owned`` books.

    Uses read-only URI connection to avoid accidental writes.
    Returns ``[]`` on any error.
    """
    uri = f"file:{cwa_db_path}?mode=ro&immutable=1"
    try:
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(_CALIBRE_AUTHORS_QUERY, (min_owned,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as exc:
        logger.warning("Failed to read Calibre authors from '%s': %s", cwa_db_path, exc)
        return []


def _read_calibre_owned_books(cwa_db_path: str, author_name: str) -> list[dict[str, Any]]:
    """Return owned books for a specific author from the Calibre DB.

    Returns ``[]`` on any error.  The returned dicts have the keys expected by
    :func:`~shelfmark.new_releases.scoring.score_candidate`:
    ``title``, ``author``, ``isbn_13``, ``asin``, ``series_name``.
    """
    uri = f"file:{cwa_db_path}?mode=ro&immutable=1"
    try:
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(_CALIBRE_OWNED_BOOKS_QUERY, (author_name,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as exc:
        logger.warning(
            "Failed to read owned books for '%s' from '%s': %s",
            author_name,
            cwa_db_path,
            exc,
        )
        return []


# ------------------------------------------------------------------
# Core scan logic
# ------------------------------------------------------------------


def run_scan(db_path: str) -> dict[str, int]:
    """Execute one full scan cycle.

    1. Validate prerequisites (enabled flag, CWA DB availability).
    2. Read distinct authors from the Calibre DB; upsert into ``tracked_authors``.
    3. For each author due for scanning:
       a. Fetch candidates from Hardcover and OpenLibrary.
       b. Persist any newly resolved provider IDs.
       c. Score each candidate against the author's owned books.
       d. Skip candidates that are already likely owned.
       e. Skip candidates below the minimum confidence threshold.
       f. Upsert surviving candidates into ``release_candidates``.
    4. Record a ``release_scan_runs`` row with final counts.
    5. Emit an admin notification if new candidates were found.

    Returns a summary dict with keys ``authors_scanned``, ``candidates_new``,
    ``candidates_updated``.
    """
    if not _is_enabled():
        logger.debug("New Releases scanner is disabled — skipping scan")
        return {"authors_scanned": 0, "candidates_new": 0, "candidates_updated": 0}

    if not CWA_DB_PATH or not CWA_DB_PATH.exists():
        logger.warning(
            "CWA_DB_PATH is not set or file does not exist — "
            "New Releases scanner has no library to read from"
        )
        return {"authors_scanned": 0, "candidates_new": 0, "candidates_updated": 0}

    cwa_path = str(CWA_DB_PATH)
    min_owned = _min_owned_books()
    min_conf = _min_confidence()
    scan_interval = _scan_interval_seconds()

    scan_run = releases_db.begin_scan_run(db_path)
    run_id: int = scan_run["id"]

    authors_scanned = 0
    candidates_new = 0
    candidates_updated = 0
    error_message: str | None = None

    try:
        # ── 1. Sync authors from Calibre ──────────────────────────────────
        calibre_authors = _read_calibre_authors(cwa_path, min_owned)
        logger.info(
            "New Releases scan: found %d authors in Calibre (min_owned_books=%d)",
            len(calibre_authors),
            min_owned,
        )

        for row in calibre_authors:
            releases_db.upsert_tracked_author(
                db_path,
                name=row["author_name"],
                owned_book_count=row["book_count"],
            )

        # ── 2. Scan authors that are due ──────────────────────────────────
        due_authors = releases_db.list_tracked_authors(db_path, due_only=True)
        logger.info("New Releases scan: %d author(s) due for scanning", len(due_authors))

        for author in due_authors:
            author_name: str = author["name"]
            author_id: int = author["id"]
            owned_books = _read_calibre_owned_books(cwa_path, author_name)

            raw_candidates: list[dict[str, Any]] = []

            # ── Hardcover ────────────────────────────────────────────────
            try:
                hc_candidates, hc_author_id = fetch_hardcover_candidates(author)
                raw_candidates.extend(hc_candidates)
                if hc_author_id and hc_author_id != author.get("hardcover_author_id"):
                    releases_db.update_author_provider_ids(
                        db_path, author_id, hardcover_author_id=hc_author_id
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Hardcover provider error for author '%s': %s", author_name, exc
                )

            # ── OpenLibrary ──────────────────────────────────────────────
            try:
                ol_candidates, ol_author_key = fetch_openlibrary_candidates(author)
                raw_candidates.extend(ol_candidates)
                if ol_author_key and ol_author_key != author.get("openlibrary_author_key"):
                    releases_db.update_author_provider_ids(
                        db_path, author_id, openlibrary_author_key=ol_author_key
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "OpenLibrary provider error for author '%s': %s", author_name, exc
                )

            # ── Score and upsert ─────────────────────────────────────────
            for candidate in raw_candidates:
                # Skip titles the user already owns
                if is_likely_owned(candidate, owned_books):
                    continue

                score, reasons = score_candidate(candidate, author_name, owned_books)
                band = confidence_band(score)

                if score < min_conf:
                    continue

                existing = None
                try:
                    # Check if candidate already exists to track new vs updated
                    existing = _find_existing_candidate(
                        db_path,
                        author_id,
                        candidate["provider"],
                        candidate["provider_id"],
                    )
                    releases_db.upsert_release_candidate(
                        db_path,
                        tracked_author_id=author_id,
                        provider=candidate["provider"],
                        provider_id=candidate["provider_id"],
                        title=candidate["title"],
                        author=candidate.get("author"),
                        release_date=candidate.get("release_date"),
                        isbn_13=candidate.get("isbn_13"),
                        asin=candidate.get("asin"),
                        cover_url=candidate.get("cover_url"),
                        series_name=candidate.get("series_name"),
                        series_position=candidate.get("series_position"),
                        confidence_score=score,
                        confidence_band=band,
                        reason_json=reasons,
                        book_data=candidate.get("book_data") or {},
                    )
                    if existing is None:
                        candidates_new += 1
                    else:
                        candidates_updated += 1
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Failed to upsert candidate '%s' for author '%s': %s",
                        candidate.get("title"),
                        author_name,
                        exc,
                    )

            # Mark the author as scanned and schedule the next run
            releases_db.update_author_scan_times(
                db_path,
                author_id,
                interval_hours=int(scan_interval // 3600),
            )
            authors_scanned += 1

        logger.info(
            "New Releases scan complete: authors_scanned=%d, new=%d, updated=%d",
            authors_scanned,
            candidates_new,
            candidates_updated,
        )

    except Exception as exc:  # noqa: BLE001
        error_message = str(exc)
        logger.exception("New Releases scan failed: %s", exc)

    # ── Finalise scan run record ──────────────────────────────────────────
    # ``due_authors`` is always bound in the try block; fall back to [] if the
    # outer try raised before that assignment.
    _due: list[Any] = due_authors if "due_authors" in locals() else []
    if error_message:
        final_status = ScanRunStatus.FAILED
    elif authors_scanned == 0 and len(_due) > 0:
        final_status = ScanRunStatus.PARTIAL
    else:
        final_status = ScanRunStatus.COMPLETED
    try:
        releases_db.finalize_scan_run(
            db_path,
            run_id,
            status=final_status,
            authors_scanned=authors_scanned,
            candidates_new=candidates_new,
            candidates_updated=candidates_updated,
            error_message=error_message,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to finalize scan run %d: %s", run_id, exc)

    # ── Admin notification ────────────────────────────────────────────────
    if candidates_new > 0:
        _emit_summary_notification(candidates_new)

    return {
        "authors_scanned": authors_scanned,
        "candidates_new": candidates_new,
        "candidates_updated": candidates_updated,
    }


def _find_existing_candidate(
    db_path: str,
    tracked_author_id: int,
    provider: str,
    provider_id: str,
) -> dict[str, Any] | None:
    """Return the existing candidate row for a (author, provider, provider_id) triple,
    or ``None`` if not yet stored.  Used purely to distinguish new vs. updated counts.
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT id FROM release_candidates "
            "WHERE tracked_author_id = ? AND provider = ? AND provider_id = ?",
            (tracked_author_id, provider, provider_id),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _emit_summary_notification(new_count: int) -> None:
    """Emit a ``DAILY_RELEASE_SUMMARY`` admin notification if the feature is wired up."""
    try:
        from shelfmark.core.notifications import (  # noqa: PLC0415
            NotificationContext,
            NotificationEvent,
            notify_admin,
        )

        notify_admin(
            NotificationEvent.DAILY_RELEASE_SUMMARY,
            NotificationContext(
                event=NotificationEvent.DAILY_RELEASE_SUMMARY,
                title=f"{new_count} new release candidate(s) found",
                author="",
            ),
        )
    except (ImportError, AttributeError):
        # NotificationEvent.DAILY_RELEASE_SUMMARY not yet added — Phase 1.10
        logger.debug("DAILY_RELEASE_SUMMARY notification event not yet registered; skipping")
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to emit release summary notification: %s", exc)


# ------------------------------------------------------------------
# Daemon thread
# ------------------------------------------------------------------

_scanner_thread: threading.Thread | None = None
_scanner_lock = threading.Lock()
_trigger_event = threading.Event()


def _scan_loop(db_path: str) -> None:
    """Infinite scan loop — runs until the process exits."""
    logger.info("New Releases scanner loop started")
    last_scan_time = 0.0

    while True:
        now = time.monotonic()
        interval = _scan_interval_seconds()
        time_since_last = now - last_scan_time

        if time_since_last >= interval or _trigger_event.is_set():
            _trigger_event.clear()
            logger.info("New Releases scanner: starting scan")
            try:
                run_scan(db_path)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Unhandled exception in scan loop: %s", exc)
            last_scan_time = time.monotonic()

        # Sleep in short increments so the trigger event is responsive
        _trigger_event.wait(timeout=_LOOP_POLL_SECONDS)


def start(db_path: str) -> None:
    """Start the release scanner daemon thread.

    Safe to call multiple times — a running thread is reused.
    Must be called after ``backend.start()`` in ``main.py``.
    """
    global _scanner_thread

    with _scanner_lock:
        if _scanner_thread is not None and _scanner_thread.is_alive():
            logger.debug("New Releases scanner already running")
            return

        if _scanner_thread is not None:
            logger.warning("New Releases scanner thread died; restarting")

        _scanner_thread = threading.Thread(
            target=_scan_loop,
            args=(db_path,),
            daemon=True,
            name="ReleaseScannerService",
        )
        _scanner_thread.start()

    logger.info("New Releases scanner started (interval=%.0fh)", _scan_interval_seconds() / 3600)


def trigger_scan() -> None:
    """Request an immediate scan, bypassing the sleep interval.

    Called by the ``POST /api/new-releases/scan-now`` route.
    Thread-safe; returns immediately — the loop picks it up within
    :const:`_LOOP_POLL_SECONDS` seconds.
    """
    _trigger_event.set()
    logger.info("New Releases scanner: immediate scan triggered")
