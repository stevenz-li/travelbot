from travelbot.anomaly import Verdict
from travelbot.scoring import award_summary, fare_summary, score


def _v(tier="steal", ratio=0.5, z=-4.0):
    return Verdict(tier, 400.0, ratio, z, 5.0, [])


def test_ewr_outscores_jfk_on_equal_deal(cfg):
    assert score(200, _v(), "EWR", cfg) > score(200, _v(), "JFK", cfg) > score(200, _v(), "LGA", cfg)


def test_tier_dominates(cfg):
    assert score(200, _v("mistake", 0.3), "LGA", cfg) > score(200, _v("deal", 0.69), "EWR", cfg)


def test_unknown_origin_weight_is_neutral(cfg):
    assert score(200, _v(), "XXX", cfg) == score(200, _v(), "LAX", cfg)


def test_fare_summary_text(cfg):
    s = fare_summary("EWR", "LIS", "2027-03-01", "economy", 121, "TAP", 0, _v("mistake", 0.3))
    assert "MISTAKE" in s and "Lisbon" in s and "nonstop" in s and "Amtrak" in s and "$400" in s


def test_award_summary_text():
    s = award_summary("LAX", "NRT", "2027-03-01", "business", "ANA", 60000, 50, 5.5, "go")
    assert "60,000" in s and "5.5¢/pt" in s and "Tokyo" in s
