"""Data models for the watchlist feature."""

from enum import StrEnum
from typing import Any


class WatchlistStatus(StrEnum):
    """Lifecycle states for a watchlist entry."""

    SAVED = "saved"
    REQUESTED = "requested"
    REMOVED = "removed"


# All valid status values as a frozenset for fast membership checks.
VALID_WATCHLIST_STATUSES: frozenset[str] = frozenset(WatchlistStatus)


def normalize_watchlist_status(status: str) -> str:
    """Return a normalised watchlist status string, raising ValueError on invalid input."""
    normalised = status.strip().lower()
    if normalised not in VALID_WATCHLIST_STATUSES:
        msg = f"Invalid watchlist status: {status!r}. Must be one of {sorted(VALID_WATCHLIST_STATUSES)}"
        raise ValueError(msg)
    return normalised


# Type alias — the DB layer returns plain dicts (sqlite3.Row → dict) matching this shape.
# Kept as a type comment rather than a TypedDict to stay consistent with how the rest of
# user_db.py represents rows (dict[str, Any] everywhere, no TypedDict).
WatchlistEntry = dict[str, Any]
