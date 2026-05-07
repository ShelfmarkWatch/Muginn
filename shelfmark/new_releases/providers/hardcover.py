"""Hardcover release-candidate provider for the New Releases scanner.

Adapts :class:`~shelfmark.metadata_providers.hardcover.HardcoverProvider`
into the flat ``release_candidates``-shaped dicts consumed by
:func:`~shelfmark.new_releases.scoring.score_candidate` and
:func:`~shelfmark.new_releases.db.upsert_release_candidate`.

Public API
----------
:func:`fetch_hardcover_candidates` — the only entry point callers need.

Notes
-----
- No direct SQLite access; all DB writes happen in the scanner layer.
- ``_search_author_options`` is only called when the tracked author has no
  stored ``hardcover_author_id``.  On success the resolved ID is returned
  alongside the candidates so the scanner can persist it via
  :func:`~shelfmark.new_releases.db.update_author_provider_ids`.
- Pagination is driven by calling :const:`AUTHOR_BOOKS_BY_ID_QUERY` directly via
  :meth:`~HardcoverProvider._execute_query` (one network call per page)
  so we retain the raw ``book_data`` dict — which carries ``release_date``,
  ``compilation``, and ``cached_contributors`` — for the scorer without a second
  API round-trip.
- ``exclude_compilations`` and ``exclude_unreleased`` are both ``False`` so the
  scanner receives the complete picture; the scorer applies its own
  ``−10 anthology_or_compilation`` penalty instead.
- Pagination stops when ``has_more`` is ``False`` **or** the total number of
  books fetched reaches :const:`_MAX_BOOKS_PER_AUTHOR`.  The cap guards against
  runaway prolific authors (e.g. Isaac Asimov).
"""

from __future__ import annotations

import logging
from typing import Any

from shelfmark.metadata_providers.hardcover import (
    AUTHOR_BOOKS_BY_ID_QUERY,
    HardcoverProvider,
)

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Constants
# ------------------------------------------------------------------

_PROVIDER = "hardcover"
_PAGE_SIZE = 50
_MAX_BOOKS_PER_AUTHOR = 500


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------


def _parse_author_id_from_option(option: dict[str, str]) -> int | None:
    """Extract the integer author ID from a ``_search_author_options`` result.

    Each option has ``{"value": "id:<int>", "label": "<name>"}``.  Returns
    ``None`` when the value is missing or malformed.
    """
    value = option.get("value", "")
    if value.startswith("id:"):
        try:
            return int(value[3:])
        except (ValueError, TypeError):
            return None
    return None


def _book_data_to_candidate(book: Any, raw_book: dict[str, Any]) -> dict[str, Any]:
    """Convert a :class:`~shelfmark.metadata_providers.BookMetadata` and its raw
    GraphQL dict into a flat candidate dict matching the ``release_candidates``
    columns.

    ``raw_book`` is the original GraphQL ``book`` object.  It carries
    ``release_date`` (``"YYYY-MM-DD"`` string), ``compilation``, and
    ``cached_contributors`` which the scoring layer reads from ``book_data``.

    The ``book_data`` blob is the full raw dict so that
    :func:`~shelfmark.new_releases.scoring.score_candidate` can inspect
    ``compilation`` and ``cached_contributors`` without an extra API call.
    """
    # Prefer the first author name; fall back to None so scoring can flag it.
    author = book.authors[0] if book.authors else None

    # release_date is not stored on BookMetadata — pull from the raw API dict.
    release_date: str | None = raw_book.get("release_date") or None

    return {
        "provider": _PROVIDER,
        "provider_id": book.provider_id,
        "title": book.title,
        "author": author,
        "release_date": release_date,
        "isbn_13": book.isbn_13,
        "asin": None,  # Hardcover does not expose ASINs
        "cover_url": book.cover_url,
        "series_name": book.series_name,
        "series_position": book.series_position,
        "book_data": {
            # Scorer fields
            "compilation": raw_book.get("compilation") or False,
            "cached_contributors": raw_book.get("cached_contributors") or [],
            # Rich metadata retained for the UI
            "provider": book.provider,
            "provider_id": book.provider_id,
            "title": book.title,
            "subtitle": getattr(book, "subtitle", None),
            "authors": book.authors,
            "isbn_13": book.isbn_13,
            "cover_url": book.cover_url,
            "description": book.description,
            "publish_year": book.publish_year,
            "series_name": book.series_name,
            "series_position": book.series_position,
            "series_count": book.series_count,
            "source_url": book.source_url,
        },
    }


