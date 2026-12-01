"""Typer + Rich command-line interface for clock-in."""

import logging
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text
from typer.core import TyperGroup

from clock_in import __version__
from clock_in.config import (
    AppConfig,
    ConfigError,
    default_state_path,
    load_config,
    render_default_config,
)
from clock_in.formatter import OutputFormat, format_report, render_report_to_console, supports_color
from clock_in.models import ProviderStatus
from clock_in.providers import build_providers
from clock_in.service import VALID_SOURCES, ClockInService
from clock_in.state import (
    RunState,
    SinceParseError,
    load_state,
    resolve_since,
    save_state,
)

_TOP_LEVEL_OPTS = frozenset(
    {"-h", "--help", "-V", "--version", "--install-completion", "--show-completion"}
)


class DefaultCheckGroup(TyperGroup):
    """Route bare invocations (`clock-in` or `clock-in --demo`) to `check`."""

    def parse_args(self, ctx: typer.Context, args: list[str]) -> list[str]:
        if not args:
            args = ["check"]
        elif args[0].startswith("-") and args[0] not in _TOP_LEVEL_OPTS:
            args = ["check", *args]
        return super().parse_args(ctx, args)


app = typer.Typer(
    name="clock-in",
    cls=DefaultCheckGroup,
    help=(
        "Morning workday briefing CLI across Jira, Webex, GitHub, and Outlook. "
        "Defaults to the [bold]check[/bold] command when no subcommand is given."
    ),
    context_settings={"help_option_names": ["-h", "--help"]},
    rich_markup_mode="rich",
    pretty_exceptions_show_locals=False,
)

ConfigOption = Annotated[
    Path | None,
    typer.Option(
        "-c",
        "--config",
        help="Path to TOML configuration file (default: ./clock-in.toml or user config dir).",
    ),
]
VerboseOption = Annotated[
    bool,
    typer.Option(
        "-v",
        "--verbose",
        help="Enable debug logging to stderr.",
    ),
]


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"clock-in {__version__}")
        raise typer.Exit()


@app.callback()
def _root_callback(
    version: Annotated[
        bool,
        typer.Option(
            "-V",
            "--version",
            callback=_version_callback,
            is_eager=True,
            help="Show version and exit.",
        ),
    ] = False,
) -> None:
    """Morning workday briefing CLI."""


@app.command()
def check(
    since: Annotated[
        str | None,
        typer.Option(
            help="Lookback window (e.g. '16h', '2d', 'today', 'yesterday', or ISO-8601 timestamp)."
        ),
    ] = None,
    sources: Annotated[
        str | None,
        typer.Option(
            "-s",
            "--sources",
            help=f"Comma-separated subset of providers ({', '.join(VALID_SOURCES)}).",
        ),
    ] = None,
    output_format: Annotated[
        OutputFormat,
        typer.Option(
            "-f",
            "--format",
            case_sensitive=False,
            help="Output format.",
        ),
    ] = OutputFormat.TEXT,
    state_file: Annotated[
        Path | None,
        typer.Option(help="Override path to the last-checked state JSON file."),
    ] = None,
    no_save_state: Annotated[
        bool,
        typer.Option("--no-save-state", help="Do not update the saved last-checked timestamp."),
    ] = False,
    demo: Annotated[
        bool,
        typer.Option("--demo", help="Render realistic sample briefing output without live APIs."),
    ] = False,
    no_color: Annotated[
        bool,
        typer.Option("--no-color", help="Disable ANSI color output."),
    ] = False,
    strict: Annotated[
        bool,
        typer.Option("--strict", help="Exit with status 1 if any enabled provider errors."),
    ] = False,
    config_path: ConfigOption = None,
    verbose: VerboseOption = False,
) -> None:
    """Check enabled providers for workday updates (default command)."""
    _configure_logging(verbose)
    config = _load_config_or_exit(config_path)

    try:
        selected_sources = _parse_sources(sources)
    except ValueError as exc:
        Console(stderr=True, no_color=no_color).print(f"[red]Invalid --sources:[/red] {exc}")
        raise typer.Exit(code=2) from exc

    resolved_state_path = state_file or config.general.state_file or default_state_path()
    state = load_state(resolved_state_path)
    now = datetime.now(UTC)

    try:
        since_dt, since_reason = resolve_since(
            since,
            now=now,
            state=state,
            default_lookback_hours=config.general.default_lookback_hours,
            weekend_aware=config.general.weekend_aware,
        )
    except SinceParseError as exc:
        Console(stderr=True, no_color=no_color).print(f"[red]{exc}[/red]")
        raise typer.Exit(code=2) from exc

    service = ClockInService(config)
    use_color = supports_color(sys.stdout, no_color=no_color)
    err_console = Console(stderr=True, no_color=no_color, highlight=False)

    if not demo and output_format == OutputFormat.TEXT and err_console.is_terminal:
        with err_console.status("Checking Jira, Webex, GitHub, and Outlook...", spinner="dots"):
            report = service.collect_report(
                since=since_dt,
                since_reason=since_reason,
                now=now,
                selected_sources=selected_sources,
                demo=demo,
            )
    else:
        report = service.collect_report(
            since=since_dt,
            since_reason=since_reason,
            now=now,
            selected_sources=selected_sources,
            demo=demo,
        )

    out_console = Console(no_color=not use_color, highlight=False)
    if output_format == OutputFormat.TEXT:
        if use_color:
            render_report_to_console(report, out_console)
        else:
            sys.stdout.write(
                format_report(report, output_format=output_format, use_color=False) + "\n"
            )
    else:
        sys.stdout.write(format_report(report, output_format=output_format, use_color=False) + "\n")

    ok_providers = [r.provider for r in report.results if r.status == ProviderStatus.OK]
    if not demo and not no_save_state and ok_providers and not report.has_errors:
        save_state(
            resolved_state_path,
            RunState(last_checked_at=report.generated_at, last_sources=ok_providers),
        )
    elif (
        not demo
        and not ok_providers
        and not report.has_errors
        and output_format == OutputFormat.TEXT
    ):
        out_console.print(
            "\n[dim]Tip: Configure credentials (run `clock-in doctor` or `clock-in init`) "
            "or preview sample output with `clock-in --demo`.[/dim]"
        )

    if strict and report.has_errors:
        raise typer.Exit(code=1)


