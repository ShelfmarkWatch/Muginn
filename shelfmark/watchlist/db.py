"""SQLite query helpers for the watchlist_entries table.

All functions accept a ``db_path`` string and open+close their own connection,
matching the pattern used throughout ``shelfmark/core/user_db.py``.  No
connection pooling is done here — callers that need atomicity across multiple
operations should use ``UserDB``'s lock directly and pass a connection.

The ``book_data`` column stores the full Book-shaped JSON blob so that the
Watchlist page can render cards without a second provider round-trip.  A size
guard is applied on write to stay consistent with the guard applied to
``download_requests.book_data`` in ``requests_service.py``.
"""

import json
import sqlite3
from typing import Any

from shelfmark.core.logger import setup_logger
from shelfmark.watchlist.models import (
    WatchlistEntry,
    WatchlistStatus,
    normalize_watchlist_status,
)

logger = setup_logger(__name__)

# Maximum JSON payload size for book_data, matching requests_service.py.
_MAX_BOOK_DATA_BYTES = 10 * 1024  # 10 KB


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _serialize_book_data(book_data: dict[str, Any]) -> str:
    """Serialise ``book_data`` to JSON, enforcing the size cap."""
    if not isinstance(book_data, dict):
        msg = "book_data must be a dict"
        raise TypeError(msg)
    serialised = json.dumps(book_data)
    if len(serialised.encode()) > _MAX_BOOK_DATA_BYTES:
        # Truncate description field if present and retry once.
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


def _parse_row(row: sqlite3.Row | None) -> WatchlistEntry | None:
    """Convert a sqlite3.Row to a plain dict with ``book_data`` parsed from JSON."""
    if row is None:
        return None
    payload: dict[str, Any] = dict(row)
    raw = payload.get("book_data")
    if raw is not None:
        try:
            payload["book_data"] = json.loads(raw)
        except (ValueError, TypeError):
            payload["book_data"] = {}
    return payload


def _parse_rows(rows: list[sqlite3.Row]) -> list[WatchlistEntry]:
    results: list[WatchlistEntry] = []
    for row in rows:
        parsed = _parse_row(row)
        if parsed is not None:
            results.append(parsed)
    return results


# ---------------------------------------------------------------------------
# Public query helpers
# ---------------------------------------------------------------------------


def get_watchlist_count(db_path: str, user_id: int | None) -> int:
    """Return the number of active (``saved``) watchlist entries for a user.

    When ``user_id`` is ``None`` (no-auth mode) the count covers all anonymous
    entries (rows where ``user_id IS NULL``).
    """
    conn = _connect(db_path)
    try:
        if user_id is None:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM watchlist_entries WHERE status = ? AND user_id IS NULL",
                (WatchlistStatus.SAVED,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM watchlist_entries WHERE status = ? AND user_id = ?",
                (WatchlistStatus.SAVED, user_id),
            ).fetchone()
        return int(row["cnt"]) if row else 0
    finally:
        conn.close()


def list_watchlist_entries(
    db_path: str,
    user_id: int | None,
    *,
    statuses: list[str] | None = None,
) -> list[WatchlistEntry]:
    """Return watchlist entries for a user, optionally filtered by status.

    Defaults to returning only ``saved`` entries.  Pass ``statuses`` explicitly
    to include other states (e.g. ``["saved", "requested"]``).

    Results are ordered newest-first (``added_at DESC, id DESC``).
    """
    if statuses is None:
        statuses = [WatchlistStatus.SAVED]

    normalised = [normalize_watchlist_status(s) for s in statuses]

    placeholders = ", ".join("?" * len(normalised))
    params: list[Any] = list(normalised)

    if user_id is None:
        where = f"status IN ({placeholders}) AND user_id IS NULL"
    else:
        where = f"status IN ({placeholders}) AND user_id = ?"
        params.append(user_id)

    query = f"SELECT * FROM watchlist_entries WHERE {where} ORDER BY added_at DESC, id DESC"

    conn = _connect(db_path)
    try:
        rows = conn.execute(query, params).fetchall()
        return _parse_rows(rows)
    finally:
        conn.close()


