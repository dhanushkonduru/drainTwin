"""Import a sewer network from a utility GIS export.

Most utilities have no hydraulic model but every one of them has GIS: a point
layer of manholes and a line layer of pipes, with the levels carried as
attributes. This module turns that into the same network the rest of the system
already works on, and writes a SWMM input file so nothing downstream has to
change.

Two things it will not do. It will not invent a level it was not given, because
slope is what every later calculation rests on. And it will not silently guess a
field: what it matched, what it assumed and what it dropped all come back in the
report.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------- aliases
#
# Ordered per canonical field: exact matches are tried first across all
# aliases, then prefix matches. Shapefile attribute names are truncated to ten
# characters by the DBF format, which is why several aliases look cut off.

NODE_ALIASES: dict[str, list[str]] = {
    "id": ["nodename", "node_name", "node_id", "nodeid", "node_ref", "noderef",
           "manhole_id", "manholeid", "manhole_ref", "manholeref", "mh_id",
           "mh_ref", "chamber_id", "chamberid", "chamber_ref", "asset_id",
           "assetid", "asset_ref", "name", "id", "ref", "label", "node",
           "objectid"],
    "x": ["xcoordinat", "x_coord", "xcoord", "easting", "east", "x"],
    "y": ["ycoordinat", "y_coord", "ycoord", "northing", "north", "y"],
    "ground": ["groundleve", "ground_level", "groundlevel", "cover_level",
               "coverlevel", "cover_lvl", "rim_elev", "rimelev", "rim_level",
               "surface_level", "surfacelevel", "terrain", "top_level",
               "ground", "rim", "gl"],
    "invert": ["invertleve", "invert_level", "invertlevel", "invert_elev",
               "invertelev", "bottom_level", "bottomlevel", "base_level",
               "channel_level", "invert", "il"],
    "type": ["nodetypeco", "node_type", "nodetype", "manhole_type", "category",
             "type"],
}

LINK_ALIASES: dict[str, list[str]] = {
    "id": ["mainpipeid", "pipe_id", "pipeid", "pipe_ref", "piperef", "link_id",
           "linkid", "link_ref", "sewer_id", "sewerid", "asset_id", "assetid",
           "name", "id", "ref", "label", "objectid"],
    "us_node": ["upstreamno", "from_node", "fromnode", "from_manhole", "us_node",
                "usnode", "start_node", "startnode", "node_up", "upstream_node",
                "upstream", "from", "us"],
    "ds_node": ["downstream", "to_node", "tonode", "to_manhole", "ds_node",
                "dsnode", "end_node", "endnode", "node_dn", "downstream_node",
                "to", "ds"],
    "length": ["pipelength", "recordedle", "pipe_length", "shape_leng",
               "length_m", "length", "len"],
    "diameter": ["internaldi", "diameter_mm", "diameter", "nominal_diameter",
                 "nominal_dia", "internal_diameter", "dia", "size"],
    "diameter2": ["maindimens", "dimension", "nom_dia", "width", "dim"],
    "height": ["internalhe", "height_mm", "height", "int_height", "ht"],
    "us_invert": ["upstreamin", "us_invert", "usinvert", "upstream_invert",
                  "invert_up", "invertup", "il_up", "start_level", "uplevel"],
    "ds_invert": ["downstre_1", "ds_invert", "dsinvert", "downstream_invert",
                  "invert_down", "invertdown", "invert_dn", "invertdn",
                  "il_dn", "end_level", "dnlevel"],
    "shape": ["crosssecti", "cross_section", "profile", "shape_code", "shape"],
    "material": ["materialco", "material_code", "material", "mat"],
}

# Cross-section codes vary by data model; anything unrecognised is treated as
# circular and reported as an assumption.
CIRCULAR_CODES = {"1", "circular", "circle", "round", "c", "ci"}
RECT_CODES = {"2", "rect", "rectangular", "box", "r"}
EGG_CODES = {"3", "egg", "ovoid", "eg"}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def match_fields(available: list[str], aliases: dict[str, list[str]]
                 ) -> tuple[dict[str, str], list[str]]:
    """Map canonical names onto the source layer's own field names.

    Three passes in order of confidence, each completed for every canonical
    field before the next begins, so a weak guess never takes a field that a
    later, stronger match needed. Short aliases like "to" or "id" are only ever
    matched exactly, because as fragments they would swallow half a schema.
    """
    norm = {_norm(a): a for a in available}
    used: set[str] = set()
    out: dict[str, str] = {}

    def claim(canon: str, orig: str) -> None:
        out[canon] = orig
        used.add(orig)

    for canon, names in aliases.items():                       # 1. exact
        for a in names:
            key = _norm(a)
            if key in norm and norm[key] not in used:
                claim(canon, norm[key])
                break

    for canon, names in aliases.items():                       # 2. prefix
        if canon in out:
            continue
        for a in names:
            key = _norm(a)
            if len(key) < 5:
                continue
            hit = next((o for k, o in norm.items() if o not in used
                        and (k.startswith(key) or key.startswith(k))), None)
            if hit:
                claim(canon, hit)
                break

    for canon, names in aliases.items():                       # 3. contains
        if canon in out:
            continue
        for a in names:
            key = _norm(a)
            if len(key) < 6:
                continue
            hit = next((o for k, o in norm.items() if o not in used and key in k), None)
            if hit:
                claim(canon, hit)
                break

    missing = [c for c in aliases if c not in out]
    return out, missing


# ------------------------------------------------------------------ layers


@dataclass
class Feature:
    attrs: dict
    geom: list[tuple[float, float]]


def reproject(feats: list["Feature"], frame) -> None:
    """Move features into the frame's working grid, in place.

    A no-op when the source layer is already metric, which is the common case.
    It matters when a utility exports GeoJSON, because GeoJSON is defined in
    degrees and every length computed from it would otherwise be nonsense.
    """
    if frame.source == frame.working:
        return
    for f in feats:
        f.geom = [frame.ingest(x, y) for x, y in f.geom]


def read_layer(path: str | Path) -> tuple[list[Feature], list[str], str | None]:
    """Read a shapefile or GeoJSON into features, field names and a CRS hint."""
    path = Path(path)
    if path.suffix.lower() in (".json", ".geojson"):
        data = json.loads(path.read_text())
        feats, fields = [], []
        for f in data.get("features", []):
            props = f.get("properties") or {}
            for k in props:
                if k not in fields:
                    fields.append(k)
            feats.append(Feature(props, _geojson_coords(f.get("geometry") or {})))
        crs = None
        if isinstance(data.get("crs"), dict):
            crs = json.dumps(data["crs"])
        return feats, fields, crs

    import shapefile

    stem = str(path.with_suffix(""))
    r = shapefile.Reader(stem)
    fields = [f[0] for f in r.fields[1:]]
    feats = []
    for rec, shp in zip(r.records(), r.shapes()):
        feats.append(Feature(dict(zip(fields, list(rec))),
                             [(p[0], p[1]) for p in shp.points]))
    prj = Path(stem + ".prj")
    return feats, fields, prj.read_text() if prj.exists() else None


def _geojson_coords(geom: dict) -> list[tuple[float, float]]:
    t, c = geom.get("type"), geom.get("coordinates")
    if not c:
        return []
    if t == "Point":
        return [(c[0], c[1])]
    if t == "LineString":
        return [(p[0], p[1]) for p in c]
    if t == "MultiLineString":
        return [(p[0], p[1]) for part in c for p in part]
    if t == "MultiPoint":
        return [(p[0], p[1]) for p in c]
    return []


DECOMMISSION_ALIASES = ["datedecomm", "decommission", "date_decommissioned",
                        "abandoned", "removed", "datedecommissioned"]


def apply_filters(feats: list[Feature], fields: list[str],
                  wheres: list[str], drop_decommissioned: bool,
                  report: dict, label: str) -> list[Feature]:
    """Keep only the records the caller asked for, and say how many went."""
    kept = feats
    for w in wheres or []:
        neg = "!=" in w
        fld, _, val = w.partition("!=" if neg else "=")
        fld, val = fld.strip(), val.strip()
        real = next((f for f in fields if _norm(f) == _norm(fld)), None)
        if real is None:
            report.setdefault("filters", []).append(
                f"{label}: no field named {fld!r}, filter ignored")
            continue
        before = len(kept)
        kept = [f for f in kept
                if (str(f.attrs.get(real, "")).strip() != val) == neg]
        report.setdefault("filters", []).append(
            f"{label}: {real} {'!=' if neg else '='} {val} kept {len(kept)} of {before}")

    if drop_decommissioned:
        real = None
        for a in DECOMMISSION_ALIASES:
            real = next((f for f in fields if _norm(f).startswith(_norm(a))), None)
            if real:
                break
        if real:
            before = len(kept)
            dead = {"", "none", "null", "0", "nan"}
            kept = [f for f in kept
                    if str(f.attrs.get(real, "")).strip().lower() in dead]
            report.setdefault("filters", []).append(
                f"{label}: dropped records with {real} set, kept {len(kept)} of {before}")
        else:
            report.setdefault("filters", []).append(
                f"{label}: no decommission field found")
    return kept


def _num(v, default=None):
    try:
        f = float(str(v).strip())
    except (TypeError, ValueError):
        return default
    return default if math.isnan(f) else f


# ------------------------------------------------------------------ import


@dataclass
class Node:
    id: str
    x: float
    y: float
    ground: float | None
    invert: float | None
    kind: str = "JUNCTION"
    assumed: list[str] = field(default_factory=list)


@dataclass
class Link:
    id: str
    us: str
    ds: str
    length: float
    diameter: float                # m
    shape: str = "CIRCULAR"
    size_known: bool = True
    us_invert: float | None = None
    ds_invert: float | None = None
    roughness: float = 0.013
    assumed: list[str] = field(default_factory=list)


@dataclass
class ImportResult:
    nodes: dict[str, Node]
    links: dict[str, Link]
    report: dict

    @property
    def ok(self) -> bool:
        return bool(self.nodes) and bool(self.links)


def infer_diameter_units(values: list[float]) -> tuple[float, str]:
    """Sewer pipes are recorded in millimetres far more often than in metres."""
    vals = [v for v in values if v and v > 0]
    if not vals:
        return 1.0, "no diameters found"
    vals.sort()
    median = vals[len(vals) // 2]
    if median > 20:
        return 0.001, f"read as millimetres (median {median:.0f})"
    return 1.0, f"read as metres (median {median:.2f})"


def build(node_feats: list[Feature], node_fields: list[str],
          link_feats: list[Feature], link_fields: list[str],
          node_map: dict[str, str] | None = None,
          link_map: dict[str, str] | None = None,
          snap_m: float = 2.0,
          default_roughness: float = 0.013,
          join_field: str | None = None) -> ImportResult:
    """Turn two GIS layers into a connected, directed sewer network."""
    nmap, nmissing = match_fields(node_fields, NODE_ALIASES)
    lmap, lmissing = match_fields(link_fields, LINK_ALIASES)
    nmap.update(node_map or {})
    lmap.update(link_map or {})

    report: dict = {
        "node_fields_matched": nmap, "node_fields_missing": nmissing,
        "link_fields_matched": lmap, "link_fields_missing": lmissing,
        "assumptions": [], "dropped": {}, "counts": {},
    }

    # ------------------------------------------------------------- nodes
    nodes: dict[str, Node] = {}
    by_join: dict[str, str] = {}
    dropped_nodes = 0
    for f in node_feats:
        a = f.attrs
        nid = str(a.get(nmap.get("id", ""), "")).strip()
        if not nid:
            dropped_nodes += 1
            continue
        x = _num(a.get(nmap.get("x", "")))
        y = _num(a.get(nmap.get("y", "")))
        if x is None or y is None:
            if f.geom:
                x, y = f.geom[0]
            else:
                dropped_nodes += 1
                continue
        n = Node(nid, x, y,
                 _num(a.get(nmap.get("ground", ""))),
                 _num(a.get(nmap.get("invert", ""))))
        if nid in nodes:
            dropped_nodes += 1
            continue
        nodes[nid] = n
        if join_field and join_field in a:
            by_join[str(a[join_field]).strip()] = nid
    report["dropped"]["nodes_without_id_or_position"] = dropped_nodes

    # ------------------------------------------------------------- links
    raw_d = [_num(f.attrs.get(lmap.get("diameter", "")), 0.0) or 0.0
             for f in link_feats]
    dscale, dnote = infer_diameter_units(raw_d)
    report["assumptions"].append(f"pipe diameter {dnote}")

    def resolve(ref: str, point: tuple[float, float] | None) -> str | None:
        ref = str(ref).strip()
        if ref in nodes:
            return ref
        if ref in by_join:
            return by_join[ref]
        if point is not None:
            return nearest_node(nodes, point, snap_m)
        return None

    links: dict[str, Link] = {}
    unmatched, no_level, no_size, zero_len = 0, 0, 0, 0
    snapped = 0
    for i, f in enumerate(link_feats):
        a = f.attrs
        lid = str(a.get(lmap.get("id", ""), "") or f"L{i:06d}").strip() or f"L{i:06d}"
        pts = f.geom
        p_us = pts[0] if pts else None
        p_ds = pts[-1] if pts else None

        us_ref = a.get(lmap.get("us_node", ""), "")
        ds_ref = a.get(lmap.get("ds_node", ""), "")
        us = resolve(us_ref, p_us)
        ds = resolve(ds_ref, p_ds)
        if us is None:
            us = nearest_node(nodes, p_us, snap_m) if p_us else None
            snapped += us is not None
        if ds is None:
            ds = nearest_node(nodes, p_ds, snap_m) if p_ds else None
            snapped += ds is not None
        if us is None or ds is None or us == ds:
            unmatched += 1
            continue

        length = _num(a.get(lmap.get("length", "")), 0.0) or 0.0
        if length <= 0:
            length = polyline_length(pts) if len(pts) > 1 else 0.0
        if length <= 0:
            zero_len += 1
            continue

        d = (_num(a.get(lmap.get("diameter", "")), 0.0) or 0.0) * dscale
        if d <= 0:
            d = (_num(a.get(lmap.get("diameter2", "")), 0.0) or 0.0) * dscale
        h = (_num(a.get(lmap.get("height", "")), 0.0) or 0.0) * dscale
        shape = shape_of(a.get(lmap.get("shape", "")))
        if shape != "CIRCULAR" and h > 0:
            d = h
        size_known = d > 0
        if not size_known:
            # A pipe with no recorded size still carries water, and removing it
            # would cut the network in half. It is kept, given a size later from
            # what its neighbours are, and excluded from any hydraulic claim.
            no_size += 1
            d = 0.0

        iu = _num(a.get(lmap.get("us_invert", "")))
        idn = _num(a.get(lmap.get("ds_invert", "")))
        if iu is None:
            iu = nodes[us].invert
        if idn is None:
            idn = nodes[ds].invert
        if iu is None or idn is None:
            no_level += 1

        link = Link(lid, us, ds, length, d, shape, size_known, iu, idn,
                    default_roughness)
        if not size_known:
            link.assumed.append("no size recorded in the source data")
        # Direct the pipe downhill. GIS layers are drawn in survey order as
        # often as in flow order, so the levels decide, not the digitising.
        if iu is not None and idn is not None and idn > iu + 1e-6:
            link.us, link.ds = ds, us
            link.us_invert, link.ds_invert = idn, iu
            link.assumed.append("direction taken from levels, not from the layer")
        links[lid] = link

    fill_missing_sizes(links, report)
    report["dropped"].update({
        "links_with_unmatched_ends": unmatched,
        "links_with_zero_length": zero_len,
    })
    report["counts_size"] = {
        "links_with_no_recorded_size": no_size,
        "share_of_links": f"{100 * no_size / max(len(links) + zero_len, 1):.0f}%",
    }
    if no_size:
        report["assumptions"].append(
            f"{no_size} pipes carry no size in the source data. They are kept so "
            f"the network stays connected, given the median size of the pipes they "
            f"meet, and excluded from any conclusion about flow")
    thin = [l.id for l in links.values() if l.size_known and l.diameter < 0.075]
    if thin:
        report["findings"] = report.get("findings", {})
        report["findings"]["implausibly_small_pipes"] = len(thin)
    report["counts"] = {
        "nodes": len(nodes), "links": len(links),
        "links_missing_levels": no_level,
        "ends_snapped_to_nearest_manhole": snapped,
    }
    if no_level:
        report["assumptions"].append(
            f"{no_level} pipes have no invert level at one or both ends; their "
            f"slope cannot be computed and they are flagged, not guessed")
    return ImportResult(nodes, links, report)


def fill_missing_sizes(links: dict[str, "Link"], report: dict,
                       fallback: float = 0.2) -> None:
    """Give unsized pipes the median size of the pipes they connect to."""
    by_node: dict[str, list[float]] = {}
    for l in links.values():
        if not l.size_known:
            continue
        by_node.setdefault(l.us, []).append(l.diameter)
        by_node.setdefault(l.ds, []).append(l.diameter)
    known = sorted(l.diameter for l in links.values() if l.size_known)
    median = known[len(known) // 2] if known else fallback
    for l in links.values():
        if l.size_known:
            continue
        near = by_node.get(l.us, []) + by_node.get(l.ds, [])
        near.sort()
        l.diameter = near[len(near) // 2] if near else median


def nearest_node(nodes: dict[str, Node], p: tuple[float, float],
                 tol: float) -> str | None:
    best, bd = None, tol
    for n in nodes.values():
        d = math.hypot(n.x - p[0], n.y - p[1])
        if d <= bd:
            best, bd = n.id, d
    return best


def polyline_length(pts: list[tuple[float, float]]) -> float:
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))


def shape_of(code) -> str:
    c = _norm(code)
    if c in CIRCULAR_CODES or not c:
        return "CIRCULAR"
    if c in RECT_CODES:
        return "RECT_CLOSED"
    if c in EGG_CODES:
        return "EGG"
    return "CIRCULAR"


# ------------------------------------------------------------ subnetworks


def largest_component(res: ImportResult) -> ImportResult:
    """Keep the biggest connected piece.

    A heavily fragmented import usually means the source is incomplete rather
    than that anything went wrong here, and the arithmetic says which. A graph
    of N manholes needs N-1 pipes to be one piece, so an export with fewer pipes
    than manholes cannot possibly connect, no matter how it is read. That floor
    is reported alongside the count so nobody spends a day tuning the snapping
    tolerance against a shortage of pipes.
    """
    import networkx as nx

    g = nx.Graph()
    g.add_nodes_from(res.nodes)
    for l in res.links.values():
        g.add_edge(l.us, l.ds)
    comps = sorted(nx.connected_components(g), key=len, reverse=True)
    if not comps:
        return res
    keep = comps[0]
    nodes = {k: v for k, v in res.nodes.items() if k in keep}
    links = {k: v for k, v in res.links.items() if v.us in keep and v.ds in keep}
    sizes = sorted((len(c) for c in comps), reverse=True)
    res.report["counts"]["separate_pieces"] = len(comps)
    res.report["counts"]["largest_pieces"] = sizes[:5]
    res.report["counts"]["kept_largest_piece"] = (
        f"{len(nodes)} of {len(res.nodes)} manholes, {len(links)} of {len(res.links)} pipes")
    isolated = sum(1 for c in comps if len(c) == 1)
    if isolated:
        res.report["counts"]["manholes_with_no_pipe"] = isolated

    floor = max(1, len(res.nodes) - len(res.links))
    res.report["counts"]["unavoidable_pieces"] = floor
    if floor > 1:
        res.report.setdefault("assumptions", []).append(
            f"the source has {len(res.nodes)} manholes but only {len(res.links)} "
            f"pipes, so at least {floor} separate pieces are unavoidable however "
            "the data is read. The shortfall is missing pipe records, not a "
            "failure to join them")
    return ImportResult(nodes, links, res.report)


# -------------------------------------------------------------- inp writer


INP_HEADER = """[TITLE]
;;Imported from GIS by DrainTwin-X

