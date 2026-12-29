"""Points playbook: well-known award sweet spots, by region, with the transferable
currencies that reach each program. These are published award-chart prices (one-way,
per person, miles) — a planning tool, NOT live availability. Every row links to a live
check (PointsYeah / point.me / Seats.aero). Update the table when charts change."""

from __future__ import annotations

from dataclasses import dataclass, field

from .points import TRANSFER_PARTNERS, PROGRAM_LABEL, CURRENCY_LABEL


@dataclass
class SweetSpot:
    region: str            # matches config destinations[].region
    cabin: str             # economy | business | first
    program: str           # program id as in points.py
    miles: int             # one-way, per person (typical saver / published)
    note: str
    from_coasts: tuple[str, ...] = ("east", "west")  # which home coast it applies to
    sample_routes: tuple[str, ...] = ()
    taxes_hint: str = ""


# Home airport → coast (used to filter spots that only make sense from one side)
COAST = {"EWR": "east", "JFK": "east", "LGA": "east", "PHL": "east", "LAX": "west", "SFO": "west"}

SWEET_SPOTS: list[SweetSpot] = [
    # ── Europe ──────────────────────────────────────────────────────────────
    SweetSpot("europe", "business", "flyingblue", 50000, "Flying Blue Promo Rewards drop this to ~35–45k monthly; NYC/PHL→CDG/AMS is the classic.", ("east",), ("JFK-CDG", "EWR-AMS", "PHL-CDG"), "~$200–300 surcharges"),
    SweetSpot("europe", "business", "flyingblue", 60000, "Air France/KLM from LAX; watch monthly Promo Rewards.", ("west",), ("LAX-CDG", "LAX-AMS"), "~$200–300"),
    SweetSpot("europe", "business", "aeroplan", 60000, "Aeroplan NA→Europe (≤6,000 mi) on Star Alliance (United, Lufthansa, SWISS, TAP). Low taxes.", ("east",), ("EWR-LIS", "EWR-LHR", "PHL-FRA"), "~$50–100"),
    SweetSpot("europe", "business", "aeroplan", 70000, "Aeroplan 6,001–8,000 mi band from the West Coast.", ("west",), ("LAX-LHR", "LAX-FRA"), "~$50–100"),
    SweetSpot("europe", "business", "lifemiles", 63000, "LifeMiles Star Alliance business, no fuel surcharges. Fewer seats shown than Aeroplan.", ("east", "west"), ("EWR-FCO", "LAX-ZRH"), "~$50"),
    SweetSpot("europe", "business", "virgin_atlantic", 47500, "Virgin Atlantic Upper Class JFK→LHR off-peak (peak 57.5k) — but ~$900 surcharges.", ("east",), ("JFK-LHR",), "~$900 (high)"),
    SweetSpot("europe", "economy", "avios", 26000, "Avios off-peak to London from the East Coast; Aer Lingus via Iberia/BA books cheaply with low fees (Dublin ~13k).", ("east",), ("JFK-LHR", "PHL-DUB", "EWR-DUB"), "Aer Lingus low; BA high"),
    SweetSpot("europe", "economy", "aeroplan", 35000, "Aeroplan economy to Europe (≤6,000 mi).", ("east",), ("EWR-LIS", "PHL-DUB"), "~$50"),
    SweetSpot("europe", "economy", "flyingblue", 25000, "Flying Blue economy, often 15–20k on promo.", ("east", "west"), ("JFK-CDG", "LAX-AMS"), "~$100–150"),
    SweetSpot("europe", "first", "miles_and_more", 110000, "Lufthansa First (only bookable 14 days out via partners). Aeroplan ~100k when space opens.", ("east", "west"), ("JFK-FRA", "LAX-MUC"), "~$500"),
    # ── Asia ────────────────────────────────────────────────────────────────
    SweetSpot("asia", "business", "virgin_atlantic", 47500, "ANA business via Virgin Atlantic (West Coast → Japan, ROUND-TRIP pricing is 90k; 47.5k shown per direction equivalent). Legendary value; space is scarce.", ("west",), ("LAX-HND", "LAX-NRT"), "~$100–200"),
    SweetSpot("asia", "first", "virgin_atlantic", 60000, "ANA First via Virgin Atlantic (shown per direction; sold as 120k round-trip from West Coast). Hardest ticket in the hobby.", ("west",), ("LAX-HND", "SFO-HND"), "~$100–200"),
    SweetSpot("asia", "business", "aeroplan", 75000, "Aeroplan NA→Japan/Korea/Taiwan on ANA/EVA/Asiana/United (11,001+ mi band 85k from East Coast).", ("west",), ("LAX-NRT", "LAX-ICN", "LAX-TPE"), "~$50–100"),
    SweetSpot("asia", "business", "aeroplan", 87500, "Aeroplan East Coast → North Asia (United/ANA/EVA).", ("east",), ("EWR-NRT", "JFK-ICN", "EWR-TPE"), "~$50–100"),
    SweetSpot("asia", "business", "krisflyer", 95000, "Singapore Airlines own metal, Saver (JFK/EWR→SIN nonstop ~99k; LAX→NRT/SIN ~95k). Amex/Chase/Citi/C1 all transfer.", ("east", "west"), ("EWR-SIN", "JFK-SIN", "LAX-NRT"), "~$50"),
    SweetSpot("asia", "business", "lifemiles", 75000, "LifeMiles Star Alliance to Asia; no surcharges.", ("east", "west"), ("LAX-ICN", "EWR-HKG"), "~$50"),
    SweetSpot("asia", "business", "cathay", 85000, "Cathay Pacific business via Asia Miles (Amex/Citi/C1/Bilt) — LAX/JFK→HKG.", ("east", "west"), ("LAX-HKG", "JFK-HKG"), "~$150"),
    SweetSpot("asia", "economy", "aeroplan", 55000, "Aeroplan economy West Coast → Japan; United saver often 35–40k.", ("west",), ("LAX-NRT",), "~$50"),
    SweetSpot("asia", "business", "turkish", 45000, "Turkish Miles&Smiles Star Alliance business to Asia (via IST or direct partners) — chart bargain; phone/web booking quirks.", ("east", "west"), ("EWR-BKK", "LAX-TPE"), "varies"),
    # ── Middle East ─────────────────────────────────────────────────────────
    SweetSpot("middle_east", "business", "avios", 70000, "Qatar Qsuites via Avios (Qatar Avios/BA Avios) from JFK/PHL/LAX→DOH; off-peak pricing.", ("east", "west"), ("PHL-DOH", "JFK-DOH", "LAX-DOH"), "~$100–200"),
    SweetSpot("middle_east", "first", "emirates", 136250, "Emirates First via Skywards (Amex/Chase/C1/Citi/Bilt) JFK→DXB; surcharges ~$300–600.", ("east",), ("JFK-DXB",), "~$300–600"),
    SweetSpot("middle_east", "business", "etihad", 88000, "Etihad business JFK→AUH on Etihad Guest (Amex/Citi/C1).", ("east",), ("JFK-AUH",), "~$100"),
    # ── Oceania ─────────────────────────────────────────────────────────────
    SweetSpot("oceania", "business", "aeroplan", 85000, "Aeroplan West Coast → Australia/NZ on United/Air NZ (11,001+ mi).", ("west",), ("LAX-SYD", "LAX-AKL"), "~$50–100"),
    SweetSpot("oceania", "business", "velocity", 95000, "Virgin Australia business LAX→SYD/MEL via Velocity (Amex/C1/Citi).", ("west",), ("LAX-SYD", "LAX-MEL"), "~$150"),
    SweetSpot("oceania", "economy", "aeroplan", 45000, "Aeroplan economy to Australia; United saver sometimes 40k.", ("west",), ("LAX-SYD",), "~$50"),
    # ── Africa ──────────────────────────────────────────────────────────────
    SweetSpot("africa", "business", "aeroplan", 90000, "Aeroplan to Africa via Europe (Star Alliance: Ethiopian, SWISS, Lufthansa).", ("east", "west"), ("EWR-JNB", "JFK-NBO"), "~$100"),
    SweetSpot("africa", "business", "virgin_atlantic", 57500, "Virgin Atlantic Upper Class JFK→LHR then Virgin/partners onward — or Virgin's own JNB/CPT flights ex-LHR.", ("east",), ("JFK-JNB",), "high surcharges"),
    # ── Americas / Caribbean / Hawaii ───────────────────────────────────────
    SweetSpot("americas", "business", "aeroplan", 60000, "Aeroplan NA→South America (Copa/Avianca/United).", ("east", "west"), ("EWR-GRU", "LAX-LIM", "JFK-EZE"), "~$50"),
    SweetSpot("americas", "economy", "avios", 15000, "Avios short-haul: JFK/PHL→Caribbean/Central America on AA/Iberia partners; distance-based.", ("east",), ("PHL-CUN", "JFK-SJU"), "~$5–50"),
    SweetSpot("americas", "economy", "flyingblue", 17500, "Flying Blue to Mexico/Caribbean via Air France partner awards on Delta/Aeromexico.", ("east", "west"), ("LAX-CUN", "JFK-SJO"), "~$50"),
    SweetSpot("americas", "economy", "jetblue", 12000, "JetBlue TrueBlue revenue-based: JFK/EWR→SJU/CUN often 8–14k each way. Amex 1:0.8, Chase/Citi 1:1.", ("east",), ("JFK-SJU", "EWR-CUN"), "~$5–40"),
    SweetSpot("domestic_long", "economy", "avios", 13000, "Hawaii on Alaska/AA with Avios (distance band ≤3,000 mi LAX→HNL = 13k off-peak).", ("west",), ("LAX-HNL", "LAX-OGG"), "~$6"),
    SweetSpot("domestic_long", "business", "virgin_atlantic", 30000, "Delta One LAX→HNL via Virgin Atlantic partner award (when Delta releases space).", ("west",), ("LAX-HNL",), "~$6"),
    SweetSpot("domestic_long", "economy", "turkish", 15000, "United to Hawaii via Turkish Miles&Smiles (7.5k economy one-way from mainland in the old chart; verify current).", ("west", "east"), ("LAX-HNL", "EWR-HNL"), "~$6"),
]


