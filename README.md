# TeleCodex

Use a Telegram bot as a thin remote control for a local Codex installation.

This project is designed for people who already use the Codex app / Codex CLI locally and want to:

- continue existing active Codex sessions from a phone
- send short natural-language instructions over Telegram
- receive progress updates and final replies back in Telegram
- keep execution on the same machine where Codex already has access to your files and auth

## Important Compatibility Note

This project depends on local Codex app data and the local `codex` CLI.

It reads Codex session metadata and transcripts from the local Codex state directory, typically:

- `~/.codex/state_5.sqlite`
- `~/.codex/sessions/.../*.jsonl`

That means:

- this is not a standalone cloud bot
- compatibility may vary across Codex versions
- if your local Codex app stores state differently, you may need to override config paths

This repository is not an official OpenAI project.

## Features

- Telegram Bot API long polling
- one-chat-to-one-session binding
- resume existing active Codex sessions
- start new Codex runs with `codex exec`
- continue bound runs with `codex exec resume`
- compact task list summaries for mobile use
- local recent-history lookup without extra model calls
- token-usage reporting when Codex returns usage data
- simple natural-language control phrases in addition to slash commands

## Requirements

- Python 3.11+
- a local Codex app / Codex CLI installation that already works on your machine
- valid local Codex authentication
- a Telegram bot token from BotFather
- your Telegram numeric user ID

## Installation

```bash
git clone <your-repo-url> TeleCodex
cd TeleCodex
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Configuration

The bridge uses environment variables.

Start from the example file:

```bash
cp .env.example .env
```

At minimum, set:

```bash
export TELEGRAM_BOT_TOKEN='123456789:replace-with-your-bot-token'
export TELEGRAM_ALLOWED_USER_ID='123456789'
```

Useful optional overrides:

```bash
export CODEX_AGENT_WORKSPACE_ROOT='/absolute/path/to/your/workspace'
export CODEX_AGENT_CODEX_BIN='/absolute/path/to/codex'
export CODEX_AGENT_CODEX_STATE_DB='/absolute/path/to/.codex/state_5.sqlite'
export CODEX_AGENT_BRIDGE_DB='/absolute/path/to/this/repo/data/bridge_state.sqlite'
```

If `CODEX_AGENT_CODEX_BIN` is not set, the bridge tries to find `codex` automatically.

By default, the bridge:

- uses the current working directory as the workspace root
- stores its own local state in `./data/bridge_state.sqlite`

## Telegram Setup

1. Create a bot with `@BotFather`.
2. Send at least one message to that bot from your Telegram account.
3. Find your Telegram numeric user ID.
4. Export `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ALLOWED_USER_ID`.

## Running

```bash
scripts/run_telegram.sh
```

The bridge uses Telegram `getUpdates`, so you do not need a public webhook.

For local non-Telegram testing, you can also use:

```bash
scripts/run_dev.sh list-sessions --limit 5
scripts/run_dev.sh show-session <session_id>
scripts/run_dev.sh run "Reply with exactly OK."
scripts/run_dev.sh resume <session_id> "follow-up"
```

## Bot Usage

Supported slash commands:

- `/start`
- `/help`
- `/tasks`
- `/resume <index|session_id>`
- `/new`
- `/where`
- `/status`
- `/history`

The bot also recognizes some natural-language control phrases such as:

- "list active tasks"
- "show recent messages"
- "bind to task 2"
- "what happened"

Normal non-command messages are forwarded to Codex as work instructions.

## Privacy and Publish Safety

This release package is intended to be publish-safe:

- no local SQLite runtime data is included
- no local logs are included
- `.gitignore` excludes runtime state and secrets
- personal hardcoded paths from the original working copy were removed or generalized

You should still verify before publishing:

- your Git remote URL
- any screenshots
- your chosen repository description

## License

TeleCodex is licensed under `AGPL-3.0-or-later`.

That is a strong copyleft license and is a better fit than MIT/Apache if you want to preserve more of your rights when others modify and run the bridge as a networked service.

## Limitations

- active-session support is the main path; behavior around archived sessions depends on local Codex data
- Codex storage internals may change between releases
- this does not make Telegram and the Codex app a fully mirrored two-way UI
- message formatting is currently optimized for compact mobile summaries, not for perfect transcript fidelity

## Repository Layout

```text
src/codex_telegram_bridge/
  config.py
  main.py
  history/
  runner/
  service/
  store/
  transport/
scripts/
tests/
```

## Before Publishing

One piece of information is still your call, not something I should guess for you:

- the repository name
