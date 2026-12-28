"""Command-line entry point.  python -m travelbot <command>

  scan            run one full scan (fares + awards + rakuten) and notify
  scan --demo     same pipeline on synthetic data (no keys, no network)
  purge-demo      remove the synthetic demo data again
  serve           start the local web dashboard (http://127.0.0.1:8787)
  bot             run the Telegram approve/skip loop continuously
  approve <id>    approve a pending purchase from the terminal
  skip <id>       skip it
  pending         list pending approvals
  deals           list recent deals
  status          config / credentials / DB health check
  telegram-setup  discover your chat id after messaging your bot
  test-alert      send a test notification through every configured channel
  price O D DATE  one-off live lookup (Google Flights + Duffel if configured)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from . import __version__
from .alerts import Notifier
from .autobuy import AutoBuyer
from .config import DB_PATH, ENV, load_config
from .db import DB
from .points import wallet_summary


def _db(args: argparse.Namespace) -> DB:
    return DB(args.db) if getattr(args, "db", None) else DB()


def cmd_scan(args: argparse.Namespace) -> int:
    from .scanner import Scanner, demo_award_fetcher, demo_fare_fetcher, demo_rakuten_fetcher
    db = _db(args)
    cfg = load_config(args.config, db)
    if getattr(args, "if_stale", None):
        from .scanner import last_scan_age_minutes
        age = last_scan_age_minutes(db)
        if age is not None and age < args.if_stale:
            print(json.dumps({"skipped": f"last scan was {age:.0f} min ago (< {args.if_stale})"}))
            return 0
    routes = None
    if args.route:
        o, d = args.route.upper().split("-")
        routes = [(o, d)]
    if args.demo:
        from .scanner import run_demo
        res = run_demo(db, cfg, seed=args.seed, notify=not args.quiet, routes=routes,
                       fares=not args.no_fares, awards=not args.no_awards, rakuten=not args.no_rakuten)
    else:
        sc = Scanner(db, cfg, notify=not args.quiet)
        res = sc.run(fares=not args.no_fares, awards=not args.no_awards, rakuten=not args.no_rakuten, routes=routes)
    # process any Telegram taps that arrived meanwhile (useful in cron/Actions)
    if ENV.telegram_token and not args.demo:
        try:
            from .telegram_bot import TelegramBot
            res["telegram_updates"] = TelegramBot(db, cfg).process_updates_once()
        except Exception as e:
            res.setdefault("errors", []).append(f"telegram: {e}")
    print(json.dumps(res, indent=2))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from .web import create_app
    import os
    if args.host not in ("127.0.0.1", "localhost", "::1") and not os.environ.get("DASHBOARD_PASSWORD", "").strip():
        print("Refusing to bind to a non-local address without DASHBOARD_PASSWORD set in .env "
              "(the dashboard can approve purchases). Set a password or use --host 127.0.0.1.")
        return 2
    app = create_app(config_path=args.config, db_path=args.db)
    print(f"travelbot dashboard → http://{args.host}:{args.port}")
    app.run(host=args.host, port=args.port, debug=False)
    return 0


def cmd_bot(args: argparse.Namespace) -> int:
    from .telegram_bot import TelegramBot
    db = _db(args); TelegramBot(db, load_config(args.config, db)).run_forever()
    return 0


def cmd_decide(args: argparse.Namespace) -> int:
    db = _db(args); buyer = AutoBuyer(db, load_config(args.config, db))
    print(json.dumps(buyer.decide(args.id, args.cmd), indent=2))
    return 0


def cmd_purge_demo(args: argparse.Namespace) -> int:
    from .scanner import purge_demo
    print(json.dumps(purge_demo(_db(args))))
    return 0


def cmd_pending(args: argparse.Namespace) -> int:
    db = _db(args)
    db.expire_approvals()
    rows = db.approvals("pending") + db.approvals("held")
    if not rows:
        print("Nothing pending.")
    for a in rows:
        print(f"#{a['id']}  {a['status']:7} ${a['price']:.0f}  {a['summary']}  (expires {a['expires_at']})")
    return 0


def cmd_deals(args: argparse.Namespace) -> int:
    for d in _db(args).deals(args.n):
        print(f"[{d['found_at'][:16]}] {d['tier']:16} {d['summary']}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    db = _db(args)
    cfg = load_config(args.config, db)
    st = ENV.status()
    print(f"travelbot v{__version__}\nDB: {db.path}\n")
    print("Credentials:")
    for k, v in st.items():
        print(f"  {'✅' if v else '—'} {k}")
    print("\nWatching:", ", ".join(cfg['origins'].keys()), "→", len(cfg['destinations']), "destinations ×", cfg['cabins'])
    print("Auto-buy:", "enabled" if cfg['autobuy']['enabled'] else "disabled", f"(mode={cfg['autobuy']['mode']}, trigger={cfg['autobuy']['trigger_tier']}, max=${cfg['autobuy']['max_price_usd']})")
    print("\nDB:", json.dumps(db.stats()))
    runs = db.last_runs(3)
    for r in runs:
        print(f"  run {r['id']} {r['started_at']} fares={r['fares_seen']} awards={r['awards_seen']} deals={r['deals_found']}" + (f" errors={r['errors'][:80]}" if r['errors'] else ""))
    print("\nWallet:")
    for w in wallet_summary(cfg):
        print(f"  {w['label']:12} {w['balance']:>9,}  ≈ ${w['floor_value_usd']:,.0f}")
    return 0


def cmd_telegram_setup(args: argparse.Namespace) -> int:
    from .telegram_bot import TelegramBot
    db = _db(args)
    cfg = load_config(args.config, db)
    bot = TelegramBot(db, cfg)
    cid = bot.discover_chat_id()
    if cid:
        print(f"Your TELEGRAM_CHAT_ID is: {cid}\nAdd it to .env, then run: python -m travelbot test-alert")
        bot.send("👋 travelbot connected. You'll get deals and Approve/Skip prompts here.", cid)
        return 0
    print("No messages found. Open Telegram, send your bot any message (e.g. 'hi'), then rerun this command.")
    return 1


def cmd_test_alert(args: argparse.Namespace) -> int:
    n = Notifier(ENV, load_config(args.config))
    res = n.notify("🧪 travelbot test", "If you can read this, alerts work.", urgent=True)
    print(json.dumps(res))
    return 0 if any(res.values()) else 1


def cmd_price(args: argparse.Namespace) -> int:
    from .sources import google_flights
    db = _db(args)
    cfg = load_config(args.config, db)
    o, d, dt = args.origin.upper(), args.dest.upper(), args.date
    print(f"Google Flights {o}→{d} {dt} {args.cabin}:")
    for f in sorted(google_flights.search(o, d, dt, args.cabin), key=lambda x: x.price)[:8]:
        print(f"  ${f.price:>6.0f}  {f.airline:30} stops={f.stops} {f.duration_min//60}h{f.duration_min%60:02d}")
    if ENV.duffel_token:
        from .sources.duffel import Duffel
        print(f"Duffel ({'LIVE' if ENV.duffel_is_live else 'test'}):")
        for f in Duffel(ENV.duffel_token).offers(o, d, dt, args.cabin)[:8]:
            print(f"  ${f.price:>6.0f}  {f.airline:30} stops={f.stops}  offer={f.offer_id}")
    hist = db.fare_history(o, d, args.cabin, cfg["anomaly"]["history_days"])
    if hist:
        hist.sort()
        print(f"History: n={len(hist)} min=${hist[0]:.0f} median=${hist[len(hist)//2]:.0f}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="travelbot", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", default=None, help="path to config.yaml")
    p.add_argument("--db", default=None, help=f"sqlite path (default {DB_PATH})")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan"); s.add_argument("--demo", action="store_true"); s.add_argument("--seed", type=int, default=7)
    s.add_argument("--quiet", action="store_true", help="don't send notifications"); s.add_argument("--route", help="e.g. EWR-LIS")
    s.add_argument("--no-fares", action="store_true"); s.add_argument("--no-awards", action="store_true"); s.add_argument("--no-rakuten", action="store_true")
    s.add_argument("--if-stale", type=int, metavar="MIN", help="only scan if the last scan started more than MIN minutes ago")
    s.set_defaults(fn=cmd_scan)
    s = sub.add_parser("serve"); s.add_argument("--host", default="127.0.0.1"); s.add_argument("--port", type=int, default=8787); s.set_defaults(fn=cmd_serve)
    sub.add_parser("bot").set_defaults(fn=cmd_bot)
    for c in ("approve", "skip"):
        s = sub.add_parser(c); s.add_argument("id", type=int); s.set_defaults(fn=cmd_decide)
    sub.add_parser("pending").set_defaults(fn=cmd_pending)
    sub.add_parser("purge-demo", help="remove synthetic demo data from the database").set_defaults(fn=cmd_purge_demo)
    s = sub.add_parser("deals"); s.add_argument("-n", type=int, default=20); s.set_defaults(fn=cmd_deals)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("telegram-setup").set_defaults(fn=cmd_telegram_setup)
    sub.add_parser("test-alert").set_defaults(fn=cmd_test_alert)
    s = sub.add_parser("price"); s.add_argument("origin"); s.add_argument("dest"); s.add_argument("date"); s.add_argument("--cabin", default="economy"); s.set_defaults(fn=cmd_price)

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # HTTP client debug logs print full request URLs — the Telegram bot token lives in its URL path.
    for noisy in ("urllib3", "requests", "primp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    _quiet_sigpipe()
    try:
        return int(args.fn(args) or 0)
    except BrokenPipeError:
        # e.g. `travelbot status | head` — the reader went away; exit quietly.
        try:
            sys.stdout = open(os.devnull, "w")
        except Exception:
            pass
        return 0
    except KeyboardInterrupt:
        return 130


def _quiet_sigpipe() -> None:
    try:
        import signal
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    except (AttributeError, ValueError, OSError):
        pass  # Windows / non-main thread


if __name__ == "__main__":
    sys.exit(main())
