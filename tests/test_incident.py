"""Checks on the incident lifecycle.

The synthetic checks drive :func:`draintwin.incident.derive` with made-up
evidence states, so every path through the lifecycle is exercised, including
the ones the recorded data never takes. The replay checks run the real July
2020 archive through the live engine and need the feed built
(scripts/build_live.py); they are skipped, and say so, when it is not.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

from draintwin import incident as I
from draintwin import live as LV


def _stamp(i: int) -> str:
    return f"t{i:03d}"


def _states(spec: str) -> list[str]:
    """d dry, s storm, a anomaly, A alarm, one letter per tick."""
    m = {"d": "dry", "s": "storm", "a": "anomaly", "A": "alarm"}
    return [m[c] for c in spec]


def _episodes(st: list[str], asserted: dict[int, int | None]) -> list[dict]:
    out, start = [], None
    for k, s in enumerate(st + ["dry"]):
        if s == "alarm" and start is None:
            start = k
        elif s != "alarm" and start is not None:
            out.append({"first": start, "last": k - 1, "asserted_at": asserted.get(start),
                        "reason": "fell back"})
            start = None
    return out


def _derive(spec, asserted, i, ivs=(), verdict=None):
    st = _states(spec)
    return I.derive(i, st, _episodes(st, asserted), _stamp, list(ivs),
                    lambda iv, at: verdict)


def test_quiet_weather_is_normal():
    lc = _derive("dddsssddd", {}, 8)
    assert lc.state == I.NORMAL and not lc.events


def test_a_brief_excursion_is_an_anomaly_then_normal_again():
    assert _derive("ddaa", {}, 3).state == I.ANOMALY
    lc = _derive("ddaass", {}, 5)
    assert lc.state == I.NORMAL, lc.state


def test_an_alarm_the_gate_never_asserts_is_evaluated_then_dismissed():
    spec = "ddaaAAAAsss"
    assert _derive(spec, {4: None}, 6).state == I.EVALUATING
    lc = _derive(spec, {4: None}, 10)
    assert lc.state == I.DISMISSED
    assert [e.to for e in lc.events] == [I.ANOMALY, I.EVALUATING, I.DISMISSED]
    assert I.valid_path(lc.events)


def test_an_asserted_incident_persists_after_the_rain():
    spec = "ddaaAAAAAddddd"
    assert _derive(spec, {4: 6}, 5).state == I.EVALUATING
    assert _derive(spec, {4: 6}, 7).state == I.ASSERTED
    lc = _derive(spec, {4: 6}, 13)
    assert lc.state == I.PERSISTENT, lc.state
    assert [e.to for e in lc.events] == [I.ANOMALY, I.EVALUATING, I.ASSERTED, I.PERSISTENT]


def test_the_next_storm_reasserts_a_persistent_incident():
    spec = "ddaaAAAAAdddddAAAA"
    lc = _derive(spec, {4: 6, 14: None}, 16)
    assert lc.state == I.ASSERTED, lc.state
    assert I.valid_path(lc.events)


def test_reported_work_is_verified_before_anything_is_closed():
    spec = "ddaaAAAAAddddddddd"
    iv = I.Intervention(11, _stamp(11), "C1", "jet_truck", ["P1"])
    assert _derive(spec, {4: 6}, 10, [iv]).state == I.PERSISTENT
    pending = _derive(spec, {4: 6}, 13, [iv], {"result": "pending", "reason": "no storm yet"})
    assert pending.state == I.VERIFYING, pending.state
    running = _derive(spec, {4: 6}, 13, [iv], {"result": "running", "reason": ""})
    assert running.state == I.VERIFYING


def test_a_passed_verification_resolves_and_a_failed_one_reasserts():
    spec = "ddaaAAAAAddddddddd"
    iv = I.Intervention(11, _stamp(11), "C1", "jet_truck", ["P1"])
    ok = _derive(spec, {4: 6}, 16, [iv], {"result": "pass", "reason": "clear", "decided_tick": 15})
    assert ok.state == I.RESOLVED and ok.since_tick == 15, (ok.state, ok.since_tick)
    bad = _derive(spec, {4: 6}, 16, [iv], {"result": "fail", "reason": "still there",
                                           "decided_tick": 15})
    assert bad.state == I.ASSERTED and "still there" in bad.events[-1].reason
    for lc in (ok, bad):
        assert I.valid_path(lc.events), [e.to for e in lc.events]


def test_work_reported_against_no_incident_changes_nothing():
    spec = "ddddddd"
    iv = I.Intervention(3, _stamp(3), "C1", "jet_truck", ["P1"])
    assert _derive(spec, {}, 6, [iv], {"result": "pass", "reason": ""}).state == I.NORMAL


def test_an_impossible_jump_is_caught():
    evs = [I.Event(0, "a", I.EVALUATING, ""), I.Event(1, "b", I.RESOLVED, "")]
    assert not I.valid_path(evs)


# ---------------------------------------------------------------- replay


def _replay():
    if not (LV.LIVE / "replay.npz").exists():
        return None
    return LV.Engine("replay")


def _at(e, stamp: str) -> int:
    return int((pd.Timestamp(stamp) - e.feed.start) / pd.Timedelta(minutes=e.feed.meta["step_min"]))


def test_the_recorded_july_takes_the_documented_path():
    e = _replay()
    if e is None:
        print("   skipped: no replay feed, run scripts/build_live.py")
        return
    run = e.run()
    assert e.loop.lifecycle(run, _at(e, "2020-07-19 12:00"))["state"] == I.NORMAL
    assert e.loop.lifecycle(run, _at(e, "2020-07-21 12:00"))["state"] == I.DISMISSED
    lc = e.loop.lifecycle(run, _at(e, "2020-07-24 06:00"))
    assert lc["state"] == I.ASSERTED, lc["state"]
    asserted = next(ev for ev in lc["events"] if ev["to"] == I.ASSERTED)
    assert asserted["at"].startswith("2020-07-23T21"), asserted


def test_work_reported_while_the_blockage_was_still_there_fails_verification():
    # The utility's record has the pipe blocked until the 28th, so a crew
    # report on the 24th must not close the incident: the evidence stays up.
    e = _replay()
    if e is None:
        print("   skipped: no replay feed, run scripts/build_live.py")
        return
    run = e.run(seed=0)
    e.loop.interventions.pop(run.key, None)
    k = _at(e, "2020-07-24 12:00")
    e.loop.intervene(run, k)
    early = e.loop.lifecycle(run, k + 12)
    assert early["state"] == I.VERIFYING and early["verification"]["result"] == "pending"
    later = e.loop.lifecycle(run, _at(e, "2020-07-26 12:00"))
    assert later["state"] == I.ASSERTED, later["state"]
    assert later["verification"]["result"] == "fail"
    e.loop.interventions.pop(run.key, None)


def test_work_reported_at_the_documented_clearance_is_left_pending():
    e = _replay()
    if e is None:
        print("   skipped: no replay feed, run scripts/build_live.py")
        return
    run = e.run()
    e.loop.interventions.pop(run.key, None)
    end = e.feed.T - 1
    k = _at(e, "2020-07-28 12:00")
    inc = e.incident(run, k)
    if inc is None or inc.get("dispatch") is None:
        print("   skipped: no asserted incident on the 28th in this build")
        return
    e.loop.intervene(run, k)
    lc = e.loop.lifecycle(run, end)
    assert lc["verification"]["result"] in ("pending", "pass", "fail")
    # the feed ends within a day of the work, with the evidence window still
    # full of pre-work readings, so nothing can honestly be concluded yet
    assert lc["verification"]["result"] == "pending", lc["verification"]
    e.loop.interventions.pop(run.key, None)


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
