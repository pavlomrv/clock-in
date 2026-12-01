"""Report formatters for Rich terminal text, Markdown, and JSON output."""

import io
import json
import os
import sys
from datetime import datetime
from enum import StrEnum
from typing import TextIO

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from clock_in.models import (
    CATEGORY_DISPLAY_ORDER,
    CATEGORY_LABELS,
    DailyReport,
    ProviderResult,
    ProviderStatus,
    StatusItem,
    UpdateCategory,
)

# Core sections directly requested for the morning briefing.
CORE_CATEGORIES: frozenset[UpdateCategory] = frozenset(
    {
        UpdateCategory.JIRA_MENTION,
        UpdateCategory.GITHUB_MENTION,
        UpdateCategory.WEBEX_MENTION,
        UpdateCategory.WEBEX_DM,
        UpdateCategory.JIRA_ASSIGNED_COMMENT,
        UpdateCategory.JIRA_NEW_ASSIGNED_TICKET,
    }
)


class OutputFormat(StrEnum):
    """Supported report serialization formats."""

    TEXT = "text"
    MARKDOWN = "markdown"
    JSON = "json"


def supports_color(stream: TextIO | None = None, *, no_color: bool = False) -> bool:
    """Determine whether ANSI terminal styling should be used."""
    if no_color or os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    target = stream or sys.stdout
    isatty = getattr(target, "isatty", None)
    return bool(callable(isatty) and isatty())


def format_report(
    report: DailyReport,
    *,
    output_format: str | OutputFormat = OutputFormat.TEXT,
    use_color: bool = False,
    width: int = 108,
) -> str:
    """Render a DailyReport as `text`, `markdown`, or `json`."""
    fmt = OutputFormat(str(output_format).lower())
    if fmt == OutputFormat.JSON:
        return json.dumps(report.to_dict(), indent=2)
    if fmt == OutputFormat.MARKDOWN:
        return _format_markdown(report)

    buf = io.StringIO()
    console = Console(
        file=buf,
        force_terminal=use_color,
        no_color=not use_color,
        color_system="auto" if use_color else None,
        highlight=False,
        width=width,
        legacy_windows=False,
    )
    render_report_to_console(report, console)
    return buf.getvalue().rstrip()


def render_report_to_console(report: DailyReport, console: Console) -> None:
    """Render a DailyReport to a Rich Console."""
    grouped = report.items_by_category()
    since_local = report.since.astimezone().strftime("%Y-%m-%d %H:%M %Z").strip()

    header_title = Text("clock-in morning briefing", style="bold")
    if report.demo_mode:
        header_title.append("  [DEMO]", style="bold yellow")

    header_body = Text()
    header_body.append("Window : ", style="dim")
    header_body.append(f"since {since_local} ({report.since_reason})\n")
    header_body.append("Updates: ", style="dim")
    header_body.append(f"{report.total_count} item(s)", style="bold")

    console.print(
        Panel(
            header_body,
            title=header_title,
            title_align="left",
            border_style="cyan",
            box=box.ROUNDED,
            expand=False,
        )
    )

    allow_links = console.color_system is not None
    for category in _visible_categories(report):
        items = grouped[category]
        console.print()
        console.print(f"[bold cyan]{CATEGORY_LABELS[category]} ({len(items)})[/bold cyan]")
        if not items:
            console.print("  [dim](none)[/dim]")
            continue

        table = Table(
            box=box.SIMPLE,
            show_header=True,
            header_style="bold dim",
            pad_edge=False,
            collapse_padding=True,
        )
        table.add_column("When", style="dim", no_wrap=True)
        table.add_column("From", style="green", no_wrap=True)
        table.add_column("Update")

        for item in items:
            table.add_row(
                _format_when_cell(item.timestamp, report.generated_at),
                _format_from_cell(item),
                _format_update_cell(item, allow_links=allow_links),
            )
        console.print(table)

    console.print()
    console.print("[bold]Providers[/bold]")
    provider_table = Table(
        box=box.SIMPLE,
        show_header=True,
        header_style="bold dim",
        pad_edge=False,
        collapse_padding=True,
    )
    provider_table.add_column("Provider", style="bold", no_wrap=True)
    provider_table.add_column("Status", no_wrap=True)
    provider_table.add_column("Details")

    for result in report.results:
        status_text, detail = _format_provider_row(result)
        provider_table.add_row(result.provider, status_text, detail)

    console.print(provider_table)