@app.command()
def init(
    output: Annotated[
        Path,
        typer.Option(
            "-o",
            "--output",
            help="Destination path for starter config.",
        ),
    ] = Path("clock-in.toml"),
    force: Annotated[
        bool,
        typer.Option("--force", help="Overwrite the destination file if it already exists."),
    ] = False,
    verbose: VerboseOption = False,
) -> None:
    """Write a starter clock-in.toml configuration file."""
    _configure_logging(verbose)
    if output.exists() and not force:
        Console(stderr=True).print(
            f"[red]File already exists:[/red] {output} (pass --force to overwrite)"
        )
        raise typer.Exit(code=2)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_default_config(), encoding="utf-8")
    Console().print(f"[green]Created starter config at[/green] {output}")


@app.command()
def doctor(
    config_path: ConfigOption = None,
    verbose: VerboseOption = False,
) -> None:
    """Inspect config, state path, and provider credential readiness."""
    _configure_logging(verbose)
    config = _load_config_or_exit(config_path)
    state_path = config.general.state_file or default_state_path()
    state = load_state(state_path)
    providers = build_providers(config)

    if state.last_checked_at:
        last_str = state.last_checked_at.astimezone().strftime("%Y-%m-%d %H:%M %Z").strip()
    else:
        last_str = "never"

    console = Console(highlight=False)
    cfg_label = config.config_path or "(defaults + environment only)"
    console.print("[bold]clock-in diagnostics[/bold]")
    console.print(f"  [dim]Config file :[/dim] {cfg_label}")
    console.print(f"  [dim]State file  :[/dim] {state_path}")
    console.print(f"  [dim]Last check  :[/dim] {last_str}")
    console.print()

    table = Table(
        title="Providers",
        title_justify="left",
        box=box.SIMPLE,
        header_style="bold dim",
        pad_edge=False,
    )
    table.add_column("Provider", style="bold", no_wrap=True)
    table.add_column("Readiness", no_wrap=True)
    table.add_column("Details")

    for provider in providers:
        if not provider.is_enabled():
            badge = Text("disabled", style="dim")
            detail = "disabled in config"
        elif provider.is_configured():
            badge = Text("ready", style="bold green")
            detail = "credentials present"
        else:
            badge = Text("incomplete", style="bold yellow")
            detail = provider.configuration_hint()
        table.add_row(provider.name, badge, detail)

    console.print(table)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning a POSIX exit code."""
    try:
        result = app(
            args=list(argv) if argv is not None else None,
            prog_name="clock-in",
            standalone_mode=False,
        )
        return int(result) if isinstance(result, int) else 0
    except typer.Exit as exc:
        return int(exc.exit_code)
    except typer._click.exceptions.ClickException as exc:
        exc.show()
        return int(exc.exit_code)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 0


def _configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
        force=True,
    )


def _load_config_or_exit(config_path: Path | None) -> AppConfig:
    try:
        return load_config(config_path)
    except ConfigError as exc:
        Console(stderr=True).print(f"[red]Configuration error:[/red] {exc}")
        raise typer.Exit(code=2) from exc


def _parse_sources(raw: str | None) -> set[str] | None:
    if raw is None:
        return None
    parts = {item.strip().lower() for item in raw.split(",") if item.strip()}
    if not parts:
        raise ValueError("must list at least one source name")
    unknown = sorted(parts - set(VALID_SOURCES))
    if unknown:
        raise ValueError(
            f"unknown source(s) {', '.join(unknown)}; valid choices: {', '.join(VALID_SOURCES)}"
        )
    return parts
