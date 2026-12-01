import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from clock_in.state import (
    RunState,
    SinceParseError,
    load_state,
    parse_since,
    resolve_since,
    save_state,
)


class StateTests(unittest.TestCase):
    def test_parse_since_relative_and_iso(self) -> None:
        now = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
        self.assertEqual(parse_since("16h", now=now), now - timedelta(hours=16))
        self.assertEqual(parse_since("30m", now=now), now - timedelta(minutes=30))
        self.assertEqual(parse_since("2d", now=now), now - timedelta(days=2))
        self.assertEqual(parse_since("1w", now=now), now - timedelta(weeks=1))
        self.assertEqual(
            parse_since("2026-11-30T17:30:00Z", now=now),
            datetime(2026, 11, 30, 17, 30, tzinfo=UTC),
        )

    def test_parse_since_invalid_raises(self) -> None:
        now = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
        with self.assertRaises(SinceParseError):
            parse_since("not-a-time", now=now)

    def test_resolve_since_uses_saved_state_first(self) -> None:
        now = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
        last = datetime(2026, 11, 30, 18, 0, tzinfo=UTC)
        since_dt, reason = resolve_since(
            None,
            now=now,
            state=RunState(last_checked_at=last, last_sources=["jira"]),
            default_lookback_hours=16,
            weekend_aware=True,
        )
        self.assertEqual(since_dt, last)
        self.assertIn("last check", reason)

    def test_resolve_since_monday_lookback(self) -> None:
        # 2026-11-30 is a Monday.
        monday_morning = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
        since_dt, reason = resolve_since(
            None,
            now=monday_morning,
            state=RunState(),
            default_lookback_hours=16,
            weekend_aware=True,
        )
        self.assertEqual(since_dt, monday_morning - timedelta(hours=64))
        self.assertIn("Monday 64h lookback", reason)

    def test_state_roundtrip_and_corrupt_file_handling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "nested" / "state.json"
            now = datetime(2026, 12, 1, 8, 30, tzinfo=UTC)
            save_state(state_path, RunState(last_checked_at=now, last_sources=["jira", "webex"]))

            loaded = load_state(state_path)
            self.assertEqual(loaded.last_checked_at, now)
            self.assertEqual(loaded.last_sources, ["jira", "webex"])

            state_path.write_text("{corrupt json", encoding="utf-8")
            fallback = load_state(state_path)
            self.assertIsNone(fallback.last_checked_at)


if __name__ == "__main__":
    unittest.main()
