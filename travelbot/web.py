"""Local web dashboard.  python -m travelbot serve  →  http://127.0.0.1:8787

Pages: Overview · Deals · Approvals · Points · Fares · Rakuten · Settings ·
Setup (first run) · Help. JSON API under /api/*."""

from __future__ import annotations

import json
import os
import statistics
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from dotenv import dotenv_values
from flask import Response, Flask, abort, jsonify, redirect, render_template, request, url_for

from . import __version__, launchers, points
from .airports import AIRPORTS, city, distance_miles
from .alerts import Notifier
from .autobuy import AutoBuyer
from .config import ROOT, Env, load_config
from .db import DB

import logging
log = logging.getLogger(__name__)
TEMPLATES = Path(__file__).parent / "templates"
ENV_PATH = ROOT / ".env"

# Fields the setup wizard manages, grouped. (key, label, secret?, placeholder)
SETUP_SECTIONS: list[tuple[str, str, str, list[tuple[str, str, bool, str]]]] = [
    ("alerts", "Alerts", "Where deals and approval prompts reach you. iMessage needs no account (this Mac's Messages app sends it). WhatsApp uses the free CallMeBot gateway. Telegram adds one-tap Approve/Skip; email and ntfy are plain notifications.", [
        ("IMESSAGE_TO", "iMessage / SMS to (your number or Apple ID)", False, "+12125550123 — zero setup on a Mac"),
        ("WHATSAPP_PHONE", "WhatsApp number (CallMeBot)", False, "+12125550123"),
        ("CALLMEBOT_APIKEY", "CallMeBot API key", True, "reply you get after messaging the bot"),
        ("TELEGRAM_BOT_TOKEN", "Telegram bot token (optional)", True, "123456:ABC… from @BotFather"),
        ("TELEGRAM_CHAT_ID", "Telegram chat id", False, "use “Find my chat id” after messaging your bot"),
        ("ALERT_EMAIL_TO", "Email alerts to", False, "you@example.com"),
        ("SMTP_HOST", "SMTP host", False, "smtp.gmail.com"),
        ("SMTP_PORT", "SMTP port", False, "587"),
        ("SMTP_USER", "SMTP user", False, "you@gmail.com"),
        ("SMTP_PASSWORD", "SMTP password / app password", True, "Gmail: create an App Password"),
        ("NTFY_TOPIC", "ntfy.sh topic", False, "optional, e.g. travelbot-yourname"),
    ]),
    ("fares", "Cash fares", "Google Flights is built in and free, but Google CAPTCHAs cloud IPs. For 24/7 cloud scanning add a free Travelpayouts Data API token (travelpayouts.com → Aviasales → API token).", [
        ("TRAVELPAYOUTS_TOKEN", "Travelpayouts token (free, optional)", True, "for GitHub Actions / servers"),
        ("GOOGLE_FLIGHTS_PROXY", "Google Flights proxy (optional)", True, "http://user:pass@host:port"),
    ]),
    ("awards", "Award search", "Pick a source for award seats. PointsYeah is free with a free account; Seats.aero needs a Pro key.", [
        ("POINTSYEAH_REFRESH_TOKEN", "PointsYeah refresh token (bridge currently broken by a PointsYeah site change, Dec 2026)", True, "leave empty unless the bridge is updated"),
        ("SEATS_AERO_API_KEY", "Seats.aero API key (optional, paid)", True, "from seats.aero/apikey"),
    ]),
    ("booking", "Booking", "Duffel turns an approval into a ticket. Start with a test token; nothing is charged in test mode.", [
        ("DUFFEL_ACCESS_TOKEN", "Duffel access token", True, "duffel_test_… to start"),
        ("PAX_GIVEN_NAME", "Passenger first name", False, "as on passport"),
        ("PAX_FAMILY_NAME", "Passenger last name", False, ""),
        ("PAX_DOB", "Date of birth", False, "YYYY-MM-DD"),
        ("PAX_GENDER", "Gender (m/f)", False, "m"),
        ("PAX_EMAIL", "Passenger email", False, ""),
        ("PAX_PHONE", "Passenger phone", False, "+12125550123"),
    ]),
    ("rakuten", "Rakuten balance", "Optional. Reads Rakuten's own emails from your inbox over IMAP to show pending and paid cash back. Leave blank to reuse the SMTP user/password above.", [
        ("RAKUTEN_IMAP_USER", "IMAP user", False, "defaults to SMTP user"),
        ("RAKUTEN_IMAP_PASSWORD", "IMAP password", True, "defaults to SMTP password"),
    ]),
]
SETUP_KEYS = [k for _, _, _, fields in SETUP_SECTIONS for k, *_ in fields]
SECRET_KEYS = {k for _, _, _, fields in SETUP_SECTIONS for k, _, secret, _ in fields if secret}

