"""Confidence scoring for New Releases candidates.

All functions are pure — no DB access, no I/O.  The scorer takes a candidate
dict (from ``release_candidates`` rows or raw provider data) and a list of
owned-book dicts (from the CWA / Calibre DB) and returns a numeric score plus
a list of human-readable reason strings for debugging and UI display.

Score weights (from the plan):

  Signal                        Weight
  ─────────────────────────────────────
  Exact author match            +50
  Title similarity ≥ 0.8        +20  (partial credit for 0.5–0.79)
  Same series                   +15
  Shared ISBN-13                +25
  Shared ASIN                   +25
  In release window             +10
  Not primary / co-author       −20
  Likely alternate edition      −15
  Anthology / compilation       −10

Confidence bands:
  ≥ 70  → "high"
  45–69 → "possible"
  < 45  → "low"
"""

import re
import unicodedata
from datetime import date, timedelta
from typing import Any

# ---------------------------------------------------------------------------
# Public constants
# ---------------------------------------------------------------------------

CONFIDENCE_HIGH = 70
CONFIDENCE_POSSIBLE = 45

# How many days before/after today counts as "in the release window".
RELEASE_WINDOW_PAST_DAYS = 180
RELEASE_WINDOW_FUTURE_DAYS = 120

# ---------------------------------------------------------------------------
# Text normalisation helpers
# ---------------------------------------------------------------------------

# Articles stripped from titles before comparison.
_ARTICLES = frozenset({"a", "an", "the"})

# Punctuation / noise characters removed during normalisation.
_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
_WHITESPACE_RE = re.compile(r"\s+")

# Anthology / compilation signal words.
_ANTHOLOGY_WORDS = frozenset({
    "anthology", "anthology.", "collection", "omnibus", "compendium",
    "sampler", "stories", "tales", "best of", "selected", "complete works",
})

# Words that signal an alternate edition rather than a new title.
_EDITION_WORDS = frozenset({
    "anniversary", "illustrated", "annotated", "revised", "expanded",
    "reprint", "deluxe", "collector", "special edition", "definitive",
    "unabridged", "abridged", "adapted", "graphic novel", "manga",
})


def normalize_author_name(name: str) -> str:
    """Normalise an author name for fuzzy comparison.

    Strips accents, lowercases, removes punctuation, and sorts tokens so that
    "Le Guin, Ursula K." and "Ursula K. Le Guin" produce the same output.
    """
    if not name:
        return ""
    # NFKD decomposition → drop combining characters (accents)
    nfkd = unicodedata.normalize("NFKD", name)
    ascii_name = "".join(c for c in nfkd if not unicodedata.combining(c))
    lower = ascii_name.lower()
    # Remove punctuation except spaces
    clean = _PUNCT_RE.sub(" ", lower)
    tokens = _WHITESPACE_RE.split(clean.strip())
    # Drop empty tokens and single initials that vary between sources
    meaningful = [t for t in tokens if len(t) > 1]
    return " ".join(sorted(meaningful))


def normalize_title(title: str) -> str:
    """Normalise a book title for fuzzy comparison.

    Strips leading articles, accents, punctuation, and lowercases.
    """
    if not title:
        return ""
    nfkd = unicodedata.normalize("NFKD", title)
    ascii_title = "".join(c for c in nfkd if not unicodedata.combining(c))
    lower = ascii_title.lower()
    clean = _PUNCT_RE.sub(" ", lower)
    tokens = _WHITESPACE_RE.split(clean.strip())
    # Drop leading article
    if tokens and tokens[0] in _ARTICLES:
        tokens = tokens[1:]
    return " ".join(tokens)


def _token_overlap_ratio(a: str, b: str) -> float:
    """Return the Jaccard similarity of word-token sets for two normalised strings."""
    if not a or not b:
        return 0.0
    set_a = set(a.split())
    set_b = set(b.split())
    if not set_a or not set_b:
        return 0.0
    intersection = set_a & set_b
    union = set_a | set_b
    return len(intersection) / len(union)


def _authors_match(candidate_author: str, owned_author: str) -> bool:
    """Return True when two author names normalise to the same tokens."""
    return (
        bool(candidate_author)
        and bool(owned_author)
        and normalize_author_name(candidate_author) == normalize_author_name(owned_author)
    )


# ---------------------------------------------------------------------------
# Release-window helper
# ---------------------------------------------------------------------------


def _parse_release_date(release_date: str | None) -> date | None:
    """Parse a partial or full ISO-8601 date string into a ``date`` object.

    Handles ``"YYYY"``, ``"YYYY-MM"``, and ``"YYYY-MM-DD"`` formats.
    Returns ``None`` when the string is absent or unparseable.
    """
    if not release_date:
        return None
    parts = release_date.strip().split("-")
    try:
        if len(parts) == 1:
            return date(int(parts[0]), 1, 1)
        if len(parts) == 2:
            return date(int(parts[0]), int(parts[1]), 1)
        return date(int(parts[0]), int(parts[1]), int(parts[2]))
    except (ValueError, IndexError):
        return None


