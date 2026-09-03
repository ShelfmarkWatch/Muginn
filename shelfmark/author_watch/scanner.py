"""Author Watch scanner service.

Daemon thread that periodically scans each enabled author watch and, for any
newly discovered books, either creates a download request or adds a watchlist
entry depending on the watch's ``auto_action`` setting.

Architecture
------------
- Mirrors the pattern used by ``shelfmark/new_releases/scanner.py``:
  a module-level ``threading.Thread`` started from ``main.py`` via
  :func:`start` after ``backend.start()``.
- A ``threading.Event`` (``_trigger_event``) lets the
  ``POST /api/author-watch/<id>/scan`` route wake the scanner immediately
  without waiting for the sleep interval.
- Provider resolution:
  - **Hardcover**: uses :class:`~shelfmark.metadata_providers.hardcover.HardcoverProvider`
    ``_search_author_options`` to resolve the author ID when not yet stored, then
    paginates via ``AUTHOR_BOOKS_BY_ID_QUERY`` directly.
  - **OpenLibrary**: calls ``GET /authors/<key>/works.json``, resolving the key
    via ``GET /search/authors.json?q=<name>`` when not yet stored.
- Seen-book ledger: :func:`~shelfmark.author_watch.db.mark_book_seen` is called
  before any action; it returns ``False`` on duplicates so already-handled books
  are silently skipped.
- Actions:
  - ``auto_action == "request"``: calls
    :func:`~shelfmark.core.requests_service.create_request` via the same service
    layer used by all other request paths.
  - ``auto_action == "watchlist"``: calls
    :func:`~shelfmark.watchlist.db.add_watchlist_entry`.
  - Errors in either action are caught and logged; the seen-book row is NOT
    rolled back so we don't re-attempt a permanently-failing book on the next run.
"""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Any

from shelfmark.author_watch import db as watch_db
from shelfmark.author_watch.models import AutoAction
from shelfmark.core.logger import setup_logger

if TYPE_CHECKING:
    pass

logger = setup_logger(__name__)

# ------------------------------------------------------------------
# Constants
# ------------------------------------------------------------------

_DEFAULT_SCAN_INTERVAL_HOURS = 6
_LOOP_POLL_SECONDS = 60

# ------------------------------------------------------------------
# Daemon thread state
# ------------------------------------------------------------------

_scanner_thread: threading.Thread | None = None
_scanner_lock = threading.Lock()
_trigger_event = threading.Event()

# ------------------------------------------------------------------
# Config helpers
# ------------------------------------------------------------------


def _scan_interval_seconds() -> float:
    """Return the configured author watch scan interval in seconds."""
    try:
        from shelfmark.core.config import config as app_config  # noqa: PLC0415

        hours = float(
            app_config.get("AUTHOR_WATCH_SCAN_INTERVAL_HOURS") or _DEFAULT_SCAN_INTERVAL_HOURS
        )
        return max(1.0, hours) * 3600
    except (TypeError, ValueError, ImportError):
        return _DEFAULT_SCAN_INTERVAL_HOURS * 3600


# ------------------------------------------------------------------
# Provider helpers
# ------------------------------------------------------------------


def _resolve_hardcover_author_id(author_name: str) -> int | None:
    """Resolve a Hardcover author ID by name via ``_search_author_options``.

    Returns the integer ID of the first result, or ``None`` on failure.
    """
    try:
        from shelfmark.metadata_providers.hardcover import HardcoverProvider  # noqa: PLC0415

        provider = HardcoverProvider()
        options = provider._search_author_options(author_name)  # noqa: SLF001
        if not options:
            return None
        value = options[0].get("value", "")
        if value.startswith("id:"):
            return int(value[3:])
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to resolve Hardcover author ID for '%s': %s", author_name, exc)
    return None