def _visible_categories(report: DailyReport) -> list[UpdateCategory]:
    grouped = report.items_by_category()
    outlook_active = any(
        r.provider == "outlook" and r.status == ProviderStatus.OK for r in report.results
    )
    categories: list[UpdateCategory] = []
    for category in CATEGORY_DISPLAY_ORDER:
        if category in CORE_CATEGORIES or grouped[category] or outlook_active:
            categories.append(category)
    return categories


def _format_when_cell(timestamp: datetime, now: datetime) -> str:
    rel = _relative_time(timestamp, now)
    local_time = timestamp.astimezone().strftime("%H:%M")
    return f"{rel} ({local_time})"


def _format_from_cell(item: StatusItem) -> Text:
    text = Text(item.author)
    if item.metadata.get("via"):
        text.append(f" [via {item.metadata['via']}]", style="dim")
    return text


def _format_update_cell(item: StatusItem, *, allow_links: bool) -> Text:
    title_style = f"bold link {item.url}" if (allow_links and item.url) else "bold"
    cell = Text()
    cell.append(item.title, style=title_style)
    if item.summary:
        cell.append("\n")
        cell.append(item.summary)
    if item.url:
        cell.append("\n")
        cell.append(item.url, style="dim")
    return cell


def _format_provider_row(result: ProviderResult) -> tuple[Text, str]:
    if result.status == ProviderStatus.OK:
        return (
            Text("ok", style="bold green"),
            f"{len(result.items)} item(s), {result.elapsed_ms}ms",
        )
    if result.status == ProviderStatus.SKIPPED:
        return (
            Text("skipped", style="bold yellow"),
            result.message or "not configured",
        )
    return (
        Text("error", style="bold red"),
        result.message or "failed",
    )


def _format_markdown(report: DailyReport) -> str:
    grouped = report.items_by_category()
    since_local = report.since.astimezone().strftime("%Y-%m-%d %H:%M %Z").strip()
    demo_note = " _(Demo Mode)_" if report.demo_mode else ""

    lines: list[str] = [
        f"# clock-in Morning Briefing{demo_note}",
        "",
        f"- **Window:** since `{since_local}` ({report.since_reason})",
        f"- **Total updates:** {report.total_count}",
        "",
    ]

    for category in _visible_categories(report):
        items = grouped[category]
        lines.append(f"## {CATEGORY_LABELS[category]} ({len(items)})")
        lines.append("")
        if not items:
            lines.append("_None_")
            lines.append("")
            continue

        for item in items:
            title_part = f"[{item.title}]({item.url})" if item.url else item.title
            via = f" _(via {item.metadata['via']})_" if item.metadata.get("via") else ""
            timestamp_str = item.timestamp.astimezone().strftime("%Y-%m-%d %H:%M")
            lines.append(f"- **{title_part}**{via} — {item.author} (`{timestamp_str}`)")
            if item.summary:
                lines.append(f"  - {item.summary}")
        lines.append("")

    lines.append("## Providers")
    lines.append("")
    for result in report.results:
        if result.status == ProviderStatus.OK:
            detail = f"{len(result.items)} item(s) in {result.elapsed_ms}ms"
        else:
            detail = result.message or result.status.value
        lines.append(f"- **{result.provider}**: `{result.status.value}` — {detail}")

    return "\n".join(lines).rstrip()


def _relative_time(ts: datetime, now: datetime) -> str:
    delta_seconds = max(0, int((now - ts).total_seconds()))
    if delta_seconds < 60:
        return "just now"
    minutes = delta_seconds // 60
    if minutes < 60:
        return f"{minutes}m ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}h ago"
    days = hours // 24
    return f"{days}d ago"
