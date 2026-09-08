"""One event, end to end: detect, localise, gate, plan access, verify.

This is the loop the whole system exists to run. A blockage is injected into the
Bellinge model to stand in for reality, the sensors are read with noise, and
nothing downstream is told where the fault is.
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

from draintwin import config as C
from draintwin import faults as F
from draintwin import gate as G
from draintwin import localize as L
from draintwin import safety as S
from draintwin import verify as V
from draintwin.access import TOOLS, AccessPlanner, RoadNetwork, build_chambers
from draintwin.inp import InpFile
from draintwin.library import Library, _apply_regime
from draintwin.network import Twin
from draintwin.runner import Scenario
from scripts.evaluate import load_alternatives  # noqa: E402


def run(regime: str, fault: F.Fault | None, twin: Twin,
        nodes: list[str], links: list[str]):
    sc = Scenario.from_file(C.INP)
    _apply_regime(sc.inp, regime)
    if fault is not None:
        F.apply(sc.inp, twin, fault)
    with contextlib.redirect_stdout(io.StringIO()):
        return sc.run(nodes=nodes, links=links)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", default="")
    ap.add_argument("--severity", type=float, default=0.68)
    ap.add_argument("--regime", default="wet")
    ap.add_argument("--mode", default="peak")
    ap.add_argument("--smooth", type=int, default=6)
    ap.add_argument("--alpha", type=float, default=1e-3)
    ap.add_argument("--results", default=str(C.RUNS / "results.json"))
    ap.add_argument("--seed", type=int, default=3)
    ap.add_argument("--out", default=str(C.RUNS / "episode.json"))
    args = ap.parse_args()

    rng = np.random.default_rng(args.seed)
    twin = Twin(InpFile.read(C.INP))
    lib = Library(args.regime, C.RUNS / "library")
    sig = L.sigma(lib.baseline, lib.channels)

    from draintwin.faults import candidate_conduits
    targets: list[str] = []
    for d in C.DISTRICTS:
        targets += candidate_conduits(twin, d)
    thr = L.detection_threshold(len(lib.channels), lib.baseline.shape[1],
                                args.mode, args.smooth, args.alpha)
    thr_minus = L.detection_threshold(len(lib.channels) - 1, lib.baseline.shape[1],
                                      args.mode, args.smooth, args.alpha)
    matcher, _ = L.build_matcher(lib, targets, args.mode, thr, smooth=args.smooth)
    observable = matcher.observable()

    # reuse the temperature and set size fitted in the evaluation, so the
    # episode is judged with the same calibration as the reported numbers
    q = 0.8
    if Path(args.results).exists():
        res = json.loads(Path(args.results).read_text())
        matcher.kappa = res.get("kappa", matcher.kappa)
        q = res.get("credible_mass_nominal", q)

    target = args.target
    if not target:
        # pick the most observable conduit so the episode has something to show
        order = np.argsort(-matcher.norms)
        target = matcher.targets[int(order[2])]
    truth = F.Fault("blockage", target, args.severity)
    link = twin.links[target]

    episode: dict = {
        "ground_truth": {
            "conduit": target, "severity": args.severity,
            "diameter_m": link.geom1, "length_m": round(link.length, 1),
            "from_node": link.us, "to_node": link.ds,
            "capacity_m3s": round(link.qfull, 3),
            "effective_area_pct": round(100 * (1 - args.severity)),
        },
        "regime": args.regime,
        "window": C.REGIMES[args.regime]["note"],
    }

    # -------------------------------------------------------- 1. observation
    reality = run(args.regime, truth, twin, C.LEVEL_SENSORS,
                  C.SOFT_SENSORS)
    if not reality.ok:
        print("simulation failed:", reality.error)
        return 1
    observed = L.add_noise(reality.vector(C.CHANNELS), lib.channels, rng, scale=sig)
    z = L.descriptor(observed, lib.baseline, sig, args.mode, args.smooth)
    episode["residuals"] = {n: round(float(v), 2) for n, v in zip(lib.channels, z)}

    # --------------------------------------------------------- 2. localisation
    loc = matcher.localise(z, credible_mass=q, restrict=observable)
    episode["localisation"] = {
        "detected": loc.detected, "energy_sigma": round(loc.energy, 1),
        "credible_set": loc.credible_set, "credible_mass": round(loc.credible_mass, 3),
        "truth_in_set": target in loc.credible_set,
        "top": [{"conduit": c.target, "probability": round(c.probability, 3),
                 "similarity": round(c.similarity, 3),
                 "implied_severity_ratio": round(c.magnitude_ratio, 2)}
                for c in loc.candidates[:5]],
    }
    if not loc.detected:
        Path(args.out).write_text(json.dumps(episode, indent=1))
        print(json.dumps(episode, indent=1))
        return 0

    # ---------------------------------------------------------------- 3. gate
    alts = load_alternatives(args.regime, lib.baseline, sig,
                             C.RUNS / "alternatives", args.mode, args.smooth)
    posterior = {c.target: c.probability for c in loc.candidates
                 if c.target in loc.credible_set}

    roads = RoadNetwork.from_osm(C.DATA / "raw" / "osm_roads.json")
    chambers = build_chambers(twin, roads)
    depot = (float(np.mean([c.x for c in chambers.values()])),
             float(np.mean([c.y for c in chambers.values()])))
    planner = AccessPlanner(twin, roads, chambers, depot)
    plans = planner.plans(posterior, severity=args.severity, max_plans=5)
    coverable = bool(plans and plans[0].covered_mass >= 0.8)

    verdict = G.EvidenceGate(alts, threshold_minus_one=thr_minus).evaluate(
        z, loc, coverable=coverable,
        covered_mass=plans[0].covered_mass if plans else 0.0)
    episode["gate"] = verdict.to_dict()

    # -------------------------------------------------------------- 4. access
    naive = planner.nearest_first(posterior)
    episode["access"] = {
        "plans": [p.to_dict() for p in plans],
        "nearest_first_baseline": naive.to_dict() if naive else None,
    }

    # ------------------------------------------------------- 5. safety window
    if plans:
        chosen = plans[0]
        chamber = chosen.chamber
        forecast = run(args.regime, truth, twin, [chamber], [])
        depth = forecast.node_depth.get(chamber)
        if depth is not None:
            sw = S.window(chamber, depth, forecast.times)
            allowed, note = S.gate_plan(chosen.confined_space, sw, chosen.work_min)
            episode["safety"] = sw.to_dict() | {"plan_allowed": allowed, "note2": note}
        # what the same plan looks like if entry were required
        entry_plans = planner.plans(posterior, severity=args.severity,
                                    tools=["manual_rodding"], max_plans=1)
        if entry_plans and depth is not None:
            ep = entry_plans[0]
            sw2 = S.window(ep.chamber, depth, forecast.times)
            allowed2, note2 = S.gate_plan(True, sw2, ep.work_min)
            episode["safety_entry_variant"] = {
                "chamber": ep.chamber, "work_min": ep.work_min,
                "allowed": allowed2, "note": note2}

    # -------------------------------------------------------- 6. verification
    episode["verification"] = {}
    signature = matcher.unit[matcher.targets.index(target)] * matcher.norms[
        matcher.targets.index(target)]
    for window_name in ("verify_wet", "verify_dry"):
        repaired = run(window_name, None, twin, C.LEVEL_SENSORS, C.SOFT_SENSORS)
        still = run(window_name, truth, twin, C.LEVEL_SENSORS, C.SOFT_SENSORS)
        if not (repaired.ok and still.ok):
            continue
        rep = repaired.vector(C.CHANNELS)
        flt = still.vector(C.CHANNELS)
        after = L.add_noise(rep, lib.channels, rng)          # the work succeeded
        v_ok = V.verify(after, rep, flt, sig, signature, lib.channels)
        after_bad = L.add_noise(flt, lib.channels, rng)      # the work did not
        v_bad = V.verify(after_bad, rep, flt, sig, signature, lib.channels)
        episode["verification"][window_name] = {
            "note": C.REGIMES[window_name]["note"],
            "repair_succeeded": v_ok.to_dict(),
            "repair_failed": v_bad.to_dict(),
        }

    Path(args.out).write_text(json.dumps(episode, indent=1, default=str))
    slim = {k: v for k, v in episode.items() if k != "access"}
    slim["access"] = {
        "best": episode["access"]["plans"][0] if episode["access"]["plans"] else None,
        "baseline": episode["access"]["nearest_first_baseline"],
    }
    print(json.dumps(slim, indent=1, default=str)[:6000])
    print(f"\nwritten to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
