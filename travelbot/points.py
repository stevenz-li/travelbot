"""Points & redemption engine.

Answers three questions for any award seat:
  1. What's it worth? cpp = (cash price − taxes) / miles × 100
  2. Which of MY currencies can get there? (transfer partners, ratios, bonuses)
  3. Is it better than paying cash / using the portal? (vs baseline_cpp)
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Transferable currency -> {program: ratio}  (points you give : miles you get, as a multiplier)
# Ratios are the standard published ones; promo bonuses go in `TRANSFER_BONUSES`.
TRANSFER_PARTNERS: dict[str, dict[str, float]] = {
    "chase_ur": {
        "united": 1.0, "aeroplan": 1.0, "flyingblue": 1.0, "virgin_atlantic": 1.0, "avios": 1.0,
        "iberia": 1.0, "emirates": 1.0, "jetblue": 1.0, "krisflyer": 1.0, "hyatt": 1.0,
    },
    "amex_mr": {
        "aeroplan": 1.0, "flyingblue": 1.0, "virgin_atlantic": 1.0, "avios": 1.0, "iberia": 1.0,
        "delta": 1.0, "emirates": 1.0, "etihad": 1.0, "qatar": 1.0, "krisflyer": 1.0,
        "lifemiles": 1.0, "aeromexico": 1.6, "jetblue": 0.8, "hawaiian": 1.0, "cathay": 1.0, "ana": 1.0, "velocity": 1.0,
    },
    "capital_one": {
        "aeroplan": 1.0, "flyingblue": 1.0, "virgin_atlantic": 1.0, "avios": 1.0, "emirates": 1.0,
        "etihad": 1.0, "qatar": 1.0, "krisflyer": 1.0, "lifemiles": 1.0, "turkish": 1.0,
        "cathay": 1.0, "finnair": 1.0, "eurobonus": 1.0, "aeromexico": 1.0, "jetblue": 0.6, "velocity": 1.0,
    },
    "citi_ty": {
        "aeroplan": 1.0, "flyingblue": 1.0, "virgin_atlantic": 1.0, "avios": 1.0, "emirates": 1.0,
        "etihad": 1.0, "qatar": 1.0, "krisflyer": 1.0, "lifemiles": 1.0, "turkish": 1.0,
        "cathay": 1.0, "eurobonus": 1.0, "jetblue": 1.0, "american": 1.0, "aeromexico": 1.0, "velocity": 1.0,
    },
    "bilt": {
        "united": 1.0, "aeroplan": 1.0, "flyingblue": 1.0, "virgin_atlantic": 1.0, "avios": 1.0,
        "iberia": 1.0, "emirates": 1.0, "cathay": 1.0, "turkish": 1.0, "alaska": 1.0, "hyatt": 1.0,
    },
    # airline programs map to themselves
    "united": {"united": 1.0}, "american": {"american": 1.0}, "delta": {"delta": 1.0}, "alaska": {"alaska": 1.0},
}

# Temporary transfer bonuses: (currency, program) -> bonus multiplier (e.g. 1.3 for 30%)
TRANSFER_BONUSES: dict[tuple[str, str], float] = {}

# Which programs commonly price awards operated by which alliance — used only for hints.
PROGRAM_LABEL = {
    "united": "United MileagePlus", "aeroplan": "Air Canada Aeroplan", "lifemiles": "Avianca LifeMiles",
    "flyingblue": "Air France/KLM Flying Blue", "virgin_atlantic": "Virgin Atlantic Flying Club",
    "avios": "British Airways Avios", "iberia": "Iberia Plus", "american": "American AAdvantage",
    "delta": "Delta SkyMiles", "alaska": "Alaska Mileage Plan", "jetblue": "JetBlue TrueBlue",
    "emirates": "Emirates Skywards", "etihad": "Etihad Guest", "qatar": "Qatar Privilege Club",
    "krisflyer": "Singapore KrisFlyer", "turkish": "Turkish Miles&Smiles", "qantas": "Qantas FF",
    "velocity": "Virgin Australia Velocity", "eurobonus": "SAS EuroBonus", "finnair": "Finnair Plus",
    "aeromexico": "Aeromexico Rewards", "cathay": "Cathay Asia Miles", "ana": "ANA Mileage Club",
    "smiles": "GOL Smiles", "azul": "Azul Fidelidade", "ethiopian": "ShebaMiles", "connectmiles": "Copa ConnectMiles",
    "saudia": "Saudia Alfursan", "miles_and_more": "Lufthansa Miles & More", "aerolineas": "Aerolíneas Plus",
    "spirit": "Spirit Free Spirit", "hyatt": "World of Hyatt",
}

CURRENCY_LABEL = {"chase_ur": "Chase UR", "amex_mr": "Amex MR", "capital_one": "Capital One", "citi_ty": "Citi TY",
                  "bilt": "Bilt", "united": "United", "american": "AA", "delta": "Delta", "alaska": "Alaska"}


def cpp(cash_price: float, miles: int, taxes_usd: float = 0.0) -> float | None:
    if miles <= 0:
        return None
    return round(max(cash_price - taxes_usd, 0) / miles * 100.0, 2)


@dataclass
class FundingOption:
    currency: str
    points_needed: int
    have: int
    ratio: float
    bonus: float
    covers: bool
    baseline_cpp: float
    label: str = field(init=False)

    def __post_init__(self) -> None:
        self.label = CURRENCY_LABEL.get(self.currency, self.currency)


def funding_options(program: str, miles: int, wallet: dict[str, int], baseline_cpp: dict[str, float]) -> list[FundingOption]:
    out: list[FundingOption] = []
    for cur, partners in TRANSFER_PARTNERS.items():
        if program not in partners:
            continue
        ratio = partners[program]
        bonus = TRANSFER_BONUSES.get((cur, program), 1.0)
        need = int(-(-miles // (ratio * bonus)))  # ceil
        have = int(wallet.get(cur, 0) or 0)
        out.append(FundingOption(cur, need, have, ratio, bonus, have >= need, float(baseline_cpp.get(cur, 1.0))))
    # best first: options you can afford, then by lowest points needed
    out.sort(key=lambda o: (not o.covers, o.points_needed))
    return out


@dataclass
class Recommendation:
    verdict: str              # BOOK_AWARD | PAY_CASH | NO_CASH_REF | UNFUNDED_BUT_GREAT
    cpp: float | None
    best_option: FundingOption | None
    options: list[FundingOption]
    explanation: str


def recommend(cash_price: float | None, miles: int, taxes_usd: float, program: str, cfg: dict) -> Recommendation:
    p = cfg["points"]
    opts = funding_options(program, miles, p["wallet"], p["baseline_cpp"])
    best = opts[0] if opts else None
    if cash_price is None:
        return Recommendation("NO_CASH_REF", None, best, opts, "No cash fare observed yet to compare against.")
    value = cpp(cash_price, miles, taxes_usd)
    if value is None:
        return Recommendation("PAY_CASH", None, best, opts, "Invalid award.")
    mult = float(p["great_redemption_multiplier"])
    if best is None:
        return Recommendation("PAY_CASH", value, None, opts,
                              f"{value}¢/pt, but none of your currencies transfer to {PROGRAM_LABEL.get(program, program)}.")
    threshold = best.baseline_cpp * mult
    if value >= threshold:
        if best.covers:
            return Recommendation("BOOK_AWARD", value, best, opts,
                                  f"{value}¢/pt beats your {best.label} baseline ({best.baseline_cpp}¢) by {value / best.baseline_cpp:.1f}×. "
                                  f"Transfer {best.points_needed:,} {best.label} → {PROGRAM_LABEL.get(program, program)}.")
        return Recommendation("UNFUNDED_BUT_GREAT", value, best, opts,
                              f"{value}¢/pt is excellent but you're short: need {best.points_needed:,} {best.label}, have {best.have:,}.")
    return Recommendation("PAY_CASH", value, best, opts,
                          f"{value}¢/pt < {threshold:.1f}¢ target — pay cash (${cash_price:.0f}) and keep the points.")


def wallet_summary(cfg: dict) -> list[dict]:
    p = cfg["points"]
    rows = []
    for cur, bal in p["wallet"].items():
        base = float(p["baseline_cpp"].get(cur, 1.0))
        portal = float(p.get("portal_cpp", {}).get(cur, 0) or 0)
        rows.append({
            "currency": cur, "label": CURRENCY_LABEL.get(cur, cur), "balance": int(bal or 0),
            "baseline_cpp": base, "floor_value_usd": round(int(bal or 0) * base / 100, 2),
            "portal_value_usd": round(int(bal or 0) * portal / 100, 2) if portal else None,
            "partners": sorted(TRANSFER_PARTNERS.get(cur, {}).keys()),
        })
    return rows
