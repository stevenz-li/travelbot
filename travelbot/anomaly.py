"""Abnormally-low-fare detection.

Two signals, either can fire:
  * Relative: price vs. the route's rolling baseline (median + MAD robust z-score).
  * Absolute: price per great-circle mile below a cabin-specific floor
    (catches mistake fares on routes with no history yet).

Tiers: deal < steal < mistake."""

from __future__ import annotations

import statistics
from dataclasses import dataclass

from .airports import distance_miles

TIER_RANK = {"none": 0, "deal": 1, "steal": 2, "mistake": 3}


@dataclass
class Verdict:
    tier: str                  # none | deal | steal | mistake
    baseline: float | None     # rolling median
    ratio: float | None        # price / baseline
    z: float | None            # robust z
    cents_per_mile: float | None
    reasons: list[str]

    @property
    def is_deal(self) -> bool:
        return self.tier != "none"


def robust_z(x: float, history: list[float]) -> tuple[float | None, float | None]:
    if len(history) < 3:
        return None, None
    med = statistics.median(history)
    mad = statistics.median(abs(h - med) for h in history)
    if mad == 0:
        # fall back to std-dev if the history is too flat
        sd = statistics.pstdev(history) or 1.0
        return med, (x - med) / sd
    return med, 0.6745 * (x - med) / mad


def evaluate(price: float, history: list[float], origin: str, destination: str, cabin: str, cfg: dict) -> Verdict:
    a = cfg["anomaly"]
    reasons: list[str] = []
    tier = "none"

    cap = float(a["max_price_to_alert"].get(cabin, 1e9))
    if price > cap:
        return Verdict("none", None, None, None, None, [f"above alert cap ${cap:.0f}"])

    # absolute floor
    dist = distance_miles(origin, destination)
    cpm = (price / dist * 100.0) if dist else None
    floor = float(a["cents_per_mile_floor"].get(cabin, 0))
    if cpm is not None and floor and cpm < floor:
        tier = "mistake"
        reasons.append(f"{cpm:.2f}¢/mi is below the {cabin} floor of {floor}¢/mi")

    # relative
    baseline = ratio = z = None
    if len(history) >= int(a["min_samples"]):
        baseline, z = robust_z(price, history)
        if baseline:
            ratio = price / baseline
            if ratio <= a["mistake_ratio"]:
                t = "mistake"
            elif ratio <= a["steal_ratio"]:
                t = "steal"
            elif ratio <= a["deal_ratio"]:
                t = "deal"
            else:
                t = "none"
            # z-only trigger: guards against a very tight history turning a 5% dip into a "deal".
            if z is not None and z <= a["mad_z_threshold"] and t == "none" and ratio <= float(a.get("z_max_ratio", 0.85)):
                t = "deal"
                reasons.append(f"robust z={z:.1f}")
            if t != "none":
                reasons.append(f"{ratio*100:.0f}% of {len(history)}-sample median ${baseline:.0f}")
            if TIER_RANK[t] > TIER_RANK[tier]:
                tier = t
    elif tier == "none":
        reasons.append(f"building baseline ({len(history)}/{a['min_samples']} samples)")

    return Verdict(tier, baseline, ratio, z, cpm, reasons)


def evaluate_rakuten(rate: float, history: list[float], alert_at: float, spike_mult: float) -> tuple[bool, str]:
    reasons = []
    if rate >= alert_at:
        reasons.append(f"{rate:g}% ≥ your {alert_at:g}% threshold")
    if len(history) >= 5:
        med = statistics.median(history)
        if med > 0 and rate >= med * spike_mult:
            reasons.append(f"{rate / med:.1f}× the 30-day median ({med:g}%)")
    return bool(reasons), "; ".join(reasons)
