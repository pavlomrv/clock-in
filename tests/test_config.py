import tempfile
import tomllib
import unittest
from pathlib import Path

from clock_in.config import ConfigError, load_config, render_default_config


class ConfigTests(unittest.TestCase):
    def test_render_default_config_is_valid_toml(self) -> None:
        parsed = tomllib.loads(render_default_config())
        self.assertIn("general", parsed)
        self.assertIn("jira", parsed)
        self.assertIn("webex", parsed)
        self.assertIn("github", parsed)
        self.assertIn("outlook", parsed)

    def test_precedence_env_overrides_dotenv_and_toml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "clock-in.toml").write_text(
                "[general]\ndefault_lookback_hours = 12\n"
                '[jira]\nbase_url = "https://toml.atlassian.net"\nemail = "toml@example.com"\n',
                encoding="utf-8",
            )
            (root / ".env").write_text(
                'CLOCK_IN_JIRA_URL="https://dotenv.atlassian.net"\n'
                "CLOCK_IN_JIRA_TOKEN=dotenv-token\n"
                "CLOCK_IN_WEBEX_TOKEN=webex-from-dotenv\n",
                encoding="utf-8",
            )

            cfg = load_config(
                cwd=root,
                env={
                    "CLOCK_IN_JIRA_URL": "https://env.atlassian.net",
                    "CLOCK_IN_GITHUB_USERNAME": "octocat",
                },
            )

            self.assertEqual(cfg.general.default_lookback_hours, 12)
            self.assertEqual(cfg.jira.base_url, "https://env.atlassian.net")
            self.assertEqual(cfg.jira.email, "toml@example.com")
            self.assertEqual(cfg.jira.api_token, "dotenv-token")
            self.assertEqual(cfg.webex.token, "webex-from-dotenv")
            self.assertEqual(cfg.github.username, "octocat")

    def test_explicit_missing_config_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does-not-exist.toml"
            with self.assertRaises(ConfigError):
                load_config(missing, cwd=Path(tmp), env={})

    def test_invalid_jira_deployment_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "clock-in.toml"
            cfg_path.write_text('[jira]\ndeployment = "datacenter"\n', encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(cfg_path, cwd=root, env={})


if __name__ == "__main__":
    unittest.main()
