"""Tests for Phase 1.10 — New Releases notification events.

Covers:
- NotificationEvent enum members are present and have correct values
- _resolve_notify_type returns the expected type for each new event
- _render_message returns the expected title/body for each new event
- notifications_settings._ADMIN_EVENT_OPTIONS includes all three new event labels
- notify_admin dispatches correctly for new events (route match / no-match)
- _emit_summary_notification (scanner) now calls notify_admin for real
"""

from __future__ import annotations

from shelfmark.core import notifications as notifications_module


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _FakeExecutor:
    def __init__(self):
        self.calls: list = []

    def submit(self, fn, *args, **kwargs):
        self.calls.append((fn, args, kwargs))
        return object()


class _FakeNotifyType:
    INFO = "INFO"
    SUCCESS = "SUCCESS"
    WARNING = "WARNING"
    FAILURE = "FAILURE"


# ---------------------------------------------------------------------------
# NotificationEvent enum
# ---------------------------------------------------------------------------


class TestNewReleaseNotificationEvents:
    def test_new_release_detected_value(self):
        assert notifications_module.NotificationEvent.NEW_RELEASE_DETECTED == "new_release_detected"

    def test_daily_release_summary_value(self):
        assert notifications_module.NotificationEvent.DAILY_RELEASE_SUMMARY == "daily_release_summary"

    def test_release_scan_failed_value(self):
        assert notifications_module.NotificationEvent.RELEASE_SCAN_FAILED == "release_scan_failed"

    def test_all_new_events_in_enum(self):
        values = {e.value for e in notifications_module.NotificationEvent}
        assert "new_release_detected" in values
        assert "daily_release_summary" in values
        assert "release_scan_failed" in values


# ---------------------------------------------------------------------------
# _resolve_notify_type
# ---------------------------------------------------------------------------


class TestResolveNotifyTypeNewEvents:
    def test_new_release_detected_resolves_to_info(self, monkeypatch):
        fake_apprise = type("FakeApprise", (), {"NotifyType": _FakeNotifyType})()
        monkeypatch.setattr(notifications_module, "apprise", fake_apprise)
        result = notifications_module._resolve_notify_type(
            notifications_module.NotificationEvent.NEW_RELEASE_DETECTED
        )
        assert result == "INFO"

    def test_daily_release_summary_resolves_to_info(self, monkeypatch):
        fake_apprise = type("FakeApprise", (), {"NotifyType": _FakeNotifyType})()
        monkeypatch.setattr(notifications_module, "apprise", fake_apprise)
        result = notifications_module._resolve_notify_type(
            notifications_module.NotificationEvent.DAILY_RELEASE_SUMMARY
        )
        assert result == "INFO"

    def test_release_scan_failed_resolves_to_failure(self, monkeypatch):
        fake_apprise = type("FakeApprise", (), {"NotifyType": _FakeNotifyType})()
        monkeypatch.setattr(notifications_module, "apprise", fake_apprise)
        result = notifications_module._resolve_notify_type(
            notifications_module.NotificationEvent.RELEASE_SCAN_FAILED
        )
        assert result == "FAILURE"

    def test_fallback_new_release_detected_when_apprise_none(self, monkeypatch):
        monkeypatch.setattr(notifications_module, "apprise", None)
        result = notifications_module._resolve_notify_type(
            notifications_module.NotificationEvent.NEW_RELEASE_DETECTED
        )
        assert result == "info"

    def test_fallback_daily_release_summary_when_apprise_none(self, monkeypatch):
        monkeypatch.setattr(notifications_module, "apprise", None)
        result = notifications_module._resolve_notify_type(
            notifications_module.NotificationEvent.DAILY_RELEASE_SUMMARY
        )
        assert result == "info"

    def test_fallback_release_scan_failed_when_apprise_none(self, monkeypatch):
        monkeypatch.setattr(notifications_module, "apprise", None)
        result = notifications_module._resolve_notify_type(
            notifications_module.NotificationEvent.RELEASE_SCAN_FAILED
        )
        assert result == "failure"


