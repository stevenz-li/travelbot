# Changelog & decision log

## 2026-12-28 — v1.0 built, deployed on a Mac, hardened

### What shipped
- Fare & award tracker for LAX / PHL / EWR / JFK / LGA (EWR weighted up for Amtrak), anomaly tiers `deal` / `steal` / `mistake` (robust z + cents-per-mile floor), points engine with transfer map and cents-per-point valuation, approval-gated auto-buy via Duffel, Rakuten rate + balance tracker, Flask dashboard with setup wizard, CLI, GitHub Actions + Docker packaging, 124 tests.
- Mac launcher `Start travelbot.command` (bootstraps a private Python via `uv` when the Mac has none), `scripts/install_launchd.sh` for always-on.
- Alert channels: iMessage/SMS (macOS Messages via AppleScript), WhatsApp (CallMeBot), Telegram (inline Approve/Skip), email, ntfy.
- Points **Playbook**: published award-chart sweet spots funded by the user's balances, with live-check launchers (PointsYeah, point.me via Amex, Seats.aero).
- Security pass: strict same-origin CSRF (Origin exact-match, `null` handled via Sec-Fetch-Site), CSP with per-response nonces, security headers, HTTP Basic `DASHBOARD_PASSWORD` gate (required to bind off-localhost), `.env` and DB at 0600, env-value sanitising, Telegram fails closed without a paired chat id, token-free logs. `docs/SECURITY.md`.

### Problems found in the field and how they were fixed
- **Google Flights verification page.** The first scan burst (~1,000 requests at 1.5 s) earned a JavaScript "Verifying your request…" interstitial from a home IP; cloud IPs get it immediately. Fixes: detect the page and stop; 2 h back-off; 30 requests per scan at 5 s with a rotating cursor; one cookie-persisting HTTP session per scan instead of a fresh client per request. Verified: 28–29/30 succeed per scan afterwards. Explicitly **not** done: headless-browser, proxy or VPN workarounds (auto-mode safety blocked them and they're the wrong thing to do).
- **`fast-flights` missing dependency** (`typing_extensions`) made Google scans silently return nothing in a fresh venv → declared it.
- **Forbidden on every form** after hardening: `Referrer-Policy: no-referrer` made browsers send `Origin: null`. Changed to `same-origin`; guard falls back to `Sec-Fetch-Site` for null origins.
- **Demo data polluted real history** when the launcher auto-seeded it → demo rows are tagged, `travelbot purge-demo` / Settings → *Clear demo data*; launcher no longer seeds.
- **Overlapping scans** (dashboard *Scan now* vs. the loop; restart bursts) → file lock per database, `scan --if-stale` on start-up.
- **Rakuten rate parsing** picked up a site-wide "extra 10 %" promo; now reads the store's structured `reward_text` / `<title>`.
- **Orphaned scans after relaunch** → launcher stops previous serve/bot/scan processes.
- **Runs ordered by second-resolution timestamp** → ordered by id.

### Decisions
- **Approval-gated buying by default.** Zero-touch `instant` mode exists but is YAML-only and refuses a live Duffel token without `TRAVELBOT_I_UNDERSTAND_INSTANT_BUY=1`. Mistake fares get cancelled; a bot that buys unattended will eventually buy the wrong thing.
- **No point.me scraping.** Amex point.me is web-only; it's a one-click launcher, not a data source. No logins are handled by the bot.
- **PointsYeah bridge installed but unusable (Dec 2026).** PointsYeah moved to a new API with HttpOnly sessions; the open-source bridge times out on every search even with a valid token. Reverse-engineering the new private API was rejected (fragile, ToS). Automated award scanning = Seats.aero Pro.
- **ntfy removed from the default setup** once iMessage worked — ntfy topics are public.
- **SFO added** as a sixth home airport (west coast, grouped with LAX).
- **Watchlist trimmed** to 20 "new places" business-class destinations (user's choice): LHR, FCO, AMS, ATH, DUB, IST, NRT, HND, ICN, BKK, SIN, HKG, SYD, AKL, DXB, DOH, CPT, EZE, HNL, SJU.

### Open items
- Seats.aero Pro key (user decision) to light up live award scanning.
- Travelpayouts token for cloud scanning while the Mac sleeps.
- Phone access via Tailscale (`docs/PHONE_ACCESS.md`).
- Rotate the PointsYeah session (log out/in) — a token was pasted into chat during setup.
