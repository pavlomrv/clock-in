import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from typer.testing import CliRunner

from clock_in.cli import app, main


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.runner = CliRunner()

    def test_help_and_version(self) -> None:
        help_res = self.runner.invoke(app, ["--help"])
        self.assertEqual(help_res.exit_code, 0)
        self.assertIn("check", help_res.stdout)
        self.assertIn("init", help_res.stdout)
        self.assertIn("doctor", help_res.stdout)

        ver_res = self.runner.invoke(app, ["--version"])
        self.assertEqual(ver_res.exit_code, 0)
        self.assertIn("clock-in", ver_res.stdout)

    def test_bare_demo_routes_to_check_and_renders_rich_report(self) -> None:
        res = self.runner.invoke(app, ["--demo", "--no-color"])
        self.assertEqual(res.exit_code, 0)
        self.assertIn("clock-in morning briefing", res.stdout)
        self.assertIn("Mentions in Jira (1)", res.stdout)
        self.assertIn("New direct messages in Webex (1)", res.stdout)

    def test_demo_json_runs_cleanly_without_writing_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.json"
            res = self.runner.invoke(
                app,
                ["--demo", "--format", "json", "--state-file", str(state_path)],
            )
            self.assertEqual(res.exit_code, 0)
            self.assertFalse(state_path.exists())

            payload = json.loads(res.stdout)
            self.assertTrue(payload["demo_mode"])
            self.assertGreater(payload["total_count"], 0)
            self.assertIn("jira_mention", payload["sections"])
            self.assertIn("github_mention", payload["sections"])
            self.assertIn("webex_mention", payload["sections"])
            self.assertIn("webex_dm", payload["sections"])
            self.assertIn("jira_assigned_comment", payload["sections"])
            self.assertIn("jira_new_assigned_ticket", payload["sections"])

    def test_main_entrypoint_returns_exit_code(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["--demo", "--format", "json"])
        self.assertEqual(code, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["demo_mode"])

    def test_init_and_doctor_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "clock-in.toml"
            res1 = self.runner.invoke(app, ["init", "--output", str(cfg_path)])
            self.assertEqual(res1.exit_code, 0)
            self.assertTrue(cfg_path.is_file())

            # Second init without --force refuses to overwrite.
            res2 = self.runner.invoke(app, ["init", "--output", str(cfg_path)])
            self.assertEqual(res2.exit_code, 2)

            # Doctor inspects the freshly created config.
            doc = self.runner.invoke(app, ["doctor", "--config", str(cfg_path)])
            self.assertEqual(doc.exit_code, 0)
            self.assertIn("clock-in diagnostics", doc.stdout)
            self.assertIn("jira", doc.stdout)

    def test_invalid_sources_returns_exit_code_2(self) -> None:
        res = self.runner.invoke(app, ["--sources", "slack"])
        self.assertEqual(res.exit_code, 2)
        self.assertIn("Invalid --sources", res.output)

    def test_unknown_subcommand_is_not_rerouted(self) -> None:
        res = self.runner.invoke(app, ["unknown-cmd"])
        self.assertEqual(res.exit_code, 2)
        self.assertIn("No such command", res.output)


if __name__ == "__main__":
    unittest.main()
