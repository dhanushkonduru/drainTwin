"""Inventing the surface a GIS export does not contain.

A utility's asset database holds pipes and manholes. A hydraulic model needs
the ground above them as well: how much area drains to each manhole, how much
of it is paved, and how fast water crosses it. Without that a model has nothing
to route but dry-weather sewage, the pipes never fill, and a blockage moves no
water level anywhere a meter can see it. That is not a small loss. Measured on
a network imported from GIS alone, the strongest blockage signature in sixty
pipes was 0.2 against a detection threshold of 3.8: literally nothing was
findable.

So the surface is delineated from the only evidence available, which is where
the manholes are. Each manhole is assumed to drain the ground closer to it than
to any other manhole, bounded by how far runoff plausibly travels before it
finds an inlet. That is a Voronoi tessellation with a radius cap, and it is
what drainage engineers do by hand when they have no better survey.

It is an assumption, not a measurement, and every number it produces is
reported as assumed. A catchment map that came from a real survey is better and
should be used instead when one exists.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .network import Twin

# How far overland flow plausibly travels to reach an inlet in a built-up area.
# Beyond this the ground drains somewhere else, or to no sewer at all, so the
# Voronoi cell is cut off rather than run out to the edge of the tessellation.
#
# The value is not a guess. Bellinge publishes both an asset database and a
# surveyed catchment map, so the radius can be swept against a known answer:
#
#     radius   25 m    30 m    35 m    40 m    55 m
#     total   0.66x   0.84x   1.01x   1.14x   1.45x   of the surveyed 270.5 ha
#
# One town is one town. Where a utility knows its own connected area, pin it
# with :func:`fit_radius` instead of trusting this.
DEFAULT_MAX_RADIUS_M = 35.0

# SWMM's width is area divided by the length of overland flow. A square
# catchment would give exactly the square root of its area; real ones are
# longer than they are wide because they follow streets. In the surveyed
# Bellinge catchments the ratio of width to root-area is 1.48.
DEFAULT_WIDTH_FACTOR = 1.5

# Fraction of a catchment that is roof, road or pavement. The surveyed Bellinge
# catchments sit at a median of 35%. It is the single most sensitive number in
# the whole delineation, which is why it is a flag and not a constant.
DEFAULT_IMPERVIOUS = 0.35

# Manning's n, depression storage in mm and Horton infiltration, all standard
# textbook values for urban surfaces. Nothing here is calibrated.
N_IMPERV, N_PERV = 0.012, 0.10
S_IMPERV_MM, S_PERV_MM = 1.5, 4.0
HORTON = (75.0, 3.0, 3.0, 7.0, 0.0)     # max, min mm/h, decay 1/h, dry days, max inf


@dataclass
class Catchment:
    """One manhole's share of the ground above it."""

    node: str
    area_ha: float
    width_m: float
    slope_pct: float
    impervious_pct: float
    polygon: list[tuple[float, float]] = field(default_factory=list)
    clipped_by_radius: bool = False


# ------------------------------------------------------------- geometry


def _clip_halfplane(poly: list[tuple[float, float]], a: float, b: float, c: float
                    ) -> list[tuple[float, float]]:
    """Keep the part of a convex polygon where ``a*x + b*y <= c``.

    Sutherland-Hodgman. Valid here because every clip region used is a
    half-plane, and a convex polygon clipped by a half-plane stays convex.
    """
    if not poly:
        return poly
    out: list[tuple[float, float]] = []
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        d1 = a * x1 + b * y1 - c
        d2 = a * x2 + b * y2 - c
        if d1 <= 0:
            out.append((x1, y1))
        if (d1 <= 0) != (d2 <= 0):
            t = d1 / (d1 - d2)
            out.append((x1 + t * (x2 - x1), y1 + t * (y2 - y1)))
    return out


