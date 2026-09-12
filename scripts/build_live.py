"""Precompute what the live console streams: a healthy twin over a whole period.

    ./.venv/bin/python scripts/build_live.py

Detection compares what the instruments say with what a healthy twin says for
the same rain. Over a single storm that twin is one run. Watched live, it has to
be a continuous run over days, so a quiet night, a storm the network handles
and a storm it does not all sit on the same clock.

Two feeds are written to runs/live/.

``replay`` is the real archive: eleven days of July 2020 around the
documented blockage of the G71 throttle pipe (23 to 28 July). The instruments
are what they recorded, calibrated for the twin's standing bias, and the twin
beside them is healthy and never told about the blockage.

``drill`` is the 29 June 2012 storm that the evaluation uses. Its instruments
are synthetic, so a blockage can be put into any pipe from the console, taken
from the signature library, and hidden from the detector like any other fault.

Both also record water depth at every chamber and flow in every pipe of the
studied districts, which is what the 3D scene draws water with.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from draintwin import config as C
from draintwin import observations as O
from draintwin.faults import candidate_conduits
from draintwin.library import _apply_regime
from draintwin.network import Twin
from draintwin.runner import Scenario
from draintwin.site import Site

OUT = C.RUNS / "live"

# The replay starts a day and a half before the first storm, so the console
# opens on dry weather and the reader sees what "nothing to report" looks like
# before anything happens.
REPLAY = {
    "start_date": "07/17/2020", "start_time": "12:00:00",
    "report_date": "07/18/2020", "report_time": "00:00:00",
    "end_date": "07/29/2020", "end_time": "00:00:00",
}
DOCUMENTED = {
    "start": "2020-07-23 00:00:00",
    "end": "2020-07-28 23:59:00",
    # the model pipe scripts/real_event.py identifies as that throttle
    "conduit": "G71F265_G71F070_l2",
    "note": "throttle pipe between G71F04R and G71F06R blocked; water backed "
            "into the volume pipe (Bellinge sensor documentation)",
}


def rain_series(start: pd.Timestamp, n: int, step_min: int = 5) -> np.ndarray:
    """Catchment-mean rainfall in mm per step, on the twin's clock."""
    path = C.INP.parent / "rg_bellinge_Jun2010_Aug2021.dat"
    df = pd.read_csv(path, sep=r"\s+", header=None,
                     names=["g", "y", "m", "d", "H", "M", "v"])
    end = start + pd.Timedelta(minutes=step_min * n)
    df = df[(df.y >= start.year) & (df.y <= end.year)]
    df["t"] = pd.to_datetime(dict(year=df.y, month=df.m, day=df.d,
                                  hour=df.H, minute=df.M))
    df = df[(df.t >= start - pd.Timedelta(minutes=step_min)) & (df.t < end)]
    wide = df.pivot_table(index="t", columns="g", values="v", aggfunc="sum")
    mean = wide.mean(axis=1)
    # The gauge file lists only minutes with rain, so empty minutes are zero.
    # Each twin sample reports the rain that fell in the step up to it.
    stamps = start + pd.to_timedelta(np.arange(n) * step_min, unit="m")
    binned = mean.resample(f"{step_min}min", label="right", closed="right").sum()
    return binned.reindex(stamps, fill_value=0.0).values.astype(np.float32)


def run_twin(site: Site, window: dict, nodes: list[str], links: list[str],
             channels: list[tuple[str, str]]):
    sc = Scenario.from_file(site.model)
    _apply_regime(sc.inp, window)
    want_nodes = sorted(set(nodes) | {n for k, n in channels if k == "node"})
    want_links = sorted(set(links) | {n for k, n in channels if k == "link"})
    with contextlib.redirect_stdout(io.StringIO()):
        run = sc.run(nodes=want_nodes, links=want_links)
    if not run.ok:
        raise SystemExit(f"twin run failed: {run.error}")
    return run


