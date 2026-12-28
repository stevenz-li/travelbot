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

# Patterns seen on Rakuten store pages / JSON blobs. Ordered: most specific first.
_RATE_PATTERNS = [
    re.compile(r'"cashBack(?:Rate|Percent|Amount)?"\s*:\s*"?(\d+(?:\.\d+)?)\s*%', re.I),
    re.compile(r'(?:up to\s+)?(\d+(?:\.\d+)?)\s*%\s*Cash\s*Back', re.I),
    re.compile(r'\$(\d+(?:\.\d+)?)\s*Cash\s*Back', re.I),  # flat-dollar stores (returned as text only)
]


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
    for i, pat in enumerate(_RATE_PATTERNS):
        m = pat.search(html)
        if m:
            val = float(m.group(1))
            if i == 2:  # flat $ — not a percentage
                return RakutenRate(slug, label, None, f"${val:g} Cash Back")
            return RakutenRate(slug, label, val, f"{val:g}% Cash Back")
    return RakutenRate(slug, label, None, "rate not found", ok=False)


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
