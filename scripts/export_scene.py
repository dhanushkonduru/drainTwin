"""Export the twin, the diagnosability map and one episode for the 3D viewer.

Coordinates are shifted to a local origin and kept in metres so the viewer can
draw the surface and the underground network at true relative scale.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from draintwin import config as C
from draintwin import localize as L
from draintwin.access import RoadNetwork, build_chambers, reach_from, TOOLS
from draintwin.diagnosability import build_map
from draintwin.faults import candidate_conduits
from draintwin.inp import InpFile
from draintwin.library import Library
from draintwin.network import Twin


def _real_event_summary() -> dict:
    path = C.RUNS / "real_event.json"
    if not path.exists():
        return {}
    r = json.loads(path.read_text())
    sm = r.get("signature_match", {})
    return {
        "documented_failure": r.get("documented_failure", ""),
        "summary": r.get("summary", {}),
        "comparison": r.get("comparison", []),
        "observed_shift_sigma": sm.get("observed_shift_sigma", {}),
        "observed_energy_sigma": sm.get("observed_energy_sigma"),
        "documented_conduit": sm.get("documented_conduit"),
        "documented_conduit_rank": sm.get("documented_conduit_rank"),
        "candidates_ranked": sm.get("candidates_ranked"),
        "top": sm.get("top", []),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--regime", default="wet")
    ap.add_argument("--mode", default="peak")
    ap.add_argument("--smooth", type=int, default=6)
    ap.add_argument("--alpha", type=float, default=1e-3)
    ap.add_argument("--episode", default=str(C.RUNS / "episode.json"))
    ap.add_argument("--results", default=str(C.RUNS / "results.json"))
    ap.add_argument("--out", default=str(C.RUNS / "scene.json"))
    args = ap.parse_args()

    twin = Twin(InpFile.read(C.INP))
    targets: list[str] = []
    for d in C.DISTRICTS:
        targets += candidate_conduits(twin, d)

    lib = Library(args.regime, C.RUNS / "library")
    thr = L.detection_threshold(len(lib.channels), lib.baseline.shape[1],
                                args.mode, args.smooth, args.alpha)
    matcher, _ = L.build_matcher(lib, targets, args.mode, thr, smooth=args.smooth)
    dmap = build_map(matcher)
    energy = dmap.energy

    episode = {}
    if Path(args.episode).exists():
        episode = json.loads(Path(args.episode).read_text())
    results = {}
    if Path(args.results).exists():
        results = json.loads(Path(args.results).read_text())

    # ------------------------------------------------------- extent and origin
    # The whole network is exported, not only the studied districts, so the
    # viewer can show the city the pipes actually belong to.
    studied = set(targets)
    district_nodes = set()
    for name in targets:
        link = twin.links[name]
        district_nodes.update([link.us, link.ds])

    all_pts = [(n.x, n.y) for n in twin.nodes.values() if not math.isnan(n.x)]
    ox = sum(p[0] for p in all_pts) / len(all_pts)
    oy = sum(p[1] for p in all_pts) / len(all_pts)
    xs = [p[0] for p in all_pts]
    ys = [p[1] for p in all_pts]
    extent = {"width": round(max(xs) - min(xs), 1), "height": round(max(ys) - min(ys), 1)}

    def bbox(names: set[str]) -> dict:
        pts = [(twin.nodes[n].x - ox, twin.nodes[n].y - oy) for n in names
               if n in twin.nodes and not math.isnan(twin.nodes[n].x)]
        if not pts:
            return {}
        bx = [p[0] for p in pts]
        by = [p[1] for p in pts]
        return {"x": round((min(bx) + max(bx)) / 2, 1),
                "y": round((min(by) + max(by)) / 2, 1),
                "w": round(max(max(bx) - min(bx), max(by) - min(by)), 1)}

    posterior = {}
    credible: list[str] = []
    truth = None
    if episode:
        truth = episode.get("ground_truth", {}).get("conduit")
        loc = episode.get("localisation", {})
        credible = loc.get("credible_set", [])
        posterior = {c["conduit"]: c["probability"] for c in loc.get("top", [])}

    plan = None
    if episode.get("access", {}).get("plans"):
        plan = episode["access"]["plans"][0]

    # ------------------------------------------------------------------ nodes
    sensors = set(C.LEVEL_SENSORS)
    out_nodes = []
    for name, node in sorted(twin.nodes.items()):
        if math.isnan(node.x):
            continue
        out_nodes.append({
            "id": name, "x": round(node.x - ox, 2), "y": round(node.y - oy, 2),
            "ground": round(node.ground, 2), "invert": round(node.invert, 2),
            "depth": round(node.max_depth, 2), "kind": node.kind,
            "sensor": name in sensors,
            "studied": name in district_nodes,
        })

    # --------------------------------------------------------------- conduits
    hose_cover: dict[str, float] = {}
    if plan:
        hose_cover = reach_from(twin, plan["chamber"], TOOLS[plan["tool"]])

    out_links = []
    for link in twin.conduits():
        name = link.name
        us, ds = twin.nodes.get(link.us), twin.nodes.get(link.ds)
        if us is None or ds is None or math.isnan(us.x) or math.isnan(ds.x):
            continue
        cell = dmap.cell_of(name) if name in studied else None
        out_links.append({
            "id": name, "us": link.us, "ds": link.ds,
            "d": round(link.geom1, 3), "len": round(link.length, 1),
            "slope": round(link.slope, 5), "qfull": round(link.qfull, 3),
            "shape": link.shape,
            "studied": name in studied,
            "energy": round(energy.get(name, 0.0), 2),
            "cell": cell.cid if cell else -1,
            "cell_size": len(cell.members) if cell else 0,
            "detectable": bool(cell.detectable) if cell else False,
            "p": round(posterior.get(name, 0.0), 4),
            "credible": name in credible,
            "truth": name == truth,
            "in_reach": name in hose_cover,
            "run_m": round(hose_cover[name], 1) if name in hose_cover else None,
        })

    # ------------------------------------------------------------------ roads
    roads = RoadNetwork.from_osm(C.DATA / "raw" / "osm_roads.json")
    pad = 320.0
    x0, x1 = min(xs) - pad, max(xs) + pad
    y0, y1 = min(ys) - pad, max(ys) + pad
    seen: set[tuple[int, int]] = set()
    segments = []
    for a, b, d in roads.g.edges(data=True):
        key = (min(a, b), max(a, b))
        if key in seen:
            continue
        seen.add(key)
        ax, ay = roads.xy[a]
        bx, by = roads.xy[b]
        if not (x0 <= ax <= x1 and y0 <= ay <= y1):
            continue
        segments.append([round(ax - ox, 1), round(ay - oy, 1),
                         round(bx - ox, 1), round(by - oy, 1), d["cls"]])

    route = []
    if plan and plan.get("route_nodes"):
        for rn in plan["route_nodes"]:
            if rn in roads.xy:
                rx, ry = roads.xy[rn]
                route.append([round(rx - ox, 1), round(ry - oy, 1)])

    chambers = build_chambers(twin, roads)
    scene = {
        "case": "Bellinge, Odense (DK)",
        "districts": C.DISTRICTS,
        "origin": [round(ox, 1), round(oy, 1)],
        "extent": extent,
        "views": {
            "all": {"x": 0.0, "y": 0.0,
                    "w": round(max(max(xs) - min(xs), max(ys) - min(ys)), 1)},
            "studied": bbox(district_nodes),
            "event": bbox({n for nm in (credible or [t for t in [truth] if t])
                           if nm in twin.links
                           for n in (twin.links[nm].us, twin.links[nm].ds)}),
            **{d: bbox({n for l in twin.district(d)
                        for n in (l.us, l.ds) if n in twin.nodes})
               for d in C.DISTRICTS},
        },
        "nodes": out_nodes,
        "links": out_links,
        "roads": segments,
        "route": route,
        "episode": {
            "truth": truth,
            "severity": episode.get("ground_truth", {}).get("severity"),
            "gate": episode.get("gate", {}),
            "localisation": episode.get("localisation", {}),
            "residuals": episode.get("residuals", {}),
            "plan": plan,
            "baseline_plan": episode.get("access", {}).get("nearest_first_baseline"),
            "safety": episode.get("safety", {}),
            "safety_entry_variant": episode.get("safety_entry_variant", {}),
            "verification": episode.get("verification", {}),
            "window": episode.get("window", ""),
        },
        "detection_threshold": round(thr, 2),
        "diagnosability": results.get("diagnosability", {}),
        "placement": results.get("placement", {}),
        "real_event": _real_event_summary(),
        "localisation_summary": {k: v for k, v in
                                 results.get("localisation", {}).items() if k != "rows"},
        "gate_summary": {k: v for k, v in results.get("gate", {}).items()
                         if k != "decisions"},
        "risk_coverage": results.get("risk_coverage", []),
        "access_summary": {k: v for k, v in results.get("access", {}).items()
                           if k != "rows"},
        "network_summary": results.get("network", twin.summary()),
        "validation": results.get("validation", {}),
        "chamber_count": len(chambers),
    }
    Path(args.out).write_text(json.dumps(scene, separators=(",", ":")))
    size = Path(args.out).stat().st_size / 1024
    print(f"scene: {len(out_nodes)} nodes, {len(out_links)} conduits, "
          f"{len(segments)} road segments, {size:.0f} kB -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
