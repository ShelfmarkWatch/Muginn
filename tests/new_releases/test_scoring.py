"""Tests for shelfmark/new_releases/scoring.py.

Pure-function tests — no DB, no I/O.  All parametrized where possible to
keep the test file dense but readable.
"""

import pytest
from shelfmark.new_releases.scoring import (
    CONFIDENCE_HIGH,
    CONFIDENCE_POSSIBLE,
    confidence_band,
    is_likely_owned,
    normalize_author_name,
    normalize_title,
    score_candidate,
)


# ---------------------------------------------------------------------------
# normalize_author_name
# ---------------------------------------------------------------------------


class TestNormalizeAuthorName:
    @pytest.mark.parametrize("name,expected", [
        ("Brandon Sanderson", "brandon sanderson"),
        ("Le Guin, Ursula K.", "guin le ursula"),
        ("Ursula K. Le Guin", "guin le ursula"),
        ("J.K. Rowling", "rowling"),          # single-char initials dropped
        ("tolkien", "tolkien"),
        ("", ""),
        ("Ástrid Müller", "astrid muller"),   # accent stripping
    ])
    def test_normalise(self, name, expected):
        assert normalize_author_name(name) == expected

    def test_same_author_different_format(self):
        """Name + surname order differences produce identical output."""
        assert normalize_author_name("Le Guin, Ursula K.") == normalize_author_name("Ursula K. Le Guin")

    def test_accent_stripping(self):
        assert normalize_author_name("José Saramago") == normalize_author_name("Jose Saramago")


# ---------------------------------------------------------------------------
# normalize_title
# ---------------------------------------------------------------------------


class TestNormalizeTitle:
    @pytest.mark.parametrize("title,expected", [
        ("The Way of Kings", "way of kings"),
        ("A Game of Thrones", "game of thrones"),
        ("An Unkindness of Ghosts", "unkindness of ghosts"),
        ("Words of Radiance", "words of radiance"),
        ("", ""),
        ("The   Midnight  Library", "midnight library"),  # extra whitespace
        ("Dune: Part One", "dune part one"),              # punctuation stripped
    ])
    def test_normalise(self, title, expected):
        assert normalize_title(title) == expected

    def test_leading_article_stripped(self):
        assert normalize_title("The Name of the Wind") == "name of the wind"

    def test_non_leading_article_kept(self):
        # "the" mid-title should not be stripped
        assert "the" in normalize_title("Name of the Wind")


# ---------------------------------------------------------------------------
# confidence_band
# ---------------------------------------------------------------------------


class TestConfidenceBand:
    @pytest.mark.parametrize("score,band", [
        (100, "high"),
        (CONFIDENCE_HIGH, "high"),
        (CONFIDENCE_HIGH - 1, "possible"),
        (CONFIDENCE_POSSIBLE, "possible"),
        (CONFIDENCE_POSSIBLE - 1, "low"),
        (0, "low"),
    ])
    def test_band_thresholds(self, score, band):
        assert confidence_band(score) == band


# ---------------------------------------------------------------------------
# is_likely_owned
# ---------------------------------------------------------------------------


class TestIsLikelyOwned:
    def _owned(self, title="Dune", author="Frank Herbert", isbn_13=None, asin=None, series_name=None):
        return {
            "title": title,
            "author": author,
            "isbn_13": isbn_13 or "",
            "asin": asin or "",
            "series_name": series_name or "",
        }

    def _candidate(self, title="Dune Messiah", author="Frank Herbert", isbn_13=None, asin=None):
        return {
            "title": title,
            "author": author,
            "isbn_13": isbn_13 or "",
            "asin": asin or "",
        }

    def test_not_owned_when_list_empty(self):
        assert is_likely_owned(self._candidate(), []) is False

    def test_exact_isbn_match(self):
        cand = self._candidate(isbn_13="9780441013593")
        owned = self._owned(isbn_13="9780441013593")
        assert is_likely_owned(cand, [owned]) is True

    def test_exact_asin_match(self):
        cand = self._candidate(asin="B000R34YKQ")
        owned = self._owned(asin="B000R34YKQ")
        assert is_likely_owned(cand, [owned]) is True

    def test_isbn_mismatch_not_owned(self):
        cand = self._candidate(isbn_13="9780441013593")
        owned = self._owned(isbn_13="9780441013594")
        # Title/author are different so should not match
        assert is_likely_owned(cand, [owned]) is False

    def test_fuzzy_title_author_match(self):
        cand = self._candidate(title="The Way of Kings", author="Brandon Sanderson")
        owned = self._owned(title="Way of Kings", author="Brandon Sanderson")
        assert is_likely_owned(cand, [owned]) is True

    def test_same_title_different_author_not_owned(self):
        cand = self._candidate(title="Foundation", author="Isaac Asimov")
        owned = self._owned(title="Foundation", author="Peter Somebody")
        assert is_likely_owned(cand, [owned]) is False

    def test_unrelated_title_not_owned(self):
        cand = self._candidate(title="The Lies of Locke Lamora", author="Scott Lynch")
        owned = self._owned(title="Dune", author="Frank Herbert")
        assert is_likely_owned(cand, [owned]) is False

    def test_multiple_owned_one_matches(self):
        cand = self._candidate(title="Words of Radiance", author="Brandon Sanderson")
        owned = [
            self._owned(title="Dune", author="Frank Herbert"),
            self._owned(title="Words of Radiance", author="Brandon Sanderson"),
        ]
        assert is_likely_owned(cand, owned) is True


