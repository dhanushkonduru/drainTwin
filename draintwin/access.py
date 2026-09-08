"""The dual-graph access planner.

A fault sits in the hydraulic graph. A crew moves in the surface graph. The two
touch only at manholes, so reaching a blockage is a joint decision over which
chamber to open, which tool to bring and which streets to drive.

The planner does not simply pick the chamber nearest the most likely pipe. When
localisation returns a set, it picks the chamber that covers the most posterior
probability per unit of time, so one trip both clears the likely fault and
discriminates between the candidates that the sensor network could not separate.
"""

from __future__ import annotations

import heapq
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx
import numpy as np

from .network import Twin

# ------------------------------------------------------------------ tools


@dataclass(frozen=True)
class Tool:
    name: str
    max_reach: float          # m of hose or cable payable from the chamber
    min_diameter: float       # m, smallest pipe the head will pass
    max_chambers: int         # intermediate chambers the run may pass through
    setup_min: float          # minutes on site before work starts
    work_min_per_m: float     # minutes of work per metre of run, at severity 1
    entry_required: bool      # does someone have to go into the chamber
    vehicle: str              # which road restrictions apply

    def work_minutes(self, run_m: float, severity: float) -> float:
        return self.work_min_per_m * max(run_m, 5.0) * (0.4 + severity)


TOOLS = {
    "jet_truck": Tool("jet_truck", 120.0, 0.15, 3, 15.0, 0.20, False, "heavy"),
    "cctv_crawler": Tool("cctv_crawler", 150.0, 0.20, 2, 25.0, 0.35, False, "van"),
    "vacuum_truck": Tool("vacuum_truck", 25.0, 0.10, 1, 20.0, 0.60, False, "heavy"),
    "manual_rodding": Tool("manual_rodding", 30.0, 0.10, 1, 45.0, 0.90, True, "van"),
}

# Road classes a vehicle may use, and a nominal speed in km/h.
ROAD_SPEED = {
    "motorway": 90, "trunk": 80, "primary": 60, "secondary": 55, "tertiary": 50,
    "unclassified": 40, "residential": 30, "living_street": 15, "service": 20,
    "motorway_link": 60, "trunk_link": 50, "primary_link": 40,
    "secondary_link": 40, "tertiary_link": 40,
}
HEAVY_FORBIDDEN = {"living_street"}
# Opening a chamber in one of these closes a running traffic lane.
LANE_CLOSURE_CLASSES = {"motorway", "trunk", "primary", "secondary", "tertiary"}


# ------------------------------------------------------------ road network


class RoadNetwork:
    """OSM ways projected into the model's coordinate system."""

    def __init__(self, graph: nx.DiGraph, xy: dict[int, tuple[float, float]]):
        self.g = graph
        self.xy = xy
        self._ids = list(xy)
        self._pts = np.array([xy[i] for i in self._ids]) if xy else np.zeros((0, 2))

    @classmethod
    def from_osm(cls, path: str | Path, crs=None, frame=None) -> "RoadNetwork":
        """Read an Overpass dump into the model's own grid.

        OSM is always in degrees, so this is the one place on the way in where
        a projection has to happen. It must land in the same grid the pipes are
        in or the nearest-manhole search compares two different worlds; pass
        the site's ``frame`` and it always will.
        """
        from .geo import Frame

        payload = json.loads(Path(path).read_text())
        if frame is None:
            frame = Frame.from_crs(crs or "EPSG:25832")
        xy: dict[int, tuple[float, float]] = {}
        for e in payload["elements"]:
            if e["type"] == "node":
                xy[e["id"]] = frame.to_xy(e["lon"], e["lat"])

        g = nx.DiGraph()
        for e in payload["elements"]:
            if e["type"] != "way":
                continue
            tags = e.get("tags", {})
            cls_ = tags.get("highway", "residential")
            oneway = tags.get("oneway", "no") in ("yes", "true", "1")
            maxweight = _num(tags.get("maxweight"))
            maxwidth = _num(tags.get("maxwidth"))
            nodes = [n for n in e["nodes"] if n in xy]
            for a, b in zip(nodes, nodes[1:]):
                (x1, y1), (x2, y2) = xy[a], xy[b]
                length = math.hypot(x2 - x1, y2 - y1)
                if length <= 0:
                    continue
                attrs = dict(length=length, cls=cls_, maxweight=maxweight,
                             maxwidth=maxwidth, way=e["id"])
                g.add_edge(a, b, **attrs)
                if not oneway:
                    g.add_edge(b, a, **attrs)
        for n in list(g.nodes):
            g.nodes[n]["x"], g.nodes[n]["y"] = xy[n]
        return cls(g, {n: xy[n] for n in g.nodes})

    def nearest(self, x: float, y: float) -> tuple[int, float]:
        if self._pts.size == 0:
            raise RuntimeError("empty road network")
        d = np.hypot(self._pts[:, 0] - x, self._pts[:, 1] - y)
        i = int(np.argmin(d))
        return self._ids[i], float(d[i])

    def class_at(self, node: int) -> str:
        classes = [d["cls"] for _, _, d in self.g.out_edges(node, data=True)]
        classes += [d["cls"] for _, _, d in self.g.in_edges(node, data=True)]
        if not classes:
            return "residential"
        order = ["motorway", "trunk", "primary", "secondary", "tertiary",
                 "unclassified", "residential", "living_street", "service"]
        for c in order:
            if c in classes:
                return c
        return classes[0]

    def travel_minutes(self, source: int, vehicle: str = "heavy") -> dict[int, float]:
        """Dijkstra from a depot, in minutes, honouring vehicle restrictions."""
        def weight(u, v, d):
            cls_ = d["cls"]
            if vehicle == "heavy":
                if cls_ in HEAVY_FORBIDDEN:
                    return None
                if d["maxweight"] is not None and d["maxweight"] < 18:
                    return None
                if d["maxwidth"] is not None and d["maxwidth"] < 2.6:
                    return None
            speed = ROAD_SPEED.get(cls_, 30)
            return d["length"] / (speed * 1000.0 / 60.0)

        if source not in self.g:
            return {}
        return nx.single_source_dijkstra_path_length(self.g, source, weight=weight)

    def route(self, source: int, target: int, vehicle: str = "heavy") -> list[int]:
        def weight(u, v, d):
            if vehicle == "heavy" and d["cls"] in HEAVY_FORBIDDEN:
                return None
            return d["length"] / (ROAD_SPEED.get(d["cls"], 30) * 1000.0 / 60.0)

        try:
            return nx.shortest_path(self.g, source, target, weight=weight)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return []


