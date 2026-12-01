"""GitHub REST API provider skeleton for @mentions."""

import urllib.parse
from datetime import UTC, datetime
from typing import Any

from clock_in.config import GitHubConfig
from clock_in.http import HttpError, HttpTransport
from clock_in.models import SourceName, StatusItem, UpdateCategory
from clock_in.providers.base import (
    ConfigurationError,
    ProviderError,
    parse_api_timestamp,
    truncate_text,
)


class GitHubProvider:
    """Fetches GitHub @mentions via the `/notifications` REST endpoint."""

    name = SourceName.GITHUB.value

    def __init__(self, config: GitHubConfig, transport: HttpTransport) -> None:
        self._config = config
        self._transport = transport

    def is_enabled(self) -> bool:
        return self._config.enabled

    def is_configured(self) -> bool:
        return bool(self._config.base_url and self._config.token)

    def configuration_hint(self) -> str:
        return f"Missing GitHub token: set {self._config.token_env}"

    def fetch_updates(self, since: datetime) -> list[StatusItem]:
        if not self.is_configured():
            raise ConfigurationError(self.configuration_hint())

        since_utc = since.astimezone(UTC)
        reasons = {"mention"}
        if self._config.include_team_mentions:
            reasons.add("team_mention")

        try:
            payload = self._transport.request_json(
                "GET",
                f"{self._config.base_url}/notifications",
                headers={
                    "Authorization": f"Bearer {self._config.token or ''}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
                params={
                    "all": "true",
                    "since": since_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                },
            )
        except HttpError as exc:
            raise ProviderError(str(exc)) from exc

        if not isinstance(payload, list):
            return []

        items: list[StatusItem] = []
        for notif in payload:
            reason = str(notif.get("reason") or "")
            if reason not in reasons:
                continue
            updated_at = parse_api_timestamp(notif.get("updated_at"))
            if updated_at < since_utc:
                continue

            repo = str((notif.get("repository") or {}).get("full_name") or "github")
            subject = notif.get("subject") or {}
            subject_title = str(subject.get("title") or "(Notification)")
            subject_type = str(subject.get("type") or "Thread")
            html_url = _api_url_to_html_url(subject.get("url"))

            # TODO: Optionally GET `subject["latest_comment_url"]` for exact comment snippet.
            summary = f"{subject_type} ({reason.replace('_', ' ')})"
            if notif.get("unread"):
                summary += " [unread]"

            items.append(
                StatusItem(
                    category=UpdateCategory.GITHUB_MENTION,
                    source=SourceName.GITHUB,
                    title=f"[{repo}] {truncate_text(subject_title, 100)}",
                    summary=summary,
                    author=repo,
                    timestamp=updated_at,
                    url=html_url,
                    external_id=html_url or f"github-notif-{notif.get('id')}",
                    metadata={"reason": reason, "repository": repo},
                )
            )
        return items


def _api_url_to_html_url(api_url: Any) -> str | None:
    """Translate GitHub REST subject URLs into clickable web URLs."""
    if not isinstance(api_url, str) or not api_url:
        return None
    parsed = urllib.parse.urlsplit(api_url)
    host = "github.com" if parsed.netloc == "api.github.com" else parsed.netloc
    path = parsed.path
    if path.startswith("/api/v3/"):
        path = path[len("/api/v3") :]
    if path.startswith("/repos/"):
        path = path[len("/repos") :]
    path = path.replace("/pulls/", "/pull/")
    return f"https://{host}{path}"
