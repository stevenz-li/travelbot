# Security notes

travelbot runs on your own machine, holds API keys in a local `.env`, and can turn an
approval into a paid airline ticket through Duffel. This page says what the code
protects, what it doesn't, and what you must do yourself.

## Threat model

| Threat | Mitigation |
|---|---|
| A web page you visit POSTs to the dashboard and approves a purchase (CSRF) | Every state-changing route is rejected unless the browser reports `Sec-Fetch-Site: same-origin` (or no browser headers at all, i.e. the CLI). `Origin` must match the dashboard host *and port* exactly, so another local app on a different port cannot post. Decisions are POST-only; GET returns 405. |
| Someone on your network opens the dashboard | It binds to `127.0.0.1` by default. `travelbot serve` refuses any other `--host` unless `DASHBOARD_PASSWORD` is set (HTTP Basic, constant-time compare, applies to every route incl. `/api/*`). Docker compose publishes the port on loopback only. |
| Clickjacking / script injection in the dashboard | `X-Frame-Options: DENY`, `frame-ancestors 'none'`, a CSP that only runs scripts carrying a per-response nonce, Jinja autoescaping everywhere (no `\|safe`), `nosniff`, `no-referrer`, `Cache-Control: no-store`. |
| Secrets leaking through the UI | The Setup page shows only the last 4 characters of a secret; an untouched masked field keeps the stored value. Secrets are never put in query strings. |
| Secrets leaking through logs | HTTP-client debug logging (which prints request URLs — the Telegram bot token lives in its URL) is forced to WARNING. API errors echo response bodies, never request headers. Passenger details are never logged. |
| `.env` tampering via the wizard | Values are reduced to one printable line (no `\n`/`\r`), quoted when needed, and the file is written `0600`. |
| A stranger drives the Telegram bot | Without `TELEGRAM_CHAT_ID` the bot fails closed (only answers `/start`/`/help` with pairing instructions). With it set, every callback and command from any other chat is ignored. |
| The bot buys unattended | Default mode is `approve`: nothing is booked without a tap. `instant` mode can only be enabled in `config.yaml`, is refused with a live Duffel token unless `TRAVELBOT_I_UNDERSTAND_INSTANT_BUY=1`, and the dashboard cannot switch it on. Approvals expire; a stale offer is re-priced and the booking is aborted if the price moved more than 5 %. |
| Command injection | No `shell=True` anywhere. The PointsYeah bridge is spawned with an argv list and an environment that adds only the refresh token. iMessage uses `osascript` with the message and recipient passed as argv (never interpolated into the script). Rakuten IMAP opens the mailbox read-only. |
| Local data exposure | `data/travelbot.db` (booking references, your email/phone, fare history) is created `0600`; `data/` and `.env` are git-ignored. |

## What is *not* covered

- The dashboard has no accounts or sessions. Password protection is one shared HTTP Basic password; use it only over localhost, Tailscale, or behind TLS.
- Flask's development server is what `travelbot serve` runs. Fine on your laptop; put a reverse proxy in front if you ever expose it.
- Third-party bridges (PointsYeah via `pointsyeah-mcp-server`) are unofficial; a token you paste there can do whatever your PointsYeah account can do.
- Anything with a **live** Duffel token spends real money. Keep the test token until you've rehearsed the flow.

## Your part

1. Never commit or share `.env`. If a key leaks, rotate it at the provider.
2. Don't run `travelbot serve --host 0.0.0.0` (or publish the Docker port) without `DASHBOARD_PASSWORD`.
3. Keep `autobuy.mode: approve` unless you have read the README section on instant mode.
4. Keep the machine's user account password-protected; `0600` files protect you from other users, not from someone logged in as you.

## Dependency hygiene

`pip-audit -r requirements.txt` reports no known vulnerabilities (run on 2026-12-28). `fast-flights` pulls the native `primp` HTTP client; `playwright`-free. Re-run `pip-audit` after upgrades.

## Reporting

Open a private issue on the repository or message the maintainer directly. Please don't post keys or booking references in public issues.
