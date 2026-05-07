"""New Releases settings tab registration.

Registers the "New Releases" tab in the Settings modal via the
``@register_settings`` decorator.  Values are persisted to
``CONFIG_DIR/plugins/new_releases.json`` and resolved by
``shelfmark.core.config.Config`` as: ENV var → config file → default.

This module is loaded lazily via ``importlib.import_module`` inside each
settings API route (same pattern as ``notifications_settings.py`` and
``users_settings.py``).
"""

from __future__ import annotations

from shelfmark.core.settings_registry import (
    CheckboxField,
    HeadingField,
    NumberField,
    SettingsField,
    register_settings,
)


@register_settings("new_releases", "New Releases", icon="sparkles", order=8)
def new_releases_settings() -> list[SettingsField]:
    """Settings for the New Releases scanner and display behaviour."""
    return [
        HeadingField(
            key="new_releases_scanner_heading",
            title="Scanner",
            description="Controls how often Shelfmark checks for new books by authors in your Calibre library.",
        ),
        CheckboxField(
            key="NEW_RELEASES_ENABLED",
            label="Enable New Releases scanner",
            description=(
                "When enabled, Shelfmark periodically checks Hardcover and OpenLibrary "
                "for new works by authors you own at least one book from."
            ),
            default=True,
        ),
        NumberField(
            key="NEW_RELEASES_SCAN_INTERVAL_HOURS",
            label="Scan frequency (hours)",
            description="How often the scanner runs. Changes take effect at the start of the next sleep cycle.",
            default=24,
            min_value=1,
            step=1,
        ),
        NumberField(
            key="NEW_RELEASES_MIN_OWNED_BOOKS",
            label="Minimum owned books to auto-track an author",
            description=(
                "Authors with fewer books in your Calibre library than this threshold "
                "are excluded from scanning."
            ),
            default=1,
            min_value=1,
            step=1,
        ),
        HeadingField(
            key="new_releases_filtering_heading",
            title="Filtering",
            description="Controls which candidates are surfaced in the New Releases page.",
        ),
        NumberField(
            key="NEW_RELEASES_MIN_CONFIDENCE",
            label="Minimum confidence threshold",
            description=(
                "Candidates with a confidence score below this value are discarded. "
                "The default (45) corresponds to the 'possible' confidence band floor."
            ),
            default=45,
            min_value=0,
            max_value=100,
            step=1,
        ),
        NumberField(
            key="NEW_RELEASES_RECENT_WINDOW_DAYS",
            label="Recent release window (days)",
            description=(
                "How far back to look for recently published books. "
                "Candidates with a release date older than this are not shown."
            ),
            default=180,
            min_value=1,
            step=1,
        ),
        NumberField(
            key="NEW_RELEASES_UPCOMING_WINDOW_DAYS",
            label="Upcoming release window (days)",
            description=(
                "How far ahead to look for upcoming books. "
                "Candidates with a release date further out than this are not shown."
            ),
            default=120,
            min_value=1,
            step=1,
        ),
        HeadingField(
            key="new_releases_ui_heading",
            title="Display",
            description="Controls how New Releases integrates with the Shelfmark UI.",
        ),
        CheckboxField(
            key="NEW_RELEASES_SHOW_HOMEPAGE_BUTTON",
            label="Show New Releases button on homepage",
            description=(
                "When enabled, a shortcut button linking to the New Releases page "
                "is shown on the homepage when the scanner is active."
            ),
            default=True,
            show_when={"field": "NEW_RELEASES_ENABLED", "value": True},
        ),
    ]
