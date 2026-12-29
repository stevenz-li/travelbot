"""Turns a verdict + origin preference into one comparable score, and builds
human-readable summaries. EWR gets its Amtrak bonus here."""

from __future__ import annotations

from .airports import city
from .anomaly import TIER_RANK, Verdict

AMTRAK_NOTE = {"EWR": "Amtrak → Newark Penn, NJ Transit 1 stop to EWR.",
               "JFK": "LIRR/AirTrain from Penn.", "LGA": "Q70/taxi from Midtown.",
               "PHL": "Regional Rail/Amtrak to Airport line.", "LAX": "", "SFO": "BART direct to SFO."}


def score(price: float, verdict: Verdict, origin: str, cfg: dict) -> float:
    """Higher is better. Dominated by tier and discount depth; origin weight nudges ties."""
    base = TIER_RANK.get(verdict.tier, 0) * 100.0
    depth = (1.0 - verdict.ratio) * 100.0 if verdict.ratio else 0.0
    zed = max(-(verdict.z or 0.0), 0.0) * 5.0
    w = cfg_origin_weight(cfg, origin)
    return round((base + depth + zed) * w, 1)


def cfg_origin_weight(cfg: dict, origin: str) -> float:
    try:
        return float(cfg["origins"].get(origin, {}).get("weight", 1.0))
    except Exception:
        return 1.0


def fare_summary(origin: str, dest: str, date: str, cabin: str, price: float, airline: str, stops: int, verdict: Verdict) -> str:
    tier = {"mistake": "🚨 MISTAKE FARE?", "steal": "🔥 STEAL", "deal": "✅ DEAL"}.get(verdict.tier, "")
    stops_txt = "nonstop" if stops == 0 else f"{stops} stop{'s' if stops > 1 else ''}"
    base = f" (usually ~${verdict.baseline:.0f})" if verdict.baseline else ""
    note = AMTRAK_NOTE.get(origin, "")
    return (f"{tier} {origin}→{dest} ({city(dest)}) {date} {cabin}: ${price:.0f}{base} "
            f"on {airline or 'n/a'}, {stops_txt}." + (f" {note}" if note else ""))


def award_summary(origin: str, dest: str, date: str, cabin: str, program_label: str, miles: int, taxes: float,
                  cpp_val: float | None, rec_text: str) -> str:
    v = f" = {cpp_val}¢/pt" if cpp_val else ""
    return (f"💎 AWARD {origin}→{dest} ({city(dest)}) {date} {cabin}: {miles:,} {program_label} + ${taxes:.0f}{v}. {rec_text}")
