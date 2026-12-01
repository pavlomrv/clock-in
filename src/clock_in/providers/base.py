"""Shared provider protocol, exceptions, and normalization helpers."""

from datetime import UTC, datetime
from typing import Protocol

from clock_in.models import StatusItem


class ConfigurationError(Exception):
    """Raised when an enabled provider is missing required configuration."""


class ProviderError(Exception):
    """Raised when querying an upstream provider fails."""


class StatusProvider(Protocol):
    """Interface implemented by all status update providers."""

    name: str

    def is_enabled(self) -> bool:
        """Return True if this provider is enabled in config."""

    def is_configured(self) -> bool:
        """Return True if required credentials and endpoint settings are present."""

    def configuration_hint(self) -> str:
        """Return an actionable hint explaining missing settings/env vars."""

    def fetch_updates(self, since: datetime) -> list[StatusItem]:
        """Fetch normalized status updates created or updated since `since`."""


def parse_api_timestamp(value: str | None) -> datetime:
    """Parse common API timestamps (ISO-8601 with Z or +0000 offsets) into UTC."""
    if not value:
        return datetime.now(UTC)
    cleaned = value.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    elif len(cleaned) >= 5 and cleaned[-5] in {"+", "-"} and cleaned[-4:].isdigit():
        # Handle offsets without colon such as Jira's `+0000`.
        cleaned = f"{cleaned[:-2]}:{cleaned[-2:]}"
    parsed = datetime.fromisoformat(cleaned)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def truncate_text(text: str | None, max_len: int = 140) -> str:
    """Collapse internal whitespace and truncate long excerpts cleanly."""
    if not text:
        return ""
    collapsed = " ".join(text.split())
    if len(collapsed) <= max_len:
        return collapsed
    return collapsed[: max_len - 3].rstrip() + "..."
