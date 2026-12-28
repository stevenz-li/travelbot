# Architecture

travelbot is a single Python package with a SQLite file as its only state. Every
integration is an adapter behind a plain dataclass, so sources can be added or
swapped without touching the detection, points, or purchase logic.

## Module map

```
travelbot/
├── cli.py            argparse entry point (scan / serve / bot / approve / …)
├── config.py         YAML loader + .env → Env dataclass; dashboard overrides overlaid from DB kv
├── db.py             SQLite schema + typed helpers (fares, awards, deals, approvals, rakuten, runs, kv)
├── airports.py       IATA → (lat, lon, city); great-circle distance for ¢/mile floors
├── scanner.py        Orchestrator: dates → fetch → record → evaluate → deal → notify → propose
├── anomaly.py        Tiering: rolling median + MAD robust z + ¢/mile floor; Rakuten spike rule
├── points.py         cpp, transfer-partner map, funding options, recommendation, wallet summary
├── scoring.py        Deal score (tier + depth + z) × origin weight; human summaries + transit hints
├── alerts.py         Notifier: Telegram (inline buttons), ntfy, SMTP; quiet hours
├── autobuy.py        Approval lifecycle: qualify → re-price (Duffel) → hold → approve → order
├── telegram_bot.py   Long-poll loop for callback taps and slash commands; also one-shot drain
├── web.py            Flask dashboard + JSON API
├── templates/index.html   single-template UI (overview, deals, approvals, points, fares, rakuten, settings)
└── sources/
    ├── base.py          FareQuote / AwardQuote dataclasses — the contract every adapter returns
    ├── google_flights.py cash fares via fast-flights (no key); detects Google's CAPTCHA page (GoogleBlocked) and stops the pass
    ├── travelpayouts.py  free Travelpayouts/Aviasales Data API — cached economy fares, works from cloud IPs
    ├── pointsyeah.py     free award search via the pointsyeah-mcp-server bridge (MCP over stdio)
    ├── seats_aero.py     paid award API (Partner-Authorization header)
    ├── duffel.py         bookable offers, hold/instant orders, payments
    └── rakuten.py        public store-page rate parsing + IMAP email parsing for balances
```

## Data flow (one `travelbot scan`)

```
config.yaml + .env ──► Scanner.run()
                         │
                         ├─ pick_dates()        stratified, rotates per run
                         ├─ route_list()        origins × destinations
                         │
                         ├─ fares ─► google_flights.scan_many ─► [FareQuote]   (GoogleBlocked → keep partial, kv google_blocked_at, dashboard banner)
                         │        └► travelpayouts.scan_routes (if TRAVELPAYOUTS_TOKEN) ─► [FareQuote] merged in
                         │            └─► db.fares  ─► anomaly.evaluate(history) ─► Verdict
                         │                               ├─ tier none  → stop
                         │                               └─ tier deal+ → db.deals → Notifier
                         │                                                 └─ AutoBuyer.qualifies → propose()
                         │                                                        ├─ Duffel.offers (re-price)
                         │                                                        ├─ db.approvals (pending/held)
                         │                                                        └─ Telegram buttons
                         │
                         ├─ awards ─► pointsyeah.scan_routes / seats_aero.scan_routes ─► [AwardQuote]
                         │            └─► points.recommend(cash ref, miles, taxes, program, wallet)
                         │                  └─► db.awards (+cpp) ─► BOOK_AWARD / UNFUNDED_BUT_GREAT → db.deals → Notifier
                         │
                         ├─ rakuten ─► fetch_store_rate ─► db.rakuten_rates ─► evaluate_rakuten ─► db.deals → Notifier
                         │             fetch_balance_via_imap ─► db.rakuten_balance
                         │
                         └─ TelegramBot.process_updates_once()   (drain Approve/Skip taps)
```

## Approval state machine

```
pending ──approve──► approved ──execute──► booked
   │                    │                    ▲
   │                    └──────failed        │
   ├──skip──► skipped                        │
   ├──ttl───► expired                        │
   └──hold ok──► held ──approve──► pay_order ┘
```

`AutoBuyer.execute` re-fetches the Duffel offer and refuses if the live price is
more than 5 % above the approved price. Instant mode short-circuits
`pending → approved → execute` only when every `autobuy.instant_*` rule passes,
and with a live token only when `TRAVELBOT_I_UNDERSTAND_INSTANT_BUY=1`.

## Persistence

One SQLite file (`data/travelbot.db`, override with `TRAVELBOT_DATA_DIR` or
`--db`). Tables: `fares`, `awards`, `deals`, `approvals`, `rakuten_rates`,
`rakuten_balance`, `runs`, `kv`. The `kv` table holds dashboard overrides
(`wallet_override`, `autobuy_override`), the Telegram update offset, and the
award-route rotation cursor. GitHub Actions carries the file between runs via
`actions/cache`; Docker mounts `./data`.

## Extending

- **New cash/award source**: return `FareQuote`/`AwardQuote` from a function and
  pass it to `Scanner(fare_fetcher=…, award_fetcher=…)` (that is exactly how
  `--demo` works).
- **New airport**: add coordinates to `airports.py`, then list it in `config.yaml`.
- **New transferable currency or partner**: edit `TRANSFER_PARTNERS` in `points.py`
  and add a `baseline_cpp`.
- **New notification channel**: add a method on `Notifier` and call it from `notify()`.
