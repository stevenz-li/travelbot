# Using travelbot from your phone

## What you get on the phone without any setup

**Alerts.** The scanner texts you (iMessage/SMS from your Mac, or WhatsApp/Telegram/email if configured) whenever a fare trips a tier or a Rakuten store spikes. Each text carries the route, price, the route's usual price, airline, and a Google Flights link you can open on the phone. That is the intended phone experience — most days you'll never open the dashboard.

**Approvals (with Telegram).** If you set up Telegram, each qualifying deal arrives with **Approve & book / Skip** buttons; tapping Approve books through Duffel. iMessage can't carry buttons, so with iMessage-only alerts you approve in the dashboard.

## Opening the dashboard from your phone (optional, ~10 minutes)

The dashboard binds to `127.0.0.1` on purpose: it can approve purchases, so it must never sit on the open internet. The safe way to reach it from a phone is a private network between your devices.

### Tailscale (recommended)

1. Install Tailscale on the Mac and on your phone (free personal plan), sign in with the same account on both.
2. In `.env` set a strong `DASHBOARD_PASSWORD=…` (the dashboard refuses to bind off-localhost without one).
3. Start the dashboard on the Tailscale interface only:
   ```bash
   source .venv/bin/activate
   travelbot serve --host "$(tailscale ip -4)"
   ```
   or, for the launcher/launchd setup, add to `scripts/run_local.sh`'s serve line: `--host "$(tailscale ip -4)"`.
4. On the phone, open `http://<mac-tailscale-ip>:8787` and enter the password. Bookmark it.

Tailscale traffic is end-to-end encrypted between your own devices; nothing is exposed publicly. If you later want HTTPS and a nice name, `tailscale serve 8787` fronts it with a `https://<mac>.<tailnet>.ts.net` URL.

### What NOT to do

- Don't port-forward 8787 on your router or run `--host 0.0.0.0` on a shared network. HTTP Basic auth over plain HTTP is fine inside a Tailscale tunnel, not on a café Wi-Fi.
- Don't put the dashboard behind a public tunnel (ngrok, Cloudflare quick tunnels) without TLS **and** the password **and** an allow-list.

## Mac asleep = no scans

iMessage alerts and Google Flights scanning both depend on the Mac being awake. When the lid is closed the watch pauses and resumes on wake. For true 24/7 while the Mac sleeps, add the GitHub Actions leg with a `TRAVELPAYOUTS_TOKEN` secret (cash fares) and email/Telegram secrets (alerts); see the README's *Running it 24/7*.
