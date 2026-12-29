# ✈︎ travelbot

**A personal fare-and-award tracker that watches your home airports, catches abnormally low fares, tells you exactly what your points can buy, and books with one tap.**

travelbot scans cash fares and award seats out of your home airports (defaults: **LAX, SFO, PHL, EWR, JFK, LGA**, with Newark weighted up because you can Amtrak there), builds a price history per route, and flags anything that drops far below normal — including likely **mistake fares**. A points engine values every award seat in cents-per-point against *your* balances and transfer partners. When a fare trips your threshold it pre-prices the ticket, holds it where the airline allows, and sends you an **Approve / Skip** button. A **Rakuten** tracker watches cash-back rates on the travel stores you book through. Everything runs from one config file, a local dashboard, and (optionally) a free GitHub Actions schedule so it keeps working while your laptop is closed.

- **Cash fares** from Google Flights (no key; works from a home connection) plus the free **Travelpayouts** data API for cloud/24-7 scanning.
- **Award seats** from **Seats.aero Pro** (official API, paid) — plus a **Playbook** of published award-chart sweet spots your balances fund, and one-click launchers for PointsYeah / point.me via Amex / Seats.aero manual checks. (The free PointsYeah bridge is currently broken upstream; see Status.)
- **Anomaly detection**: rolling-median baseline + robust z-score + cents-per-mile sanity floor → `deal` / `steal` / `mistake` tiers.
- **Points engine**: cpp valuation, transfer map for Chase / Amex / Capital One / Citi / Bilt + airline programs, "what can I book right now" from your live balances.
- **Approval-gated auto-buy** via Duffel: re-price → free hold → one-tap approve → ticket. Zero-touch mode exists, is off, and is deliberately hard to turn on.
- **Rakuten**: store-rate tracker with spike alerts, plus pending/paid balance parsed from Rakuten's own emails.
- **Alerts**: **iMessage/SMS from your Mac** (zero accounts), WhatsApp (CallMeBot), Telegram (with inline buttons), email, ntfy.sh. Quiet hours, dedupe, mistake fares bypass quiet hours.
- **Dashboard**: setup wizard, overview, deals, approvals, points planner, fare table with sparklines, Rakuten, settings, help.
- **Runs anywhere**: Mac (double-click launcher + launchd), Docker, or GitHub Actions cron for $0.

---

## 5-minute quick start

**Mac, zero terminal:** clone the repo, then double-click **`Start travelbot.command`** in the folder. It installs, seeds the dashboard, opens it in your browser, and keeps the watch running while the window is open. For always-on after reboots run `bash scripts/install_launchd.sh`.

```bash
git clone https://github.com/<you>/travelbot.git && cd travelbot
bash scripts/install.sh          # venv + deps + .env + (optional) PointsYeah bridge
source .venv/bin/activate

travelbot scan --demo            # synthetic data → see the whole pipeline work, no keys needed
travelbot serve                  # http://127.0.0.1:8787
```

The first visit to the dashboard opens the **setup wizard** at `/setup` (the home page redirects there until a `.env` exists; "Skip for now" lets you look around first). It writes `.env` for you — Telegram, award sources, Duffel, passenger details, Rakuten — and shows a live connections checklist. `/help` explains tiers, approvals and free-vs-paid sources in plain language. Then run your first real scan:

```bash
travelbot status                 # which connections are live
travelbot scan                   # Google Flights needs nothing; awards need PointsYeah or Seats.aero
```

Edit `config.yaml` to change airports, destinations, thresholds, stores. Enter your points balances on the dashboard's **Points** page — they're stored locally and never leave your machine.

---

## How it actually works day to day

**The texts are the product.** Your Mac scans every 2 hours (Google Flights, Rakuten, awards if Seats.aero is connected). When a fare is abnormally low — at or below 70 % of that route's own normal price, or priced like a mistake fare — you get an **iMessage** with the route, price, "usually $X", airline and a Google Flights link. Rakuten rate spikes text you too. No deal, no text. The first few days are quiet while the bot learns what "normal" is for each route; mistake fares alert on day one because they trip the cents-per-mile floor without history.

