"""Simulate the same blockages while recording every node, for sensor placement.

The diagnosability map answers what the current instruments can resolve. This
run answers the question a utility actually asks next, which is where the money
for the tenth sensor should go.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from draintwin import config as C
from draintwin.faults import candidate_conduits
from draintwin.inp import InpFile
from draintwin.library import build
from draintwin.network import Twin


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--regime", default="wet")
    ap.add_argument("--districts", default=",".join(C.DISTRICTS))
    ap.add_argument("--out", default=str(C.RUNS / "placement"))
    args = ap.parse_args()

    twin = Twin(InpFile.read(C.INP))
    districts = args.districts.split(",")

    # every chamber in the studied districts is a candidate instrument site
    nodes = sorted({n for d in districts for link in twin.district(d)
                    for n in (link.us, link.ds)
                    if n in twin.nodes and twin.nodes[n].kind in ("JUNCTION", "STORAGE")})
    channels = [("node", n) for n in nodes] + [("link", l) for l in C.SOFT_SENSORS]
    print(f"{len(nodes)} candidate chambers, {len(channels)} recorded channels")

    targets: list[str] = []
    for d in districts:
        targets += candidate_conduits(twin, d)

    cases = [(args.regime, "none", "", 0.0, channels)]
    cases += [(args.regime, "blockage", t, C.LIBRARY_SEVERITY, channels) for t in targets]
    print(f"{len(cases)} simulations", flush=True)
    t0 = time.time()
    rows = build(cases, Path(args.out), workers=args.workers)
    ok = sum(1 for r in rows if r.get("ok"))
    print(f"done in {(time.time() - t0) / 60:.1f} min: {ok}/{len(rows)} ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
