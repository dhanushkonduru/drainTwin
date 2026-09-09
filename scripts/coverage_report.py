"""Generate the sensor coverage report for a network.

This is the deliverable that needs nothing from a utility except the network
file they already have. It answers one question: given the instruments you own
today, which parts of your sewer can this or any monitoring system actually
resolve, and where would the next meter buy the most.

Output is a single self-contained HTML file with the plan drawn inline, so it
can be emailed, printed or handed to a procurement meeting.
"""

from __future__ import annotations

import argparse
import html
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from draintwin import config as C
from draintwin import localize as L
from draintwin.diagnosability import build_map, greedy_placement, score_channels
from draintwin.faults import candidate_conduits
from draintwin.inp import InpFile
from draintwin.library import Library
from draintwin.network import Twin

MAP_W, MAP_H = 900, 620
PAD = 26


# ------------------------------------------------------------------ analysis


def placement_analysis(twin: Twin, targets: list[str], regime: str, mode: str,
                       smooth: int, alpha: float, rounds: int):
    """Detectability of each conduit now, and after adding sensors greedily."""
    plib = Library(regime, C.RUNS / "placement")
    if plib.baseline is None:
        return None

    psig = np.array([C.EMPIRICAL_MODEL_SIGMA.get(n, C.ASSUMED_NEW_SENSOR_SIGMA)
                     for n in plib.channels])
    rows, kept = [], []
    for t in targets:
        s = plib.series(f"{regime}__blockage__{t}__{C.LIBRARY_SEVERITY:g}")
        if s is None:
            continue
        rows.append(L.descriptor(s, plib.baseline, psig, mode, smooth))
        kept.append(t)
    full = np.vstack(rows)

    existing = [i for i, n in enumerate(plib.channels)
                if n in C.LEVEL_SENSORS or n in C.SOFT_SENSORS]
    thr = L.detection_threshold(len(existing), plib.baseline.shape[1],
                                mode, smooth, alpha)
    now = score_channels(full, existing, thr)

    pool = [i for i in range(len(plib.channels)) if i not in existing]
    steps = greedy_placement(full, existing, pool, thr, rounds=rounds)
    chosen = list(existing)
    added, masks = [], []
    for st in steps:
        chosen.append(st["channel_index"])
        sc = score_channels(full, chosen, thr)
        added.append(plib.channels[st["channel_index"]])
        masks.append(sc)
    after = masks[-1] if masks else now

    return {
        "conduits": kept,
        "threshold": thr,
        "now_mask": now["detectable_mask"],
        "after_mask": after["detectable_mask"],
        "now": now, "after": after,
        "added": added,
        "steps": [{"at": a, "detectable": m["detectable"],
                   "ambiguous_pairs": m["ambiguous_pairs"]}
                  for a, m in zip(added, masks)],
        "candidates": len(pool),
        "channels": plib.channels,
    }


# --------------------------------------------------------------------- plan


