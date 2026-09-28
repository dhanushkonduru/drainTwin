"""A forecast scenario turned into a work list before the storm.

Reads a scenario's ensemble and summary (scripts/build_forecast.py) and asks
:class:`draintwin.maintenance.Recommender` for four kinds of recommendation:
preventive visits to the pipes ranked by harm if blocked, readiness at the
chambers that flood even with every pipe clear, a pump-station visit when the
scenario takes pumps out, and temporary loggers where a harmful blockage would
be invisible to the meters.

The consequence ranking exists for the scenarios the blockage sweep was run
under. Other scenarios borrow it from the heavy-rain sweep, and say so, while
their deadlines come from their own forecast.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from . import forecast as FC
from . import maintenance as M
from . import vulnerability as VU
from .access import AccessPlanner
from .network import Twin

RANKING_FALLBACK = "heavy"
PREVENTIVE_N = 6
READINESS_N = 4
INSTRUMENT_N = 3


def _summary(name: str) -> dict:
    p = FC.FORECAST / name / "summary.json"
    if not p.exists():
        raise FileNotFoundError(f"scenario {name!r} has not been built: "
                                "./.venv/bin/python scripts/build_forecast.py")
    return json.loads(p.read_text())


def display_series(ens: FC.Ensemble, nodes: list[str], conduits: list[str], step: int = 3) -> dict:
    """Median depth per chamber and flow per pipe, every 15 minutes, for the 3D view."""
    di = [ens.node_index[n] for n in nodes if n in ens.node_index]
    dn = [n for n in nodes if n in ens.node_index]
    fi = {l: k for k, l in enumerate(ens.keep_links)}
    cl = [c for c in conduits if c in fi]
    depth = np.median(ens.depth[:, di, ::step], axis=0)
    flow = np.median(ens.flow[:, [fi[c] for c in cl], ::step], axis=0)
    return {"times": ens.times[::step].round(1).tolist(), "nodes": dn, "conduits": cl,
            "depth": np.round(depth.T, 3).tolist(), "flow": np.round(flow.T, 4).tolist(),
            "statistic": "ensemble median"}


def _pipe_deadline(summary: dict, twin: Twin, conduit: str) -> float | None:
    link = twin.links.get(conduit)
    if link is None:
        return None
    ts = [r["minutes_to_surcharge"] for r in summary["nodes"]
          if r["node"] in (link.us, link.ds) and r["minutes_to_surcharge"] is not None]
    return min(ts) if ts else None


def plan(name: str, planner: AccessPlanner, twin: Twin, route_xy=None) -> dict:
    """Every recommendation for one scenario, most urgent first within each kind."""
    summ = _summary(name)
    ens = FC.Ensemble.load(FC.FORECAST / name)
    rec = M.Recommender(planner, M.DepthSource(ens))
    own = "priorities" in summ
    ranking_from = name if own else RANKING_FALLBACK
    ranking = summ.get("priorities") or _summary(RANKING_FALLBACK).get("priorities") or []

    out: dict = {"scenario": name, "ranking_from": ranking_from, "preventive": [],
                 "readiness": [], "pumps": [], "instruments": [],
                 "depth_basis": rec.depth.basis}

    for item in ranking[:PREVENTIVE_N]:
        # the first chamber a blockage here would push critical; failing that
        # (its harm is more water at chambers already flooding), the moment the
        # pipe's own chambers surcharge in the forecast
        dl = item.get("minutes_to_first_new_critical") if own else None
        basis = None
        if dl is None:
            worse = {w["node"] for w in item.get("worst_chambers", [])}
            ts = [r["minutes_to_critical"] for r in summ["nodes"]
                  if r["node"] in worse and r["minutes_to_critical"] is not None]
            if ts:
                dl = min(ts)
                basis = ("minutes until the chambers a blockage here would make worse reach "
                         "their critical state in the forecast")
            else:
                dl = _pipe_deadline(summ, twin, item["conduit"])
                basis = "minutes until this pipe's own chambers surcharge in the forecast"
        r = rec.preventive(item, deadline_min=dl, own_deadline=own)
        if basis:
            r.deadline_basis = basis
        if not own:
            r.rationale.insert(0, f"ranked under the {RANKING_FALLBACK} sweep; deadline from "
                                  "this scenario's own forecast")
        out["preventive"].append(r.to_dict())

    flooded = [n for n in summ["nodes"] if n["level"] == "flood"]
    for node in flooded[:READINESS_N]:
        out["readiness"].append(rec.readiness(node).to_dict())

    for d in summ["scenario"].get("disturbances", []):
        if d["kind"] != "pump_failure":
            continue
        pumps = [p for p in d["target"].split(",") if p]
        well = twin.links[pumps[0]].us if pumps[0] in twin.links else None
        near = {well} | ({x for x in twin.undirected().neighbors(well)} if well else set())
        ts = [n["minutes_to_critical"] for n in summ["nodes"]
              if n["node"] in near and n["minutes_to_critical"] is not None]
        out["pumps"].append(rec.pump_check(pumps, min(ts) if ts else None).to_dict())

    blind = [r for r in ranking if not r["visible_to_sensors"]][:INSTRUMENT_N]
    if blind:
        cdir = VU.CONSEQUENCE / ranking_from
        healthy = FC.Ensemble.load(FC.FORECAST / ranking_from)
        for item in blind:
            p = cdir / f"block__{item['conduit']}__{item['severity']:g}.npz"
            if not p.exists():
                continue
            case = VU._load_case(p)
            cd = {n: case["depth"][k] for k, n in enumerate(case["depth_nodes"])}
            hd = {n: healthy.depth[0, healthy.node_index[n]] for n in cd if n in healthy.node_index}
            r = rec.instrument(item, cd, hd)
            if r is not None:
                out["instruments"].append(r.to_dict())

    if route_xy is not None:
        for group in ("preventive", "readiness", "pumps", "instruments"):
            for r in out[group]:
                r["route_xy"] = route_xy(r.get("route_nodes") or [])
    out["counts"] = {g: len(out[g]) for g in ("preventive", "readiness", "pumps", "instruments")}
    out["refusals"] = sum(len(r["refused"]) for g in ("preventive", "readiness", "pumps",
                                                        "instruments") for r in out[g])
    return out
