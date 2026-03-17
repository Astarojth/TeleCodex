# Security Notes

## Threat Model

TeleCodex is a high-privilege local bridge.

If configured carelessly, it can let a Telegram message trigger real work on the same machine that runs Codex.

Assume the following are sensitive:

- your Telegram bot token
- your local Codex authentication
- your local workspace files
- any local secrets reachable by the Codex process

## Safe Deployment Guidance

- Run TeleCodex only on a machine where you already trust the local Codex setup.
- Restrict access with `TELEGRAM_ALLOWED_USER_ID`.
- Prefer private chats only.
- Do not commit `.env`, local SQLite files, or logs.
- Keep the bot token and local Codex auth on the same private machine.
- Review the configured workspace root before running the bridge.

## Current Security Posture

This project is intended for personal-use or tightly controlled single-user setups.

It is not designed as a hardened public multi-user service.

Known limitations:

- it depends on local Codex app storage formats
- it inherits the privilege level of the local Codex runtime
- it does not provide full sandbox isolation by itself

## Reporting Issues

If you find a security issue, do not open with secrets or exploit material attached.

Open a private report through the appropriate channel for the repository owner, or redact sensitive details before filing a public issue.
