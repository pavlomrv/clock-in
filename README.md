# clock-in

A Python 3.13+ CLI skeleton built with **Typer**, **Rich**, and **`uv`** to pull your morning workday briefing across **Outlook**, **Webex**, **Jira**, and **GitHub**.

## Reported Categories

1. **Mentions in Jira** (Jira Cloud ADF & Server/DC comments mentioning you)
2. **Mentions in GitHub** (via GitHub `/notifications` API and/or GitHub mention emails delivered to Outlook)
3. **Mentions in Webex** (`@mentions` in recently active group spaces)
4. **New direct messages in Webex** (1:1 messages received since your last check)
5. **New comments in Jira tickets assigned to me**
6. **New Jira tickets assigned to me** (newly created or recently reassigned to you)
7. **Outlook updates** (unread, high-importance, or `@mention` emails via Microsoft Graph)

## Project Structure

```text
clock-in/
├── .python-version      # Pins Python 3.13 for uv
├── config.example.toml
├── .env.example
├── .gitattributes
├── pyproject.toml
├── src/clock_in/
│   ├── cli.py           # Subcommands: check (default), init, doctor
│   ├── config.py        # TOML + .env + environment variable config loader
│   ├── state.py         # Last-check bookmark persistence & lookback parsing
│   ├── models.py        # StatusItem, UpdateCategory, DailyReport dataclasses
│   ├── http.py          # Stdlib urllib JSON client with structured errors
│   ├── service.py       # Concurrent provider execution & cross-source dedup
│   ├── formatter.py     # Text, Markdown, and JSON report renderers
│   └── providers/
│       ├── base.py      # StatusProvider protocol & normalization helpers
│       ├── jira.py      # Jira Cloud (REST v3) & Server/DC (REST v2) skeleton
│       ├── webex.py     # Cisco Webex REST API v1 skeleton
│       ├── github.py    # GitHub Notifications API skeleton
│       ├── outlook.py   # Microsoft Graph Mail skeleton (+ GitHub email parser)
│       └── demo.py      # Sample fixtures for `clock-in --demo`
└── tests/
```

## Quick Start (`uv` on macOS / Apple Silicon M1)

Install `uv` on macOS (e.g. `brew install uv`), then sync the environment and run the demo:

```zsh
uv sync
uv run clock-in --demo
```

To install `clock-in` globally on your `PATH` while editing locally:

```zsh
uv tool install -e .
clock-in --demo
```

*(Running from source after `uv sync`: `uv run python -m clock_in --demo`.)*

## Configuration

1. Create a local config file (writes `./clock-in.toml`, or move to `~/.config/clock-in/clock-in.toml`):

   ```zsh
   uv run clock-in init
   ```

2. Copy `.env.example` to `.env` and add your API tokens, or export `CLOCK_IN_*` variables in `~/.zshrc`.

   On macOS, you can also store tokens in **macOS Keychain** instead of plaintext `.env` files:

   ```zsh
   # Store once:
   security add-generic-password -a "$USER" -s "clock-in-webex" -w "<YOUR_TOKEN>"

   # Load in ~/.zshrc (or a wrapper script):
   export CLOCK_IN_WEBEX_TOKEN="$(security find-generic-password -a "$USER" -s "clock-in-webex" -w)"
   ```

3. Verify readiness:

   ```zsh
   uv run clock-in doctor
   ```

## Common CLI Usage

```zsh
# Default workday check (uses ~/.local/state/clock-in/state.json, or 16h / Monday->Friday lookback)
uv run clock-in

# Explicit lookback window
uv run clock-in --since 12h
uv run clock-in --since yesterday
uv run clock-in --since 2026-12-01T08:00:00Z

# Query specific providers only
uv run clock-in --sources jira,webex

# Export as Markdown or JSON without advancing the saved state timestamp
uv run clock-in --format markdown --no-save-state
uv run clock-in --format json --demo
```

## Running Tests & Linting

```zsh
uv run pytest
uv run ruff check src tests
```

Or with standard-library `unittest`:

```zsh
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Customization Notes (`TODO`s in Skeleton)

- **Jira (`src/clock_in/providers/jira.py`)**: Defaults to Jira Cloud `/rest/api/3/search/jql` with Basic Auth (`email` + API token). Set `deployment = "server"` for Jira Server/Data Center (`/rest/api/2/search` + Bearer PAT).
- **Outlook (`src/clock_in/providers/outlook.py`)**: Uses Microsoft Graph `/me/messages` (`Mail.Read`). On macOS, Graph API is recommended (via MSAL device-code auth or Azure CLI) because New Outlook for Mac restricts local AppleScript access.
- **Webex (`src/clock_in/providers/webex.py`)**: Scans rooms sorted by `lastActivity` and queries `/messages?mentionedPeople=me` on group spaces and `/messages` on direct 1:1 spaces.
- **GitHub (`src/clock_in/providers/github.py`)**: Queries `/notifications` for `mention` and `team_mention` reasons. Duplicate GitHub mentions detected in both GitHub API and Outlook emails are automatically deduplicated by issue/PR URL.
