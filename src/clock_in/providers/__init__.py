"""Status update providers and factory helpers."""

from clock_in.config import AppConfig
from clock_in.http import HttpTransport, UrllibJsonClient
from clock_in.providers.base import ConfigurationError, ProviderError, StatusProvider
from clock_in.providers.github import GitHubProvider
from clock_in.providers.jira import JiraProvider
from clock_in.providers.outlook import OutlookProvider
from clock_in.providers.webex import WebexProvider

__all__ = [
    "ConfigurationError",
    "GitHubProvider",
    "JiraProvider",
    "OutlookProvider",
    "ProviderError",
    "StatusProvider",
    "WebexProvider",
    "build_providers",
]


def build_providers(
    config: AppConfig,
    *,
    transport: HttpTransport | None = None,
) -> list[StatusProvider]:
    """Instantiate all supported providers in canonical reporting order."""
    client = transport or UrllibJsonClient(timeout_seconds=config.general.timeout_seconds)
    ignore_self = config.general.ignore_self
    return [
        JiraProvider(config.jira, client, ignore_self=ignore_self),
        WebexProvider(config.webex, client, ignore_self=ignore_self),
        GitHubProvider(config.github, client),
        OutlookProvider(
            config.outlook,
            client,
            github_username=config.github.username,
        ),
    ]
