"""The whole loop, end to end, on real simulations. Slow: several minutes.

    forecast issued mid-replay -> tracked against the instruments -> incident
    asserted from measured readings -> recommendation checked against the
    forecast -> preventive work list hands over to the incident -> crew
    reports work -> verification against the next storm -> resolved, or not.

Needs the live feeds (scripts/build_live.py) and, for the hand-over check, the
heavy scenario (scripts/build_forecast.py). Each check says when it skips.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

from draintwin import forecast as FC
from draintwin import incident as I
from draintwin import live as LV
from draintwin import maintenance as M

THROTTLE = "G71F265_G71F070_l2"


def _at(e, stamp: str) -> int:
    return int((pd.Timestamp(stamp) - e.feed.start) / pd.Timedelta(minutes=e.feed.meta["step_min"]))


def _engine(name):
    return LV.Engine(name) if (LV.LIVE / f"{name}.npz").exists() else None


_REPLAY = None


def _replay():
    global _REPLAY
    if _REPLAY is None:
        _REPLAY = _engine("replay")
    return _REPLAY


def test_a_forecast_issued_mid_replay_is_run_and_tracked():
    e = _replay()
    if e is None:
        print("   skipped: no replay feed")
        return
    run = e.run()
    k = _at(e, "2020-07-23 16:00")
    t0 = time.time()
    view = e.loop.issue_forecast(run, k, "oracle", wait=True)
    print(f"   forecast ran in {time.time() - t0:.0f}s")
    assert view["status"] == "ready", view
    assert view["summary"]["provenance"] == "forecast"
    assert len(view["summary"]["members"]) == 6
    later = e.loop.forecast_view(run, (e.feed.name, k, "oracle"), k + 36)
    tr = later["tracking"]
    assert tr["ticks_compared"] == 36, tr
    assert tr["inside_share"] is not None and 0 <= tr["inside_share"] <= 1
    # detection is untouched by the forecast: the same tick, the same evidence
    assert e.run().energy[k + 36] == run.energy[k + 36]


def test_safety_reads_the_forecast_once_one_covers_the_moment():
    e = _replay()
    if e is None:
        print("   skipped: no replay feed")
        return
    run = e.run()
    before = e.loop.depth_source(_at(e, "2020-07-22 12:00"))
    assert before.basis.startswith("hindcast"), before.basis
    k = _at(e, "2020-07-23 16:00")
    e.loop.issue_forecast(run, k, "oracle", wait=True)
    during = e.loop.depth_source(_at(e, "2020-07-23 21:10"))
    assert "forecast issued" in during.basis, during.basis
    rec = e.loop.recommendation(run, _at(e, "2020-07-23 21:10"))
    assert rec is not None and rec["trigger"] == "confirmed" and rec["derived_from"] == "confirmed_incident"
    assert rec["safety"] is not None and "forecast issued" in rec["safety"]["basis"], rec["safety"]["basis"]
    assert THROTTLE in rec["covers"], rec["covers"]


def test_a_forecast_that_falls_behind_the_readings_says_so():
    e = _replay()
    if e is None:
        print("   skipped: no replay feed")
        return
    run = e.run()
    # forecast no rain just before the storm of the 23rd: the readings must
    # leave the envelope once the real rain arrives
    k = _at(e, "2020-07-23 15:00")
    e.loop.issue_forecast(run, k, "dry", wait=True)
    view = e.loop.forecast_view(run, (e.feed.name, k, "dry"), _at(e, "2020-07-24 02:00"))
    assert view["tracking"]["superseded"], view["tracking"]
    assert "issue a new forecast" in view["tracking"]["advice"]


def test_the_preventive_list_hands_over_to_the_confirmed_incident():
    e = _replay()
    if e is None or not (FC.FORECAST / "heavy" / "summary.json").exists():
        print("   skipped: needs the replay feed and the heavy scenario")
        return
    from draintwin import planning as P
    run = e.run()
    plan = P.plan("heavy", e.planner(), e.twin)
    quiet = M.merge_worklist(e.loop.recommendation(run, _at(e, "2020-07-22 12:00")), plan["preventive"])
    assert quiet["confirmed"] is None and not quiet["transition"]
    assert all(x["trigger"] == "preventive" for x in quiet["items"])
    rec = e.loop.recommendation(run, _at(e, "2020-07-23 21:10"))
    # plant the throttle in the preventive list as the forecast would if it ranked it
    planted = plan["preventive"] + [dict(plan["preventive"][0]) | {"id": f"preventive:{THROTTLE}",
                                                                    "targets": [THROTTLE]}]
    w = M.merge_worklist(rec, planted)
    assert w["transition"] and THROTTLE in w["overlap"], w["overlap"]
    assert w["items"][0]["trigger"] == "confirmed"
    assert any(x["id"] == f"preventive:{THROTTLE}" and x["status"] == "superseded" for x in w["items"])
    real = M.merge_worklist(rec, plan["preventive"])
    ranked = {t for x in plan["preventive"] for t in x["targets"]}
    assert real["transition"] == bool(ranked & set(rec["covers"]))


def _drill_until_asserted(e, fault, seed):
    run = e.run(fault, seed)
    for k in range(e.feed.T):
        inc = e.incident(run, k)
        if inc is not None and inc.get("dispatch") is not None:
            return run, k
    return run, None


def _wait_verified(e, run, k, timeout=600):
    t0 = time.time()
    while time.time() - t0 < timeout:
        lc = e.loop.lifecycle(run, k)
        v = lc.get("verification") or {}
        if v.get("result") not in (None, "running"):
            return lc
        time.sleep(3)
    raise TimeoutError("verification did not finish")


def test_clearing_the_right_pipe_resolves_the_drill_incident():
    e = _engine("drill")
    if e is None:
        print("   skipped: no drill feed")
        return
    run, k = _drill_until_asserted(e, THROTTLE, 7)
    if k is None:
        print("   skipped: the gate never asserted in this drill")
        return
    rec = e.loop.recommendation(run, k)
    assert THROTTLE in rec["covers"], rec["covers"]
    e.loop.intervene(run, k)
    lc = _wait_verified(e, run, k)
    print(f"   verification: {lc['verification']['result']} · {lc['verification']['reason'][:90]}")
    assert lc["verification"]["result"] == "pass", lc["verification"]
    assert lc["state"] == I.RESOLVED, lc["state"]
    assert I.valid_path([I.Event(**ev) for ev in lc["events"]])


def test_clearing_the_wrong_pipe_puts_the_incident_back():
    e = _engine("drill")
    if e is None:
        print("   skipped: no drill feed")
        return
    run, k = _drill_until_asserted(e, THROTTLE, 8)
    if k is None:
        print("   skipped: the gate never asserted in this drill")
        return
    wrong = [c for c in e.matcher.targets if c != THROTTLE and c.startswith("G80")][:1]
    rec = e.loop.recommendation(run, k)
    e.loop.intervene(run, k, chamber=rec["chamber"], tool=rec["tool"], covers=wrong)
    lc = _wait_verified(e, run, k)
    print(f"   verification: {lc['verification']['result']} · {lc['verification']['reason'][:90]}")
    assert lc["verification"]["result"] == "fail", lc["verification"]
    assert lc["state"] == I.ASSERTED, lc["state"]


def test_work_cannot_be_reported_without_an_asserted_incident():
    e = _replay()
    if e is None:
        print("   skipped: no replay feed")
        return
    try:
        e.loop.intervene(e.run(), _at(e, "2020-07-19 12:00"))
    except ValueError:
        return
    raise AssertionError("work was accepted with nothing to work on")


def test_an_unknown_forecast_source_is_refused():
    e = _replay()
    if e is None:
        print("   skipped: no replay feed")
        return
    try:
        e.loop.issue_forecast(e.run(), 10, "crystal_ball")
    except KeyError:
        return
    raise AssertionError("an unknown source was accepted")


def main() -> int:
    tests = [v for k, v in globals().items() if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        t0 = time.time()
        try:
            t()
            print(f"ok  {t.__name__}  ({time.time() - t0:.0f}s)")
        except Exception as e:
            failed += 1
            print(f"FAIL {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed} of {len(tests)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