def _fetch_hardcover_books(author_id: int) -> list[dict[str, Any]]:
    """Fetch all books for a Hardcover author, paginating until exhausted.

    Returns a list of flat candidate dicts with at minimum:
    ``provider``, ``provider_id``, ``title``, ``author``, ``book_data``.

    The ``AUTHOR_BOOKS_BY_ID_QUERY`` response shape is
    ``data.authors[0].contributions[].book`` (the helper unwraps it the same
    way as ``shelfmark.new_releases.providers.hardcover``).
    Non-author contributions (Foreword, Editor, ...) are skipped.
    """
    try:
        from shelfmark.metadata_providers.hardcover import (  # noqa: PLC0415
            AUTHOR_BOOKS_BY_ID_QUERY,
            HardcoverProvider,
        )

        _PAGE_SIZE = 50
        _MAX_BOOKS = 500

        provider = HardcoverProvider()
        all_candidates: list[dict[str, Any]] = []
        page = 0

        while len(all_candidates) < _MAX_BOOKS:
            offset = page * _PAGE_SIZE
            result = provider._execute_query(  # noqa: SLF001
                AUTHOR_BOOKS_BY_ID_QUERY,
                {"authorId": author_id, "limit": _PAGE_SIZE, "offset": offset},
            )

            if not result:
                break

            authors_list = result.get("authors") or []
            if not authors_list or not isinstance(authors_list[0], dict):
                break

            author_data = authors_list[0]
            contributions = author_data.get("contributions") or []

            if not contributions:
                break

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

                book_data_obj = provider._parse_book(raw_book)  # noqa: SLF001
                if book_data_obj is None:
                    continue
                author = book_data_obj.authors[0] if book_data_obj.authors else None
                candidate: dict[str, Any] = {
                    "provider": "hardcover",
                    "provider_id": book_data_obj.provider_id,
                    "title": book_data_obj.title,
                    "author": author,
                    "release_date": raw_book.get("release_date"),
                    "isbn_13": book_data_obj.isbn_13,
                    "cover_url": book_data_obj.cover_url,
                    "series_name": book_data_obj.series_name,
                    "series_position": book_data_obj.series_position,
                    "book_data": {
                        "provider": "hardcover",
                        "provider_id": book_data_obj.provider_id,
                        "title": book_data_obj.title,
                        "authors": book_data_obj.authors,
                        "isbn_13": book_data_obj.isbn_13,
                        "cover_url": book_data_obj.cover_url,
                        "description": book_data_obj.description,
                        "publish_year": book_data_obj.publish_year,
                        "series_name": book_data_obj.series_name,
                        "series_position": book_data_obj.series_position,
                        "source_url": book_data_obj.source_url,
                        "compilation": raw_book.get("compilation") or False,
                        "cached_contributors": raw_book.get("cached_contributors") or [],
                    },
                }
                all_candidates.append(candidate)

            has_more = len(contributions) >= _PAGE_SIZE
            if not has_more:
                break
            page += 1

        return all_candidates
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to fetch Hardcover books for author_id=%s: %s", author_id, exc)
        return []


