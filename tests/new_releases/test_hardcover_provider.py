"""Tests for shelfmark/new_releases/providers/hardcover.py.

All tests are fully mocked — no live Hardcover API calls, no DB access.
HardcoverProvider is patched at the import boundary so the module
under test can import it without a valid API key or network.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from shelfmark.new_releases.providers.hardcover import (
    _MAX_BOOKS_PER_AUTHOR,
    _PAGE_SIZE,
    _book_data_to_candidate,
    _fetch_page,
    _parse_author_id_from_option,
    fetch_hardcover_candidates,
)


# ---------------------------------------------------------------------------
# Helpers / factories
# ---------------------------------------------------------------------------

def _make_book_metadata(
    provider_id: str = "42",
    title: str = "Test Book",
    authors: list[str] | None = None,
    isbn_13: str | None = None,
    cover_url: str | None = None,
    description: str | None = None,
    publish_year: int | None = 2024,
    series_name: str | None = None,
    series_position: float | None = None,
    series_count: int | None = None,
    source_url: str | None = None,
    subtitle: str | None = None,
) -> SimpleNamespace:
    """Build a minimal BookMetadata-like namespace for testing."""
    return SimpleNamespace(
        provider="hardcover",
        provider_id=provider_id,
        title=title,
        subtitle=subtitle,
        authors=authors if authors is not None else ["Brandon Sanderson"],
        isbn_13=isbn_13,
        cover_url=cover_url,
        description=description,
        publish_year=publish_year,
        series_name=series_name,
        series_position=series_position,
        series_count=series_count,
        source_url=source_url,
    )


def _make_raw_book(
    book_id: int = 42,
    release_date: str | None = "2024-03-15",
    compilation: bool = False,
    cached_contributors: list | None = None,
) -> dict:
    return {
        "id": book_id,
        "title": "Test Book",
        "release_date": release_date,
        "compilation": compilation,
        "cached_contributors": cached_contributors or [],
    }


def _make_tracked_author(
    name: str = "Brandon Sanderson",
    hardcover_author_id: int | None = None,
) -> dict:
    return {
        "id": 1,
        "name": name,
        "hardcover_author_id": hardcover_author_id,
        "openlibrary_author_key": None,
        "follow_state": "active",
        "owned_book_count": 5,
    }


# ---------------------------------------------------------------------------
# _parse_author_id_from_option
# ---------------------------------------------------------------------------

class TestParseAuthorIdFromOption:
    @pytest.mark.parametrize("value,expected", [
        ("id:123", 123),
        ("id:1", 1),
        ("id:999999", 999999),
    ])
    def test_valid_options(self, value, expected):
        option = {"value": value, "label": "Some Author"}
        assert _parse_author_id_from_option(option) == expected

    @pytest.mark.parametrize("option", [
        {"value": "not_an_id", "label": "Author"},
        {"value": "id:abc", "label": "Author"},
        {"value": "", "label": "Author"},
        {"label": "Author"},          # no "value" key
        {},
    ])
    def test_invalid_options_return_none(self, option):
        assert _parse_author_id_from_option(option) is None

    def test_id_zero_parses_to_zero(self):
        """id:0 is technically parseable even though callers treat 0 as falsy."""
        assert _parse_author_id_from_option({"value": "id:0"}) == 0


# ---------------------------------------------------------------------------
# _book_data_to_candidate
# ---------------------------------------------------------------------------

class TestBookDataToCandidate:
    def test_basic_fields(self):
        book = _make_book_metadata()
        raw = _make_raw_book()
        cand = _book_data_to_candidate(book, raw)

        assert cand["provider"] == "hardcover"
        assert cand["provider_id"] == "42"
        assert cand["title"] == "Test Book"
        assert cand["author"] == "Brandon Sanderson"

    def test_release_date_from_raw_book(self):
        book = _make_book_metadata()
        raw = _make_raw_book(release_date="2025-06-01")
        cand = _book_data_to_candidate(book, raw)
        assert cand["release_date"] == "2025-06-01"

    def test_release_date_none_when_absent(self):
        book = _make_book_metadata()
        raw = _make_raw_book(release_date=None)
        cand = _book_data_to_candidate(book, raw)
        assert cand["release_date"] is None

    def test_asin_always_none(self):
        """Hardcover does not expose ASINs."""
        cand = _book_data_to_candidate(_make_book_metadata(), _make_raw_book())
        assert cand["asin"] is None

    def test_series_fields_forwarded(self):
        book = _make_book_metadata(
            series_name="The Stormlight Archive",
            series_position=1.0,
        )
        cand = _book_data_to_candidate(book, _make_raw_book())
        assert cand["series_name"] == "The Stormlight Archive"
        assert cand["series_position"] == 1.0

    def test_no_authors_gives_none_author(self):
        book = _make_book_metadata(authors=[])
        cand = _book_data_to_candidate(book, _make_raw_book())
        assert cand["author"] is None

    def test_multi_author_uses_first(self):
        book = _make_book_metadata(authors=["Author A", "Author B"])
        cand = _book_data_to_candidate(book, _make_raw_book())
        assert cand["author"] == "Author A"

    def test_book_data_blob_includes_scorer_fields(self):
        contributors = [{"name": "Brandon Sanderson", "contribution": "Author"}]
        raw = _make_raw_book(compilation=True, cached_contributors=contributors)
        cand = _book_data_to_candidate(_make_book_metadata(), raw)

        blob = cand["book_data"]
        assert blob["compilation"] is True
        assert blob["cached_contributors"] == contributors

    def test_book_data_blob_includes_rich_metadata(self):
        book = _make_book_metadata(
            description="An epic fantasy",
            source_url="https://hardcover.app/books/test",
            publish_year=2024,
        )
        blob = _book_data_to_candidate(book, _make_raw_book())["book_data"]
        assert blob["description"] == "An epic fantasy"
        assert blob["source_url"] == "https://hardcover.app/books/test"
        assert blob["publish_year"] == 2024

    def test_compilation_defaults_to_false_when_missing(self):
        raw = {"id": 1}  # no "compilation" key
        cand = _book_data_to_candidate(_make_book_metadata(), raw)
        assert cand["book_data"]["compilation"] is False

    def test_cached_contributors_defaults_to_empty_list(self):
        raw = {"id": 1}
        cand = _book_data_to_candidate(_make_book_metadata(), raw)
        assert cand["book_data"]["cached_contributors"] == []


# ---------------------------------------------------------------------------
# _fetch_page
# ---------------------------------------------------------------------------

class TestFetchPage:
    def _make_raw_result(
        self,
        contributions: list[dict] | None = None,
        total_count: int = 0,
    ) -> dict:
        """Build a minimal GraphQL response matching AUTHOR_BOOKS_BY_ID_QUERY."""
        return {
            "authors": [
                {
                    "name": "Brandon Sanderson",
                    "contributions": contributions or [],
                    "contributions_aggregate": {
                        "aggregate": {"count": total_count}
                    },
                }
            ]
        }

    def _make_contribution(self, book_id: int = 1, contribution: str = "Author") -> dict:
        return {
            "contribution": contribution,
            "book": {
                "id": book_id,
                "title": f"Book {book_id}",
                "subtitle": None,
                "slug": f"book-{book_id}",
                "release_date": "2024-01-01",
                "headline": None,
                "description": None,
                "pages": 400,
                "rating": 4.2,
                "ratings_count": 1000,
                "users_count": 500,
                "compilation": False,
                "editions_count": 3,
                "cached_image": None,
                "cached_contributors": [{"name": "Brandon Sanderson", "contribution": "Author"}],
                "contributions": [{"author": {"name": "Brandon Sanderson"}}],
                "featured_book_series": None,
            },
        }

    def test_empty_raw_result_returns_no_candidates(self):
        mock_provider = MagicMock()
        mock_provider._execute_query.return_value = None

        with patch(
            "shelfmark.new_releases.providers.hardcover.AUTHOR_BOOKS_BY_ID_QUERY",
            "MOCK_QUERY",
        ):
            candidates, has_more = _fetch_page(mock_provider, author_id=1, page=1)

        assert candidates == []
        assert has_more is False

    def test_single_book_page(self):
        contrib = self._make_contribution(book_id=99)
        raw = self._make_raw_result(contributions=[contrib], total_count=1)

        mock_provider = MagicMock()
        mock_provider._execute_query.return_value = raw
        mock_provider._parse_book.return_value = _make_book_metadata(provider_id="99")

        with patch(
            "shelfmark.new_releases.providers.hardcover.AUTHOR_BOOKS_BY_ID_QUERY",
            "MOCK_QUERY",
        ):
            candidates, has_more = _fetch_page(mock_provider, author_id=1, page=1)

        assert len(candidates) == 1
        assert candidates[0]["provider_id"] == "99"
        assert has_more is False

    def test_has_more_true_when_more_exist(self):
        # 1 contribution returned out of 100 total → has_more should be True
        contrib = self._make_contribution()
        raw = self._make_raw_result(contributions=[contrib], total_count=100)

        mock_provider = MagicMock()
        mock_provider._execute_query.return_value = raw
        mock_provider._parse_book.return_value = _make_book_metadata()

        with patch(
            "shelfmark.new_releases.providers.hardcover.AUTHOR_BOOKS_BY_ID_QUERY",
            "MOCK_QUERY",
        ):
            _, has_more = _fetch_page(mock_provider, author_id=1, page=1)

        assert has_more is True

    def test_non_author_contributions_skipped(self):
        """Contributions like 'Foreword' or 'Editor' should be filtered out."""
        foreword = self._make_contribution(book_id=1, contribution="Foreword")
        editor = self._make_contribution(book_id=2, contribution="Editor")
        author = self._make_contribution(book_id=3, contribution="Author")
        raw = self._make_raw_result(
            contributions=[foreword, editor, author],
            total_count=3,
        )

        mock_provider = MagicMock()
        mock_provider._execute_query.return_value = raw
        mock_provider._parse_book.return_value = _make_book_metadata(provider_id="3")

        with patch(
            "shelfmark.new_releases.providers.hardcover.AUTHOR_BOOKS_BY_ID_QUERY",
            "MOCK_QUERY",
        ):
            candidates, _ = _fetch_page(mock_provider, author_id=1, page=1)

        # Only the "Author" contribution survives
        assert len(candidates) == 1

    def test_empty_contribution_string_is_not_filtered(self):
        """contribution='' means the default role (author) — must not be skipped."""
        contrib = self._make_contribution(book_id=7, contribution="")
        raw = self._make_raw_result(contributions=[contrib], total_count=1)

        mock_provider = MagicMock()
        mock_provider._execute_query.return_value = raw
        mock_provider._parse_book.return_value = _make_book_metadata(provider_id="7")

        with patch(
            "shelfmark.new_releases.providers.hardcover.AUTHOR_BOOKS_BY_ID_QUERY",
            "MOCK_QUERY",
        ):
            candidates, _ = _fetch_page(mock_provider, author_id=1, page=1)

        assert len(candidates) == 1

    def test_parse_book_exception_is_skipped(self):
        contrib = self._make_contribution(book_id=1)
        raw = self._make_raw_result(contributions=[contrib], total_count=1)

        mock_provider = MagicMock()
        mock_provider._execute_query.return_value = raw
        mock_provider._parse_book.side_effect = ValueError("bad data")

        with patch(
            "shelfmark.new_releases.providers.hardcover.AUTHOR_BOOKS_BY_ID_QUERY",
            "MOCK_QUERY",
        ):
            candidates, _ = _fetch_page(mock_provider, author_id=1, page=1)

        # The broken book is silently skipped
        assert candidates == []

    def test_release_date_is_pulled_from_raw_book(self):
        contrib = self._make_contribution(book_id=5)
        contrib["book"]["release_date"] = "2025-11-20"
        raw = self._make_raw_result(contributions=[contrib], total_count=1)

        mock_provider = MagicMock()
        mock_provider._execute_query.return_value = raw
        mock_provider._parse_book.return_value = _make_book_metadata(provider_id="5")

        with patch(
            "shelfmark.new_releases.providers.hardcover.AUTHOR_BOOKS_BY_ID_QUERY",
            "MOCK_QUERY",
        ):
            candidates, _ = _fetch_page(mock_provider, author_id=1, page=1)

        assert candidates[0]["release_date"] == "2025-11-20"


# ---------------------------------------------------------------------------
# fetch_hardcover_candidates
# ---------------------------------------------------------------------------

_PATCH_PROVIDER = "shelfmark.new_releases.providers.hardcover.HardcoverProvider"


class TestFetchHardcoverCandidates:
    def _make_provider(
        self,
        *,
        available: bool = True,
        author_options: list[dict] | None = None,
        page_results: list[tuple[list, bool]] | None = None,
    ) -> MagicMock:
        """Build a mocked HardcoverProvider."""
        mock = MagicMock()
        mock.is_available.return_value = available
        mock._search_author_options.return_value = (
            author_options if author_options is not None else [{"value": "id:101", "label": "Brandon Sanderson"}]
        )
        # _fetch_page is patched at a higher level; _execute_query + _parse_book
        # are set up here for _fetch_page internals.
        mock._execute_query.return_value = None
        mock._parse_book.return_value = _make_book_metadata()
        return mock

    # ── Unavailable provider ────────────────────────────────────────────────

    def test_returns_empty_when_not_available(self):
        with patch(_PATCH_PROVIDER) as MockCls:
            MockCls.return_value.is_available.return_value = False
            candidates, author_id = fetch_hardcover_candidates(
                _make_tracked_author()
            )
        assert candidates == []
        assert author_id is None

    # ── Author ID resolution ────────────────────────────────────────────────

    def test_skips_lookup_when_id_already_stored(self):
        with patch(_PATCH_PROVIDER) as MockCls:
            provider = MockCls.return_value
            provider.is_available.return_value = True
            provider._search_author_options.return_value = []

            with patch(
                "shelfmark.new_releases.providers.hardcover._fetch_page",
                return_value=([], False),
            ):
                fetch_hardcover_candidates(
                    _make_tracked_author(hardcover_author_id=999)
                )

        # _search_author_options must NOT be called when ID is already known
        provider._search_author_options.assert_not_called()

    def test_resolves_author_id_from_options(self):
        with patch(_PATCH_PROVIDER) as MockCls:
            provider = MockCls.return_value
            provider.is_available.return_value = True
            provider._search_author_options.return_value = [
                {"value": "id:777", "label": "Brandon Sanderson"},
            ]

            with patch(
                "shelfmark.new_releases.providers.hardcover._fetch_page",
                return_value=([], False),
            ):
                _, resolved_id = fetch_hardcover_candidates(
                    _make_tracked_author(hardcover_author_id=None)
                )

        assert resolved_id == 777

    def test_returns_none_when_no_options_found(self):
        with patch(_PATCH_PROVIDER) as MockCls:
            provider = MockCls.return_value
            provider.is_available.return_value = True
            provider._search_author_options.return_value = []

            candidates, resolved_id = fetch_hardcover_candidates(
                _make_tracked_author(hardcover_author_id=None)
            )

        assert candidates == []
        assert resolved_id is None

    def test_returns_none_when_option_value_malformed(self):
        with patch(_PATCH_PROVIDER) as MockCls:
            provider = MockCls.return_value
            provider.is_available.return_value = True
            provider._search_author_options.return_value = [
                {"value": "bad_format", "label": "Someone"}
            ]

            candidates, resolved_id = fetch_hardcover_candidates(
                _make_tracked_author(hardcover_author_id=None)
            )

        assert candidates == []
        assert resolved_id is None

    # ── Pagination ──────────────────────────────────────────────────────────

    def test_single_page_result(self):
        book = _make_book_metadata(provider_id="10")
        candidate = _book_data_to_candidate(book, _make_raw_book(book_id=10))

        with patch(_PATCH_PROVIDER) as MockCls:
            provider = MockCls.return_value
            provider.is_available.return_value = True

            with patch(
                "shelfmark.new_releases.providers.hardcover._fetch_page",
                return_value=([candidate], False),
            ):
                candidates, resolved_id = fetch_hardcover_candidates(
                    _make_tracked_author(hardcover_author_id=101)
                )

        assert len(candidates) == 1
        assert candidates[0]["provider_id"] == "10"
        assert resolved_id == 101

    def test_multi_page_result(self):
        """Pages are consumed until has_more=False."""
        book_a = _make_book_metadata(provider_id="1")
        book_b = _make_book_metadata(provider_id="2")
        cand_a = _book_data_to_candidate(book_a, _make_raw_book(book_id=1))
        cand_b = _book_data_to_candidate(book_b, _make_raw_book(book_id=2))

        page_results = [([cand_a], True), ([cand_b], False)]

        with patch(_PATCH_PROVIDER) as MockCls:
            provider = MockCls.return_value
            provider.is_available.return_value = True

            with patch(
                "shelfmark.new_releases.providers.hardcover._fetch_page",
                side_effect=page_results,
            ):
                candidates, _ = fetch_hardcover_candidates(
                    _make_tracked_author(hardcover_author_id=101)
                )

        assert len(candidates) == 2

    def test_pagination_stops_at_max_books(self):
        """Pagination halts when total fetched books hits _MAX_BOOKS_PER_AUTHOR."""
        # Each page returns _PAGE_SIZE candidates and claims more exist.
        per_page = [
            _book_data_to_candidate(
                _make_book_metadata(provider_id=str(i)),
                _make_raw_book(book_id=i),
            )
            for i in range(_PAGE_SIZE)
        ]

        # Pages always report has_more=True — the cap must stop iteration.
        total_pages = (_MAX_BOOKS_PER_AUTHOR // _PAGE_SIZE) + 2  # more than enough
        page_results = [(list(per_page), True)] * total_pages

        with patch(_PATCH_PROVIDER) as MockCls:
            provider = MockCls.return_value
            provider.is_available.return_value = True

            with patch(
                "shelfmark.new_releases.providers.hardcover._fetch_page",
                side_effect=page_results,
            ):
                candidates, _ = fetch_hardcover_candidates(
                    _make_tracked_author(hardcover_author_id=101)
                )

        assert len(candidates) <= _MAX_BOOKS_PER_AUTHOR

    def test_resolved_id_returned_even_when_no_books(self):
        """Author ID is resolved but the author has published nothing yet."""
        with patch(_PATCH_PROVIDER) as MockCls:
            provider = MockCls.return_value
            provider.is_available.return_value = True
            provider._search_author_options.return_value = [
                {"value": "id:42", "label": "New Author"}
            ]

            with patch(
                "shelfmark.new_releases.providers.hardcover._fetch_page",
                return_value=([], False),
            ):
                candidates, resolved_id = fetch_hardcover_candidates(
                    _make_tracked_author(hardcover_author_id=None)
                )

        assert candidates == []
        assert resolved_id == 42

    def test_stored_author_id_returned_unchanged(self):
        """When hardcover_author_id is already stored it is returned as-is."""
        with patch(_PATCH_PROVIDER) as MockCls:
            provider = MockCls.return_value
            provider.is_available.return_value = True

            with patch(
                "shelfmark.new_releases.providers.hardcover._fetch_page",
                return_value=([], False),
            ):
                _, resolved_id = fetch_hardcover_candidates(
                    _make_tracked_author(hardcover_author_id=555)
                )

        assert resolved_id == 555

    # ── Candidate shape ─────────────────────────────────────────────────────

    def test_candidate_has_required_keys(self):
        book = _make_book_metadata(provider_id="7")
        cand = _book_data_to_candidate(book, _make_raw_book(book_id=7))

        with patch(_PATCH_PROVIDER) as MockCls:
            provider = MockCls.return_value
            provider.is_available.return_value = True

            with patch(
                "shelfmark.new_releases.providers.hardcover._fetch_page",
                return_value=([cand], False),
            ):
                candidates, _ = fetch_hardcover_candidates(
                    _make_tracked_author(hardcover_author_id=1)
                )

        required = {
            "provider", "provider_id", "title", "author",
            "release_date", "isbn_13", "asin", "cover_url",
            "series_name", "series_position", "book_data",
        }
        assert required.issubset(candidates[0].keys())
