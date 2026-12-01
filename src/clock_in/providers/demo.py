"""Sample fixture provider powering `clock-in --demo`."""

from datetime import UTC, datetime, timedelta

from clock_in.models import ProviderResult, ProviderStatus, SourceName, StatusItem, UpdateCategory


def build_demo_results(
    *,
    now: datetime,
    selected_sources: set[str] | None = None,
) -> list[ProviderResult]:
    """Generate realistic morning briefing data without hitting external services."""
    base = now.astimezone(UTC)

    sample_by_provider: dict[str, list[StatusItem]] = {
        SourceName.JIRA.value: [
            StatusItem(
                category=UpdateCategory.JIRA_MENTION,
                source=SourceName.JIRA,
                title="[PLAT-412] SSO token rotation fails after 12h idle",
                summary=(
                    "@you Can you confirm whether the staging OAuth client uses refresh tokens?"
                ),
                author="Maya Lin",
                timestamp=base - timedelta(hours=1, minutes=20),
                url="https://jira.example.com/browse/PLAT-412?focusedCommentId=9012",
                external_id="demo-jira-mention-1",
            ),
            StatusItem(
                category=UpdateCategory.JIRA_ASSIGNED_COMMENT,
                source=SourceName.JIRA,
                title="[PLAT-398] Add audit logging to billing webhook",
                summary="Attached the updated schema example from security review.",
                author="Devon Patel",
                timestamp=base - timedelta(hours=3, minutes=5),
                url="https://jira.example.com/browse/PLAT-398?focusedCommentId=8974",
                external_id="demo-jira-comment-1",
            ),
            StatusItem(
                category=UpdateCategory.JIRA_NEW_ASSIGNED_TICKET,
                source=SourceName.JIRA,
                title="[PLAT-419] Investigate intermittent 502s on EU ingress",
                summary="Priority: High",
                author="Elena Rostova",
                timestamp=base - timedelta(hours=2, minutes=10),
                url="https://jira.example.com/browse/PLAT-419",
                external_id="demo-jira-assigned-1",
            ),
        ],
        SourceName.GITHUB.value: [
            StatusItem(
                category=UpdateCategory.GITHUB_MENTION,
                source=SourceName.GITHUB,
                title="[acme/platform-api] Fix retry backoff jitter in worker pool (#184)",
                summary="PullRequest (mention) [unread]",
                author="acme/platform-api",
                timestamp=base - timedelta(minutes=45),
                url="https://github.com/acme/platform-api/pull/184",
                external_id="https://github.com/acme/platform-api/pull/184",
            ),
        ],
        SourceName.WEBEX.value: [
            StatusItem(
                category=UpdateCategory.WEBEX_MENTION,
                source=SourceName.WEBEX,
                title="Platform Release Crew",
                summary="@you are we still targeting 14:00 UTC for the v2.4 cutover?",
                author="alex.chen@example.com",
                timestamp=base - timedelta(minutes=30),
                external_id="demo-webex-mention-1",
            ),
            StatusItem(
                category=UpdateCategory.WEBEX_DM,
                source=SourceName.WEBEX,
                title="DM: Priya Nair",
                summary="Morning! Do you have 5 mins before standup to look at the PR?",
                author="priya.nair@example.com",
                timestamp=base - timedelta(minutes=12),
                external_id="demo-webex-dm-1",
            ),
        ],
        SourceName.OUTLOOK.value: [
            StatusItem(
                category=UpdateCategory.GITHUB_MENTION,
                source=SourceName.OUTLOOK,
                title="Re: [acme/infra-charts] Upgrade ingress chart to 4.11 (#92)",
                summary=(
                    "@you mentioned you: please double-check the TLS secret annotation before "
                    "merge."
                ),
                author="GitHub",
                timestamp=base - timedelta(hours=4, minutes=15),
                url="https://github.com/acme/infra-charts/pull/92",
                external_id="https://github.com/acme/infra-charts/pull/92",
                metadata={"via": "outlook"},
            ),
            StatusItem(
                category=UpdateCategory.OUTLOOK_UPDATE,
                source=SourceName.OUTLOOK,
                title="[High] Q4 Incident Postmortem Review moved to 10:30",
                summary="Hi team, moving today's review 30 minutes later so everyone can join.",
                author="Jordan Blake",
                timestamp=base - timedelta(hours=2, minutes=40),
                url="https://outlook.office.com/mail/demo-item-1",
                external_id="demo-outlook-1",
            ),
        ],
    }

    results: list[ProviderResult] = []
    for provider_name, items in sample_by_provider.items():
        if selected_sources is not None and provider_name not in selected_sources:
            continue
        results.append(
            ProviderResult(
                provider=provider_name,
                status=ProviderStatus.OK,
                items=items,
                message="demo data",
                elapsed_ms=1,
            )
        )
    return results