POINTSYEAH_SNIPPET = ("document.cookie.split('; ').find(c => c.includes('.refreshToken=')).split('=').slice(1).join('=')")


def _mask(v: str) -> str:
    if not v:
        return ""
    return ("•" * 8) + v[-4:] if len(v) > 4 else "•" * len(v)


def _clean_env_value(v: str) -> str:
    """One line, no control characters: a value with a newline could otherwise
    define extra keys in .env."""
    return "".join(ch for ch in (v or "") if ch.isprintable()).strip()


def _env_quote(v: str) -> str:
    """Quote values dotenv would otherwise mis-parse (spaces, #, quotes)."""
    v = _clean_env_value(v)
    if v and any(ch in v for ch in " #'\"\t"):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return v


def read_env_file() -> dict[str, str]:
    if not ENV_PATH.exists():
        return {}
    return {k: (v or "") for k, v in dotenv_values(ENV_PATH).items()}


def write_env_file(values: dict[str, str]) -> None:
    """Rewrite .env preserving unknown keys and comments; never log values."""
    existing_lines = ENV_PATH.read_text().splitlines() if ENV_PATH.exists() else []
    seen: set[str] = set()
    out: list[str] = []
    for line in existing_lines:
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k = s.split("=", 1)[0].strip()
            if k in values:
                out.append(f"{k}={_env_quote(values[k])}")
                seen.add(k)
                continue
        out.append(line)
    missing = [k for k in values if k not in seen]
    if missing:
        if out and out[-1].strip():
            out.append("")
        out.append("# added by travelbot setup")
        out.extend(f"{k}={_env_quote(values[k])}" for k in missing)
    ENV_PATH.write_text("\n".join(out) + "\n")
    try:
        os.chmod(ENV_PATH, 0o600)
    except Exception:
        pass
    for k, v in values.items():  # make the running process see it
        v = _clean_env_value(v)
        if v:
            os.environ[k] = v
        else:
            os.environ.pop(k, None)