def currencies_for(program: str) -> list[str]:
    return [cur for cur, partners in TRANSFER_PARTNERS.items() if program in partners and cur in CURRENCY_LABEL]


def playbook(cfg: dict, wallet: dict[str, int], origins: list[str], regions: list[str] | None = None) -> list[dict]:
    """Rows the user can afford (or almost), ranked by what their biggest balance reaches."""
    have = {k: int(v or 0) for k, v in wallet.items()}
    coasts = {COAST.get(o, "east") for o in origins}
    out: list[dict] = []
    for sp in SWEET_SPOTS:
        if regions and sp.region not in regions:
            continue
        if not (set(sp.from_coasts) & coasts):
            continue
        funders = []
        for cur in currencies_for(sp.program):
            ratio = TRANSFER_PARTNERS[cur][sp.program]
            need = int(-(-sp.miles // ratio))
            funders.append({"currency": cur, "label": CURRENCY_LABEL[cur], "need": need, "have": have.get(cur, 0),
                            "covers": have.get(cur, 0) >= need, "trips": have.get(cur, 0) // need if need else 0})
        funders.sort(key=lambda f: (-f["covers"], f["need"]))
        best = funders[0] if funders else None
        out.append({
            "region": sp.region, "cabin": sp.cabin, "program": sp.program, "program_label": PROGRAM_LABEL.get(sp.program, sp.program),
            "miles": sp.miles, "note": sp.note, "taxes": sp.taxes_hint, "routes": list(sp.sample_routes),
            "funders": funders, "best": best, "affordable": bool(best and best["covers"]),
            "trips": best["trips"] if best else 0,
        })
    out.sort(key=lambda r: (not r["affordable"], {"first": 0, "business": 1, "economy": 2}[r["cabin"]], r["miles"]))
    return out
