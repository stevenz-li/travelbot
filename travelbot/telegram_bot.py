"""Telegram long-poll loop: handles Approve/Skip taps and a few commands.

Commands: /status /deals /pending /approve <id> /skip <id> /wallet /rakuten /help
Run continuously with `python -m travelbot bot`, or once per scan with
`process_updates_once()` (what the GitHub Actions run does)."""

from __future__ import annotations

import logging
import time
from typing import Any

import requests

from .autobuy import AutoBuyer
from .config import ENV, Env
from .db import DB
from .points import wallet_summary

log = logging.getLogger(__name__)


class TelegramBot:
    def __init__(self, db: DB, cfg: dict, env: Env | None = None):
        self.db, self.cfg, self.env = db, cfg, env or ENV
        if not self.env.telegram_token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN not set")
        self.base = f"https://api.telegram.org/bot{self.env.telegram_token}"
        self.buyer = AutoBuyer(db, cfg, self.env)

    def _api(self, method: str, **kw: Any) -> dict[str, Any]:
        r = requests.post(f"{self.base}/{method}", json=kw, timeout=kw.get("timeout", 20) + 10)
        return r.json()

    def send(self, text: str, chat_id: str | None = None) -> None:
        self._api("sendMessage", chat_id=chat_id or self.env.telegram_chat_id, text=text[:4000], disable_web_page_preview=True)

    def discover_chat_id(self) -> str | None:
        upd = self._api("getUpdates", timeout=0)
        for u in reversed(upd.get("result", [])):
            msg = u.get("message") or u.get("edited_message")
            if msg:
                return str(msg["chat"]["id"])
        return None

    # ── handlers ─────────────────────────────────────────────────────────────
    def handle_callback(self, cb: dict[str, Any]) -> None:
        data = cb.get("data", "")
        chat_id = str(cb.get("message", {}).get("chat", {}).get("id", ""))
        # Fail closed: without a configured TELEGRAM_CHAT_ID nobody may approve purchases.
        if not self.env.telegram_chat_id or chat_id != self.env.telegram_chat_id:
            self._api("answerCallbackQuery", callback_query_id=cb["id"], text="Not authorized.")
            return
        action, _, sid = data.partition(":")
        if action in ("approve", "skip") and sid.isdigit():
            res = self.buyer.decide(int(sid), action)
            txt = ("✅ Booked" if res.get("ok") and action == "approve" else
                   "⏭ Skipped" if res.get("ok") else f"❌ {res.get('error')}")
            self._api("answerCallbackQuery", callback_query_id=cb["id"], text=txt[:180])
            self._api("editMessageReplyMarkup", chat_id=chat_id, message_id=cb["message"]["message_id"], reply_markup={"inline_keyboard": []})
            self.send(f"Approval #{sid}: {txt}" + (f" — PNR {res.get('booking_reference')}" if res.get("booking_reference") else ""), chat_id)
        else:
            self._api("answerCallbackQuery", callback_query_id=cb["id"], text="Unknown action")

    def handle_message(self, msg: dict[str, Any]) -> None:
        chat_id = str(msg["chat"]["id"])
        text = (msg.get("text") or "").strip()
        if not self.env.telegram_chat_id:
            # Unpaired bot: only help with pairing, never act.
            if text.lower().startswith("/start") or text.lower().startswith("/help"):
                self.send(f"travelbot here. To pair this chat, set TELEGRAM_CHAT_ID={chat_id} in .env (or use “Find my chat id” in the dashboard setup).", chat_id)
            return
        if chat_id != self.env.telegram_chat_id:
            return
        cmd, _, arg = text.partition(" ")
        cmd = cmd.lower().split("@")[0]
        if cmd in ("/start", "/help"):
            self.send("travelbot commands:\n/status  /deals  /pending  /approve <id>  /skip <id>  /wallet  /rakuten", chat_id)
        elif cmd == "/status":
            s = self.db.stats()
            runs = self.db.last_runs(1)
            last = runs[0]["started_at"] if runs else "never"
            self.send(f"📊 {s['routes_tracked']} routes · {s['fares']} fare obs · {s['awards']} awards · {s['deals']} deals · "
                      f"{s['pending_approvals']} pending\nLast scan: {last}", chat_id)
        elif cmd == "/deals":
            ds = self.db.deals(10)
            self.send("\n\n".join(d["summary"] for d in ds) or "No deals yet.", chat_id)
        elif cmd == "/pending":
            ps = self.db.approvals("pending") + self.db.approvals("held")
            self.send("\n\n".join(f"#{p['id']} {p['summary']} — ${p['price']:.0f}" for p in ps) or "Nothing pending.", chat_id)
        elif cmd in ("/approve", "/skip") and arg.strip().isdigit():
            res = self.buyer.decide(int(arg.strip()), cmd[1:])
            self.send(f"#{arg.strip()}: {'ok' if res.get('ok') else res.get('error')}", chat_id)
        elif cmd == "/wallet":
            self.send("\n".join(f"{w['label']}: {w['balance']:,} (≈${w['floor_value_usd']:,.0f})" for w in wallet_summary(self.cfg)), chat_id)
        elif cmd == "/rakuten":
            rs = self.db.rakuten_latest()
            self.send("\n".join(f"{r['label']}: {r['rate_text']}" for r in rs) or "No Rakuten data yet.", chat_id)

    # ── loops ────────────────────────────────────────────────────────────────
    def process_updates_once(self) -> int:
        offset = self.db.kv_get("tg_offset", 0)
        upd = self._api("getUpdates", offset=offset, timeout=0)
        n = 0
        for u in upd.get("result", []):
            self.db.kv_set("tg_offset", u["update_id"] + 1)
            n += 1
            try:
                if "callback_query" in u:
                    self.handle_callback(u["callback_query"])
                elif "message" in u:
                    self.handle_message(u["message"])
            except Exception as e:  # keep the loop alive
                log.exception("update failed: %s", e)
        return n

    def run_forever(self, poll_timeout: int = 30) -> None:
        log.info("telegram bot polling…")
        while True:
            try:
                offset = self.db.kv_get("tg_offset", 0)
                upd = self._api("getUpdates", offset=offset, timeout=poll_timeout)
                for u in upd.get("result", []):
                    self.db.kv_set("tg_offset", u["update_id"] + 1)
                    if "callback_query" in u:
                        self.handle_callback(u["callback_query"])
                    elif "message" in u:
                        self.handle_message(u["message"])
                self.db.expire_approvals()
            except KeyboardInterrupt:
                break
            except Exception as e:
                log.warning("poll error: %s", e)
                time.sleep(5)