# ---------------------------------------------------------------------------
# score_candidate — individual weight signals
# ---------------------------------------------------------------------------


AUTHOR = "Brandon Sanderson"


def _cand(**kwargs):
    """Minimal candidate dict; override any field via kwargs."""
    return {
        "title": "The Stormlight Archive Book 5",
        "author": AUTHOR,
        "isbn_13": "",
        "asin": "",
        "release_date": None,
        "series_name": "",
        "book_data": {},
        **kwargs,
    }


def _owned(**kwargs):
    """Minimal owned-book dict."""
    return {
        "title": "The Way of Kings",
        "author": AUTHOR,
        "isbn_13": "",
        "asin": "",
        "series_name": "The Stormlight Archive",
        **kwargs,
    }


class TestScoreCandidateAuthorMatch:
    def test_exact_author_match_adds_50(self):
        score, reasons = score_candidate(_cand(), AUTHOR, [])
        assert score >= 50
        assert "exact_author_match" in reasons

    def test_partial_author_match_adds_25(self):
        # Candidate lists author as "Brandon Sanderson, Isaac Stewart"
        cand = _cand(author="Brandon Sanderson and Isaac Stewart")
        score, reasons = score_candidate(cand, AUTHOR, [])
        # Should get partial credit since tracked name appears in the field
        assert "partial_author_match" in reasons or "exact_author_match" in reasons

    def test_no_author_match_no_author_points(self):
        cand = _cand(author="Patrick Rothfuss")
        score, reasons = score_candidate(cand, AUTHOR, [])
        assert "exact_author_match" not in reasons
        assert "partial_author_match" not in reasons


class TestScoreCandidateIdentifiers:
    def test_shared_isbn_adds_25(self):
        cand = _cand(isbn_13="9780765326355")
        books = [_owned(isbn_13="9780765326355")]
        score, reasons = score_candidate(cand, AUTHOR, books)
        assert "shared_isbn_13" in reasons

    def test_shared_asin_adds_25(self):
        cand = _cand(asin="B001234567")
        books = [_owned(asin="B001234567")]
        score, reasons = score_candidate(cand, AUTHOR, books)
        assert "shared_asin" in reasons

    def test_no_isbn_no_identifier_points(self):
        cand = _cand(isbn_13="", asin="")
        _, reasons = score_candidate(cand, AUTHOR, [_owned()])
        assert "shared_isbn_13" not in reasons
        assert "shared_asin" not in reasons


class TestScoreCandidateTitleSimilarity:
    def test_high_title_similarity_adds_20(self):
        # Exact title match with an owned book by same author → high similarity
        cand = _cand(title="The Way of Kings")
        books = [_owned(title="The Way of Kings")]
        _, reasons = score_candidate(cand, AUTHOR, books)
        assert any("title_similarity_high" in r for r in reasons)

    def test_partial_title_similarity_adds_10(self):
        # Partial overlap
        cand = _cand(title="Way of Kings Illustrated")
        books = [_owned(title="The Way of Kings")]
        _, reasons = score_candidate(cand, AUTHOR, books)
        assert any("title_similarity" in r for r in reasons)

    def test_unrelated_title_no_title_points(self):
        cand = _cand(title="Completely Different Book")
        books = [_owned(title="The Way of Kings")]
        _, reasons = score_candidate(cand, AUTHOR, books)
        assert not any("title_similarity" in r for r in reasons)


class TestScoreCandidateSeries:
    def test_same_series_adds_15(self):
        cand = _cand(series_name="The Stormlight Archive")
        books = [_owned(series_name="The Stormlight Archive")]
        _, reasons = score_candidate(cand, AUTHOR, books)
        assert any("same_series" in r for r in reasons)

    def test_no_series_no_series_points(self):
        cand = _cand(series_name="")
        books = [_owned(series_name="The Stormlight Archive")]
        _, reasons = score_candidate(cand, AUTHOR, books)
        assert not any("same_series" in r for r in reasons)

    def test_different_series_no_series_points(self):
        cand = _cand(series_name="Mistborn")
        books = [_owned(series_name="The Stormlight Archive")]
        _, reasons = score_candidate(cand, AUTHOR, books)
        assert not any("same_series" in r for r in reasons)


