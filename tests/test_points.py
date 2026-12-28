import pytest

from travelbot import points


def test_cpp_basic():
    assert points.cpp(1000, 50000, 100) == 1.8
    assert points.cpp(100, 50000, 500) == 0.0
    assert points.cpp(100, 0) is None


def test_funding_options_order_and_cover():
    wallet = {"chase_ur": 40000, "amex_mr": 10000, "bilt": 0}
    opts = points.funding_options("aeroplan", 35000, wallet, {"chase_ur": 1.5, "amex_mr": 1.2, "bilt": 1.25})
    assert opts[0].currency == "chase_ur" and opts[0].covers
    assert all(o.covers for o in opts[:1])
    assert [o.currency for o in opts if o.currency == "bilt"]  # bilt transfers to aeroplan too


def test_funding_ratio_applied():
    opts = points.funding_options("jetblue", 10000, {"amex_mr": 0}, {})
    amex = next(o for o in opts if o.currency == "amex_mr")
    assert amex.points_needed == 12500  # 1:0.8
    c1 = next(o for o in opts if o.currency == "capital_one")
    assert c1.points_needed == 16667


def test_transfer_bonus(monkeypatch):
    monkeypatch.setitem(points.TRANSFER_BONUSES, ("chase_ur", "united"), 1.3)
    opts = points.funding_options("united", 13000, {"chase_ur": 0}, {})
    chase = next(o for o in opts if o.currency == "chase_ur")
    assert chase.points_needed == 10000


def test_recommend_no_cash(cfg_copy):
    r = points.recommend(None, 30000, 50, "united", cfg_copy)
    assert r.verdict == "NO_CASH_REF" and r.cpp is None


def test_recommend_book_award(cfg_copy):
    cfg_copy["points"]["wallet"]["chase_ur"] = 100000
    r = points.recommend(2000, 50000, 100, "united", cfg_copy)  # 3.8cpp vs 1.5*1.5
    assert r.verdict == "BOOK_AWARD" and r.best_option.currency == "chase_ur"


def test_recommend_unfunded(cfg_copy):
    r = points.recommend(2000, 50000, 100, "united", cfg_copy)
    assert r.verdict == "UNFUNDED_BUT_GREAT"


def test_recommend_pay_cash(cfg_copy):
    cfg_copy["points"]["wallet"]["chase_ur"] = 100000
    r = points.recommend(600, 50000, 100, "united", cfg_copy)  # 1.0cpp
    assert r.verdict == "PAY_CASH"


def test_recommend_no_partner(cfg_copy):
    r = points.recommend(2000, 50000, 0, "nonexistent_program", cfg_copy)
    assert r.verdict == "PAY_CASH" and r.best_option is None


def test_wallet_summary(cfg_copy):
    cfg_copy["points"]["wallet"]["chase_ur"] = 10000
    rows = points.wallet_summary(cfg_copy)
    chase = next(r for r in rows if r["currency"] == "chase_ur")
    assert chase["floor_value_usd"] == 150.0 and "united" in chase["partners"]
