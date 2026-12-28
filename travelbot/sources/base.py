from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class FareQuote:
    origin: str
    destination: str
    depart_date: str          # YYYY-MM-DD
    cabin: str                # economy | business | first | premium-economy
    price: float
    currency: str = "USD"
    airline: str = ""
    stops: int = 0
    duration_min: int = 0
    source: str = ""
    offer_id: str = ""        # Duffel offer id when bookable via API
    booking_url: str = ""
    extra: dict = field(default_factory=dict)


@dataclass
class AwardQuote:
    origin: str
    destination: str
    depart_date: str
    cabin: str
    program: str              # e.g. united, aeroplan, lifemiles
    miles: int
    taxes_usd: float = 0.0
    seats: int = 0
    direct: bool = False
    airlines: str = ""
    source: str = "seats.aero"
