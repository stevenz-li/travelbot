import json
from unittest.mock import MagicMock

from travelbot.sources import duffel as dmod
from travelbot.sources import pointsyeah, rakuten, seats_aero

# ── PointsYeah ────────────────────────────────────────────────────────────────
SAMPLE = """## Award Flight Search Results

**Route:** EWR -> LIS
**Results found:** 3 flight option(s)

### United MileagePlus (UA) - 2027-03-01
EWR -> LIS
  30,000 miles + $5.60 tax | Business | 2 seat(s)
    UA123: EWR 18:00 -> LIS 06:00 (6h 30m) [Business]
    Transfer: Chase: 30,000 pts | Bilt: 30,000 pts
  15,000 miles + $5.60 tax | Economy | 4 seat(s)
    UA123: EWR 18:00 -> LIS 06:00 (6h 30m) [Economy]
### Air Canada Aeroplan (AC) - 2027-03-01
EWR -> LIS
  70,000 points + $120.00 tax | Business | 1 seat(s)
    AC55: EWR 19:00 -> YYZ 20:30 (1h 30m) [Business]
    TP204: YYZ 22:00 -> LIS 09:30 (7h 30m) [Business]
    Transfer: Amex: 70,000 pts | Chase: 70,000 pts | Capital One: 70,000 pts
"""


def test_parse_pointsyeah_text():
    out = pointsyeah.parse_results_text(SAMPLE, "EWR", "LIS")
    assert len(out) == 3
    a, b, c = out
    assert a.program == "united" and a.miles == 30000 and a.taxes_usd == 5.6 and a.cabin == "business" and a.seats == 2 and a.direct
    assert b.cabin == "economy" and b.miles == 15000 and b.direct
    assert c.program == "aeroplan" and c.miles == 70000 and not c.direct and c.airlines == "AC,TP" and c.depart_date == "2027-03-01"
    assert all(q.source == "pointsyeah" for q in out)


def test_parse_pointsyeah_empty():
    assert pointsyeah.parse_results_text("No award flights found for EWR -> LIS on 2027-03-01.", "EWR", "LIS") == []


def test_pointsyeah_links():
    assert "departure=EWR" in pointsyeah.deep_link("EWR", "LIS", "2027-03-01", "Business")
    assert "origins=EWR" in pointsyeah.seats_aero_free_link("EWR", "LIS", "2027-03-01")


def test_pointsyeah_bridge_status(monkeypatch):
    assert not pointsyeah.bridge_status("").available
    monkeypatch.setattr(pointsyeah.shutil, "which", lambda n: None)
    assert "Node" in pointsyeah.bridge_status("tok").reason
    monkeypatch.setattr(pointsyeah.shutil, "which", lambda n: "/usr/bin/npx")
    assert pointsyeah.bridge_status("tok").available


# ── Seats.aero ────────────────────────────────────────────────────────────────
def _resp(payload, status=200):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = payload
    r.raise_for_status.return_value = None
    return r


def test_seats_aero_parsing():
    sa = seats_aero.SeatsAero("key")
    sa.s = MagicMock()
    sa.s.get.return_value = _resp({"data": [{
        "ID": "x", "Date": "2027-03-15", "Source": "aeroplan",
        "Route": {"OriginAirport": "EWR", "DestinationAirport": "LIS"},
        "YAvailable": True, "YMileageCost": "12500", "YRemainingSeats": 4, "YDirect": True, "YAirlines": "AC",
        "YTotalTaxes": 5600, "TaxesCurrency": "USD",
        "JAvailable": True, "JMileageCost": "55000", "JRemainingSeats": 2, "JDirect": False, "JAirlines": "AC,LH",
        "FAvailable": False, "WAvailable": False,
    }]})
    out = sa.cached_search("EWR", "LIS", "2027-03-01", "2027-03-31")
    assert sa.calls == 1
    kw = sa.s.get.call_args.kwargs["params"]
    assert kw["origin_airport"] == "EWR" and "cabins" not in kw
    y = next(q for q in out if q.cabin == "economy")
    j = next(q for q in out if q.cabin == "business")
    assert y.miles == 12500 and y.taxes_usd == 56.0 and y.direct and y.program == "aeroplan" and y.seats == 4
    assert j.miles == 55000 and not j.direct and j.airlines == "AC,LH"
    assert len(out) == 2


def test_seats_aero_cabin_param_and_401():
    sa = seats_aero.SeatsAero("key")
    sa.s = MagicMock()
    sa.s.get.return_value = _resp({"data": []})
    sa.cached_search("A", "B", "2027-01-01", "2027-01-02", cabin="premium-economy")
    assert sa.s.get.call_args.kwargs["params"]["cabins"] == "premium"
    sa.s.get.return_value = _resp({}, 401)
    try:
        sa.cached_search("A", "B", "2027-01-01", "2027-01-02")
        assert False
    except RuntimeError as e:
        assert "401" in str(e)


def test_seats_aero_money_and_int():
    assert seats_aero._money(5600, None) == 56.0
    assert seats_aero._money(10000, "CAD") == 73.0
    assert seats_aero._money("bad", "USD") == 0.0
    assert seats_aero._int("12500") == 12500 and seats_aero._int(None) == 0 and seats_aero._int("x") == 0


def test_seats_aero_scan_budget():
    sa = seats_aero.SeatsAero("key")
    sa.s = MagicMock()
    sa.s.get.return_value = _resp({"data": []})
    sa.scan_routes([("A", "B"), ("C", "D"), ("E", "F")], "2027-01-01", "2027-01-02", ["economy"], max_calls=2)
    assert sa.calls == 2


