import pytest

from travelbot.autobuy import AutoBuyer
from travelbot.config import Env
from travelbot.sources.base import FareQuote
from travelbot.sources.duffel import DuffelError


class FakeDuffel:
    def __init__(self, live=False, price="200.00", fail_order=False):
        self.is_live = live
        self.price = price
        self.fail_order = fail_order
        self.orders = []
        self.paid = []
        self.offer_list = [FareQuote("EWR", "LIS", "2027-05-05", "economy", float(price), "USD", "TAP", 0, 400, "duffel",
                                     offer_id="off_1", extra={"expires_at": "2027-01-01T00:00:00Z", "conditions": {}})]

    def offers(self, *a, **k):
        return list(self.offer_list)

    def get_offer(self, offer_id):
        return {"id": offer_id, "total_amount": self.price, "total_currency": "USD", "passengers": [{"id": "pas_1"}]}

    def create_order(self, offer_id, pax, amount, currency, hold=False):
        if self.fail_order:
            raise DuffelError("order_not_created: nope")
        o = {"id": f"ord_{len(self.orders)+1}", "booking_reference": "ABC123", "total_amount": amount, "total_currency": currency,
             "type": "hold" if hold else "instant", "payment_status": {"payment_required_by": "2027-01-02T00:00:00Z"}}
        self.orders.append(o)
        return o

    def pay_order(self, order_id, amount, currency):
        self.paid.append((order_id, amount, currency))
        return {"id": "pay_1"}

    def get_order(self, order_id):
        return next(o for o in self.orders if o["id"] == order_id)


def _fare(price=120.0):
    return FareQuote("EWR", "LIS", "2027-05-05", "economy", price, "USD", "TAP", 0, 400, "google_flights", booking_url="http://g")


def _buyer(db, cfg, env, notifier, duffel=None, hold=False):
    cfg["autobuy"]["hold_first"] = hold
    return AutoBuyer(db, cfg, env, notifier, duffel=duffel)


def test_qualifies(cfg_copy, db, env, notifier):
    b = _buyer(db, cfg_copy, env, notifier)
    assert b.qualifies("steal", 500, "economy") and b.qualifies("mistake", 100, "business")
    assert not b.qualifies("deal", 100, "economy")
    assert not b.qualifies("steal", 10000, "economy")
    cfg_copy["autobuy"]["enabled"] = False
    assert not b.qualifies("mistake", 100, "economy")


def test_propose_without_duffel_sends_link(db, cfg_copy, env, notifier):
    b = _buyer(db, cfg_copy, env, notifier)
    aid = b.propose(1, _fare(), "mistake", "sum")
    a = db.approval(aid)
    assert a["status"] == "pending" and a["offer_id"] is None and a["price"] == 120
    m = notifier.sent[-1]
    assert m["link"] == "http://g" and m["buttons"] is None and m["urgent"]
    # duplicate for same trip is suppressed
    assert b.propose(1, _fare(), "mistake", "sum") is None


def test_propose_with_duffel_reprices_and_buttons(db, cfg_copy, pax_env, notifier):
    fd = FakeDuffel(price="150.00")
    b = _buyer(db, cfg_copy, pax_env, notifier, fd)
    aid = b.propose(1, _fare(120), "steal", "sum")
    a = db.approval(aid)
    assert a["offer_id"] == "off_1" and a["price"] == 150
    m = notifier.sent[-1]
    assert m["buttons"][0][0]["callback_data"] == f"approve:{aid}" and "Duffel's cheapest" in m["text"]


def test_propose_hold_first(db, cfg_copy, pax_env, notifier):
    fd = FakeDuffel(price="120.00")
    b = _buyer(db, cfg_copy, pax_env, notifier, fd, hold=True)
    aid = b.propose(1, _fare(120), "steal", "sum")
    a = db.approval(aid)
    assert a["status"] == "held" and a["result"]["order_id"] == "ord_1" and fd.orders[0]["type"] == "hold"
    res = b.decide(aid, "approve")
    assert res["ok"] and fd.paid == [("ord_1", "120.00", "USD")]
    assert db.approval(aid)["status"] == "booked"


def test_decide_approve_books(db, cfg_copy, pax_env, notifier):
    fd = FakeDuffel()
    b = _buyer(db, cfg_copy, pax_env, notifier, fd)
    aid = b.propose(1, _fare(), "steal", "sum")
    res = b.decide(aid, "approve")
    assert res["ok"] and res["booking_reference"] == "ABC123" and res["live"] is False
    assert db.approval(aid)["status"] == "booked"
    assert notifier.sent[-1]["title"].startswith("🎉")
    assert b.decide(aid, "approve")["error"] == "already booked"


def test_decide_skip(db, cfg_copy, pax_env, notifier):
    b = _buyer(db, cfg_copy, pax_env, notifier, FakeDuffel())
    aid = b.propose(1, _fare(), "steal", "sum")
    assert b.decide(aid, "skip") == {"ok": True, "status": "skipped"}
    assert db.approval(aid)["status"] == "skipped"


def test_decide_expired(db, cfg_copy, pax_env, notifier):
    cfg_copy["autobuy"]["approval_ttl_minutes"] = -5
    b = _buyer(db, cfg_copy, pax_env, notifier, FakeDuffel())
    aid = b.propose(1, _fare(), "steal", "sum")
    assert b.decide(aid, "approve")["error"] == "expired"
    assert db.approval(aid)["status"] == "expired"


def test_decide_unknown(db, cfg_copy, env, notifier):
    assert _buyer(db, cfg_copy, env, notifier).decide(999, "approve")["error"] == "no such approval"


