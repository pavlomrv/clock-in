"""Runtime state persistence and lookback window resolution."""

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)

_RELATIVE_DURATION_RE = re.compile(r"^\s*(\d+)\s*([mhdw])\s*$", re.IGNORECASE)


class SinceParseError(ValueError):
    """Raised when a `--since` expression cannot be parsed."""


@dataclass(slots=True)
class RunState:
    """Persisted metadata from the previous successful clock-in run."""

    last_checked_at: datetime | None = None
    last_sources: list[str] = field(default_factory=list)


def load_state(path: Path) -> RunState:
    """Load persisted state if present; return an empty RunState otherwise."""
    if not path.is_file():
        return RunState()

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        raw_ts = payload.get("last_checked_at")
        last_checked = parse_iso_datetime(raw_ts) if raw_ts else None
        raw_sources = payload.get("last_sources", [])
        sources = [str(item) for item in raw_sources] if isinstance(raw_sources, list) else []
        return RunState(last_checked_at=last_checked, last_sources=sources)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        logger.warning("Ignoring unreadable state file %s: %s", path, exc)
        return RunState()


def save_state(path: Path, state: RunState) -> None:
    """Persist run state atomically to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "last_checked_at": (
            state.last_checked_at.astimezone(UTC).isoformat()
            if state.last_checked_at is not None
            else None
        ),
        "last_sources": state.last_sources,
    }
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(path)


def parse_iso_datetime(value: str) -> datetime:
    """Parse an ISO-8601 date or timestamp into a timezone-aware UTC datetime."""
    cleaned = value.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    parsed = datetime.fromisoformat(cleaned)
    if parsed.tzinfo is None:
        local_tz = datetime.now().astimezone().tzinfo or UTC
        parsed = parsed.replace(tzinfo=local_tz)
    return parsed.astimezone(UTC)


def parse_since(expression: str, *, now: datetime) -> datetime:
    """Parse relative (`16h`, `2d`), keyword (`today`, `yesterday`), or ISO timestamps."""
    normalized = expression.strip().lower()
    if not normalized:
        raise SinceParseError("--since value cannot be empty")

    local_now = now.astimezone()
    if normalized == "today":
        midnight = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
        return midnight.astimezone(UTC)
    if normalized == "yesterday":
        midnight = (local_now - timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        return midnight.astimezone(UTC)

    match = _RELATIVE_DURATION_RE.match(normalized)
    if match:
        amount = int(match.group(1))
        unit = match.group(2).lower()
        deltas = {
            "m": timedelta(minutes=amount),
            "h": timedelta(hours=amount),
            "d": timedelta(days=amount),
            "w": timedelta(weeks=amount),
        }
        return now.astimezone(UTC) - deltas[unit]

    try:
        return parse_iso_datetime(expression)
    except ValueError as exc:
        raise SinceParseError(
            f"Could not parse --since {expression!r}. "
            "Use e.g. '16h', '2d', 'today', 'yesterday', or an ISO-8601 timestamp."
        ) from exc


def resolve_since(
    explicit_since: str | None,
    *,
    now: datetime,
    state: RunState,
    default_lookback_hours: int,
    weekend_aware: bool,
) -> tuple[datetime, str]:
    """Determine the lookback cutoff timestamp and human-readable reason."""
    utc_now = now.astimezone(UTC)
    if explicit_since is not None:
        return parse_since(explicit_since, now=utc_now), f"explicit --since {explicit_since}"

    if state.last_checked_at is not None:
        formatted = state.last_checked_at.astimezone().strftime("%Y-%m-%d %H:%M %Z").strip()
        return state.last_checked_at, f"since last check {formatted}"

    lookback_hours = default_lookback_hours
    if weekend_aware and utc_now.astimezone().weekday() == 0:
        lookback_hours += 48
        reason = f"Monday {lookback_hours}h lookback"
    else:
        reason = f"default {lookback_hours}h lookback"

    return utc_now - timedelta(hours=lookback_hours), reason
