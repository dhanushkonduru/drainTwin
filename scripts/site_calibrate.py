"""Measure how far the twin is from reality at each instrument, and how steadily.

    ./.venv/bin/python scripts/site_calibrate.py --site data/sites/x.json \\
        --window jul2020_pre --observations data/observations/jul2020

Run over a period the utility believes was healthy. Two numbers come out per
channel and both are written back into the site file.

The bias is the standing disagreement between twin and instrument. It is a
statement about the model, not about the sewer, and it is large: half a metre
at some structures. It is recorded rather than removed so that nobody later
mistakes it for a survey datum.

The spread is what is left once the bias is taken out, and it is the number
that actually matters. Every detection threshold downstream is expressed in
multiples of it. Using an instrument's catalogue accuracy instead, which is the
tempting shortcut, understates it by an order of magnitude and turns every
storm into an alarm.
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

from draintwin import observations as O
from draintwin import sensors as S
from draintwin.library import _apply_regime
from draintwin.network import Twin
from draintwin.runner import Scenario
from draintwin.site import Site


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    ap.add_argument("--window", required=True,
                    help="name of a regime in the site file, believed healthy")
    ap.add_argument("--observations", required=True,
                    help="folder of recorded measurements covering that window")
    ap.add_argument("--min-coverage", type=float, default=0.5)
    ap.add_argument("--dry-run", action="store_true",
                    help="report but do not write back to the site file")
    args = ap.parse_args()

    site = Site.load(args.site)
    if args.window not in site.regimes:
        raise SystemExit(f"{args.window!r} is not one of this site's windows: "
                         f"{sorted(site.regimes)}")
    regime = site.regimes[args.window]
    twin = Twin.from_file(site.model)

    print(f"site   {site.name}")
    print(f"window {args.window}: {regime.get('note', '')}")

    obs = O.read_folder(args.observations, site, twin)
    if not obs:
        raise SystemExit(f"no usable observation files found in {args.observations}")
    print(f"read   {len(obs)} channels from {args.observations}")
    for ser in obs.values():
        if ser.note:
            print(f"  {ser.channel}: {ser.note}")

    sc = Scenario.from_file(site.model)
    _apply_regime(sc.inp, regime)
    with contextlib.redirect_stdout(io.StringIO()):
        run = sc.run(nodes=site.level_sensors, links=site.flow_sensors)
    if not run.ok:
        raise SystemExit(f"simulation failed: {run.error}")

    aligned = O.align(obs, O.window_start(regime), run.times)
    cals: dict[str, S.Calibration] = {}
    for node, observed in aligned.items():
        src = run.link_flow if node in run.link_flow else run.node_depth
        if node not in src:
            continue
        c = S.calibrate(observed, src[node], node, min_coverage=args.min_coverage)
        if c is None:
            continue
        if obs[node].repaired and not c.note:
            c.note = "from gap-filled values"
        cals[node] = c

    print(f"\n{'channel':18s} {'bias m':>8s} {'spread':>8s} {'n':>6s} {'cover':>6s}  note")
    for node, c in sorted(cals.items(), key=lambda kv: -abs(kv[1].offset)):
        spread = f"{c.spread:8.3f}" if np.isfinite(c.spread) else "       -"
        print(f"{node:18s} {c.offset:8.3f} {spread} {c.n:6d} {c.coverage:6.2f}  {c.note}")

    usable = [c for c in cals.values() if np.isfinite(c.spread)]
    if not usable:
        raise SystemExit("\nno channel had enough overlapping data to calibrate")

    if args.dry_run:
        print("\ndry run; the site file was not changed")
        return 0

    touched = S.apply_calibration(site, cals)
    site.save(args.site)
    print(f"\nwrote measured bias and spread for {len(touched)} channels to {args.site}")

    worst = S.worst_biases(site, 3)
    if worst:
        print("\nthe twin is furthest from reality at:")
        for node, bias in worst:
            print(f"  {node:18s} {bias:+.2f} m")
        print("  A large bias is not a fault. It says the model cannot be trusted")
        print("  to predict an absolute level there, only a change in one.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