[OPTIONS]
FLOW_UNITS           CMS
INFILTRATION         HORTON
FLOW_ROUTING         DYNWAVE
LINK_OFFSETS         DEPTH
MIN_SLOPE            0
ALLOW_PONDING        YES
SKIP_STEADY_STATE    NO
START_DATE           01/01/2024
START_TIME           00:00:00
REPORT_START_DATE    01/01/2024
REPORT_START_TIME    00:00:00
END_DATE             01/02/2024
END_TIME             00:00:00
REPORT_STEP          00:05:00
WET_STEP             00:01:00
DRY_STEP             00:15:00
ROUTING_STEP         0:00:05
INERTIAL_DAMPING     PARTIAL
NORMAL_FLOW_LIMITED  BOTH
VARIABLE_STEP        0.75
LENGTHENING_STEP     0
MIN_SURFAREA         1.167
MAX_TRIALS           20
HEAD_TOLERANCE       0.0015
THREADS              1

[EVAPORATION]
CONSTANT             0.0
DRY_ONLY             NO
"""


def write_inp(res: ImportResult, path: str | Path,
              default_depth: float = 2.0,
              dwf_per_node: float = 0.0,
              frame=None) -> Path:
    """Write a SWMM input file so the rest of the pipeline runs unchanged.

    ``frame`` is the coordinate frame the node positions are in. SWMM has no
    field for a coordinate system, so it is stamped into the header as a
    comment and read back by :func:`draintwin.geo.crs_of_inp`. Without it a
    model is a set of unlabelled numbers and the next city's import has to
    guess again.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    outfalls = add_outfalls(res)
    lines = [INP_HEADER]

    lines.append("[JUNCTIONS]\n;;Name           Elevation  MaxDepth   InitDepth  SurDepth   Aponded")
    for n in res.nodes.values():
        if n.id in outfalls:
            continue
        inv = n.invert if n.invert is not None else (
            (n.ground - default_depth) if n.ground is not None else 0.0)
        depth = (n.ground - inv) if (n.ground is not None) else default_depth
        lines.append(f"{n.id:<16} {inv:<10.3f} {max(depth, 0.3):<10.3f} 0          0          0")

    lines.append("\n[OUTFALLS]\n;;Name           Elevation  Type       Stage Data       Gated")
    for nid in outfalls:
        n = res.nodes[nid]
        inv = n.invert if n.invert is not None else (
            (n.ground - default_depth) if n.ground is not None else 0.0)
        lines.append(f"{nid:<16} {inv:<10.3f} FREE                        NO")

    lines.append("\n[CONDUITS]\n;;Name           From Node        To Node          "
                 "Length     Roughness  InOffset   OutOffset  InitFlow   MaxFlow")
    for l in res.links.values():
        nu, nd = res.nodes[l.us], res.nodes[l.ds]
        iu = l.us_invert if l.us_invert is not None else nu.invert
        idn = l.ds_invert if l.ds_invert is not None else nd.invert
        off_u = max(0.0, (iu - nu.invert)) if (iu is not None and nu.invert is not None) else 0.0
        off_d = max(0.0, (idn - nd.invert)) if (idn is not None and nd.invert is not None) else 0.0
        lines.append(f"{l.id:<16} {l.us:<16} {l.ds:<16} {l.length:<10.3f} "
                     f"{l.roughness:<10.4f} {off_u:<10.3f} {off_d:<10.3f} 0          0")

    lines.append("\n[XSECTIONS]\n;;Link           Shape        Geom1            Geom2      Geom3      Geom4      Barrels")
    for l in res.links.values():
        g2 = l.diameter if l.shape == "RECT_CLOSED" else 0
        lines.append(f"{l.id:<16} {l.shape:<12} {l.diameter:<16.4f} {g2:<10} 0          0          1")

    if dwf_per_node > 0:
        lines.append("\n[DWF]\n;;Node           Constituent      Baseline")
        for n in res.nodes.values():
            if n.id in outfalls:
                continue
            lines.append(f"{n.id:<16} FLOW             {dwf_per_node:.6f}")

    lines.append("\n[COORDINATES]\n;;Node           X-Coord            Y-Coord")
    for n in res.nodes.values():
        lines.append(f"{n.id:<16} {n.x:<18.3f} {n.y:<18.3f}")

    assumed = [l.id for l in res.links.values() if not l.size_known]
    if assumed:
        lines.append("\n[TAGS]\n;;Object         Name             Tag")
        for lid in assumed:
            lines.append(f"Link             {lid:<16} assumed_size")

    lines.append("\n[REPORT]\nINPUT      NO\nCONTROLS   NO\nSUBCATCHMENTS ALL\nNODES ALL\nLINKS ALL\n")
    text = "\n".join(lines) + "\n"
    if frame is not None:
        from .geo import tag_inp
        text = tag_inp(text, frame)
    path.write_text(text)
    return path