def create_app(config_path: str | None = None, db_path: str | None = None) -> Flask:
    app = Flask(__name__, template_folder=str(TEMPLATES))
    db = DB(db_path) if db_path else DB()
    state = {"env": Env()}

    @app.before_request
    def _require_password():
        """Optional HTTP Basic auth. Set DASHBOARD_PASSWORD in .env (required when the
        dashboard is exposed beyond localhost, e.g. Docker or --host 0.0.0.0)."""
        import hmac
        import os
        pw = os.environ.get("DASHBOARD_PASSWORD", "").strip()
        if not pw:
            return None
        auth = request.authorization
        if auth and auth.type == "basic" and hmac.compare_digest(auth.password or "", pw):
            return None
        return Response("travelbot: password required", 401, {"WWW-Authenticate": 'Basic realm="travelbot"'})

    @app.before_request
    def _reject_cross_site_posts():
        """CSRF guard for a localhost app that can spend money: a page on any other
        site could otherwise POST to /approvals/<id>/approve. Browsers send
        Sec-Fetch-Site / Origin on form posts; same-origin or no-browser requests pass."""
        if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
            return None
        origin = request.headers.get("Origin")
        if origin and origin != "null":
            # Origin is set by every browser on a form POST and cannot be spoofed by another
            # site: it must match this host exactly (port included — "same-site" from another
            # app on 127.0.0.1:<other port> is still foreign).
            from urllib.parse import urlsplit
            if urlsplit(origin).netloc.lower() != request.host.lower():
                log.warning("blocked cross-origin %s %s: Origin=%s Host=%s", request.method, request.path, origin, request.host)
                abort(403)
            return None
        sfs = request.headers.get("Sec-Fetch-Site")
        if sfs and sfs not in ("same-origin", "none"):
            log.warning("blocked cross-site %s %s: Sec-Fetch-Site=%s", request.method, request.path, sfs)
            abort(403)
        if origin == "null" and not sfs:
            # Opaque origin with no fetch metadata: can't prove it's ours. Modern browsers always send
            # Sec-Fetch-Site; this only bites ancient browsers, which can use curl/CLI instead.
            log.warning("blocked opaque-origin %s %s", request.method, request.path)
            abort(403)
        return None

    @app.before_request
    def _csp_nonce():
        import secrets
        request.csp_nonce = secrets.token_urlsafe(16)  # type: ignore[attr-defined]

    @app.after_request
    def _security_headers(resp):
        nonce = getattr(request, "csp_nonce", "")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        resp.headers.setdefault("Cache-Control", "no-store")
        resp.headers.setdefault("Content-Security-Policy",
            "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; object-src 'none'; "
            f"script-src 'nonce-{nonce}'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'")
        return resp

    @app.context_processor
    def _inject_nonce():
        return {"csp_nonce": getattr(request, "csp_nonce", "")}

    def env() -> Env:
        return state["env"]

    def reload_env() -> Env:
        state["env"] = Env()
        return state["env"]

    def cfg():
        return load_config(config_path, db)

    def base_ctx(page: str, **kw):
        c = cfg()
        st = env().status()
        connected = sum(1 for k, v in st.items() if v and k != "duffel_live")
        ctx = dict(page=page, v=__version__, cfg=c, status=st, city=city, env_exists=ENV_PATH.exists(),
                   connected=connected, launchers=launchers, pending_n=len(db.approvals("pending")) + len(db.approvals("held")),
                   today=date.today().isoformat())
        ctx.update(kw)
        return ctx

    # ── pages ────────────────────────────────────────────────────────────────
    @app.get("/")
    def overview():
        if not ENV_PATH.exists() and not request.args.get("skip"):
            return redirect(url_for("setup"))
        db.expire_approvals()
        deals = db.deals(14)
        top = sorted([d for d in db.deals(60, "fare")], key=lambda d: -(d.get("score") or 0))[:3]
        return render_template("index.html", **base_ctx("overview", stats=db.stats(), runs=db.last_runs(5), deals=deals, top=top,
                               google_blocked_at=db.kv_get("google_blocked_at"),
                               pending=db.approvals("pending") + db.approvals("held"), wallet=points.wallet_summary(cfg()),
                               now=datetime.now(timezone.utc)))

    @app.get("/deals")
    def deals():
        kind = request.args.get("kind") or None
        return render_template("index.html", **base_ctx("deals", deals=db.deals(200, kind), kind=kind))

    @app.get("/approvals")
    def approvals():
        db.expire_approvals()
        return render_template("index.html", **base_ctx("approvals", open=db.approvals("pending") + db.approvals("held"),
                               history=[a for a in db.approvals(None, 100) if a["status"] not in ("pending", "held")],
                               msg=request.args.get("msg")))

    @app.post("/approvals/<int:aid>/<decision>")
    def decide(aid: int, decision: str):
        res = AutoBuyer(db, cfg(), env()).decide(aid, "approve" if decision == "approve" else "skip")
        if res.get("ok"):
            msg = "Booked — PNR " + str(res.get("booking_reference")) if decision == "approve" else "Skipped."
        else:
            msg = "Could not " + decision + ": " + str(res.get("error"))
        return redirect(url_for("approvals", msg=msg))

    @app.get("/points")
    def points_page():
        c = cfg()
        awards = db.best_awards(300)
        plan = _points_plan(c, awards)
        q = {"origin": request.args.get("origin", "EWR"), "dest": request.args.get("dest", "LIS"),
             "date": request.args.get("date", (date.today() + timedelta(days=60)).isoformat()),
             "cabin": request.args.get("cabin", "business")}
        links = launchers.all_launchers(q["origin"], q["dest"], q["date"], q["cabin"]) if request.args.get("origin") else []
        from .sweetspots import playbook
        regions = sorted({d.get("region", "") for d in c["destinations"]})
        book = playbook(c, c["points"]["wallet"], list(c["origins"].keys()))
        return render_template("index.html", **base_ctx("points", wallet=points.wallet_summary(c), plan=plan, labels=points.CURRENCY_LABEL,
                               playbook=book, playbook_affordable=[r for r in book if r["affordable"]], regions=regions,
                               program_label=points.PROGRAM_LABEL, q=q, links=links, airports=sorted(AIRPORTS.keys()),
                               origins=list(c["origins"].keys()), dests=[d["code"] for d in c["destinations"]]))

    @app.post("/points/wallet")
    def save_wallet():
        c = cfg()
        new = {}
        for k in c["points"]["wallet"].keys():
            raw = (request.form.get(k) or "0").replace(",", "").strip()
            new[k] = int(float(raw)) if raw else 0
        db.kv_set("wallet_override", new)
        return redirect(url_for("points_page"))

    @app.get("/fares")
    def fares():
        c = cfg()
        rows = db.latest_fares(400)
        for r in rows:
            hist = db.fare_history(r["origin"], r["destination"], r["cabin"], int(c["anomaly"]["history_days"]))
            r["median"] = statistics.median(hist) if hist else None
            r["n"] = len(hist)
            r["pct"] = round(r["price"] / r["median"] * 100) if r["median"] else None
            d = distance_miles(r["origin"], r["destination"])
            r["cpm"] = round(r["price"] / d * 100, 1) if d else None
        origin = request.args.get("origin")
        if origin:
            rows = [r for r in rows if r["origin"] == origin]
        return render_template("index.html", **base_ctx("fares", google_blocked_at=db.kv_get("google_blocked_at"), rows=rows, origin=origin))

    @app.get("/rakuten")
    def rakuten():
        rows = db.rakuten_latest()
        for r in rows:
            h = db.rakuten_history(r["store"], 30)
            r["median"] = statistics.median(h) if h else None
        return render_template("index.html", **base_ctx("rakuten", rows=rows, balance=db.rakuten_balance_latest()))

    @app.get("/settings")
    def settings():
        return render_template("index.html", **base_ctx("settings", db_path=str(db.path), msg=request.args.get("msg"), env_path=str(ENV_PATH)))

    @app.post("/settings/autobuy")
    def save_autobuy():
        f = request.form
        over = {"enabled": f.get("enabled") == "on", "mode": "approve",  # instant stays YAML-only on purpose
                "trigger_tier": f.get("trigger_tier", "steal"), "max_price_usd": float(f.get("max_price_usd") or 650),
                "hold_first": f.get("hold_first") == "on"}
        db.kv_set("autobuy_override", over)
        return redirect(url_for("settings", msg="Saved."))

    @app.post("/settings/purge-demo")
    def purge_demo_route():
        from .scanner import purge_demo
        res = purge_demo(db)
        return redirect(url_for("settings", msg=f"Demo data removed: {res}"))

    @app.post("/settings/test-alert")
    def test_alert():
        res = Notifier(env(), cfg()).notify("🧪 travelbot test", "Dashboard test alert.", urgent=True)
        sent = [k for k, v in res.items() if v]
        return redirect(url_for("settings", msg=("Test sent via " + ", ".join(sent)) if sent else "No channel delivered. Check Setup."))

    # ── setup wizard ─────────────────────────────────────────────────────────
    @app.get("/setup")
    def setup():
        current = read_env_file()
        shown = {k: (_mask(current.get(k, "")) if k in SECRET_KEYS else current.get(k, "")) for k in SETUP_KEYS}
        return render_template("index.html", **base_ctx("setup", sections=SETUP_SECTIONS, shown=shown, has=({k: bool(current.get(k)) for k in SETUP_KEYS}),
                               msg=request.args.get("msg"), snippet=POINTSYEAH_SNIPPET, first_run=not ENV_PATH.exists()))

    @app.post("/setup")
    def setup_save():
        current = read_env_file()
        values: dict[str, str] = {}
        for k in SETUP_KEYS:
            v = (request.form.get(k) or "").strip()
            if k in SECRET_KEYS and (v == "" or set(v) <= {"•"} or v.startswith("••••")):
                v = current.get(k, "")  # untouched masked field keeps the existing secret
            values[k] = v
        write_env_file(values)
        reload_env()
        return redirect(url_for("setup", msg="Saved. Connections updated below."))

    @app.post("/setup/telegram-chat-id")
    def setup_chat_id():
        token = (request.form.get("TELEGRAM_BOT_TOKEN") or "").strip()
        current = read_env_file()
        if not token or set(token) <= {"•"} or token.startswith("••••"):
            token = current.get("TELEGRAM_BOT_TOKEN", "")
        if not token:
            return redirect(url_for("setup", msg="Enter your Telegram bot token first."))
        try:
            import requests
            upd = requests.post(f"https://api.telegram.org/bot{token}/getUpdates", json={"timeout": 0}, timeout=15).json()
            cid = None
            for u in reversed(upd.get("result", [])):
                m = u.get("message") or u.get("edited_message")
                if m:
                    cid = str(m["chat"]["id"])
                    break
            if not cid:
                return redirect(url_for("setup", msg="No message found yet. Open Telegram, send your bot “hi”, then try again."))
            write_env_file({"TELEGRAM_BOT_TOKEN": token, "TELEGRAM_CHAT_ID": cid})
            reload_env()
            requests.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": cid, "text": "👋 travelbot connected."}, timeout=15)
            return redirect(url_for("setup", msg=f"Telegram connected (chat id {cid})."))
        except Exception as e:
            return redirect(url_for("setup", msg=f"Telegram check failed: {type(e).__name__}"))

    @app.get("/help")
    def help_page():
        return render_template("index.html", **base_ctx("help"))

    @app.post("/scan")
    def scan_now():
        c = cfg()
        demo = request.form.get("demo") == "1"
        e = env()

        def run():
            from .scanner import Scanner, run_demo
            if demo:
                run_demo(DB(db.path), c, notify=False, env=e)
            else:
                Scanner(DB(db.path), c, e).run()
        threading.Thread(target=run, daemon=True).start()
        return redirect(url_for("overview", skip=1))

    # ── JSON API ─────────────────────────────────────────────────────────────
    @app.get("/api/stats")
    def api_stats():
        return jsonify(db.stats())

    @app.get("/api/deals")
    def api_deals():
        return jsonify(db.deals(int(request.args.get("n", 100)), request.args.get("kind")))

    @app.get("/api/series")
    def api_series():
        o, d, cab = request.args["origin"], request.args["dest"], request.args.get("cabin", "economy")
        return jsonify(db.route_series(o, d, cab, int(request.args.get("days", 60))))

    @app.get("/api/routes")
    def api_routes():
        return jsonify(db.rows("SELECT origin, destination, cabin, COUNT(*) n, MIN(price) lo, AVG(price) avg FROM fares GROUP BY 1,2,3 ORDER BY 1,2,3"))

    @app.get("/api/launchers")
    def api_launchers():
        a = request.args
        return jsonify([l.__dict__ for l in launchers.all_launchers(a["origin"], a["dest"], a["date"], a.get("cabin", "economy"))])

    return app


