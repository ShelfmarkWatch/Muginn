"""Data models for the Author Watch feature."""

from enum import StrEnum
from typing import Any


class AutoAction(StrEnum):
    """What the scanner does when it finds a new book for a watched author."""

    REQUEST = "request"
    WATCHLIST = "watchlist"


class ActionTaken(StrEnum):
    """Outcome recorded in author_watch_seen_books.action_taken."""

    REQUESTED = "requested"
    WATCHLISTED = "watchlisted"
    SKIPPED = "skipped"


VALID_AUTO_ACTIONS: frozenset[str] = frozenset(AutoAction)
VALID_ACTION_TAKEN: frozenset[str] = frozenset(ActionTaken)


def normalize_auto_action(value: str) -> str:
    """Return a normalised auto_action string, raising ValueError on invalid input."""
    normalised = value.strip().lower()
    if normalised not in VALID_AUTO_ACTIONS:
        msg = f"Invalid auto_action: {value!r}. Must be one of {sorted(VALID_AUTO_ACTIONS)}"
        raise ValueError(msg)
    return normalised


# Type aliases — DB rows are returned as plain dicts throughout the codebase.
AuthorWatch = dict[str, Any]
AuthorWatchSeenBook = dict[str, Any]