def _fetch_openlibrary_books(ol_key: str) -> list[dict[str, Any]]:
    """Fetch all works for an OpenLibrary author key.

    ``ol_key`` is the bare key (e.g. ``OL23919A``) without the ``/authors/`` prefix.
    Returns a list of flat candidate dicts.
    """
    try:
        import requests as http_requests  # noqa: PLC0415

        from shelfmark.metadata_providers.openlibrary import (  # noqa: PLC0415
            COVERS_BASE_URL,
            OPENLIBRARY_BASE_URL,
            _rate_limiter,
        )
        from shelfmark.download.network import get_ssl_verify  # noqa: PLC0415

        _PAGE_SIZE = 50
        _MAX_WORKS = 500
        works_url = f"{OPENLIBRARY_BASE_URL}/authors/{ol_key}/works.json"
        all_candidates: list[dict[str, Any]] = []
        offset = 0

        while len(all_candidates) < _MAX_WORKS:
            _rate_limiter.wait_if_needed()
            resp = http_requests.get(
                works_url,
                params={"limit": _PAGE_SIZE, "offset": offset, "fields": "key,title,covers,first_publish_date"},
                timeout=15,
                verify=get_ssl_verify(),
            )
            resp.raise_for_status()
            payload = resp.json()
            entries: list[dict[str, Any]] = payload.get("entries") or []
            total: int = payload.get("size") or 0

            for entry in entries:
                raw_key: str = entry.get("key", "")
                # Works keys look like /works/OL12345W — strip prefix for provider_id
                work_id = raw_key.split("/")[-1] if raw_key else None
                if not work_id:
                    continue
                title: str = entry.get("title") or ""
                if not title:
                    continue
                cover_id = (entry.get("covers") or [None])[0]
                cover_url: str | None = (
                    f"{COVERS_BASE_URL}/b/id/{cover_id}-L.jpg" if cover_id and cover_id > 0 else None
                )
                candidate: dict[str, Any] = {
                    "provider": "openlibrary",
                    "provider_id": work_id,
                    "title": title,
                    "author": None,
                    "release_date": None,
                    "isbn_13": None,
                    "cover_url": cover_url,
                    "series_name": None,
                    "series_position": None,
                    "book_data": {
                        "provider": "openlibrary",
                        "provider_id": work_id,
                        "title": title,
                        "cover_url": cover_url,
                        "first_publish_date": entry.get("first_publish_date"),
                    },
                }
                all_candidates.append(candidate)

            offset += len(entries)
            if offset >= total or not entries:
                break

        return all_candidates
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to fetch OpenLibrary books for key='%s': %s", ol_key, exc)
        return []


def _resolve_openlibrary_author_key(author_name: str) -> str | None:
    """Resolve an OL author key from a name via the author search endpoint."""
    try:
        import requests as http_requests  # noqa: PLC0415

        from shelfmark.metadata_providers.openlibrary import (  # noqa: PLC0415
            OPENLIBRARY_BASE_URL,
            _rate_limiter,
        )
        from shelfmark.download.network import get_ssl_verify  # noqa: PLC0415

        _rate_limiter.wait_if_needed()
        resp = http_requests.get(
            f"{OPENLIBRARY_BASE_URL}/search/authors.json",
            params={"q": author_name, "limit": 1},
            timeout=10,
            verify=get_ssl_verify(),
        )
        resp.raise_for_status()
        docs = resp.json().get("docs") or []
        if not docs:
            return None
        raw_key: str = docs[0].get("key", "")
        # OL returns bare keys like "OL23919A"
        return raw_key or None
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to resolve OL author key for '%s': %s", author_name, exc)
    return None


# ------------------------------------------------------------------
# Action dispatch
# ------------------------------------------------------------------


def _dispatch_action(
    db_path: str,
    watch: dict[str, Any],
    candidate: dict[str, Any],
) -> str:
    """Perform the configured auto_action for a newly-seen book.

    Returns the ``action_taken`` string (``"requested"``, ``"watchlisted"``,
    or ``"skipped"``).
    """
    auto_action = watch.get("auto_action", AutoAction.REQUEST)
    user_id: int | None = watch.get("user_id")
    content_type: str = watch.get("content_type") or "ebook"
    book_data: dict[str, Any] = candidate.get("book_data") or {
        "title": candidate.get("title", ""),
        "author": candidate.get("author", ""),
    }

    if auto_action == AutoAction.REQUEST:
        if user_id is None:
            # Requests require an authenticated user — skip gracefully.
            logger.debug(
                "Skipping request for '%s': auto_action=request requires a user_id",
                candidate.get("title"),
            )
            return "skipped"
        try:
            from shelfmark.core.user_db import UserDB  # noqa: PLC0415
            from shelfmark.core.requests_service import create_request, RequestServiceError  # noqa: PLC0415

            user_db = UserDB(db_path)
            create_request(
                user_db,
                user_id=user_id,
                source_hint="author_watch",
                content_type=content_type,
                request_level="book",
                policy_mode="request_book",
                book_data=book_data,
                max_pending_per_user=200,
            )
            return "requested"
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Failed to create request for '%s' (watch_id=%s): %s",
                candidate.get("title"),
                watch.get("id"),
                exc,
            )
            return "skipped"

    if auto_action == AutoAction.WATCHLIST:
        try:
            from shelfmark.watchlist.db import add_watchlist_entry  # noqa: PLC0415

            add_watchlist_entry(db_path, user_id, book_data, content_type=content_type)
            return "watchlisted"
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Failed to add watchlist entry for '%s' (watch_id=%s): %s",
                candidate.get("title"),
                watch.get("id"),
                exc,
            )
            return "skipped"

    return "skipped"


