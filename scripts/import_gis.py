"""Import a sewer network from GIS layers and write a runnable SWMM model.

    ./.venv/bin/python scripts/import_gis.py \\
        --nodes path/to/Manholes.shp --links path/to/Links.shp \\
        --out runs/imported/city.inp

Everything the importer had to assume, match by name or drop is printed and
written next to the model as an import report.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from draintwin import catchments as K
from draintwin import gis
from draintwin import rain as R
from draintwin.geo import CRS_TAG, Frame, tag_inp
from draintwin.inp import InpFile
from draintwin.network import Twin


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--nodes", required=True, help="manhole point layer (.shp or .geojson)")
    ap.add_argument("--links", required=True, help="pipe line layer (.shp or .geojson)")
    ap.add_argument("--out", default="runs/imported/network.inp")
    ap.add_argument("--map", default="", help="JSON file overriding the field matching")
    ap.add_argument("--crs", default="",
                    help="coordinate system of the layers, e.g. EPSG:25832. "
                         "Read from the .prj or the GeoJSON header when omitted")
    ap.add_argument("--join-field", default="",
                    help="node field the pipe layer refers to, if not the node name")
    ap.add_argument("--snap", type=float, default=2.0,
                    help="metres within which a loose pipe end is joined to a manhole")
    ap.add_argument("--roughness", type=float, default=0.013)
    ap.add_argument("--default-depth", type=float, default=2.0,
                    help="chamber depth assumed where no invert level was given")
    ap.add_argument("--dwf", type=float, default=0.0,
                    help="dry weather flow per manhole in m3/s, to make the model runnable")
    ap.add_argument("--node-where", action="append", default=[],
                    help="keep only manholes matching Field=Value or Field!=Value")
    ap.add_argument("--link-where", action="append", default=[],
                    help="keep only pipes matching Field=Value or Field!=Value")
    ap.add_argument("--drop-decommissioned", action="store_true",
                    help="ignore assets with a decommission date recorded")
    ap.add_argument("--keep-fragments", action="store_true",
                    help="keep disconnected pieces instead of the largest network")

    sur = ap.add_argument_group(
        "the surface, which GIS never contains and a twin cannot work without")
    sur.add_argument("--no-surface", action="store_true",
                     help="write pipes only. The model will run but no blockage "
                          "in it will be detectable, because nothing brings rain in")
    sur.add_argument("--connected-area-ha", type=float, default=0.0,
                     help="total area draining into the system, if the utility "
                          "knows it. Solves for the catchment radius")
    sur.add_argument("--catchment-radius", type=float, default=K.DEFAULT_MAX_RADIUS_M,
                     help="how far runoff travels to reach an inlet, in metres")
    sur.add_argument("--impervious", type=float, default=K.DEFAULT_IMPERVIOUS,
                     help="fraction of each catchment that is paved or roofed")
    sur.add_argument("--rain", default="",
                     help="a SWMM rain file from the utility's own gauge. Required "
                          "for operational use; a design storm is not")
    sur.add_argument("--rain-gauge", default="",
                     help="which gauge to keep out of that file")
    sur.add_argument("--storm-mm", type=float, default=18.0,
                     help="depth of the synthetic storm used when --rain is absent")
    sur.add_argument("--storm-hours", type=float, default=2.0)
    args = ap.parse_args()

    overrides = json.loads(Path(args.map).read_text()) if args.map else {}

    nf, nfields, ncrs = gis.read_layer(args.nodes)
    lf, lfields, lcrs = gis.read_layer(args.links)
    print(f"read {len(nf)} manholes ({len(nfields)} fields) and "
          f"{len(lf)} pipes ({len(lfields)} fields)")

    # Establish the grid before anything measures a length in it. Every pipe
    # length, slope and hose reach downstream is a distance, so a layer that
    # arrived in degrees has to be projected first or all of them are wrong.
    pts = [p for f in nf for p in f.geom][:2000]
    frame = Frame.from_hint(args.crs or ncrs, pts)
    print(f"grid: {frame.describe()}")
    if frame.source != frame.working:
        print(f"  reprojecting into {frame.epsg} so distances are in metres")
        gis.reproject(nf, frame)
        gis.reproject(lf, frame)

    prefilter: dict = {}
    nf = gis.apply_filters(nf, nfields, args.node_where,
                           args.drop_decommissioned, prefilter, "manholes")
    lf = gis.apply_filters(lf, lfields, args.link_where,
                           args.drop_decommissioned, prefilter, "pipes")
    for line in prefilter.get("filters", []):
        print("  " + line)

    res = gis.build(nf, nfields, lf, lfields,
                    node_map=overrides.get("nodes"),
                    link_map=overrides.get("links"),
                    snap_m=args.snap,
                    default_roughness=args.roughness,
                    join_field=args.join_field or None)
    res.report.setdefault("filters", []).extend(prefilter.get("filters", []))
    if not args.keep_fragments:
        res = gis.largest_component(res)

    if not res.ok:
        print("nothing usable was imported; check the field matching below")
        print(json.dumps(res.report, indent=1))
        return 1

    out = Path(args.out)
    gis.write_inp(res, out, default_depth=args.default_depth,
                  dwf_per_node=args.dwf, frame=frame)

    twin = Twin(InpFile.read(out))

    # ------------------------------------------------------------- the surface
    if not args.no_surface:
        if args.connected_area_ha > 0:
            radius, crep = K.fit_radius(twin, args.connected_area_ha,
                                        impervious=args.impervious)
            print(f"\nsurface: solved a {radius} m catchment radius to reach the "
                  f"{args.connected_area_ha} ha you gave "
                  f"(got {crep['total_area_ha']} ha)")
        else:
            radius = args.catchment_radius
        cats, crep = K.delineate(twin, max_radius_m=radius, impervious=args.impervious)
        if not cats:
            print(f"\nsurface: could not delineate ({crep.get('reason', 'unknown')})")
        else:
            if args.rain:
                series = R.read_dat(args.rain, args.rain_gauge or None)
                when, mm = R.wettest_window(series, 6)
                rain_name = Path(args.rain).name
                shutil.copy2(args.rain, out.parent / rain_name)
                print(f"\nsurface: {crep['catchments']} catchments, "
                      f"{crep['total_area_ha']} ha, {crep['impervious_pct']}% paved")
                print(f"  rain: measured, {series.total_mm:.0f} mm of record from "
                      f"{series.start:%Y-%m-%d}; wettest 6 h is {mm:.1f} mm at {when}")
            else:
                series = R.design_storm(args.storm_mm,
                                        int(round(args.storm_hours * 60)))
                rain_name = f"{out.stem}_designstorm.dat"
                series.write_dat(out.parent / rain_name)
                print(f"\nsurface: {crep['catchments']} catchments, "
                      f"{crep['total_area_ha']} ha, {crep['impervious_pct']}% paved")
                print(f"  rain: {series.window()['note']}")
                print("  no gauge record was given, so this storm is invented. It is "
                      "enough to\n  ask whether a blockage could ever be seen here, "
                      "and not enough to\n  compare against a real measurement.")

            inp = InpFile.read(out)
            K.install(inp, cats, series, rain_name)
            inp.write(out)
            # rewriting the file drops the header comment, so stamp it again
            text = out.read_text()
            if not text.startswith(CRS_TAG):
                out.write_text(tag_inp(text, frame))
            twin = Twin(InpFile.read(out))
            res.report["surface"] = crep | {
                "rain": series.window()["note"],
                "rain_file": rain_name,
                "rain_is_measured": bool(args.rain),
            }
            for a in crep["assumed"]:
                print(f"  assumed: {a}")
    else:
        print("\nsurface: skipped. Nothing brings rain into this model, so no "
              "blockage in it\n  will produce a signature any meter can see.")

    val = twin.validate()
    res.report["crs"] = frame.describe() | {
        "declared_by_nodes": (ncrs or "")[:120],
        "declared_by_links": (lcrs or "")[:120]}
    res.report["network"] = twin.summary()
    res.report["validation"] = val["counts"] | {"blocking": val["blocking"]}
    report_path = out.with_suffix(".import.json")
    report_path.write_text(json.dumps(res.report, indent=1))

    r = res.report
    print("\nfield matching")
    for side in ("node", "link"):
        m = r[f"{side}_fields_matched"]
        print(f"  {side}s: " + ", ".join(f"{k} <- {v}" for k, v in m.items()))
        if r[f"{side}_fields_missing"]:
            print(f"  {side}s not found: " + ", ".join(r[f"{side}_fields_missing"]))
    print("\nassumptions")
    for a in r["assumptions"]:
        print("  " + a)
    print("\ndropped")
    for k, v in r["dropped"].items():
        if v:
            print(f"  {k}: {v}")
    print("\nresult")
    for k, v in r["counts"].items():
        print(f"  {k}: {v}")
    print(f"\nnetwork: {twin.summary()}")
    print(f"validation: {val['counts']}")
    print(f"\nwrote {out} and {report_path}")
    print(f"model stamped with {frame.epsg}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