def _num(v):
    try:
        return float(str(v).split()[0])
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- chambers


@dataclass
class Chamber:
    """A manhole considered as a point of physical access."""
    node: str
    x: float
    y: float
    depth: float                 # m from cover to invert
    road_node: int
    road_class: str
    offset_m: float              # distance from the road node to the cover
    entry_required_below: float = 1.2

    @property
    def confined_space(self) -> bool:
        return self.depth > self.entry_required_below

    @property
    def lane_closure(self) -> bool:
        return self.road_class in LANE_CLOSURE_CLASSES and self.offset_m < 6.0

    def setup_minutes(self, tool: Tool) -> float:
        """Time on site before work can start. Setup, not travel, is the bottleneck."""
        t = 6.0                                   # open and vent the cover
        t += 0.8 * max(0.0, self.depth - 1.0)     # deeper chambers are slower
        if self.lane_closure:
            t += 25.0                             # signage, cones, traffic control
        if self.offset_m > 15:
            t += (self.offset_m - 15) / 10.0      # dragging kit off the carriageway
        if tool.entry_required and self.confined_space:
            t += 40.0                             # gas test, tripod, standby person
        return t + tool.setup_min

    def difficulty(self, tool: Tool) -> list[str]:
        notes = []
        if self.lane_closure:
            notes.append(f"lane closure on {self.road_class} road")
        if tool.entry_required and self.confined_space:
            notes.append(f"confined space entry, {self.depth:.1f} m deep")
        if self.offset_m > 15:
            notes.append(f"{self.offset_m:.0f} m from the nearest carriageway")
        return notes


def build_chambers(twin: Twin, roads: RoadNetwork,
                   kinds: tuple[str, ...] = ("JUNCTION", "STORAGE")) -> dict[str, Chamber]:
    out: dict[str, Chamber] = {}
    for n in twin.nodes.values():
        if n.kind not in kinds or math.isnan(n.x):
            continue
        try:
            rn, off = roads.nearest(n.x, n.y)
        except RuntimeError:
            continue
        out[n.name] = Chamber(n.name, n.x, n.y, max(n.max_depth, 0.0),
                              rn, roads.class_at(rn), off)
    return out


# ------------------------------------------------------------------ reach


def reach_from(twin: Twin, start: str, tool: Tool) -> dict[str, float]:
    """Conduits a tool can work on from a chamber, with the hose run to each.

    Reach is bounded by payable length, by the narrowest pipe on the path and by
    how many chambers the head has to negotiate. It is a graph quantity, not a
    radius, which is why the nearest cover is so often the wrong one.
    """
    g = twin.undirected()
    if start not in g:
        return {}
    out: dict[str, float] = {}
    seen: dict[str, tuple[float, int]] = {start: (0.0, 0)}
    heap: list[tuple[float, int, str]] = [(0.0, 0, start)]
    while heap:
        dist, hops, node = heapq.heappop(heap)
        if dist > tool.max_reach or hops > tool.max_chambers:
            continue
        for nbr in g.neighbors(node):
            edge = g[node][nbr]
            if edge.get("kind") != "CONDUIT":
                continue
            if edge.get("diameter", 0.0) < tool.min_diameter:
                continue
            run = dist + edge["length"]
            if run > tool.max_reach:
                continue
            name = edge["name"]
            if name not in out or run < out[name]:
                out[name] = run
            prev = seen.get(nbr)
            if prev is None or run < prev[0]:
                seen[nbr] = (run, hops + 1)
                heapq.heappush(heap, (run, hops + 1, nbr))
    return out


