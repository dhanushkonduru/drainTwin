"""Checks on catchment delineation and rain. Fast, no data download needed."""

from __future__ import annotations

import datetime as dt
import math
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from draintwin import catchments as K
from draintwin import rain as R
from draintwin.inp import InpFile
from draintwin.network import Twin


def grid_twin(n: int = 6, spacing: float = 60.0) -> Twin:
    """A square grid of manholes falling to one outfall, written as a model."""
    lines = ["[TITLE]", "grid", "[OPTIONS]", "FLOW_UNITS CMS",
             "[JUNCTIONS]", ]
    names = []
    for i in range(n):
        for j in range(n):
            name = f"N{i}_{j}"
            names.append((name, i * spacing, j * spacing))
            lines.append(f"{name} {20.0 - 0.1 * (i + j):.2f} 2.5 0 0 0")
    lines.append("[OUTFALLS]")
    lines.append("OUT 15.0 FREE NO")
    lines.append("[CONDUITS]")
    k = 0
    for i in range(n):
        for j in range(n - 1):
            lines.append(f"C{k} N{i}_{j} N{i}_{j+1} {spacing} 0.013 0 0 0 0"); k += 1
    for i in range(n - 1):
        lines.append(f"C{k} N{i}_{n-1} N{i+1}_{n-1} {spacing} 0.013 0 0 0 0"); k += 1
    lines.append(f"C{k} N{n-1}_{n-1} OUT {spacing} 0.013 0 0 0 0")
    lines.append("[XSECTIONS]")
    for i in range(k + 1):
        lines.append(f"C{i} CIRCULAR 0.3 0 0 0 1")
    lines.append("[COORDINATES]")
    for name, x, y in names:
        lines.append(f"{name} {x} {y}")
    lines.append(f"OUT {(n-1)*spacing} {n*spacing}")
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "grid.inp"
        p.write_text("\n".join(lines) + "\n")
        return Twin.from_file(p)


def test_a_regular_grid_gives_regular_catchments():
    twin = grid_twin(n=6, spacing=60.0)
    cats, rep = K.delineate(twin, max_radius_m=40.0)
    assert rep["catchments"] == 36, rep
    inner = [c for c in cats if not c.clipped_by_radius]
    # inner cells of a 60 m grid are 60x60 squares: 0.36 ha
    areas = [c.area_ha for c in inner]
    assert areas, "no interior cells"
    assert abs(np.median(areas) - 0.36) < 0.02, np.median(areas)


def test_the_radius_caps_the_outer_cells():
    twin = grid_twin(n=4, spacing=200.0)
    cats, rep = K.delineate(twin, max_radius_m=30.0)
    # every cell is radius-bound at this spacing: a 60x60 square
    assert rep["capped_at_radius"] == len(cats), rep
    assert all(abs(c.area_ha - 0.36) < 1e-3 for c in cats)


def test_outfalls_get_no_catchment():
    twin = grid_twin()
    cats, _ = K.delineate(twin)
    assert not any(c.node == "OUT" for c in cats)


def test_a_bigger_radius_never_shrinks_the_total():
    twin = grid_twin()
    totals = [sum(c.area_ha for c in K.delineate(twin, max_radius_m=r)[0])
              for r in (20, 30, 45, 70)]
    assert totals == sorted(totals), totals


def test_fitting_the_radius_hits_a_target_area():
    twin = grid_twin(n=8, spacing=50.0)
    target = 3.0
    r, rep = K.fit_radius(twin, target)
    assert abs(rep["total_area_ha"] - target) / target < 0.02, rep
    assert 5.0 < r < 150.0


def test_a_design_storm_delivers_the_depth_it_was_asked_for():
    s = R.design_storm(24.0, duration_min=180, step_min=5)
    assert abs(s.total_mm - 24.0) < 1e-6
    assert s.duration_min == 180 and len(s.depths_mm) == 36
    # peaked, not flat, and the peak sits before the middle
    assert s.depths_mm.max() > 4 * np.median(s.depths_mm)
    assert int(np.argmax(s.depths_mm)) < len(s.depths_mm) // 2


def test_a_storm_round_trips_through_swmms_own_format():
    s = R.design_storm(12.0, 60, 5, start=dt.datetime(2024, 3, 1, 9, 0))
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "r.dat"
        s.write_dat(p)
        back = R.read_dat(p)
    assert abs(back.total_mm - 12.0) < 1e-3
    assert back.step_min == 5 and back.start == s.start
    assert back.source == "measured"      # a file on disk has no synthesis to claim


def test_the_wettest_window_finds_a_buried_burst():
    quiet = np.full(600, 0.01)
    quiet[400:436] = 1.0                  # 36 minutes of real rain
    s = R.rain_series if False else R.RainSeries(
        "g", dt.datetime(2024, 1, 1), 1, quiet, "measured")
    when, mm = R.wettest_window(s, hours=1.0)
    assert mm > 30, mm
    assert abs((when - dt.datetime(2024, 1, 1, 6, 37)).total_seconds()) < 40 * 60


def test_the_storm_window_brackets_the_rain():
    s = R.design_storm(10.0, 120, 5, start=dt.datetime(2024, 6, 1, 12, 0))
    w = s.window(lead_h=2, tail_h=6)
    assert w["start_time"] == "10:00:00"      # settles before the rain
    assert w["report_time"] == "12:00:00"     # reporting starts with it
    assert w["end_time"] == "20:00:00"        # and runs on while it drains
    assert "mm/h" in w["note"]


def test_installing_a_surface_replaces_rather_than_repeats():
    twin = grid_twin()
    cats, _ = K.delineate(twin)
    s = R.design_storm(10.0, 60, 5)
    inp = twin.inp
    K.install(inp, cats, s, "r.dat")
    first = len(inp.rows("SUBCATCHMENTS"))
    K.install(inp, cats, s, "r.dat")
    assert len(inp.rows("SUBCATCHMENTS")) == first, "a second install doubled the surface"
    assert len(inp.rows("RAINGAGES")) == 1
    assert len(inp.rows("SUBAREAS")) == first
    assert len(inp.rows("INFILTRATION")) == first


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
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
