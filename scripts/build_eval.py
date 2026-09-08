"""Simulate the competing explanations and the held-out fault test set.

Two products:

*alternatives* -- what a wrong rain gauge or a mis-calibrated district looks
like at the sensors. Without these the evidence gate has nothing to weigh a
blockage against, and every residual becomes a blockage.

*test set* -- blockages at severities the library never saw, so localisation is
measured on generalisation rather than on recall.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from draintwin import config as C
from draintwin.faults import candidate_conduits
from draintwin.inp import InpFile
from draintwin.library import build
from draintwin.network import Twin

TEST_SEVERITIES = [0.35, 0.5, 0.65, 0.85, 0.95]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--regimes", default="wet,dry")
    ap.add_argument("--n-test", type=int, default=40)
    ap.add_argument("--seed", type=int, default=11)
    args = ap.parse_args()

    twin = Twin(InpFile.read(C.INP))
    regimes = args.regimes.split(",")
    rng = np.random.default_rng(args.seed)

    alt_cases: list[tuple] = []
    for r in regimes:
        for s in (0.7, 1.3):
            alt_cases.append((r, "rain_scf", "all", s))
        for d in C.DISTRICTS:
            for s in (0.7, 1.3):
                alt_cases.append((r, "roughness", d, s))

    targets: list[str] = []
    for d in C.DISTRICTS:
        targets += candidate_conduits(twin, d)
    picks = rng.choice(len(targets), size=min(args.n_test, len(targets)), replace=False)
    test_cases = [("wet", "blockage", targets[i],
                   float(TEST_SEVERITIES[int(rng.integers(len(TEST_SEVERITIES)))]))
                  for i in picks]

    print(f"{len(alt_cases)} alternative-hypothesis runs, {len(test_cases)} test faults")
    t0 = time.time()
    rows = build(alt_cases, C.RUNS / "alternatives", workers=args.workers)
    rows += build(test_cases, C.RUNS / "testset", workers=args.workers)
    ok = sum(1 for r in rows if r.get("ok"))
    print(f"done in {(time.time() - t0) / 60:.1f} min: {ok}/{len(rows)} ok")
    bad = [r for r in rows if not r.get("ok")]
    if bad:
        print("failures:", json.dumps(bad[:5], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