# ── Rakuten ───────────────────────────────────────────────────────────────────
def test_rakuten_parse_store_html():
    r = rakuten.parse_store_html("expedia.com", "Expedia", '<div>Up to 10% Cash Back</div>')
    assert r.rate_pct == 10 and r.ok
    r = rakuten.parse_store_html("x", "X", '{"reward_amount":4.5,"reward_text":"4.50% Cash Back","reward_type":"Percentage"}')
    assert r.rate_pct == 4.5 and r.rate_text == "4.50% Cash Back"
    # real-page shape: site-wide "extra 10%" promo in <head> must NOT win over the store's own 3%
    real = ('<html><head><title>Expedia Coupons, Promo Codes &amp; Up to 3% Cash Back | Rakuten</title>'
            '<meta property="og:description" content="Join now for an extra 10% Cash Back boost."></head>'
            '<body><script>{"reward_amount":3,"reward_text":"Up to 3.00% Cash Back","reward_type":"Percentage"}</script></body></html>')
    r = rakuten.parse_store_html("expedia.com", "Expedia", real)
    assert r.rate_pct == 3.0 and r.rate_text == "Up to 3% Cash Back"
    r = rakuten.parse_store_html("x", "X", '<html><head><meta content="extra 10% Cash Back"></head><body>Get 4% Cash Back today</body></html>')
    assert r.rate_pct == 4.0
    r = rakuten.parse_store_html("x", "X", "Earn $25 Cash Back")
    assert r.rate_pct is None and r.ok and "$25" in r.rate_text
    r = rakuten.parse_store_html("x", "X", "<html>nothing</html>")
    assert not r.ok


def test_rakuten_parse_email():
    p = rakuten.parse_rakuten_email("Your Big Fat Check is on its way!", "We sent you $84.12 via PayPal. Lifetime earned: $1,204.50")
    assert p["last_payment_usd"] == 84.12 and p["lifetime_usd"] == 1204.5
    p = rakuten.parse_rakuten_email("Cash Back confirmed", "Your Expedia purchase earned Cash Back of $12.30. Pending Cash Back: $40.00")
    assert p["pending_usd"] == 40.0
    assert rakuten.parse_rakuten_email("hello", "no money here") == {}


def test_rakuten_fetch_error_soft(monkeypatch):
    def boom(*a, **k):
        raise OSError("down")
    monkeypatch.setattr(rakuten.requests, "get", boom)
    r = rakuten.fetch_store_rate("expedia.com")
    assert not r.ok and r.rate_pct is None


# ── Duffel ────────────────────────────────────────────────────────────────────
def test_iso_duration():
    assert dmod._iso_duration_minutes("PT5H30M") == 330
    assert dmod._iso_duration_minutes("PT45M") == 45
    assert dmod._iso_duration_minutes("PT2H") == 120
    assert dmod._iso_duration_minutes(None) == 0
    assert dmod._iso_duration_minutes("P1DT2H") == 0


def test_duffel_offers_parsing():
    d = dmod.Duffel("duffel_test_abc")
    assert not d.is_live
    d.s = MagicMock()
    d.s.request.return_value = _resp({"data": {"offers": [
        {"id": "off_2", "total_amount": "420.00", "total_currency": "USD", "owner": {"name": "United"}, "expires_at": "x",
         "passengers": [{"id": "pas_1"}], "slices": [{"segments": [{"duration": "PT3H"}, {"duration": "PT7H10M"}]}]},
        {"id": "off_1", "total_amount": "310.50", "total_currency": "USD", "owner": {"name": "TAP"}, "expires_at": "y",
         "passengers": [{"id": "pas_1"}], "slices": [{"segments": [{"duration": "PT6H30M"}]}]},
    ]}})
    out = d.offers("EWR", "LIS", "2027-03-01", "business")
    body = d.s.request.call_args.kwargs["json"]["data"]
    assert body["cabin_class"] == "business" and body["slices"][0]["origin"] == "EWR"
    assert [o.offer_id for o in out] == ["off_1", "off_2"]
    assert out[0].price == 310.5 and out[0].stops == 0 and out[0].duration_min == 390
    assert out[1].stops == 1 and out[1].duration_min == 610 and out[1].extra["passenger_id"] == "pas_1"


def test_duffel_error_and_order_body():
    d = dmod.Duffel("duffel_live_x")
    assert d.is_live
    d.s = MagicMock()
    err = MagicMock(); err.status_code = 422; err.json.return_value = {"errors": [{"code": "offer_expired", "message": "gone"}]}
    d.s.request.return_value = err
    try:
        d.get_offer("off_1")
        assert False
    except dmod.DuffelError as e:
        assert "offer_expired" in str(e)
    ok_offer = _resp({"data": {"passengers": [{"id": "pas_1"}]}})
    ok_order = _resp({"data": {"id": "ord_1"}})
    d.s.request.side_effect = [ok_offer, ok_order]
    pax = {"given_name": "S", "family_name": "L", "born_on": "1995-01-01", "email": "e", "phone_number": "p", "gender": "m"}
    d.create_order("off_1", pax, "100.00", "USD", hold=True)
    sent = d.s.request.call_args.kwargs["json"]["data"]
    assert sent["type"] == "hold" and "payments" not in sent and sent["passengers"][0]["id"] == "pas_1"
    d.s.request.side_effect = [ok_offer, ok_order]
    d.create_order("off_1", pax, "100.00", "USD")
    sent = d.s.request.call_args.kwargs["json"]["data"]
    assert sent["type"] == "instant" and sent["payments"][0]["amount"] == "100.00"


def test_duffel_requires_token():
    try:
        dmod.Duffel("")
        assert False
    except dmod.DuffelError:
        pass
