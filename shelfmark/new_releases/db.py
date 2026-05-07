"""SQLite query helpers for the New Releases tables.

All functions accept a ``db_path`` string and open/close their own connection,
matching the pattern used in ``shelfmark/watchlist/db.py`` and
``shelfmark/core/user_db.py``.

Tables managed here:
  - ``tracked_authors``      — CWA-sourced authors the scanner watches
  - ``release_candidates``   — books surfaced per author, scored and banded
  - ``release_matches``      — per-candidate match records against owned books
  - ``release_scan_runs``    — audit log of each scanner invocation
"""

import json
import sqlite3
from typing import Any

from shelfmark.core.logger import setup_logger
from shelfmark.new_releases.models import (
    CandidateStatus,
    ConfidenceBand,
    FollowState,
    ReleaseCandidate,
    ReleaseScanRun,
    ScanRunStatus,
    TrackedAuthor,
    normalize_candidate_status,
)

logger = setup_logger(__name__)

# Maximum JSON payload size for book_data — matches watchlist/db.py and requests_service.py.
_MAX_BOOK_DATA_BYTES = 10 * 1024  # 10 KB


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _serialize_book_data(book_data: dict[str, Any]) -> str:
    """Serialise ``book_data`` to JSON with the same size-cap logic as the watchlist."""
    if not isinstance(book_data, dict):
        msg = "book_data must be a dict"
        raise TypeError(msg)
    serialised = json.dumps(book_data)
    if len(serialised.encode()) > _MAX_BOOK_DATA_BYTES:
        truncated = dict(book_data)
        if isinstance(truncated.get("description"), str):
            truncated["description"] = truncated["description"][:500]
            serialised = json.dumps(truncated)
        if len(serialised.encode()) > _MAX_BOOK_DATA_BYTES:
            msg = (
                f"book_data exceeds the {_MAX_BOOK_DATA_BYTES}-byte limit "
                f"({len(serialised.encode())} bytes)"
            )
            raise ValueError(msg)
    return serialised


def _parse_candidate(row: sqlite3.Row | None) -> ReleaseCandidate | None:
    """Convert a row to a dict with ``book_data`` parsed from JSON and
    ``reason_json`` parsed to a list."""
    if row is None:
        return None
    payload: dict[str, Any] = dict(row)
    for field in ("book_data", "reason_json"):
        raw = payload.get(field)
        if raw is not None:
            try:
                payload[field] = json.loads(raw)
            except (ValueError, TypeError):
                payload[field] = {} if field == "book_data" else []
    return payload


def _parse_candidates(rows: list[sqlite3.Row]) -> list[ReleaseCandidate]:
    results: list[ReleaseCandidate] = []
    for row in rows:
        parsed = _parse_candidate(row)
        if parsed is not None:
            results.append(parsed)
    return results


# ---------------------------------------------------------------------------
# tracked_authors
# ---------------------------------------------------------------------------