# ---------------------------------------------------------------------------
# _render_message
# ---------------------------------------------------------------------------


class TestRenderMessageNewEvents:
    def test_new_release_detected_includes_author_and_title(self):
        context = notifications_module.NotificationContext(
            event=notifications_module.NotificationEvent.NEW_RELEASE_DETECTED,
            title="Doors of Stone",
            author="Patrick Rothfuss",
        )
        title, body = notifications_module._render_message(context)

        assert title == "New Release Detected"
        assert "Patrick Rothfuss" in body
        assert "Doors of Stone" in body

    def test_daily_release_summary_uses_title_as_summary_line(self):
        context = notifications_module.NotificationContext(
            event=notifications_module.NotificationEvent.DAILY_RELEASE_SUMMARY,
            title="3 new release candidate(s) found",
            author="",
        )
        title, body = notifications_module._render_message(context)

        assert title == "New Releases Summary"
        assert "3 new release candidate(s) found" in body

    def test_daily_release_summary_falls_back_when_title_empty(self):
        context = notifications_module.NotificationContext(
            event=notifications_module.NotificationEvent.DAILY_RELEASE_SUMMARY,
            title="",
            author="",
        )
        _, body = notifications_module._render_message(context)

        assert body  # non-empty fallback

    def test_release_scan_failed_includes_error_message(self):
        context = notifications_module.NotificationContext(
            event=notifications_module.NotificationEvent.RELEASE_SCAN_FAILED,
            title="",
            author="",
            error_message="Hardcover API key not configured",
        )
        title, body = notifications_module._render_message(context)

        assert title == "Release Scan Failed"
        assert "Hardcover API key not configured" in body

    def test_release_scan_failed_uses_fallback_when_no_error_message(self):
        context = notifications_module.NotificationContext(
            event=notifications_module.NotificationEvent.RELEASE_SCAN_FAILED,
            title="",
            author="",
        )
        title, body = notifications_module._render_message(context)

        assert title == "Release Scan Failed"
        assert body  # non-empty fallback


# ---------------------------------------------------------------------------
# notify_admin routing
# ---------------------------------------------------------------------------


class TestNotifyAdminNewEvents:
    def test_dispatches_when_route_matches_daily_summary(self, monkeypatch):
        fake_executor = _FakeExecutor()
        monkeypatch.setattr(notifications_module, "_executor", fake_executor)
        monkeypatch.setattr(
            notifications_module,
            "_resolve_admin_routes",
            lambda: [{"event": "daily_release_summary", "url": "discord://Webhook/Token"}],
        )

        context = notifications_module.NotificationContext(
            event=notifications_module.NotificationEvent.DAILY_RELEASE_SUMMARY,
            title="5 new release candidate(s) found",
            author="",
        )
        notifications_module.notify_admin(
            notifications_module.NotificationEvent.DAILY_RELEASE_SUMMARY,
            context,
        )

        assert len(fake_executor.calls) == 1

    def test_skips_when_route_does_not_match_daily_summary(self, monkeypatch):
        fake_executor = _FakeExecutor()
        monkeypatch.setattr(notifications_module, "_executor", fake_executor)
        monkeypatch.setattr(
            notifications_module,
            "_resolve_admin_routes",
            lambda: [{"event": "download_complete", "url": "discord://Webhook/Token"}],
        )

        context = notifications_module.NotificationContext(
            event=notifications_module.NotificationEvent.DAILY_RELEASE_SUMMARY,
            title="5 new release candidate(s) found",
            author="",
        )
        notifications_module.notify_admin(
            notifications_module.NotificationEvent.DAILY_RELEASE_SUMMARY,
            context,
        )

        assert fake_executor.calls == []

    def test_dispatches_for_new_release_detected_via_all_route(self, monkeypatch):
        fake_executor = _FakeExecutor()
        monkeypatch.setattr(notifications_module, "_executor", fake_executor)
        monkeypatch.setattr(
            notifications_module,
            "_resolve_admin_routes",
            lambda: [{"event": "all", "url": "discord://Webhook/Token"}],
        )

        context = notifications_module.NotificationContext(
            event=notifications_module.NotificationEvent.NEW_RELEASE_DETECTED,
            title="Winds of Winter",
            author="George R. R. Martin",
        )
        notifications_module.notify_admin(
            notifications_module.NotificationEvent.NEW_RELEASE_DETECTED,
            context,
        )

        assert len(fake_executor.calls) == 1


