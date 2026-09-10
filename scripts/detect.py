"""Answer one question: is anything blocked, where, how badly, and how to reach it.

    ./.venv/bin/python scripts/detect.py --site data/sites/x.json --regime wet \\
        --observations data/observations/2020-07-26

    ./.venv/bin/python scripts/detect.py --site data/sites/x.json --regime wet \\
        --simulate G71F265_G71F070_l2 --severity 0.68

Two ways in. Real recorded measurements over a window, which is the operational
case. Or a blockage injected into the model, which is how the thing is tested
when no fault happens to be running.

The output is deliberately allowed to be "nothing to report". Most pipes in a
sparsely instrumented network produce no signature the sensors can distinguish
from model error, and saying so is a correct answer rather than a failure.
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
from draintwin import localize as L
from draintwin import observations as O
from draintwin import report as R
from draintwin.access import AccessPlanner, RoadNetwork, build_chambers
from draintwin.faults import candidate_conduits
from draintwin.library import Library, _apply_regime
from draintwin.network import Twin
from draintwin.runner import Scenario
from draintwin.site import Site


def simulate(site: Site, twin: Twin, window: dict, fault: F.Fault | None):
    sc = Scenario.from_file(site.model)
    _apply_regime(sc.inp, window)
    if fault is not None:
        F.apply(sc.inp, twin, fault)
    with contextlib.redirect_stdout(io.StringIO()):
        return sc.run(nodes=site.level_sensors, links=site.flow_sensors)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    ap.add_argument("--regime", required=True, help="which window, and which library")
    ap.add_argument("--library", default="", help="signature library directory")
    ap.add_argument("--observations", default="", help="folder of recorded measurements")
    ap.add_argument("--simulate", default="", help="inject a blockage in this conduit instead")
    ap.add_argument("--severity", type=float, default=0.68)
    ap.add_argument("--mode", default="peak")
    ap.add_argument("--smooth", type=int, default=6)
    ap.add_argument("--alpha", type=float, default=1e-3)
    ap.add_argument("--credible-mass", type=float, default=0.8)
    ap.add_argument("--roads", default="", help="OSM road graph for access planning")
    ap.add_argument("--out", default="", help="write the answer as JSON")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    site = Site.load(args.site)
    if args.regime not in site.regimes:
        raise SystemExit(f"{args.regime!r} is not one of this site's windows: "
                         f"{sorted(site.regimes)}")
    window = site.regimes[args.regime]
    twin = Twin.from_file(site.model)

    libdir = Path(args.library or (C.RUNS / f"library_{site.name.lower()}"))
    lib = Library(args.regime, libdir)
    if lib.baseline is None:
        raise SystemExit(f"no signature library for {args.regime!r} in {libdir}. "
                         f"Build one:\n  ./.venv/bin/python scripts/build_library.py "
                         f"--site {args.site} --regimes {args.regime}")

    # A library is built against one sensor layout. If the site has gained,
    # lost or re-matched an instrument since, the rows no longer line up and
    # every residual would be attributed to the wrong channel.
    if lib.channels != site.channel_names:
        raise SystemExit(
            "this library was built for a different set of channels.\n"
            f"  library: {lib.channels}\n"
            f"  site   : {site.channel_names}\n"
            "Rebuild it:\n  ./.venv/bin/python scripts/build_library.py "
            f"--site {args.site} --regimes {args.regime}")

    # The site's own measured spread, never the case study's.
    sig = L.sigma(lib.baseline, lib.channels, measured=site.sigma)
    thr = L.detection_threshold(len(lib.channels), lib.baseline.shape[1],
                                args.mode, args.smooth, args.alpha)

    targets: list[str] = []
    for d in (site.districts or [""]):
        targets += candidate_conduits(twin, d)
    matcher, _ = L.build_matcher(lib, targets, args.mode, thr, smooth=args.smooth)
    observable = matcher.observable()

    print(f"site      {site.name}")
    print(f"window    {args.regime}: {window.get('note', '')}")
    print(f"channels  {len(lib.channels)}  |  library {int(observable.sum())} of "
          f"{len(matcher.targets)} pipes produce a detectable signature")
    print(f"threshold {thr:.1f} sigma\n")

    # ------------------------------------------------------------ the reading
    truth = None
    if args.simulate:
        if args.simulate not in twin.links:
            raise SystemExit(f"no conduit named {args.simulate}")
        truth = F.Fault("blockage", args.simulate, args.severity)
        run = simulate(site, twin, window, truth)
        if not run.ok:
            raise SystemExit(f"simulation failed: {run.error}")
        rng = np.random.default_rng(args.seed)
        observed = L.add_noise(run.vector(site.channels), lib.channels, rng, scale=sig)
        print(f"injected  {args.simulate} at {args.severity:.0%}, "
              "hidden from everything downstream")
    elif args.observations:
        series = O.read_folder(args.observations, site, twin)
        if not series:
            raise SystemExit(f"no usable observation files in {args.observations}")
        if lib.times is None:
            raise SystemExit("the library has no sample times; rebuild it")
        aligned = O.align(series, O.window_start(window), lib.times)
        rows, missing = [], []
        for name in lib.channels:
            v = aligned.get(name)
            if v is None:
                missing.append(name)
                v = np.full(lib.baseline.shape[1], np.nan)
            rows.append(v[: lib.baseline.shape[1]])
        observed = np.vstack(rows)
        bias = site.bias
        for i, name in enumerate(lib.channels):   # remove the twin's standing offset
            if name in bias:
                observed[i] -= bias[name]
        gaps = ~np.isfinite(observed)
        cov = 1.0 - gaps.mean()
        print(f"observed  {len(series)} channels, {cov:.0%} coverage"
              + (f", missing {', '.join(missing)}" if missing else ""))
        if not bias:
            print("          no calibration on this site, so the twin's standing "
                  "offset is still in\n          the residual. Run "
                  "scripts/site_calibrate.py first.")
        # A gap contributes no evidence rather than a spurious residual, so it is
        # filled with the twin's own value. That biases the detection energy
        # downward, which is the safe direction: a partly blind window under-
        # reports rather than inventing a fault.
        observed = np.where(gaps, lib.baseline, observed)
        if gaps.any():
            print(f"          {gaps.mean():.0%} of samples were missing and count "
                  "as no evidence,\n          so the reported energy is a lower bound")
    else:
        raise SystemExit("give either --observations or --simulate")

    # -------------------------------------------------------- what it means
    z = L.descriptor(observed, lib.baseline, sig, args.mode, args.smooth)
    loc = matcher.localise(z, credible_mass=args.credible_mass, restrict=observable)

    plan, roads = None, None
    roadfile = Path(args.roads) if args.roads else _default_roads(site)
    if loc.detected and roadfile and roadfile.exists():
        roads = RoadNetwork.from_osm(roadfile, frame=site.frame)
        chambers = build_chambers(twin, roads)
        if chambers:
            depot = (float(np.mean([c.x for c in chambers.values()])),
                     float(np.mean([c.y for c in chambers.values()])))
            posterior = {c.target: c.probability for c in loc.candidates
                         if c.target in loc.credible_set}
            plans = AccessPlanner(twin, roads, chambers, depot).plans(
                posterior, severity=args.severity, max_plans=3)
            plan = plans[0] if plans else None
    elif loc.detected:
        print("no road graph, so no access plan. Fetch one:\n"
              f"  ./.venv/bin/python scripts/fetch_roads.py --site {args.site}\n")

    answer = R.build_answer(loc, twin, site.frame, thr, lib.severity,
                            plan=plan, roads=roads)
    if truth is not None:
        answer.to_dict()  # nothing; the check below is printed separately
    _print(answer, truth, loc)

    out = Path(args.out) if args.out else None
    if out:
        payload = answer.to_dict()
        if truth is not None:
            payload["ground_truth"] = {"conduit": truth.target,
                                       "severity": truth.severity,
                                       "in_credible_set": truth.target in loc.credible_set}
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, indent=1))
        print(f"\nwritten to {out}")
    return 0


def _default_roads(site: Site) -> Path | None:
    """The street graph this site recorded, else the case study's."""
    for p in (site.roads,
              C.DATA / "roads" / f"{site.name.lower()}.json",
              C.DATA / "raw" / "osm_roads.json"):
        if p and Path(p).exists():
            return Path(p)
    return None


