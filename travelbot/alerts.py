"""Notifications: Telegram (inline Approve/Skip buttons), WhatsApp (CallMeBot),
iMessage (macOS Messages), ntfy push, email.
All channels are optional; whichever is configured gets used."""

from __future__ import annotations

import logging
import platform
import smtplib
import subprocess
from datetime import datetime
from email.message import EmailMessage
from typing import Any
from zoneinfo import ZoneInfo

import requests

from .config import ENV, Env

log = logging.getLogger(__name__)


class Notifier:
    def __init__(self, env: Env | None = None, cfg: dict | None = None):
        self.env = env or ENV
        self.cfg = cfg or {}

    # ── policy ───────────────────────────────────────────────────────────────
    def in_quiet_hours(self) -> bool:
        q = (self.cfg.get("alerts") or {}).get("quiet_hours_local")
        if not q:
            return False
        now = datetime.now(ZoneInfo(q.get("tz", "UTC")))
        s, e = int(q.get("start", 0)), int(q.get("end", 0))
        if s == e:
            return False
        return (s <= now.hour < e) if s < e else (now.hour >= s or now.hour < e)

    # ── senders ──────────────────────────────────────────────────────────────
    def telegram(self, text: str, buttons: list[list[dict[str, str]]] | None = None, urgent: bool = False) -> bool:
        if not (self.env.telegram_token and self.env.telegram_chat_id):
            return False
        payload: dict[str, Any] = {"chat_id": self.env.telegram_chat_id, "text": text[:4000],
                                   "disable_web_page_preview": True, "disable_notification": not urgent and self.in_quiet_hours()}
        if buttons:
            payload["reply_markup"] = {"inline_keyboard": buttons}
        try:
            r = requests.post(f"https://api.telegram.org/bot{self.env.telegram_token}/sendMessage", json=payload, timeout=20)
            ok = r.ok and r.json().get("ok", False)
            if not ok:
                log.warning("telegram send failed: %s", r.text[:200])
            return ok
        except Exception as e:
            log.warning("telegram error: %s", e)
            return False

    def ntfy(self, title: str, text: str, priority: str = "default", click: str | None = None) -> bool:
        if not self.env.ntfy_topic:
            return False
        headers = {"Title": (title.encode("ascii", "ignore").decode().strip() or "travelbot"), "Priority": priority}
        if click:
            headers["Click"] = click
        try:
            r = requests.post(f"https://ntfy.sh/{self.env.ntfy_topic}", data=text.encode(), headers=headers, timeout=15)
            return r.ok
        except Exception as e:
            log.warning("ntfy error: %s", e)
            return False

    def email(self, subject: str, body: str) -> bool:
        if not (self.env.smtp_host and self.env.smtp_user and self.env.smtp_password and self.env.alert_email_to):
            return False
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = subject, self.env.smtp_user, self.env.alert_email_to
        msg.set_content(body)
        try:
            with smtplib.SMTP(self.env.smtp_host, self.env.smtp_port, timeout=30) as s:
                s.starttls()
                s.login(self.env.smtp_user, self.env.smtp_password)
                s.send_message(msg)
            return True
        except Exception as e:
            log.warning("email error: %s", e)
            return False

    def whatsapp(self, text: str) -> bool:
        """WhatsApp via CallMeBot (free personal gateway, one-way). Setup in README/Setup page."""
        if not (self.env.whatsapp_phone and self.env.callmebot_apikey):
            return False
        try:
            r = requests.get("https://api.callmebot.com/whatsapp.php",
                             params={"phone": self.env.whatsapp_phone, "text": text[:1500], "apikey": self.env.callmebot_apikey},
                             timeout=20)
            ok = r.ok and "ERROR" not in r.text.upper()[:200]
            if not ok:
                log.warning("whatsapp (callmebot) failed: %s", r.text[:160])
            return ok
        except Exception as e:
            log.warning("whatsapp error: %s", e)
            return False

    def imessage(self, text: str) -> bool:
        """iMessage/SMS via the Mac's Messages app (macOS only; first send prompts for Automation access)."""
        if not self.env.imessage_to or platform.system() != "Darwin":
            return False
        script = (
            'on run argv\n'
            ' set theText to item 1 of argv\n'
            ' set theTo to item 2 of argv\n'
            ' tell application "Messages"\n'
            '  set theService to 1st account whose service type = iMessage\n'
            '  try\n'
            '   set theBuddy to participant theTo of theService\n'
            '   send theText to theBuddy\n'
            '  on error\n'
            '   set smsService to 1st account whose service type = SMS\n'
            '   send theText to participant theTo of smsService\n'
            '  end try\n'
            ' end tell\n'
            'end run'
        ).replace("\\n", "\n")
        try:
            r = subprocess.run(["osascript", "-e", script, "--", text[:1500], self.env.imessage_to],
                               capture_output=True, text=True, timeout=30)
            if r.returncode != 0:
                log.warning("imessage failed: %s", (r.stderr or "")[:200])
            return r.returncode == 0
        except Exception as e:
            log.warning("imessage error: %s", e)
            return False

    # ── high level ───────────────────────────────────────────────────────────
    def notify(self, title: str, text: str, urgent: bool = False, link: str | None = None,
               buttons: list[list[dict[str, str]]] | None = None) -> dict[str, bool]:
        if self.in_quiet_hours() and not urgent:
            # Still send to Telegram silently; skip email/ntfy noise.
            return {"telegram": self.telegram(f"{title}\n{text}" + (f"\n{link}" if link else ""), buttons, urgent=False)}
        full = f"{title}\n{text}" + (f"\n{link}" if link else "")
        return {
            "telegram": self.telegram(full, buttons, urgent=urgent),
            "whatsapp": self.whatsapp(full),
            "imessage": self.imessage(full),
            "ntfy": self.ntfy(title, text, "urgent" if urgent else "default", link),
            "email": self.email(title, full),
        }

    def any_channel(self) -> bool:
        st = self.env.status()
        return st["telegram"] or st["email"] or st["ntfy"] or st["whatsapp"] or st["imessage"]


def approval_buttons(approval_id: int) -> list[list[dict[str, str]]]:
    return [[{"text": "✅ Approve & book", "callback_data": f"approve:{approval_id}"},
             {"text": "⏭ Skip", "callback_data": f"skip:{approval_id}"}]]
