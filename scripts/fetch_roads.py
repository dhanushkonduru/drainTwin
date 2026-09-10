"""Download the surface road graph around a network from OpenStreetMap.

The access planner needs a real street network, not straight-line distance: a
jetting truck is heavy and wide, some streets are one-way, and setup cost
depends on what class of road the chamber sits in.

The area to ask for is derived from the model itself. This is the one place the
system has to speak in latitude and longitude on the way out, because Overpass
knows nothing about a national grid.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from draintwin import config as C
from draintwin.geo import Frame, crs_of_inp
from draintwin.network import Twin

ROOT = Path(__file__).resolve().parent.parent

OVERPASS = "https://overpass-api.de/api/interpreter"
DRIVABLE = ("motorway|trunk|primary|secondary|tertiary|unclassified|residential"
            "|living_street|service|motorway_link|trunk_link|primary_link"
            "|secondary_link|tertiary_link")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default="", help="site file to take the model and grid from")
    ap.add_argument("--model", default="", help="a SWMM .inp instead of a site")
    ap.add_argument("--crs", default="", help="grid of that model, if it is not stamped")
    ap.add_argument("--out", default="", help="where to write the road graph")
    ap.add_argument("--pad", type=float, default=0.004,
                    help="degrees of margin around the network")
    args = ap.parse_args()

    if args.site:
        from draintwin.site import Site
        site = Site.load(args.site)
        model, frame = site.model, site.frame
        # Road graphs are big and are not site definitions, so they live apart
        # from data/sites; the site file records where its own one went.
        out = Path(args.out or site.roads
                   or (ROOT / "data" / "roads" / f"{site.name.lower()}.json"))
    else:
        model = Path(args.model or C.INP)
        hint = args.crs or crs_of_inp(model) or "EPSG:25832"
        frame = Frame.from_crs(hint)
        out = Path(args.out or (C.DATA / "raw" / "osm_roads.json"))

    twin = Twin.from_file(model)
    pts = [(n.x, n.y) for n in twin.nodes.values() if n.x == n.x]
    if not pts:
        print("the model has no coordinates; nothing to fetch around")
        return 1
    lon0, lat0, lon1, lat1 = frame.bounds_lonlat(pts)
    bbox = (lat0 - args.pad, lon0 - args.pad, lat1 + args.pad, lon1 + args.pad)
    print(f"grid {frame.epsg}")
    print(f"network bbox lat {bbox[0]:.4f}..{bbox[2]:.4f} lon {bbox[1]:.4f}..{bbox[3]:.4f}")

    query = f"""
[out:json][timeout:180];
way["highway"~"^({DRIVABLE})$"]({bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]});
(._;>;);
out body;
"""
    out.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        OVERPASS, data=urllib.parse.urlencode({"data": query}).encode(),
        headers={"User-Agent": "DrainTwin-X/0.1 (urban drainage research)"})
    with urllib.request.urlopen(req, timeout=240) as resp:
        payload = json.load(resp)
    out.write_text(json.dumps(payload))
    ways = [e for e in payload["elements"] if e["type"] == "way"]
    nodes = [e for e in payload["elements"] if e["type"] == "node"]
    print(f"saved {out}: {len(ways)} ways, {len(nodes)} nodes")
    if args.site:
        site.roads = out.resolve()
        site.save(args.site)
        print(f"recorded in {args.site}, so nothing downstream has to guess")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