def _in_release_window(
    release_date: str | None,
    *,
    past_days: int = RELEASE_WINDOW_PAST_DAYS,
    future_days: int = RELEASE_WINDOW_FUTURE_DAYS,
) -> bool:
    """Return True when the release date falls within the configured window."""
    parsed = _parse_release_date(release_date)
    if parsed is None:
        return False
    today = date.today()
    return (today - timedelta(days=past_days)) <= parsed <= (today + timedelta(days=future_days))


# ---------------------------------------------------------------------------
# Edition / anthology detection helpers
# ---------------------------------------------------------------------------


def _is_likely_alternate_edition(title: str) -> bool:
    """Return True when the title contains edition-signal words."""
    norm = normalize_title(title)
    return any(word in norm for word in _EDITION_WORDS)


def _is_likely_anthology(candidate: dict[str, Any]) -> bool:
    """Return True when the candidate looks like an anthology or compilation."""
    title_norm = normalize_title(candidate.get("title") or "")
    if any(word in title_norm for word in _ANTHOLOGY_WORDS):
        return True
    # Hardcover sets compilation=True on anthology books
    book_data = candidate.get("book_data") or {}
    if isinstance(book_data, dict) and book_data.get("compilation"):
        return True
    return False


def _is_not_primary_author(candidate: dict[str, Any], tracked_author_name: str) -> bool:
    """Return True when the tracked author is not the primary/sole author.

    Uses the ``book_data`` contribution list when available; falls back to
    string prefix matching on the candidate's ``author`` field.
    """
    book_data = candidate.get("book_data") or {}
    # Hardcover populates cached_contributors as a list of contribution dicts
    contributions = (
        book_data.get("cached_contributors") or [] if isinstance(book_data, dict) else []
    )
    if contributions:
        primary = [
            c for c in contributions
            if isinstance(c, dict) and c.get("contribution", "").lower() in ("author", "")
        ]
        if primary:
            primary_names = [c.get("name", "") or c.get("author", {}).get("name", "") for c in primary]
            norm_tracked = normalize_author_name(tracked_author_name)
            return not any(_authors_match(tracked_author_name, n) for n in primary_names)

    # Fallback: candidate.author field
    candidate_author = candidate.get("author") or ""
    if not candidate_author:
        return False
    # If author string lists multiple people (comma/&/and) and tracked author
    # isn't listed first, flag as non-primary.
    parts = re.split(r",\s*|\s+(?:and|&)\s+", candidate_author, flags=re.IGNORECASE)
    if len(parts) > 1:
        return not _authors_match(tracked_author_name, parts[0])
    return False


# ---------------------------------------------------------------------------
# Owned-book matching
# ---------------------------------------------------------------------------


def is_likely_owned(
    candidate: dict[str, Any],
    owned_books: list[dict[str, Any]],
) -> bool:
    """Return True when any owned book looks like the same title as the candidate.

    Checks ISBN-13, ASIN, and then title+author token overlap (≥ 0.7).
    """
    cand_isbn = (candidate.get("isbn_13") or "").strip()
    cand_asin = (candidate.get("asin") or "").strip()
    cand_title_norm = normalize_title(candidate.get("title") or "")
    cand_author_norm = normalize_author_name(candidate.get("author") or "")

    for owned in owned_books:
        # Exact identifier match
        if cand_isbn and cand_isbn == (owned.get("isbn_13") or "").strip():
            return True
        if cand_asin and cand_asin == (owned.get("asin") or "").strip():
            return True
        # Fuzzy title + author
        owned_title_norm = normalize_title(owned.get("title") or "")
        owned_author_norm = normalize_author_name(owned.get("author") or "")
        title_sim = _token_overlap_ratio(cand_title_norm, owned_title_norm)
        if title_sim >= 0.7:
            # Author must also loosely match to avoid false positives on
            # commonly-titled books (e.g. "Collected Stories")
            if not cand_author_norm or not owned_author_norm:
                return True  # Can't discriminate — treat as owned
            author_sim = _token_overlap_ratio(cand_author_norm, owned_author_norm)
            if author_sim >= 0.5:
                return True
    return False


# ---------------------------------------------------------------------------
# Main scorer
# ---------------------------------------------------------------------------