def get_watchlist_entry(db_path: str, entry_id: int) -> WatchlistEntry | None:
    """Fetch a single watchlist entry by primary key, regardless of status."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM watchlist_entries WHERE id = ?",
            (entry_id,),
        ).fetchone()
        return _parse_row(row)
    finally:
        conn.close()


def get_watchlist_entry_by_provider(
    db_path: str,
    user_id: int | None,
    provider: str,
    provider_id: str,
) -> WatchlistEntry | None:
    """Fetch a non-removed watchlist entry matching (user_id, provider, provider_id).

    Returns ``None`` if no active (non-removed) entry is found.
    """
    if user_id is None:
        row_query = (
            "SELECT * FROM watchlist_entries "
            "WHERE provider = ? AND provider_id = ? AND status != ? AND user_id IS NULL "
            "ORDER BY id DESC LIMIT 1"
        )
        params: tuple[Any, ...] = (provider, provider_id, WatchlistStatus.REMOVED)
    else:
        row_query = (
            "SELECT * FROM watchlist_entries "
            "WHERE provider = ? AND provider_id = ? AND status != ? AND user_id = ? "
            "ORDER BY id DESC LIMIT 1"
        )
        params = (provider, provider_id, WatchlistStatus.REMOVED, user_id)

    conn = _connect(db_path)
    try:
        row = conn.execute(row_query, params).fetchone()
        return _parse_row(row)
    finally:
        conn.close()


def add_watchlist_entry(
    db_path: str,
    user_id: int | None,
    book_data: dict[str, Any],
    *,
    content_type: str = "ebook",
    note: str | None = None,
) -> WatchlistEntry:
    """Save a book to the watchlist.

    If an active (non-removed) entry already exists for the same
    (user_id, provider, provider_id), that entry is returned as-is without
    inserting a duplicate.  This makes the operation idempotent from the
    caller's perspective.

    If a *removed* entry exists for the same key it is reinstated (status
    reset to ``saved``, ``book_data`` and ``note`` refreshed) rather than
    inserting a new row.
    """
    if not isinstance(book_data, dict):
        msg = "book_data must be a dict"
        raise TypeError(msg)

    serialised = _serialize_book_data(book_data)

    provider: str | None = book_data.get("provider") or None
    provider_id: str | None = book_data.get("provider_id") or None
    title: str = str(book_data.get("title") or "").strip()
    if not title:
        msg = "book_data must contain a non-empty 'title'"
        raise ValueError(msg)

    author: str | None = book_data.get("author") or None
    year: str | None = book_data.get("year") or book_data.get("publish_year") or None
    isbn_13: str | None = book_data.get("isbn_13") or None
    asin: str | None = book_data.get("asin") or None
    cover_url: str | None = book_data.get("cover_url") or None
    series_name: str | None = book_data.get("series_name") or None
    series_position_raw = book_data.get("series_position")
    series_position: float | None = (
        float(series_position_raw) if series_position_raw is not None else None
    )

    conn = _connect(db_path)
    try:
        # --- Check for an existing non-removed entry (idempotent save) ---
        if provider and provider_id:
            existing = get_watchlist_entry_by_provider(db_path, user_id, provider, provider_id)
            if existing and existing["status"] != WatchlistStatus.REMOVED:
                return existing

        # --- Check for a removed entry to reinstate ---
        removed_row: sqlite3.Row | None = None
        if provider and provider_id:
            if user_id is None:
                removed_row = conn.execute(
                    "SELECT * FROM watchlist_entries "
                    "WHERE provider = ? AND provider_id = ? AND status = ? AND user_id IS NULL "
                    "ORDER BY id DESC LIMIT 1",
                    (provider, provider_id, WatchlistStatus.REMOVED),
                ).fetchone()
            else:
                removed_row = conn.execute(
                    "SELECT * FROM watchlist_entries "
                    "WHERE provider = ? AND provider_id = ? AND status = ? AND user_id = ? "
                    "ORDER BY id DESC LIMIT 1",
                    (provider, provider_id, WatchlistStatus.REMOVED, user_id),
                ).fetchone()

        if removed_row is not None:
            entry_id = removed_row["id"]
            conn.execute(
                """
                UPDATE watchlist_entries
                SET status = ?,
                    book_data = ?,
                    note = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (WatchlistStatus.SAVED, serialised, note, entry_id),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM watchlist_entries WHERE id = ?", (entry_id,)
            ).fetchone()
            result = _parse_row(row)
            if result is None:
                msg = f"Watchlist entry {entry_id} not found after reinstatement"
                raise ValueError(msg)
            return result

        # --- Insert a fresh entry ---
        cursor = conn.execute(
            """
            INSERT INTO watchlist_entries (
                user_id,
                status,
                provider,
                provider_id,
                title,
                author,
                year,
                isbn_13,
                asin,
                cover_url,
                series_name,
                series_position,
                content_type,
                book_data,
                note
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                WatchlistStatus.SAVED,
                provider,
                provider_id,
                title,
                author,
                year,
                isbn_13,
                asin,
                cover_url,
                series_name,
                series_position,
                content_type,
                serialised,
                note,
            ),
        )
        entry_id = cursor.lastrowid
        conn.commit()
        row = conn.execute(
            "SELECT * FROM watchlist_entries WHERE id = ?", (entry_id,)
        ).fetchone()
        result = _parse_row(row)
        if result is None:
            msg = f"Watchlist entry {entry_id} not found after insertion"
            raise ValueError(msg)
        return result
    finally:
        conn.close()


def remove_watchlist_entry(
    db_path: str,
    entry_id: int,
    user_id: int | None,
) -> bool:
    """Soft-delete a watchlist entry by setting ``status = 'removed'``.

    Returns ``True`` if a row was updated, ``False`` if the entry was not found
    or does not belong to ``user_id``.
    """
    conn = _connect(db_path)
    try:
        if user_id is None:
            result = conn.execute(
                "UPDATE watchlist_entries SET status = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ? AND user_id IS NULL AND status != ?",
                (WatchlistStatus.REMOVED, entry_id, WatchlistStatus.REMOVED),
            )
        else:
            result = conn.execute(
                "UPDATE watchlist_entries SET status = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ? AND user_id = ? AND status != ?",
                (WatchlistStatus.REMOVED, entry_id, user_id, WatchlistStatus.REMOVED),
            )
        conn.commit()
        return result.rowcount > 0
    finally:
        conn.close()


def mark_watchlist_entry_requested(
    db_path: str,
    entry_id: int,
    request_id: int,
) -> WatchlistEntry:
    """Transition a watchlist entry to ``requested`` and record the linked request ID.

    Raises ``ValueError`` if the entry is not found or is already in a terminal
    state (``removed``).
    """
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM watchlist_entries WHERE id = ?", (entry_id,)
        ).fetchone()
        if row is None:
            msg = f"Watchlist entry {entry_id} not found"
            raise ValueError(msg)
        if row["status"] == WatchlistStatus.REMOVED:
            msg = f"Watchlist entry {entry_id} has been removed and cannot be requested"
            raise ValueError(msg)

        conn.execute(
            """
            UPDATE watchlist_entries
            SET status = ?,
                request_id = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (WatchlistStatus.REQUESTED, request_id, entry_id),
        )
        conn.commit()
        updated_row = conn.execute(
            "SELECT * FROM watchlist_entries WHERE id = ?", (entry_id,)
        ).fetchone()
        result = _parse_row(updated_row)
        if result is None:
            msg = f"Watchlist entry {entry_id} not found after update"
            raise ValueError(msg)
        return result
    finally:
        conn.close()


def update_watchlist_note(
    db_path: str,
    entry_id: int,
    user_id: int | None,
    note: str | None,
) -> WatchlistEntry:
    """Update the personal note on a watchlist entry.

    Raises ``ValueError`` if the entry is not found or does not belong to
    ``user_id``.
    """
    conn = _connect(db_path)
    try:
        if user_id is None:
            result = conn.execute(
                "UPDATE watchlist_entries SET note = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ? AND user_id IS NULL",
                (note, entry_id),
            )
        else:
            result = conn.execute(
                "UPDATE watchlist_entries SET note = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ? AND user_id = ?",
                (note, entry_id, user_id),
            )
        if result.rowcount == 0:
            msg = f"Watchlist entry {entry_id} not found"
            raise ValueError(msg)
        conn.commit()
        row = conn.execute(
            "SELECT * FROM watchlist_entries WHERE id = ?", (entry_id,)
        ).fetchone()
        parsed = _parse_row(row)
        if parsed is None:
            msg = f"Watchlist entry {entry_id} not found after update"
            raise ValueError(msg)
        return parsed
    finally:
        conn.close()
