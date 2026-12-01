"""Domain models for workday status updates and morning reports."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any


class SourceName(StrEnum):
    """Supported upstream integration providers."""

    JIRA = "jira"
    GITHUB = "github"
    WEBEX = "webex"
    OUTLOOK = "outlook"


class UpdateCategory(StrEnum):
    """Report categories matching the morning briefing sections."""

    JIRA_MENTION = "jira_mention"
    GITHUB_MENTION = "github_mention"
    WEBEX_MENTION = "webex_mention"
    WEBEX_DM = "webex_dm"
    JIRA_ASSIGNED_COMMENT = "jira_assigned_comment"
    JIRA_NEW_ASSIGNED_TICKET = "jira_new_assigned_ticket"
    OUTLOOK_UPDATE = "outlook_update"


CATEGORY_DISPLAY_ORDER: tuple[UpdateCategory, ...] = (
    UpdateCategory.JIRA_MENTION,
    UpdateCategory.GITHUB_MENTION,
    UpdateCategory.WEBEX_MENTION,
    UpdateCategory.WEBEX_DM,
    UpdateCategory.JIRA_ASSIGNED_COMMENT,
    UpdateCategory.JIRA_NEW_ASSIGNED_TICKET,
    UpdateCategory.OUTLOOK_UPDATE,
)

CATEGORY_LABELS: dict[UpdateCategory, str] = {
    UpdateCategory.JIRA_MENTION: "Mentions in Jira",
    UpdateCategory.GITHUB_MENTION: "Mentions in GitHub",
    UpdateCategory.WEBEX_MENTION: "Mentions in Webex",
    UpdateCategory.WEBEX_DM: "New direct messages in Webex",
    UpdateCategory.JIRA_ASSIGNED_COMMENT: "New comments in Jira tickets assigned to me",
    UpdateCategory.JIRA_NEW_ASSIGNED_TICKET: "New Jira tickets assigned to me",
    UpdateCategory.OUTLOOK_UPDATE: "Outlook updates",
}


class ProviderStatus(StrEnum):
    """Execution outcome for a single status provider."""

    OK = "ok"
    SKIPPED = "skipped"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class StatusItem:
    """A single normalized update returned by a provider."""

    category: UpdateCategory
    source: SourceName
    title: str
    summary: str
    author: str
    timestamp: datetime
    url: str | None = None
    external_id: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the status item into JSON-safe primitives."""
        return {
            "category": self.category.value,
            "category_label": CATEGORY_LABELS[self.category],
            "source": self.source.value,
            "title": self.title,
            "summary": self.summary,
            "author": self.author,
            "timestamp": self.timestamp.isoformat(),
            "url": self.url,
            "external_id": self.external_id,
            "metadata": dict(self.metadata),
        }


@dataclass(slots=True)
class ProviderResult:
    """Result returned after querying one provider."""

    provider: str
    status: ProviderStatus
    items: list[StatusItem] = field(default_factory=list)
    message: str | None = None
    elapsed_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Serialize provider execution metadata into JSON-safe primitives."""
        return {
            "provider": self.provider,
            "status": self.status.value,
            "count": len(self.items),
            "message": self.message,
            "elapsed_ms": self.elapsed_ms,
        }


@dataclass(slots=True)
class DailyReport:
    """Aggregated morning briefing produced across all queried providers."""

    generated_at: datetime
    since: datetime
    since_reason: str
    demo_mode: bool
    results: list[ProviderResult]

    @property
    def items(self) -> list[StatusItem]:
        """Return all collected items across providers."""
        collected: list[StatusItem] = []
        for result in self.results:
            collected.extend(result.items)
        return collected

    @property
    def total_count(self) -> int:
        """Total number of reported items."""
        return sum(len(result.items) for result in self.results)

    @property
    def has_errors(self) -> bool:
        """True if at least one provider failed during execution."""
        return any(result.status == ProviderStatus.ERROR for result in self.results)

    def items_by_category(self) -> dict[UpdateCategory, list[StatusItem]]:
        """Group items in display order, sorted newest-first within each category."""
        grouped: dict[UpdateCategory, list[StatusItem]] = {
            category: [] for category in CATEGORY_DISPLAY_ORDER
        }
        for item in self.items:
            grouped[item.category].append(item)
        for category_items in grouped.values():
            category_items.sort(key=lambda item: item.timestamp, reverse=True)
        return grouped

    def to_dict(self) -> dict[str, Any]:
        """Serialize the full report to a JSON-compatible dictionary."""
        grouped = self.items_by_category()
        return {
            "generated_at": self.generated_at.isoformat(),
            "since": self.since.isoformat(),
            "since_reason": self.since_reason,
            "demo_mode": self.demo_mode,
            "total_count": self.total_count,
            "has_errors": self.has_errors,
            "providers": [result.to_dict() for result in self.results],
            "sections": {
                category.value: {
                    "label": CATEGORY_LABELS[category],
                    "items": [item.to_dict() for item in items],
                }
                for category, items in grouped.items()
            },
        }
