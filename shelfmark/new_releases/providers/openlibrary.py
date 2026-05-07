"""OpenLibrary release-candidate provider for the New Releases scanner.

Wraps :class:`~shelfmark.metadata_providers.openlibrary.OpenLibraryProvider`
to fetch all works for a tracked author and convert them into the flat
``release_candidates``-shaped dicts consumed by
:func:`~shelfmark.new_releases.scoring.score_candidate` and
:func:`~shelfmark.new_releases.db.upsert_release_candidate`.

Public API
----------
:func:`fetch_openlibrary_candidates` — the only entry point callers need.

Notes
-----
- No API key required; Open Library is always available.
- **Author key resolution** (when ``openlibrary_author_key`` is not stored):
  calls ``GET /search/authors.json?q=<name>`` — the OL author search endpoint
  — and takes the highest-relevance result.  Keys have the form ``OL123A``.
  The resolved key is returned alongside candidates so the scanner can persist
  it via :func:`~shelfmark.new_releases.db.update_author_provider_ids`.
- **Works pagination**: ``GET /authors/<key>/works.json?limit=50&offset=N``
  returns a ``{entries: [...], size: N}`` envelope.  We walk pages until
  ``offset + page_size >= total`` or :const:`_MAX_WORKS_PER_AUTHOR` is reached.
- The existing :class:`~shelfmark.metadata_providers.openlibrary.OpenLibraryProvider`
  ``session`` is reused so the module-level rate limiter is respected
  (90 req / 60 s).  Provider ``_parse_search_doc`` is NOT used here because the
  works endpoint returns a different shape (``/type/work`` entries, no
  ``first_publish_year`` / ``isbn`` fields).  We map the works fields directly.
- ``release_date`` is derived from ``first_publish_date`` on the work entry when
  present; otherwise falls back to ``None``.  The scorer's release-window check
  handles ``None`` gracefully (no ``+10`` bonus).
"""

from __future__ import annotations

import logging
import re
from typing import Any

import requests

from shelfmark.metadata_providers.openlibrary import (
    COVERS_BASE_URL,
    OPENLIBRARY_BASE_URL,
    OpenLibraryProvider,
    _rate_limiter,
)
from shelfmark.download.network import get_ssl_verify

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Constants
# ------------------------------------------------------------------

_PROVIDER = "openlibrary"
_PAGE_SIZE = 50
_MAX_WORKS_PER_AUTHOR = 500

# Author search endpoint (distinct from the book search endpoint).
_AUTHOR_SEARCH_URL = f"{OPENLIBRARY_BASE_URL}/search/authors.json"

# Works-by-author endpoint template.  ``{key}`` is the bare author key,
# e.g. ``OL23919A`` (without the leading ``/authors/`` prefix).
_AUTHOR_WORKS_URL = f"{OPENLIBRARY_BASE_URL}/authors/{{key}}/works.json"

# Fields requested from the works endpoint.
_WORKS_FIELDS = "key,title,first_publish_date,covers,subject,description"

# Regex used to extract a 4-digit year from ``first_publish_date`` strings
# such as ``"March 2001"``, ``"2001"``, ``"Jun 15, 1965"``.
_YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------


def _normalise_author_key(raw_key: str) -> str:
    """Strip any ``/authors/`` prefix and return the bare ``OL<N>A`` key."""
    key = raw_key.strip()
    if key.startswith("/authors/"):
        key = key[len("/authors/"):]
    return key


def _extract_year_from_date(date_str: str | None) -> str | None:
    """Return a ``YYYY`` string parsed from a fuzzy date field, or ``None``."""
    if not date_str:
        return None
    m = _YEAR_RE.search(str(date_str))
    return m.group() if m else None


def _resolve_author_key(session: requests.Session, author_name: str) -> str | None:
    """Search for an OpenLibrary author key by name.

    Calls ``GET /search/authors.json?q=<name>&limit=1`` and returns the bare
    author key (e.g. ``"OL23919A"``) of the top result, or ``None`` when no
    results are found.
    """
    _rate_limiter.wait_if_needed()
    try:
        response = session.get(
            _AUTHOR_SEARCH_URL,
            params={"q": author_name, "limit": 1},
            timeout=15,
            verify=get_ssl_verify(OPENLIBRARY_BASE_URL),
        )
        response.raise_for_status()
        data = response.json()
        docs = data.get("docs") or []
        if not docs:
            return None
        raw_key = docs[0].get("key") or ""
        if not raw_key:
            return None
        return _normalise_author_key(raw_key)
    except (requests.RequestException, ValueError, TypeError):
        logger.debug("OpenLibrary author key lookup failed for '%s'", author_name)
        return None


def _fetch_works_page(
    session: requests.Session,
    author_key: str,
    offset: int,
) -> tuple[list[dict[str, Any]], int]:
    """Fetch one page of works for an author.

    Returns ``(entries, total)`` where ``total`` is the full catalogue size
    reported by the API (used to determine whether more pages exist).
    Returns ``([], 0)`` on any error.
    """
    _rate_limiter.wait_if_needed()
    url = _AUTHOR_WORKS_URL.format(key=author_key)
    try:
        response = session.get(
            url,
            params={"limit": _PAGE_SIZE, "offset": offset, "fields": _WORKS_FIELDS},
            timeout=15,
            verify=get_ssl_verify(OPENLIBRARY_BASE_URL),
        )
        response.raise_for_status()
        data = response.json()
        entries = data.get("entries") or []
        total = int(data.get("size") or 0)
        return entries, total
    except (requests.RequestException, ValueError, TypeError):
        logger.debug(
            "OpenLibrary works page fetch failed (author_key=%s, offset=%d)",
            author_key,
            offset,
        )
        return [], 0


