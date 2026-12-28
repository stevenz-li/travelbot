from datetime import date

from travelbot.scanner import (Scanner, demo_award_fetcher, demo_fare_fetcher, demo_rakuten_fetcher, pick_dates, route_list)
from travelbot.sources.base import AwardQuote, FareQuote
from travelbot.sources.rakuten import RakutenRate


def _scanner(db, cfg, env, notifier, **kw):
    return Scanner(db, cfg, env, notifier, fare_fetcher=demo_fare_fetcher(seed=3), award_fetcher=demo_award_fetcher,
                   rakuten_fetcher=demo_rakuten_fetcher, notify=False, **kw)


def test_pick_dates_in_window_and_future(cfg):
    for seed in range(1, 20):
        ds = pick_dates(cfg, seed)
        assert 1 <= len(ds) <= cfg["scan"]["dates_per_route_per_run"]
        for d in ds:
            delta = (date.fromisoformat(d) - date.today()).days
            assert cfg["scan"]["days_ahead_min"] <= delta <= cfg["scan"]["days_ahead_max"]
        assert ds == sorted(ds)


def test_pick_dates_single(cfg):
    assert len(pick_dates(cfg, 1, n=1)) == 1


def test_route_list(cfg):
    rl = route_list(cfg)
    assert len(rl) == len(cfg["origins"]) * len(cfg["destinations"]) and ("EWR", "LIS") in rl


def test_end_to_end_demo(db, cfg, env, notifier):
    sc = _scanner(db, cfg, env, notifier)
    res = sc.run()
    assert res["errors"] == []
    assert res["fares"] > 0 and res["awards"] > 0
    assert db.stats()["fares"] == res["fares"]
    # build history so relative anomalies (planted in the demo data) can fire
    for i in range(7):
        Scanner(db, cfg, env, notifier, fare_fetcher=demo_fare_fetcher(seed=10 + i), award_fetcher=demo_award_fetcher,
                rakuten_fetcher=demo_rakuten_fetcher, notify=False).run()
    s = db.stats()
    assert s["deals"] >= 1
    # approvals created for steals/mistakes under the cap, noise caps respected
    pend = db.approvals("pending", 500)
    assert 1 <= len(pend) <= cfg["autobuy"]["max_proposals_per_run"] * 8  # 8 runs
    per_route = {}
    for a in pend:
        k = (a["origin"], a["destination"], a["cabin"])
        per_route[k] = per_route.get(k, 0) + 1
    assert max(per_route.values()) <= cfg["autobuy"]["max_pending_per_route"]
    assert db.last_runs(8)[-1]["deals_found"] == res["deals"]
    # rakuten rates recorded for every configured store
    assert len(db.rakuten_latest()) == len(cfg["rakuten"]["stores"])


def test_run_with_single_date_and_route(db, cfg, env, notifier):
    sc = _scanner(db, cfg, env, notifier)
    res = sc.run(dates=["2027-06-01"], routes=[("EWR", "LIS")], rakuten=False)
    assert res["errors"] == [] and res["fares"] == len(cfg["cabins"])


def test_dedupe_prevents_double_deals(db, cfg, env, notifier):
    sc = _scanner(db, cfg, env, notifier)
    q = FareQuote("EWR", "LIS", "2027-05-05", "economy", 60, source="t")  # 1.8¢/mi < 2.2 floor → mistake
    assert sc.ingest_fares([q]) == 1
    assert sc.ingest_fares([q]) == 0
    assert db.stats()["deals"] == 1


def test_fare_notification_goes_out_when_not_proposing(db, cfg_copy, env, notifier):
    cfg_copy["autobuy"]["enabled"] = False
    sc = Scanner(db, cfg_copy, env, notifier, notify=True)
    sc.ingest_fares([FareQuote("EWR", "LIS", "2027-05-05", "economy", 60, source="t")])
    assert notifier.sent and notifier.sent[0]["urgent"] and "MISTAKE" in notifier.sent[0]["text"]
    assert db.deals(1)[0]["notified_at"]


def test_fare_notification_suppressed_when_autobuy_proposes(db, cfg, env, notifier):
    sc = Scanner(db, cfg, env, notifier, notify=True)
    sc.ingest_fares([FareQuote("EWR", "LIS", "2027-05-05", "economy", 60, source="t")])
    # only the proposal message (from AutoBuyer) should be sent, not a duplicate deal ping
    titles = [m["title"] for m in notifier.sent]
    assert len(titles) == 1 and "Deal found" in titles[0]


