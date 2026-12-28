"""Scan orchestration: pick routes/dates → fetch fares & awards → record →
evaluate anomalies → log deals → notify → propose purchases → Rakuten."""

from __future__ import annotations

import logging
import random
from datetime import date, timedelta
from typing import Any, Callable, Iterable

from . import points
from .alerts import Notifier
from .anomaly import TIER_RANK, evaluate, evaluate_rakuten
from .autobuy import AutoBuyer
from .config import ENV, Env
from .db import DB, utcnow
from .scoring import award_summary, fare_summary, score
from .sources import google_flights, pointsyeah
from .sources.base import AwardQuote, FareQuote
from .sources.rakuten import RakutenRate, fetch_balance_via_imap, fetch_store_rate

log = logging.getLogger(__name__)


# ── date rotation ─────────────────────────────────────────────────────────────
def pick_dates(cfg: dict, run_seed: int, n: int | None = None) -> list[str]:
    """Deterministic-per-run spread across the window so coverage rotates."""
    s = cfg["scan"]
    lo, hi = int(s["days_ahead_min"]), int(s["days_ahead_max"])
    n = n or int(s["dates_per_route_per_run"])
    rng = random.Random(run_seed)
    span = hi - lo
    out = []
    for i in range(n):
        # stratified: one date per bucket, jittered
        b0 = lo + span * i // n
        b1 = lo + span * (i + 1) // n
        out.append((date.today() + timedelta(days=rng.randint(b0, max(b0, b1 - 1)))).isoformat())
    return sorted(set(out))


def route_list(cfg: dict) -> list[tuple[str, str]]:
    return [(o, d) for o in cfg["origins"].keys() for d in (x["code"] for x in cfg["destinations"])]


