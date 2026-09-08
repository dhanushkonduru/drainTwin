"""Test the residual machinery against a documented real blockage.

The Bellinge dataset records, in its list of known failures, that the throttle
pipe between the G71F04R and G71F06R structures was blocked from 23 to 28 July
2020, and names the five instruments it affected. That gives a real fault with
a known location, a known window and a known blast radius.

This script compares the twin against the recorded observations over two storms
of similar size, one three days before the blockage and one during it, and asks
whether the residuals separate the two. The G80 and G73 instruments sit in
other catchments and act as negative controls.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from draintwin import config as C
from draintwin import localize as L
from draintwin.faults import candidate_conduits
from draintwin.inp import InpFile
from draintwin.library import Library, _apply_regime
from draintwin.network import Twin
from draintwin.runner import Scenario

# The same physical structure carries different node names in the synthetic
# channel set and in the instrument-to-model mapping the dataset documents.
ALIAS = {"G71F04R": "G71F090", "G71F05R": "G71F05R_skyl"}

# The documented failure names the throttle pipe between G71F04R and G71F06R,
# recorded as diameter 277 mm. Exactly one conduit in the model matches.
TRUE_CONDUIT = "G71F265_G71F070_l2"


def signature_match(report: dict, mode: str = "mean", smooth: int = 6) -> dict:
    """Does the observed shift point at the pipe the dataset says was blocked?

    The residual at each structure moves by a sustained amount when a blockage
    is present, so the real observation is reduced to a vector of shifts in
    units of that structure's own residual spread, and compared in direction
    against the simulated signature of every candidate conduit.
    """
    before = report["windows"]["jul2020_pre"]["channels"]
    during = report["windows"]["jul2020_blocked"]["channels"]
    twin = Twin(InpFile.read(C.INP))
    targets: list[str] = []
    for d in C.DISTRICTS:
        targets += candidate_conduits(twin, d)
    lib = Library("wet", C.RUNS / "library")
    if lib.baseline is None:
        return {}

    shared, rows = [], []
    for i, name in enumerate(lib.channels):
        real = ALIAS.get(name, name)
        if real in before and real in during:
            shared.append((i, name, real))
    if len(shared) < 5:
        return {}

    sd = np.array([max(before[r]["sd_residual"], 1e-3) for _, _, r in shared])
    observed = np.array([(during[r]["bias"] - before[r]["bias"]) for _, _, r in shared]) / sd

    idx = [i for i, _, _ in shared]
    lib_sig = L.sigma(lib.baseline, lib.channels)
    names, sigs = [], []
    for t in targets:
        series = lib.series(f"wet__blockage__{t}__{C.LIBRARY_SEVERITY:g}")
        if series is None:
            continue
        d = L.descriptor(series, lib.baseline, lib_sig, mode, smooth)[idx]
        if np.linalg.norm(d) <= 0:
            continue
        names.append(t)
        sigs.append(d)
    S = np.vstack(sigs)
    unit = S / np.linalg.norm(S, axis=1, keepdims=True)
    cos = unit @ (observed / np.linalg.norm(observed))
    order = np.argsort(-cos)
    rank = {names[i]: r + 1 for r, i in enumerate(order)}
    return {
        "channels": [r for _, _, r in shared],
        "observed_shift_sigma": {r: round(float(v), 2)
                                 for (_, _, r), v in zip(shared, observed)},
        "observed_energy_sigma": round(float(np.linalg.norm(observed)), 1),
        "documented_conduit": TRUE_CONDUIT,
        "documented_conduit_rank": rank.get(TRUE_CONDUIT),
        "candidates_ranked": len(names),
        "top": [{"conduit": names[i], "cosine": round(float(cos[i]), 3)}
                for i in order[:6]],
        "documented_conduit_cosine": round(float(cos[names.index(TRUE_CONDUIT)]), 3)
        if TRUE_CONDUIT in names else None,
    }


def load_observations(name: str) -> dict[str, pd.Series]:
    """Observed series per model node, as depth above the sensor 0-point."""
    outdir = C.DATA / "observations" / name
    zero = {n: z for _, n, z in C.REAL_CHANNELS}
    out: dict[str, pd.Series] = {}
    for path in sorted(outdir.glob("*.csv.gz")):
        df = pd.read_csv(path)
        node = str(df["node"].iloc[0])
        kind = str(df["kind"].iloc[0])
        t = pd.to_datetime(df["time"])
        v = pd.to_numeric(df["level"], errors="coerce")
        if kind == "level":
            v = v - zero.get(node, 0.0)
        s = pd.Series(v.values, index=t).sort_index()
        s = s[~s.index.duplicated()]
        if node in out:            # prefer the record with more valid data
            if s.notna().sum() <= out[node].notna().sum():
                continue
        out[node] = s
    return out


def simulate(regime: str, nodes: list[str], links: list[str]):
    sc = Scenario.from_file(C.INP)
    _apply_regime(sc.inp, regime)
    with contextlib.redirect_stdout(io.StringIO()):
        return sc.run(nodes=nodes, links=links)


def plan_for_real_event(report: dict, kappa: float = 12.0, mass: float = 0.8) -> dict:
    """Would one trip have covered the candidates the real evidence names?

    This is the question the whole access planner exists to answer, asked on a
    fault that actually happened rather than on an injected one.
    """
    from draintwin.access import AccessPlanner, RoadNetwork, build_chambers

    sm = report.get("signature_match") or {}
    if not sm.get("top"):
        return {}
    twin = Twin(InpFile.read(C.INP))
    cos = np.array([t["cosine"] for t in sm["top"]])
    p = np.exp(kappa * (cos - cos.max()))
    p = p / p.sum()
    posterior = {t["conduit"]: float(w) for t, w in zip(sm["top"], p)}

    roads = RoadNetwork.from_osm(C.DATA / "raw" / "osm_roads.json")
    chambers = build_chambers(twin, roads)
    depot = (float(np.mean([c.x for c in chambers.values()])),
             float(np.mean([c.y for c in chambers.values()])))
    planner = AccessPlanner(twin, roads, chambers, depot)
    plans = planner.plans(posterior, severity=0.7, max_plans=3)
    naive = planner.nearest_first(posterior)
    true_pipe = sm.get("documented_conduit")
    return {
        "posterior": {k: round(v, 3) for k, v in posterior.items()},
        "plans": [{k: v for k, v in pl.to_dict().items() if k != "route_nodes"}
                  | {"covers_documented_conduit": true_pipe in pl.covered}
                  for pl in plans],
        "nearest_first": ({k: v for k, v in naive.to_dict().items()
                           if k != "route_nodes"}
                          | {"covers_documented_conduit": true_pipe in naive.covered})
        if naive else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--obs", default="jul2020")
    ap.add_argument("--out", default=str(C.RUNS / "real_event.json"))
    args = ap.parse_args()

    twin = Twin(InpFile.read(C.INP))
    obs = load_observations(args.obs)
    nodes = [n for k, n, _ in C.REAL_CHANNELS if k == "node"]
    links = [n for k, n, _ in C.REAL_CHANNELS if k == "link"]

    report: dict = {
        "source": "Bellinge cleaned sensor archive, 2_cleaned_data",
        "documented_failure": (
            "23-07-2020 to 28-07-2020: the throttle pipe between G71F04R and "
            "G71F06R was blocked, so water entered the volume pipe"),
        "affected_instruments": C.JUL2020_AFFECTED,
        "windows": {},
    }

    bias: dict[str, float] = {}
    per_window: dict[str, dict[str, float]] = {}

    for regime in ("jul2020_pre", "jul2020_blocked"):
        r = simulate(regime, nodes, links)
        if not r.ok:
            report["windows"][regime] = {"error": r.error}
            continue
        meta = C.REGIMES[regime]
        start = pd.Timestamp(f"{meta['report_date']} {meta['report_time']}")
        times = start + pd.to_timedelta(r.times, unit="m")

        rows: dict[str, float] = {}
        detail: dict[str, dict] = {}
        for kind, node, _ in C.REAL_CHANNELS:
            pred = r.node_depth.get(node) if kind == "node" else r.link_flow.get(node)
            if pred is None or node not in obs:
                continue
            o = obs[node].reindex(times, method="nearest",
                                  tolerance=pd.Timedelta("3min"))
            m = o.notna().values
            if m.sum() < 20:
                continue
            p = np.asarray(pred, dtype=float)[m]
            y = o.values[m].astype(float)
            resid = y - p
            detail[node] = {
                "n": int(m.sum()),
                "observed_peak": round(float(np.nanmax(y)), 3),
                "predicted_peak": round(float(np.nanmax(p)), 3),
                "mean_residual": round(float(np.nanmean(resid)), 3),
                "peak_residual": round(float(resid[np.argmax(np.abs(resid))]), 3),
                "rms_residual": round(float(np.sqrt(np.nanmean(resid ** 2))), 3),
                # the part that matters for detecting a change: the twin's
                # standing offset at a structure is bias, not noise
                "bias": round(float(np.nanmean(resid)), 3),
                "sd_residual": round(float(np.nanstd(resid)), 3),
            }
            rows[node] = detail[node]["sd_residual"]
        per_window[regime] = rows
        report["windows"][regime] = {"note": meta["note"], "channels": detail}

    # the twin carries a standing offset at each structure; measure it on the
    # window before the blockage and judge the blocked window against that
    pre = per_window.get("jul2020_pre", {})
    blocked = per_window.get("jul2020_blocked", {})
    comparison = []
    same_catchment = {"G72K020", "G71F05R_skyl"}
    for node in sorted(set(pre) & set(blocked)):
        if node in C.JUL2020_AFFECTED:
            role = "affected"
        elif node in same_catchment:
            role = "same catchment"
        else:
            role = "remote control"
        comparison.append({
            "node": node,
            "role": role,
            "sd_before": pre[node],
            "sd_during": blocked[node],
            "ratio": round(blocked[node] / pre[node], 2) if pre[node] > 1e-6 else None,
        })
    report["comparison"] = comparison
    report["summary"] = {}
    for role in ("affected", "same catchment", "remote control"):
        sub = [c for c in comparison if c["role"] == role and c["ratio"]]
        report["summary"][role] = {
            "channels": len(sub),
            "median_ratio": round(float(np.median([c["ratio"] for c in sub])), 2)
            if sub else None,
        }

    # empirical model uncertainty: the spread of the residual after the
    # structure's standing offset is removed, which is what a change detector
    # actually has to beat
    if pre:
        report["empirical_model_sigma"] = {
            k: round(v, 3) for k, v in sorted(pre.items())}
        report["empirical_model_sigma_median"] = round(
            float(np.median(list(pre.values()))), 3)

    try:
        report["signature_match"] = signature_match(report, mode="peak")
        report["access_on_real_event"] = plan_for_real_event(report)
    except Exception as exc:                       # library may not be built yet
        report["signature_match"] = {"error": str(exc)[:200]}

    Path(args.out).write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v for k, v in report.items()
                      if k not in ("windows", "comparison")}, indent=1))
    print(f"\nwritten to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