def _area(poly: list[tuple[float, float]]) -> float:
    """Shoelace area in square metres."""
    if len(poly) < 3:
        return 0.0
    s = 0.0
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def _cell(px: float, py: float, neighbours: np.ndarray, radius: float
          ) -> tuple[list[tuple[float, float]], bool]:
    """The Voronoi cell of one point, capped at ``radius``.

    Built as the intersection of half-planes rather than from a global
    tessellation, because that makes the radius cap and the unbounded outer
    cells the same operation instead of two special cases.
    """
    r = radius
    poly = [(px - r, py - r), (px + r, py - r), (px + r, py + r), (px - r, py + r)]
    for qx, qy in neighbours:
        dx, dy = qx - px, qy - py
        if dx == 0.0 and dy == 0.0:
            continue
        # perpendicular bisector: keep the side nearer to (px, py)
        mx, my = (px + qx) / 2.0, (py + qy) / 2.0
        poly = _clip_halfplane(poly, dx, dy, dx * mx + dy * my)
        if not poly:
            break

    # A cell counts as radius-bound if any of its corners still sits on the
    # bounding square, meaning the cap decided that edge rather than a
    # neighbouring manhole. Comparing areas instead would only catch cells the
    # cap decided entirely, and every edge-of-town cell is a partial case.
    eps = 1e-6 * max(r, 1.0)
    capped = any(abs(abs(x - px) - r) < eps or abs(abs(y - py) - r) < eps
                 for x, y in poly)
    return poly, capped


# ----------------------------------------------------------- delineation


def delineate(twin: Twin, max_radius_m: float = DEFAULT_MAX_RADIUS_M,
              impervious: float = DEFAULT_IMPERVIOUS,
              width_factor: float = DEFAULT_WIDTH_FACTOR,
              neighbours: int = 16,
              min_area_m2: float = 20.0) -> tuple[list[Catchment], dict]:
    """Give every manhole the ground that drains to it.

    Outfalls are skipped: they are the end of the system, not a place rain
    enters it. Storage structures are skipped for the same reason.
    """
    from scipy.spatial import cKDTree

    nodes = [n for n in twin.nodes.values()
             if n.kind == "JUNCTION" and not math.isnan(n.x)]
    if len(nodes) < 4:
        return [], {"reason": "too few placed junctions to tessellate"}

    xy = np.array([(n.x, n.y) for n in nodes])
    tree = cKDTree(xy)
    k = min(neighbours + 1, len(nodes))
    _, idx = tree.query(xy, k=k)

    out: list[Catchment] = []
    capped = 0                      # plain int: this report is written as JSON
    for i, n in enumerate(nodes):
        near = xy[[j for j in idx[i] if j != i]]
        poly, hit_cap = _cell(n.x, n.y, near, max_radius_m)
        area_m2 = _area(poly)
        if area_m2 < min_area_m2:
            continue
        capped += int(hit_cap)

        width = width_factor * math.sqrt(area_m2)
        slope = _slope_at(twin, n, nodes, xy, tree)
        out.append(Catchment(
            node=n.name,
            area_ha=round(float(area_m2) / 10000.0, 4),
            width_m=round(float(width), 1),
            slope_pct=round(float(slope), 3),
            impervious_pct=round(float(100 * impervious), 1),
            polygon=[(round(x, 2), round(y, 2)) for x, y in poly],
            clipped_by_radius=hit_cap,
        ))

    total = sum(c.area_ha for c in out)
    report = {
        "catchments": len(out),
        "total_area_ha": round(float(total), 1),
        "mean_area_ha": round(float(total) / len(out), 4) if out else 0.0,
        "capped_at_radius": int(capped),
        "max_radius_m": max_radius_m,
        "impervious_pct": round(100 * impervious, 1),
        "width_factor": width_factor,
        "assumed": [
            f"every manhole drains the ground nearer to it than to any other, "
            f"out to {max_radius_m:.0f} m",
            f"{100 * impervious:.0f}% of every catchment is paved or roofed",
            f"overland flow width is {width_factor:.2f} times the square root of "
            f"the area",
            "surface roughness, depression storage and infiltration are textbook "
            "urban values, not calibrated",
        ],
    }
    return out, report


def _slope_at(twin: Twin, node, nodes, xy, tree, look: int = 6) -> float:
    """Ground slope near a manhole, in percent, from its neighbours' cover levels.

    Falls back to the slope of the pipes leaving it, and then to a flat-ish
    default, because a surface slope of zero makes SWMM's overland routing
    behave badly and an invented number is better than a broken one.
    """
    _, idx = tree.query((node.x, node.y), k=min(look + 1, len(nodes)))
    z0, best = node.ground, []
    for j in np.atleast_1d(idx):
        m = nodes[int(j)]
        if m.name == node.name:
            continue
        d = math.hypot(m.x - node.x, m.y - node.y)
        if d > 1.0:
            best.append(abs(m.ground - z0) / d)
    if best:
        s = 100.0 * float(np.median(best))
        if 0.1 <= s <= 25.0:
            return s
    pipes = [l.slope for l in twin.links.values()
             if l.is_conduit and l.us == node.name and l.slope > 0]
    if pipes:
        return max(0.1, min(25.0, 100.0 * float(np.median(pipes))))
    return 1.0