# ── main scanner ─────────────────────────────────────────────────────────────
class Scanner:
    def __init__(self, db: DB, cfg: dict, env: Env | None = None, notifier: Notifier | None = None,
                 fare_fetcher: Callable[..., list[FareQuote]] | None = None,
                 award_fetcher: Callable[..., list[AwardQuote]] | None = None,
                 rakuten_fetcher: Callable[[str, str], RakutenRate] | None = None,
                 notify: bool = True, demo: bool = False):
        self.db, self.cfg, self.env = db, cfg, env or ENV
        self.notifier = notifier or Notifier(self.env, cfg)
        self.buyer = AutoBuyer(db, cfg, self.env, self.notifier)
        self.fare_fetcher = fare_fetcher or self._default_fare_fetcher
        self.award_fetcher = award_fetcher or self._default_award_fetcher
        self.rakuten_fetcher = rakuten_fetcher or fetch_store_rate
        self.notify = notify
        self.demo = demo
        self.errors: list[str] = []

    # default fetchers ---------------------------------------------------------
    def _default_fare_fetcher(self, pairs: Iterable[tuple[str, str, str, str]]) -> list[FareQuote]:
        s = self.cfg["scan"]
        pairs = list(pairs)
        out: list[FareQuote] = []
        # 1) Google Flights (free, no key). Polite: a small, rotating slice of the watchlist per
        #    scan so we never burst. Stops cleanly if Google serves a verification/CAPTCHA page.
        blocked_at = self.db.kv_get("google_blocked_at")
        backoff_h = float(s.get("google_backoff_hours", 3))
        if blocked_at and s.get("google_flights", True):
            from datetime import datetime as _dt, timezone as _tz
            try:
                age_h = (_dt.now(_tz.utc) - _dt.fromisoformat(blocked_at)).total_seconds() / 3600
            except Exception:
                age_h = backoff_h
            if age_h < backoff_h:
                log.info("google flights: backing off (%0.1fh since verification page, waiting %0.0fh)", age_h, backoff_h)
                self.errors.append(f"google_flights: backing off until {backoff_h:.0f}h after the last verification page ({age_h:.1f}h ago)")
                s = dict(s, google_flights=False)
        if s.get("google_flights", True):
            budget = int(s.get("google_max_requests_per_run", 80))
            cursor = int(self.db.kv_get("google_cursor", 0)) % max(len(pairs), 1)
            slice_ = (pairs[cursor:] + pairs[:cursor])[:budget]
            self.db.kv_set("google_cursor", (cursor + len(slice_)) % max(len(pairs), 1))
            try:
                out.extend(google_flights.scan_many(slice_, stagger=float(s.get("stagger_seconds", 3.0)), max_stops=s.get("max_stops", 1)))
            except google_flights.GoogleBlocked as e:
                out.extend(getattr(e, "partial", []) or [])
                log.warning(str(e))
                self.errors.append(f"google_flights: {e}")
                self.db.kv_set("google_blocked_at", utcnow())
        # 2) Travelpayouts / Aviasales cached data (free key; works from cloud IPs). Economy only.
        if self.env.travelpayouts_token:
            try:
                from .sources.travelpayouts import Travelpayouts
                tp = Travelpayouts(self.env.travelpayouts_token)
                routes = sorted({(o, d) for o, d, _, _ in pairs})
                months = sorted({dt[:7] for _, _, dt, _ in pairs})
                out.extend(tp.scan_routes(routes, months, int(s.get("travelpayouts_max_calls_per_run", 400))))
            except Exception as e:
                log.warning("travelpayouts unavailable: %s", e)
                self.errors.append(f"travelpayouts: {e}")
        return out

    def _default_award_fetcher(self, routes: list[tuple[str, str]], start: str, end: str) -> list[AwardQuote]:
        out: list[AwardQuote] = []
        s = self.cfg["scan"]
        # FREE path: PointsYeah (live, slow) — priority routes first, then rotate the rest.
        if self.env.pointsyeah_refresh_token:
            try:
                from .sources.pointsyeah import PointsYeah
                py = PointsYeah(self.env.pointsyeah_refresh_token)
                try:
                    out.extend(py.scan_routes(self.award_route_order(routes), start, self.cfg["cabins"],
                                              int(s.get("pointsyeah_max_searches_per_run", 6))))
                finally:
                    py.close()
            except Exception as e:
                log.warning("pointsyeah unavailable: %s", e)
                self.errors.append(f"pointsyeah: {e}")
        # PAID path: Seats.aero cached API (fast, broad) — only if a key is present.
        if self.env.seats_aero_key:
            try:
                from .sources.seats_aero import SeatsAero
                sa = SeatsAero(self.env.seats_aero_key)
                out.extend(sa.scan_routes(routes, start, end, self.cfg["cabins"], int(s.get("seats_aero_max_calls_per_run", 150))))
            except Exception as e:
                log.warning("seats.aero unavailable: %s", e)
                self.errors.append(f"seats.aero: {e}")
        return out

    def award_route_order(self, routes: list[tuple[str, str]]) -> list[tuple[str, str]]:
        """Priority routes first, then the rest rotated by a persistent cursor so every route gets its turn."""
        prio = []
        for r in self.cfg["scan"].get("award_priority_routes", []) or []:
            o, _, d = r.upper().partition("-")
            if (o, d) in routes:
                prio.append((o, d))
        rest = [r for r in routes if r not in prio]
        cursor = int(self.db.kv_get("award_cursor", 0)) % max(len(rest), 1)
        rotated = rest[cursor:] + rest[:cursor]
        self.db.kv_set("award_cursor", cursor + int(self.cfg["scan"].get("pointsyeah_max_searches_per_run", 6)))
        return prio + rotated

    # run -----------------------------------------------------------------------
    def run(self, fares: bool = True, awards: bool = True, rakuten: bool = True, dates: list[str] | None = None,
            routes: list[tuple[str, str]] | None = None) -> dict[str, Any]:
        lock = _acquire_scan_lock(self.db.path)
        if lock is None:
            return {"skipped": "another scan is already running", "errors": []}
        try:
            return self._run(fares, awards, rakuten, dates, routes)
        finally:
            _release_scan_lock(lock)

    def _run(self, fares: bool, awards: bool, rakuten: bool, dates: list[str] | None,
             routes: list[tuple[str, str]] | None) -> dict[str, Any]:
        run_id = self.db.start_run()
        self.db.expire_approvals()
        n_f = n_a = n_d = 0
        routes = routes or route_list(self.cfg)
        dates = dates or pick_dates(self.cfg, run_id)
        try:
            if fares:
                pairs = [(o, d, dt, cab) for (o, d) in routes for dt in dates for cab in self.cfg["cabins"]]
                quotes = self.fare_fetcher(pairs)
                n_f = len(quotes)
                n_d += self.ingest_fares(quotes)
            if awards:
                start, end = dates[0], dates[-1] if len(dates) > 1 else (date.fromisoformat(dates[0]) + timedelta(days=30)).isoformat()
                aq = self.award_fetcher(routes, start, end)
                n_a = len(aq)
                n_d += self.ingest_awards(aq)
            if rakuten and self.cfg.get("rakuten", {}).get("enabled"):
                n_d += self.scan_rakuten()
        except Exception as e:
            log.exception("scan error")
            self.errors.append(str(e))
        self.db.finish_run(run_id, fares_seen=n_f, awards_seen=n_a, deals_found=n_d, errors="\n".join(self.errors) or None)
        return {"run_id": run_id, "fares": n_f, "awards": n_a, "deals": n_d, "errors": self.errors}

    # fares -----------------------------------------------------------------------
    def ingest_fares(self, quotes: list[FareQuote]) -> int:
        a = self.cfg["anomaly"]
        found = 0
        for q in quotes:
            history = self.db.fare_history(q.origin, q.destination, q.cabin, int(a["history_days"]))
            self.db.record_fare(origin=q.origin, destination=q.destination, depart_date=q.depart_date, cabin=q.cabin,
                                price=q.price, currency=q.currency, airline=q.airline, stops=q.stops,
                                duration_min=q.duration_min, source=q.source, offer_id=q.offer_id or None,
                                booking_url=q.booking_url or None)
            v = evaluate(q.price, history, q.origin, q.destination, q.cabin, self.cfg)
            if not v.is_deal:
                continue
            key = f"fare|{q.origin}|{q.destination}|{q.depart_date}|{q.cabin}|{int(q.price)}"
            if self.db.recent_deal(key, int(self.cfg["alerts"]["dedupe_hours"])):
                continue
            summary = fare_summary(q.origin, q.destination, q.depart_date, q.cabin, q.price, q.airline, q.stops, v)
            sc = score(q.price, v, q.origin, self.cfg)
            deal_id = self.db.record_deal(kind="fare", tier=v.tier, origin=q.origin, destination=q.destination,
                                          depart_date=q.depart_date, cabin=q.cabin, price=q.price, baseline=v.baseline,
                                          ratio=v.ratio, z=v.z, score=sc, summary=summary, dedupe_key=key,
                                          details={"demo": self.demo, "reasons": v.reasons, "airline": q.airline, "stops": q.stops,
                                                   "booking_url": q.booking_url, "cents_per_mile": v.cents_per_mile,
                                                   "origin_group": _group(self.cfg, q.origin),
                                                   "pointsyeah_url": pointsyeah.deep_link(q.origin, q.destination, q.depart_date, q.cabin.title())})
            found += 1
            self._notify_fare(deal_id, q, v, summary)
            if self.buyer.qualifies(v.tier, q.price, q.cabin):
                try:
                    self.buyer.propose(deal_id, q, v.tier, summary)
                except Exception as e:
                    log.exception("propose failed")
                    self.errors.append(f"propose: {e}")
        return found

    def _notify_fare(self, deal_id: int, q: FareQuote, v, summary: str) -> None:
        if not self.notify:
            return
        min_tier = self.cfg["alerts"].get("min_tier_to_notify", "deal")
        if TIER_RANK[v.tier] < TIER_RANK[min_tier]:
            return
        # If auto-buy will propose, that message carries the buttons; avoid double-pinging.
        if self.buyer.qualifies(v.tier, q.price, q.cabin):
            return
        title = {"mistake": "🚨 Possible mistake fare", "steal": "🔥 Steal", "deal": "✅ Deal"}[v.tier]
        res = self.notifier.notify(title, summary + ("\n" + "; ".join(v.reasons) if v.reasons else ""),
                                   urgent=(v.tier == "mistake"), link=q.booking_url)
        if any(res.values()):
            self.db.mark_notified(deal_id)

    # awards ----------------------------------------------------------------------
    def ingest_awards(self, quotes: list[AwardQuote]) -> int:
        found = 0
        for q in quotes:
            cash = self._cash_reference(q.origin, q.destination, q.cabin, q.depart_date)
            rec = points.recommend(cash, q.miles, q.taxes_usd, q.program, self.cfg)
            self.db.record_award(origin=q.origin, destination=q.destination, depart_date=q.depart_date, cabin=q.cabin,
                                 program=q.program, miles=q.miles, taxes_usd=q.taxes_usd, seats=q.seats,
                                 direct=int(q.direct), airlines=q.airlines, source=q.source, cash_equiv=cash, cpp=rec.cpp)
            if rec.verdict not in ("BOOK_AWARD", "UNFUNDED_BUT_GREAT"):
                continue
            key = f"award|{q.origin}|{q.destination}|{q.depart_date}|{q.cabin}|{q.program}|{q.miles}"
            if self.db.recent_deal(key, int(self.cfg["alerts"]["dedupe_hours"])):
                continue
            label = points.PROGRAM_LABEL.get(q.program, q.program)
            summary = award_summary(q.origin, q.destination, q.depart_date, q.cabin, label, q.miles, q.taxes_usd, rec.cpp, rec.explanation)
            deal_id = self.db.record_deal(kind="award", tier="great_redemption", origin=q.origin, destination=q.destination,
                                          depart_date=q.depart_date, cabin=q.cabin, price=q.miles, baseline=cash,
                                          ratio=None, z=None, score=(rec.cpp or 0) * 10 * _w(self.cfg, q.origin),
                                          summary=summary, dedupe_key=key,
                                          details={"demo": self.demo, "program": q.program, "cpp": rec.cpp, "verdict": rec.verdict,
                                                   "funding": [o.__dict__ for o in rec.options[:3]], "seats": q.seats, "direct": q.direct,
                                                   "source": q.source, "pointsyeah_url": pointsyeah.deep_link(q.origin, q.destination, q.depart_date, q.cabin.title()),
                                                   "seats_aero_url": pointsyeah.seats_aero_free_link(q.origin, q.destination, q.depart_date)})
            found += 1
            # Notify when you can fund it, or when it's so good it's worth buying/transferring for.
            best_base = rec.best_option.baseline_cpp if rec.best_option else 1.0
            worth_ping = rec.verdict == "BOOK_AWARD" or (rec.cpp or 0) >= best_base * float(self.cfg["points"]["great_redemption_multiplier"]) * 2
            if self.notify and self.cfg["alerts"].get("award_alerts", True) and worth_ping:
                res = self.notifier.notify("💎 Great award", summary, urgent=False)
                if any(res.values()):
                    self.db.mark_notified(deal_id)
        return found

    def _cash_reference(self, origin: str, dest: str, cabin: str, depart_date: str) -> float | None:
        r = self.db.one(
            """SELECT price FROM fares WHERE origin=? AND destination=? AND cabin=? AND depart_date=?
               ORDER BY observed_at DESC LIMIT 1""", (origin, dest, cabin, depart_date))
        if r:
            return float(r["price"])
        hist = self.db.fare_history(origin, dest, cabin, 45)
        if hist:
            hist.sort()
            return float(hist[len(hist) // 2])
        return None

    # rakuten ----------------------------------------------------------------------
    def scan_rakuten(self) -> int:
        rk = self.cfg["rakuten"]
        found = 0
        for st in rk.get("stores", []):
            rate = self.rakuten_fetcher(st["slug"], st.get("label", st["slug"]))
            hist = self.db.rakuten_history(st["slug"], 30)
            self.db.record_rakuten_rate(store=st["slug"], label=rate.label, rate_pct=rate.rate_pct,
                                        rate_text=(rate.rate_text + " (demo)") if self.demo else rate.rate_text, ok=int(rate.ok))
            if rate.rate_pct is None:
                continue
            hit, why = evaluate_rakuten(rate.rate_pct, hist, float(st.get("alert_at_pct", 999)), float(rk.get("spike_multiplier", 2.0)))
            if not hit:
                continue
            key = f"rakuten|{st['slug']}|{rate.rate_pct:g}"
            if self.db.recent_deal(key, 24):
                continue
            summary = f"🛍 Rakuten {rate.label}: {rate.rate_text} — {why}"
            deal_id = self.db.record_deal(kind="rakuten", tier="rate_spike", price=rate.rate_pct, summary=summary, dedupe_key=key,
                                          details={"demo": self.demo, "store": st["slug"], "url": f"https://www.rakuten.com/{st['slug']}"})
            found += 1
            if self.notify:
                res = self.notifier.notify("🛍 Rakuten rate spike", summary, link=f"https://www.rakuten.com/{st['slug']}")
                if any(res.values()):
                    self.db.mark_notified(deal_id)
        # balance (optional)
        if self.env.rakuten_imap_user and self.env.rakuten_imap_password:
            try:
                b = fetch_balance_via_imap(self.env.rakuten_imap_user, self.env.rakuten_imap_password)
                self.db.insert("rakuten_balance", {"observed_at": utcnow(),
                                                   "pending_usd": b.get("pending_usd"), "lifetime_usd": b.get("lifetime_usd"),
                                                   "last_payment_usd": b.get("last_payment_usd"),
                                                   "last_payment_date": b.get("last_payment_date"), "raw": str(b)})
            except Exception as e:
                log.info("rakuten imap: %s", e)
                self.errors.append(f"rakuten imap: {e}")
        return found


def last_scan_age_minutes(db: DB) -> float | None:
    r = db.one("SELECT started_at FROM runs ORDER BY id DESC LIMIT 1")
    if not r:
        return None
    from datetime import datetime as _dt, timezone as _tz
    return (_dt.now(_tz.utc) - _dt.fromisoformat(r["started_at"])).total_seconds() / 60


def _acquire_scan_lock(db_path):
    """One scan at a time per database (dashboard 'Scan now' vs. the loop)."""
    import fcntl
    from pathlib import Path
    f = open(Path(str(db_path) + ".scan.lock"), "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def _release_scan_lock(f) -> None:
    import fcntl
    try:
        fcntl.flock(f, fcntl.LOCK_UN)
        f.close()
    except Exception:
        pass


def _w(cfg: dict, origin: str) -> float:
    return float(cfg["origins"].get(origin, {}).get("weight", 1.0))


def _group(cfg: dict, origin: str) -> str:
    for g, members in (cfg.get("origin_groups") or {}).items():
        if origin in members:
            return g
    return origin


# ── demo data (no network) ────────────────────────────────────────────────────
def demo_fare_fetcher(seed: int = 7) -> Callable[[Iterable[tuple[str, str, str, str]]], list[FareQuote]]:
    """Synthetic fares with realistic baselines + a few planted anomalies."""
    from .airports import distance_miles
    rng = random.Random(seed)
    planted = {("EWR", "LIS", "economy"): 0.28, ("LAX", "NRT", "business"): 0.42, ("PHL", "DUB", "economy"): 0.62,
               ("JFK", "CDG", "economy"): 0.45}
    airlines = ["United", "Delta", "American", "JetBlue", "TAP", "Lufthansa", "ANA", "Aer Lingus", "Air France"]

    def fetch(pairs: Iterable[tuple[str, str, str, str]]) -> list[FareQuote]:
        out = []
        for o, d, dt, cab in pairs:
            dist = distance_miles(o, d) or 3000
            base = dist * (0.11 if cab == "economy" else 0.42) + (60 if cab == "economy" else 250)
            price = base * rng.uniform(0.85, 1.25)
            if (o, d, cab) in planted and rng.random() < 0.5:
                price = base * planted[(o, d, cab)]
            out.append(FareQuote(o, d, dt, cab, round(price), "USD", rng.choice(airlines), rng.choice([0, 1, 1]),
                                 int(dist / 8.5), "demo", booking_url=google_flights._booking_url(o, d, dt, cab)))
        return out
    return fetch


def demo_award_fetcher(routes: list[tuple[str, str]], start: str, end: str) -> list[AwardQuote]:
    rng = random.Random(11)
    progs = ["united", "aeroplan", "lifemiles", "flyingblue", "virgin_atlantic", "american", "avios", "krisflyer"]
    out = []
    for o, d in routes:
        if rng.random() < 0.35:
            cab = rng.choice(["economy", "business"])
            miles = rng.choice([22000, 30000, 35000, 45000, 55000, 60000, 70000, 88000]) if cab == "business" else rng.choice([12500, 15000, 20000, 25000, 30000])
            out.append(AwardQuote(o, d, start, cab, rng.choice(progs), miles, round(rng.uniform(5.6, 180), 2), rng.randint(1, 4), rng.random() < 0.5, "UA,LH", "demo"))
    return out


def run_demo(db: DB, cfg: dict, seed: int = 7, notify: bool = False, baseline_passes: int = 6, env: Env | None = None,
             routes: list[tuple[str, str]] | None = None, **run_kw: Any) -> dict[str, Any]:
    """Demo on synthetic data. A brand-new DB has no history, so the relative
    anomaly signal can't fire; seed `baseline_passes` quiet passes first so the
    final pass surfaces deals and approvals the way a week-old install would."""
    if int(db.kv_get("demo_seeded", 0)) < baseline_passes:
        for i in range(baseline_passes):
            Scanner(db, cfg, env, fare_fetcher=demo_fare_fetcher(seed=seed * 100 + i), award_fetcher=demo_award_fetcher,
                    rakuten_fetcher=demo_rakuten_fetcher, notify=False, demo=True).run(routes=routes, **run_kw)
        db.kv_set("demo_seeded", baseline_passes)
    sc = Scanner(db, cfg, env, fare_fetcher=demo_fare_fetcher(seed=seed), award_fetcher=demo_award_fetcher,
                 rakuten_fetcher=demo_rakuten_fetcher, notify=notify, demo=True)
    res = sc.run(routes=routes, **run_kw)
    res["demo"] = True
    return res


def purge_demo(db: DB) -> dict[str, int]:
    """Remove everything a demo scan wrote, leaving real observations untouched."""
    out: dict[str, int] = {}
    with db.tx() as c:
        out["approvals"] = c.execute("DELETE FROM approvals WHERE deal_id IN (SELECT id FROM deals WHERE details LIKE '%\"demo\": true%')").rowcount
        out["deals"] = c.execute("DELETE FROM deals WHERE details LIKE '%\"demo\": true%'").rowcount
        out["fares"] = c.execute("DELETE FROM fares WHERE source='demo'").rowcount
        out["awards"] = c.execute("DELETE FROM awards WHERE source='demo'").rowcount
        out["rakuten_rates"] = c.execute("DELETE FROM rakuten_rates WHERE rate_text LIKE '% (demo)'").rowcount
        c.execute("DELETE FROM kv WHERE k='demo_seeded'")
    return out


def demo_rakuten_fetcher(slug: str, label: str) -> RakutenRate:
    rng = random.Random(hash(slug) % 1000)
    rate = rng.choice([1, 2, 2, 3, 4, 5, 6, 8, 10, 12])
    return RakutenRate(slug, label, float(rate), f"{rate}% Cash Back")
