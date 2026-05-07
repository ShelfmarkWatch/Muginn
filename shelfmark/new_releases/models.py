"""Data models for the New Releases feature."""

from enum import StrEnum
from typing import Any


class FollowState(StrEnum):
    """Whether the scanner should process a tracked author."""

    ACTIVE = "active"
    IGNORED = "ignored"


class CandidateStatus(StrEnum):
    """Lifecycle states for a release candidate."""

    NEW = "new"
    SEEN = "seen"
    REQUESTED = "requested"
    DOWNLOADED = "downloaded"
    DISMISSED = "dismissed"
    OWNED = "owned"


class ConfidenceBand(StrEnum):
    """Human-readable confidence tier derived from the numeric score."""

    HIGH = "high"
    POSSIBLE = "possible"
    LOW = "low"


class ScanRunStatus(StrEnum):
    """Terminal/in-progress states for a release_scan_runs row."""

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    PARTIAL = "partial"


# Frozensets for fast membership checks.
VALID_FOLLOW_STATES: frozenset[str] = frozenset(FollowState)
VALID_CANDIDATE_STATUSES: frozenset[str] = frozenset(CandidateStatus)
VALID_CONFIDENCE_BANDS: frozenset[str] = frozenset(ConfidenceBand)
VALID_SCAN_RUN_STATUSES: frozenset[str] = frozenset(ScanRunStatus)


def normalize_candidate_status(status: str) -> str:
    """Return a normalised candidate status, raising ValueError on invalid input."""
    normalised = status.strip().lower()
    if normalised not in VALID_CANDIDATE_STATUSES:
        msg = (
            f"Invalid candidate status: {status!r}. "
            f"Must be one of {sorted(VALID_CANDIDATE_STATUSES)}"
        )
        raise ValueError(msg)
    return normalised


# Type aliases — DB layer returns plain dicts (sqlite3.Row → dict[str, Any]).
# Not TypedDicts so that they stay consistent with the rest of the codebase.
TrackedAuthor = dict[str, Any]
ReleaseCandidate = dict[str, Any]
ReleaseScanRun = dict[str, Any]