def score_candidate(
    candidate: dict[str, Any],
    tracked_author_name: str,
    owned_books: list[dict[str, Any]],
    *,
    release_window_past_days: int = RELEASE_WINDOW_PAST_DAYS,
    release_window_future_days: int = RELEASE_WINDOW_FUTURE_DAYS,
) -> tuple[int, list[str]]:
    """Score a release candidate against an author and their owned library.

    Returns ``(score, reasons)`` where:
      - ``score`` is an integer in the range 0–100 (may be clamped).
      - ``reasons`` is a list of human-readable strings explaining each
        contributing signal, for display and debugging.

    The score does NOT check whether the book is already owned — callers
    should call ``is_likely_owned()`` first and skip scoring if True.
    """
    score = 0
    reasons: list[str] = []

    cand_author = candidate.get("author") or ""
    cand_title = candidate.get("title") or ""
    cand_series = candidate.get("series_name") or ""
    cand_isbn = (candidate.get("isbn_13") or "").strip()
    cand_asin = (candidate.get("asin") or "").strip()
    cand_release_date = candidate.get("release_date")

    # ── +50  Exact author match ───────────────────────────────────────────
    if _authors_match(tracked_author_name, cand_author):
        score += 50
        reasons.append("exact_author_match")
    else:
        # Partial credit: all tokens of the tracked name appear in the candidate's
        # normalised author field (handles "Author A and Author B" co-author strings).
        norm_tracked = normalize_author_name(tracked_author_name)
        norm_cand = normalize_author_name(cand_author)
        if norm_tracked and norm_cand:
            tracked_tokens = set(norm_tracked.split())
            cand_tokens = set(norm_cand.split())
            if tracked_tokens and tracked_tokens.issubset(cand_tokens):
                score += 25
                reasons.append("partial_author_match")

    # ── +25  Shared ISBN-13 with any owned book ───────────────────────────
    if cand_isbn:
        for owned in owned_books:
            if cand_isbn == (owned.get("isbn_13") or "").strip():
                score += 25
                reasons.append("shared_isbn_13")
                break

    # ── +25  Shared ASIN with any owned book ─────────────────────────────
    if cand_asin:
        for owned in owned_books:
            if cand_asin == (owned.get("asin") or "").strip():
                score += 25
                reasons.append("shared_asin")
                break

    # ── +20/+10  Title similarity ─────────────────────────────────────────
    # Compare against every owned book by this author; take the best match.
    cand_title_norm = normalize_title(cand_title)
    best_title_sim = 0.0
    for owned in owned_books:
        owned_author_norm = normalize_author_name(owned.get("author") or "")
        norm_tracked = normalize_author_name(tracked_author_name)
        if owned_author_norm and norm_tracked and owned_author_norm != norm_tracked:
            continue  # only compare titles against this author's own books
        owned_title_norm = normalize_title(owned.get("title") or "")
        sim = _token_overlap_ratio(cand_title_norm, owned_title_norm)
        if sim > best_title_sim:
            best_title_sim = sim

    if best_title_sim >= 0.8:
        score += 20
        reasons.append(f"title_similarity_high:{best_title_sim:.2f}")
    elif best_title_sim >= 0.5:
        score += 10
        reasons.append(f"title_similarity_partial:{best_title_sim:.2f}")

    # ── +15  Same series as an owned book ────────────────────────────────
    if cand_series:
        cand_series_norm = normalize_title(cand_series)
        for owned in owned_books:
            owned_series = owned.get("series_name") or ""
            if owned_series:
                owned_series_norm = normalize_title(owned_series)
                if _token_overlap_ratio(cand_series_norm, owned_series_norm) >= 0.7:
                    score += 15
                    reasons.append(f"same_series:{cand_series}")
                    break

    # ── +10  In release window ────────────────────────────────────────────
    if _in_release_window(
        cand_release_date,
        past_days=release_window_past_days,
        future_days=release_window_future_days,
    ):
        score += 10
        reasons.append("in_release_window")

    # ── −20  Not primary author ───────────────────────────────────────────
    if _is_not_primary_author(candidate, tracked_author_name):
        score -= 20
        reasons.append("not_primary_author")

    # ── −15  Likely alternate edition ────────────────────────────────────
    if _is_likely_alternate_edition(cand_title):
        score -= 15
        reasons.append("likely_alternate_edition")

    # ── −10  Anthology / compilation ─────────────────────────────────────
    if _is_likely_anthology(candidate):
        score -= 10
        reasons.append("anthology_or_compilation")

    # Clamp to [0, 100]
    score = max(0, min(100, score))
    return score, reasons


def confidence_band(score: int) -> str:
    """Map a numeric score to a confidence band string.

    Returns ``"high"``, ``"possible"``, or ``"low"``.
    """
    if score >= CONFIDENCE_HIGH:
        return "high"
    if score >= CONFIDENCE_POSSIBLE:
        return "possible"
    return "low"