def _print(answer: R.Answer, truth, loc) -> None:
    print("=" * 72)
    print(answer.headline)
    print("=" * 72)
    if not answer.detected:
        for c in answer.caveats:
            print(f"  {c}")
        return

    if answer.severity:
        s = answer.severity
        print(f"\nseverity  {s['band']}, roughly {s['estimate']:.0%} of the bore, "
              f"{s['flow_area_left_pct']}% of the flow area left")
        print(f"          {s['basis']}")
        print(f"          {s['confidence']}")

    print(f"\nwhere     {len(answer.candidates)} candidate pipe(s)")
    for c in answer.candidates:
        mid = c.get("midpoint") or {}
        pos = f"{mid['lat']:.6f}, {mid['lon']:.6f}" if mid else "no coordinates"
        print(f"  {c['probability']:.0%}  {c['conduit']:26s} {pos}")
        print(f"       between manholes {c['from_manhole']} and {c['to_manhole']}, "
              f"{c.get('length_m')} m of {c.get('diameter_mm')} mm")

    a = answer.access
    if a:
        at = a.get("at") or {}
        print(f"\nreach it  open chamber {a['open_chamber']}"
              + (f" at {at['lat']:.6f}, {at['lon']:.6f}" if at else ""))
        print(f"          {a['tool']}, {a['hose_run_m']} m of hose")
        m = a["minutes"]
        print(f"          {m['travel']:.0f} min travel + {m['setup']:.0f} setup + "
              f"{m['work']:.0f} work = {m['total']:.0f} min")
        print(f"          settles {a['probability_covered']:.0%} of the "
              f"probability in one visit")
        for d in a["difficulties"]:
            print(f"          note: {d}")
        if a.get("route"):
            print(f"          route: {len(a['route'])} points, "
                  f"starts {a['route'][0][1]:.5f}, {a['route'][0][0]:.5f}")
    if answer.caveats:
        print()
        for c in answer.caveats:
            print(f"  {c}")

    if truth is not None:
        hit = truth.target in [c["conduit"] for c in answer.candidates]
        rank = next((i + 1 for i, c in enumerate(loc.candidates)
                     if c.target == truth.target), None)
        print(f"\ncheck     truth {truth.target} "
              f"{'is in' if hit else 'is NOT in'} the reported set"
              + (f", ranked {rank}" if rank else ""))


if __name__ == "__main__":
    raise SystemExit(main())
