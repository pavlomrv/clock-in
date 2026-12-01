"""Jira REST API provider skeleton (mentions, assigned ticket comments, new assignments)."""

import base64
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from clock_in.config import JiraConfig
from clock_in.http import HttpError, HttpTransport
from clock_in.models import SourceName, StatusItem, UpdateCategory
from clock_in.providers.base import (
    ConfigurationError,
    ProviderError,
    parse_api_timestamp,
    truncate_text,
)


class JiraProvider:
    """Fetches mentions, new comments on assigned tickets, and newly assigned Jira tickets.

    Supports both Jira Cloud (`/rest/api/3` with Basic email + API token) and
    Jira Server / Data Center (`/rest/api/2` with Bearer Personal Access Token).
    """

    name = SourceName.JIRA.value

    def __init__(
        self,
        config: JiraConfig,
        transport: HttpTransport,
        *,
        ignore_self: bool = True,
    ) -> None:
        self._config = config
        self._transport = transport
        self._ignore_self = ignore_self

    def is_enabled(self) -> bool:
        return self._config.enabled

    def is_configured(self) -> bool:
        if not self._config.base_url or not self._config.api_token:
            return False
        return not (self._config.deployment == "cloud" and not self._config.email)

    def configuration_hint(self) -> str:
        missing: list[str] = []
        if not self._config.base_url:
            missing.append("CLOCK_IN_JIRA_URL / jira.base_url")
        if self._config.deployment == "cloud" and not self._config.email:
            missing.append("CLOCK_IN_JIRA_EMAIL / jira.email")
        if not self._config.api_token:
            missing.append(self._config.api_token_env)
        return "Missing Jira settings: " + ", ".join(missing)

    def fetch_updates(self, since: datetime) -> list[StatusItem]:
        if not self.is_configured():
            raise ConfigurationError(self.configuration_hint())

        since_utc = since.astimezone(UTC)
        try:
            myself = self._get_myself()
            items: list[StatusItem] = []

            if self._config.check_new_assigned or self._config.check_assigned_comments:
                assigned_issues = self._search_assigned_issues(since_utc)
                if self._config.check_new_assigned:
                    items.extend(self._extract_newly_assigned(assigned_issues, since_utc, myself))
                if self._config.check_assigned_comments:
                    items.extend(
                        self._extract_assigned_comments(assigned_issues, since_utc, myself)
                    )

            if self._config.check_mentions:
                items.extend(self._fetch_mentions(since_utc, myself))

            return items
        except HttpError as exc:
            raise ProviderError(str(exc)) from exc

    @property
    def _api_prefix(self) -> str:
        version = "3" if self._config.deployment == "cloud" else "2"
        return f"{self._config.base_url}/rest/api/{version}"

    def _headers(self) -> dict[str, str]:
        token = self._config.api_token or ""
        if self._config.deployment == "cloud":
            raw = f"{self._config.email}:{token}".encode()
            encoded = base64.b64encode(raw).decode("ascii")
            return {"Authorization": f"Basic {encoded}"}
        return {"Authorization": f"Bearer {token}"}

    def _get_myself(self) -> dict[str, Any]:
        data = self._transport.request_json(
            "GET",
            f"{self._api_prefix}/myself",
            headers=self._headers(),
        )
        return data if isinstance(data, dict) else {}

    def _build_jql(self, base_clause: str) -> str:
        if self._config.jql_extra:
            return f"({base_clause}) AND ({self._config.jql_extra}) ORDER BY updated DESC"
        return f"{base_clause} ORDER BY updated DESC"

    def _search_issues(
        self,
        jql: str,
        *,
        fields: list[str],
        expand: str | None = None,
    ) -> list[dict[str, Any]]:
        # Jira Cloud migrated search to `/rest/api/3/search/jql`;
        # Server/DC uses `/rest/api/2/search`.
        # TODO: Adjust if your Jira Cloud instance or proxy requires `/rest/api/3/search`.
        if self._config.deployment == "cloud":
            url = f"{self._api_prefix}/search/jql"
        else:
            url = f"{self._api_prefix}/search"

        params: dict[str, Any] = {
            "jql": jql,
            "maxResults": self._config.max_results,
            "fields": ",".join(fields),
        }
        if expand:
            params["expand"] = expand

        payload = self._transport.request_json("GET", url, headers=self._headers(), params=params)
        if not isinstance(payload, dict):
            return []
        issues = payload.get("issues", [])
        return issues if isinstance(issues, list) else []

    def _search_assigned_issues(self, since: datetime) -> list[dict[str, Any]]:
        jql_since = since.strftime("%Y-%m-%d %H:%M")
        jql = self._build_jql(f'assignee = currentUser() AND updated >= "{jql_since}"')
        return self._search_issues(
            jql,
            fields=["summary", "created", "updated", "creator", "reporter", "priority", "comment"],
            expand="changelog",
        )

    def _extract_newly_assigned(
        self,
        issues: list[dict[str, Any]],
        since: datetime,
        myself: Mapping[str, Any],
    ) -> list[StatusItem]:
        items: list[StatusItem] = []
        for issue in issues:
            key = str(issue.get("key", ""))
            fields = issue.get("fields") or {}
            created_at = parse_api_timestamp(fields.get("created"))
            assigned_at: datetime | None = None
            assigned_by: str | None = None

            if created_at >= since:
                assigned_at = created_at
                assigned_by = _author_name(fields.get("reporter") or fields.get("creator"))
            else:
                assigned_at, assigned_by = _find_recent_assignment(issue, since, myself)

            if assigned_at is None:
                continue

            summary = str(fields.get("summary") or "(No summary)")
            priority = str((fields.get("priority") or {}).get("name") or "")
            detail = f"Priority: {priority}" if priority else "Assigned to you"
            items.append(
                StatusItem(
                    category=UpdateCategory.JIRA_NEW_ASSIGNED_TICKET,
                    source=SourceName.JIRA,
                    title=f"[{key}] {summary}",
                    summary=detail,
                    author=assigned_by or "Jira",
                    timestamp=assigned_at,
                    url=self._issue_url(key),
                    external_id=f"jira-assigned-{key}-{int(assigned_at.timestamp())}",
                    metadata={"issue_key": key},
                )
            )
        return items

    def _extract_assigned_comments(
        self,
        issues: list[dict[str, Any]],
        since: datetime,
        myself: Mapping[str, Any],
    ) -> list[StatusItem]:
        items: list[StatusItem] = []
        for issue in issues:
            key = str(issue.get("key", ""))
            fields = issue.get("fields") or {}
            summary = str(fields.get("summary") or "(No summary)")
            comments = self._get_issue_comments(key, fields)
            for comment in comments:
                created_at = parse_api_timestamp(comment.get("created"))
                if created_at < since:
                    continue
                author = comment.get("author") or {}
                if self._ignore_self and _is_same_user(author, myself):
                    continue
                body_text = _extract_text(comment.get("body"))
                comment_id = str(comment.get("id") or int(created_at.timestamp()))
                items.append(
                    StatusItem(
                        category=UpdateCategory.JIRA_ASSIGNED_COMMENT,
                        source=SourceName.JIRA,
                        title=f"[{key}] {summary}",
                        summary=truncate_text(body_text) or "(Empty comment)",
                        author=_author_name(author),
                        timestamp=created_at,
                        url=self._comment_url(key, comment_id),
                        external_id=f"jira-comment-{key}-{comment_id}",
                        metadata={"issue_key": key, "comment_id": comment_id},
                    )
                )
        return items

    def _fetch_mentions(self, since: datetime, myself: Mapping[str, Any]) -> list[StatusItem]:
        jql_since = since.strftime("%Y-%m-%d %H:%M")
        jql = self._build_jql(f'comment ~ currentUser() AND updated >= "{jql_since}"')
        issues = self._search_issues(jql, fields=["summary", "updated", "comment"])

        items: list[StatusItem] = []
        for issue in issues:
            key = str(issue.get("key", ""))
            fields = issue.get("fields") or {}
            summary = str(fields.get("summary") or "(No summary)")
            comments = self._get_issue_comments(key, fields)
            for comment in comments:
                created_at = parse_api_timestamp(comment.get("created"))
                if created_at < since:
                    continue
                author = comment.get("author") or {}
                if self._ignore_self and _is_same_user(author, myself):
                    continue
                raw_body = comment.get("body")
                if not _body_mentions_user(raw_body, myself):
                    continue
                comment_id = str(comment.get("id") or int(created_at.timestamp()))
                items.append(
                    StatusItem(
                        category=UpdateCategory.JIRA_MENTION,
                        source=SourceName.JIRA,
                        title=f"[{key}] {summary}",
                        summary=truncate_text(_extract_text(raw_body)) or "(Mentioned in comment)",
                        author=_author_name(author),
                        timestamp=created_at,
                        url=self._comment_url(key, comment_id),
                        external_id=f"jira-mention-{key}-{comment_id}",
                        metadata={"issue_key": key, "comment_id": comment_id},
                    )
                )
        return items

    def _get_issue_comments(
        self, issue_key: str, fields: Mapping[str, Any]
    ) -> list[dict[str, Any]]:
        comment_block = fields.get("comment")
        if isinstance(comment_block, dict):
            embedded = comment_block.get("comments", [])
            total = int(comment_block.get("total", len(embedded)))
            if isinstance(embedded, list) and len(embedded) >= total:
                return embedded

        payload = self._transport.request_json(
            "GET",
            f"{self._api_prefix}/issue/{issue_key}/comment",
            headers=self._headers(),
            params={"orderBy": "-created", "maxResults": 50},
        )
        if not isinstance(payload, dict):
            return []
        comments = payload.get("comments", [])
        return comments if isinstance(comments, list) else []

    def _issue_url(self, issue_key: str) -> str:
        return f"{self._config.base_url}/browse/{issue_key}"

    def _comment_url(self, issue_key: str, comment_id: str) -> str:
        return f"{self._issue_url(issue_key)}?focusedCommentId={comment_id}"


