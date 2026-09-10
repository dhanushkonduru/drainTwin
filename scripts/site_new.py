"""Turn a city's own files into a site this system can run.

    ./.venv/bin/python scripts/site_new.py --name Odense \\
        --nodes Manholes.shp --links Links.shp \\
        --sensors sensors.csv --out data/sites/odense.json

Takes either a pair of GIS layers or a SWMM model that already exists, plus a
sensor list carrying latitude and longitude. Matches every instrument to the
manhole it stands in, gives each one a provisional datum from the modelled
invert, and writes a site file.

Nothing here asks the operator which coordinate system anything is in, which
manhole an instrument corresponds to, or what a sensor's datum is. Those are
the three things a utility cannot reliably answer and a computer can work out.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from draintwin.geo import Frame, crs_of_inp
from draintwin.network import Twin
from draintwin.site import Site, Sensor, read_sensor_csv
from draintwin import sensors as S

ROOT = Path(__file__).resolve().parent.parent


def build_model(args) -> Path:
    """Run the GIS importer, or accept a model that already exists."""
    if args.model:
        model = Path(args.model)
        if not model.exists():
            raise SystemExit(f"no such model: {model}")
        return model

    out = Path(args.inp_out or (ROOT / "runs" / "imported" / f"{args.name.lower()}.inp"))
    cmd = [sys.executable, str(ROOT / "scripts" / "import_gis.py"),
           "--nodes", args.nodes, "--links", args.links, "--out", str(out)]
    for flag, value in (("--crs", args.crs), ("--join-field", args.join_field),
                        ("--map", args.map)):
        if value:
            cmd += [flag, value]
    if args.dwf:
        cmd += ["--dwf", str(args.dwf)]
    if args.drop_decommissioned:
        cmd += ["--drop-decommissioned"]
    print("building the model from GIS\n")
    if subprocess.call(cmd) != 0:
        raise SystemExit("GIS import failed; nothing was written")
    print()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True, help="what to call this site")
    ap.add_argument("--out", default="", help="site file to write")

    src = ap.add_argument_group("network, from GIS or already a model")
    src.add_argument("--nodes", default="", help="manhole layer (.shp or .geojson)")
    src.add_argument("--links", default="", help="pipe layer (.shp or .geojson)")
    src.add_argument("--model", default="", help="an existing SWMM .inp instead")
    src.add_argument("--inp-out", default="", help="where to write the imported model")
    src.add_argument("--crs", default="", help="grid of the layers, if they do not say")
    src.add_argument("--join-field", default="")
    src.add_argument("--map", default="")
    src.add_argument("--dwf", type=float, default=0.0)
    src.add_argument("--drop-decommissioned", action="store_true")

    obs = ap.add_argument_group("instruments")
    obs.add_argument("--sensors", required=True,
                     help="CSV of instruments with latitude and longitude")
    obs.add_argument("--tolerance", type=float, default=25.0,
                     help="metres beyond which a sensor match is reported as doubtful")

    ap.add_argument("--districts", default="",
                    help="comma separated name prefixes to study; whole network if omitted")
    ap.add_argument("--regimes", default="",
                    help="JSON file of simulation windows to copy in")
    args = ap.parse_args()

    if not args.model and not (args.nodes and args.links):
        raise SystemExit("give either --model, or both --nodes and --links")

    model = build_model(args)

    frame_hint = args.crs or crs_of_inp(model)
    if not frame_hint:
        raise SystemExit(
            f"{model.name} does not say what grid its coordinates are in. "
            "Re-import it with --crs, or pass --crs here.")
    frame = Frame.from_crs(frame_hint)

    twin = Twin.from_file(model)
    print(f"model: {twin.summary()}")
    print(f"grid : {frame.describe()}\n")

    rows = read_sensor_csv(args.sensors)
    site = Site(name=args.name, model=model, frame=frame,
                sensors=[Sensor(**r) for r in rows],
                districts=[d for d in args.districts.split(",") if d],
                regimes=json.loads(Path(args.regimes).read_text()) if args.regimes else {})

    matches = S.match_to_model(site, twin, tolerance_m=args.tolerance)
    seeded = S.seed_datums_from_model(site, twin)

    print(f"{'instrument':16s} {'reads':18s} {'m away':>7s}  note")
    for m in matches:
        print(f"{m.sensor:16s} {m.channel:18s} {m.distance_m:7.1f}  {m.note}")
    for s in site.sensors:
        if not s.matched and s.note:
            print(f"{s.name:16s} {'-':18s} {'-':>7s}  {s.note}")
    print(f"\n{seeded} datums seeded from modelled inverts; they are provisional "
          f"until\nscripts/site_calibrate.py measures them against a quiet period.")

    ok, msg = S.resolvable(site)
    print(f"\nchannels: {msg}")
    problems = site.problems()
    if problems:
        print("\nthings that will limit or invalidate a run:")
        for p in problems:
            print(f"  - {p}")

    out = Path(args.out or (ROOT / "data" / "sites" / f"{args.name.lower()}.json"))
    site.save(out)
    print(f"\nwrote {out}")
    if not ok:
        print("\nthe site is written but cannot localise as it stands.")
        return 1
    print("\nnext:")
    print(f"  ./.venv/bin/python scripts/fetch_roads.py --site {out}")
    print(f"  ./.venv/bin/python scripts/site_calibrate.py --site {out} --window <name>")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