**Your Mac has to be awake** with the `Start travelbot.command` Terminal window open (or the launchd job installed). Lid closed = paused; it resumes when the Mac wakes and nothing is lost. For an always-plugged-in Mac: System Settings → Displays → Advanced → *Prevent automatic sleeping on power adapter when the display is off*.

**The dashboard is local-only on purpose** (`http://127.0.0.1:8787`) because it can approve purchases. It isn't reachable from your phone out of the box. To get it on your phone safely, see [`docs/PHONE_ACCESS.md`](docs/PHONE_ACCESS.md) (Tailscale + `DASHBOARD_PASSWORD`, ~10 minutes).

**Nothing is bought automatically.** Without a Duffel token, a deal text just carries the booking link and you book it yourself. With a Duffel token, qualifying deals (default: `steal` tier, ≤ $650) become **Approvals** in the dashboard/Telegram — a tap books, otherwise nothing happens and the approval expires after 90 minutes.

**Rakuten**: before you book a hotel/car/flight, glance at the Rakuten page — it shows the current rate per store and 30-day median, and texts you when a store spikes (e.g. Delta/JetBlue at 10 %).

**Points**: enter balances on the Points page once. The **Playbook** shows the classic sweet spots those balances fund from your airports (how many one-ways, which currency to transfer, expected taxes) with live-check links; the **"What your points can book right now"** table fills from live award seats once Seats.aero is connected.

---

> **Status (Dec 2026):** PointsYeah moved its web app to a new API and HttpOnly session cookies; the open-source bridge (`pointsyeah-mcp-server` 0.2.9) no longer completes searches, even with a valid token. The adapter stays in place and will work again if the bridge is updated. Until then, automated award scanning needs **Seats.aero Pro** (official API, $12.99/mo); the one-click PointsYeah / point.me links still work for manual checks.

## Connect your sources

Every integration is optional. The bot degrades gracefully: no award source → cash fares only; no Duffel → approvals give you a booking link instead of booking.

| Source | Cost | What it adds | `.env` key |
|---|---|---|---|
| **Google Flights** | Free, built in | Cash-fare scanning from a home/residential IP (the baseline and the mistake-fare detector) | `GOOGLE_FLIGHTS_PROXY` (optional) |
| **Travelpayouts / Aviasales Data API** | Free account | Cached economy fares that work from cloud IPs (GitHub Actions, servers) | `TRAVELPAYOUTS_TOKEN` |
| **PointsYeah** | Free account | Live award search across 20+ programs | `POINTSYEAH_REFRESH_TOKEN` |
| **Seats.aero Pro** | $12.99/mo (optional) | Fast cached award availability, 1,000 API calls/day | `SEATS_AERO_API_KEY` |
| **Duffel** | Free test mode; live needs KYC + balance | Bookable offers + the actual ticketing behind Approve | `DUFFEL_ACCESS_TOKEN` |
| **point.me via Amex** | Free for Amex cardholders | One-click launchers (no API exists) | — |
| **Telegram** | Free | Push alerts + Approve/Skip buttons + `/status /deals /pending` | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` |
| **Email (SMTP)** | Free | Alert fallback; also unlocks Rakuten balance | `SMTP_*`, `ALERT_EMAIL_TO` |
| **ntfy.sh** | Free, no account | Dead-simple phone push | `NTFY_TOPIC` |

### Cash fares: Google Flights + Travelpayouts

**Google Flights** needs no key and is the primary source — but Google serves a CAPTCHA ("unusual traffic") to datacenter IPs and to anyone who bursts requests. We verified this from a cloud VM, and GitHub Actions runners get the same treatment. travelbot detects that page, stops the Google pass immediately instead of hammering, logs `google_flights: … rate-limiting this IP`, records the time, and the dashboard shows a banner until it clears. From a home connection it works as long as you stay polite: the scanner sends at most `scan.google_max_requests_per_run` requests per scan (default 30, `stagger_seconds` 5 s apart) through **one cookie-persisting session**, rotating through the watchlist so every route is covered over a day. If Google answers with its JavaScript "Verifying your request…" page anyway, the scan stops, backs off for `scan.google_backoff_hours` (2 h) and resumes gently — verified overnight on a home Mac: bursts get challenged within ~15 requests, 30/scan at 5 s does not.

**Travelpayouts** is the free, datacenter-friendly second source (economy only; prices are cached from recent user searches and can be 2–7 days old — treat them as a trend signal and let Duffel/Google re-price before you buy):

1. Sign up at <https://www.travelpayouts.com> (free).
2. In the dashboard, join the **Aviasales** affiliate program.
3. **Tools → API** → copy your API token into `.env` as `TRAVELPAYOUTS_TOKEN`.

The scanner caps itself at `scan.travelpayouts_max_calls_per_run` (default 400; the API allows 600/hour). Set `scan.google_flights: false` in `config.yaml` to skip Google entirely (e.g. on a server), or set `GOOGLE_FLIGHTS_PROXY=http://user:pass@host:port` to route Google through a residential proxy.

