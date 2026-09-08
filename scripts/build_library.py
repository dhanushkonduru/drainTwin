"""Simulate one blockage per pipe, per weather regime, and store the response.

    ./.venv/bin/python scripts/build_library.py --site data/sites/x.json --workers 8

This is the expensive step and the one everything else reads. Each run puts a
blockage in exactly one pipe and records what the instruments would have seen,
so the result is a catalogue of what each fault looks like from where this city
happens to have sensors. It is specific to a network and a sensor layout, and
has to be rebuilt when either changes.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from draintwin import config as C
from draintwin.faults import candidate_conduits
from draintwin.inp import InpFile
from draintwin.library import build
from draintwin.network import Twin
from draintwin.site import Site


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default="", help="site file; falls back to the case study")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--regimes", default="", help="which windows to build, comma separated")
    ap.add_argument("--districts", default="")
    ap.add_argument("--severity", type=float, default=C.LIBRARY_SEVERITY)
    ap.add_argument("--out", default="")
    ap.add_argument("--limit", type=int, default=0, help="cap conduits per district")
    args = ap.parse_args()

    site = Site.load(args.site) if args.site else None
    if site is not None:
        model, channels = site.model, site.channels
        names = args.regimes.split(",") if args.regimes else sorted(site.regimes)
        windows = {n: site.regimes[n] for n in names}
        districts = args.districts.split(",") if args.districts else (site.districts or [""])
        outdir = Path(args.out or (C.RUNS / f"library_{site.name.lower()}"))
        print(f"site {site.name}: {len(channels)} channels, windows {names}")
    else:
        model, channels = C.INP, C.CHANNELS
        names = (args.regimes or "dry,wet").split(",")
        windows = {n: C.REGIMES[n] for n in names}
        districts = (args.districts or ",".join(C.DISTRICTS)).split(",")
        outdir = Path(args.out or (C.RUNS / "library"))

    twin = Twin(InpFile.read(model))

    targets: list[str] = []
    for d in districts:
        c = candidate_conduits(twin, d)
        if args.limit:
            c = c[: args.limit]
        targets += c
        print(f"district {d or 'whole network'}: {len(c)} candidate conduits")
    if not targets:
        print("no candidate conduits; nothing to build")
        return 1

    base = {"model": str(model), "channels": [list(c) for c in channels]}
    cases: list[dict] = [
        base | {"regime": n, "window": w, "regime_name": n, "kind": "none",
                "severity": 0.0}
        for n, w in windows.items()]
    for n, w in windows.items():
        for t in targets:
            cases.append(base | {"regime": n, "window": w, "regime_name": n,
                                 "kind": "blockage", "target": t,
                                 "severity": args.severity})

    print(f"{len(cases)} simulations over {len(windows)} regimes, "
          f"{args.workers} workers -> {outdir}", flush=True)
    t0 = time.time()
    rows = build(cases, outdir, workers=args.workers)
    ok = sum(1 for r in rows if r.get("ok"))
    print(f"done in {(time.time() - t0) / 60:.1f} min: {ok}/{len(rows)} ok")
    bad = [r for r in rows if not r.get("ok")]
    if bad:
        print("failures:", json.dumps(bad[:5], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
