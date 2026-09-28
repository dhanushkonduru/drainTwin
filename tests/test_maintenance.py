"""Checks on worker safety verification and the maintenance recommender.

The safety checks are pure: a depth series goes in, a verdict with reasons
comes out. The recommender checks use the real access planner over the
Bellinge street network, and feed it depth series built to force each
refusal, so the refusal paths are exercised deliberately rather than waited
for. They need the street graph (scripts/fetch_roads.py) and the replay feed.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from draintwin import live as LV
from draintwin import maintenance as M
from draintwin import safety as S

T = np.arange(0, 600, 5, dtype=float)


def _flat(d=0.1):
    return np.full(T.size, d)


def _ramp(start_min, rate_m_per_min, base=0.05):
    return base + np.clip(T - start_min, 0, None) * rate_m_per_min


# ----------------------------------------------------------------- safety


def test_entry_is_allowed_when_the_chamber_stays_low():
    c = S.verify_entry("C", _flat(), T, arrival_min=30, work_min=60, entry_required=True,
                       basis="test", rim_depth_m=3.0)
    assert c.allowed and not c.reasons, c.reasons
    assert c.window_min >= 60


def test_entry_is_refused_when_the_work_outlasts_the_window():
    # unsafe depth reached 70 min after arrival; 15 kept for evacuation leaves 55
    d = np.where(T >= 100, 0.6, 0.1)
    c = S.verify_entry("C", d, T, arrival_min=30, work_min=60, entry_required=True,
                       basis="test", rim_depth_m=3.0)
    assert not c.allowed
    assert any("does not fit" in r for r in c.reasons), c.reasons
    assert c.evacuation_min == S.EVACUATION_MINUTES


def test_entry_is_refused_on_a_fast_rise_and_the_reason_says_so():
    c = S.verify_entry("C", _ramp(40, 0.05), T, arrival_min=30, work_min=40, entry_required=True,
                       basis="test", rim_depth_m=3.0)
    assert not c.allowed
    assert any("rise" in r for r in c.reasons), c.reasons


def test_entry_is_refused_when_the_chamber_is_already_deep_on_arrival():
    d = np.where(T >= 20, 0.8, 0.1)
    c = S.verify_entry("C", d, T, arrival_min=30, work_min=10, entry_required=True,
                       basis="test", rim_depth_m=3.0)
    assert not c.allowed and any("on arrival" in r for r in c.reasons), c.reasons


def test_no_prediction_means_no_entry():
    c = S.verify_entry("C", None, None, 10, 10, True, "none")
    assert not c.allowed and "no predicted level" in c.reasons[0]


def test_a_prediction_that_stops_short_of_the_work_is_not_enough():
    short = T[T <= 60]
    c = S.verify_entry("C", np.full(short.size, 0.1), short, arrival_min=30, work_min=60,
                       entry_required=True, basis="test", rim_depth_m=3.0)
    assert not c.allowed and any("prediction runs to" in r for r in c.reasons), c.reasons


def test_surface_work_goes_ahead_unless_the_cover_is_spilling():
    ok = S.verify_entry("C", _ramp(0, 0.05), T, 30, 30, entry_required=False, basis="t",
                        rim_depth_m=3.0)
    assert ok.allowed, ok.reasons
    spill = S.verify_entry("C", np.full(T.size, 3.0), T, 30, 30, entry_required=False, basis="t",
                           rim_depth_m=3.0)
    assert not spill.allowed and "at the cover" in spill.reasons[0]


def test_every_check_carries_the_statutory_caveat():
    c = S.verify_entry("C", _flat(), T, 5, 5, True, "t", rim_depth_m=3.0)
    assert "statutory" in c.disclaimer and "Gas is not modelled" in c.disclaimer


# ------------------------------------------------------------ recommender


def _planner():
    if not (LV.LIVE / "replay.npz").exists():
        return None
    return LV.Engine("replay").planner()


class Const:
    """A depth source that gives every chamber the same series."""

    def __init__(self, d):
        self.d = d


def _source(fn, basis="test"):
    src = M.DepthSource(series=None, basis=basis)
    src.series = fn
    return src


SHORTLIST = {"G71F265_G71F070_l2": 0.6, "G71F070_G71F06R_l1": 0.4}


def test_a_confirmed_blockage_gets_one_chamber_one_tool_one_route():
    p = _planner()
    if p is None:
        print("   skipped: no replay feed or street graph")
        return
    rec = M.Recommender(p, _source(lambda ch: (T, _flat()))).confirmed("x", SHORTLIST, 0.7)
    assert rec.status == "recommended", rec.refused
    assert rec.chamber and rec.tool and rec.route_nodes
    assert set(rec.covers) <= set(SHORTLIST) and rec.covers
    m = rec.minutes
    assert abs(m["total"] - (m["travel"] + m["setup"] + m["work"])) < 0.5, m
    assert rec.safety["allowed"]


def test_entry_plans_are_refused_and_a_surface_tool_takes_over():
    p = _planner()
    if p is None:
        print("   skipped: no replay feed or street graph")
        return
    rising = _source(lambda ch: (T, _ramp(20, 0.05)))
    rec = M.Recommender(p, rising).confirmed("x", SHORTLIST, 0.7)
    assert rec.status == "recommended"
    assert not rec.safety["entry_required"], "an entry plan got through a fast rise"
    refused_entry = [r for r in rec.refused if r["tool"] == "manual_rodding"]
    for r in refused_entry:
        assert r["reason"], r


def test_hand_rodding_into_a_filling_chamber_is_refused_and_jetting_goes_instead():
    p = _planner()
    if p is None:
        print("   skipped: no replay feed or street graph")
        return
    pipe = "G71F265_G71F070_l2"          # both ends deeper than the entry limit
    rising = _source(lambda ch: (T, _ramp(20, 0.05)))
    rec = M.Recommendation(id="t", trigger="preventive", provenance="recommended_action",
                           derived_from="predicted_risk", action="", does="", targets=[pipe])
    ok = M.Recommender(p, rising)._choose({pipe: 1.0}, ["hand_rodding", "jetting"], 0.3, rec)
    assert ok and rec.action == "jetting", rec.action
    rod = [r for r in rec.refused if r["tool"] == "manual_rodding"]
    assert rod, "hand rodding was never tested"
    assert all(not r["safety"]["allowed"] and r["safety"]["entry_required"] for r in rod)
    assert any("rise" in r["reason"] or "window" in r["reason"] for r in rod), rod[0]["reason"]


def test_when_every_chamber_is_spilling_nothing_is_recommended_and_it_says_why():
    p = _planner()
    if p is None:
        print("   skipped: no replay feed or street graph")
        return
    spilling = _source(lambda ch: (T, np.full(T.size, 9.0)))
    rec = M.Recommender(p, spilling).confirmed("x", SHORTLIST, 0.7)
    assert rec.status == "refused", rec.status
    assert rec.refused and all(r["reason"] for r in rec.refused)
    assert "no safe plan" in rec.urgency


def test_a_chamber_with_no_prediction_is_refused_for_entry():
    p = _planner()
    if p is None:
        print("   skipped: no replay feed or street graph")
        return
    rec = M.Recommender(p, _source(lambda ch: (None, None))).confirmed("x", SHORTLIST, 0.7)
    # a plan is only recommended when a prediction exists to check it against
    assert rec.status == "refused"
    assert any("no predicted level" in r["reason"] for r in rec.refused)


def test_deposition_flags_send_a_jetter_and_their_absence_a_camera():
    p = _planner()
    if p is None:
        print("   skipped: no replay feed or street graph")
        return
    rec = M.Recommender(p, _source(lambda ch: (T, _flat())))
    base = {"conduit": "G71F070_G71F06R_l1", "rank": 1, "delta_flood_m3": 50.0,
            "new_surcharged_chambers": ["A"], "new_flooding_chambers": [],
            "minutes_to_first_new_critical": 300.0}
    silt = rec.preventive(base | {"structural": {"flags": ["never reaches 0.6 m/s"],
                                                 "codes": ["no_self_cleansing"]}})
    clean = rec.preventive(base | {"structural": {"flags": ["small bore, DN 250"],
                                                  "codes": ["small_bore"]}})
    assert silt.action == "jetting", silt.action
    assert clean.action in ("cctv_inspection", "jetting"), clean.action
    assert clean.action == "cctv_inspection" or any(r["action"] == "cctv_inspection" for r in clean.refused)
    assert silt.derived_from == "predicted_risk"
    assert any("not a prediction that the pipe is blocked" in r for r in silt.rationale)


def test_a_deadline_the_visit_cannot_meet_is_called_too_late():
    p = _planner()
    if p is None:
        print("   skipped: no replay feed or street graph")
        return
    rec = M.Recommender(p, _source(lambda ch: (T, _flat())))
    item = {"conduit": "G71F070_G71F06R_l1", "rank": 1, "delta_flood_m3": 50.0,
            "new_surcharged_chambers": [], "new_flooding_chambers": [],
            "minutes_to_first_new_critical": 5.0, "structural": {"flags": []}}
    r = rec.preventive(item)
    assert r.urgency.startswith("too late"), r.urgency
    ok = rec.preventive(item | {"minutes_to_first_new_critical": 900.0})
    assert ok.urgency.startswith("before the storm"), ok.urgency
    assert ok.start_by_min is not None and ok.start_by_min > 0


def test_readiness_is_advice_not_maintenance():
    p = _planner()
    if p is None:
        print("   skipped: no replay feed or street graph")
        return
    r = M.Recommender(p, _source(lambda ch: (T, _flat()))).readiness(
        {"node": "G71F070", "p_flood": 1.0, "flood_m3_max": 12.0, "minutes_to_flood": 120.0})
    assert r.status == "advisory" and r.tool is None
    assert "no cleaning adds capacity" in r.does


def test_a_logger_is_only_recommended_where_it_would_see_the_blockage():
    p = _planner()
    if p is None:
        print("   skipped: no replay feed or street graph")
        return
    rec = M.Recommender(p, _source(lambda ch: (T, _flat())))
    item = {"conduit": "G71F070_G71F06R_l1", "severity": 0.75, "harm_index": 40.0,
            "evidence_sigma": 1.0, "threshold_sigma": 4.8}
    link = p.twin.links[item["conduit"]]
    healthy = {link.us: _flat(0.1), link.ds: _flat(0.1)}
    seen = rec.instrument(item, {link.us: _flat(1.5), link.ds: _flat(0.1)}, healthy)
    blind = rec.instrument(item, {link.us: _flat(0.2), link.ds: _flat(0.1)}, healthy)
    assert seen.status == "advisory" and seen.chamber == link.us
    assert blind.status == "refused", blind.status


def test_a_preventive_visit_hands_over_to_a_confirmed_incident():
    confirmed = {"id": "confirmed:1", "covers": ["P1", "P2"], "targets": ["P1", "P2"]}
    prev = [{"id": "preventive:P1", "targets": ["P1"], "start_by_min": 30},
            {"id": "preventive:P9", "targets": ["P9"], "start_by_min": 10}]
    w = M.merge_worklist(confirmed, prev)
    assert w["transition"] and w["overlap"] == ["P1"]
    assert w["items"][0]["id"] == "confirmed:1"
    assert w["items"][0]["supersedes"] == ["preventive:P1"]
    sup = next(x for x in w["items"] if x["id"] == "preventive:P1")
    assert sup["status"] == "superseded" and sup["superseded_by"] == "confirmed:1"
    assert next(x for x in w["items"] if x["id"] == "preventive:P9").get("status") != "superseded"
    none = M.merge_worklist(None, prev)
    assert not none["transition"] and none["items"][0]["id"] == "preventive:P9"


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
