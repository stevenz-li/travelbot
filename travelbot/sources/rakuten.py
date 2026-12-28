"""Rakuten cash-back tracker.

Two independent parts:
  1. Store rates — read from Rakuten's public store pages (no login needed).
  2. Your balance — parsed from Rakuten's own emails ("Big Fat Check", "Cash Back
     confirmed") over IMAP using an app password you keep in .env. Read-only.

Nothing here ever logs into rakuten.com with your account."""

from __future__ import annotations

import email
import imaplib
import logging
import re
from dataclasses import dataclass
from email.header import decode_header
from typing import Any

import requests

log = logging.getLogger(__name__)

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0 Safari/537.36")

# Rakuten store pages are Next.js SSR; the store's own reward is embedded as
# JSON ("reward_text":"Up to 3.00% Cash Back","reward_amount":3,"reward_type":"Percentage")
# and repeated in <title>. Generic "N% Cash Back" text also appears in site-wide
# promos (e.g. "extra 10% Cash Back boost"), so it is only a last resort.
_REWARD_TEXT = re.compile(r'"reward_text"\s*:\s*"([^"]{0,60})"')
_REWARD_AMOUNT = re.compile(r'"reward_amount"\s*:\s*"?(\d+(?:\.\d+)?)"?')
_REWARD_TYPE = re.compile(r'"reward_type"\s*:\s*"([A-Za-z]+)"')
_TITLE = re.compile(r"<title>([^<]*)</title>", re.I)
_PCT = re.compile(r"(?:up to\s+)?(\d+(?:\.\d+)?)\s*%\s*cash\s*back", re.I)
_FLAT = re.compile(r"\$(\d+(?:\.\d+)?)\s*cash\s*back", re.I)
_WAS = re.compile(r"was\s+(\d+(?:\.\d+)?)\s*%", re.I)


@dataclass
class RakutenRate:
    store: str
    label: str
    rate_pct: float | None
    rate_text: str
    ok: bool = True


def fetch_store_rate(slug: str, label: str | None = None, timeout: int = 20) -> RakutenRate:
    url = f"https://www.rakuten.com/{slug}"
    label = label or slug
    try:
        r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}, timeout=timeout)
        if r.status_code >= 400:
            return RakutenRate(slug, label, None, f"HTTP {r.status_code}", ok=False)
        return parse_store_html(slug, label, r.text)
    except Exception as e:
        return RakutenRate(slug, label, None, f"error: {type(e).__name__}", ok=False)


def parse_store_html(slug: str, label: str, html: str) -> RakutenRate:
    # 1) structured reward JSON (most reliable)
    m = _REWARD_TEXT.search(html)
    if m:
        text = m.group(1).replace("\\u003c", "<").replace("\\u003e", ">")
        text = re.sub(r"<[^>]+>", "", text).strip()
        pm = _PCT.search(text)
        if pm:
            return RakutenRate(slug, label, float(pm.group(1)), _clean(text))
        fm = _FLAT.search(text)
        if fm:
            return RakutenRate(slug, label, None, _clean(text))
        am, tm = _REWARD_AMOUNT.search(html), _REWARD_TYPE.search(html)
        if am and tm and tm.group(1).lower().startswith("percent"):
            return RakutenRate(slug, label, float(am.group(1)), f"{float(am.group(1)):g}% Cash Back")
    # 2) <title> carries the store's headline rate
    t = _TITLE.search(html)
    if t:
        pm = _PCT.search(t.group(1))
        if pm:
            return RakutenRate(slug, label, float(pm.group(1)), f"{float(pm.group(1)):g}% Cash Back")
        fm = _FLAT.search(t.group(1))
        if fm:
            return RakutenRate(slug, label, None, f"${float(fm.group(1)):g} Cash Back")
    # 3) last resort: first generic match outside <head> (skips site-wide promo meta tags)
    body = html.split("</head>", 1)[-1]
    pm = _PCT.search(body)
    if pm:
        return RakutenRate(slug, label, float(pm.group(1)), f"{float(pm.group(1)):g}% Cash Back")
    fm = _FLAT.search(body)
    if fm:
        return RakutenRate(slug, label, None, f"${float(fm.group(1)):g} Cash Back")
    return RakutenRate(slug, label, None, "rate not found", ok=False)