def upsert_tracked_author(
    db_path: str,
    name: str,
    *,
    owned_book_count: int = 0,
    hardcover_author_id: int | None = None,
    openlibrary_author_key: str | None = None,
) -> TrackedAuthor:
    """Insert a new tracked author or update ``owned_book_count`` for an existing one.

    ``name`` is the unique key (Calibre author name).  Provider IDs are only
    updated when a non-None value is supplied so that subsequent CWA syncs do
    not clobber IDs resolved by the scanner.

    Returns the up-to-date row as a plain dict.
    """
    conn = _connect(db_path)
    try:
        existing = conn.execute(
            "SELECT * FROM tracked_authors WHERE name = ?", (name,)
        ).fetchone()

        if existing is None:
            cursor = conn.execute(
                """
                INSERT INTO tracked_authors
                    (name, owned_book_count, hardcover_author_id, openlibrary_author_key)
                VALUES (?, ?, ?, ?)
                """,
                (name, owned_book_count, hardcover_author_id, openlibrary_author_key),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM tracked_authors WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        else:
            # Always refresh owned_book_count; only overwrite provider IDs when given.
            hc_id = hardcover_author_id if hardcover_author_id is not None else existing["hardcover_author_id"]
            ol_key = openlibrary_author_key if openlibrary_author_key is not None else existing["openlibrary_author_key"]
            conn.execute(
                """
                UPDATE tracked_authors
                SET owned_book_count = ?,
                    hardcover_author_id = ?,
                    openlibrary_author_key = ?
                WHERE id = ?
                """,
                (owned_book_count, hc_id, ol_key, existing["id"]),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM tracked_authors WHERE id = ?", (existing["id"],)
            ).fetchone()

        result = _row(row)
        if result is None:
            msg = f"tracked_author for '{name}' not found after upsert"
            raise RuntimeError(msg)
        return result
    finally:
        conn.close()


def list_tracked_authors(
    db_path: str,
    *,
    due_only: bool = False,
) -> list[TrackedAuthor]:
    """Return all active tracked authors.

    When ``due_only=True`` only authors whose ``next_scan_due_at`` is in the
    past (or NULL, meaning never scanned) are returned — used by the scanner
    to build its work list.
    """
    if due_only:
        query = """
            SELECT * FROM tracked_authors
            WHERE follow_state = ?
              AND (next_scan_due_at IS NULL OR next_scan_due_at <= datetime('now'))
            ORDER BY next_scan_due_at ASC NULLS FIRST, id ASC
        """
    else:
        query = """
            SELECT * FROM tracked_authors
            WHERE follow_state = ?
            ORDER BY name ASC
        """
    conn = _connect(db_path)
    try:
        rows = conn.execute(query, (FollowState.ACTIVE,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_tracked_author(db_path: str, author_id: int) -> TrackedAuthor | None:
    """Fetch a single tracked author by primary key."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM tracked_authors WHERE id = ?", (author_id,)
        ).fetchone()
        return _row(row)
    finally:
        conn.close()


def set_author_follow_state(
    db_path: str,
    author_id: int,
    follow_state: str,
) -> bool:
    """Set ``follow_state`` to ``'active'`` or ``'ignored'``.

    Returns ``True`` when a row was updated, ``False`` when not found.
    """
    if follow_state not in (FollowState.ACTIVE, FollowState.IGNORED):
        msg = f"Invalid follow_state: {follow_state!r}"
        raise ValueError(msg)
    conn = _connect(db_path)
    try:
        result = conn.execute(
            "UPDATE tracked_authors SET follow_state = ? WHERE id = ?",
            (follow_state, author_id),
        )
        conn.commit()
        return result.rowcount > 0
    finally:
        conn.close()


def update_author_scan_times(
    db_path: str,
    author_id: int,
    *,
    interval_hours: int,
) -> None:
    """Record that a scan just completed and schedule the next one."""
    conn = _connect(db_path)
    try:
        conn.execute(
            """
            UPDATE tracked_authors
            SET last_scanned_at  = datetime('now'),
                next_scan_due_at = datetime('now', ? || ' hours')
            WHERE id = ?
            """,
            (str(interval_hours), author_id),
        )
        conn.commit()
    finally:
        conn.close()


def update_author_provider_ids(
    db_path: str,
    author_id: int,
    *,
    hardcover_author_id: int | None = None,
    openlibrary_author_key: str | None = None,
) -> None:
    """Persist resolved provider IDs discovered during a scan."""
    conn = _connect(db_path)
    try:
        if hardcover_author_id is not None:
            conn.execute(
                "UPDATE tracked_authors SET hardcover_author_id = ? WHERE id = ?",
                (hardcover_author_id, author_id),
            )
        if openlibrary_author_key is not None:
            conn.execute(
                "UPDATE tracked_authors SET openlibrary_author_key = ? WHERE id = ?",
                (openlibrary_author_key, author_id),
            )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# release_candidates
# ---------------------------------------------------------------------------


def upsert_release_candidate(
    db_path: str,
    tracked_author_id: int,
    provider: str,
    provider_id: str,
    *,
    title: str,
    author: str | None = None,
    release_date: str | None = None,
    isbn_13: str | None = None,
    asin: str | None = None,
    cover_url: str | None = None,
    series_name: str | None = None,
    series_position: float | None = None,
    confidence_score: int = 0,
    confidence_band: str = ConfidenceBand.LOW,
    reason_json: list[str] | None = None,
    book_data: dict[str, Any] | None = None,
) -> ReleaseCandidate:
    """Insert a new candidate or refresh metadata on an existing one.

    The unique key is ``(tracked_author_id, provider, provider_id)``.  On
    conflict the ``last_seen_at``, score, band, reasons, and metadata blob are
    updated but the ``status`` is left unchanged — a dismissed candidate stays
    dismissed even if the scanner sees it again.

    Returns the up-to-date candidate row with ``book_data`` and
    ``reason_json`` parsed from JSON.
    """
    serialised_book = _serialize_book_data(book_data or {})
    serialised_reasons = json.dumps(reason_json or [])

    conn = _connect(db_path)
    try:
        existing = conn.execute(
            "SELECT * FROM release_candidates WHERE tracked_author_id = ? AND provider = ? AND provider_id = ?",
            (tracked_author_id, provider, provider_id),
        ).fetchone()

        if existing is None:
            cursor = conn.execute(
                """
                INSERT INTO release_candidates (
                    tracked_author_id, provider, provider_id,
                    title, author, release_date, isbn_13, asin,
                    cover_url, series_name, series_position,
                    confidence_score, confidence_band, reason_json, book_data
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tracked_author_id, provider, provider_id,
                    title, author, release_date, isbn_13, asin,
                    cover_url, series_name, series_position,
                    confidence_score, confidence_band, serialised_reasons, serialised_book,
                ),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM release_candidates WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        else:
            conn.execute(
                """
                UPDATE release_candidates
                SET title            = ?,
                    author           = ?,
                    release_date     = ?,
                    isbn_13          = ?,
                    asin             = ?,
                    cover_url        = ?,
                    series_name      = ?,
                    series_position  = ?,
                    confidence_score = ?,
                    confidence_band  = ?,
                    reason_json      = ?,
                    book_data        = ?,
                    last_seen_at     = datetime('now'),
                    updated_at       = datetime('now')
                WHERE id = ?
                """,
                (
                    title, author, release_date, isbn_13, asin,
                    cover_url, series_name, series_position,
                    confidence_score, confidence_band,
                    serialised_reasons, serialised_book,
                    existing["id"],
                ),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM release_candidates WHERE id = ?", (existing["id"],)
            ).fetchone()

        result = _parse_candidate(row)
        if result is None:
            msg = "release_candidate not found after upsert"
            raise RuntimeError(msg)
        return result
    finally:
        conn.close()


def get_release_candidate(db_path: str, candidate_id: int) -> ReleaseCandidate | None:
    """Fetch a single candidate by primary key."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM release_candidates WHERE id = ?", (candidate_id,)
        ).fetchone()
        return _parse_candidate(row)
    finally:
        conn.close()


def get_unread_count(
    db_path: str,
    *,
    min_confidence: int = 0,
) -> int:
    """Return the number of ``new`` candidates at or above ``min_confidence``.

    Used by the homepage badge — intentionally fast (single COUNT query).
    """
    conn = _connect(db_path)
    try:
        row = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM release_candidates
            WHERE status = ? AND confidence_score >= ?
            """,
            (CandidateStatus.NEW, min_confidence),
        ).fetchone()
        return int(row["cnt"]) if row else 0
    finally:
        conn.close()


def list_release_candidates(
    db_path: str,
    *,
    statuses: list[str] | None = None,
    min_confidence: int = 0,
    limit: int | None = None,
) -> list[ReleaseCandidate]:
    """Return candidates, optionally filtered by status and confidence.

    Defaults to ``new`` status only.  Results are ordered by confidence
    descending, then release_date ascending (soonest first), then id.
    """
    if statuses is None:
        statuses = [CandidateStatus.NEW]

    normalised = [normalize_candidate_status(s) for s in statuses]
    placeholders = ", ".join("?" * len(normalised))
    params: list[Any] = list(normalised) + [min_confidence]

    query = f"""
        SELECT * FROM release_candidates
        WHERE status IN ({placeholders})
          AND confidence_score >= ?
        ORDER BY confidence_score DESC, release_date ASC NULLS LAST, id ASC
    """
    if limit is not None:
        query += f" LIMIT {int(limit)}"

    conn = _connect(db_path)
    try:
        rows = conn.execute(query, params).fetchall()
        return _parse_candidates(rows)
    finally:
        conn.close()


def update_candidate_status(
    db_path: str,
    candidate_id: int,
    status: str,
) -> bool:
    """Transition a candidate to a new status.

    Returns ``True`` if a row was updated, ``False`` if not found.
    Raises ``ValueError`` for invalid status values.
    """
    normalised = normalize_candidate_status(status)
    conn = _connect(db_path)
    try:
        result = conn.execute(
            """
            UPDATE release_candidates
            SET status = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (normalised, candidate_id),
        )
        conn.commit()
        return result.rowcount > 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# release_scan_runs
# ---------------------------------------------------------------------------


def begin_scan_run(db_path: str) -> ReleaseScanRun:
    """Insert a new ``running`` scan run record and return it."""
    conn = _connect(db_path)
    try:
        cursor = conn.execute(
            "INSERT INTO release_scan_runs (status) VALUES (?)",
            (ScanRunStatus.RUNNING,),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM release_scan_runs WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        result = _row(row)
        if result is None:
            msg = "release_scan_run not found after insert"
            raise RuntimeError(msg)
        return result
    finally:
        conn.close()


def finalize_scan_run(
    db_path: str,
    run_id: int,
    *,
    status: str,
    authors_scanned: int = 0,
    candidates_new: int = 0,
    candidates_updated: int = 0,
    error_message: str | None = None,
) -> ReleaseScanRun:
    """Mark a scan run as finished with final counts and status.

    Raises ``ValueError`` for invalid status values.
    Raises ``RuntimeError`` if the run is not found.
    """
    from shelfmark.new_releases.models import VALID_SCAN_RUN_STATUSES

    normalised = status.strip().lower()
    if normalised not in VALID_SCAN_RUN_STATUSES:
        msg = f"Invalid scan run status: {status!r}"
        raise ValueError(msg)

    conn = _connect(db_path)
    try:
        result = conn.execute(
            """
            UPDATE release_scan_runs
            SET finished_at        = datetime('now'),
                status             = ?,
                authors_scanned    = ?,
                candidates_new     = ?,
                candidates_updated = ?,
                error_message      = ?
            WHERE id = ?
            """,
            (normalised, authors_scanned, candidates_new, candidates_updated,
             error_message, run_id),
        )
        conn.commit()
        if result.rowcount == 0:
            msg = f"release_scan_run {run_id} not found"
            raise RuntimeError(msg)
        row = conn.execute(
            "SELECT * FROM release_scan_runs WHERE id = ?", (run_id,)
        ).fetchone()
        final = _row(row)
        if final is None:
            msg = f"release_scan_run {run_id} not found after update"
            raise RuntimeError(msg)
        return final
    finally:
        conn.close()


def get_last_scan_run(db_path: str) -> ReleaseScanRun | None:
    """Return the most recently started scan run, or None if none exist."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM release_scan_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return _row(row)
    finally:
        conn.close()
