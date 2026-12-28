"""Seats.aero Partner API (Pro). Cached award availability.

Docs: https://developers.seats.aero/reference
Auth header: Partner-Authorization: <key>. 1,000 calls/day on Pro."""

from __future__ import annotations

import logging
from typing import Any, Iterable

import requests

from .base import AwardQuote

log = logging.getLogger(__name__)
BASE = "https://seats.aero/partnerapi"

CABIN_KEY = {"economy": "Y", "premium-economy": "W", "business": "J", "first": "F"}

# Seats.aero "Source" slugs -> our program ids (used by points engine)
SOURCE_TO_PROGRAM = {
    "united": "united", "american": "american", "delta": "delta", "alaska": "alaska",
    "aeroplan": "aeroplan", "lifemiles": "lifemiles", "flyingblue": "flyingblue",
    "virginatlantic": "virgin_atlantic", "velocity": "velocity", "qantas": "qantas",
    "jetblue": "jetblue", "emirates": "emirates", "etihad": "etihad", "qatar": "qatar",
    "aeromexico": "aeromexico", "azul": "azul", "smiles": "smiles", "eurobonus": "eurobonus",
    "turkish": "turkish", "singapore": "krisflyer", "ethiopian": "ethiopian",
    "finnair": "finnair", "saudia": "saudia", "connectmiles": "connectmiles",
    "iberia": "iberia", "british": "avios", "avios": "avios", "aerlingus": "avios",
}


class SeatsAero:
    def __init__(self, api_key: str, timeout: int = 30):
        if not api_key:
            raise RuntimeError("SEATS_AERO_API_KEY not set")
        self.s = requests.Session()
        self.s.headers.update({"Partner-Authorization": api_key, "Accept": "application/json"})
        self.timeout = timeout
        self.calls = 0

    def _get(self, path: str, **params: Any) -> dict[str, Any]:
        self.calls += 1
        r = self.s.get(BASE + path, params=params, timeout=self.timeout)
        if r.status_code == 401:
            raise RuntimeError("Seats.aero rejected the API key (401). Is API access enabled on your Pro account?")
        r.raise_for_status()
        return r.json()

    def cached_search(self, origin: str, dest: str, start_date: str, end_date: str,
                      cabin: str | None = None, take: int = 500) -> list[AwardQuote]:
        params: dict[str, Any] = {"origin_airport": origin, "destination_airport": dest,
                                  "start_date": start_date, "end_date": end_date, "take": take,
                                  "order_by": "lowest_mileage"}
        if cabin:
            params["cabins"] = cabin.replace("premium-economy", "premium")
        data = self._get("/search", **params)
        out: list[AwardQuote] = []
        for a in data.get("data", []):
            route = a.get("Route", {}) or {}
            src = (a.get("Source") or route.get("Source") or "").lower()
            program = SOURCE_TO_PROGRAM.get(src, src or "unknown")
            cabins = [cabin] if cabin else ["economy", "premium-economy", "business", "first"]
            for cab in cabins:
                k = CABIN_KEY[cab]
                if not a.get(f"{k}Available"):
                    continue
                miles = _int(a.get(f"{k}MileageCost"))
                if miles <= 0:
                    continue
                taxes = _money(a.get(f"{k}TotalTaxes"), a.get("TaxesCurrency"))
                out.append(AwardQuote(
                    origin=route.get("OriginAirport", origin), destination=route.get("DestinationAirport", dest),
                    depart_date=a.get("Date", start_date)[:10], cabin=cab, program=program, miles=miles,
                    taxes_usd=taxes, seats=_int(a.get(f"{k}RemainingSeats")),
                    direct=bool(a.get(f"{k}Direct")), airlines=a.get(f"{k}Airlines", "") or "",
                ))
        return out

    def scan_routes(self, routes: Iterable[tuple[str, str]], start_date: str, end_date: str,
                    cabins: Iterable[str], max_calls: int = 150) -> list[AwardQuote]:
        out: list[AwardQuote] = []
        for o, d in routes:
            if self.calls >= max_calls:
                log.warning("seats.aero call budget (%d) reached", max_calls)
                break
            try:
                res = self.cached_search(o, d, start_date, end_date)
                out.extend(a for a in res if a.cabin in set(cabins))
            except Exception as e:
                log.info("seats.aero %s-%s: %s", o, d, e)
        return out


def _int(v: Any) -> int:
    try:
        return int(float(v or 0))
    except Exception:
        return 0


def _money(v: Any, currency: Any) -> float:
    """Seats.aero returns taxes in minor units (cents) of TaxesCurrency."""
    try:
        amt = float(v or 0) / 100.0
    except Exception:
        return 0.0
    cur = (currency or "USD").upper()
    fx = {"USD": 1.0, "CAD": 0.73, "EUR": 1.08, "GBP": 1.27, "AUD": 0.66, "JPY": 0.0067, "SGD": 0.75, "AED": 0.27}
    return round(amt * fx.get(cur, 1.0), 2)
