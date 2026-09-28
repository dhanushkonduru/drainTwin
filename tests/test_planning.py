"""Checks on turning a forecast scenario into a work list.

Needs the scenarios (scripts/build_forecast.py), the replay feed for the
planner, and the street graph. Skips, and says so, otherwise.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from draintwin import forecast as FC
from draintwin import live as LV
from draintwin import planning as P

_E = None


def _engine():
    global _E
    if _E is None and (LV.LIVE / "replay.npz").exists():
        _E = LV.Engine("replay")
    return _E


def _plan(name):
    e = _engine()
    if e is None or not (FC.FORECAST / name / "summary.json").exists():
        print(f"   skipped: needs the replay feed and scenario {name}")
        return None
    return P.plan(name, e.planner(), e.twin)


def test_every_heavy_storm_visit_has_a_deadline_and_a_checked_plan():
    pl = _plan("heavy")
    if pl is None:
        return
    assert pl["ranking_from"] == "heavy"
    for r in pl["preventive"]:
        assert r["deadline_min"] is not None, r["id"]
        assert r["status"] == "refused" or (r["safety"] and r["safety"]["allowed"]), r["id"]
        assert r["derived_from"] == "predicted_risk"
        m = r["minutes"]
        if r["status"] != "refused":
            assert r["start_by_min"] == round(r["deadline_min"] - m["total"])


def test_a_ranking_borrowed_from_another_storm_brings_no_deadline_with_it():
    pl = _plan("dry")
    if pl is None:
        return
    assert pl["ranking_from"] == "heavy"
    assert pl["readiness"] == [], "nothing floods in dry weather"
    assert all(r["deadline_min"] is None for r in pl["preventive"]), \
        [r["deadline_min"] for r in pl["preventive"]]
    assert all(r["urgency"].startswith("routine") for r in pl["preventive"])


def test_a_pump_failure_scenario_sends_someone_to_the_station():
    pl = _plan("heavy_pump_failure")
    if pl is None:
        return
    assert len(pl["pumps"]) == 1
    r = pl["pumps"][0]
    assert r["action"] == "pump_check" and r["chamber"] == "G71F12P", r
    assert r["deadline_min"] is not None and r["route_nodes"]


def test_readiness_is_raised_only_where_the_healthy_forecast_floods():
    pl = _plan("heavy")
    if pl is None:
        return
    import json
    summ = json.loads((FC.FORECAST / "heavy" / "summary.json").read_text())
    flooded = {n["node"] for n in summ["nodes"] if n["level"] == "flood"}
    assert pl["readiness"] and all(r["chamber"] in flooded for r in pl["readiness"])
    assert all(r["status"] == "advisory" and r["tool"] is None for r in pl["readiness"])


def test_loggers_are_only_recommended_where_they_would_register():
    pl = _plan("heavy")
    if pl is None:
        return
    for r in pl["instruments"]:
        gain = float(r["rationale"][-1].split("would move ")[1].split(" sigma")[0])
        assert (r["status"] == "advisory") == (gain >= 4.0), (r["status"], gain)


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok  {t.__name__}")
        except Exception as e:
            failed += 1
            print(f"FAIL {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed} of {len(tests)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
