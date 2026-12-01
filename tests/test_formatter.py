import io
import json
import os
import unittest
from datetime import UTC, datetime
from unittest.mock import patch

from clock_in.formatter import format_report, supports_color
from clock_in.models import (
    DailyReport,
    ProviderResult,
    ProviderStatus,
    SourceName,
    StatusItem,
    UpdateCategory,
)


class FormatterTests(unittest.TestCase):
    def _sample_report(self) -> DailyReport:
        now = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
        item = StatusItem(
            category=UpdateCategory.WEBEX_DM,
            source=SourceName.WEBEX,
            title="DM: Priya",
            summary="Ready for standup?",
            author="priya@example.com",
            timestamp=datetime(2026, 12, 1, 8, 45, tzinfo=UTC),
            external_id="dm-1",
        )
        return DailyReport(
            generated_at=now,
            since=datetime(2026, 11, 30, 17, 0, tzinfo=UTC),
            since_reason="explicit (--since 16h)",
            demo_mode=False,
            results=[
                ProviderResult(
                    provider="webex",
                    status=ProviderStatus.OK,
                    items=[item],
                    elapsed_ms=42,
                )
            ],
        )

    def test_text_format_contains_all_core_sections_without_ansi(self) -> None:
        output = format_report(self._sample_report(), output_format="text", use_color=False)
        self.assertNotIn("\033[", output)
        self.assertIn("Mentions in Jira (0)", output)
        self.assertIn("Mentions in GitHub (0)", output)
        self.assertIn("Mentions in Webex (0)", output)
        self.assertIn("New direct messages in Webex (1)", output)
        self.assertIn("New comments in Jira tickets assigned to me (0)", output)
        self.assertIn("New Jira tickets assigned to me (0)", output)
        self.assertIn("Ready for standup?", output)

    def test_markdown_and_json_formats(self) -> None:
        report = self._sample_report()
        md = format_report(report, output_format="markdown")
        self.assertIn("# clock-in Morning Briefing", md)
        self.assertIn("## New direct messages in Webex (1)", md)

        raw_json = format_report(report, output_format="json")
        parsed = json.loads(raw_json)
        self.assertEqual(parsed["total_count"], 1)
        self.assertEqual(len(parsed["sections"]["webex_dm"]["items"]), 1)

    def test_supports_color_respects_no_color_env(self) -> None:
        fake_tty = io.StringIO()
        fake_tty.isatty = lambda: True  # type: ignore[method-assign]
        with patch.dict(os.environ, {"NO_COLOR": "1"}, clear=False):
            self.assertFalse(supports_color(fake_tty))


if __name__ == "__main__":
    unittest.main()
