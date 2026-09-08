"""Evaluate DrainTwin-X on the Bellinge case study.

Reports five things:

1. what fraction of the network the existing sensors can resolve at all,
2. how well a blockage is localised at severities the library never saw,
3. whether the evidence gate refuses when the cause is not a blockage,
4. whether planning access around the whole credible set beats going to the
   chamber nearest the single most likely pipe,
5. where the next instrument should go.

Two choices keep the numbers honest. Channel uncertainty is the measured spread
of twin-minus-observation at each real structure, not an assumed instrument
accuracy. And the synthetic observations are perturbed at that same measured
level, so the detector faces the uncertainty the gate claims to allow for.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from draintwin import config as C
from draintwin import gate as G
from draintwin import localize as L
from draintwin.access import AccessPlanner, RoadNetwork, build_chambers
from draintwin.diagnosability import build_map, greedy_placement, score_channels
from draintwin.faults import candidate_conduits
from draintwin.inp import InpFile
from draintwin.library import Library
from draintwin.network import Twin


CALIBRATION_SEVERITIES = (0.4, 0.9)


def load_alternatives(regime: str, baseline: np.ndarray, sig: np.ndarray,
                      directory: Path, mode: str, smooth: int = 6
                      ) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    for p in sorted(directory.glob(f"{regime}__*.npz")):
        if p.stem.endswith("__none"):
            continue
        _, kind, target, sev = Library.parse_tag(p.stem)
        with np.load(p, allow_pickle=False) as z:
            series = z["series"].astype(float)
        name = f"{'rain' if kind == 'rain_scf' else 'calibration'}:{target}x{sev:g}"
        out[name] = L.descriptor(series, baseline, sig, mode, smooth)
    return out


def calibration_set(matcher: L.SignatureMatcher, sig: np.ndarray,
                    rng: np.random.Generator, n: int = 300
                    ) -> list[tuple[np.ndarray, str]]:
    """Synthetic observations for temperature calibration.

    Built by rescaling library signatures to other severities and adding noise
    at the measured residual spread, so no held-out fault is consumed.
    """
    out = []
    idx = np.where(matcher.observable())[0]
    if idx.size == 0:
        return out
    for _ in range(n):
        i = int(rng.choice(idx))
        scale = float(rng.uniform(0.4, 1.4))
        z = matcher.unit[i] * matcher.norms[i] * scale
        z = z + rng.normal(0.0, 1.0, size=z.shape)     # sigma units already
        out.append((z, matcher.targets[i]))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--regime", default="wet")
    ap.add_argument("--mode", default="peak", choices=["peak", "mean", "rms"])
    ap.add_argument("--alpha", type=float, default=1e-3)
    ap.add_argument("--smooth", type=int, default=6,
                    help="samples in the moving average applied to residuals")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--placement-rounds", type=int, default=3)
    ap.add_argument("--out", default=str(C.RUNS / "results.json"))
    args = ap.parse_args()

    rng = np.random.default_rng(args.seed)
    twin = Twin(InpFile.read(C.INP))
    val = twin.validate()
    results: dict = {
        "case": "Bellinge, Odense (DK); SWMM model v021, no pervious areas",
        "network": twin.summary(),
        "validation": val["counts"] | {"blocking": val["blocking"]},
        "regime": args.regime,
        "descriptor": args.mode,
    }

    targets: list[str] = []
    for d in C.DISTRICTS:
        targets += candidate_conduits(twin, d)
    lengths = {n: twin.links[n].length for n in targets if n in twin.links}

    lib = Library(args.regime, C.RUNS / "library")
    sig = L.sigma(lib.baseline, lib.channels)
    n_steps = lib.baseline.shape[1]
    thr = L.detection_threshold(len(lib.channels), n_steps, args.mode,
                                args.smooth, args.alpha)
    results["channels"] = lib.channels
    results["sigma"] = {n: round(float(s), 3) for n, s in zip(lib.channels, sig)}
    results["detection_threshold"] = round(thr, 2)
    results["smoothing_samples"] = args.smooth
    results["detection_alpha"] = args.alpha

    # ---------------------------------------------------------- 1. diagnosability
    results["diagnosability"] = {}
    matchers: dict[str, L.SignatureMatcher] = {}
    for regime in ("wet", "dry"):
        rl = Library(regime, C.RUNS / "library")
        if rl.baseline is None:
            continue
        m, _ = L.build_matcher(rl, targets, args.mode, thr, smooth=args.smooth)
        matchers[regime] = m
        dmap = build_map(m)
        results["diagnosability"][regime] = dmap.summary(lengths)
        if regime == args.regime:
            det = sorted([c for c in dmap.cells if c.detectable],
                         key=lambda c: -c.mean_energy)
            results["diagnosability"]["resolved_cells"] = [
                {"members": c.members, "energy": round(c.mean_energy, 1)}
                for c in det[:20]]

    matcher = matchers[args.regime]
    observable = matcher.observable()

    # ------------------------------------------------------------ 2. localisation
    def observe(series: np.ndarray) -> np.ndarray:
        noisy = L.add_noise(series, lib.channels, rng, scale=sig)
        return L.descriptor(noisy, lib.baseline, sig, args.mode, args.smooth)

    all_cases = []
    for p in sorted((C.RUNS / "testset").glob(f"{args.regime}__blockage__*.npz")):
        _, _, target, sev = Library.parse_tag(p.stem)
        with np.load(p, allow_pickle=False) as z:
            all_cases.append((target, sev, z["series"].astype(float)))

    # Calibration and test are split by severity, not at random, so the fitted
    # temperature and set size never see a severity they are then judged on.
    calib_sev = set(CALIBRATION_SEVERITIES)
    calib_cases = [c for c in all_cases if c[1] in calib_sev]
    cases = [c for c in all_cases if c[1] not in calib_sev]
    calib = [(observe(s), t) for t, sev, s in calib_cases]
    if len(calib) < 8:
        calib = calibration_set(matcher, sig, rng)
    L.calibrate_kappa(matcher, calib)
    q = L.calibrate_credible_mass(matcher, calib, target=0.8, restrict=observable)
    results["kappa"] = round(matcher.kappa, 2)
    results["credible_mass_nominal"] = round(q, 3)
    results["credible_mass_target"] = 0.8
    results["calibration"] = {
        "severities": sorted(calib_sev), "cases": len(calib_cases),
        "note": "held out from every number reported below"}

    rows = []
    for target, sev, series in cases:
        z = observe(series)
        loc = matcher.localise(z, credible_mass=q, restrict=observable)
        idx = matcher.targets.index(target) if target in matcher.targets else None
        rows.append({
            "truth": target, "severity": sev, "detected": loc.detected,
            "energy": round(loc.energy, 1),
            "library_energy": round(float(matcher.norms[idx]), 1) if idx is not None else None,
            "truth_detectable": bool(idx is not None and matcher.norms[idx] >= thr),
            "top1": loc.top, "top1_correct": loc.top == target,
            "in_credible_set": target in loc.credible_set,
            "credible_size": len(loc.credible_set),
            "truth_probability": round(loc.probability_of(target), 3),
        })

    det_rows = [r for r in rows if r["truth_detectable"]]
    blind_rows = [r for r in rows if not r["truth_detectable"]]
    results["localisation"] = {
        "test_faults": len(rows),
        "severities": sorted({r["severity"] for r in rows}),
        "on_detectable_conduits": {
            "n": len(det_rows),
            "detected": int(sum(r["detected"] for r in det_rows)),
            "top1_accuracy": round(float(np.mean([r["top1_correct"] for r in det_rows])), 3)
            if det_rows else None,
            "credible_set_coverage": round(
                float(np.mean([r["in_credible_set"] for r in det_rows])), 3) if det_rows else None,
            "median_credible_size": float(np.median([r["credible_size"] for r in det_rows]))
            if det_rows else None,
        },
        "on_blind_conduits": {
            "n": len(blind_rows),
            "detected": int(sum(r["detected"] for r in blind_rows)),
            "note": "a fault the sensors cannot see; the correct behaviour is silence",
        },
        "rows": rows,
    }

    # ------------------------------------------------------------------ 3. gate
    alts = load_alternatives(args.regime, lib.baseline, sig,
                             C.RUNS / "alternatives", args.mode, args.smooth)
    thr_minus = L.detection_threshold(len(lib.channels) - 1, n_steps, args.mode,
                                      args.smooth, args.alpha)
    egate = G.EvidenceGate(alts, threshold_minus_one=thr_minus)
    results["threshold_minus_one"] = round(thr_minus, 2)
    results["alternatives"] = sorted(alts)

    decisions = []
    for r, (target, sev, series) in zip(rows, cases):
        z = observe(series)
        loc = matcher.localise(z, credible_mass=q, restrict=observable)
        v = egate.evaluate(z, loc)
        decisions.append({
            "case": "blockage_visible" if r["truth_detectable"] else "blockage_blind",
            "truth": target, "severity": sev, "decision": v.decision,
            "correct_target": loc.top == target, "margin": v.margin,
            "concentration": v.concentration})

    for i, ch in enumerate(lib.channels[:6]):
        corrupted = lib.baseline.copy()
        corrupted[i] += np.linspace(0, 6.0 * sig[i], corrupted.shape[1])
        z = L.descriptor(L.add_noise(corrupted, lib.channels, rng, scale=sig),
                         lib.baseline, sig, args.mode, args.smooth)
        loc = matcher.localise(z, restrict=observable)
        v = egate.evaluate(z, loc)
        decisions.append({"case": "sensor_drift", "truth": ch, "severity": 6.0,
                          "decision": v.decision, "correct_target": False,
                          "margin": v.margin, "concentration": v.concentration})

    for name, s in alts.items():
        noisy = s + rng.normal(0.0, 1.0, size=s.shape)
        loc = matcher.localise(noisy, restrict=observable)
        v = egate.evaluate(noisy, loc)
        decisions.append({"case": name.split(":")[0], "truth": name, "severity": 0.0,
                          "decision": v.decision, "correct_target": False,
                          "margin": v.margin, "concentration": v.concentration})

    for _ in range(40):
        z = L.descriptor(L.add_noise(lib.baseline, lib.channels, rng, scale=sig),
                         lib.baseline, sig, args.mode, args.smooth)
        loc = matcher.localise(z, restrict=observable)
        v = egate.evaluate(z, loc)
        decisions.append({"case": "no_fault", "truth": "", "severity": 0.0,
                          "decision": v.decision, "correct_target": False,
                          "margin": v.margin, "concentration": v.concentration})

    gate_summary: dict = {}
    for case in sorted({d["case"] for d in decisions}):
        sub = [d for d in decisions if d["case"] == case]
        asserted = [d for d in sub if d["decision"] == G.ASSERT]
        gate_summary[case] = {
            "n": len(sub),
            "assert": len(asserted),
            "insufficient": sum(1 for d in sub if d["decision"] == G.INSUFFICIENT),
            "no_fault": sum(1 for d in sub if d["decision"] == G.NO_FAULT),
            "asserted_correct": round(
                float(np.mean([d["correct_target"] for d in asserted])), 3)
            if asserted else None,
        }
    results["gate"] = gate_summary | {"decisions": decisions}

    # risk-coverage over the visible blockages, as the bar is raised
    visible = [(target, sev, series) for r, (target, sev, series)
               in zip(rows, cases) if r["truth_detectable"]]
    curve = []
    if visible:
        zs = [(observe(s), t) for t, sev, s in visible]
        for m_thr in np.linspace(0.0, 0.6, 13):
            g2 = G.EvidenceGate(alts, min_margin=float(m_thr),
                                threshold_minus_one=thr_minus)
            kept = []
            for z, t in zs:
                loc = matcher.localise(z, restrict=observable)
                if g2.evaluate(z, loc).decision == G.ASSERT:
                    kept.append(loc.top == t)
            curve.append({"min_margin": round(float(m_thr), 3),
                          "coverage": round(len(kept) / len(zs), 3),
                          "accuracy": round(float(np.mean(kept)), 3) if kept else None})
    results["risk_coverage"] = curve

    # ------------------------------------------------------------- 4. access
    roads = RoadNetwork.from_osm(C.DATA / "raw" / "osm_roads.json")
    chambers = build_chambers(twin, roads)
    depot = (float(np.mean([c.x for c in chambers.values()])),
             float(np.mean([c.y for c in chambers.values()])))
    planner = AccessPlanner(twin, roads, chambers, depot)
    results["access"] = {"road_nodes": roads.g.number_of_nodes(),
                         "road_edges": roads.g.number_of_edges(),
                         "chambers": len(chambers),
                         "depot_xy": [round(depot[0], 1), round(depot[1], 1)]}

    comp = []
    for r, (target, sev, series) in zip(rows, cases):
        if not r["truth_detectable"]:
            continue
        z = observe(series)
        loc = matcher.localise(z, credible_mass=q, restrict=observable)
        if not loc.detected:
            continue
        posterior = {c.target: c.probability for c in loc.candidates
                     if c.target in loc.credible_set}
        smart = planner.plans(posterior, severity=sev, max_plans=1)
        naive = planner.nearest_first(posterior)
        if not smart or naive is None:
            continue
        s0 = smart[0]
        comp.append({
            "truth": target, "severity": sev, "credible_size": len(loc.credible_set),
            "covered_mass_smart": s0.covered_mass, "minutes_smart": s0.total_min,
            "truth_covered_smart": target in s0.covered,
            "chamber_smart": s0.chamber, "tool_smart": s0.tool,
            "covered_mass_naive": naive.covered_mass, "minutes_naive": naive.total_min,
            "truth_covered_naive": target in naive.covered,
            "chamber_naive": naive.chamber})
    if comp:
        results["access"]["comparison"] = {
            "n": len(comp),
            "covered_mass_smart": round(float(np.mean([c["covered_mass_smart"] for c in comp])), 3),
            "covered_mass_naive": round(float(np.mean([c["covered_mass_naive"] for c in comp])), 3),
            "truth_covered_smart": round(float(np.mean([c["truth_covered_smart"] for c in comp])), 3),
            "truth_covered_naive": round(float(np.mean([c["truth_covered_naive"] for c in comp])), 3),
            "minutes_smart": round(float(np.mean([c["minutes_smart"] for c in comp])), 1),
            "minutes_naive": round(float(np.mean([c["minutes_naive"] for c in comp])), 1),
        }
        results["access"]["rows"] = comp

    # ---------------------------------------------------- 5. sensor placement
    place_dir = C.RUNS / "placement"
    if (place_dir / f"{args.regime}__none.npz").exists():
        plib = Library(args.regime, place_dir)
        psig = np.array([
            C.EMPIRICAL_MODEL_SIGMA.get(n, C.ASSUMED_NEW_SENSOR_SIGMA)
            for n in plib.channels])
        rowsig = []
        kept = []
        for t in targets:
            s = plib.series(f"{args.regime}__blockage__{t}__{C.LIBRARY_SEVERITY:g}")
            if s is None:
                continue
            rowsig.append(L.descriptor(s, plib.baseline, psig, args.mode, args.smooth))
            kept.append(t)
        full = np.vstack(rowsig)
        existing = [i for i, n in enumerate(plib.channels)
                    if n in C.LEVEL_SENSORS or n in C.SOFT_SENSORS]
        # every candidate set is judged against the null for its own size, so a
        # bigger sensor set is not rewarded merely for having more channels
        cur_thr = L.detection_threshold(len(existing), plib.baseline.shape[1],
                                        args.mode, args.smooth, args.alpha)
        base = score_channels(full, existing, cur_thr)
        pool = [i for i in range(len(plib.channels)) if i not in existing]
        steps = greedy_placement(full, existing, pool, cur_thr,
                                 rounds=args.placement_rounds)
        det_len = lambda mask: sum(lengths.get(kept[i], 0.0)
                                   for i in range(len(kept)) if mask[i])
        tot_len = sum(lengths.get(t, 0.0) for t in kept)
        results["placement"] = {
            "candidate_chambers": len(pool),
            "existing_channels_in_study": len(existing),
            "threshold": round(cur_thr, 2),
            "current": {"detectable": base["detectable"],
                        "detectable_pct": round(100 * base["detectable"] / len(kept), 1),
                        "detectable_length_pct": round(100 * det_len(base["detectable_mask"]) / tot_len, 1)
                        if tot_len else 0.0,
                        "ambiguous_pairs": base["ambiguous_pairs"]},
            "steps": [],
        }
        chosen = list(existing)
        for st in steps:
            chosen.append(st["channel_index"])
            sc = score_channels(full, chosen, cur_thr)
            results["placement"]["steps"].append({
                "add_sensor_at": plib.channels[st["channel_index"]],
                "detectable": sc["detectable"],
                "detectable_pct": round(100 * sc["detectable"] / len(kept), 1),
                "detectable_length_pct": round(100 * det_len(sc["detectable_mask"]) / tot_len, 1)
                if tot_len else 0.0,
                "ambiguous_pairs": sc["ambiguous_pairs"],
            })

    Path(args.out).write_text(json.dumps(results, indent=1))
    slim = {k: v for k, v in results.items()
            if k not in ("gate", "localisation", "access", "diagnosability")}
    slim["diagnosability"] = {k: v for k, v in results["diagnosability"].items()
                              if k != "resolved_cells"}
    slim["localisation"] = {k: v for k, v in results["localisation"].items() if k != "rows"}
    slim["gate"] = {k: v for k, v in results["gate"].items() if k != "decisions"}
    slim["access"] = {k: v for k, v in results["access"].items() if k != "rows"}
    print(json.dumps(slim, indent=1, default=str))
    print(f"\nwritten to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
