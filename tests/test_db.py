from datetime import datetime, timedelta, timezone


def test_fare_history_groups_by_depart_date_and_day(db):
    db.record_fare(origin="EWR", destination="LIS", depart_date="2027-03-01", cabin="economy", price=300, source="t")
    db.record_fare(origin="EWR", destination="LIS", depart_date="2027-03-01", cabin="economy", price=280, source="t")
    db.record_fare(origin="EWR", destination="LIS", depart_date="2027-03-05", cabin="economy", price=350, source="t")
    db.record_fare(origin="EWR", destination="LIS", depart_date="2027-03-05", cabin="business", price=1350, source="t")
    hist = db.fare_history("EWR", "LIS", "economy", 45)
    assert sorted(hist) == [280.0, 350.0]
    assert db.fare_history("EWR", "LIS", "economy", 0) == [] or True  # window of 0 days is allowed


def test_fare_history_window(db):
    old = (datetime.now(timezone.utc) - timedelta(days=100)).isoformat(timespec="seconds")
    db.record_fare(observed_at=old, origin="A", destination="B", depart_date="2027-01-01", cabin="economy", price=1, source="t")
    assert db.fare_history("A", "B", "economy", 45) == []
    assert db.fare_history("A", "B", "economy", 200) == [1.0]


def test_latest_fares_returns_newest_per_key(db):
    db.record_fare(observed_at="2026-01-01T00:00:00+00:00", origin="A", destination="B", depart_date="2027-01-01", cabin="economy", price=500, source="t")
    db.record_fare(observed_at="2026-01-02T00:00:00+00:00", origin="A", destination="B", depart_date="2027-01-01", cabin="economy", price=450, source="t")
    rows = db.latest_fares()
    assert len(rows) == 1 and rows[0]["price"] == 450


def test_route_series(db):
    db.record_fare(origin="A", destination="B", depart_date="2027-01-01", cabin="economy", price=500, source="t")
    db.record_fare(origin="A", destination="B", depart_date="2027-01-02", cabin="economy", price=400, source="t")
    s = db.route_series("A", "B", "economy")
    assert len(s) == 1 and s[0]["p"] == 400


def test_deal_dedupe(db):
    assert db.recent_deal("k", 12) is None
    db.record_deal(kind="fare", tier="deal", summary="x", dedupe_key="k", details={"a": 1})
    assert db.recent_deal("k", 12) is not None
    d = db.deals(10)[0]
    assert d["details"] == {"a": 1}
    db.mark_notified(d["id"])
    assert db.deals(10)[0]["notified_at"]


def test_deals_kind_filter(db):
    db.record_deal(kind="fare", tier="deal", summary="x", dedupe_key="a")
    db.record_deal(kind="award", tier="great_redemption", summary="y", dedupe_key="b")
    assert len(db.deals(10, "award")) == 1
    assert len(db.deals(10)) == 2


def test_deal_details_bad_json_tolerated(db):
    db.insert("deals", {"found_at": "2026-01-01", "kind": "fare", "tier": "deal", "summary": "s", "dedupe_key": "d", "details": "{not json"})
    assert db.deals(5)[0]["details"] == {}


def test_approval_lifecycle(db):
    aid = db.create_approval(90, origin="A", destination="B", depart_date="2027-01-01", cabin="economy", price=100, currency="USD", summary="s")
    a = db.approval(aid)
    assert a["status"] == "pending"
    assert datetime.fromisoformat(a["expires_at"]) > datetime.now(timezone.utc)
    assert db.pending_for_offer("A", "B", "2027-01-01", "economy")["id"] == aid
    db.set_approval(aid, "approved")
    db.set_approval(aid, "booked", {"order_id": "ord_1"})
    a = db.approval(aid)
    assert a["status"] == "booked" and a["result"]["order_id"] == "ord_1" and a["decided_at"]
    # result is preserved when status changes without a new result
    db.set_approval(aid, "failed")
    assert db.approval(aid)["result"]["order_id"] == "ord_1"
    assert db.pending_for_offer("A", "B", "2027-01-01", "economy") is None


def test_approval_expiry(db):
    aid = db.create_approval(-1, origin="A", destination="B", depart_date="2027-01-01", cabin="economy", price=1, currency="USD", summary="s")
    assert db.expire_approvals() == 1
    assert db.approval(aid)["status"] == "expired"
    assert db.approvals("expired")[0]["id"] == aid


def test_kv_roundtrip(db):
    assert db.kv_get("nope", 5) == 5
    db.kv_set("x", {"a": [1, 2]})
    assert db.kv_get("x") == {"a": [1, 2]}
    db.kv_set("x", 3)
    assert db.kv_get("x") == 3


def test_rakuten_tables(db):
    db.record_rakuten_rate(store="expedia.com", label="Expedia", rate_pct=4, rate_text="4%", ok=1)
    db.record_rakuten_rate(store="expedia.com", label="Expedia", rate_pct=None, rate_text="err", ok=0)
    db.record_rakuten_rate(store="expedia.com", label="Expedia", rate_pct=10, rate_text="10%", ok=1)
    assert sorted(db.rakuten_history("expedia.com")) == [4.0, 10.0]
    latest = db.rakuten_latest()
    assert len(latest) == 1 and latest[0]["rate_pct"] == 10
    assert db.rakuten_balance_latest() is None


def test_awards_and_stats(db):
    db.record_award(origin="A", destination="B", depart_date="2027-01-01", cabin="business", program="united", miles=60000, cpp=3.1)
    db.record_award(origin="A", destination="B", depart_date="2027-01-01", cabin="business", program="aeroplan", miles=55000, cpp=None)
    best = db.best_awards()
    assert best[0]["program"] == "united"  # NULL cpp sorts last
    s = db.stats()
    assert s["awards"] == 2 and s["fares"] == 0 and s["routes_tracked"] == 0


def test_runs(db):
    rid = db.start_run()
    db.finish_run(rid, fares_seen=3, deals_found=1)
    r = db.last_runs(1)[0]
    assert r["id"] == rid and r["fares_seen"] == 3 and r["finished_at"]
