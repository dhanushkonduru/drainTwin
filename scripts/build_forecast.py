"""Run the forecast twin over every built-in scenario, then the consequence sweep.

    ./.venv/bin/python scripts/build_forecast.py --workers 9

Each scenario is an ensemble of full-network SWMM runs (runs/forecast/<name>/).
The consequence sweep blocks every candidate pipe in the studied districts, one
at a time, under the central member of the chosen scenario
(runs/forecast/consequence/<name>/). The summaries the console and the
recommender read are written to runs/forecast/<name>/summary.json.

Everything is cached: a scenario whose definition has not changed is not run
again, and a consequence run that exists is skipped.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from draintwin import forecast as FC
from draintwin import vulnerability as VU
from draintwin.network import Twin


def write_summary(name: str, twin: Twin, dry: FC.Ensemble | None) -> dict:
    e = FC.Ensemble.load(FC.FORECAST / name)
    out = FC.summary(e, twin)
    cons = VU.consequences(name, e, twin)
    if cons:
        st = VU.structural_indicators(twin, [c["conduit"] for c in cons], dry, e)
        out["priorities"] = VU.priorities(cons, st, top=40)
        out["priority_weights"] = VU.weights()
        out["consequence_runs"] = len(cons)
        out["blind_but_harmful"] = [c["conduit"] for c in out["priorities"]
                                    if not c["visible_to_sensors"]]
    (FC.FORECAST / name / "summary.json").write_text(json.dumps(out, indent=1))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--scenarios", default=",".join(FC.SCENARIOS))
    ap.add_argument("--consequence", default="heavy",
                    help="scenario(s) to run the blockage sweep under, comma separated, "
                         "or an empty string for none")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    twin = Twin.from_file(FC.C.INP)
    names = [n for n in args.scenarios.split(",") if n]
    if "dry" not in names:
        names = ["dry"] + names
    for name in names:
        t0 = time.time()
        spec = FC.get_scenario(name)
        FC.run_scenario(spec, workers=args.workers, force=args.force)
        print(f"  {name:<20} {spec.members} member(s)  {time.time() - t0:6.0f}s", flush=True)

    for name in [n for n in args.consequence.split(",") if n]:
        conduits = VU.candidates(twin)
        t0 = time.time()
        print(f"  consequence sweep under {name}: {len(conduits)} pipes", flush=True)
        VU.run_consequences(FC.get_scenario(name), conduits, workers=args.workers,
                            force=args.force)
        print(f"  consequence sweep done in {time.time() - t0:.0f}s", flush=True)

    dry = FC.Ensemble.load(FC.FORECAST / "dry")
    for name in names:
        s = write_summary(name, twin, dry)
        c = s["counts"]
        extra = f", {len(s.get('priorities', []))} ranked pipes" if "priorities" in s else ""
        print(f"  {name:<20} flood likely {c['chambers_flood_likely']:>4}  surcharge likely "
              f"{c['chambers_surcharge_likely']:>4}  full pipes {c['conduits_full']:>4}{extra}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
