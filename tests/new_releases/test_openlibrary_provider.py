"""Tests for shelfmark/new_releases/providers/openlibrary.py.

All tests are fully mocked — no live OpenLibrary API calls, no DB access.
HTTP calls are intercepted via unittest.mock so the rate limiter and session
are never invoked.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from shelfmark.new_releases.providers.openlibrary import (
    _MAX_WORKS_PER_AUTHOR,
    _PAGE_SIZE,
    _entry_to_candidate,
    _extract_year_from_date,
    _fetch_works_page,
    _normalise_author_key,
    _resolve_author_key,
    fetch_openlibrary_candidates,
)

# ---------------------------------------------------------------------------
# Patch targets
# ---------------------------------------------------------------------------

_PATCH_PROVIDER = "shelfmark.new_releases.providers.openlibrary.OpenLibraryProvider"
_PATCH_RATE_LIMITER = "shelfmark.new_releases.providers.openlibrary._rate_limiter"


# ---------------------------------------------------------------------------
# Helpers / factories
# ---------------------------------------------------------------------------

def _make_tracked_author(
    name: str = "Frank Herbert",
    openlibrary_author_key: str | None = None,
) -> dict:
    return {
        "id": 1,
        "name": name,
        "hardcover_author_id": None,
        "openlibrary_author_key": openlibrary_author_key,
        "follow_state": "active",
        "owned_book_count": 3,
    }


def _make_work_entry(
    work_id: str = "OL45804W",
    title: str = "Dune",
    first_publish_date: str | None = "August 1965",
    cover_id: int | None = 3417749,
    description: str | None = "An epic science fiction novel.",
) -> dict:
    entry: dict = {
        "key": f"/works/{work_id}",
        "title": title,
    }
    if first_publish_date is not None:
        entry["first_publish_date"] = first_publish_date
    if cover_id is not None:
        entry["covers"] = [cover_id]
    if description is not None:
        entry["description"] = description
    return entry


def _mock_session_get(json_data: dict, status_code: int = 200) -> MagicMock:
    """Return a mock session whose .get() returns a response with the given JSON."""
    response = MagicMock()
    response.status_code = status_code
    response.json.return_value = json_data
    response.raise_for_status = MagicMock()

    mock_session = MagicMock()
    mock_session.get.return_value = response
    return mock_session


# ---------------------------------------------------------------------------
# _normalise_author_key
# ---------------------------------------------------------------------------

class TestNormaliseAuthorKey:
    @pytest.mark.parametrize("raw,expected", [
        ("OL23919A", "OL23919A"),
        ("/authors/OL23919A", "OL23919A"),
        ("  /authors/OL23919A  ", "OL23919A"),   # leading/trailing spaces
        ("/authors/OL1A", "OL1A"),
    ])
    def test_strips_prefix(self, raw, expected):
        assert _normalise_author_key(raw) == expected

    def test_bare_key_unchanged(self):
        assert _normalise_author_key("OL99A") == "OL99A"


# ---------------------------------------------------------------------------
# _extract_year_from_date
# ---------------------------------------------------------------------------

class TestExtractYearFromDate:
    @pytest.mark.parametrize("date_str,expected", [
        ("August 1965", "1965"),
        ("2001", "2001"),
        ("Jun 15, 1965", "1965"),
        ("March 2024", "2024"),
        ("1999-12-01", "1999"),
        ("2023-07", "2023"),
    ])
    def test_valid_dates(self, date_str, expected):
        assert _extract_year_from_date(date_str) == expected

    @pytest.mark.parametrize("date_str", [None, "", "unknown", "n.d.", "forthcoming"])
    def test_invalid_dates_return_none(self, date_str):
        assert _extract_year_from_date(date_str) is None

    def test_year_before_1900_not_matched(self):
        # Only matches 19xx or 20xx
        assert _extract_year_from_date("1865") is None

    def test_year_2099_matched(self):
        assert _extract_year_from_date("2099") == "2099"


# ---------------------------------------------------------------------------
# _entry_to_candidate
# ---------------------------------------------------------------------------

class TestEntryToCandidate:
    def test_basic_fields(self):
        entry = _make_work_entry()
        cand = _entry_to_candidate(entry, "Frank Herbert")

        assert cand is not None
        assert cand["provider"] == "openlibrary"
        assert cand["provider_id"] == "OL45804W"
        assert cand["title"] == "Dune"
        assert cand["author"] == "Frank Herbert"

    def test_release_date_extracted_from_first_publish_date(self):
        entry = _make_work_entry(first_publish_date="August 1965")
        cand = _entry_to_candidate(entry, "Frank Herbert")
        assert cand["release_date"] == "1965"

    def test_release_date_none_when_absent(self):
        entry = _make_work_entry(first_publish_date=None)
        cand = _entry_to_candidate(entry, "Frank Herbert")
        assert cand["release_date"] is None

    def test_cover_url_built_from_cover_id(self):
        entry = _make_work_entry(cover_id=3417749)
        cand = _entry_to_candidate(entry, "Frank Herbert")
        assert cand["cover_url"] == "https://covers.openlibrary.org/b/id/3417749-L.jpg"

    def test_cover_url_none_when_no_covers(self):
        entry = _make_work_entry(cover_id=None)
        # Remove covers key entirely
        entry.pop("covers", None)
        cand = _entry_to_candidate(entry, "Frank Herbert")
        assert cand["cover_url"] is None

    def test_cover_url_none_for_negative_cover_id(self):
        entry = _make_work_entry()
        entry["covers"] = [-1]
        cand = _entry_to_candidate(entry, "Frank Herbert")
        assert cand["cover_url"] is None

    def test_asin_always_none(self):
        cand = _entry_to_candidate(_make_work_entry(), "Frank Herbert")
        assert cand["asin"] is None

    def test_isbn_13_always_none(self):
        cand = _entry_to_candidate(_make_work_entry(), "Frank Herbert")
        assert cand["isbn_13"] is None

    def test_series_fields_always_none(self):
        cand = _entry_to_candidate(_make_work_entry(), "Frank Herbert")
        assert cand["series_name"] is None
        assert cand["series_position"] is None

    def test_description_plain_string(self):
        entry = _make_work_entry(description="A great book.")
        cand = _entry_to_candidate(entry, "Frank Herbert")
        assert cand["book_data"]["description"] == "A great book."

    def test_description_dict_value_extracted(self):
        entry = _make_work_entry()
        entry["description"] = {"type": "/type/text", "value": "Epic sci-fi."}
        cand = _entry_to_candidate(entry, "Frank Herbert")
        assert cand["book_data"]["description"] == "Epic sci-fi."

    def test_description_none_when_absent(self):
        entry = _make_work_entry(description=None)
        entry.pop("description", None)
        cand = _entry_to_candidate(entry, "Frank Herbert")
        assert cand["book_data"]["description"] is None

    def test_book_data_source_url(self):
        cand = _entry_to_candidate(_make_work_entry(work_id="OL45804W"), "Frank Herbert")
        assert cand["book_data"]["source_url"] == "https://openlibrary.org/works/OL45804W"

    def test_book_data_scorer_compat_fields(self):
        """Scorer expects compilation=False and cached_contributors=[] on OL entries."""
        cand = _entry_to_candidate(_make_work_entry(), "Frank Herbert")
        assert cand["book_data"]["compilation"] is False
        assert cand["book_data"]["cached_contributors"] == []

    def test_missing_key_returns_none(self):
        entry = {"title": "Dune"}  # no "key"
        assert _entry_to_candidate(entry, "Frank Herbert") is None

    def test_missing_title_returns_none(self):
        entry = {"key": "/works/OL45804W"}  # no "title"
        assert _entry_to_candidate(entry, "Frank Herbert") is None

    def test_empty_title_returns_none(self):
        entry = {"key": "/works/OL45804W", "title": "   "}
        assert _entry_to_candidate(entry, "Frank Herbert") is None

    def test_key_without_slash_used_directly(self):
        entry = _make_work_entry()
        entry["key"] = "OL45804W"  # bare key, no "/" prefix
        cand = _entry_to_candidate(entry, "Frank Herbert")
        assert cand["provider_id"] == "OL45804W"


# ---------------------------------------------------------------------------
# _resolve_author_key
# ---------------------------------------------------------------------------

class TestResolveAuthorKey:
    def test_returns_key_from_first_result(self):
        mock_session = _mock_session_get({
            "docs": [{"key": "OL23919A", "name": "Frank Herbert"}],
            "numFound": 1,
        })
        with patch(_PATCH_RATE_LIMITER):
            key = _resolve_author_key(mock_session, "Frank Herbert")
        assert key == "OL23919A"

    def test_strips_prefix_from_returned_key(self):
        mock_session = _mock_session_get({
            "docs": [{"key": "/authors/OL23919A", "name": "Frank Herbert"}],
            "numFound": 1,
        })
        with patch(_PATCH_RATE_LIMITER):
            key = _resolve_author_key(mock_session, "Frank Herbert")
        assert key == "OL23919A"

    def test_returns_none_when_no_docs(self):
        mock_session = _mock_session_get({"docs": [], "numFound": 0})
        with patch(_PATCH_RATE_LIMITER):
            key = _resolve_author_key(mock_session, "Unknown Author")
        assert key is None

    def test_returns_none_when_doc_has_no_key(self):
        mock_session = _mock_session_get({
            "docs": [{"name": "Someone"}],  # no "key"
            "numFound": 1,
        })
        with patch(_PATCH_RATE_LIMITER):
            key = _resolve_author_key(mock_session, "Someone")
        assert key is None

    def test_returns_none_on_request_exception(self):
        mock_session = MagicMock()
        import requests
        mock_session.get.side_effect = requests.RequestException("timeout")
        with patch(_PATCH_RATE_LIMITER):
            key = _resolve_author_key(mock_session, "Frank Herbert")
        assert key is None

    def test_returns_none_on_http_error(self):
        mock_session = MagicMock()
        import requests
        response = MagicMock()
        response.raise_for_status.side_effect = requests.HTTPError("404")
        mock_session.get.return_value = response
        with patch(_PATCH_RATE_LIMITER):
            key = _resolve_author_key(mock_session, "Frank Herbert")
        assert key is None


# ---------------------------------------------------------------------------
# _fetch_works_page
# ---------------------------------------------------------------------------

class TestFetchWorksPage:
    def test_returns_entries_and_total(self):
        entries = [_make_work_entry("OL1W"), _make_work_entry("OL2W")]
        mock_session = _mock_session_get({"entries": entries, "size": 10})
        with patch(_PATCH_RATE_LIMITER):
            result_entries, total = _fetch_works_page(mock_session, "OL23919A", offset=0)
        assert len(result_entries) == 2
        assert total == 10

    def test_returns_empty_on_request_error(self):
        mock_session = MagicMock()
        import requests
        mock_session.get.side_effect = requests.RequestException("error")
        with patch(_PATCH_RATE_LIMITER):
            entries, total = _fetch_works_page(mock_session, "OL23919A", offset=0)
        assert entries == []
        assert total == 0

    def test_returns_empty_on_missing_entries_key(self):
        mock_session = _mock_session_get({"size": 5})  # no "entries"
        with patch(_PATCH_RATE_LIMITER):
            entries, total = _fetch_works_page(mock_session, "OL23919A", offset=0)
        assert entries == []
        assert total == 5

    def test_total_zero_when_size_missing(self):
        mock_session = _mock_session_get({"entries": []})  # no "size"
        with patch(_PATCH_RATE_LIMITER):
            _, total = _fetch_works_page(mock_session, "OL23919A", offset=0)
        assert total == 0


# ---------------------------------------------------------------------------
# fetch_openlibrary_candidates
# ---------------------------------------------------------------------------

class TestFetchOpenLibraryCandidates:
    def _patch_provider_session(self, session: MagicMock):
        """Return a context manager that injects the mock session into OpenLibraryProvider."""
        mock_provider = MagicMock()
        mock_provider.session = session
        return patch(_PATCH_PROVIDER, return_value=mock_provider)

    # ── Author key resolution ───────────────────────────────────────────────

    def test_skips_resolution_when_key_already_stored(self):
        mock_session = _mock_session_get({"entries": [], "size": 0})
        with self._patch_provider_session(mock_session):
            with patch(
                "shelfmark.new_releases.providers.openlibrary._resolve_author_key"
            ) as mock_resolve:
                fetch_openlibrary_candidates(
                    _make_tracked_author(openlibrary_author_key="OL23919A")
                )
        mock_resolve.assert_not_called()

    def test_resolves_key_when_not_stored(self):
        mock_session = _mock_session_get({"entries": [], "size": 0})
        with self._patch_provider_session(mock_session):
            with patch(
                "shelfmark.new_releases.providers.openlibrary._resolve_author_key",
                return_value="OL23919A",
            ):
                candidates, resolved_key = fetch_openlibrary_candidates(
                    _make_tracked_author(openlibrary_author_key=None)
                )
        assert resolved_key == "OL23919A"

    def test_returns_none_when_resolution_fails(self):
        mock_session = MagicMock()
        with self._patch_provider_session(mock_session):
            with patch(
                "shelfmark.new_releases.providers.openlibrary._resolve_author_key",
                return_value=None,
            ):
                candidates, resolved_key = fetch_openlibrary_candidates(
                    _make_tracked_author(openlibrary_author_key=None)
                )
        assert candidates == []
        assert resolved_key is None

    def test_normalises_stored_key_with_prefix(self):
        """Keys stored as /authors/OL23919A are normalised before use."""
        mock_session = _mock_session_get({"entries": [], "size": 0})
        with self._patch_provider_session(mock_session):
            with patch(
                "shelfmark.new_releases.providers.openlibrary._fetch_works_page",
                return_value=([], 0),
            ) as mock_fetch:
                fetch_openlibrary_candidates(
                    _make_tracked_author(openlibrary_author_key="/authors/OL23919A")
                )
        # The key passed to _fetch_works_page must be normalised
        args = mock_fetch.call_args[0]
        assert args[1] == "OL23919A"  # (session, author_key, offset)

    # ── Pagination ──────────────────────────────────────────────────────────

    def test_single_page_result(self):
        entry = _make_work_entry("OL1W", "Dune")
        mock_session = MagicMock()
        with self._patch_provider_session(mock_session):
            with patch(
                "shelfmark.new_releases.providers.openlibrary._fetch_works_page",
                return_value=([entry], 1),
            ):
                candidates, resolved_key = fetch_openlibrary_candidates(
                    _make_tracked_author(openlibrary_author_key="OL23919A")
                )
        assert len(candidates) == 1
        assert candidates[0]["title"] == "Dune"
        assert resolved_key == "OL23919A"

    def test_multi_page_result(self):
        # total must exceed _PAGE_SIZE (50) so pagination advances to page 2.
        total = _PAGE_SIZE + 1
        entry_a = _make_work_entry("OL1W", "Dune")
        entry_b = _make_work_entry("OL2W", "Dune Messiah")
        # Page 1 returns one entry and signals more exist; page 2 returns one entry and exhausts.
        page_results = [([entry_a], total), ([entry_b], total)]

        mock_session = MagicMock()
        with self._patch_provider_session(mock_session):
            with patch(
                "shelfmark.new_releases.providers.openlibrary._fetch_works_page",
                side_effect=page_results,
            ):
                candidates, _ = fetch_openlibrary_candidates(
                    _make_tracked_author(openlibrary_author_key="OL23919A")
                )
        assert len(candidates) == 2

    def test_pagination_stops_when_total_exhausted(self):
        """Stops when offset >= total, even if _fetch_works_page keeps returning entries."""
        # 3 entries total; first page returns all 3 with total=3 → offset (50) >= total (3) → stop
        entries = [_make_work_entry(f"OL{i}W", f"Book {i}") for i in range(3)]
        mock_session = MagicMock()
        with self._patch_provider_session(mock_session):
            with patch(
                "shelfmark.new_releases.providers.openlibrary._fetch_works_page",
                return_value=(entries, 3),
            ) as mock_fetch:
                candidates, _ = fetch_openlibrary_candidates(
                    _make_tracked_author(openlibrary_author_key="OL23919A")
                )
        assert mock_fetch.call_count == 1
        assert len(candidates) == 3

    def test_pagination_stops_at_max_works(self):
        """Cap at _MAX_WORKS_PER_AUTHOR even when the API says more exist."""
        per_page = [_make_work_entry(f"OL{i}W", f"Book {i}") for i in range(_PAGE_SIZE)]
        huge_total = _MAX_WORKS_PER_AUTHOR * 10
        # Every page returns _PAGE_SIZE entries and a huge total
        total_pages = (_MAX_WORKS_PER_AUTHOR // _PAGE_SIZE) + 2
        page_results = [(list(per_page), huge_total)] * total_pages

        mock_session = MagicMock()
        with self._patch_provider_session(mock_session):
            with patch(
                "shelfmark.new_releases.providers.openlibrary._fetch_works_page",
                side_effect=page_results,
            ):
                candidates, _ = fetch_openlibrary_candidates(
                    _make_tracked_author(openlibrary_author_key="OL23919A")
                )
        assert len(candidates) <= _MAX_WORKS_PER_AUTHOR

    def test_stops_immediately_when_size_zero(self):
        """size=0 means the author has no works."""
        mock_session = MagicMock()
        with self._patch_provider_session(mock_session):
            with patch(
                "shelfmark.new_releases.providers.openlibrary._fetch_works_page",
                return_value=([], 0),
            ) as mock_fetch:
                candidates, resolved_key = fetch_openlibrary_candidates(
                    _make_tracked_author(openlibrary_author_key="OL23919A")
                )
        assert mock_fetch.call_count == 1
        assert candidates == []
        assert resolved_key == "OL23919A"

    def test_invalid_entries_filtered(self):
        """Entries missing key or title are silently dropped."""
        good = _make_work_entry("OL1W", "Dune")
        bad_no_key = {"title": "Orphan"}
        bad_no_title = {"key": "/works/OL2W"}
        entries = [good, bad_no_key, bad_no_title]

        mock_session = MagicMock()
        with self._patch_provider_session(mock_session):
            with patch(
                "shelfmark.new_releases.providers.openlibrary._fetch_works_page",
                return_value=(entries, 3),
            ):
                candidates, _ = fetch_openlibrary_candidates(
                    _make_tracked_author(openlibrary_author_key="OL23919A")
                )
        assert len(candidates) == 1
        assert candidates[0]["title"] == "Dune"

    # ── Candidate shape ─────────────────────────────────────────────────────

    def test_candidate_has_required_keys(self):
        entry = _make_work_entry()
        mock_session = MagicMock()
        with self._patch_provider_session(mock_session):
            with patch(
                "shelfmark.new_releases.providers.openlibrary._fetch_works_page",
                return_value=([entry], 1),
            ):
                candidates, _ = fetch_openlibrary_candidates(
                    _make_tracked_author(openlibrary_author_key="OL23919A")
                )

        required = {
            "provider", "provider_id", "title", "author",
            "release_date", "isbn_13", "asin", "cover_url",
            "series_name", "series_position", "book_data",
        }
        assert required.issubset(candidates[0].keys())

    def test_returned_key_matches_stored_key(self):
        mock_session = MagicMock()
        with self._patch_provider_session(mock_session):
            with patch(
                "shelfmark.new_releases.providers.openlibrary._fetch_works_page",
                return_value=([], 0),
            ):
                _, resolved_key = fetch_openlibrary_candidates(
                    _make_tracked_author(openlibrary_author_key="OL23919A")
                )
        assert resolved_key == "OL23919A"
