"""PointsYeah award search — FREE path (no subscription).

Uses the open-source `pointsyeah-mcp-server` (npm) as a bridge. It logs in with
a refresh token from your free PointsYeah account, drives the PointsYeah site in
a headless browser, and returns live award results across 20+ programs.

Setup (once):
  npm i -g pointsyeah-mcp-server && npx playwright install chromium
  → copy your refresh token (README) into .env as POINTSYEAH_REFRESH_TOKEN

Each search is a live query (30–90 s). Keep `scan.pointsyeah_max_searches_per_run`
small; the scanner rotates routes so everything gets covered over a few days.

This talks MCP (JSON-RPC over stdio) to the bridge and parses its text output."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
from dataclasses import dataclass
from typing import Any, Iterable

from .base import AwardQuote

log = logging.getLogger(__name__)

# PointsYeah program codes -> our program ids (shared with points.py)
CODE_TO_PROGRAM = {
    "UA": "united", "AA": "american", "DL": "delta", "AS": "alaska", "AC": "aeroplan", "AV": "lifemiles",
    "KL": "flyingblue", "AF": "flyingblue", "VS": "virgin_atlantic", "VA": "velocity", "QF": "qantas",
    "B6": "jetblue", "EK": "emirates", "EY": "etihad", "AY": "finnair", "LH": "miles_and_more",
    "SK": "eurobonus", "SQ": "krisflyer", "TK": "turkish", "AM": "aeromexico", "AR": "aerolineas",
    "NK": "spirit", "BA": "avios", "IB": "iberia", "CX": "cathay", "NH": "ana", "QR": "qatar",
}
CABIN_MAP = {"Economy": "economy", "Premium Economy": "premium-economy", "Business": "business", "First": "first"}

_HDR = re.compile(r"^###\s+(?P<program>.+?)\s+\((?P<code>[A-Z0-9]{2})\)\s+-\s+(?P<date>\d{4}-\d{2}-\d{2})\s*$")
_ROUTE = re.compile(r"^(?P<dep>[A-Z]{3})\s*->\s*(?P<arr>[A-Z]{3})\s*$")
_PAY = re.compile(r"^\s*(?P<miles>[\d,]+)\s+(?P<unit>\w+)\s+\+\s+\$(?P<tax>[\d.,]+)\s+tax\s+\|\s+(?P<cabin>[A-Za-z ]+?)\s+\|\s+(?P<seats>\d+)\s+seat")
_SEG = re.compile(r"^\s*(?P<fn>[A-Z0-9]{2}\d+):\s+(?P<da>[A-Z]{3})")
_XFER = re.compile(r"^\s*Transfer:\s*(?P<rest>.+)$")


def parse_results_text(text: str, origin: str, destination: str) -> list[AwardQuote]:
    out: list[AwardQuote] = []
    program = code = date = ""
    cur: AwardQuote | None = None
    seg_count = 0
    for raw in text.splitlines():
        line = raw.rstrip()
        m = _HDR.match(line)
        if m:
            _flush(out, cur, seg_count)
            cur, seg_count = None, 0
            program, code, date = m["program"].strip(), m["code"], m["date"]
            continue
        if _ROUTE.match(line):
            continue
        m = _PAY.match(line)
        if m:
            _flush(out, cur, seg_count)
            seg_count = 0
            cab = CABIN_MAP.get(m["cabin"].strip(), m["cabin"].strip().lower())
            cur = AwardQuote(origin=origin, destination=destination, depart_date=date, cabin=cab,
                             program=CODE_TO_PROGRAM.get(code, program.lower().replace(" ", "_")),
                             miles=int(m["miles"].replace(",", "")), taxes_usd=float(m["tax"].replace(",", "")),
                             seats=int(m["seats"]), direct=False, airlines="", source="pointsyeah")
            continue
        m = _SEG.match(line)
        if m and cur is not None:
            seg_count += 1
            fn = m["fn"][:2]
            cur.airlines = f"{cur.airlines},{fn}".strip(",") if fn not in cur.airlines else cur.airlines
            continue
        m = _XFER.match(line)
        if m and cur is not None:
            cur.airlines = cur.airlines  # transfer info is recomputed by points.py from our own tables
    _flush(out, cur, seg_count)
    return out


def _flush(out: list[AwardQuote], cur: AwardQuote | None, seg_count: int) -> None:
    if cur is not None:
        cur.direct = seg_count <= 1
        out.append(cur)


# ── minimal MCP stdio client ──────────────────────────────────────────────────
class _McpStdio:
    def __init__(self, cmd: list[str], env: dict[str, str], timeout: int = 180):
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  env=env, text=True, bufsize=1)
        self.timeout = timeout
        self._id = 0
        self._lock = threading.Lock()
        self._drain_stderr()

    def _drain_stderr(self) -> None:
        def run() -> None:
            try:
                for line in self.p.stderr:  # type: ignore[union-attr]
                    log.debug("pointsyeah-mcp: %s", line.rstrip())
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()

    def _send(self, obj: dict[str, Any]) -> None:
        assert self.p.stdin
        self.p.stdin.write(json.dumps(obj) + "\n")
        self.p.stdin.flush()

    def _read_until(self, want_id: int) -> dict[str, Any]:
        assert self.p.stdout
        result: dict[str, Any] = {}
        done = threading.Event()

        def reader() -> None:
            nonlocal result
            for line in self.p.stdout:  # type: ignore[union-attr]
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except Exception:
                    continue
                if msg.get("id") == want_id:
                    result = msg
                    done.set()
                    return
        t = threading.Thread(target=reader, daemon=True)
        t.start()
        if not done.wait(self.timeout):
            raise TimeoutError("pointsyeah bridge timed out")
        return result

    def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        with self._lock:
            self._id += 1
            self._send({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}})
            msg = self._read_until(self._id)
        if "error" in msg:
            raise RuntimeError(f"MCP {method}: {msg['error']}")
        return msg.get("result")

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def close(self) -> None:
        try:
            self.p.terminate()
        except Exception:
            pass


@dataclass
class PointsYeahStatus:
    available: bool
    reason: str = ""


def _local_bridge() -> str | None:
    """Project-local install made by scripts/install_pointsyeah.sh."""
    from ..config import ROOT
    cand = ROOT / ".tools" / "node_modules" / ".bin" / "pointsyeah-mcp-server"
    return str(cand) if cand.exists() else None


def bridge_command() -> list[str] | None:
    if _local_bridge():
        return [_local_bridge()]
    if shutil.which("pointsyeah-mcp-server"):
        return [shutil.which("pointsyeah-mcp-server")]  # type: ignore[list-item]
    if shutil.which("npx"):
        return ["npx", "-y", "pointsyeah-mcp-server"]
    return None


def bridge_status(refresh_token: str) -> PointsYeahStatus:
    if not refresh_token:
        return PointsYeahStatus(False, "POINTSYEAH_REFRESH_TOKEN not set")
    if bridge_command() is None:
        return PointsYeahStatus(False, "PointsYeah bridge not installed — run: bash scripts/install_pointsyeah.sh (needs Node 18+)")
    return PointsYeahStatus(True)


class PointsYeah:
    def __init__(self, refresh_token: str, timeout: int = 180):
        st = bridge_status(refresh_token)
        if not st.available:
            raise RuntimeError(st.reason)
        env = dict(os.environ, POINTSYEAH_REFRESH_TOKEN=refresh_token)
        env["PATH"] = os.path.expanduser("~/.local/bin") + ":/opt/homebrew/bin:/usr/local/bin:" + env.get("PATH", "")
        cmd = bridge_command() or ["npx", "-y", "pointsyeah-mcp-server"]
        self.mcp = _McpStdio(cmd, env, timeout)
        self.mcp.call("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                     "clientInfo": {"name": "travelbot", "version": "1.0"}})
        self.mcp.notify("notifications/initialized")
        self.searches = 0

    def search(self, origin: str, dest: str, date: str, cabins: Iterable[str] = ("economy", "business")) -> list[AwardQuote]:
        self.searches += 1
        inv = {v: k for k, v in CABIN_MAP.items()}
        res = self.mcp.call("tools/call", {"name": "search_flights", "arguments": {
            "departure": origin, "arrival": dest, "departDate": date, "tripType": "1", "adults": 1,
            "cabins": [inv.get(c, "Economy") for c in cabins]}})
        text = "\n".join(c.get("text", "") for c in (res or {}).get("content", []) if c.get("type") == "text")
        if (res or {}).get("isError"):
            raise RuntimeError(text[:300])
        return parse_results_text(text, origin, dest)

    def scan_routes(self, routes: Iterable[tuple[str, str]], date: str, cabins: Iterable[str], max_searches: int = 6) -> list[AwardQuote]:
        out: list[AwardQuote] = []
        for o, d in routes:
            if self.searches >= max_searches:
                break
            try:
                out.extend(self.search(o, d, date, cabins))
            except Exception as e:
                log.info("pointsyeah %s-%s: %s", o, d, e)
        return out

    def close(self) -> None:
        self.mcp.close()


def deep_link(origin: str, dest: str, date: str, cabin: str = "Economy") -> str:
    """Manual fallback: open this in a browser (free account, no bridge needed)."""
    return ("https://www.pointsyeah.com/search?" + "&".join([
        f"cabins={cabin.replace(' ', '+')}", f"cabin={cabin.replace(' ', '+')}", "tripType=1", "adults=1", "children=0",
        f"departure={origin}", f"arrival={dest}", f"departDate={date}", f"departDateSec={date}", "multiday=false"]))


def seats_aero_free_link(origin: str, dest: str, date: str) -> str:
    return f"https://seats.aero/search?origins={origin}&destinations={dest}&start_date={date}&end_date={date}"
