"""Turning a detection into something a crew can act on.

Everything upstream works in model names and metres on a national grid. A crew
works in street addresses and a phone map. This module is the translation, and
it is the only place latitude and longitude are attached to an answer.

It also states severity, which nothing upstream does. The library holds one
blockage level per pipe and matching compares directions, so the magnitude that
is left over after direction is accounted for is what carries severity. That
makes the severity estimate weaker than the location estimate, and it is
labelled as such rather than being quietly reported to two decimal places.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .geo import Frame
from .network import Twin

# How coarse the severity estimate is allowed to sound. Below this the reading
# is reported as a band rather than a number.
SEVERITY_BANDS = ((0.35, "partial"), (0.6, "substantial"), (0.85, "severe"))


def band(severity: float) -> str:
    for edge, name in SEVERITY_BANDS:
        if severity < edge:
            return name
    return "near total"


def _lonlat(frame: Frame, x: float, y: float) -> dict | None:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    lon, lat = frame.to_lonlat(x, y)
    return {"lat": round(lat, 7), "lon": round(lon, 7)}


def place_node(twin: Twin, frame: Frame, name: str) -> dict | None:
    n = twin.nodes.get(name)
    return None if n is None else _lonlat(frame, n.x, n.y)


def place_conduit(twin: Twin, frame: Frame, name: str) -> dict:
    """A pipe as a crew needs it: both ends and the point to walk to.

    A conduit has no position of its own. It is the straight line between two
    manholes, which is why the answer names the manholes as well as the midpoint
    rather than dropping a single pin and leaving the crew to guess which way
    the pipe runs.
    """
    link = twin.links.get(name)
    if link is None:
        return {"conduit": name}
    us, ds = twin.nodes.get(link.us), twin.nodes.get(link.ds)
    out = {
        "conduit": name,
        "from_manhole": link.us,
        "to_manhole": link.ds,
        "length_m": round(link.length, 1),
        "diameter_mm": round(link.geom1 * 1000) if link.geom1 else None,
        "from": place_node(twin, frame, link.us),
        "to": place_node(twin, frame, link.ds),
    }
    if us is not None and ds is not None and not math.isnan(us.x) and not math.isnan(ds.x):
        out["midpoint"] = _lonlat(frame, (us.x + ds.x) / 2, (us.y + ds.y) / 2)
        out["depth_m"] = round(max(us.max_depth, ds.max_depth), 2)
    return out


def route_lonlat(roads, frame: Frame, route_nodes: list[int]) -> list[list[float]]:
    """A driving route as a polyline a map can draw, longitude first."""
    out = []
    for nid in route_nodes:
        xy = roads.xy.get(nid)
        if xy is None:
            continue
        lon, lat = frame.to_lonlat(*xy)
        out.append([round(lon, 6), round(lat, 6)])
    return out


@dataclass
class Answer:
    """What the system is willing to say about one event."""

    detected: bool
    energy_sigma: float
    threshold_sigma: float
    headline: str
    candidates: list[dict] = field(default_factory=list)
    severity: dict = field(default_factory=dict)
    access: dict | None = None
    caveats: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "detected": self.detected,
            "headline": self.headline,
            "evidence": {"energy_sigma": round(self.energy_sigma, 1),
                         "threshold_sigma": round(self.threshold_sigma, 1)},
            "severity": self.severity,
            "candidates": self.candidates,
            "access": self.access,
            "caveats": self.caveats,
        }


def build_answer(loc, twin: Twin, frame: Frame, threshold: float,
                 library_severity: float, plan=None, roads=None,
                 credible_only: bool = True) -> Answer:
    """Assemble the operational answer from a localisation and an access plan."""
    if not loc.detected:
        return Answer(
            False, loc.energy, threshold,
            headline=("Nothing to report. The instruments differ from the twin by "
                      f"{loc.energy:.1f} sigma, under the {threshold:.1f} sigma "
                      "needed to separate a blockage from ordinary model error."),
            caveats=["A quiet reading is not proof the network is clear. Pipes "
                     "with no sensor downstream produce no signature at all."])

    chosen = [c for c in loc.candidates
              if not credible_only or c.target in loc.credible_set]
    candidates = []
    for c in chosen:
        row = place_conduit(twin, frame, c.target)
        row["probability"] = round(c.probability, 3)
        row["similarity"] = round(c.similarity, 3)
        candidates.append(row)

    top = chosen[0] if chosen else None
    sev = {}
    if top is not None and math.isfinite(top.magnitude_ratio):
        est = max(0.05, min(0.98, top.magnitude_ratio * library_severity))
        sev = {
            "estimate": round(est, 2),
            "band": band(est),
            "flow_area_left_pct": round(100 * (1 - est)),
            "basis": (f"the response is {top.magnitude_ratio:.2f} times the size of "
                      f"a simulated {library_severity:.0%} blockage in the same pipe"),
            "confidence": "low; severity is the weakest part of this answer",
        }

    n = len(candidates)
    where = (f"pipe {candidates[0]['conduit']}" if n == 1
             else f"one of {n} pipes, most likely {candidates[0]['conduit']}")
    headline = (f"Blockage detected at {loc.energy:.0f} sigma. It is in {where}"
                + (f", {sev['band']}." if sev else "."))

    access = None
    if plan is not None:
        access = {
            "open_chamber": plan.chamber,
            "at": place_node(twin, frame, plan.chamber),
            "tool": plan.tool,
            "clears_candidates": plan.covered,
            "probability_covered": plan.covered_mass,
            "minutes": {"travel": plan.travel_min, "setup": plan.setup_min,
                        "work": plan.work_min, "total": plan.total_min},
            "hose_run_m": plan.hose_run_m,
            "confined_space_entry": plan.confined_space,
            "difficulties": plan.notes,
        }
        if roads is not None and plan.route_nodes:
            access["route"] = route_lonlat(roads, frame, plan.route_nodes)

    caveats = []
    if n > 1:
        caveats.append(
            f"These {n} pipes cannot be told apart from the meters this city "
            "already has. Adding a meter between them would separate them; no "
            "amount of extra computation will.")
    if plan is not None and plan.covered_mass < 0.8:
        caveats.append(
            f"One visit settles about {plan.covered_mass:.0%} of the doubt. If "
            "that manhole turns out clear, a second trip will be needed.")
    if plan is not None and plan.confined_space:
        caveats.append("Someone has to climb into this chamber. Check the "
                       "forecast water level before anyone goes down.")
    return Answer(True, loc.energy, threshold, headline, candidates, sev,
                  access, caveats)