### PointsYeah (free award search)

PointsYeah has no public API. travelbot drives it through the open-source [`pointsyeah-mcp-server`](https://www.npmjs.com/package/pointsyeah-mcp-server) bridge, which logs in with a refresh token from **your own free account** and runs the site's live search in a headless browser. Personal use only; it's unofficial and may break if PointsYeah changes their site.

1. Node 18+ required. `bash scripts/install.sh` installs the bridge and Chromium for you; or manually: `bash scripts/install_pointsyeah.sh   # project-local, no admin rights; or: npm i -g pointsyeah-mcp-server && npx playwright install chromium`.
2. Sign in at <https://www.pointsyeah.com>, open DevTools → Console, run:
   ```js
   document.cookie.split('; ').find(c=>c.includes('.refreshToken=')).split('=').slice(1).join('=')
   ```
3. Paste the result into `.env` as `POINTSYEAH_REFRESH_TOKEN=...`.

The token lasts roughly 30–90 days; when searches start failing with an auth error, repeat step 2. Each live search takes 30–90 s, so the scanner runs `scan.pointsyeah_max_searches_per_run` (default 6) per pass: your `scan.award_priority_routes` first, then the rest on a rotating cursor so every route gets covered over a few days.

### Seats.aero Pro (optional)

If you already pay for Pro, grab a key at <https://seats.aero/apikey> and set `SEATS_AERO_API_KEY`. Pro includes up to 1,000 API calls/day of cached availability; the scanner caps itself at `scan.seats_aero_max_calls_per_run` (default 150). Note: API access is not enabled on every Pro account — if there's no "API" tab in your Seats.aero settings, you don't have it. Both award sources can run together.

### Duffel (booking)

Create a free account at <https://app.duffel.com>, copy a **test** access token (`duffel_test_…`) into `DUFFEL_ACCESS_TOKEN`. In test mode Approve creates a fake "Duffel Airways" order and no money moves — use it to rehearse the whole flow. When you're ready to buy real tickets, complete Duffel's verification, fund your balance, and swap in a live token (`duffel_live_…`). Fill the `PAX_*` passenger fields before booking anything.

### point.me via Amex

Amex cardholders get point.me free through Amex Travel, but it is web-only — there is no API to call. The dashboard gives you pre-filled launcher links per route (alongside PointsYeah and Seats.aero links) so a manual check is one click.

### iMessage / SMS (recommended on a Mac)

Set `IMESSAGE_TO=+1XXXXXXXXXX` (your number or Apple ID email). Alerts are sent by your Mac's own Messages app via AppleScript — no accounts, no third parties. The first send may show a macOS prompt to allow Terminal to control Messages; click Allow. Test with **Settings → Send a test alert**.

### WhatsApp (optional, best-effort)

Uses the free CallMeBot personal gateway (one-way). Follow <https://www.callmebot.com/blog/free-api-whatsapp-messages/> to get an API key, then set `WHATSAPP_PHONE` and `CALLMEBOT_APIKEY`. CallMeBot caps sign-ups and is sometimes "full" — iMessage is more reliable.

### Telegram (optional)

1. Message **@BotFather** → `/newbot` → copy the token into `TELEGRAM_BOT_TOKEN`.
2. Open your new bot and send it any message.
3. `travelbot telegram-setup` prints your `TELEGRAM_CHAT_ID`; add it to `.env`.
4. `travelbot test-alert`.

Run `travelbot bot` to handle Approve/Skip taps instantly; otherwise taps are processed at the start of the next scan.

### Email + Rakuten balance

For Gmail, create an **App Password** (not your login password) and set `SMTP_USER`, `SMTP_PASSWORD`, `ALERT_EMAIL_TO`. The same credentials let the Rakuten tracker read Rakuten's "Big Fat Check" / cash-back emails over read-only IMAP to show your pending and paid balance. travelbot never logs into rakuten.com with your account. Override with `RAKUTEN_IMAP_USER/PASSWORD` if your Rakuten email lives elsewhere.

---

## How deals are detected

Each scan samples a stratified spread of departure dates (`scan.days_ahead_min`…`max`, `dates_per_route_per_run`) across every origin × destination × cabin and stores the cheapest fare. Two signals can fire:

- **Relative**: price vs the route's rolling baseline (`anomaly.history_days`, default 45 days). Baseline = median; dispersion = median absolute deviation. Tiers by ratio to median: `deal` ≤ 70 %, `steal` ≤ 50 %, `mistake` ≤ 33 %, or robust z ≤ −3. Needs `min_samples` observations first (the dashboard shows "building" until then).
- **Absolute**: cents per great-circle mile below a cabin floor (`cents_per_mile_floor`, 2.2 ¢ economy / 5.5 ¢ business) is flagged `mistake` even with zero history — this is what catches a pricing error on day one.

Anything above `max_price_to_alert` is ignored so a "deal" is never a $3k economy seat. Alerts dedupe for `alerts.dedupe_hours` and respect `quiet_hours_local` — except `mistake` tier, which always pushes.

**Origins**: each origin has a `weight` used to break ties between equivalent deals. EWR is 1.15 (Amtrak straight into Newark Penn), JFK 0.95, LGA 0.90. `origin_groups` lets the NYC airports compete against each other as one market. Summaries include the transit hint for each airport.

## Points engine

For every award seat: `cpp = (cash price − taxes) / miles × 100`, where the cash price is the most recent fare seen for that exact route/date (or the route median). Each transferable currency has a `baseline_cpp` in `config.yaml` — what a point should be worth before you'd rather pay cash. An award is flagged **great redemption** only when it beats the best baseline by `great_redemption_multiplier` (1.5×).

The transfer map (`travelbot/points.py`) knows Chase UR, Amex MR, Capital One, Citi TY, Bilt and the airline programs they feed, including the non-1:1s (Amex→Aeromexico 1:1.6, Amex→JetBlue 1:0.8, Capital One→JetBlue 1:0.6). Temporary transfer bonuses go in `TRANSFER_BONUSES`.

On the dashboard **Points** page, enter your balances once. It then shows: floor value of each currency, where each can transfer, **what your points can book right now** from award seats seen in the last 48 h, and near-misses with the exact top-up needed. Balances are saved in the local database, not in `config.yaml`.

## Approval-gated auto-buy

```
scan finds fare at tier ≥ autobuy.trigger_tier and ≤ autobuy.max_price_usd
  → re-price on Duffel (the only thing we can actually ticket)
  → create approval (expires in approval_ttl_minutes)
  → try a free hold if hold_first and the airline allows
  → Telegram: [✅ Approve & book] [⏭ Skip]   (also on the dashboard, and `travelbot approve <id>`)
  → on approve: re-fetch offer, refuse if price moved > 5 %, pay from Duffel balance → PNR
```

Noise caps: `max_pending_per_route` (2) and `max_proposals_per_run` (5). Without a Duffel token the approval still arrives, carrying the Google Flights link for a manual booking.

**Instant mode.** `autobuy.mode: instant` books without asking when *all* `instant_*` rules pass (tier in `instant_tiers`, price ≤ `instant_max_price_usd`, cabin in `instant_cabins`, at least `instant_min_days_ahead` out). It can only be enabled in `config.yaml` — the dashboard won't do it — and with a **live** Duffel token it additionally requires the environment variable `TRAVELBOT_I_UNDERSTAND_INSTANT_BUY=1` or it silently falls back to approve mode.

**Read before you flip that switch:** mistake fares are frequently cancelled by airlines after the fact; an automated buyer will eventually buy something you didn't want; airlines and search sites are not fond of bots; Duffel can only ticket what Duffel sells, which is not every fare Google Flights shows (the bot warns you when Duffel's price is >15 % above the fare it spotted).

