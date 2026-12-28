"""Regression test against a real Google Flights payload captured 2026-12-28
from a residential IP (LAX→NRT 2027-03-10, economy, ≤1 stop)."""
from pathlib import Path

import fast_flights.fetcher as ff

from travelbot.sources import google_flights

FIX = Path(__file__).parent / "fixtures" / "google_flights_ds1_LAX_NRT.js"


def test_adapter_maps_real_payload(monkeypatch):
    html = '<html><body><script class="ds:1">' + FIX.read_text() + "</script></body></html>"
    monkeypatch.setattr(google_flights, "_is_block_page", lambda h: False)
    import fast_flights
    monkeypatch.setattr(fast_flights, "fetch_flights_html", lambda q, proxy=None: html)
    out = google_flights.search("LAX", "NRT", "2027-03-10", "economy")
    assert len(out) >= 3
    cheapest = min(out, key=lambda f: f.price)
    assert cheapest.price == 474 and "China Eastern" in cheapest.airline
    assert cheapest.stops == 1 and cheapest.duration_min > 0
    assert all(f.source == "google_flights" and f.booking_url.startswith("https://www.google.com/travel/flights") for f in out)
