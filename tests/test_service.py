import unittest
from datetime import UTC, datetime

from clock_in.config import AppConfig
from clock_in.models import ProviderStatus, SourceName, StatusItem, UpdateCategory
from clock_in.providers.base import ProviderError
from clock_in.service import ClockInService


class _StubProvider:
    def __init__(
        self,
        name: str,
        *,
        enabled: bool = True,
        configured: bool = True,
        items: list[StatusItem] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.name = name
        self._enabled = enabled
        self._configured = configured
        self._items = items or []
        self._error = error

    def is_enabled(self) -> bool:
        return self._enabled

    def is_configured(self) -> bool:
        return self._configured

    def configuration_hint(self) -> str:
        return f"missing config for {self.name}"

    def fetch_updates(self, _since: datetime) -> list[StatusItem]:
        if self._error:
            raise self._error
        return list(self._items)


class ServiceTests(unittest.TestCase):
    def test_collect_report_deduplicates_github_mentions_and_isolates_errors(self) -> None:
        now = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
        shared_url = "https://github.com/acme/repo/pull/42"

        outlook_gh = StatusItem(
            category=UpdateCategory.GITHUB_MENTION,
            source=SourceName.OUTLOOK,
            title="Re: PR #42",
            summary="Outlook copy",
            author="GitHub",
            timestamp=now,
            url=shared_url,
            external_id=shared_url,
            metadata={"via": "outlook"},
        )
        direct_gh = StatusItem(
            category=UpdateCategory.GITHUB_MENTION,
            source=SourceName.GITHUB,
            title="[acme/repo] PR #42",
            summary="Direct GitHub copy",
            author="acme/repo",
            timestamp=now,
            url=shared_url,
            external_id=shared_url,
        )

        providers = [
            _StubProvider("outlook", items=[outlook_gh]),
            _StubProvider("github", items=[direct_gh]),
            _StubProvider("jira", error=ProviderError("Jira timeout")),
            _StubProvider("webex", configured=False),
        ]

        service = ClockInService(AppConfig(), providers=providers)
        report = service.collect_report(since=now, since_reason="test", now=now)

        self.assertTrue(report.has_errors)
        self.assertEqual(report.total_count, 1)
        self.assertEqual(report.items[0].source, SourceName.GITHUB)

        statuses = {r.provider: r.status for r in report.results}
        self.assertEqual(statuses["github"], ProviderStatus.OK)
        self.assertEqual(statuses["outlook"], ProviderStatus.OK)
        self.assertEqual(statuses["jira"], ProviderStatus.ERROR)
        self.assertEqual(statuses["webex"], ProviderStatus.SKIPPED)


if __name__ == "__main__":
    unittest.main()
