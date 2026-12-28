"""One-click award/fare search launchers.

Every link opens the *other* tool pre-filled for the same route, date and cabin,
so a deal found here can be cross-checked in two taps. Nothing is scraped.

point.me has no public API; Amex cardmembers get it free at https://amex.point.me/
(log in with Amex credentials). We link the prefilled public search and the Amex
entry point side by side."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote_plus, urlencode

from .sources.pointsyeah import deep_link as pointsyeah_link
from .sources.pointsyeah import seats_aero_free_link

CABIN_TITLE = {"economy": "Economy", "premium-economy": "Premium Economy", "business": "Business", "first": "First"}
POINTME_CABIN = {"economy": "economy", "premium-economy": "premium", "business": "business", "first": "first"}

AMEX_POINTME = "https://amex.point.me/"


@dataclass(frozen=True)
class Launcher:
    key: str
    label: str
    url: str
    note: str = ""
    free: bool = True


def google_flights(origin: str, dest: str, date: str, cabin: str = "economy") -> str:
    cab = {"economy": "", "premium-economy": " premium economy", "business": " business class", "first": " first class"}.get(cabin, "")
    q = f"flights from {origin} to {dest} on {date}{cab} one way"
    return "https://www.google.com/travel/flights?q=" + quote_plus(q)


def pointme(origin: str, dest: str, date: str, cabin: str = "economy", amex: bool = False) -> str:
    params = urlencode({"from": origin, "to": dest, "date": date, "cabin": POINTME_CABIN.get(cabin, "economy"), "passengers": 1})
    base = "https://amex.point.me/search?" if amex else "https://www.point.me/search?"
    return base + params


def roame(origin: str, dest: str, date: str, cabin: str = "economy") -> str:
    return "https://roame.travel/search?" + urlencode({"origin": origin, "destination": dest, "date": date, "cabin": cabin})


def awardtool(origin: str, dest: str, date: str) -> str:
    return "https://awardtool.com/search?" + urlencode({"from": origin, "to": dest, "date": date})


def all_launchers(origin: str, dest: str, date: str, cabin: str = "economy") -> list[Launcher]:
    cab_title = CABIN_TITLE.get(cabin, "Economy")
    return [
        Launcher("gf", "Google Flights", google_flights(origin, dest, date, cabin), "cash fares"),
        Launcher("py", "PointsYeah", pointsyeah_link(origin, dest, date, cab_title), "free award search, 20+ programs"),
        Launcher("pm", "point.me", pointme(origin, dest, date, cabin), "search on point.me"),
        Launcher("pma", "point.me via Amex", pointme(origin, dest, date, cabin, amex=True), "free for Amex cardmembers at amex.point.me"),
        Launcher("sa", "Seats.aero", seats_aero_free_link(origin, dest, date), "cached availability, free tier 60 days out"),
        Launcher("ro", "Roame", roame(origin, dest, date, cabin), "award search"),
    ]


def compact(origin: str, dest: str, date: str, cabin: str = "economy") -> list[Launcher]:
    """The four we show inline on rows."""
    keys = {"gf", "py", "pma", "sa"}
    return [l for l in all_launchers(origin, dest, date, cabin) if l.key in keys]
