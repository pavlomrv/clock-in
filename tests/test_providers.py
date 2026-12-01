import unittest
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from clock_in.config import GitHubConfig, JiraConfig, OutlookConfig, WebexConfig
from clock_in.models import SourceName, UpdateCategory
from clock_in.providers.base import ConfigurationError
from clock_in.providers.github import GitHubProvider
from clock_in.providers.jira import JiraProvider
from clock_in.providers.outlook import OutlookProvider
from clock_in.providers.webex import WebexProvider


class FakeTransport:
    """In-memory HTTP stub keyed by (METHOD, path_suffix) or URL substring."""

    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def request_json(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, Any] | None = None,
        body: Any | None = None,
    ) -> Any:
        param_dict = dict(params) if params else None
        self.calls.append((method, url, param_dict))
        return self._handler(method, url, headers or {}, param_dict)


class ProviderTests(unittest.TestCase):
    def test_jira_provider_extracts_mentions_comments_and_new_assignments(self) -> None:
        since = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)

        def handler(
            _method: str,
            url: str,
            _headers: Mapping[str, str],
            params: dict[str, Any] | None,
        ) -> Any:
            if url.endswith("/myself"):
                return {
                    "accountId": "me-123",
                    "displayName": "Alex Rivera",
                    "emailAddress": "alex@example.com",
                }
            if url.endswith("/search/jql"):
                jql = (params or {}).get("jql", "")
                if "assignee = currentUser()" in jql:
                    return {
                        "issues": [
                            {
                                "key": "CORE-10",
                                "fields": {
                                    "summary": "New assigned ticket",
                                    "created": "2026-12-01T04:00:00.000+0000",
                                    "priority": {"name": "High"},
                                    "reporter": {"displayName": "Morgan"},
                                    "comment": {"total": 0, "comments": []},
                                },
                                "changelog": {"histories": []},
                            },
                            {
                                "key": "CORE-11",
                                "fields": {
                                    "summary": "Reassigned with comments",
                                    "created": "2026-11-20T10:00:00.000+0000",
                                    "priority": {"name": "Medium"},
                                    "comment": {
                                        "total": 2,
                                        "comments": [
                                            {
                                                "id": "c-self",
                                                "created": "2026-12-01T05:00:00.000+0000",
                                                "author": {
                                                    "accountId": "me-123",
                                                    "displayName": "Alex Rivera",
                                                },
                                                "body": {
                                                    "type": "doc",
                                                    "content": [
                                                        {
                                                            "type": "paragraph",
                                                            "content": [
                                                                {
                                                                    "type": "text",
                                                                    "text": "Self note",
                                                                }
                                                            ],
                                                        }
                                                    ],
                                                },
                                            },
                                            {
                                                "id": "c-other",
                                                "created": "2026-12-01T06:30:00.000+0000",
                                                "author": {
                                                    "accountId": "u-999",
                                                    "displayName": "Sam Lee",
                                                },
                                                "body": {
                                                    "type": "doc",
                                                    "content": [
                                                        {
                                                            "type": "paragraph",
                                                            "content": [
                                                                {
                                                                    "type": "text",
                                                                    "text": "Please review logs.",
                                                                }
                                                            ],
                                                        }
                                                    ],
                                                },
                                            },
                                        ],
                                    },
                                },
                                "changelog": {
                                    "histories": [
                                        {
                                            "created": "2026-12-01T03:00:00.000+0000",
                                            "author": {"displayName": "Lead"},
                                            "items": [{"field": "assignee", "to": "me-123"}],
                                        }
                                    ]
                                },
                            },
                        ]
                    }
                if "comment ~ currentUser()" in jql:
                    return {
                        "issues": [
                            {
                                "key": "CORE-22",
                                "fields": {
                                    "summary": "Mentioned ticket",
                                    "comment": {
                                        "total": 1,
                                        "comments": [
                                            {
                                                "id": "c-mention",
                                                "created": "2026-12-01T07:15:00.000+0000",
                                                "author": {
                                                    "accountId": "u-555",
                                                    "displayName": "Taylor",
                                                },
                                                "body": {
                                                    "type": "doc",
                                                    "content": [
                                                        {
                                                            "type": "paragraph",
                                                            "content": [
                                                                {
                                                                    "type": "mention",
                                                                    "attrs": {
                                                                        "id": "me-123",
                                                                        "text": "@Alex Rivera",
                                                                    },
                                                                },
                                                                {
                                                                    "type": "text",
                                                                    "text": " thoughts?",
                                                                },
                                                            ],
                                                        }
                                                    ],
                                                },
                                            }
                                        ],
                                    },
                                },
                            }
                        ]
                    }
            return {}

        provider = JiraProvider(
            JiraConfig(
                base_url="https://org.atlassian.net",
                email="alex@example.com",
                api_token="secret",
            ),
            FakeTransport(handler),
            ignore_self=True,
        )
        items = provider.fetch_updates(since)
        categories = [item.category for item in items]

        self.assertEqual(categories.count(UpdateCategory.JIRA_NEW_ASSIGNED_TICKET), 2)
        self.assertEqual(categories.count(UpdateCategory.JIRA_ASSIGNED_COMMENT), 1)
        self.assertEqual(categories.count(UpdateCategory.JIRA_MENTION), 1)
        mention = next(i for i in items if i.category == UpdateCategory.JIRA_MENTION)
        self.assertIn("@Alex Rivera thoughts?", mention.summary)

    def test_webex_provider_extracts_mentions_and_dms_and_stops_on_old_rooms(self) -> None:
        since = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)

        def handler(
            _method: str,
            url: str,
            _headers: Mapping[str, str],
            params: dict[str, Any] | None,
        ) -> Any:
            if url.endswith("/people/me"):
                return {"id": "me-webex"}
            if url.endswith("/rooms"):
                return {
                    "items": [
                        {
                            "id": "room-group",
                            "type": "group",
                            "title": "Oncall Room",
                            "lastActivity": "2026-12-01T07:00:00Z",
                        },
                        {
                            "id": "room-dm",
                            "type": "direct",
                            "title": "Jordan",
                            "lastActivity": "2026-12-01T06:00:00Z",
                        },
                        {
                            "id": "room-old",
                            "type": "group",
                            "title": "Stale Room",
                            "lastActivity": "2026-11-30T10:00:00Z",
                        },
                    ]
                }
            if url.endswith("/messages"):
                room_id = (params or {}).get("roomId")
                if room_id == "room-group":
                    return {
                        "items": [
                            {
                                "id": "m1",
                                "personId": "other-1",
                                "personEmail": "sam@example.com",
                                "text": "Hey @Alex check deploy",
                                "created": "2026-12-01T07:00:00Z",
                            }
                        ]
                    }
                if room_id == "room-dm":
                    return {
                        "items": [
                            {
                                "id": "m-self",
                                "personId": "me-webex",
                                "personEmail": "alex@example.com",
                                "text": "My own message",
                                "created": "2026-12-01T06:10:00Z",
                            },
                            {
                                "id": "m2",
                                "personId": "other-2",
                                "personEmail": "jordan@example.com",
                                "text": "Can we sync?",
                                "created": "2026-12-01T06:00:00Z",
                            },
                        ]
                    }
                raise AssertionError(f"Should not query stale room {room_id}")
            return {}

        provider = WebexProvider(WebexConfig(token="webex-tok"), FakeTransport(handler))
        items = provider.fetch_updates(since)
        self.assertEqual(len(items), 2)
        self.assertEqual(
            {item.category for item in items},
            {UpdateCategory.WEBEX_MENTION, UpdateCategory.WEBEX_DM},
        )

    def test_github_provider_filters_mentions_and_formats_web_url(self) -> None:
        since = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)

        def handler(*_args: Any) -> Any:
            return [
                {
                    "id": "1",
                    "reason": "mention",
                    "unread": True,
                    "updated_at": "2026-12-01T06:00:00Z",
                    "repository": {"full_name": "acme/web"},
                    "subject": {
                        "title": "Fix bug",
                        "type": "PullRequest",
                        "url": "https://api.github.com/repos/acme/web/pulls/42",
                    },
                },
                {
                    "id": "2",
                    "reason": "subscribed",
                    "unread": True,
                    "updated_at": "2026-12-01T06:05:00Z",
                    "repository": {"full_name": "acme/web"},
                    "subject": {
                        "title": "Ignore subscribed noise",
                        "type": "Issue",
                        "url": "https://api.github.com/repos/acme/web/issues/9",
                    },
                },
            ]

        provider = GitHubProvider(GitHubConfig(token="gh-tok"), FakeTransport(handler))
        items = provider.fetch_updates(since)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].category, UpdateCategory.GITHUB_MENTION)
        self.assertEqual(items[0].url, "https://github.com/acme/web/pull/42")

    def test_outlook_provider_parses_github_mentions_and_notable_mail(self) -> None:
        since = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)

        def handler(*_args: Any) -> Any:
            return {
                "value": [
                    {
                        "id": "msg-gh",
                        "subject": "Re: [acme/web] Fix bug (#42)",
                        "bodyPreview": "@alex please take a look https://github.com/acme/web/pull/42",
                        "from": {
                            "emailAddress": {
                                "name": "GitHub",
                                "address": "notifications@github.com",
                            }
                        },
                        "receivedDateTime": "2026-12-01T06:10:00Z",
                        "webLink": "https://outlook.office.com/mail/1",
                        "importance": "normal",
                        "isRead": False,
                        "internetMessageHeaders": [{"name": "X-GitHub-Reason", "value": "mention"}],
                    },
                    {
                        "id": "msg-mail",
                        "subject": "Release readiness",
                        "bodyPreview": "Please review checklist before 10am.",
                        "from": {
                            "emailAddress": {
                                "name": "Release Manager",
                                "address": "rm@example.com",
                            }
                        },
                        "receivedDateTime": "2026-12-01T07:00:00Z",
                        "webLink": "https://outlook.office.com/mail/2",
                        "importance": "high",
                        "isRead": True,
                    },
                ]
            }

        provider = OutlookProvider(
            OutlookConfig(token="graph-tok"),
            FakeTransport(handler),
            github_username="alex",
        )
        items = provider.fetch_updates(since)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].category, UpdateCategory.GITHUB_MENTION)
        self.assertEqual(items[0].source, SourceName.OUTLOOK)
        self.assertEqual(items[0].url, "https://github.com/acme/web/pull/42")
        self.assertEqual(items[1].category, UpdateCategory.OUTLOOK_UPDATE)
        self.assertTrue(items[1].title.startswith("[High] "))

    def test_unconfigured_provider_raises_configuration_error(self) -> None:
        provider = GitHubProvider(GitHubConfig(token=None), FakeTransport(lambda *_: []))
        with self.assertRaises(ConfigurationError):
            provider.fetch_updates(datetime.now(UTC))

    def test_jira_server_uses_v2_search_bearer_and_wiki_mentions(self) -> None:
        since = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
        seen_urls: list[str] = []
        seen_auth: list[str] = []

        def handler(
            _method: str,
            url: str,
            headers: Mapping[str, str],
            params: dict[str, Any] | None,
        ) -> Any:
            seen_urls.append(url)
            seen_auth.append(headers.get("Authorization", ""))
            if url.endswith("/rest/api/2/myself"):
                return {"name": "arivera", "displayName": "Alex Rivera"}
            if url.endswith("/rest/api/2/search"):
                return {
                    "issues": [
                        {
                            "key": "DC-7",
                            "fields": {
                                "summary": "Server mention",
                                "comment": {
                                    "total": 1,
                                    "comments": [
                                        {
                                            "id": "501",
                                            "created": "2026-12-01T08:00:00.000+0000",
                                            "author": {"name": "mlee", "displayName": "M Lee"},
                                            "body": "Hey [~arivera] please check DC-7",
                                        }
                                    ],
                                },
                            },
                        }
                    ]
                }
            return {}

        provider = JiraProvider(
            JiraConfig(
                base_url="https://jira.internal.local",
                api_token="pat-secret",
                deployment="server",
                check_assigned_comments=False,
                check_new_assigned=False,
            ),
            FakeTransport(handler),
        )
        items = provider.fetch_updates(since)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].category, UpdateCategory.JIRA_MENTION)
        self.assertIn("https://jira.internal.local/rest/api/2/search", seen_urls)
        self.assertTrue(all(auth == "Bearer pat-secret" for auth in seen_auth))


if __name__ == "__main__":
    unittest.main()