def _entry_to_candidate(
    entry: dict[str, Any],
    author_name: str,
) -> dict[str, Any] | None:
    """Convert a raw works-endpoint entry into a flat candidate dict.

    Returns ``None`` when the entry lacks the minimum required fields (``key``
    and ``title``).

    The ``/authors/<key>/works.json`` response shape::

        {
            "key": "/works/OL45804W",
            "title": "Dune",
            "first_publish_date": "August 1965",
            "covers": [3417749],
            "subject": ["Science fiction"],
            "description": {"type": "/type/text", "value": "..."}
        }
    """
    raw_key = entry.get("key") or ""
    title = (entry.get("title") or "").strip()
    if not raw_key or not title:
        return None

    # Provider ID is the bare work ID, e.g. "OL45804W"
    work_id = raw_key.split("/")[-1] if "/" in raw_key else raw_key

    # Cover URL from first cover ID
    cover_url: str | None = None
    covers = entry.get("covers") or []
    if covers and isinstance(covers[0], int) and covers[0] > 0:
        cover_url = f"{COVERS_BASE_URL}/b/id/{covers[0]}-L.jpg"

    # release_date: derive a YYYY string from first_publish_date when available
    release_date = _extract_year_from_date(entry.get("first_publish_date"))

    # Description — may be a plain string or {"type": ..., "value": ...}
    description: str | None = None
    raw_desc = entry.get("description")
    if isinstance(raw_desc, dict):
        description = raw_desc.get("value")
    elif isinstance(raw_desc, str):
        description = raw_desc

    source_url = f"{OPENLIBRARY_BASE_URL}/works/{work_id}"

    return {
        "provider": _PROVIDER,
        "provider_id": work_id,
        "title": title,
        "author": author_name,
        "release_date": release_date,
        "isbn_13": None,   # not available in the works listing endpoint
        "asin": None,
        "cover_url": cover_url,
        "series_name": None,   # OL does not expose series in the works list
        "series_position": None,
        "book_data": {
            "provider": _PROVIDER,
            "provider_id": work_id,
            "title": title,
            "authors": [author_name],
            "cover_url": cover_url,
            "description": description,
            "source_url": source_url,
            # Scorer compatibility — no compilation / cached_contributors on OL
            "compilation": False,
            "cached_contributors": [],
        },
    }


# ------------------------------------------------------------------
# Public API
# ------------------------------------------------------------------


def fetch_openlibrary_candidates(
    tracked_author: dict[str, Any],
) -> tuple[list[dict[str, Any]], str | None]:
    """Fetch all OpenLibrary works for a tracked author.

    Parameters
    ----------
    tracked_author:
        A row dict from the ``tracked_authors`` table (as returned by
        :func:`~shelfmark.new_releases.db.list_tracked_authors`).

    Returns
    -------
    tuple[list[dict], str | None]
        ``(candidates, resolved_author_key)`` where:

        - ``candidates`` is a list of flat dicts, each matching the
          ``release_candidates`` columns, ready for scoring and
          :func:`~shelfmark.new_releases.db.upsert_release_candidate`.
        - ``resolved_author_key`` is the bare OpenLibrary author key used
          (e.g. ``"OL23919A"``), or ``None`` if the author could not be
          found.  Callers should persist a non-``None`` value via
          :func:`~shelfmark.new_releases.db.update_author_provider_ids` so
          that future scans skip the name-lookup step.
    """
    provider = OpenLibraryProvider()
    session = provider.session

    author_name: str = tracked_author.get("name") or ""
    raw_key: str | None = tracked_author.get("openlibrary_author_key") or None
    author_key: str | None = _normalise_author_key(raw_key) if raw_key else None

    # ------------------------------------------------------------------
    # 1. Resolve author key when not already stored
    # ------------------------------------------------------------------
    if not author_key:
        author_key = _resolve_author_key(session, author_name)
        if not author_key:
            logger.info(
                "OpenLibrary author lookup returned no results for '%s'",
                author_name,
            )
            return [], None

        logger.info(
            "Resolved OpenLibrary author key '%s' for '%s'",
            author_key,
            author_name,
        )

    # ------------------------------------------------------------------
    # 2. Paginate through all works
    # ------------------------------------------------------------------
    all_candidates: list[dict[str, Any]] = []
    offset = 0

    while True:
        entries, total = _fetch_works_page(session, author_key, offset)

        for entry in entries:
            candidate = _entry_to_candidate(entry, author_name)
            if candidate is not None:
                all_candidates.append(candidate)

        offset += _PAGE_SIZE

        if total == 0 or offset >= total or len(all_candidates) >= _MAX_WORKS_PER_AUTHOR:
            break

    logger.info(
        "OpenLibrary: fetched %d candidate(s) for '%s' (key=%s)",
        len(all_candidates),
        author_name,
        author_key,
    )
    return all_candidates, author_key
