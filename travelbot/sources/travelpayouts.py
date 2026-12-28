"""Travelpayouts / Aviasales Data API — free, key-based, datacenter-friendly
cash-fare source (works from GitHub Actions where Google blocks scrapers).

Sign up at https://www.travelpayouts.com (free), connect the Aviasales program,
copy the API token → TRAVELPAYOUTS_TOKEN. Prices are cached from recent user
searches (2–7 days old), so treat them as a trend/anomaly signal and re-price
on Duffel/Google before buying. Rate limit: 600 req/hr on prices_for_dates."""

from __future__ import annotations

import logging
from typing import Any, Iterable

import requests

from .base import FareQuote

log = logging.getLogger(__name__)
BASE = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"


class Travelpayouts:
    def __init__(self, token: str, timeout: int = 25):
        if not token:
            raise RuntimeError("TRAVELPAYOUTS_TOKEN not set")
        self.token = token
        self.s = requests.Session()
        self.s.headers.update({"X-Access-Token": token, "Accept": "application/json"})
        self.timeout = timeout
        self.calls = 0

    def prices_for_month(self, origin: str, dest: str, month: str, direct: bool = False, limit: int = 100) -> list[FareQuote]:
        """month = 'YYYY-MM'. Returns cheapest cached fares per departure date in that month (economy only)."""
        self.calls += 1
        params = {"origin": origin, "destination": dest, "departure_at": month, "one_way": "true",
                  "direct": "true" if direct else "false", "currency": "usd", "sorting": "price", "limit": limit, "unique": "false"}
        r = self.s.get(BASE, params=params, timeout=self.timeout)
        if r.status_code == 401:
            raise RuntimeError("Travelpayouts rejected the token (401)")
        r.raise_for_status()
        return parse_prices(r.json(), origin, dest)

    def scan_routes(self, routes: Iterable[tuple[str, str]], months: Iterable[str], max_calls: int = 400) -> list[FareQuote]:
        out: list[FareQuote] = []
        months = list(months)
        for o, d in routes:
            for m in months:
                if self.calls >= max_calls:
                    log.warning("travelpayouts call budget (%d) reached", max_calls)
                    return out
                try:
                    out.extend(self.prices_for_month(o, d, m))
                except Exception as e:
                    log.info("travelpayouts %s-%s %s: %s", o, d, m, e)
        return out


def parse_prices(payload: dict[str, Any], origin: str, dest: str) -> list[FareQuote]:
    out: list[FareQuote] = []
    if not payload or not payload.get("success", True):
        return out
    best: dict[str, FareQuote] = {}
    for it in payload.get("data", []) or []:
        try:
            price = float(it.get("price") or 0)
            date = str(it.get("departure_at", ""))[:10]
            if price <= 0 or len(date) != 10:
                continue
            link = it.get("link") or ""
            q = FareQuote(origin=origin, destination=dest, depart_date=date, cabin="economy", price=price, currency="USD",
                          airline=str(it.get("airline") or ""), stops=int(it.get("transfers") or 0),
                          duration_min=int(it.get("duration") or 0), source="travelpayouts",
                          booking_url=("https://www.aviasales.com" + link) if link.startswith("/") else link)
            if date not in best or price < best[date].price:
                best[date] = q
        except Exception:
            continue
    return list(best.values())
