from travelbot.sources import google_flights
from travelbot.sources.travelpayouts import parse_prices


def test_parse_prices_keeps_cheapest_per_date():
    payload = {"success": True, "data": [
        {"price": 412, "airline": "TP", "departure_at": "2027-03-10T18:00:00-05:00", "transfers": 0, "duration": 420, "link": "/search/EWR1003LIS1?t=x"},
        {"price": 389, "airline": "UA", "departure_at": "2027-03-10T21:00:00-05:00", "transfers": 1, "duration": 600, "link": "/search/EWR1003LIS1?t=y"},
        {"price": 500, "airline": "DL", "departure_at": "2027-03-12T08:00:00-05:00", "transfers": 1, "duration": 700},
        {"price": 0, "departure_at": "2027-03-13"},
    ]}
    out = parse_prices(payload, "EWR", "LIS")
    by_date = {q.depart_date: q for q in out}
    assert set(by_date) == {"2027-03-10", "2027-03-12"}
    assert by_date["2027-03-10"].price == 389 and by_date["2027-03-10"].airline == "UA"
    assert by_date["2027-03-10"].booking_url.startswith("https://www.aviasales.com/search/")
    assert all(q.cabin == "economy" and q.source == "travelpayouts" for q in out)


def test_parse_prices_handles_failure_payload():
    assert parse_prices({"success": False, "error": "bad token"}, "LAX", "NRT") == []
    assert parse_prices({}, "LAX", "NRT") == []


def test_google_block_page_detection():
    blocked = "<html><body><form id=\"captcha-form\">Our systems have detected unusual traffic ... solving the above CAPTCHA</form></body></html>"
    assert google_flights._is_block_page(blocked)
    assert not google_flights._is_block_page("<html><script class=\"ds:1\">AF_initDataCallback</script></html>")


def test_scan_many_reraises_block_with_partial(monkeypatch):
    calls = {"n": 0}

    def fake_cheapest(o, d, date, cabin, max_stops, proxy):
        calls["n"] += 1
        if calls["n"] == 2:
            raise google_flights.GoogleBlocked("blocked")
        return google_flights.FareQuote(o, d, date, cabin, 100.0, source="google_flights")

    monkeypatch.setattr(google_flights, "cheapest", fake_cheapest)
    try:
        google_flights.scan_many([("A", "B", "2027-01-01", "economy")] * 3, stagger=0)
        assert False, "expected GoogleBlocked"
    except google_flights.GoogleBlocked as e:
        assert len(e.partial) == 1
    assert calls["n"] == 2  # stopped hammering after the block


def test_verification_interstitial_counts_as_block():
    page = '<html><head><title>Verifying...</title><style>.x{animation-name:sgsync-verification-message-fade-in}</style></head><body>Verifying your request... Please wait while we verify your session.</body></html>'
    assert google_flights._is_block_page(page)


def test_scan_lock_prevents_overlap(tmp_path):
    from travelbot.scanner import _acquire_scan_lock, _release_scan_lock
    db = tmp_path / "x.db"
    a = _acquire_scan_lock(db)
    assert a is not None
    assert _acquire_scan_lock(db) is None
    _release_scan_lock(a)
    b = _acquire_scan_lock(db)
    assert b is not None
    _release_scan_lock(b)