# ------------------------------------------------------------------
# Core scan logic
# ------------------------------------------------------------------


def scan_watch(db_path: str, watch: dict[str, Any]) -> dict[str, int]:
    """Scan a single author watch for new books.

    1. Resolve provider IDs (Hardcover author_id, OL key) if not yet stored.
    2. Fetch books from each provider.
    3. For each book not yet in the seen-books ledger, dispatch the configured action.
    4. Update ``last_scanned_at``.

    Returns ``{"books_new": N, "books_skipped": N}``.
    """
    watch_id: int = watch["id"]
    author_name: str = watch["author_name"]
    hc_author_id: int | None = watch.get("hardcover_author_id")
    ol_key: str | None = watch.get("openlibrary_author_key")

    books_new = 0
    books_skipped = 0
    resolved_hc_id: int | None = None
    resolved_ol_key: str | None = None

    # ── Resolve Hardcover author ID ───────────────────────────────────────
    if not hc_author_id:
        resolved_hc_id = _resolve_hardcover_author_id(author_name)
        if resolved_hc_id:
            hc_author_id = resolved_hc_id

    # ── Resolve OpenLibrary key ───────────────────────────────────────────
    if not ol_key:
        resolved_ol_key = _resolve_openlibrary_author_key(author_name)
        if resolved_ol_key:
            ol_key = resolved_ol_key

    # ── Persist newly resolved IDs ────────────────────────────────────────
    if resolved_hc_id or resolved_ol_key:
        watch_db.update_watch_provider_ids(
            db_path,
            watch_id,
            hardcover_author_id=resolved_hc_id,
            ol_key=resolved_ol_key,
        )

    # ── Fetch books from each provider ────────────────────────────────────
    all_candidates: list[dict[str, Any]] = []

    if hc_author_id:
        try:
            hc_books = _fetch_hardcover_books(hc_author_id)
            all_candidates.extend(hc_books)
            logger.debug(
                "Author Watch: fetched %d HC books for '%s' (author_id=%s)",
                len(hc_books),
                author_name,
                hc_author_id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("HC fetch error for watch_id=%s: %s", watch_id, exc)

    if ol_key:
        try:
            ol_books = _fetch_openlibrary_books(ol_key)
            all_candidates.extend(ol_books)
            logger.debug(
                "Author Watch: fetched %d OL books for '%s' (key=%s)",
                len(ol_books),
                author_name,
                ol_key,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("OL fetch error for watch_id=%s: %s", watch_id, exc)

    # ── Process candidates ────────────────────────────────────────────────
    for candidate in all_candidates:
        provider: str = str(candidate.get("provider") or "")
        provider_id: str = str(candidate.get("provider_id") or "")
        title: str = str(candidate.get("title") or "")
        if not provider or not provider_id or not title:
            continue

        is_new = watch_db.mark_book_seen(
            db_path, watch_id, provider, provider_id, title
        )
        if not is_new:
            books_skipped += 1
            continue

        action_taken = _dispatch_action(db_path, watch, candidate)
        # Update the action_taken column on the seen-book row regardless of result.
        try:
            import sqlite3  # noqa: PLC0415

            conn = sqlite3.connect(db_path)
            try:
                conn.execute(
                    "UPDATE author_watch_seen_books SET action_taken = ? "
                    "WHERE watch_id = ? AND provider = ? AND provider_id = ?",
                    (action_taken, watch_id, provider, provider_id),
                )
                conn.commit()
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001
            logger.debug("Could not update action_taken for seen book: %s", exc)

        books_new += 1
        logger.info(
            "Author Watch: new book '%s' for watch_id=%s — action=%s",
            title,
            watch_id,
            action_taken,
        )

    # ── Mark watch as scanned ─────────────────────────────────────────────
    watch_db.update_last_scanned(db_path, watch_id)

    return {"books_new": books_new, "books_skipped": books_skipped}


def run_scan(db_path: str) -> dict[str, int]:
    """Execute one full scan cycle across all enabled author watches.

    Returns a summary dict with keys:
      ``watches_scanned``, ``books_new``, ``books_skipped``.
    """
    watches_scanned = 0
    total_new = 0
    total_skipped = 0

    try:
        enabled_watches = watch_db.get_all_enabled_watches(db_path)
        logger.info(
            "Author Watch scan: %d enabled watch(es) to process",
            len(enabled_watches),
        )

        for watch in enabled_watches:
            try:
                result = scan_watch(db_path, watch)
                total_new += result["books_new"]
                total_skipped += result["books_skipped"]
                watches_scanned += 1
            except Exception as exc:  # noqa: BLE001
                logger.exception(
                    "Unhandled error scanning watch_id=%s author='%s': %s",
                    watch.get("id"),
                    watch.get("author_name"),
                    exc,
                )

    except Exception as exc:  # noqa: BLE001
        logger.exception("Author Watch full scan failed: %s", exc)

    logger.info(
        "Author Watch scan complete: watches=%d, new=%d, skipped=%d",
        watches_scanned,
        total_new,
        total_skipped,
    )
    return {
        "watches_scanned": watches_scanned,
        "books_new": total_new,
        "books_skipped": total_skipped,
    }


# ------------------------------------------------------------------
# Daemon thread
# ------------------------------------------------------------------


def _scan_loop(db_path: str) -> None:
    """Infinite scan loop — runs until the process exits."""
    logger.info("Author Watch scanner loop started")
    last_scan_time = 0.0

    while True:
        now = time.monotonic()
        interval = _scan_interval_seconds()
        time_since_last = now - last_scan_time

        if time_since_last >= interval or _trigger_event.is_set():
            _trigger_event.clear()
            logger.info("Author Watch scanner: starting scan")
            try:
                run_scan(db_path)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Unhandled exception in Author Watch scan loop: %s", exc)
            last_scan_time = time.monotonic()

        # Sleep in short increments so the trigger event is responsive.
        _trigger_event.wait(timeout=_LOOP_POLL_SECONDS)


def start(db_path: str) -> None:
    """Start the author watch scanner daemon thread.

    Safe to call multiple times — a running thread is reused.
    Must be called after ``backend.start()`` in ``main.py``.
    """
    global _scanner_thread

    with _scanner_lock:
        if _scanner_thread is not None and _scanner_thread.is_alive():
            logger.debug("Author Watch scanner already running")
            return

        if _scanner_thread is not None:
            logger.warning("Author Watch scanner thread died; restarting")

        _scanner_thread = threading.Thread(
            target=_scan_loop,
            args=(db_path,),
            daemon=True,
            name="AuthorWatchScannerService",
        )
        _scanner_thread.start()

    logger.info(
        "Author Watch scanner started (interval=%.1fh)",
        _scan_interval_seconds() / 3600,
    )


def trigger_scan() -> None:
    """Request an immediate scan, bypassing the sleep interval.

    Called by the ``POST /api/author-watch/<id>/scan`` route.
    Thread-safe; returns immediately — the loop picks it up within
    :const:`_LOOP_POLL_SECONDS` seconds.
    """
    _trigger_event.set()
    logger.info("Author Watch scanner: immediate scan triggered")