# ----------------------------------------------------------------- planner


@dataclass
class AccessPlan:
    chamber: str
    tool: str
    covered: list[str]
    covered_mass: float
    hose_run_m: float
    travel_min: float
    setup_min: float
    work_min: float
    total_min: float
    notes: list[str] = field(default_factory=list)
    route_nodes: list[int] = field(default_factory=list)
    confined_space: bool = False

    @property
    def mass_per_hour(self) -> float:
        return self.covered_mass / (self.total_min / 60.0) if self.total_min else 0.0

    def to_dict(self) -> dict:
        d = dict(self.__dict__)
        d["mass_per_hour"] = round(self.mass_per_hour, 3)
        d["route_nodes"] = self.route_nodes[:400]
        return d


class AccessPlanner:
    def __init__(self, twin: Twin, roads: RoadNetwork, chambers: dict[str, Chamber],
                 depot_xy: tuple[float, float]):
        self.twin = twin
        self.roads = roads
        self.chambers = chambers
        self.depot_node, _ = roads.nearest(*depot_xy)
        self._travel: dict[str, dict[int, float]] = {}

    def travel_minutes(self, vehicle: str) -> dict[int, float]:
        if vehicle not in self._travel:
            self._travel[vehicle] = self.roads.travel_minutes(self.depot_node, vehicle)
        return self._travel[vehicle]

    def plans(self, posterior: dict[str, float], severity: float = 0.75,
              tools: list[str] | None = None, max_plans: int = 8,
              allow_entry: bool = True) -> list[AccessPlan]:
        """Rank feasible (chamber, tool) pairs by covered probability per hour."""
        tool_names = tools or list(TOOLS)
        candidates = [c for c, p in posterior.items() if p > 1e-4]
        if not candidates:
            return []
        # only chambers on or near the candidate conduits are worth testing
        near: set[str] = set()
        for name in candidates:
            link = self.twin.links.get(name)
            if link:
                near.update([link.us, link.ds])
        frontier = set(near)
        g = self.twin.undirected()
        for _ in range(3):                       # widen by three chambers
            frontier = {nb for n in frontier if n in g for nb in g.neighbors(n)} | frontier
        pool = [c for c in frontier if c in self.chambers]

        out: list[AccessPlan] = []
        for tname in tool_names:
            tool = TOOLS[tname]
            travel = self.travel_minutes(tool.vehicle)
            for cname in pool:
                ch = self.chambers[cname]
                if tool.entry_required and not allow_entry:
                    continue
                reach = reach_from(self.twin, cname, tool)
                covered = [c for c in candidates if c in reach]
                if not covered:
                    continue
                mass = float(sum(posterior[c] for c in covered))
                run = max(reach[c] for c in covered)
                tmin = travel.get(ch.road_node)
                if tmin is None:
                    continue
                setup = ch.setup_minutes(tool)
                work = tool.work_minutes(run, severity)
                out.append(AccessPlan(
                    chamber=cname, tool=tname, covered=sorted(covered),
                    covered_mass=round(mass, 4), hose_run_m=round(run, 1),
                    travel_min=round(tmin, 1), setup_min=round(setup, 1),
                    work_min=round(work, 1), total_min=round(tmin + setup + work, 1),
                    notes=ch.difficulty(tool),
                    confined_space=bool(tool.entry_required and ch.confined_space),
                ))
        out.sort(key=lambda p: -p.mass_per_hour)
        best = out[:max_plans]
        for p in best:
            p.route_nodes = self.roads.route(
                self.depot_node, self.chambers[p.chamber].road_node,
                TOOLS[p.tool].vehicle)
        return best

    def nearest_first(self, posterior: dict[str, float], tool: str = "jet_truck"
                      ) -> AccessPlan | None:
        """The naive baseline: go to a chamber on the single most likely pipe."""
        if not posterior:
            return None
        top = max(posterior, key=posterior.get)
        link = self.twin.links.get(top)
        if link is None:
            return None
        plans = self.plans({top: posterior[top]}, tools=[tool], max_plans=20)
        if not plans:
            return None
        travel = self.travel_minutes(TOOLS[tool].vehicle)
        plans.sort(key=lambda p: travel.get(self.chambers[p.chamber].road_node, 1e9))
        best = plans[0]
        best.covered = [c for c in posterior if c in
                        reach_from(self.twin, best.chamber, TOOLS[tool])]
        best.covered_mass = round(sum(posterior[c] for c in best.covered), 4)
        return best