def test_award_ingest_and_cash_reference(db, cfg_copy, env, notifier):
    cfg_copy["points"]["wallet"]["chase_ur"] = 100000
    sc = Scanner(db, cfg_copy, env, notifier, notify=True)
    sc.ingest_fares([FareQuote("EWR", "LIS", "2027-05-05", "business", 2500, source="t")])
    n = sc.ingest_awards([AwardQuote("EWR", "LIS", "2027-05-05", "business", "united", 40000, 50.0, 2, True)])
    assert n == 1
    d = db.deals(1, "award")[0]
    assert d["details"]["verdict"] == "BOOK_AWARD" and d["details"]["pointsyeah_url"]
    assert any(m["title"].startswith("💎") for m in notifier.sent)
    # median fallback when no same-date fare
    assert sc._cash_reference("EWR", "LIS", "business", "2027-09-09") == 2500
    assert sc._cash_reference("LAX", "SYD", "business", "2027-09-09") is None


def test_award_no_alert_when_not_great(db, cfg, env, notifier):
    sc = Scanner(db, cfg, env, notifier, notify=True)
    sc.ingest_fares([FareQuote("EWR", "LIS", "2027-05-05", "business", 800, source="t")])
    assert sc.ingest_awards([AwardQuote("EWR", "LIS", "2027-05-05", "business", "united", 80000, 50.0, 2, True)]) == 0
    assert db.stats()["awards"] == 1


def test_award_route_order_rotates(db, cfg, env, notifier):
    sc = _scanner(db, cfg, env, notifier)
    routes = route_list(cfg)
    first = sc.award_route_order(routes)
    assert set(first) == set(routes) and len(first) == len(routes)
    prio = [tuple(r.split("-")) for r in cfg["scan"]["award_priority_routes"]]
    assert first[: len(prio)] == prio
    second = sc.award_route_order(routes)
    assert second[len(prio)] != first[len(prio)]
    # cursor must wrap, never grow unbounded past len(rest)
    for _ in range(100):
        sc.award_route_order(routes)
    assert set(sc.award_route_order(routes)) == set(routes)


def test_rakuten_spike_alert(db, cfg, env, notifier):
    def fetch(slug, label):
        return RakutenRate(slug, label, 12.0 if slug == "expedia.com" else 1.0, "x")
    sc = Scanner(db, cfg, env, notifier, rakuten_fetcher=fetch, notify=True)
    assert sc.scan_rakuten() == 1
    assert sc.scan_rakuten() == 0  # deduped 24h
    assert any("Rakuten" in m["title"] for m in notifier.sent)


def test_rakuten_rate_not_found_recorded(db, cfg, env, notifier):
    sc = Scanner(db, cfg, env, notifier, rakuten_fetcher=lambda s, l: RakutenRate(s, l, None, "rate not found", ok=False), notify=False)
    assert sc.scan_rakuten() == 0
    assert all(r["ok"] == 0 for r in db.rakuten_latest())


def test_fetcher_exception_is_recorded(db, cfg, env, notifier):
    def boom(pairs):
        raise RuntimeError("network")
    sc = Scanner(db, cfg, env, notifier, fare_fetcher=boom, notify=False)
    res = sc.run(awards=False, rakuten=False)
    assert res["errors"] == ["network"] and db.last_runs(1)[0]["errors"] == "network"


def test_default_award_fetcher_without_sources(db, cfg, env, notifier):
    sc = Scanner(db, cfg, env, notifier, notify=False)
    assert sc._default_award_fetcher([("EWR", "LIS")], "2027-01-01", "2027-02-01") == []


def test_purge_demo_removes_only_demo_rows(db, cfg):
    from travelbot.scanner import Scanner, demo_award_fetcher, demo_fare_fetcher, demo_rakuten_fetcher, purge_demo, run_demo
    from travelbot.sources.base import FareQuote
    run_demo(db, cfg, notify=False, baseline_passes=2, routes=[("EWR", "LIS")])
    # one real observation
    Scanner(db, cfg, fare_fetcher=lambda pairs: [FareQuote("EWR", "LIS", "2027-03-01", "economy", 500.0, source="google_flights")],
            award_fetcher=lambda r, s, e: [], rakuten_fetcher=demo_rakuten_fetcher, notify=False).run(routes=[("EWR", "LIS")], rakuten=False)
    assert db.one("SELECT COUNT(*) n FROM fares WHERE source='demo'")["n"] > 0
    res = purge_demo(db)
    assert res["fares"] > 0
    assert db.one("SELECT COUNT(*) n FROM fares WHERE source='demo'")["n"] == 0
    assert db.one("SELECT COUNT(*) n FROM fares WHERE source='google_flights'")["n"] == 1
    assert db.one("SELECT COUNT(*) n FROM deals WHERE details LIKE '%\"demo\": true%'")["n"] == 0
    assert db.one("SELECT COUNT(*) n FROM rakuten_rates WHERE rate_text LIKE '% (demo)'")["n"] == 0