## Rakuten tracker

`rakuten.stores` lists the travel merchants to watch (Expedia, Hotels.com, Booking, Marriott, Hyatt, United, Amtrak, …) with a per-store `alert_at_pct`. Rates are read from Rakuten's public store pages — no login. You get an alert when a store crosses its threshold or jumps to ≥ `spike_multiplier` (2×) its own 30-day median. The dashboard's Rakuten page shows current rate vs median per store, plus your balance if email is configured. Before booking anything the bot found, check which portal pays most that day.

---

## Running it 24/7

Read [`docs/SECURITY.md`](docs/SECURITY.md) before exposing the dashboard beyond your machine.

**Where to run it, in order of preference:**

1. **Your Mac / a home connection** — `bash scripts/run_local.sh` or the launchd job below. Google Flights works here, so you get the full cash-fare picture plus awards, Rakuten and instant Telegram taps.
2. **GitHub Actions (free)** — great for PointsYeah awards, Travelpayouts fares, Rakuten and draining approvals while your laptop is closed. Google Flights will almost certainly be CAPTCHA-blocked on the runner; that's harmless (logged, one request, then skipped) — add the `TRAVELPAYOUTS_TOKEN` secret so cash fares keep flowing.
3. **Docker on a server** — same caveat as Actions: use Travelpayouts (or a residential proxy) for cash fares.