def test_price_moved_fails(db, cfg_copy, pax_env, notifier):
    fd = FakeDuffel(price="200.00")
    b = _buyer(db, cfg_copy, pax_env, notifier, fd)
    aid = b.propose(1, _fare(), "steal", "sum")
    fd.price = "260.00"
    res = b.decide(aid, "approve")
    assert not res["ok"] and res["error"] == "price moved"
    assert db.approval(aid)["status"] == "failed" and "Not booked" in notifier.sent[-1]["title"]


def test_missing_passenger_fails(db, cfg_copy, env, notifier):
    fd = FakeDuffel()
    b = _buyer(db, cfg_copy, env, notifier, fd)
    aid = b.propose(1, _fare(), "steal", "sum")
    res = b.decide(aid, "approve")
    assert not res["ok"] and "passenger" in res["error"]
    assert db.approval(aid)["status"] == "failed" and fd.orders == []


def test_order_failure_recorded(db, cfg_copy, pax_env, notifier):
    b = _buyer(db, cfg_copy, pax_env, notifier, FakeDuffel(fail_order=True))
    aid = b.propose(1, _fare(), "steal", "sum")
    res = b.decide(aid, "approve")
    assert not res["ok"] and "order_not_created" in res["error"]
    assert db.approval(aid)["status"] == "failed"


def test_execute_without_duffel(db, cfg_copy, pax_env, notifier):
    b = _buyer(db, cfg_copy, pax_env, notifier)
    aid = db.create_approval(60, origin="A", destination="B", depart_date="2027-01-01", cabin="economy", price=1, currency="USD", summary="s")
    db.set_approval(aid, "approved")
    res = b.execute(aid)
    assert res["ok"] is False and "No Duffel token" in res["error"]
    assert db.approval(aid)["status"] == "manual"


def test_instant_mode_rules(db, cfg_copy, pax_env, notifier, monkeypatch):
    cfg_copy["autobuy"]["mode"] = "instant"
    b = _buyer(db, cfg_copy, pax_env, notifier, FakeDuffel())
    assert b.instant_allowed("mistake", 250, "economy", "2027-05-05")
    assert not b.instant_allowed("steal", 250, "economy", "2027-05-05")
    assert not b.instant_allowed("mistake", 400, "economy", "2027-05-05")
    assert not b.instant_allowed("mistake", 250, "economy", "2020-01-01")
    assert not b.instant_allowed("mistake", 250, "economy", "garbage")
    cfg_copy["autobuy"]["mode"] = "approve"
    assert not b.instant_allowed("mistake", 250, "economy", "2027-05-05")


def test_instant_refused_with_live_token_unless_flag(db, cfg_copy, notifier, monkeypatch, pax_env):
    cfg_copy["autobuy"]["mode"] = "instant"
    monkeypatch.setenv("DUFFEL_ACCESS_TOKEN", "duffel_live_xyz")
    live_env = Env()
    b = _buyer(db, cfg_copy, live_env, notifier, FakeDuffel(live=True))
    assert not b.instant_allowed("mistake", 250, "economy", "2027-05-05")
    monkeypatch.setenv("TRAVELBOT_I_UNDERSTAND_INSTANT_BUY", "1")
    assert b.instant_allowed("mistake", 250, "economy", "2027-05-05")


def test_instant_books_immediately(db, cfg_copy, pax_env, notifier):
    cfg_copy["autobuy"]["mode"] = "instant"
    fd = FakeDuffel(price="120.00")
    b = _buyer(db, cfg_copy, pax_env, notifier, fd)
    aid = b.propose(1, _fare(120), "mistake", "sum")
    assert db.approval(aid)["status"] == "booked" and len(fd.orders) == 1


def test_noise_caps(db, cfg_copy, env, notifier):
    cfg_copy["autobuy"]["max_pending_per_route"] = 2
    cfg_copy["autobuy"]["max_proposals_per_run"] = 3
    b = _buyer(db, cfg_copy, env, notifier)
    ids = [b.propose(1, FareQuote("EWR", "LIS", f"2027-05-0{i}", "economy", 120, source="t"), "steal", "s") for i in range(1, 5)]
    assert sum(1 for i in ids if i) == 2
    ids2 = [b.propose(1, FareQuote("LAX", "NRT", f"2027-05-0{i}", "economy", 120, source="t"), "steal", "s") for i in range(1, 5)]
    assert sum(1 for i in ids2 if i) == 1  # run cap of 3 reached


def test_decide_without_duffel_marks_manual_with_link(db, cfg_copy, env, notifier):
    deal_id = db.record_deal(kind="fare", tier="mistake", origin="EWR", destination="LIS", depart_date="2027-05-05", cabin="economy",
                             price=120, summary="s", dedupe_key="k1", details={"booking_url": "http://g"})
    b = _buyer(db, cfg_copy, env, notifier)
    aid = b.propose(deal_id, _fare(), "mistake", "sum")
    res = b.decide(aid, "approve")
    assert res["ok"] is False and res["booking_url"] == "http://g" and "manually" in res["error"]
    assert db.approval(aid)["status"] == "manual"


def test_execute_reprices_when_offer_id_missing(db, cfg_copy, pax_env, notifier):
    """Approval created before Duffel was configured (offer_id NULL) must not GET /air/offers/None."""
    b = _buyer(db, cfg_copy, pax_env, notifier)             # no duffel at proposal time
    aid = b.propose(1, _fare(), "mistake", "sum")
    assert db.approval(aid)["offer_id"] is None
    b._duffel = FakeDuffel(price="120.00")                     # token added later
    res = b.decide(aid, "approve")
    assert res["ok"] is True and res["booking_reference"] == "ABC123"
    assert db.approval(aid)["status"] == "booked"
