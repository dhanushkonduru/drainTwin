"""Held-out faults on the conduits the sensors can actually see.

The random test set answers "what happens to an arbitrary blockage", and the
answer is mostly that it is invisible. This set answers the separate question of
how well the system localises when there is something to localise, by putting
faults on every detectable conduit at severities the library never saw.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from draintwin import config as C
from draintwin import localize as L
from draintwin.faults import candidate_conduits
from draintwin.inp import InpFile
from draintwin.library import Library, build
from draintwin.network import Twin

SEVERITIES = [0.4, 0.55, 0.7, 0.9]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--regime", default="wet")
    ap.add_argument("--mode", default="peak")
    ap.add_argument("--smooth", type=int, default=6)
    ap.add_argument("--alpha", type=float, default=1e-3)
    ap.add_argument("--margin", type=float, default=0.6,
                    help="also include conduits at this fraction of the threshold")
    ap.add_argument("--out", default=str(C.RUNS / "testset"))
    args = ap.parse_args()

    twin = Twin(InpFile.read(C.INP))
    targets: list[str] = []
    for d in C.DISTRICTS:
        targets += candidate_conduits(twin, d)

    lib = Library(args.regime, C.RUNS / "library")
    thr = L.detection_threshold(len(lib.channels), lib.baseline.shape[1],
                                args.mode, args.smooth, args.alpha)
    matcher, _ = L.build_matcher(lib, targets, args.mode, thr, smooth=args.smooth)
    keep = [t for t, n in zip(matcher.targets, matcher.norms)
            if n >= thr * args.margin]
    print(f"threshold {thr:.2f}; {sum(matcher.norms >= thr)} conduits above it, "
          f"{len(keep)} above {args.margin:g} of it")

    cases = [(args.regime, "blockage", t, s) for t in keep for s in SEVERITIES]
    print(f"{len(cases)} simulations", flush=True)
    t0 = time.time()
    rows = build(cases, Path(args.out), workers=args.workers)
    ok = sum(1 for r in rows if r.get("ok"))
    print(f"done in {(time.time() - t0) / 60:.1f} min: {ok}/{len(rows)} ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
