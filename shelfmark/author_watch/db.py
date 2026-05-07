"""SQLite query helpers for author_watches and author_watch_seen_books tables.

All functions accept a ``db_path`` string and open+close their own connection,
matching the pattern used throughout the rest of the codebase.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from shelfmark.core.logger import setup_logger
from shelfmark.author_watch.models import (
    AuthorWatch,
    AuthorWatchSeenBook,
    normalize_auto_action,
)

logger = setup_logger(__name__)

_VALID_CONTENT_TYPES: frozenset[str] = frozenset({"ebook", "audiobook"})


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _parse_watch(row: sqlite3.Row | None) -> AuthorWatch | None:
    if row is None:
        return None
    return dict(row)


def _parse_watches(rows: list[sqlite3.Row]) -> list[AuthorWatch]:
    return [dict(r) for r in rows]


def _normalize_content_type(value: object) -> str:
    ct = str(value or "").strip().lower()
    return ct if ct in _VALID_CONTENT_TYPES else "ebook"


def _normalize_user_id(value: object) -> int | None:
    """Return an int user_id or None for anonymous / no-auth mode."""
    if value is None:
        return None
    try:
        uid = int(value)
        return uid if uid > 0 else None
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Watches CRUD
# ---------------------------------------------------------------------------


def add_author_watch(
    db_path: str,
    user_id: int | None,
    author_name: str,
    *,
    hardcover_author_id: int | None = None,
    ol_key: str | None = None,
    auto_action: str = "request",
    content_type: str = "ebook",
) -> AuthorWatch:
    """Insert a new author watch row and return it.

    Does NOT enforce uniqueness — callers should check for duplicates first
    via ``get_author_watch_by_name`` if they want idempotent adds.
    """
    normalised_action = normalize_auto_action(auto_action)
    normalised_ct = _normalize_content_type(content_type)
    uid = _normalize_user_id(user_id)
    clean_name = str(author_name or "").strip()
    if not clean_name:
        msg = "author_name must not be empty"
        raise ValueError(msg)

    conn = _connect(db_path)
    try:
        cursor = conn.execute(
            """
            INSERT INTO author_watches
                (user_id, author_name, hardcover_author_id, openlibrary_author_key,
                 auto_action, content_type, enabled)
            VALUES (?, ?, ?, ?, ?, ?, 1)
            """,
            (uid, clean_name, hardcover_author_id, ol_key, normalised_action, normalised_ct),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM author_watches WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        result = _parse_watch(row)
        if result is None:
            msg = "Failed to retrieve newly created author watch"
            raise RuntimeError(msg)
        return result
    finally:
        conn.close()


def get_author_watch_by_name(
    db_path: str,
    user_id: int | None,
    author_name: str,
) -> AuthorWatch | None:
    """Return an existing watch for (user_id, author_name), or None."""
    uid = _normalize_user_id(user_id)
    clean_name = str(author_name or "").strip()
    conn = _connect(db_path)
    try:
        if uid is None:
            row = conn.execute(
                "SELECT * FROM author_watches WHERE user_id IS NULL AND author_name = ? LIMIT 1",
                (clean_name,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM author_watches WHERE user_id = ? AND author_name = ? LIMIT 1",
                (uid, clean_name),
            ).fetchone()
        return _parse_watch(row)
    finally:
        conn.close()


def get_author_watch(
    db_path: str,
    watch_id: int,
    user_id: int | None,
) -> AuthorWatch | None:
    """Return a watch row by id, scoped to user_id (or anonymous)."""
    uid = _normalize_user_id(user_id)
    conn = _connect(db_path)
    try:
        if uid is None:
            row = conn.execute(
                "SELECT * FROM author_watches WHERE id = ? AND user_id IS NULL",
                (watch_id,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM author_watches WHERE id = ? AND user_id = ?",
                (watch_id, uid),
            ).fetchone()
        return _parse_watch(row)
    finally:
        conn.close()


def list_author_watches(
    db_path: str,
    user_id: int | None,
    *,
    enabled_only: bool = False,
) -> list[AuthorWatch]:
    """Return all watches for a user, optionally filtered to enabled ones only."""
    uid = _normalize_user_id(user_id)
    conn = _connect(db_path)
    try:
        if uid is None:
            base = "SELECT * FROM author_watches WHERE user_id IS NULL"
        else:
            base = "SELECT * FROM author_watches WHERE user_id = ?"

        if enabled_only:
            base += " AND enabled = 1"
        base += " ORDER BY added_at DESC"

        if uid is None:
            rows = conn.execute(base).fetchall()
        else:
            rows = conn.execute(base, (uid,)).fetchall()
        return _parse_watches(rows)
    finally:
        conn.close()


def get_all_enabled_watches(db_path: str) -> list[AuthorWatch]:
    """Return all enabled watches across all users — used by the scanner."""
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM author_watches WHERE enabled = 1 ORDER BY last_scanned_at ASC NULLS FIRST"
        ).fetchall()
        return _parse_watches(rows)
    finally:
        conn.close()


def remove_author_watch(
    db_path: str,
    watch_id: int,
    user_id: int | None,
) -> bool:
    """Hard-delete a watch row. Returns True if a row was deleted."""
    uid = _normalize_user_id(user_id)
    conn = _connect(db_path)
    try:
        if uid is None:
            cursor = conn.execute(
                "DELETE FROM author_watches WHERE id = ? AND user_id IS NULL",
                (watch_id,),
            )
        else:
            cursor = conn.execute(
                "DELETE FROM author_watches WHERE id = ? AND user_id = ?",
                (watch_id, uid),
            )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def update_author_watch(
    db_path: str,
    watch_id: int,
    user_id: int | None,
    *,
    auto_action: str | None = None,
    enabled: bool | None = None,
) -> AuthorWatch | None:
    """Update mutable fields on a watch. Returns the updated row or None if not found."""
    uid = _normalize_user_id(user_id)
    updates: list[str] = []
    params: list[Any] = []

    if auto_action is not None:
        updates.append("auto_action = ?")
        params.append(normalize_auto_action(auto_action))
    if enabled is not None:
        updates.append("enabled = ?")
        params.append(1 if enabled else 0)

    if not updates:
        return get_author_watch(db_path, watch_id, user_id)

    conn = _connect(db_path)
    try:
        params.append(watch_id)
        if uid is None:
            params.append(None)
            cursor = conn.execute(
                f"UPDATE author_watches SET {', '.join(updates)} WHERE id = ? AND user_id IS NULL",
                params,
            )
        else:
            params.append(uid)
            cursor = conn.execute(
                f"UPDATE author_watches SET {', '.join(updates)} WHERE id = ? AND user_id = ?",
                params,
            )
        conn.commit()
        if cursor.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT * FROM author_watches WHERE id = ?", (watch_id,)
        ).fetchone()
        return _parse_watch(row)
    finally:
        conn.close()


def update_watch_provider_ids(
    db_path: str,
    watch_id: int,
    *,
    hardcover_author_id: int | None = None,
    ol_key: str | None = None,
) -> None:
    """Persist resolved provider IDs discovered during a scan."""
    updates: list[str] = []
    params: list[Any] = []
    if hardcover_author_id is not None:
        updates.append("hardcover_author_id = ?")
        params.append(hardcover_author_id)
    if ol_key is not None:
        updates.append("openlibrary_author_key = ?")
        params.append(ol_key)
    if not updates:
        return
    params.append(watch_id)
    conn = _connect(db_path)
    try:
        conn.execute(
            f"UPDATE author_watches SET {', '.join(updates)} WHERE id = ?",
            params,
        )
        conn.commit()
    finally:
        conn.close()


def update_last_scanned(db_path: str, watch_id: int) -> None:
    """Set last_scanned_at = CURRENT_TIMESTAMP for a watch."""
    conn = _connect(db_path)
    try:
        conn.execute(
            "UPDATE author_watches SET last_scanned_at = CURRENT_TIMESTAMP WHERE id = ?",
            (watch_id,),
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Seen-books ledger
# ---------------------------------------------------------------------------


def mark_book_seen(
    db_path: str,
    watch_id: int,
    provider: str,
    provider_id: str,
    title: str,
    action_taken: str | None = None,
) -> bool:
    """Record a book as seen for this watch.

    Returns True if the row was newly inserted, False if it already existed.
    """
    conn = _connect(db_path)
    try:
        cursor = conn.execute(
            """
            INSERT INTO author_watch_seen_books
                (watch_id, provider, provider_id, title, action_taken)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (watch_id, provider, provider_id) DO NOTHING
            """,
            (watch_id, str(provider), str(provider_id), str(title or ""), action_taken),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def list_seen_books(
    db_path: str,
    watch_id: int,
) -> list[AuthorWatchSeenBook]:
    """Return all seen-book rows for a watch."""
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM author_watch_seen_books WHERE watch_id = ? ORDER BY first_seen_at DESC",
            (watch_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_seen_books_count(db_path: str, watch_id: int) -> int:
    """Return the total number of seen books for a watch."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM author_watch_seen_books WHERE watch_id = ?",
            (watch_id,),
        ).fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()
