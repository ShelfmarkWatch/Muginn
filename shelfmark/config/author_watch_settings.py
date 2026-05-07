"""Author Watch settings tab registration.

Registers the "Author Watch" tab in the Settings modal via the
``@register_settings`` decorator.  Values are persisted to
``CONFIG_DIR/plugins/author_watch.json`` and resolved by
``shelfmark.core.config.Config`` as: ENV var → config file → default.

This module is loaded lazily via ``importlib.import_module`` inside each
settings API route (same pattern as ``new_releases_settings.py`` and
``notifications_settings.py``).
"""

from __future__ import annotations

from shelfmark.core.settings_registry import (
    CheckboxField,
    HeadingField,
    NumberField,
    SelectField,
    SettingsField,
    register_settings,
)


@register_settings("author_watch", "Author Watch", icon="eye", order=9)
def author_watch_settings() -> list[SettingsField]:
    """Settings for the Author Watch scanner and default behaviour."""
    return [
        HeadingField(
            key="author_watch_scanner_heading",
            title="Scanner",
            description=(
                "Controls how often Shelfmark checks for new books by authors you are watching."
            ),
        ),
        CheckboxField(
            key="AUTHOR_WATCH_ENABLED",
            label="Enable Author Watch scanner",
            description=(
                "When enabled, Shelfmark periodically checks Hardcover and OpenLibrary "
                "for new releases by authors you have added to your Author Watch list."
            ),
            default=True,
        ),
        NumberField(
            key="AUTHOR_WATCH_SCAN_INTERVAL_HOURS",
            label="Scan interval (hours)",
            description=(
                "How often the scanner runs per watched author. "
                "Changes take effect at the start of the next sleep cycle."
            ),
            default=24,
            min_value=1,
            step=1,
            show_when={"field": "AUTHOR_WATCH_ENABLED", "value": True},
        ),
        NumberField(
            key="AUTHOR_WATCH_MAX_BOOKS_PER_SCAN",
            label="Max books per author per scan",
            description=(
                "Maximum number of new books to process per author per scan cycle. "
                "Lowering this reduces API calls but may miss rapid back-catalogue additions."
            ),
            default=50,
            min_value=1,
            step=1,
            show_when={"field": "AUTHOR_WATCH_ENABLED", "value": True},
        ),
        HeadingField(
            key="author_watch_defaults_heading",
            title="Defaults",
            description="Default values applied when adding a new author watch.",
        ),
        SelectField(
            key="AUTHOR_WATCH_DEFAULT_ACTION",
            label="Default action for new watches",
            description=(
                "What Shelfmark does when it finds a new book for a watched author. "
                "Can be overridden per-watch."
            ),
            options=[
                {"value": "watchlist", "label": "Add to watchlist"},
                {"value": "request", "label": "Auto-request"},
            ],
            default="watchlist",
        ),
    ]