### GitHub Actions

`.github/workflows/scan.yml` runs every 2 hours and carries the SQLite database between runs via the Actions cache (plus a 7-day artifact backup). Keep the repo **private**.

1. Push the repo. Go to **Settings → Secrets and variables → Actions → New repository secret**.
2. Add whichever of these you use (blank ones are fine): `TRAVELPAYOUTS_TOKEN` (recommended here — see above), `GOOGLE_FLIGHTS_PROXY`, `POINTSYEAH_REFRESH_TOKEN`, `SEATS_AERO_API_KEY`, `DUFFEL_ACCESS_TOKEN`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `ALERT_EMAIL_TO`, `NTFY_TOPIC`, `RAKUTEN_IMAP_USER`, `RAKUTEN_IMAP_PASSWORD`, `PAX_GIVEN_NAME`, `PAX_FAMILY_NAME`, `PAX_DOB`, `PAX_GENDER`, `PAX_EMAIL`, `PAX_PHONE`.
3. **Actions → scan → Run workflow** to kick off the first run (tick *demo* to test with synthetic data).

If `POINTSYEAH_REFRESH_TOKEN` is set the workflow installs Node + Chromium and runs award searches; otherwise it runs cash fares + Rakuten only. Expect `google_flights: … rate-limiting this IP` in the run log — that's the runner's IP, not a bug. Telegram taps are processed at the start of each run; for instant handling run `travelbot bot` somewhere persistent.

### Docker

```bash
cp .env.example .env   # fill in
docker compose up -d                 # dashboard on :8787 + scanner every 120 min
docker compose --profile bot up -d   # add the always-on Telegram bot
SCAN_INTERVAL_MIN=60 docker compose up -d
```

The image includes Node 20 and Playwright Chromium for the PointsYeah bridge (currently broken upstream, see Status). Data lives in `./data`. iMessage alerts are macOS-only and won't work from Docker — use email, WhatsApp or Telegram there.

**Exposing the dashboard.** It binds to `127.0.0.1` by default and `travelbot serve` refuses any other `--host` unless `DASHBOARD_PASSWORD` is set in `.env` (HTTP Basic auth; the dashboard can approve purchases). The compose file publishes the port on loopback only — set a password before widening it or putting it behind a reverse proxy/Tailscale.

### Mac, always on

