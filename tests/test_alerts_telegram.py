from datetime import datetime
from zoneinfo import ZoneInfo

from travelbot.alerts import Notifier, approval_buttons
from travelbot.config import Env
from travelbot.telegram_bot import TelegramBot


def test_notifier_noop_without_creds(env, cfg):
    n = Notifier(env, cfg)
    assert not n.any_channel()
    res = n.notify("t", "x", urgent=True)
    assert not any(res.values()) and {"telegram", "ntfy", "email", "whatsapp", "imessage"} <= set(res)


def test_quiet_hours(env, cfg_copy, monkeypatch):
    cfg_copy["alerts"]["quiet_hours_local"] = {"start": 0, "end": 7, "tz": "America/Los_Angeles"}
    n = Notifier(env, cfg_copy)

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 1, 1, 3, 0, tzinfo=tz or ZoneInfo("UTC"))
    monkeypatch.setattr("travelbot.alerts.datetime", FakeDT)
    assert n.in_quiet_hours()
    # non-urgent in quiet hours only touches telegram (silently)
    assert set(n.notify("t", "x").keys()) == {"telegram"}
    cfg_copy["alerts"]["quiet_hours_local"] = {"start": 22, "end": 6, "tz": "UTC"}
    assert n.in_quiet_hours()  # wraps midnight
    cfg_copy["alerts"]["quiet_hours_local"] = {"start": 9, "end": 17, "tz": "UTC"}
    assert not n.in_quiet_hours()
    cfg_copy["alerts"]["quiet_hours_local"] = None
    assert not n.in_quiet_hours()


def test_telegram_send(monkeypatch, cfg):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    calls = {}

    class R:
        ok = True
        text = ""
        def json(self):
            return {"ok": True}
    def post(url, json=None, timeout=None):
        calls["url"], calls["json"] = url, json
        return R()
    monkeypatch.setattr("travelbot.alerts.requests.post", post)
    n = Notifier(Env(), cfg)
    assert n.telegram("hi", approval_buttons(7))
    assert calls["json"]["reply_markup"]["inline_keyboard"][0][1]["callback_data"] == "skip:7"


def test_approval_buttons():
    b = approval_buttons(3)
    assert b[0][0]["callback_data"] == "approve:3" and b[0][1]["callback_data"] == "skip:3"


class FakeBuyer:
    def __init__(self):
        self.calls = []
    def decide(self, aid, action):
        self.calls.append((aid, action))
        return {"ok": True, "booking_reference": "PNR1"} if action == "approve" else {"ok": True, "status": "skipped"}


def _bot(db, cfg, monkeypatch, updates):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    bot = TelegramBot(db, cfg, Env())
    bot.buyer = FakeBuyer()
    api_calls = []
    def _api(method, **kw):
        api_calls.append((method, kw))
        if method == "getUpdates":
            return {"ok": True, "result": updates}
        return {"ok": True}
    bot._api = _api
    return bot, api_calls


def test_process_updates_callback_approve(db, cfg, monkeypatch):
    upd = [{"update_id": 10, "callback_query": {"id": "cb1", "data": "approve:5", "message": {"message_id": 1, "chat": {"id": 42}}}},
           {"update_id": 11, "callback_query": {"id": "cb2", "data": "skip:6", "message": {"message_id": 2, "chat": {"id": 99}}}}]
    bot, calls = _bot(db, cfg, monkeypatch, upd)
    assert bot.process_updates_once() == 2
    assert bot.buyer.calls == [(5, "approve")]  # chat 99 is not authorized
    assert db.kv_get("tg_offset") == 12
    sent = [kw for m, kw in calls if m == "sendMessage"]
    assert any("PNR1" in kw["text"] for kw in sent)
    assert any(m == "answerCallbackQuery" and kw.get("text") == "Not authorized." for m, kw in calls)


def test_process_updates_commands(db, cfg, monkeypatch):
    db.record_deal(kind="fare", tier="deal", summary="DEAL X", dedupe_key="k")
    aid = db.create_approval(60, origin="A", destination="B", depart_date="2027-01-01", cabin="economy", price=100, currency="USD", summary="PEND")
    upd = [{"update_id": i, "message": {"chat": {"id": 42}, "text": t}} for i, t in enumerate(
        ["/status", "/deals", "/pending", f"/skip {aid}", "/wallet", "/rakuten", "/help", "/bogus"])]
    upd.append({"update_id": 99, "message": {"chat": {"id": 7}, "text": "/status"}})
    bot, calls = _bot(db, cfg, monkeypatch, upd)
    assert bot.process_updates_once() == 9
    texts = [kw["text"] for m, kw in calls if m == "sendMessage"]
    assert any("routes" in t for t in texts) and any("DEAL X" in t for t in texts) and any("PEND" in t for t in texts)
    assert bot.buyer.calls == [(aid, "skip")]
    assert all(kw["chat_id"] == "42" for m, kw in calls if m == "sendMessage")


def test_discover_chat_id(db, cfg, monkeypatch):
    bot, _ = _bot(db, cfg, monkeypatch, [{"update_id": 1, "message": {"chat": {"id": 555}, "text": "hi"}}])
    assert bot.discover_chat_id() == "555"


def test_handler_exception_keeps_loop_alive(db, cfg, monkeypatch):
    bot, _ = _bot(db, cfg, monkeypatch, [{"update_id": 1, "callback_query": {"id": "x"}}, {"update_id": 2, "message": {"chat": {"id": 42}, "text": "/help"}}])
    assert bot.process_updates_once() == 2
    assert db.kv_get("tg_offset") == 3


def test_unpaired_bot_refuses_approvals(db, cfg, monkeypatch):
    """No TELEGRAM_CHAT_ID configured → nobody can approve/skip, only get pairing help."""
    upd = [{"update_id": 1, "callback_query": {"id": "cb1", "data": "approve:5", "message": {"message_id": 1, "chat": {"id": 42}}}},
           {"update_id": 2, "message": {"chat": {"id": 42}, "text": "/approve 5"}},
           {"update_id": 3, "message": {"chat": {"id": 42}, "text": "/start"}}]
    bot, calls = _bot(db, cfg, monkeypatch, upd)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "")
    bot.env = Env()
    assert bot.process_updates_once() == 3
    assert bot.buyer.calls == []
    assert any(m == "answerCallbackQuery" and kw.get("text") == "Not authorized." for m, kw in calls)
    sent = [kw["text"] for m, kw in calls if m == "sendMessage"]
    assert len(sent) == 1 and "TELEGRAM_CHAT_ID=42" in sent[0]
