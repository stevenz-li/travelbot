"""Approval-gated auto-buy.

Flow:
  scanner finds a qualifying deal
    → re-price it live on Duffel (the only source we can actually book through)
    → create an approval (pending), try a free HOLD if the airline allows
    → send Telegram message with [Approve & book] [Skip]
    → `travelbot bot` (or the next scan run) sees your tap and books it.

`mode: instant` in config.yaml books without asking when every instant_* rule
passes. It is off by default and this module refuses to use it with a live
Duffel token unless TRAVELBOT_I_UNDERSTAND_INSTANT_BUY=1 is also set."""

from __future__ import annotations

import logging
import os
from datetime import date, datetime, timezone
from typing import Any

from .alerts import Notifier, approval_buttons
from .config import ENV, Env
from .db import DB
from .sources.duffel import Duffel, DuffelError
from .sources.base import FareQuote

log = logging.getLogger(__name__)
TIER_RANK = {"deal": 1, "steal": 2, "mistake": 3}


class AutoBuyer:
    def __init__(self, db: DB, cfg: dict, env: Env | None = None, notifier: Notifier | None = None,
                 duffel: Duffel | None = None):
        self.db, self.cfg, self.env = db, cfg, env or ENV
        self.notifier = notifier or Notifier(self.env, cfg)
        self.ab = cfg["autobuy"]
        self._duffel = duffel
        self.proposed_this_run = 0

    @property
    def duffel(self) -> Duffel | None:
        if self._duffel is None and self.env.duffel_token:
            self._duffel = Duffel(self.env.duffel_token)
        return self._duffel

    # ── qualification ────────────────────────────────────────────────────────
    def qualifies(self, tier: str, price: float, cabin: str) -> bool:
        if not self.ab.get("enabled", False):
            return False
        if TIER_RANK.get(tier, 0) < TIER_RANK.get(self.ab.get("trigger_tier", "steal"), 2):
            return False
        return price <= float(self.ab.get("max_price_usd", 0))

    def instant_allowed(self, tier: str, price: float, cabin: str, depart_date: str) -> bool:
        if self.ab.get("mode") != "instant":
            return False
        if self.env.duffel_is_live and os.environ.get("TRAVELBOT_I_UNDERSTAND_INSTANT_BUY") != "1":
            log.warning("instant mode requested with a LIVE token but TRAVELBOT_I_UNDERSTAND_INSTANT_BUY!=1 — falling back to approve")
            return False
        try:
            days_ahead = (date.fromisoformat(depart_date) - date.today()).days
        except Exception:
            return False
        return (tier in self.ab.get("instant_tiers", []) and cabin in self.ab.get("instant_cabins", [])
                and price <= float(self.ab.get("instant_max_price_usd", 0))
                and days_ahead >= int(self.ab.get("instant_min_days_ahead", 0)))

    # ── propose ──────────────────────────────────────────────────────────────
    def propose(self, deal_id: int, fare: FareQuote, tier: str, summary: str) -> int | None:
        """Re-price on Duffel, create an approval row, notify. Returns approval id."""
        if self.db.pending_for_offer(fare.origin, fare.destination, fare.depart_date, fare.cabin):
            return None
        # Noise caps: don't flood you with one approval per date on the same route.
        open_same_route = [a for a in self.db.approvals("pending", 200) + self.db.approvals("held", 200)
                           if a["origin"] == fare.origin and a["destination"] == fare.destination and a["cabin"] == fare.cabin]
        if len(open_same_route) >= int(self.ab.get("max_pending_per_route", 2)):
            return None
        if self.proposed_this_run >= int(self.ab.get("max_proposals_per_run", 5)):
            return None
        self.proposed_this_run += 1
        offer: FareQuote | None = None
        note = ""
        if self.duffel:
            try:
                offers = self.duffel.offers(fare.origin, fare.destination, fare.depart_date, fare.cabin)
                if offers:
                    offer = offers[0]
                    if offer.price > fare.price * 1.15:
                        note = f"⚠️ Duffel's cheapest bookable is ${offer.price:.0f} vs ${fare.price:.0f} seen on Google Flights."
            except DuffelError as e:
                note = f"⚠️ Duffel repricing failed: {e}"
        else:
            note = "ℹ️ No Duffel token — approval will give you the booking link instead of auto-booking."

        price = offer.price if offer else fare.price
        currency = offer.currency if offer else fare.currency
        aid = self.db.create_approval(
            int(self.ab.get("approval_ttl_minutes", 90)), deal_id=deal_id,
            origin=fare.origin, destination=fare.destination, depart_date=fare.depart_date, cabin=fare.cabin,
            price=price, currency=currency, offer_id=offer.offer_id if offer else None,
            offer_expires_at=(offer.extra.get("expires_at") if offer else None), summary=summary,
        )

        # Optional free hold first
        if offer and self.ab.get("hold_first") and self.duffel:
            try:
                cond = (offer.extra.get("conditions") or {})
                if self._hold_allowed(cond):
                    order = self.duffel.create_order(offer.offer_id, self.env.pax, f"{price:.2f}", currency, hold=True)
                    self.db.set_approval(aid, "held", {"order_id": order.get("id"), "booking_reference": order.get("booking_reference"),
                                                       "payment_required_by": (order.get("payment_status") or {}).get("payment_required_by")})
                    note += f"\n🔒 Held free: PNR {order.get('booking_reference')} (pay by {(order.get('payment_status') or {}).get('payment_required_by')})"
            except DuffelError as e:
                log.info("hold not possible: %s", e)

        # Instant?
        if offer and self.instant_allowed(tier, price, fare.cabin, fare.depart_date):
            self.db.set_approval(aid, "approved")
            self.execute(aid)
            return aid

        title = "💳 Approve purchase?" if offer else "💡 Deal found — book manually"
        body = f"{summary}\n{note}\nApproval #{aid} · expires in {self.ab.get('approval_ttl_minutes', 90)} min"
        link = None if offer else fare.booking_url
        self.notifier.notify(title, body, urgent=(tier == "mistake"), link=link,
                             buttons=approval_buttons(aid) if offer else None)
        return aid

    def _booking_link(self, approval: dict[str, Any]) -> str | None:
        """Best manual booking link for an approval: the deal's Google Flights URL if we have it."""
        if approval.get("deal_id"):
            d = self.db.one("SELECT details FROM deals WHERE id=?", (approval["deal_id"],))
            if d and d.get("details"):
                try:
                    import json
                    return json.loads(d["details"]).get("booking_url") or None
                except Exception:
                    return None
        return None

    @staticmethod
    def _hold_allowed(conditions: dict[str, Any]) -> bool:
        # Duffel exposes hold eligibility via offer.payment_requirements in the raw offer; we
        # conservatively attempt and let the API say no.
        return True

    # ── execute ──────────────────────────────────────────────────────────────
    def execute(self, approval_id: int) -> dict[str, Any]:
        a = self.db.approval(approval_id)
        if not a:
            return {"ok": False, "error": "no such approval"}
        if a["status"] not in ("approved", "held"):
            return {"ok": False, "error": f"status is {a['status']}"}
        if not self.duffel:
            link = self._booking_link(a)
            msg = "No Duffel token configured, so travelbot can't buy this for you. Book it manually" + (f": {link}" if link else ".")
            self.db.set_approval(approval_id, "manual", {"error": "no Duffel token", "booking_url": link})
            return {"ok": False, "error": msg, "booking_url": link}
        if not self.env.status()["passenger"]:
            self.db.set_approval(approval_id, "failed", {"error": "passenger details missing in .env (PAX_*)"})
            self.notifier.notify("❌ Booking failed", "Passenger details missing — fill PAX_* in .env.", urgent=True)
            return {"ok": False, "error": "passenger details missing"}
        try:
            prev = a.get("result") if isinstance(a.get("result"), dict) else {}
            if a["status"] == "held" and prev.get("order_id"):
                order = self.duffel.get_order(prev["order_id"])
                amt = order.get("total_amount", f"{a['price']:.2f}")
                self.duffel.pay_order(prev["order_id"], amt, order.get("total_currency", a["currency"]))
                order = self.duffel.get_order(prev["order_id"])
            else:
                if a.get("offer_id"):
                    # Re-fetch the offer to confirm it's still bookable at the same price.
                    offer = self.duffel.get_offer(a["offer_id"])
                else:
                    # Proposed before Duffel was configured: price it live now.
                    fresh = self.duffel.offers(a["origin"], a["destination"], a["depart_date"], a["cabin"])
                    if not fresh:
                        self.db.set_approval(approval_id, "failed", {"error": "no bookable offer on Duffel for this trip"})
                        return {"ok": False, "error": "no bookable offer on Duffel for this trip", "booking_url": self._booking_link(a)}
                    offer = self.duffel.get_offer(fresh[0].offer_id)
                live_price = float(offer["total_amount"])
                if live_price > float(a["price"]) * 1.05:
                    self.db.set_approval(approval_id, "failed", {"error": f"price moved to {live_price}"})
                    self.notifier.notify("❌ Not booked", f"Price moved from ${a['price']:.0f} to ${live_price:.0f} before booking. Approval #{approval_id} cancelled.", urgent=True)
                    return {"ok": False, "error": "price moved"}
                order = self.duffel.create_order(offer["id"], self.env.pax, offer["total_amount"], offer["total_currency"], hold=False)
            res = {"order_id": order.get("id"), "booking_reference": order.get("booking_reference"),
                   "total": order.get("total_amount"), "currency": order.get("total_currency"), "live": self.duffel.is_live}
            self.db.set_approval(approval_id, "booked", res)
            mode = "LIVE" if self.duffel.is_live else "TEST"
            self.notifier.notify(f"🎉 Booked ({mode})", f"{a['summary']}\nPNR {res['booking_reference']} · {res['currency']} {res['total']}", urgent=True)
            return {"ok": True, **res}
        except DuffelError as e:
            self.db.set_approval(approval_id, "failed", {"error": str(e)})
            self.notifier.notify("❌ Booking failed", f"Approval #{approval_id}: {e}", urgent=True)
            return {"ok": False, "error": str(e)}

    def decide(self, approval_id: int, decision: str) -> dict[str, Any]:
        a = self.db.approval(approval_id)
        if not a:
            return {"ok": False, "error": "no such approval"}
        if a["status"] not in ("pending", "held"):
            return {"ok": False, "error": f"already {a['status']}"}
        if datetime.fromisoformat(a["expires_at"]) < datetime.now(timezone.utc):
            self.db.set_approval(approval_id, "expired")
            return {"ok": False, "error": "expired"}
        if decision == "skip":
            self.db.set_approval(approval_id, "skipped")
            return {"ok": True, "status": "skipped"}
        if a["status"] != "held":
            self.db.set_approval(approval_id, "approved")
        return self.execute(approval_id)