- **Double-click `Start travelbot.command`** — installs on first run (private Python via `uv` if the Mac has none), syncs dependencies, stops any older instance, starts dashboard + scanner (+ Telegram bot if configured) and opens the dashboard. Leave the window open.
- **Survive reboots**: `bash scripts/install_launchd.sh` installs a LaunchAgent (`com.travelbot.watch`) that runs `scripts/run_local.sh` at login and keeps it alive; logs in `data/launchd.*.log`. Remove with `bash scripts/install_launchd.sh remove`.
- Restarts don't hammer sources: the first scan after a start is skipped if the last one ran less than an hour ago (`travelbot scan --if-stale 60`), and only one scan can run at a time (lock file next to the database).

---

## CLI reference

Global flags go **before** the command: `travelbot --db path.db --config other.yaml <command>`.

| Command | What it does |
|---|---|
| `scan` | One full pass: fares + awards + Rakuten, evaluate, notify, propose purchases, drain Telegram taps. Flags: `--demo`, `--quiet` (no notifications), `--route EWR-LIS`, `--no-fares`, `--no-awards`, `--no-rakuten`, `--seed N` |
| `serve` | Dashboard on `127.0.0.1:8787` (`--host 0.0.0.0 --port …`) |
| `bot` | Telegram long-poll loop: Approve/Skip buttons, `/status /deals /pending /approve <id> /skip <id> /wallet /rakuten` |
| `approve <id>` / `skip <id>` | Decide a pending approval from the terminal |
| `pending` | List open approvals |
| `deals [-n 20]` | Recent deals |
| `status` | Connections, watchlist, DB stats, last runs, wallet |
| `telegram-setup` | Discover your chat id after messaging your bot |
| `test-alert` | Fire a test notification on every configured channel |
| `price ORIGIN DEST YYYY-MM-DD [--cabin business]` | One-off live lookup on Google Flights (+ Duffel if configured) with route history |

JSON API while `serve` runs: `/api/stats`, `/api/deals?n=&kind=`, `/api/series?origin=&dest=&cabin=`, `/api/routes`.

## Config reference (`config.yaml`)

| Key | Meaning |
|---|---|
| `origins` | Home airports → `weight` (tie-breaker, >1 preferred) and `label` |
| `origin_groups` | Airports that compete as one market (`NYC: [EWR, JFK, LGA]`) |
| `destinations` | `{code, region}` list; add any airport (coordinates in `travelbot/airports.py`) |
| `cabins` | `economy`, `premium-economy`, `business`, `first` |
| `scan.days_ahead_min/max`, `dates_per_route_per_run` | Date window and how many dates per route per pass (rotates run to run) |
| `scan.trip`, `max_stops`, `stagger_seconds` | One-way searches, stop limit, politeness delay between Google Flights calls |
| `scan.google_flights`, `travelpayouts_max_calls_per_run` | Toggle the Google pass; call budget for the free Travelpayouts API (600/hr allowed) |
| `scan.pointsyeah_max_searches_per_run`, `award_priority_routes` | Live award budget per pass and which routes always go first |
| `scan.seats_aero_max_calls_per_run` | Daily-budget guard for the paid API |
| `anomaly.history_days`, `min_samples` | Baseline window and warm-up |
| `anomaly.deal_ratio`, `steal_ratio`, `mistake_ratio`, `mad_z_threshold` | Tier thresholds |
| `anomaly.cents_per_mile_floor`, `max_price_to_alert` | Absolute floor per cabin; ignore anything above the cap |
| `points.wallet` | Starting balances (dashboard edits override these) |
| `points.baseline_cpp`, `portal_cpp`, `great_redemption_multiplier` | What a point is worth to you; how much better an award must be |
| `autobuy.enabled`, `mode`, `trigger_tier`, `max_price_usd`, `hold_first`, `approval_ttl_minutes` | The approval flow |
| `autobuy.max_pending_per_route`, `max_proposals_per_run` | Noise caps |
| `autobuy.instant_*` | Conditions for zero-touch buying (see above) |
| `rakuten.enabled`, `stores[]`, `spike_multiplier` | Stores to watch, per-store alert threshold, spike rule |
| `alerts.min_tier_to_notify`, `award_alerts`, `quiet_hours_local`, `dedupe_hours` | Notification policy |

## Screenshots