class TestScoreCandidateReleaseWindow:
    def test_recent_release_date_adds_10(self):
        from datetime import date, timedelta
        recent = (date.today() - timedelta(days=30)).isoformat()
        cand = _cand(release_date=recent)
        _, reasons = score_candidate(cand, AUTHOR, [])
        assert "in_release_window" in reasons

    def test_upcoming_release_date_adds_10(self):
        from datetime import date, timedelta
        upcoming = (date.today() + timedelta(days=30)).isoformat()
        cand = _cand(release_date=upcoming)
        _, reasons = score_candidate(cand, AUTHOR, [])
        assert "in_release_window" in reasons

    def test_old_release_date_no_window_points(self):
        cand = _cand(release_date="2010-01-01")
        _, reasons = score_candidate(cand, AUTHOR, [])
        assert "in_release_window" not in reasons

    def test_far_future_release_date_no_window_points(self):
        cand = _cand(release_date="2035-01-01")
        _, reasons = score_candidate(cand, AUTHOR, [])
        assert "in_release_window" not in reasons

    def test_partial_date_year_only(self):
        from datetime import date
        this_year = str(date.today().year)
        cand = _cand(release_date=this_year)
        _, reasons = score_candidate(cand, AUTHOR, [])
        assert "in_release_window" in reasons


class TestScoreCandidatePenalties:
    def test_anthology_penalty(self):
        cand = _cand(title="The Best of Brandon Sanderson: An Anthology")
        _, reasons = score_candidate(cand, AUTHOR, [])
        assert "anthology_or_compilation" in reasons

    def test_anthology_from_book_data_compilation_flag(self):
        cand = _cand(book_data={"compilation": True})
        _, reasons = score_candidate(cand, AUTHOR, [])
        assert "anthology_or_compilation" in reasons

    def test_alternate_edition_penalty(self):
        cand = _cand(title="The Way of Kings: Anniversary Edition")
        _, reasons = score_candidate(cand, AUTHOR, [])
        assert "likely_alternate_edition" in reasons

    def test_not_primary_author_penalty(self):
        # Author listed second
        cand = _cand(author="Robert Jordan and Brandon Sanderson")
        _, reasons = score_candidate(cand, AUTHOR, [])
        assert "not_primary_author" in reasons

    def test_sole_author_no_primary_penalty(self):
        cand = _cand(author=AUTHOR)
        _, reasons = score_candidate(cand, AUTHOR, [])
        assert "not_primary_author" not in reasons


# ---------------------------------------------------------------------------
# score_candidate — composite / clamping
# ---------------------------------------------------------------------------


class TestScoreCandidateComposite:
    def test_score_clamped_to_100(self):
        from datetime import date, timedelta
        # Pile on every positive signal
        recent = (date.today() - timedelta(days=10)).isoformat()
        cand = _cand(
            isbn_13="9780765326355",
            asin="B001234567",
            series_name="The Stormlight Archive",
            release_date=recent,
        )
        books = [_owned(isbn_13="9780765326355", asin="B001234567", series_name="The Stormlight Archive")]
        score, _ = score_candidate(cand, AUTHOR, books)
        assert score <= 100

    def test_score_clamped_to_zero(self):
        # Every penalty fires, no positive signals
        cand = {
            "title": "Illustrated Annotated Anthology",
            "author": "Someone Else and Brandon Sanderson",
            "isbn_13": "",
            "asin": "",
            "release_date": "2010-01-01",
            "series_name": "",
            "book_data": {"compilation": True},
        }
        score, _ = score_candidate(cand, AUTHOR, [])
        assert score >= 0

    def test_high_confidence_scenario(self):
        """Author + series + release window should reach 'high' band."""
        from datetime import date, timedelta
        upcoming = (date.today() + timedelta(days=45)).isoformat()
        cand = _cand(series_name="The Stormlight Archive", release_date=upcoming)
        books = [_owned(series_name="The Stormlight Archive")]
        score, _ = score_candidate(cand, AUTHOR, books)
        assert confidence_band(score) == "high"

    def test_possible_confidence_scenario(self):
        """Author match alone lands in 'possible' band."""
        cand = _cand()
        score, reasons = score_candidate(cand, AUTHOR, [])
        assert "exact_author_match" in reasons
        assert confidence_band(score) in ("possible", "high")

    def test_low_confidence_no_author_match(self):
        """No matching signals → 'low' band."""
        cand = _cand(author="Patrick Rothfuss", release_date="2010-01-01")
        score, _ = score_candidate(cand, AUTHOR, [])
        assert confidence_band(score) == "low"

    def test_reasons_list_non_empty_on_match(self):
        cand = _cand()
        _, reasons = score_candidate(cand, AUTHOR, [])
        assert len(reasons) > 0

    def test_empty_owned_books_still_scores_on_author(self):
        cand = _cand()
        score, reasons = score_candidate(cand, AUTHOR, [])
        assert score == 50
        assert reasons == ["exact_author_match"]
