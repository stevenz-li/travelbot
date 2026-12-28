from travelbot.anomaly import TIER_RANK, evaluate, evaluate_rakuten, robust_z


def test_robust_z_needs_history():
    assert robust_z(100, [1, 2]) == (None, None)


def test_robust_z_flat_history_uses_stdev_fallback():
    med, z = robust_z(50, [100, 100, 100, 100])
    assert med == 100 and z < 0


def test_robust_z_negative_for_low_price():
    med, z = robust_z(200, [400, 410, 390, 420, 405, 395, 400])
    assert med == 400 and z < -3


def test_no_history_no_deal(cfg):
    v = evaluate(500, [], "LAX", "LHR", "economy", cfg)
    assert v.tier == "none" and not v.is_deal and "building baseline" in v.reasons[0]


def test_cents_per_mile_floor_flags_mistake_without_history(cfg):
    # LAX-LHR ~5450mi; $60 → ~1.1¢/mi < 2.2 floor
    v = evaluate(60, [], "LAX", "LHR", "economy", cfg)
    assert v.tier == "mistake" and v.cents_per_mile < 2.2


def test_above_cap_never_flags(cfg):
    hist = [3000] * 10
    v = evaluate(1000, hist, "LAX", "LHR", "economy", cfg)
    assert v.tier == "none" and "cap" in v.reasons[0]


def test_tiers_by_ratio(cfg):
    hist = [1000, 980, 1020, 1010, 990, 1000, 1005]
    assert evaluate(690, hist, "LAX", "LHR", "economy", cfg).tier == "deal"
    assert evaluate(490, hist, "LAX", "LHR", "economy", cfg).tier == "steal"
    assert evaluate(320, hist, "LAX", "LHR", "economy", cfg).tier == "mistake"
    assert evaluate(900, hist, "LAX", "LHR", "economy", cfg).tier == "none"


def test_min_samples_respected(cfg):
    hist = [1000] * (cfg["anomaly"]["min_samples"] - 1)
    v = evaluate(600, hist, "LAX", "LHR", "economy", cfg)
    assert v.tier == "none" and v.baseline is None


def test_unknown_airport_skips_cpm(cfg):
    v = evaluate(50, [], "XXX", "YYY", "economy", cfg)
    assert v.cents_per_mile is None and v.tier == "none"


def test_business_cabin_floor(cfg):
    v = evaluate(300, [], "EWR", "LIS", "business", cfg)  # ~3370mi -> 8.9¢ > 5.5 floor
    assert v.tier == "none"
    v = evaluate(150, [], "EWR", "LIS", "business", cfg)  # 4.4¢ < 5.5
    assert v.tier == "mistake"


def test_tier_rank_order():
    assert TIER_RANK["none"] < TIER_RANK["deal"] < TIER_RANK["steal"] < TIER_RANK["mistake"]


def test_rakuten_threshold_and_spike():
    hit, why = evaluate_rakuten(10, [2, 2, 2, 3, 2], 8, 2.0)
    assert hit and "threshold" in why and "median" in why
    hit, _ = evaluate_rakuten(3, [2, 2, 2, 3, 2], 8, 2.0)
    assert not hit
    hit, why = evaluate_rakuten(5, [2, 2, 2, 2, 2], 8, 2.0)
    assert hit and "2.5×" in why