def studied(twin: Twin, site: Site) -> tuple[list[str], list[str]]:
    conduits: list[str] = []
    for d in site.districts or [""]:
        conduits += candidate_conduits(twin, d)
    nodes = sorted({twin.links[c].us for c in conduits}
                   | {twin.links[c].ds for c in conduits})
    return nodes, conduits


def save(name: str, run, channels: list[tuple[str, str]], window: dict, nodes,
         conduits, observed: np.ndarray | None, meta: dict) -> None:
    start = O.window_start(window)
    n = len(run.times)
    twin_ch = run.vector(channels).astype(np.float32)
    depth = np.vstack([run.node_depth.get(k, np.zeros(n)) for k in nodes]).astype(np.float32)
    flow = np.vstack([run.link_flow.get(k, np.zeros(n)) for k in conduits]).astype(np.float32)
    arrays = dict(times=run.times.astype(np.float32), twin=twin_ch,
                  depth=depth, flow=flow, rain=rain_series(start, n))
    if observed is not None:
        arrays["observed"] = observed.astype(np.float32)
    OUT.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(OUT / f"{name}.npz", **arrays)
    meta = {"name": name, "start": str(start), "step_min": 5, "samples": n,
            "channels": [c for _, c in channels],
            "channel_kinds": [k for k, _ in channels], "nodes": nodes, "conduits": conduits,
            "window": window, **meta}
    (OUT / f"{name}.json").write_text(json.dumps(meta, indent=1))
    print(f"  wrote {OUT / name}.npz  {n} samples, {len(nodes)} chambers, "
          f"{len(conduits)} pipes")


def observed_on_clock(site: Site, twin: Twin, folder: Path, window: dict,
                      times: np.ndarray) -> tuple[np.ndarray, dict]:
    series = O.read_folder(folder, site, twin)
    aligned = O.align(series, O.window_start(window), times)
    rows, cover = [], {}
    for name in site.channel_names:
        v = aligned.get(name)
        if v is None:
            v = np.full(len(times), np.nan)
        v = v.astype(float)
        bias = site.bias.get(name)
        if bias is not None:
            v = v - bias                     # the twin's standing offset
        rows.append(v)
        cover[name] = round(float(np.isfinite(v).mean()), 3)
    return np.vstack(rows), cover


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=str(C.DATA / "sites" / "bellinge.json"))
    ap.add_argument("--observations", default=str(C.DATA / "observations" / "jul2020"))
    ap.add_argument("--only", choices=["replay", "drill"], default=None)
    args = ap.parse_args()

    site = Site.load(args.site)
    twin = Twin.from_file(site.model)
    nodes, conduits = studied(twin, site)

    if args.only in (None, "replay"):
        t0 = time.time()
        print("replay: healthy twin over 18 to 29 July 2020 (takes a few minutes)")
        run = run_twin(site, REPLAY, nodes, conduits, site.channels)
        observed, cover = observed_on_clock(site, twin, Path(args.observations),
                                            REPLAY, run.times)
        save("replay", run, site.channels, REPLAY, nodes, conduits, observed, {
            "title": "July 2020, real instruments",
            "regime_library": "jul2020_blocked",
            "library_dir": "library_jul2020",
            "documented": DOCUMENTED,
            "coverage": cover,
            "source": "Bellinge cleaned sensor archive, 1-minute data on a 5-minute clock",
        })
        print(f"  {time.time() - t0:.0f} s")

    if args.only in (None, "drill"):
        t0 = time.time()
        print("drill: healthy twin over the 29 June 2012 storm")
        # The drill uses the library the published evaluation was run on,
        # which records the monitored structures themselves plus pump flows.
        window = site.regimes["wet"]
        run = run_twin(site, window, nodes, conduits, C.CHANNELS)
        save("drill", run, C.CHANNELS, window, nodes, conduits, None, {
            "title": "29 June 2012 storm, synthetic instruments",
            "regime_library": "wet",
            "library_dir": "library",
        })
        print(f"  {time.time() - t0:.0f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