def _author_name(user: Mapping[str, Any] | None) -> str:
    if not user:
        return "Unknown"
    return str(user.get("displayName") or user.get("name") or user.get("emailAddress") or "Unknown")


def _is_same_user(user: Mapping[str, Any], myself: Mapping[str, Any]) -> bool:
    for key in ("accountId", "name", "key", "emailAddress"):
        u_val = user.get(key)
        m_val = myself.get(key)
        if u_val and m_val and str(u_val).lower() == str(m_val).lower():
            return True
    return False


def _find_recent_assignment(
    issue: Mapping[str, Any],
    since: datetime,
    myself: Mapping[str, Any],
) -> tuple[datetime | None, str | None]:
    changelog = issue.get("changelog") or {}
    histories = changelog.get("histories") or []
    my_ids = {str(myself[k]).lower() for k in ("accountId", "name", "key") if myself.get(k)}
    latest_match: tuple[datetime, str] | None = None
    for history in histories:
        created_at = parse_api_timestamp(history.get("created"))
        if created_at < since:
            continue
        for entry in history.get("items") or []:
            if entry.get("field") != "assignee":
                continue
            target = str(entry.get("to") or "").lower()
            target_display = str(entry.get("toString") or "").lower()
            my_display = str(myself.get("displayName") or "").lower()
            if (
                (target and target in my_ids) or (my_display and target_display == my_display)
            ) and (latest_match is None or created_at > latest_match[0]):
                latest_match = (created_at, _author_name(history.get("author")))
    return latest_match if latest_match else (None, None)