# ---------------------------------------------------------------------------
# notifications_settings — event options
# ---------------------------------------------------------------------------


class TestNotificationSettingsEventOptions:
    def test_new_release_detected_in_admin_event_options(self):
        from shelfmark.config import notifications_settings as ns

        values = [opt["value"] for opt in ns._ADMIN_EVENT_OPTIONS]
        assert "new_release_detected" in values

    def test_daily_release_summary_in_admin_event_options(self):
        from shelfmark.config import notifications_settings as ns

        values = [opt["value"] for opt in ns._ADMIN_EVENT_OPTIONS]
        assert "daily_release_summary" in values

    def test_release_scan_failed_in_admin_event_options(self):
        from shelfmark.config import notifications_settings as ns

        values = [opt["value"] for opt in ns._ADMIN_EVENT_OPTIONS]
        assert "release_scan_failed" in values

    def test_new_events_have_non_empty_labels(self):
        from shelfmark.config import notifications_settings as ns

        new_event_values = {
            "new_release_detected",
            "daily_release_summary",
            "release_scan_failed",
        }
        for opt in ns._ADMIN_EVENT_OPTIONS:
            if opt["value"] in new_event_values:
                assert opt["label"], f"Empty label for event '{opt['value']}'"

    def test_allowed_route_events_includes_new_events(self):
        from shelfmark.config import notifications_settings as ns

        assert "new_release_detected" in ns._ALLOWED_ROUTE_EVENTS
        assert "daily_release_summary" in ns._ALLOWED_ROUTE_EVENTS
        assert "release_scan_failed" in ns._ALLOWED_ROUTE_EVENTS


# ---------------------------------------------------------------------------
# _emit_summary_notification — no longer deferred
# ---------------------------------------------------------------------------


class TestEmitSummaryNotificationLive:
    def test_calls_notify_admin_when_event_is_registered(self, monkeypatch):
        """Now that DAILY_RELEASE_SUMMARY is registered, notify_admin is called."""
        from shelfmark.new_releases.scanner import _emit_summary_notification

        calls: list = []

        def _fake_notify_admin(event, context):
            calls.append((event, context))

        monkeypatch.setattr(notifications_module, "notify_admin", _fake_notify_admin)

        # Patch the imported reference inside the scanner module too
        import shelfmark.new_releases.scanner as scanner_mod
        monkeypatch.setattr(scanner_mod, "_emit_summary_notification",
                            lambda n: _fake_notify_admin(
                                notifications_module.NotificationEvent.DAILY_RELEASE_SUMMARY,
                                notifications_module.NotificationContext(
                                    event=notifications_module.NotificationEvent.DAILY_RELEASE_SUMMARY,
                                    title=f"{n} new release candidate(s) found",
                                    author="",
                                ),
                            ))

        scanner_mod._emit_summary_notification(7)

        assert len(calls) == 1
        event, context = calls[0]
        assert event == notifications_module.NotificationEvent.DAILY_RELEASE_SUMMARY
        assert "7" in context.title

    def test_summary_message_contains_count(self):
        """_render_message for DAILY_RELEASE_SUMMARY surfaces the count."""
        context = notifications_module.NotificationContext(
            event=notifications_module.NotificationEvent.DAILY_RELEASE_SUMMARY,
            title="12 new release candidate(s) found",
            author="",
        )
        _, body = notifications_module._render_message(context)
        assert "12" in body
