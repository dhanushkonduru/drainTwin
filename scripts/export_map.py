"""Write a self-contained map of a site, and of an answer if there is one.

    ./.venv/bin/python scripts/export_map.py --site data/sites/x.json \\
        --answer runs/answer.json --out site/map.html

The existing viewer draws the network in local metres, which is right for
showing depth and relative scale and wrong for showing a crew where to go. This
one is in latitude and longitude on a real basemap, so a chamber on the screen
is a chamber someone can drive to.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from draintwin.network import Twin
from draintwin.site import Site

ROOT = Path(__file__).resolve().parent.parent


def network_geojson(twin: Twin, site: Site) -> dict:
    """Every pipe as a line in degrees, carrying what a popup needs."""
    feats = []
    for link in twin.links.values():
        us, ds = twin.nodes.get(link.us), twin.nodes.get(link.ds)
        if us is None or ds is None or math.isnan(us.x) or math.isnan(ds.x):
            continue
        a = site.frame.to_lonlat(us.x, us.y)
        b = site.frame.to_lonlat(ds.x, ds.y)
        feats.append({
            "type": "Feature",
            "geometry": {"type": "LineString",
                         "coordinates": [[round(a[0], 6), round(a[1], 6)],
                                         [round(b[0], 6), round(b[1], 6)]]},
            "properties": {"name": link.name, "kind": link.kind,
                           "d": round(link.geom1 * 1000) if link.geom1 else None,
                           "len": round(link.length, 1),
                           "us": link.us, "ds": link.ds},
        })
    return {"type": "FeatureCollection", "features": feats}


def sensor_points(twin: Twin, site: Site) -> list[dict]:
    out = []
    for s in site.sensors:
        node = twin.nodes.get(s.node)
        if node is None or math.isnan(node.x):
            if s.lat is None:
                continue
            lon, lat = s.lon, s.lat
        else:
            lon, lat = site.frame.to_lonlat(node.x, node.y)
        out.append({"name": s.name, "channel": s.node, "kind": s.kind,
                    "lat": round(lat, 7), "lon": round(lon, 7),
                    "bias": s.bias, "sigma": s.sigma,
                    "doubtful": s.doubtful, "note": s.note})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    ap.add_argument("--answer", default="", help="a JSON answer from scripts/detect.py")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    site = Site.load(args.site)
    twin = Twin.from_file(site.model)
    answer = json.loads(Path(args.answer).read_text()) if args.answer else None

    pts = [(n.x, n.y) for n in twin.nodes.values() if not math.isnan(n.x)]
    lon0, lat0, lon1, lat1 = site.frame.bounds_lonlat(pts)

    payload = {
        "site": site.name,
        "grid": site.frame.epsg,
        "bounds": [[lat0, lon0], [lat1, lon1]],
        "network": network_geojson(twin, site),
        "sensors": sensor_points(twin, site),
        "answer": answer,
        "summary": site.summary(),
    }

    out = Path(args.out or (ROOT / "site" / f"map_{site.name.lower()}.html"))
    out.parent.mkdir(parents=True, exist_ok=True)
    template = (ROOT / "viewer" / "map_template.html").read_text()
    out.write_text(template.replace("__PAYLOAD__", json.dumps(payload)))

    print(f"site     {site.name} ({site.frame.epsg})")
    print(f"network  {len(payload['network']['features'])} pipes, "
          f"{len(payload['sensors'])} instruments")
    print(f"extent   lat {lat0:.4f}..{lat1:.4f}  lon {lon0:.4f}..{lon1:.4f}")
    if answer:
        print(f"answer   {answer['headline']}")
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
