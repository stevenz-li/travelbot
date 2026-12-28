from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config.yaml"
DATA_DIR = Path(os.environ.get("TRAVELBOT_DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / "travelbot.db"

load_dotenv(ROOT / ".env")


@dataclass
class Env:
    seats_aero_key: str = field(default_factory=lambda: os.getenv("SEATS_AERO_API_KEY", "").strip())
    pointsyeah_refresh_token: str = field(default_factory=lambda: os.getenv("POINTSYEAH_REFRESH_TOKEN", "").strip())
    travelpayouts_token: str = field(default_factory=lambda: os.getenv("TRAVELPAYOUTS_TOKEN", "").strip())
    google_flights_proxy: str = field(default_factory=lambda: os.getenv("GOOGLE_FLIGHTS_PROXY", "").strip())
    duffel_token: str = field(default_factory=lambda: os.getenv("DUFFEL_ACCESS_TOKEN", "").strip())
    telegram_token: str = field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", "").strip())
    telegram_chat_id: str = field(default_factory=lambda: os.getenv("TELEGRAM_CHAT_ID", "").strip())
    smtp_host: str = field(default_factory=lambda: os.getenv("SMTP_HOST", "").strip())
    smtp_port: int = field(default_factory=lambda: int(os.getenv("SMTP_PORT", "587") or 587))
    smtp_user: str = field(default_factory=lambda: os.getenv("SMTP_USER", "").strip())
    smtp_password: str = field(default_factory=lambda: os.getenv("SMTP_PASSWORD", "").strip())
    alert_email_to: str = field(default_factory=lambda: os.getenv("ALERT_EMAIL_TO", "").strip())
    ntfy_topic: str = field(default_factory=lambda: os.getenv("NTFY_TOPIC", "").strip())
    whatsapp_phone: str = field(default_factory=lambda: os.getenv("WHATSAPP_PHONE", "").strip())
    callmebot_apikey: str = field(default_factory=lambda: os.getenv("CALLMEBOT_APIKEY", "").strip())
    imessage_to: str = field(default_factory=lambda: os.getenv("IMESSAGE_TO", "").strip())
    rakuten_imap_user: str = field(default_factory=lambda: (os.getenv("RAKUTEN_IMAP_USER") or os.getenv("SMTP_USER") or "").strip())
    rakuten_imap_password: str = field(default_factory=lambda: (os.getenv("RAKUTEN_IMAP_PASSWORD") or os.getenv("SMTP_PASSWORD") or "").strip())
    pax: dict[str, str] = field(default_factory=lambda: {
        "given_name": os.getenv("PAX_GIVEN_NAME", "").strip(),
        "family_name": os.getenv("PAX_FAMILY_NAME", "").strip(),
        "born_on": os.getenv("PAX_DOB", "").strip(),
        "gender": os.getenv("PAX_GENDER", "m").strip().lower()[:1] or "m",
        "email": os.getenv("PAX_EMAIL", "").strip(),
        "phone_number": os.getenv("PAX_PHONE", "").strip(),
    })

    @property
    def duffel_is_live(self) -> bool:
        return self.duffel_token.startswith("duffel_live_")

    def status(self) -> dict[str, bool]:
        return {
            "pointsyeah": bool(self.pointsyeah_refresh_token),
            "travelpayouts": bool(self.travelpayouts_token),
            "seats_aero": bool(self.seats_aero_key),
            "duffel": bool(self.duffel_token),
            "duffel_live": self.duffel_is_live,
            "telegram": bool(self.telegram_token and self.telegram_chat_id),
            "email": bool(self.smtp_host and self.smtp_user and self.smtp_password and self.alert_email_to),
            "ntfy": bool(self.ntfy_topic),
            "whatsapp": bool(self.whatsapp_phone and self.callmebot_apikey),
            "imessage": bool(self.imessage_to),
            "rakuten_imap": bool(self.rakuten_imap_user and self.rakuten_imap_password),
            "passenger": all(self.pax.get(k) for k in ("given_name", "family_name", "born_on", "email")),
        }


class Config(dict):
    """dict with attribute-style access for the YAML config."""

    def __getattr__(self, item: str) -> Any:
        try:
            v = self[item]
        except KeyError as e:
            raise AttributeError(item) from e
        return Config(v) if isinstance(v, dict) else v

    @property
    def origin_codes(self) -> list[str]:
        return list(self["origins"].keys())

    @property
    def destination_codes(self) -> list[str]:
        return [d["code"] for d in self["destinations"]]

    def region_of(self, code: str) -> str:
        for d in self["destinations"]:
            if d["code"] == code:
                return d.get("region", "unknown")
        return "unknown"

    def origin_weight(self, code: str) -> float:
        return float(self["origins"].get(code, {}).get("weight", 1.0))

    def origin_group(self, code: str) -> str:
        for g, members in self.get("origin_groups", {}).items():
            if code in members:
                return g
        return code


def load_config(path: str | os.PathLike | None = None, db: Any | None = None) -> Config:
    """Load YAML; if a DB is given, overlay user edits saved from the dashboard
    (wallet balances, watch toggles) so the UI never has to touch config.yaml."""
    p = Path(path) if path else DEFAULT_CONFIG
    with open(p) as f:
        cfg = Config(yaml.safe_load(f))
    if db is not None:
        apply_overrides(cfg, db)
    return cfg


def apply_overrides(cfg: Config, db: Any) -> Config:
    try:
        wallet = db.kv_get("wallet_override")
        if isinstance(wallet, dict):
            cfg["points"]["wallet"].update({k: int(v or 0) for k, v in wallet.items()})
        ab = db.kv_get("autobuy_override")
        if isinstance(ab, dict):
            cfg["autobuy"].update(ab)
    except Exception:
        pass
    return cfg


ENV = Env()
