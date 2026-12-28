"""Duffel — live priceable offers and (approval-gated) order creation.

Docs: https://duffel.com/docs/api
Test tokens (duffel_test_...) return synthetic 'Duffel Airways' inventory and
never charge anything. Live tokens require a funded Duffel balance."""

from __future__ import annotations

import logging
from typing import Any

import requests

from .base import FareQuote

log = logging.getLogger(__name__)
BASE = "https://api.duffel.com"


class DuffelError(RuntimeError):
    pass


class Duffel:
    def __init__(self, token: str, timeout: int = 40):
        if not token:
            raise DuffelError("DUFFEL_ACCESS_TOKEN not set")
        self.token = token
        self.timeout = timeout
        self.s = requests.Session()
        self.s.headers.update({
            "Authorization": f"Bearer {token}",
            "Duffel-Version": "v2",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Accept-Encoding": "gzip",
        })

    @property
    def is_live(self) -> bool:
        return self.token.startswith("duffel_live_")

    def _req(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        r = self.s.request(method, BASE + path, timeout=self.timeout, **kw)
        if r.status_code >= 400:
            try:
                err = r.json().get("errors", [{}])[0]
                msg = f"{err.get('code')}: {err.get('message')}"
            except Exception:
                msg = r.text[:300]
            raise DuffelError(f"Duffel {method} {path} -> {r.status_code} {msg}")
        return r.json().get("data", {})

    # ── search ───────────────────────────────────────────────────────────────
    def offers(self, origin: str, dest: str, date: str, cabin: str = "economy", max_connections: int = 1,
               limit: int = 20) -> list[FareQuote]:
        body = {"data": {
            "slices": [{"origin": origin, "destination": dest, "departure_date": date}],
            "passengers": [{"type": "adult"}],
            "cabin_class": cabin.replace("-", "_"),
            "max_connections": max_connections,
        }}
        data = self._req("POST", "/air/offer_requests?return_offers=true", json=body)
        out: list[FareQuote] = []
        for o in sorted(data.get("offers", []), key=lambda x: float(x.get("total_amount", 1e9)))[:limit]:
            segs = o.get("slices", [{}])[0].get("segments", [])
            dur = 0
            for s in segs:
                dur += _iso_duration_minutes(s.get("duration"))
            out.append(FareQuote(
                origin=origin, destination=dest, depart_date=date, cabin=cabin,
                price=float(o["total_amount"]), currency=o.get("total_currency", "USD"),
                airline=o.get("owner", {}).get("name", ""), stops=max(len(segs) - 1, 0),
                duration_min=dur, source="duffel", offer_id=o["id"],
                extra={"expires_at": o.get("expires_at"), "passenger_id": (o.get("passengers") or [{}])[0].get("id"),
                       "conditions": o.get("conditions", {})},
            ))
        return out

    def get_offer(self, offer_id: str) -> dict[str, Any]:
        return self._req("GET", f"/air/offers/{offer_id}")

    # ── booking ──────────────────────────────────────────────────────────────
    def create_order(self, offer_id: str, passenger: dict[str, str], amount: str, currency: str,
                     hold: bool = False) -> dict[str, Any]:
        """Create an order. `hold=True` creates a pay-later hold where the airline supports it
        (no payment taken); otherwise pays from Duffel balance."""
        offer = self.get_offer(offer_id)
        pax_id = offer["passengers"][0]["id"]
        pax = {
            "id": pax_id,
            "title": "mr" if passenger.get("gender", "m") == "m" else "ms",
            "gender": passenger.get("gender", "m"),
            "given_name": passenger["given_name"],
            "family_name": passenger["family_name"],
            "born_on": passenger["born_on"],
            "email": passenger["email"],
            "phone_number": passenger["phone_number"],
        }
        data: dict[str, Any] = {"selected_offers": [offer_id], "passengers": [pax]}
        if hold:
            data["type"] = "hold"
        else:
            data["type"] = "instant"
            data["payments"] = [{"type": "balance", "amount": amount, "currency": currency}]
        return self._req("POST", "/air/orders", json={"data": data})

    def pay_order(self, order_id: str, amount: str, currency: str) -> dict[str, Any]:
        return self._req("POST", "/air/payments", json={"data": {
            "order_id": order_id, "payment": {"type": "balance", "amount": amount, "currency": currency}}})

    def get_order(self, order_id: str) -> dict[str, Any]:
        return self._req("GET", f"/air/orders/{order_id}")


def _iso_duration_minutes(s: str | None) -> int:
    # "PT5H30M" -> 330
    if not s or not s.startswith("PT"):
        return 0
    h = m = 0
    num = ""
    for ch in s[2:]:
        if ch.isdigit():
            num += ch
        elif ch == "H":
            h, num = int(num or 0), ""
        elif ch == "M":
            m, num = int(num or 0), ""
        else:
            num = ""
    return h * 60 + m