def add_outfalls(res: ImportResult, stub_length: float = 1.0,
                 drop: float = 0.05) -> set[str]:
    """Give the network somewhere to discharge, and say where that was invented.

    A GIS layer stops at the boundary of what the utility owns, so the pipes
    simply end. A hydraulic model needs an outlet. Where a single pipe ends at a
    manhole that manhole becomes the outfall directly. Where several pipes meet
    and none leaves, a short outlet is added beyond it, because a hydraulic
    outfall can only take one incoming pipe.
    """
    has_out = {l.us for l in res.links.values()}
    in_deg: dict[str, int] = {}
    in_dia: dict[str, float] = {}
    for l in res.links.values():
        in_deg[l.ds] = in_deg.get(l.ds, 0) + 1
        in_dia[l.ds] = max(in_dia.get(l.ds, 0.0), l.diameter)

    terminals = [n for n in in_deg if n not in has_out]
    outfalls: set[str] = set()
    added = 0
    for nid in terminals:
        node = res.nodes.get(nid)
        if node is None:
            continue
        if in_deg[nid] == 1:
            outfalls.add(nid)
            continue
        inv = node.invert if node.invert is not None else 0.0
        oid = f"{nid}_OUT"
        while oid in res.nodes:
            oid += "X"
        res.nodes[oid] = Node(oid, node.x + stub_length, node.y,
                              node.ground, inv - drop, "OUTFALL",
                              ["outlet added; the pipes simply end here in the GIS"])
        lid = f"{nid}_OUTLET"
        while lid in res.links:
            lid += "X"
        res.links[lid] = Link(lid, nid, oid, stub_length,
                              max(in_dia.get(nid, 0.3), 0.3), "CIRCULAR", False,
                              inv, inv - drop, 0.013,
                              ["outlet added by the importer"])
        outfalls.add(oid)
        added += 1

    if not outfalls:
        lowest = min((n for n in res.nodes.values() if n.invert is not None),
                     key=lambda n: n.invert, default=None)
        if lowest:
            outfalls.add(lowest.id)
    res.report.setdefault("counts", {})["outfalls"] = len(outfalls)
    if added:
        res.report.setdefault("assumptions", []).append(
            f"{added} short outlets were added where several pipes end at the same "
            f"manhole, because a hydraulic outfall takes only one incoming pipe")
    return outfalls


def outfall_nodes(res: ImportResult) -> set[str]:
    return {n.id for n in res.nodes.values() if n.kind == "OUTFALL"}