def draw_plan(scene: dict, detect: dict[str, bool] | None, title: str,
              sensors: list[str], new_sensors: list[str],
              frame: set[str] | None = None, pad_m: float = 160.0) -> str:
    """A plan view, coloured by whether a fault there would be visible.

    ``frame`` names the nodes the map is drawn around. The districts are
    kilometres apart, so one map of the whole network would put everything
    worth seeing in two specks at opposite corners.
    """
    nodes = {n["id"]: n for n in scene["nodes"]}
    inframe = [nodes[n] for n in frame if n in nodes] if frame else scene["nodes"]
    if len(inframe) < 2:
        inframe = scene["nodes"]
    xs = [n["x"] for n in inframe]
    ys = [n["y"] for n in inframe]
    x0, x1 = min(xs) - pad_m, max(xs) + pad_m
    y0, y1 = min(ys) - pad_m, max(ys) + pad_m
    sx = (MAP_W - 2 * PAD) / max(x1 - x0, 1)
    sy = (MAP_H - 2 * PAD) / max(y1 - y0, 1)
    k = min(sx, sy)
    ox = PAD + (MAP_W - 2 * PAD - (x1 - x0) * k) / 2
    oy = PAD + (MAP_H - 2 * PAD - (y1 - y0) * k) / 2

    def px(n):
        return (ox + (n["x"] - x0) * k, MAP_H - (oy + (n["y"] - y0) * k))

    def inside(n):
        return x0 <= n["x"] <= x1 and y0 <= n["y"] <= y1

    faint, mid, hot, warn = [], [], [], []
    for l in scene["links"]:
        a, b = nodes.get(l["us"]), nodes.get(l["ds"])
        if not a or not b or not (inside(a) or inside(b)):
            continue
        (ax, ay), (bx, by) = px(a), px(b)
        seg = f"M{ax:.1f} {ay:.1f}L{bx:.1f} {by:.1f}"
        if not l["studied"]:
            faint.append(seg)
        elif detect is None:
            mid.append(seg)
        elif detect.get(l["id"]):
            hot.append(seg)
        else:
            warn.append(seg)

    def path(d, cls, w):
        return (f'<path class="{cls}" d="{"".join(d)}" fill="none" '
                f'stroke-width="{w}" stroke-linecap="round"/>') if d else ""

    marks = []
    for name in sensors:
        n = nodes.get(name)
        if not n or not inside(n):
            continue
        x, y = px(n)
        marks.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.6" class="sen"/>')
    for name in new_sensors:
        n = nodes.get(name)
        if not n or not inside(n):
            continue
        x, y = px(n)
        marks.append(
            f'<rect x="{x - 5:.1f}" y="{y - 5:.1f}" width="10" height="10" class="new"/>'
            f'<text x="{x + 9:.1f}" y="{y + 4:.1f}" class="lbl">{html.escape(name)}</text>')

    scale_m = 500.0 if (x1 - x0) > 1600 else 200.0
    bar = scale_m * k
    return f'''<figure class="mapfig">
<div class="mapbox">
<svg viewBox="0 0 {MAP_W} {MAP_H}" width="{MAP_W}" height="{MAP_H}" role="img"
     aria-label="{html.escape(title)}">
  <rect x="0" y="0" width="{MAP_W}" height="{MAP_H}" class="bg"/>
  {path(faint, "faint", 1.1)}
  {path(warn, "warn", 2.2)}
  {path(mid, "mid", 2.2)}
  {path(hot, "hot", 3.0)}
  {"".join(marks)}
  <line x1="{PAD}" y1="{MAP_H - 14}" x2="{PAD + bar:.1f}" y2="{MAP_H - 14}" class="scale"/>
  <text x="{PAD}" y="{MAP_H - 20}" class="lbl">{scale_m:.0f} m</text>
</svg>
</div>
<figcaption>{html.escape(title)}</figcaption>
</figure>'''


# -------------------------------------------------------------------- page


