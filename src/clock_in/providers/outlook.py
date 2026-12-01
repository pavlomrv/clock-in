"""Microsoft Outlook provider skeleton via Microsoft Graph API.

Also detects GitHub @mention emails forwarded to Outlook so GitHub mentions
can be surfaced even without direct GitHub API access.
"""

import re
from datetime import UTC, datetime
from typing import Any

from clock_in.config import OutlookConfig
from clock_in.http import HttpError, HttpTransport
from clock_in.models import SourceName, StatusItem, UpdateCategory
from clock_in.providers.base import (
    ConfigurationError,
    ProviderError,
    parse_api_timestamp,
    truncate_text,
)

_GITHUB_URL_RE = re.compile(r"https://[^\s)>\"]+/[^\s)>\"]+/(?:issues|pull)/\d+")


class OutlookProvider:
    """Fetches Outlook updates and optional GitHub mention emails via Microsoft Graph.

    Recommended on macOS / cross-platform setups using a Microsoft Graph `Mail.Read`
    access token (e.g. via MSAL device-code flow or `az account get-access-token`).

    TODO: If your organization restricts Graph API OAuth tokens, Classic Outlook for
    Mac supports AppleScript (`osascript`), whereas New Outlook for Mac requires
    Microsoft Graph or IMAP (if enabled by your IT policy).
    """

    name = SourceName.OUTLOOK.value

    def __init__(
        self,
        config: OutlookConfig,
        transport: HttpTransport,
        *,
        github_username: str = "",
    ) -> None:
        self._config = config
        self._transport = transport
        self._github_username = github_username.strip().lstrip("@").lower()

    def is_enabled(self) -> bool:
        return self._config.enabled

    def is_configured(self) -> bool:
        return bool(self._config.graph_base_url and self._config.token)

    def configuration_hint(self) -> str:
        return f"Missing Outlook Graph token: set {self._config.token_env}"

    def fetch_updates(self, since: datetime) -> list[StatusItem]:
        if not self.is_configured():
            raise ConfigurationError(self.configuration_hint())

        since_utc = since.astimezone(UTC)
        iso_since = since_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            payload = self._transport.request_json(
                "GET",
                f"{self._config.graph_base_url}/me/messages",
                headers={"Authorization": f"Bearer {self._config.token or ''}"},
                params={
                    "$filter": f"receivedDateTime ge {iso_since}",
                    "$orderby": "receivedDateTime desc",
                    "$top": self._config.max_messages,
                    "$select": (
                        "id,subject,bodyPreview,from,receivedDateTime,"
                        "webLink,importance,isRead,internetMessageHeaders"
                    ),
                },
            )
        except HttpError as exc:
            raise ProviderError(str(exc)) from exc

        if not isinstance(payload, dict):
            return []
        messages = payload.get("value", [])
        if not isinstance(messages, list):
            return []

        items: list[StatusItem] = []
        for msg in messages:
            received_at = parse_api_timestamp(msg.get("receivedDateTime"))
            if received_at < since_utc:
                continue

            sender_name, sender_email = _extract_sender(msg)
            subject = str(msg.get("subject") or "(No subject)")
            preview = truncate_text(msg.get("bodyPreview"))
            web_link = msg.get("webLink")
            msg_id = str(msg.get("id") or int(received_at.timestamp()))

            if self._config.parse_github_mentions and self._is_github_sender(sender_email):
                if self._looks_like_github_mention(msg, preview):
                    gh_url = _extract_github_url(preview)
                    items.append(
                        StatusItem(
                            category=UpdateCategory.GITHUB_MENTION,
                            source=SourceName.OUTLOOK,
                            title=truncate_text(subject, 100),
                            summary=preview or "GitHub mention via Outlook email",
                            author=sender_name or sender_email,
                            timestamp=received_at,
                            url=gh_url or web_link,
                            external_id=gh_url or f"outlook-msg-{msg_id}",
                            metadata={"via": "outlook"},
                        )
                    )
                continue

            if self._config.check_email_updates and _is_notable_outlook_email(msg):
                importance = str(msg.get("importance") or "normal").lower()
                tag = "[High] " if importance == "high" else ""
                items.append(
                    StatusItem(
                        category=UpdateCategory.OUTLOOK_UPDATE,
                        source=SourceName.OUTLOOK,
                        title=f"{tag}{truncate_text(subject, 100)}",
                        summary=preview or "(No preview)",
                        author=sender_name or sender_email or "Outlook",
                        timestamp=received_at,
                        url=web_link,
                        external_id=f"outlook-msg-{msg_id}",
                        metadata={"importance": importance},
                    )
                )
        return items

    def _is_github_sender(self, sender_email: str) -> bool:
        if "@" not in sender_email:
            return False
        domain = sender_email.rsplit("@", 1)[1].lower()
        return any(
            domain == allowed or domain.endswith(f".{allowed}")
            for allowed in self._config.github_sender_domains
        )

    def _looks_like_github_mention(self, msg: dict[str, Any], preview: str) -> bool:
        headers = msg.get("internetMessageHeaders") or []
        for header in headers:
            if str(header.get("name") or "").lower() == "x-github-reason":
                reason = str(header.get("value") or "").lower()
                return reason in {"mention", "team_mention"}

        lowered = preview.lower()
        if "mentioned you" in lowered:
            return True
        return bool(self._github_username and f"@{self._github_username}" in lowered)


def _extract_sender(msg: dict[str, Any]) -> tuple[str, str]:
    sender = (msg.get("from") or {}).get("emailAddress") or {}
    name = str(sender.get("name") or "").strip()
    address = str(sender.get("address") or "").strip()
    return name, address


def _extract_github_url(text: str) -> str | None:
    match = _GITHUB_URL_RE.search(text)
    return match.group(0) if match else None


def _is_notable_outlook_email(msg: dict[str, Any]) -> bool:
    """Keep Outlook output focused on unread, high-importance, or @mention emails."""
    is_unread = not bool(msg.get("isRead", False))
    importance = str(msg.get("importance") or "normal").lower() == "high"
    preview = str(msg.get("bodyPreview") or "")
    return is_unread or importance or ("@" in preview)
