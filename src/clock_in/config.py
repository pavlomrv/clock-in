"""Configuration loading from TOML files, .env files, and environment variables."""

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class ConfigError(Exception):
    """Raised when configuration loading or validation fails."""


@dataclass(slots=True)
class GeneralConfig:
    """General CLI behavior and state persistence settings."""

    default_lookback_hours: int = 16
    weekend_aware: bool = True
    ignore_self: bool = True
    state_file: Path | None = None
    timeout_seconds: float = 15.0


@dataclass(slots=True)
class JiraConfig:
    """Configuration for Jira Cloud or Server/Data Center."""

    enabled: bool = True
    base_url: str = ""
    email: str = ""
    api_token: str | None = None
    api_token_env: str = "CLOCK_IN_JIRA_TOKEN"
    deployment: str = "cloud"  # "cloud" or "server"
    check_mentions: bool = True
    check_assigned_comments: bool = True
    check_new_assigned: bool = True
    jql_extra: str = ""
    max_results: int = 50


@dataclass(slots=True)
class WebexConfig:
    """Configuration for Cisco Webex REST API."""

    enabled: bool = True
    base_url: str = "https://webexapis.com/v1"
    token: str | None = None
    token_env: str = "CLOCK_IN_WEBEX_TOKEN"
    check_mentions: bool = True
    check_direct_messages: bool = True
    max_rooms: int = 50


@dataclass(slots=True)
class GitHubConfig:
    """Configuration for GitHub REST API notifications."""

    enabled: bool = True
    base_url: str = "https://api.github.com"
    token: str | None = None
    token_env: str = "CLOCK_IN_GITHUB_TOKEN"
    username: str = ""
    include_team_mentions: bool = True


@dataclass(slots=True)
class OutlookConfig:
    """Configuration for Outlook via Microsoft Graph API."""

    enabled: bool = True
    graph_base_url: str = "https://graph.microsoft.com/v1.0"
    token: str | None = None
    token_env: str = "CLOCK_IN_OUTLOOK_TOKEN"
    parse_github_mentions: bool = True
    github_sender_domains: tuple[str, ...] = ("github.com",)
    check_email_updates: bool = True
    max_messages: int = 50


@dataclass(slots=True)
class AppConfig:
    """Root application configuration."""

    general: GeneralConfig = field(default_factory=GeneralConfig)
    jira: JiraConfig = field(default_factory=JiraConfig)
    webex: WebexConfig = field(default_factory=WebexConfig)
    github: GitHubConfig = field(default_factory=GitHubConfig)
    outlook: OutlookConfig = field(default_factory=OutlookConfig)
    config_path: Path | None = None


def default_user_config_path() -> Path:
    """Return the platform-appropriate user configuration file path."""
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "clock-in" / "clock-in.toml"


def default_state_path() -> Path:
    """Return the platform-appropriate runtime state file path."""
    if os.name == "nt":
        local_appdata = os.environ.get("LOCALAPPDATA")
        base = Path(local_appdata) if local_appdata else Path.home() / "AppData" / "Local"
    else:
        xdg = os.environ.get("XDG_STATE_HOME")
        base = Path(xdg) if xdg else Path.home() / ".local" / "state"
    return base / "clock-in" / "state.json"


def load_dotenv_file(path: Path) -> dict[str, str]:
    """Parse a simple .env file without mutating os.environ."""
    if not path.is_file():
        return {}

    parsed: dict[str, str] = {}
    for line_no, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            raise ConfigError(f"Invalid .env syntax at {path}:{line_no}")
        key, raw_value = line.split("=", 1)
        key = key.strip()
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key:
            parsed[key] = value
    return parsed


def _merged_env(cwd: Path, env: Mapping[str, str] | None) -> dict[str, str]:
    """Merge .env file entries with process environment (process env wins)."""
    dotenv_values = load_dotenv_file(cwd / ".env")
    merged = dict(dotenv_values)
    merged.update(os.environ if env is None else env)
    return merged


def _discover_config_file(explicit_path: Path | None, cwd: Path) -> Path | None:
    """Locate the TOML config file to load, if any."""
    if explicit_path is not None:
        if not explicit_path.is_file():
            raise ConfigError(f"Config file not found: {explicit_path}")
        return explicit_path

    for candidate in (cwd / "clock-in.toml", default_user_config_path()):
        if candidate.is_file():
            return candidate
    return None


def _as_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
    raise ConfigError(f"Expected boolean value, got {value!r}")


def _as_int(value: Any, default: int) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"Expected integer value, got {value!r}") from exc


def _resolve_secret(
    direct_value: str | None,
    env_var_name: str,
    env_map: Mapping[str, str],
) -> str | None:
    env_secret = env_map.get(env_var_name, "").strip()
    if env_secret:
        return env_secret
    if direct_value and direct_value.strip():
        return direct_value.strip()
    return None