# ------------------------------------------------------- writing to SWMM


def sections(catchments: list[Catchment], gauge: str = "rg1",
             outlet_is_node: bool = True) -> dict[str, list[str]]:
    """The SWMM sections that make a network respond to rain."""
    subs = [";;Name           RainGage         Outlet           Area     "
            "%Imperv  Width    %Slope   CurbLen"]
    subareas = [";;Subcatchment   N-Imperv   N-Perv     S-Imperv   S-Perv     "
                "PctZero    RouteTo"]
    infil = [";;Subcatchment   MaxRate    MinRate    Decay      DryTime    MaxInfil"]
    polys = [";;Subcatchment   X-Coord            Y-Coord"]

    for c in catchments:
        name = f"S_{c.node}"
        subs.append(f"{name:<16} {gauge:<16} {c.node:<16} {c.area_ha:<8.4f} "
                    f"{c.impervious_pct:<8.1f} {c.width_m:<8.1f} {c.slope_pct:<8.3f} 0")
        subareas.append(f"{name:<16} {N_IMPERV:<10} {N_PERV:<10} {S_IMPERV_MM:<10} "
                        f"{S_PERV_MM:<10} 25         OUTLET")
        infil.append(f"{name:<16} " + " ".join(f"{v:<10}" for v in HORTON))
        for x, y in c.polygon:
            polys.append(f"{name:<16} {x:<18.3f} {y:<18.3f}")

    return {"SUBCATCHMENTS": subs, "SUBAREAS": subareas,
            "INFILTRATION": infil, "Polygons": polys}


def fit_radius(twin: Twin, target_ha: float, lo: float = 10.0, hi: float = 150.0,
               tol: float = 0.005, **kw) -> tuple[float, dict]:
    """Solve for the radius whose delineation totals a known connected area.

    A utility that cannot supply a catchment map can very often supply one
    number: how many hectares drain into the system. Total area rises
    monotonically with the radius, so one bisection pins the only parameter
    that materially changes the answer.
    """
    kw.pop("max_radius_m", None)
    best = (lo, None)
    for _ in range(40):
        mid = (lo + hi) / 2.0
        made, rep = delineate(twin, max_radius_m=mid, **kw)
        total = sum(c.area_ha for c in made)
        best = (mid, rep | {"total_area_ha": round(total, 1),
                            "target_area_ha": round(target_ha, 1),
                            "ratio": round(total / target_ha, 3) if target_ha else None})
        if target_ha and abs(total - target_ha) / target_ha < tol:
            break
        if total < target_ha:
            lo = mid
        else:
            hi = mid
    return round(best[0], 1), best[1]


# The order SWMM files conventionally use. Nothing breaks if a section is out of
# place, but a model a human has to open should read like the ones they know.
SECTION_ORDER = [
    "TITLE", "OPTIONS", "EVAPORATION", "RAINGAGES", "SUBCATCHMENTS", "SUBAREAS",
    "INFILTRATION", "JUNCTIONS", "OUTFALLS", "STORAGE", "DIVIDERS", "CONDUITS",
    "PUMPS", "ORIFICES", "WEIRS", "OUTLETS", "XSECTIONS", "LOSSES", "CONTROLS",
    "DWF", "CURVES", "PATTERNS", "REPORT", "TAGS", "MAP", "COORDINATES",
    "VERTICES", "Polygons", "SYMBOLS",
]


def install(inp, catchments: list["Catchment"], series, rain_filename: str) -> None:
    """Put the surface and its rain into a model, in place.

    Any surface already there is replaced rather than added to, so running this
    twice does not give a network two skies.
    """
    from collections import OrderedDict
    from . import rain as _rain

    inp.sections["RAINGAGES"] = _rain.gauge_section(series, rain_filename)
    for name, lines in sections(catchments, series.gauge).items():
        inp.sections[name] = lines

    ordered = OrderedDict()
    for name in SECTION_ORDER:
        if name in inp.sections:
            ordered[name] = inp.sections[name]
    for name, lines in inp.sections.items():          # anything unrecognised
        ordered.setdefault(name, lines)
    inp.sections = ordered
