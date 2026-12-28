"""Cash-fare scanning via Google Flights (fast-flights library).

No API key required. Volume is kept low and staggered — this is a personal
tracker, not a crawler. Fails soft: any error returns [] and is logged."""

from __future__ import annotations

import logging
import os
import time
from typing import Iterable

from .base import FareQuote

log = logging.getLogger(__name__)

_SEAT = {"economy": "economy", "premium-economy": "premium-economy", "business": "business", "first": "first"}


class GoogleBlocked(RuntimeError):
    """Google served its 'unusual traffic' CAPTCHA page. Happens on datacenter IPs
    (cloud VMs, GitHub Actions) or after too many rapid requests from one IP."""


_debug_saved = False


def _save_debug(html: str, tag: str) -> None:
    """Keep the first unparseable page per process so a markup change can be diagnosed."""
    global _debug_saved
    if _debug_saved:
        return
    try:
        from ..config import DATA_DIR
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        (DATA_DIR / "google_last_unparsed.html").write_text(html)
        (DATA_DIR / "google_last_unparsed.txt").write_text(tag)
        _debug_saved = True
        log.warning("Google Flights page could not be parsed (%s); saved to data/google_last_unparsed.html", tag)
    except Exception:
        pass


def _is_block_page(html: str) -> bool:
    """CAPTCHA page, or the JS 'Verifying your request…' interstitial Google shows after bursts.
    Either way we stop for this run; the next run (hours later) usually goes through."""
    h = html[:30000].lower()
    return (("unusual traffic" in h and "captcha" in h) or 'id="captcha-form"' in h or "recaptcha/enterprise.js" in h
            or "sgsync-verification" in h or ("verifying your request" in h and 'class="ds:1"' not in html))


def _booking_url(origin: str, dest: str, date: str, cabin: str) -> str:
    # Plain Google Flights deep link; opens the same search for a human.
    cab = {"economy": "", "business": " business class", "first": " first class"}.get(cabin, "")
    q = f"flights from {origin} to {dest} on {date}{cab} one way".replace(" ", "%20")
    return f"https://www.google.com/travel/flights?q={q}"


_session = None


def _fetch_html(q, proxy: str | None) -> str:
    """One primp client per process (cookies persist across requests in a scan), instead of
    fast-flights' default of a fresh cookieless client per request."""
    global _session
    from primp import Client
    if _session is None or getattr(_session, "_tb_proxy", None) != proxy:
        _session = Client(impersonate="chrome_145", impersonate_os="macos", referer=True, proxy=proxy, cookie_store=True)
        _session._tb_proxy = proxy  # type: ignore[attr-defined]
    return _session.get("https://www.google.com/travel/flights", params=q.params()).text


def search(origin: str, dest: str, date: str, cabin: str = "economy", max_stops: int | None = 1,
           proxy: str | None = None) -> list[FareQuote]:
    try:
        from fast_flights import FlightQuery, Passengers, create_query  # lazy import
        from fast_flights.parser import parse as _parse
    except Exception as e:  # pragma: no cover
        log.warning("fast-flights not installed: %s", e)
        return []

    proxy = proxy or os.environ.get("GOOGLE_FLIGHTS_PROXY") or None
    try:
        q = create_query(
            flights=[FlightQuery(date=date, from_airport=origin, to_airport=dest, max_stops=max_stops)],
            seat=_SEAT.get(cabin, "economy"),
            trip="one-way",
            passengers=Passengers(adults=1),
            currency="USD",
            language="en-US",
            hide_separate_and_self_transfer=True,
        )
        html = _fetch_html(q, proxy)
        if _is_block_page(html):
            raise GoogleBlocked("Google Flights is rate-limiting this IP (verification/CAPTCHA page). "
                                "It clears on its own after a pause; lower scan.google_max_requests_per_run, "
                                "or add a free TRAVELPAYOUTS_TOKEN so fares keep flowing meanwhile.")
        try:
            results = _parse(html)
        except Exception as e:
            _save_debug(html, f"{origin}-{dest}-{date}-{cabin}")
            raise
    except GoogleBlocked:
        raise
    except Exception as e:
        log.info("google flights %s-%s %s %s: %s", origin, dest, date, cabin, type(e).__name__)
        return []

    out: list[FareQuote] = []
    for r in results or []:
        try:
            price = float(getattr(r, "price", 0) or 0)
            if price <= 0:
                continue
            legs = getattr(r, "flights", []) or []
            airline = ", ".join(getattr(r, "airlines", []) or []) or (legs[0].airline if legs and hasattr(legs[0], "airline") else "")
            dur = sum(int(getattr(l, "duration", 0) or 0) for l in legs)
            out.append(FareQuote(
                origin=origin, destination=dest, depart_date=date, cabin=cabin,
                price=price, currency="USD", airline=airline, stops=max(len(legs) - 1, 0),
                duration_min=dur, source="google_flights",
                booking_url=_booking_url(origin, dest, date, cabin),
            ))
        except Exception as e:  # pragma: no cover
            log.debug("skip malformed result: %s", e)
    return out


def cheapest(origin: str, dest: str, date: str, cabin: str = "economy", max_stops: int | None = 1,
             proxy: str | None = None) -> FareQuote | None:
    rs = search(origin, dest, date, cabin, max_stops, proxy)
    return min(rs, key=lambda f: f.price) if rs else None


def scan_many(pairs: Iterable[tuple[str, str, str, str]], stagger: float = 1.5, max_stops: int | None = 1,
              proxy: str | None = None) -> list[FareQuote]:
    """Scan many pairs. Stops at the first CAPTCHA block (re-raises GoogleBlocked with
    partial results attached as .partial) so a blocked IP isn't hammered further."""
    out: list[FareQuote] = []
    for i, (o, d, date, cabin) in enumerate(pairs):
        if i:
            time.sleep(stagger)
        try:
            f = cheapest(o, d, date, cabin, max_stops, proxy)
        except GoogleBlocked as e:
            e.partial = out  # type: ignore[attr-defined]
            raise
        if f:
            out.append(f)
    return out