def _fetch_page(
    provider: Any,
    author_id: int,
    page: int,
) -> tuple[list[dict[str, Any]], bool]:
    """Fetch one page of author books and return ``(candidates, has_more)``.

    Calls :const:`AUTHOR_BOOKS_BY_ID_QUERY` directly (a single network call)
    so that we retain the raw ``book_data`` dict alongside the parsed
    :class:`~shelfmark.metadata_providers.BookMetadata`.

    Contributions whose ``contribution`` field is non-empty and does not contain
    ``"author"`` are skipped (e.g. "Foreword", "Editor").
    """
    offset = (page - 1) * _PAGE_SIZE
    raw_result = provider._execute_query(  # noqa: SLF001
        AUTHOR_BOOKS_BY_ID_QUERY,
        {"authorId": author_id, "limit": _PAGE_SIZE, "offset": offset},
    )

    if not raw_result:
        return [], False

    authors_list = raw_result.get("authors") or []
    if not authors_list or not isinstance(authors_list[0], dict):
        return [], False

    author_data = authors_list[0]
    contributions = author_data.get("contributions") or []

    aggregate = author_data.get("contributions_aggregate") or {}
    total_found: int = 0
    try:
        total_found = int(
            (aggregate.get("aggregate") or {}).get("count") or 0
        )
    except (TypeError, ValueError):
        pass

    candidates: list[dict[str, Any]] = []
    for row in contributions:
        if not isinstance(row, dict):
            continue

        # Skip non-author contributions (Foreword, Editor, etc.)
        contribution = str(row.get("contribution") or "").strip()
        if contribution and "author" not in contribution.casefold():
            continue

        raw_book = row.get("book") or {}
        if not isinstance(raw_book, dict) or not raw_book:
            continue

        try:
            parsed = provider._parse_book(raw_book)  # noqa: SLF001
        except Exception as exc:  # noqa: BLE001
            logger.debug(
                "Hardcover _parse_book failed for book id=%s: %s",
                raw_book.get("id"),
                exc,
            )
            continue

        candidates.append(_book_data_to_candidate(parsed, raw_book))

    has_more = offset + len(contributions) < total_found
    return candidates, has_more


# ------------------------------------------------------------------
# Public API
# ------------------------------------------------------------------


def fetch_hardcover_candidates(
    tracked_author: TrackedAuthor,
) -> tuple[list[dict[str, Any]], int | None]:
    """Fetch all Hardcover books for a tracked author.

    Parameters
    ----------
    tracked_author:
        A row dict from the ``tracked_authors`` table (as returned by
        :func:`~shelfmark.new_releases.db.list_tracked_authors`).

    Returns
    -------
    tuple[list[dict], int | None]
        ``(candidates, resolved_author_id)`` where:

        - ``candidates`` is a list of flat dicts, each matching the
          ``release_candidates`` columns, ready for scoring and
          :func:`~shelfmark.new_releases.db.upsert_release_candidate`.
        - ``resolved_author_id`` is the Hardcover author ID that was used, or
          ``None`` if the author could not be found.  Callers should persist a
          non-``None`` value via
          :func:`~shelfmark.new_releases.db.update_author_provider_ids` so that
          future scans skip the name-lookup step.
    """
    provider = HardcoverProvider()

    if not provider.is_available():
        logger.debug(
            "Hardcover API key not configured — skipping author '%s'",
            tracked_author.get("name"),
        )
        return [], None

    author_name: str = tracked_author.get("name") or ""
    author_id: int | None = tracked_author.get("hardcover_author_id") or None

    # ------------------------------------------------------------------
    # 1. Resolve author ID when not already stored
    # ------------------------------------------------------------------
    if not author_id:
        options = provider._search_author_options(author_name)  # noqa: SLF001
        if not options:
            logger.info(
                "Hardcover author lookup returned no results for '%s'",
                author_name,
            )
            return [], None

        # The first result has the highest relevance score.
        author_id = _parse_author_id_from_option(options[0])
        if not author_id:
            logger.warning(
                "Hardcover author option has unexpected value format for '%s': %r",
                author_name,
                options[0],
            )
            return [], None

        logger.info(
            "Resolved Hardcover author ID %d for '%s'",
            author_id,
            author_name,
        )

    # ------------------------------------------------------------------
    # 2. Paginate through all contributions
    # ------------------------------------------------------------------
    all_candidates: list[dict[str, Any]] = []
    page = 1

    while True:
        page_candidates, has_more = _fetch_page(provider, author_id, page)
        all_candidates.extend(page_candidates)

        if not has_more or len(all_candidates) >= _MAX_BOOKS_PER_AUTHOR:
            break

        page += 1

    logger.info(
        "Hardcover: fetched %d candidate(s) for '%s' (author_id=%d, pages=%d)",
        len(all_candidates),
        author_name,
        author_id,
        page,
    )
    return all_candidates, author_id
