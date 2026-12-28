from travelbot.config import load_config
from travelbot.sweetspots import SWEET_SPOTS, playbook, currencies_for


def test_playbook_ranks_affordable_first_and_counts_trips():
    cfg = load_config()
    rows = playbook(cfg, {"amex_mr": 242000}, ["LAX", "EWR", "PHL"])
    assert rows and rows[0]["affordable"]
    ana = [r for r in rows if r["program"] == "virgin_atlantic" and r["region"] == "asia" and r["cabin"] == "business"][0]
    assert ana["best"]["currency"] == "amex_mr" and ana["trips"] == 242000 // 47500
    # unaffordable rows sink to the bottom
    assert all(r["affordable"] for r in rows[: sum(r["affordable"] for r in rows)])


def test_every_sweet_spot_program_has_a_known_funder_or_is_airline_native():
    for sp in SWEET_SPOTS:
        assert currencies_for(sp.program) or sp.program in ("miles_and_more",), sp.program


def test_coast_filter():
    cfg = load_config()
    east_only = playbook(cfg, {"chase_ur": 100000}, ["EWR"])
    assert all("east" in [c for c in ("east", "west") if c in next(s.from_coasts for s in SWEET_SPOTS if s.program == r["program"] and s.miles == r["miles"] and s.region == r["region"])] for r in east_only)
