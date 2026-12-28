from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from travelbot.config import Env, load_config  # noqa: E402
from travelbot.db import DB  # noqa: E402


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "t.db")


@pytest.fixture
def cfg():
    return load_config(ROOT / "config.yaml")


@pytest.fixture
def cfg_copy(cfg):
    return copy.deepcopy(cfg)


@pytest.fixture
def env(monkeypatch):
    """An Env with no credentials at all."""
    for k in ("SEATS_AERO_API_KEY", "POINTSYEAH_REFRESH_TOKEN", "DUFFEL_ACCESS_TOKEN", "TELEGRAM_BOT_TOKEN",
              "TELEGRAM_CHAT_ID", "SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "ALERT_EMAIL_TO", "NTFY_TOPIC",
              "RAKUTEN_IMAP_USER", "RAKUTEN_IMAP_PASSWORD", "PAX_GIVEN_NAME", "PAX_FAMILY_NAME", "PAX_EMAIL",
              "TRAVELBOT_I_UNDERSTAND_INSTANT_BUY"):
        monkeypatch.delenv(k, raising=False)
    return Env()


@pytest.fixture
def pax_env(monkeypatch, env):
    monkeypatch.setenv("PAX_GIVEN_NAME", "Steve")
    monkeypatch.setenv("PAX_FAMILY_NAME", "Li")
    monkeypatch.setenv("PAX_DOB", "1995-01-01")
    monkeypatch.setenv("PAX_EMAIL", "s@example.com")
    monkeypatch.setenv("PAX_PHONE", "+12125550123")
    return Env()


class FakeNotifier:
    def __init__(self):
        self.sent = []

    def notify(self, title, text, urgent=False, link=None, buttons=None):
        self.sent.append({"title": title, "text": text, "urgent": urgent, "link": link, "buttons": buttons})
        return {"fake": True}

    def any_channel(self):
        return True


@pytest.fixture
def notifier():
    return FakeNotifier()