| Overview | Points planner | Setup wizard |
|---|---|---|
| ![Overview](docs/screenshots/overview.png) | ![Points](docs/screenshots/points.png) | ![Setup](docs/screenshots/setup.png) |

## Sharing with friends

travelbot is single-user by design (one wallet, one passenger, one set of keys). To give it to someone: they fork or clone the repo privately, run `bash scripts/install.sh`, put **their** keys in `.env`, edit `origins`/`destinations`, and either run it locally, with `docker compose up -d`, or add their secrets to their own fork's GitHub Actions. Nothing in the repo is personal — `.env` and `data/` are git-ignored.

## Troubleshooting

- **`travelbot: error: unrecognized arguments: --db`** — global flags go before the subcommand.
- **No fares coming back / "Google Flights is rate-limiting this IP"** — Google served its CAPTCHA page. On a cloud box or GitHub Actions this is expected: add `TRAVELPAYOUTS_TOKEN`. At home it clears on its own; raise `scan.stagger_seconds`, lower `dates_per_route_per_run`, or set `GOOGLE_FLIGHTS_PROXY`. `travelbot -v scan --route LAX-NRT` shows per-request errors.
- **PointsYeah: "Refresh token expired or revoked"** — grab a fresh token (see above). **"npx not found"** — install Node 18+. Searches time out — the bridge spins a headless browser; make sure `npx playwright install chromium` ran.
- **Seats.aero 401** — API access isn't enabled on your Pro account.
- **Duffel `order_creation_already_attempted`** — that offer was already used; a new scan will create a fresh one.
- **Approvals never book** — `travelbot status` must show `passenger ✅` (fill `PAX_*`) and `duffel ✅`.
- **Telegram buttons do nothing** — run `travelbot bot`, or wait for the next scan, which drains taps.
- **Forbidden when saving a form** — fixed in Dec 2026 (the CSRF guard rejected `Origin: null`); pull the latest. If it recurs, `data/dashboard.log` logs the exact header that was rejected.
- **iMessage test says sent but nothing arrives** — macOS Automation permission: System Settings → Privacy & Security → Automation → Terminal → allow Messages. Then resend.
- **Dashboard shows "building"** — fewer than `anomaly.min_samples` observations for that route yet. Keep scanning.
- **GitHub Actions lost history** — the cache is best-effort; restore from the `travelbot-db` artifact of the last run.

## Current status & known limitations (28 Dec 2026)

What's verified working on a real Mac: Google Flights scanning at the polite rate (28–29 of 30 requests per scan succeed), Rakuten store rates (real pages, structured reward JSON), iMessage alerts, the setup wizard, wallet/playbook, demo mode, approvals flow in Duffel test mode, 124 automated tests, security audit (CSRF, CSP, password gate, 0600 secrets).

Known limitations, honestly:

- **PointsYeah bridge is broken upstream** (site moved to a new API + HttpOnly sessions). Automated award scanning currently requires **Seats.aero Pro**. Manual one-click checks still work.
- **Google Flights is home-connection only.** Cloud runners get the verification page; use Travelpayouts there. We deliberately do not use headless browsers, proxies or VPN rotation to get around Google's checks.
- **Deal detection needs history.** With 20 business-class destinations × 6 origins at 30 requests/scan, baselines take ~4 days to mature. Trim destinations or add Travelpayouts to speed it up.
- **Dashboard is local-only** unless you set `DASHBOARD_PASSWORD` and use Tailscale/a reverse proxy (see `docs/PHONE_ACCESS.md`).
- **iMessage is macOS-only**; the scanner must run on the Mac for those alerts.
- **Travelpayouts prices are cached** (2–7 days) and economy-only — a trend signal, not a bookable quote.

See [`docs/CHANGELOG.md`](docs/CHANGELOG.md) for the decision log.

## Disclaimer

travelbot is a personal tool, not a travel agency. Fares and award space change by the second; a flagged "mistake fare" may be repriced or cancelled by the airline, and third-party sources (Google Flights, PointsYeah's unofficial bridge, Rakuten pages) can change or block automated access at any time. Booking through Duffel spends real money from your Duffel balance when a live token is used — you are responsible for every approval you tap and for complying with each site's terms of service. No warranty; MIT licensed.