def _extract_text(body: Any) -> str:
    """Flatten Jira Cloud ADF JSON or Jira Server plain-text comment bodies."""
    if body is None:
        return ""
    if isinstance(body, str):
        return body
    if isinstance(body, list):
        return " ".join(part for part in (_extract_text(item) for item in body) if part)
    if isinstance(body, dict):
        node_type = body.get("type")
        if node_type == "text":
            return str(body.get("text") or "")
        if node_type == "mention":
            attrs = body.get("attrs") or {}
            text = str(attrs.get("text") or "")
            return text if text.startswith("@") else f"@{text}" if text else ""
        if node_type == "hardBreak":
            return "\n"
        content = body.get("content")
        if isinstance(content, list):
            return " ".join(part for part in (_extract_text(child) for child in content) if part)
    return str(body)


def _body_mentions_user(body: Any, myself: Mapping[str, Any]) -> bool:
    """Check ADF mention nodes, Jira wiki `[~id]`, or `@Display Name`."""
    account_id = str(myself.get("accountId") or "").lower()
    username = str(myself.get("name") or "").lower()
    display_name = str(myself.get("displayName") or "").lower()

    if isinstance(body, dict) and _adf_has_mention_id(
        body, {v for v in (account_id, username) if v}
    ):
        return True

    plain = _extract_text(body).lower()
    if account_id and f"[~accountid:{account_id}]" in plain:
        return True
    if username and (f"[~{username}]" in plain or f"@{username}" in plain):
        return True
    return bool(display_name and f"@{display_name}" in plain)


def _adf_has_mention_id(node: Any, candidate_ids: set[str]) -> bool:
    if not candidate_ids:
        return False
    if isinstance(node, list):
        return any(_adf_has_mention_id(item, candidate_ids) for item in node)
    if isinstance(node, dict):
        if node.get("type") == "mention":
            mention_id = str((node.get("attrs") or {}).get("id") or "").lower()
            if mention_id in candidate_ids:
                return True
        return _adf_has_mention_id(node.get("content"), candidate_ids)
    return False
