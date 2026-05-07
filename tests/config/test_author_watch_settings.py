"""Tests for Author Watch settings tab registration."""

import shelfmark.config.author_watch_settings  # noqa: F401 — triggers @register_settings
from shelfmark.core import settings_registry
from shelfmark.core.settings_registry import CheckboxField, NumberField, SelectField


def _field_map(tab_name: str) -> dict:
    tab = settings_registry.get_settings_tab(tab_name)
    assert tab is not None, f"Settings tab '{tab_name}' was not registered"
    return {field.key: field for field in tab.fields if hasattr(field, "key")}


# ---------------------------------------------------------------------------
# Tab registration
# ---------------------------------------------------------------------------


def test_author_watch_tab_is_registered():
    tab = settings_registry.get_settings_tab("author_watch")
    assert tab is not None
    assert tab.display_name == "Author Watch"


def test_author_watch_tab_order():
    """Author Watch should appear after New Releases (order 8) as order 9."""
    tab = settings_registry.get_settings_tab("author_watch")
    assert tab is not None
    assert tab.order == 9


# ---------------------------------------------------------------------------
# Field presence
# ---------------------------------------------------------------------------


def test_author_watch_tab_registers_expected_fields():
    fields = _field_map("author_watch")
    expected = {
        "AUTHOR_WATCH_ENABLED",
        "AUTHOR_WATCH_SCAN_INTERVAL_HOURS",
        "AUTHOR_WATCH_MAX_BOOKS_PER_SCAN",
        "AUTHOR_WATCH_DEFAULT_ACTION",
    }
    assert expected.issubset(fields.keys())


# ---------------------------------------------------------------------------
# Field types and defaults
# ---------------------------------------------------------------------------


def test_author_watch_enabled_is_checkbox_defaulting_to_true():
    fields = _field_map("author_watch")
    field = fields["AUTHOR_WATCH_ENABLED"]
    assert isinstance(field, CheckboxField)
    assert field.default is True


def test_scan_interval_is_number_with_correct_defaults():
    fields = _field_map("author_watch")
    field = fields["AUTHOR_WATCH_SCAN_INTERVAL_HOURS"]
    assert isinstance(field, NumberField)
    assert field.default == 24
    assert field.min_value == 1


def test_max_books_per_scan_is_number_with_correct_defaults():
    fields = _field_map("author_watch")
    field = fields["AUTHOR_WATCH_MAX_BOOKS_PER_SCAN"]
    assert isinstance(field, NumberField)
    assert field.default == 50
    assert field.min_value == 1


def test_default_action_is_select_with_two_options():
    fields = _field_map("author_watch")
    field = fields["AUTHOR_WATCH_DEFAULT_ACTION"]
    assert isinstance(field, SelectField)
    option_values = [opt["value"] for opt in field.options]
    assert set(option_values) == {"watchlist", "request"}


def test_default_action_defaults_to_watchlist():
    fields = _field_map("author_watch")
    field = fields["AUTHOR_WATCH_DEFAULT_ACTION"]
    assert field.default == "watchlist"


# ---------------------------------------------------------------------------
# Conditional visibility
# ---------------------------------------------------------------------------


def test_scan_interval_shown_when_enabled():
    fields = _field_map("author_watch")
    field = fields["AUTHOR_WATCH_SCAN_INTERVAL_HOURS"]
    assert field.show_when == {"field": "AUTHOR_WATCH_ENABLED", "value": True}


def test_max_books_shown_when_enabled():
    fields = _field_map("author_watch")
    field = fields["AUTHOR_WATCH_MAX_BOOKS_PER_SCAN"]
    assert field.show_when == {"field": "AUTHOR_WATCH_ENABLED", "value": True}