def build_html(ctx: dict) -> str:
    return f"""<title>{html.escape(ctx['city'])} Coverage Report</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wght@500;600;700&family=IBM+Plex+Mono:wght@400;500;600&family=Source+Serif+4:opsz,wght@8..60,400;8..60,600&display=swap">
<style>
:root {{
  --paper: #F1F4F3; --surface: #FBFCFC; --ink: #0E1618; --ink-2: #3A4A4D;
  --ink-3: #67787B; --rule: #C9D4D3; --rule-soft: #DEE6E5;
  --accent: #0C5460; --hot: #0E7C8C; --warn: #B4551F; --faint: #9FB0AF;
  --good: #2B6A46; --map: #FFFFFF;
}}
@media (prefers-color-scheme: dark) {{
  :root:not([data-theme="light"]) {{
    --paper: #0F1719; --surface: #172023; --ink: #E4EDEC; --ink-2: #AEBEBE;
    --ink-3: #7C8E90; --rule: #28363A; --rule-soft: #1D292D;
    --accent: #4EB2C3; --hot: #5CC7D8; --warn: #E0925C; --faint: #5A7076;
    --good: #6AB98B; --map: #1E2A2E;
  }}
}}
:root[data-theme="dark"] {{
  --paper: #0F1719; --surface: #172023; --ink: #E4EDEC; --ink-2: #AEBEBE;
  --ink-3: #7C8E90; --rule: #28363A; --rule-soft: #1D292D;
  --accent: #4EB2C3; --hot: #5CC7D8; --warn: #E0925C; --faint: #5A7076;
  --good: #6AB98B; --map: #1E2A2E;
}}
* {{ box-sizing: border-box; }}
body {{ background: var(--paper); color: var(--ink);
  font-family: "Source Serif 4", Georgia, serif; font-size: 17px; line-height: 1.6;
  -webkit-font-smoothing: antialiased; }}
.wrap {{ max-width: 1000px; margin: 0 auto; padding: 0 24px 100px; }}
header.mast {{ border-bottom: 2px solid var(--ink); padding: 50px 0 18px; }}
.eyebrow {{ font-family: "IBM Plex Mono", monospace; font-size: 11px;
  letter-spacing: 0.14em; text-transform: uppercase; color: var(--accent); }}
h1 {{ font-family: "Archivo", sans-serif; font-weight: 700;
  font-size: clamp(32px, 5vw, 52px); line-height: 1.05; letter-spacing: -0.025em;
  margin: 12px 0 0; text-wrap: balance; }}
.stand {{ font-size: clamp(17px, 2vw, 20px); color: var(--ink-2); max-width: 40em;
  margin: 14px 0 0; line-height: 1.5; }}
.meta {{ display: flex; flex-wrap: wrap; gap: 6px 26px; margin-top: 20px;
  font-family: "IBM Plex Mono", monospace; font-size: 12px; color: var(--ink-3); }}
.meta b {{ color: var(--ink-2); font-weight: 500; }}
h2 {{ font-family: "Archivo", sans-serif; font-weight: 600;
  font-size: clamp(22px, 2.8vw, 28px); line-height: 1.15; letter-spacing: -0.015em;
  margin: 48px 0 12px; border-top: 1px solid var(--rule); padding-top: 12px;
  text-wrap: balance; }}
p {{ margin: 0 0 14px; max-width: 64ch; }}
ul {{ max-width: 64ch; padding-left: 1.1em; }}
li {{ margin-bottom: 6px; }} li::marker {{ color: var(--ink-3); }}
strong {{ font-weight: 600; }}
.headline {{ display: flex; flex-wrap: wrap; gap: 1px; background: var(--rule-soft);
  border: 1px solid var(--rule-soft); margin: 22px 0 26px; }}
.stat {{ background: var(--paper); padding: 16px 20px; flex: 1 1 200px; }}
.stat .k {{ font-family: "IBM Plex Mono", monospace; font-size: 10.5px;
  letter-spacing: 0.1em; text-transform: uppercase; color: var(--ink-3); }}
.stat .v {{ font-family: "Archivo", sans-serif; font-size: 30px; font-weight: 700;
  letter-spacing: -0.02em; margin-top: 4px; font-variant-numeric: tabular-nums; }}
.stat .s {{ font-size: 13px; color: var(--ink-2); margin-top: 2px; }}
.maps {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
  gap: 20px; margin: 22px 0; }}
.mapfig {{ margin: 0; }}
.mapbox {{ background: var(--surface); border: 1px solid var(--rule-soft);
  overflow-x: auto; }}
.mapbox svg {{ display: block; width: 100%; height: auto; }}
.bg {{ fill: var(--map); }}
.faint {{ stroke: var(--faint); opacity: 0.7; }}
.warn {{ stroke: var(--warn); opacity: 0.85; }}
.mid {{ stroke: var(--ink-3); opacity: 0.6; }}
.hot {{ stroke: var(--hot); }}
.sen {{ fill: var(--accent); }}
.new {{ fill: none; stroke: var(--good); stroke-width: 2; }}
.lbl {{ font-family: "IBM Plex Mono", monospace; font-size: 10px; fill: var(--ink-3); }}
.scale {{ stroke: var(--ink-3); stroke-width: 1.5; }}
figcaption {{ font-family: "IBM Plex Mono", monospace; font-size: 11.5px;
  color: var(--ink-3); margin-top: 8px; line-height: 1.5; }}
.key {{ display: flex; gap: 20px; flex-wrap: wrap; font-family: "IBM Plex Mono", monospace;
  font-size: 11px; color: var(--ink-2); margin: 4px 0 18px; }}
.key i {{ width: 16px; height: 3px; display: inline-block; margin-right: 7px;
  vertical-align: 3px; }}
.tablebox {{ overflow-x: auto; margin: 18px 0 22px; border-top: 1px solid var(--ink);
  border-bottom: 1px solid var(--rule); }}
table {{ border-collapse: collapse; width: 100%; font-family: "IBM Plex Mono", monospace;
  font-size: 12.5px; font-variant-numeric: tabular-nums; }}
th {{ text-align: left; font-size: 10.5px; letter-spacing: 0.1em; text-transform: uppercase;
  color: var(--ink-3); padding: 9px 16px 9px 0; border-bottom: 1px solid var(--rule);
  white-space: nowrap; font-weight: 600; }}
th.n, td.n {{ text-align: right; }}
td {{ padding: 8px 16px 8px 0; border-bottom: 1px solid var(--rule-soft); color: var(--ink-2); }}
td:first-child {{ color: var(--ink); }}
tr:last-child td {{ border-bottom: none; }}
.callout {{ border-left: 3px solid var(--accent); background: var(--surface);
  padding: 15px 19px; margin: 20px 0; max-width: 64ch; }}
.callout p:last-child {{ margin-bottom: 0; }}
.callout .tag {{ font-family: "IBM Plex Mono", monospace; font-size: 10.5px;
  letter-spacing: 0.13em; text-transform: uppercase; color: var(--accent);
  display: block; margin-bottom: 5px; }}
footer {{ margin-top: 56px; border-top: 2px solid var(--ink); padding-top: 14px;
  font-family: "IBM Plex Mono", monospace; font-size: 11.5px; color: var(--ink-3);
  display: flex; justify-content: space-between; flex-wrap: wrap; gap: 10px; }}
@media print {{ body {{ background: #fff; }} h2 {{ break-after: avoid; }}
  .mapfig {{ break-inside: avoid; }} }}
</style>

<div class="wrap">
<header class="mast">
  <div class="eyebrow">Sensor coverage report</div>
  <h1>{html.escape(ctx['city'])}</h1>
  <p class="stand">What your existing instruments can and cannot resolve in the
  sewer, and where the next ones would buy the most.</p>
  <div class="meta">
    <span><b>Network</b> {ctx['conduits']} pipes, {ctx['length_km']} km</span>
    <span><b>Instruments</b> {ctx['n_sensors']} monitored structures</span>
    <span><b>Assessed</b> {ctx['n_studied']} pipes across {ctx['districts']}</span>
    <span><b>Basis</b> {ctx['sims']} hydraulic simulations</span>
  </div>
</header>

<div class="headline">
  <div class="stat"><div class="k">Resolvable today</div>
    <div class="v">{ctx['now_pct']}%</div>
    <div class="s">of assessed pipe length, during a major storm</div></div>
  <div class="stat"><div class="k">Blind in dry weather</div>
    <div class="v">{ctx['dry_pct']}%</div>
    <div class="s">no fault is visible without rain</div></div>
  <div class="stat"><div class="k">With {ctx['n_new']} more sensors</div>
    <div class="v">{ctx['after_pct']}%</div>
    <div class="s">{ctx['now_n']} pipes today, {ctx['after_n']} after</div></div>
</div>

<h2>What the map shows</h2>
<p>Each pipe was simulated with a blockage in it, one at a time, and the response
was compared against how far the model already disagrees with your recorded
observations. A pipe is resolvable when that response is larger than the
disagreement. Anything below it is a blind spot, and no monitoring system,
ours or anyone else's, recovers a fault the instruments never register.</p>

<div class="key">
  <span><i style="background: var(--hot)"></i>resolvable</span>
  <span><i style="background: var(--warn)"></i>blind spot</span>
  <span><i style="background: var(--faint)"></i>outside the assessed districts</span>
  <span><span class="dot" style="display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--accent);margin-right:7px"></span>existing instrument</span>
  <span><span style="display:inline-block;width:9px;height:9px;border:2px solid var(--good);margin-right:7px"></span>recommended</span>
</div>

{ctx['district_maps']}

<h2>Where the next instruments go</h2>
<p>Chosen by how much each one adds to what the whole set can resolve, taken one
at a time from {ctx['candidates']} candidate chambers. A candidate is credited
with the median uncertainty measured at your existing structures, not with its
datasheet accuracy, so a hypothetical sensor is never assumed to behave better
than the ones you already own.</p>
<div class="tablebox">
<table>
<thead><tr><th>Add a level sensor at</th><th class="n">Pipes resolvable</th><th class="n">Ambiguous pairs</th></tr></thead>
<tbody>
<tr><td>today</td><td class="n">{ctx['now_n']}</td><td class="n">{ctx['now_pairs']}</td></tr>
{ctx['steps_rows']}
</tbody>
</table>
</div>

<h2>What stays ambiguous</h2>
<p>Two pipes are indistinguishable when a blockage in either produces the same
pattern at the instruments. Grouping them gives the real resolution of the
system: the answer it can give is a group, not always a single pipe.</p>
<div class="tablebox">
<table>
<thead><tr><th>Group</th><th class="n">Pipes</th><th>Members</th></tr></thead>
<tbody>
{ctx['cell_rows']}
</tbody>
</table>
</div>

<h2>Data quality found in your model</h2>
<p>These were found by structural checks before any simulation was run. None of
them stopped the assessment, but each one is a place where the model and the
ground may disagree.</p>
<div class="tablebox">
<table>
<thead><tr><th>Finding</th><th class="n">Count</th><th>Why it matters</th></tr></thead>
<tbody>
{ctx['validation_rows']}
</tbody>
</table>
</div>

<h2>What this report does not tell you</h2>
<ul>
  <li>It does not say a blockage exists anywhere. It says where one could be seen
  if it did.</li>
  <li>It assumes the model geometry is correct. The findings above are the places
  to check first.</li>
  <li>Uncertainty is measured over the storms available in your records. A longer
  record would tighten it, in either direction.</li>
  <li>It covers the districts listed above. Extending to the rest of the network
  is a matter of running more simulations.</li>
</ul>

<div class="callout">
  <span class="tag">What we would do next</span>
  <p>Give us two years of your sensor history and your maintenance log and we
  will replay it: how many of your recorded blockages this would have flagged,
  how early, and how many crews it would have sent out for nothing. That runs on
  data you already hold and needs no integration.</p>
</div>

<footer>
  <span>DrainTwin-X coverage report &middot; {html.escape(ctx['city'])}</span>
  <span>{ctx['sims']} simulations &middot; detection threshold {ctx['threshold']} sigma</span>
</footer>
</div>
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", default="Bellinge, Odense")
    ap.add_argument("--regime", default="wet")
    ap.add_argument("--mode", default="peak")
    ap.add_argument("--smooth", type=int, default=6)
    ap.add_argument("--alpha", type=float, default=1e-3)
    ap.add_argument("--sensors", type=int, default=3, help="how many to recommend")
    ap.add_argument("--scene", default=str(C.RUNS / "scene.json"))
    ap.add_argument("--results", default=str(C.RUNS / "results.json"))
    ap.add_argument("--out", default=str(C.RUNS / "coverage_report.html"))
    args = ap.parse_args()

    scene = json.loads(Path(args.scene).read_text())
    results = json.loads(Path(args.results).read_text())
    twin = Twin(InpFile.read(C.INP))

    targets: list[str] = []
    for d in C.DISTRICTS:
        targets += candidate_conduits(twin, d)
    lengths = {t: twin.links[t].length for t in targets}

    pa = placement_analysis(twin, targets, args.regime, args.mode,
                            args.smooth, args.alpha, args.sensors)
    if pa is None:
        print("no placement library; run scripts/build_placement.py first")
        return 1

    now_det = {c: bool(m) for c, m in zip(pa["conduits"], pa["now_mask"])}
    after_det = {c: bool(m) for c, m in zip(pa["conduits"], pa["after_mask"])}
    total_len = sum(lengths.get(c, 0.0) for c in pa["conduits"])
    now_len = sum(lengths.get(c, 0.0) for c in pa["conduits"] if now_det[c])
    after_len = sum(lengths.get(c, 0.0) for c in pa["conduits"] if after_det[c])

    diag = results.get("diagnosability", {})
    cells = diag.get("resolved_cells", [])
    cell_rows = "".join(
        f"<tr><td>group {i + 1}</td><td class='n'>{len(c['members'])}</td>"
        f"<td>{html.escape(', '.join(c['members'][:4]))}"
        f"{' and more' if len(c['members']) > 4 else ''}</td></tr>"
        for i, c in enumerate(sorted(cells, key=lambda c: -len(c["members"]))[:8]))

    why = {
        "diameter_decreases_downstream": "usually a reversed data entry, sometimes a real throttle",
        "adverse_slope": "the downstream invert sits above the upstream one",
        "zero_slope": "flat reach; capacity cannot be computed from slope",
        "no_outfall_path": "the node drains nowhere in the model",
        "dangling_link": "a pipe with a missing end node",
        "missing_geometry": "no diameter recorded",
        "zero_length": "a pipe of zero length",
        "duplicate_coordinates": "two chambers at the same point",
        "invert_above_ground": "chamber depth is negative",
    }
    validation_rows = "".join(
        f"<tr><td>{html.escape(k.replace('_', ' '))}</td><td class='n'>{v}</td>"
        f"<td>{html.escape(why.get(k, ''))}</td></tr>"
        for k, v in sorted(results.get("validation", {}).items(), key=lambda kv: -kv[1])
        if k != "blocking" and v)

    steps_rows = "".join(
        f"<tr><td>+ {html.escape(s['at'])}</td><td class='n'>{s['detectable']}</td>"
        f"<td class='n'>{s['ambiguous_pairs']}</td></tr>" for s in pa["steps"])

    sims = (len(list((C.RUNS / "library").glob("*.npz")))
            + len(list((C.RUNS / "placement").glob("*.npz")))
            + len(list((C.RUNS / "testset").glob("*.npz")))
            + len(list((C.RUNS / "alternatives").glob("*.npz"))))

    district_maps = ""
    for d in C.DISTRICTS:
        frame = {n for l in twin.district(d) for n in (l.us, l.ds) if n in twin.nodes}
        district_maps += (
            f"<h2>District {html.escape(d)}</h2>\n<div class=\"maps\">\n"
            + draw_plan(scene, now_det, f"{d} today", C.LEVEL_SENSORS, [], frame)
            + draw_plan(scene, after_det,
                        f"{d} with the recommended sensors",
                        C.LEVEL_SENSORS, pa["added"], frame)
            + "\n</div>\n")

    ctx = {
        "city": args.city,
        "conduits": results["network"]["by_kind"].get("CONDUIT", 0),
        "length_km": results["network"]["total_length_km"],
        "n_sensors": len(C.LEVEL_SENSORS),
        "n_studied": len(pa["conduits"]),
        "districts": " and ".join(C.DISTRICTS),
        "sims": sims,
        "now_pct": round(100 * now_len / total_len, 1) if total_len else 0.0,
        "after_pct": round(100 * after_len / total_len, 1) if total_len else 0.0,
        "dry_pct": round(100 - diag.get("dry", {}).get("detectable_length_pct", 0.0), 1),
        "now_n": pa["now"]["detectable"],
        "after_n": pa["after"]["detectable"],
        "now_pairs": pa["now"]["ambiguous_pairs"],
        "n_new": len(pa["added"]),
        "candidates": pa["candidates"],
        "threshold": round(pa["threshold"], 2),
        "steps_rows": steps_rows,
        "cell_rows": cell_rows,
        "validation_rows": validation_rows,
        "district_maps": district_maps,
    }

    out = Path(args.out)
    out.write_text(build_html(ctx))
    print(f"{out}  {out.stat().st_size / 1024:.0f} kB")
    print(f"resolvable now {ctx['now_pct']}% of length ({ctx['now_n']} pipes), "
          f"after {len(pa['added'])} sensors {ctx['after_pct']}% ({ctx['after_n']} pipes)")
    print("recommended:", ", ".join(pa["added"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