def _points_plan(cfg: dict, awards: list[dict]) -> dict:
    """For each currency: what the current award inventory lets you book right now."""
    wallet = cfg["points"]["wallet"]
    base = cfg["points"]["baseline_cpp"]
    fundable, stretch = [], []
    seen = set()
    for a in awards:
        key = (a["origin"], a["destination"], a["depart_date"], a["cabin"], a["program"])
        if key in seen:
            continue
        seen.add(key)
        opts = points.funding_options(a["program"], a["miles"], wallet, base)
        row = dict(a, options=[o.__dict__ for o in opts[:3]], best=(opts[0].__dict__ if opts else None),
                   label=points.PROGRAM_LABEL.get(a["program"], a["program"]))
        if opts and opts[0].covers:
            b = opts[0]
            row["transfer_line"] = (f"Transfer {b.points_needed:,} {b.label} → {row['label']}"
                                    + (f" ({b.ratio:g}:1)" if b.ratio != 1.0 else "")
                                    + (f", {int((b.bonus-1)*100)}% bonus" if b.bonus != 1.0 else "")
                                    + f"; leaves {b.have - b.points_needed:,} {b.label}.")
            fundable.append(row)
        elif opts and opts[0].have > 0:
            row["gap"] = opts[0].points_needed - opts[0].have
            stretch.append(row)
    fundable.sort(key=lambda r: -(r.get("cpp") or 0))
    stretch.sort(key=lambda r: r["gap"])
    total_pts = sum(int(v or 0) for v in wallet.values())
    return {"fundable": fundable[:40], "stretch": stretch[:20], "total_points": total_pts,
            "floor_value": round(sum(int(wallet.get(k, 0) or 0) * float(base.get(k, 1.0)) / 100 for k in wallet), 2)}