def load_config(
    config_path: Path | None = None,
    *,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> AppConfig:
    """Load configuration from TOML, .env, and environment variables."""
    working_dir = cwd or Path.cwd()
    env_map = _merged_env(working_dir, env)
    resolved_path = _discover_config_file(config_path, working_dir)

    raw: dict[str, Any] = {}
    if resolved_path is not None:
        try:
            with resolved_path.open("rb") as handle:
                raw = tomllib.load(handle)
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"Invalid TOML in {resolved_path}: {exc}") from exc

    gen_raw = raw.get("general", {})
    state_file_raw = env_map.get("CLOCK_IN_STATE_FILE") or gen_raw.get("state_file")
    general = GeneralConfig(
        default_lookback_hours=_as_int(gen_raw.get("default_lookback_hours"), 16),
        weekend_aware=_as_bool(gen_raw.get("weekend_aware"), True),
        ignore_self=_as_bool(gen_raw.get("ignore_self"), True),
        state_file=Path(state_file_raw).expanduser() if state_file_raw else None,
        timeout_seconds=float(gen_raw.get("timeout_seconds", 15.0)),
    )

    jira_raw = raw.get("jira", {})
    jira_token_env = str(jira_raw.get("api_token_env", "CLOCK_IN_JIRA_TOKEN"))
    jira_deployment = (
        (env_map.get("CLOCK_IN_JIRA_DEPLOYMENT") or str(jira_raw.get("deployment", "cloud")))
        .strip()
        .lower()
    )
    if jira_deployment not in {"cloud", "server"}:
        raise ConfigError(f"jira.deployment must be 'cloud' or 'server', got {jira_deployment!r}")

    jira_url = env_map.get("CLOCK_IN_JIRA_URL") or str(jira_raw.get("base_url", ""))
    jira = JiraConfig(
        enabled=_as_bool(jira_raw.get("enabled"), True),
        base_url=jira_url.rstrip("/"),
        email=(env_map.get("CLOCK_IN_JIRA_EMAIL") or str(jira_raw.get("email", ""))).strip(),
        api_token=_resolve_secret(jira_raw.get("api_token"), jira_token_env, env_map),
        api_token_env=jira_token_env,
        deployment=jira_deployment,
        check_mentions=_as_bool(jira_raw.get("check_mentions"), True),
        check_assigned_comments=_as_bool(jira_raw.get("check_assigned_comments"), True),
        check_new_assigned=_as_bool(jira_raw.get("check_new_assigned"), True),
        jql_extra=str(jira_raw.get("jql_extra", "")).strip(),
        max_results=_as_int(jira_raw.get("max_results"), 50),
    )

    webex_raw = raw.get("webex", {})
    webex_token_env = str(webex_raw.get("token_env", "CLOCK_IN_WEBEX_TOKEN"))
    webex = WebexConfig(
        enabled=_as_bool(webex_raw.get("enabled"), True),
        base_url=str(webex_raw.get("base_url", "https://webexapis.com/v1")).rstrip("/"),
        token=_resolve_secret(webex_raw.get("token"), webex_token_env, env_map),
        token_env=webex_token_env,
        check_mentions=_as_bool(webex_raw.get("check_mentions"), True),
        check_direct_messages=_as_bool(webex_raw.get("check_direct_messages"), True),
        max_rooms=_as_int(webex_raw.get("max_rooms"), 50),
    )

    github_raw = raw.get("github", {})
    github_token_env = str(github_raw.get("token_env", "CLOCK_IN_GITHUB_TOKEN"))
    github = GitHubConfig(
        enabled=_as_bool(github_raw.get("enabled"), True),
        base_url=(
            env_map.get("CLOCK_IN_GITHUB_URL")
            or str(github_raw.get("base_url", "https://api.github.com"))
        ).rstrip("/"),
        token=_resolve_secret(github_raw.get("token"), github_token_env, env_map),
        token_env=github_token_env,
        username=(
            env_map.get("CLOCK_IN_GITHUB_USERNAME") or str(github_raw.get("username", ""))
        ).strip(),
        include_team_mentions=_as_bool(github_raw.get("include_team_mentions"), True),
    )

    outlook_raw = raw.get("outlook", {})
    outlook_token_env = str(outlook_raw.get("token_env", "CLOCK_IN_OUTLOOK_TOKEN"))
    domains_raw = outlook_raw.get("github_sender_domains", ["github.com"])
    outlook = OutlookConfig(
        enabled=_as_bool(outlook_raw.get("enabled"), True),
        graph_base_url=(
            env_map.get("CLOCK_IN_OUTLOOK_GRAPH_URL")
            or str(outlook_raw.get("graph_base_url", "https://graph.microsoft.com/v1.0"))
        ).rstrip("/"),
        token=_resolve_secret(outlook_raw.get("token"), outlook_token_env, env_map),
        token_env=outlook_token_env,
        parse_github_mentions=_as_bool(outlook_raw.get("parse_github_mentions"), True),
        github_sender_domains=tuple(str(item).lower() for item in domains_raw),
        check_email_updates=_as_bool(outlook_raw.get("check_email_updates"), True),
        max_messages=_as_int(outlook_raw.get("max_messages"), 50),
    )

    return AppConfig(
        general=general,
        jira=jira,
        webex=webex,
        github=github,
        outlook=outlook,
        config_path=resolved_path,
    )


def render_default_config() -> str:
    """Return a clean starter TOML configuration for `clock-in init`."""
    return """# clock-in configuration
# Credentials should stay in environment variables or a local `.env` file.

[general]
default_lookback_hours = 16
weekend_aware = true
ignore_self = true

[jira]
enabled = true
base_url = ""
email = ""
api_token_env = "CLOCK_IN_JIRA_TOKEN"
deployment = "cloud" # "cloud" or "server"
check_mentions = true
check_assigned_comments = true
check_new_assigned = true
jql_extra = ""
max_results = 50

[webex]
enabled = true
base_url = "https://webexapis.com/v1"
token_env = "CLOCK_IN_WEBEX_TOKEN"
check_mentions = true
check_direct_messages = true
max_rooms = 50

[github]
enabled = true
base_url = "https://api.github.com"
token_env = "CLOCK_IN_GITHUB_TOKEN"
username = ""
include_team_mentions = true

[outlook]
enabled = true
graph_base_url = "https://graph.microsoft.com/v1.0"
token_env = "CLOCK_IN_OUTLOOK_TOKEN"
parse_github_mentions = true
github_sender_domains = ["github.com"]
check_email_updates = true
max_messages = 50
"""