def previous_rate(html: str) -> float | None:
    """Rakuten shows 'was N%' next to boosted rates."""
    m = _WAS.search(html)
    return float(m.group(1)) if m else None


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"(\d+)\.00%", r"\1%", text)


# ── balance via IMAP ───────────────────────────────────────────────────────────

_MONEY = r"\$\s?([0-9][0-9,]*(?:\.[0-9]{2})?)"


def _decode(s: Any) -> str:
    if not s:
        return ""
    parts = decode_header(s)
    out = []
    for text, enc in parts:
        out.append(text.decode(enc or "utf-8", "ignore") if isinstance(text, bytes) else text)
    return "".join(out)


def _body_text(msg: email.message.Message) -> str:
    chunks = []
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype in ("text/plain", "text/html"):
            try:
                payload = part.get_payload(decode=True) or b""
                txt = payload.decode(part.get_content_charset() or "utf-8", "ignore")
            except Exception:
                continue
            if ctype == "text/html":
                txt = re.sub(r"<[^>]+>", " ", txt)
            chunks.append(txt)
    return re.sub(r"\s+", " ", " ".join(chunks))


def parse_rakuten_email(subject: str, body: str) -> dict[str, Any]:
    """Pull numbers out of a Rakuten email. Returns whatever it can find."""
    out: dict[str, Any] = {}
    s = subject.lower()
    text = f"{subject} {body}"
    if "big fat" in s or "payment" in s or "we sent you" in s or "has been sent" in s:
        m = re.search(_MONEY, body)
        if m:
            out["last_payment_usd"] = float(m.group(1).replace(",", ""))
    m = re.search(r"(?:pending|available)[^$]{0,60}" + _MONEY, text, re.I)
    if m:
        out["pending_usd"] = float(m.group(1).replace(",", ""))
    m = re.search(r"(?:lifetime|total earned|earned so far)[^$]{0,60}" + _MONEY, text, re.I)
    if m:
        out["lifetime_usd"] = float(m.group(1).replace(",", ""))
    m = re.search(r"(?:confirmed|you earned|cash back of)[^$]{0,40}" + _MONEY, text, re.I)
    if m and "pending_usd" not in out:
        out["confirmed_usd"] = float(m.group(1).replace(",", ""))
    return out


def fetch_balance_via_imap(user: str, password: str, host: str = "imap.gmail.com", limit: int = 25) -> dict[str, Any]:
    """Search the mailbox for recent Rakuten emails and aggregate what they say."""
    result: dict[str, Any] = {"emails_scanned": 0}
    M = imaplib.IMAP4_SSL(host)
    try:
        M.login(user, password)
        M.select("INBOX", readonly=True)
        typ, data = M.search(None, '(OR FROM "rakuten.com" FROM "ebates.com")')
        ids = (data[0].split() if typ == "OK" and data and data[0] else [])[-limit:]
        latest_payment_date = None
        for mid in reversed(ids):
            typ, raw = M.fetch(mid, "(RFC822)")
            if typ != "OK" or not raw or not raw[0]:
                continue
            msg = email.message_from_bytes(raw[0][1])
            subj = _decode(msg.get("Subject"))
            parsed = parse_rakuten_email(subj, _body_text(msg))
            result["emails_scanned"] += 1
            for k, v in parsed.items():
                if k not in result:  # newest email wins
                    result[k] = v
                    if k == "last_payment_usd":
                        latest_payment_date = msg.get("Date")
        if latest_payment_date:
            result["last_payment_date"] = latest_payment_date
    finally:
        try:
            M.logout()
        except Exception:
            pass
    return result
