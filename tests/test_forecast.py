"""Checks on the forecast twin.

The first group is fast and needs no simulation: rain construction, ensemble
perturbation, the model edits each disturbance makes, and the state
definitions on a hand-made result. The second group reads the scenario runs
that scripts/build_forecast.py writes and checks that the physics goes the
way it must: no rain floods nothing, more rain floods more, a failed pump
moves no water, a raised outfall backs water up, a blockage raises the level
above it. Those are skipped, and say so, when the runs are not built.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from draintwin import config as C
from draintwin import forecast as FC
from draintwin.inp import InpFile
from draintwin.network import Twin
from draintwin.runner import FullResult

ISSUED = dt.datetime(2024, 6, 1, 6, 0)


def _inp() -> InpFile:
    return InpFile.read(C.INP)


# ------------------------------------------------------------------ rain


def test_a_design_storm_arrives_after_its_delay_with_its_depth():
    spec = FC.get_scenario("heavy")
    rain = FC.forecast_rain(spec, ISSUED)
    assert min(rain) == ISSUED + dt.timedelta(minutes=spec.rain.delay_min), min(rain)
    assert abs(sum(rain.values()) - spec.rain.depth_mm) < 1e-6, sum(rain.values())
    assert max(rain) < ISSUED + dt.timedelta(minutes=spec.rain.delay_min + spec.rain.duration_min)


def test_a_dry_scenario_has_no_rain_but_a_valid_rain_file():
    spec = FC.get_scenario("dry")
    assert FC.forecast_rain(spec, ISSUED) == {}
    with tempfile.TemporaryDirectory() as d:
        path = FC.write_rain(Path(d) / "r.dat", ["rg5425", "rg5427"], None, {}, anchor=ISSUED)
        lines = path.read_text().split()
    # SWMM refuses a gauge with no record at all, so each gets one dry minute
    assert lines.count("rg5425") == 1 and lines.count("rg5427") == 1, lines


def test_members_are_reproducible_and_member_zero_is_the_scenario_as_stated():
    spec = FC.get_scenario("heavy")
    assert FC.member_perturbation(spec, 0) == (1.0, 0.0)
    a = [FC.member_perturbation(spec, k) for k in range(1, spec.members)]
    b = [FC.member_perturbation(spec, k) for k in range(1, spec.members)]
    assert a == b
    mults = np.array([m for m, _ in a])
    shifts = np.array([s for _, s in a])
    assert mults.min() > 0.3 and mults.max() < 3.0, mults
    assert np.all(np.abs(shifts) <= spec.shift_min), shifts
    assert len(set(np.round(mults, 6))) == len(mults), "members should differ"


def test_measured_rain_and_forecast_rain_add_on_the_same_minute():
    t = ISSUED
    with tempfile.TemporaryDirectory() as d:
        p = FC.write_rain(Path(d) / "r.dat", ["g"], {"g": {t: 0.5}}, {t: 0.25}, anchor=t)
        row = p.read_text().split()
    assert float(row[-1]) == 0.75, row


def test_a_historical_scenario_replays_the_gauge_record_scaled():
    spec = FC.get_scenario("historical")
    rain = FC.forecast_rain(spec, ISSUED)
    a = dt.datetime.fromisoformat(spec.rain.start)
    rec = FC.read_record(a, a + dt.timedelta(hours=spec.horizon_h))
    mean = sum(sum(v.values()) for v in rec.values()) / len(rec)
    assert abs(sum(rain.values()) - mean * spec.rain.scale) < 1e-6


# ----------------------------------------------------------- disturbances


def test_a_pump_failure_holds_the_pump_off_and_removes_its_rules():
    inp = _inp()
    FC.fail_pumps(inp, ["G71F68Yp1"])
    row = inp.get_row("PUMPS", "G71F68Yp1")
    assert row[4] == "OFF" and row[5] == "0" and row[6] == "0", row
    text = "\n".join(inp.sections["CONTROLS"])
    assert "VACIADO_G71F68Y_ON" not in text, "a rule that switches the pump on survived"
    assert "RULE DT_FAIL_G71F68Yp1" in text and "STATUS = OFF" in text
    # rules that do not name the pump are left alone
    assert "CLOSE_05GATE_RAIN_CONDITION" in text


def test_a_raised_outfall_is_fixed_above_its_invert():
    inp = _inp()
    FC.raise_outfalls(inp, "all", 1.0)
    for r in inp.rows("OUTFALLS"):
        assert r[2] == "FIXED" and abs(float(r[3]) - (float(r[1]) + 1.0)) < 1e-6, r


def test_unknown_targets_are_refused_rather_than_ignored():
    inp, twin = _inp(), Twin.from_file(C.INP)
    for d in (FC.Disturbance("pump_failure", "NOPE"), FC.Disturbance("outfall_stage", "NOPE", 1),
              FC.Disturbance("blockage", "NOPE", 0.5)):
        try:
            FC.apply_disturbance(inp, twin, d)
        except KeyError:
            continue
        raise AssertionError(f"{d.label} was accepted")
    try:
        FC.get_scenario("no_such_scenario")
    except KeyError:
        pass
    else:
        raise AssertionError("an unknown scenario was accepted")


# ------------------------------------------------------------ state rules


def _synthetic():
    twin = Twin.from_file(C.INP)
    link = next(l for l in twin.conduits() if l.geom1 > 0.3 and twin.nodes[l.us].max_depth > 1.5)
    n = link.us
    nd = twin.nodes[n]
    geo = FC.Geometry.of(twin, [n], [link.name])
    t = np.arange(0, 60, 5, dtype=float)
    depth = np.full((1, t.size), 0.05)
    depth[0, 4:] = link.geom1 + 0.3                 # over the crown from +20
    depth[0, 8:] = nd.max_depth                    # at the cover from +40
    res = FullResult(t, [n], [link.name], depth, nd.invert + depth,
                     np.zeros((1, t.size)), np.zeros((1, t.size)),
                     np.where(depth > link.geom1, 1.0, 0.3)[:1], np.zeros((1, t.size)))
    return FC.summarise(res, geo), geo


def test_surcharge_and_flooding_are_timed_from_the_issue():
    s, _ = _synthetic()
    assert s["t_surcharge"][0] == 20.0, s["t_surcharge"]
    assert s["t_flood"][0] == 40.0, s["t_flood"]
    assert s["t_full"][0] == 20.0, s["t_full"]


# --------------------------------------------------- the built scenarios


def _ens(name):
    d = FC.FORECAST / name
    return FC.Ensemble.load(d) if (d / "members.json").exists() else None


def _skip(name):
    print(f"   skipped: scenario {name} not built, run scripts/build_forecast.py")


def test_dry_weather_floods_and_surcharges_nothing():
    e = _ens("dry")
    if e is None:
        return _skip("dry")
    s = FC.summary(e, Twin.from_file(C.INP))
    assert all(v == 0 for v in s["counts"].values()), s["counts"]


def test_more_rain_floods_more():
    h, x = _ens("heavy"), _ens("extreme")
    if h is None or x is None:
        return _skip("heavy/extreme")
    fh = h.s["flood_m3"][0].sum()
    fx = x.s["flood_m3"][0].sum()
    assert fx > fh > 0, (fh, fx)


def test_nothing_is_critical_before_the_rain_can_arrive():
    e = _ens("heavy")
    if e is None:
        return _skip("heavy")
    spec = FC.get_scenario("heavy")
    s = FC.summary(e, Twin.from_file(C.INP))
    first = min(r["minutes_to_critical"] for r in s["nodes"] if r["minutes_to_critical"] is not None)
    assert first >= spec.rain.delay_min - spec.shift_min, first
    for r in s["nodes"]:
        assert 0 <= r["p_surcharge"] <= 1 and 0 <= r["p_flood"] <= 1


def test_a_failed_pump_station_moves_no_water():
    h, f = _ens("heavy"), _ens("heavy_pump_failure")
    if h is None or f is None:
        return _skip("heavy_pump_failure")
    for p in FC.PUMP_STATION.split(","):
        if p not in f.keep_links:
            print("   skipped: pump flows not kept in this build, rerun build_forecast --force")
            return
        k = f.keep_links.index(p)
        assert np.abs(f.flow[:, k]).max() < 1e-6, np.abs(f.flow[:, k]).max()
        assert np.abs(h.flow[:, h.keep_links.index(p)]).max() > 1e-3
    well = Twin.from_file(C.INP).links[FC.PUMP_STATION.split(",")[0]].us
    i = h.node_index[well]
    assert f.s["peak_depth"][0][i] > h.s["peak_depth"][0][i] + 0.1


def test_a_high_receiving_water_backs_up_into_the_network():
    h, o = _ens("heavy"), _ens("heavy_high_outfall")
    if h is None or o is None:
        return _skip("heavy_high_outfall")
    twin = Twin.from_file(C.INP)
    feeding = [l.us for l in twin.links.values() if l.ds in twin.outfalls() and l.us in h.node_index]
    raised = [o.s["peak_head"][0][h.node_index[n]] - h.s["peak_head"][0][h.node_index[n]] for n in feeding]
    assert np.median(raised) > 0.2, raised


def test_a_blocked_throttle_holds_water_above_it_and_starves_below():
    # The throttle sits under a volume pipe with an overflow, so the peak above
    # it is capped; what a restriction changes is how long water stands there.
    h, b = _ens("heavy"), _ens("heavy_blockage")
    if h is None or b is None:
        return _skip("heavy_blockage")
    link = Twin.from_file(C.INP).links[FC.THROTTLE]
    up, down = h.node_index[link.us], h.node_index[link.ds]
    assert b.depth[0, up].mean() > h.depth[0, up].mean() + 0.2
    assert b.depth[0, down].mean() < h.depth[0, down].mean()


def test_the_worst_member_envelope_bounds_every_member():
    e = _ens("heavy")
    if e is None:
        return _skip("heavy")
    n = e.nodes[int(np.argmax(e.s["peak_depth"][0]))]
    env = e.depth_envelope(n)
    assert np.all(env[None, :] >= e.depth[:, e.node_index[n], :] - 1e-6)
    assert e.depth_envelope("NO_SUCH_NODE") is None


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
