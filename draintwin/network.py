"""The structural half of the twin: graph, derived hydraulics, validation.

Everything here is computed from the SWMM input file alone. No simulation is
run, so this module is cheap and is what the validation gate and the access
planner both build on.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import networkx as nx

from .inp import InpFile

# Link tables that carry a from/to node pair, and whether the link is a conduit
# (something a blockage can sit in and a jetting hose can travel down).
LINK_SECTIONS = {
    "CONDUITS": True,
    "PUMPS": False,
    "ORIFICES": False,
    "WEIRS": False,
    "OUTLETS": False,
}


@dataclass
class Node:
    name: str
    kind: str                # JUNCTION | OUTFALL | STORAGE | DIVIDER
    invert: float            # m, invert elevation
    max_depth: float = 0.0   # m, chamber depth from invert to ground
    x: float = math.nan
    y: float = math.nan

    @property
    def ground(self) -> float:
        return self.invert + self.max_depth


@dataclass
class Link:
    name: str
    kind: str                # CONDUIT | PUMP | ORIFICE | WEIR | OUTLET
    us: str
    ds: str
    length: float = 0.0
    roughness: float = 0.013
    in_offset: float = 0.0
    out_offset: float = 0.0
    shape: str = "CIRCULAR"
    geom1: float = 0.0       # m, diameter or height
    geom2: float = 0.0       # m, width for rectangular
    barrels: int = 1
    # derived
    slope: float = 0.0
    area: float = 0.0        # m2, full-bore flow area
    rhyd: float = 0.0        # m, full-bore hydraulic radius
    qfull: float = 0.0       # m3/s, Manning capacity
    vfull: float = 0.0       # m/s
    flags: list[str] = field(default_factory=list)

    @property
    def is_conduit(self) -> bool:
        return self.kind == "CONDUIT"


def _f(tok: str, default: float = 0.0) -> float:
    try:
        return float(tok)
    except (TypeError, ValueError):
        return default


class Twin:
    """Network graph plus derived hydraulic properties."""

    def __init__(self, inp: InpFile):
        self.inp = inp
        self.nodes: dict[str, Node] = {}
        self.links: dict[str, Link] = {}
        self._load_nodes()
        self._load_links()
        self._load_xsections()
        self._load_coordinates()
        self._derive()
        self.graph = self._build_graph()

    # ------------------------------------------------------------- loading

    @classmethod
    def from_file(cls, path) -> "Twin":
        return cls(InpFile.read(path))

    def _load_nodes(self) -> None:
        for r in self.inp.rows("JUNCTIONS"):
            self.nodes[r[0]] = Node(r[0], "JUNCTION", _f(r[1]), _f(r[2]) if len(r) > 2 else 0.0)
        for r in self.inp.rows("OUTFALLS"):
            self.nodes[r[0]] = Node(r[0], "OUTFALL", _f(r[1]), 0.0)
        for r in self.inp.rows("STORAGE"):
            self.nodes[r[0]] = Node(r[0], "STORAGE", _f(r[1]), _f(r[2]) if len(r) > 2 else 0.0)
        for r in self.inp.rows("DIVIDERS"):
            self.nodes[r[0]] = Node(r[0], "DIVIDER", _f(r[1]), _f(r[3]) if len(r) > 3 else 0.0)

    def _load_links(self) -> None:
        for r in self.inp.rows("CONDUITS"):
            self.links[r[0]] = Link(
                name=r[0], kind="CONDUIT", us=r[1], ds=r[2],
                length=_f(r[3]), roughness=_f(r[4], 0.013),
                in_offset=_f(r[5]) if len(r) > 5 else 0.0,
                out_offset=_f(r[6]) if len(r) > 6 else 0.0,
            )
        for section in ("PUMPS", "ORIFICES", "WEIRS", "OUTLETS"):
            kind = section[:-1]
            for r in self.inp.rows(section):
                self.links[r[0]] = Link(name=r[0], kind=kind, us=r[1], ds=r[2])

    def _load_xsections(self) -> None:
        for r in self.inp.rows("XSECTIONS"):
            link = self.links.get(r[0])
            if link is None:
                continue
            link.shape = r[1].upper()
            link.geom1 = _f(r[2]) if len(r) > 2 else 0.0
            link.geom2 = _f(r[3]) if len(r) > 3 else 0.0
            link.barrels = int(_f(r[6], 1)) if len(r) > 6 else 1

    def _load_coordinates(self) -> None:
        for r in self.inp.rows("COORDINATES"):
            n = self.nodes.get(r[0])
            if n is not None:
                n.x, n.y = _f(r[1]), _f(r[2])

    # ------------------------------------------------------------ geometry

    @staticmethod
    def section_props(shape: str, geom1: float, geom2: float) -> tuple[float, float]:
        """Full-bore (area, hydraulic radius) in m2 and m."""
        if geom1 <= 0:
            return 0.0, 0.0
        if shape == "CIRCULAR" or shape.startswith("FORCE"):
            d = geom1
            return math.pi * d * d / 4.0, d / 4.0
        if shape in ("RECT_CLOSED", "RECT_OPEN"):
            h, w = geom1, geom2 if geom2 > 0 else geom1
            a = h * w
            p = (2 * h + 2 * w) if shape == "RECT_CLOSED" else (2 * h + w)
            return a, (a / p if p else 0.0)
        if shape == "EGG":
            # standard egg-shaped section, height = geom1
            h = geom1
            a = 0.5105 * h * h
            p = 2.643 * h
            return a, a / p
        # CUSTOM / FILLED / irregular: approximate as circular on geom1
        d = geom1
        return math.pi * d * d / 4.0, d / 4.0

    def _derive(self) -> None:
        for link in self.links.values():
            if not link.is_conduit:
                continue
            us, ds = self.nodes.get(link.us), self.nodes.get(link.ds)
            if us is None or ds is None or link.length <= 0:
                continue
            z_us = us.invert + link.in_offset
            z_ds = ds.invert + link.out_offset
            link.slope = (z_us - z_ds) / link.length
            a, r = self.section_props(link.shape, link.geom1, link.geom2)
            link.area, link.rhyd = a * link.barrels, r
            if link.roughness > 0 and a > 0 and r > 0 and link.slope > 0:
                link.vfull = (1.0 / link.roughness) * r ** (2.0 / 3.0) * math.sqrt(link.slope)
                link.qfull = link.vfull * link.area

    def _build_graph(self) -> nx.MultiDiGraph:
        g = nx.MultiDiGraph()
        for n in self.nodes.values():
            g.add_node(n.name, kind=n.kind, invert=n.invert, ground=n.ground, x=n.x, y=n.y)
        for link in self.links.values():
            if link.us in self.nodes and link.ds in self.nodes:
                g.add_edge(link.us, link.ds, key=link.name, kind=link.kind,
                           length=link.length, diameter=link.geom1, qfull=link.qfull)
        return g

    # ------------------------------------------------------------- queries

    def conduits(self) -> list[Link]:
        return [l for l in self.links.values() if l.is_conduit]

    def outfalls(self) -> list[str]:
        return [n.name for n in self.nodes.values() if n.kind == "OUTFALL"]

    def district(self, prefix: str) -> list[Link]:
        """Conduits whose name starts with a catchment prefix such as ``G71``."""
        return [l for l in self.conduits() if l.name.startswith(prefix)]

    def undirected(self) -> nx.Graph:
        """Undirected view used for tool reach, which can travel either way."""
        g = nx.Graph()
        for n in self.nodes.values():
            g.add_node(n.name)
        for link in self.links.values():
            if link.us in self.nodes and link.ds in self.nodes:
                if g.has_edge(link.us, link.ds):
                    # keep the shorter parallel path
                    if g[link.us][link.ds]["length"] <= link.length:
                        continue
                g.add_edge(link.us, link.ds, name=link.name, kind=link.kind,
                           length=max(link.length, 1.0), diameter=link.geom1)
        return g

    # ---------------------------------------------------------- validation

    def validate(self) -> dict:
        """Structural checks. Findings are reported, never silently repaired."""
        findings: dict[str, list[str]] = {
            "adverse_slope": [], "zero_slope": [], "invert_above_ground": [],
            "dangling_link": [], "no_outfall_path": [], "missing_geometry": [],
            "diameter_decreases_downstream": [], "duplicate_coordinates": [],
            "zero_length": [],
        }
        for link in self.links.values():
            if link.us not in self.nodes or link.ds not in self.nodes:
                findings["dangling_link"].append(link.name)
                continue
            if not link.is_conduit:
                continue
            if link.length <= 0:
                findings["zero_length"].append(link.name)
            if link.geom1 <= 0:
                findings["missing_geometry"].append(link.name)
            if link.slope < 0:
                findings["adverse_slope"].append(link.name)
            elif link.slope == 0 and link.length > 0:
                findings["zero_slope"].append(link.name)

        for n in self.nodes.values():
            if n.kind == "JUNCTION" and n.max_depth < 0:
                findings["invert_above_ground"].append(n.name)

        # every node should reach an outfall through the directed graph
        outfalls = set(self.outfalls())
        reversed_g = self.graph.reverse(copy=False)
        reachable: set[str] = set()
        for o in outfalls:
            if o in reversed_g:
                reachable |= nx.descendants(reversed_g, o) | {o}
        findings["no_outfall_path"] = sorted(set(self.nodes) - reachable)

        # a conduit narrowing in the downstream direction is usually a typo
        for node in self.nodes:
            ins = [self.links[k] for _, _, k in self.graph.in_edges(node, keys=True)
                   if self.links[k].is_conduit]
            outs = [self.links[k] for _, _, k in self.graph.out_edges(node, keys=True)
                    if self.links[k].is_conduit]
            if not ins or not outs:
                continue
            dmax_in = max(l.geom1 for l in ins)
            for l in outs:
                if 0 < l.geom1 < dmax_in - 1e-6:
                    findings["diameter_decreases_downstream"].append(l.name)

        seen: dict[tuple[float, float], str] = {}
        for n in self.nodes.values():
            if math.isnan(n.x):
                continue
            key = (round(n.x, 2), round(n.y, 2))
            if key in seen:
                findings["duplicate_coordinates"].append(f"{seen[key]}~{n.name}")
            else:
                seen[key] = n.name

        counts = {k: len(v) for k, v in findings.items()}
        blocking = counts["dangling_link"] + counts["zero_length"] + counts["missing_geometry"]
        return {
            "counts": counts,
            "findings": findings,
            "blocking": blocking,
            "nodes": len(self.nodes),
            "links": len(self.links),
            "conduits": len(self.conduits()),
        }

    def summary(self) -> dict:
        cs = self.conduits()
        by_kind: dict[str, int] = {}
        for n in self.nodes.values():
            by_kind[n.kind] = by_kind.get(n.kind, 0) + 1
        for l in self.links.values():
            by_kind[l.kind] = by_kind.get(l.kind, 0) + 1
        return {
            "nodes": len(self.nodes),
            "links": len(self.links),
            "by_kind": by_kind,
            "total_length_km": round(sum(l.length for l in cs) / 1000.0, 2),
            "diameter_range_mm": [
                round(min((l.geom1 for l in cs if l.geom1 > 0), default=0) * 1000),
                round(max((l.geom1 for l in cs if l.geom1 > 0), default=0) * 1000),
            ],
            "median_slope": round(sorted(l.slope for l in cs)[len(cs) // 2], 5) if cs else 0.0,
        }
