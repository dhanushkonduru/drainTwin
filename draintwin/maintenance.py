"""From a risk or a confirmed fault to one instruction a crew can carry out.

Four things can ask for a visit, and each is kept distinct in the output
because each rests on a different kind of evidence:

``confirmed``   the evidence gate asserted a blockage. The shortlist and its
                probabilities are the input, the job is to clear it.
``preventive``  the forecast twin ranked a pipe as one whose blockage would do
                the most harm in the coming storm. Nothing says it is blocked;
                the visit finds out and clears it if so.
``readiness``   the forecast floods a chamber even with every pipe clear. No
                cleaning adds capacity, so the recommendation is not
                maintenance but preparation, and it says so.
``instrument``  a pipe whose blockage would do harm that no meter would see.
                The recommendation is a temporary level logger, checked against
                the simulated blockage before it is made.

Every recommendation is built the same way: candidate actions in order of
suitability for the pipe; for each, the access planner's (chamber, tool)
options ranked by probability covered per hour; for each option, the entry
check at the moment work would start against the worst forecast member. The
first option that passes is recommended. Every option that failed is kept
with its reason, because "the obvious plan was refused because the chamber
fills in 40 minutes" is part of the answer.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

import numpy as np

from . import safety as S
from .access import TOOLS, AccessPlan, AccessPlanner

ACTIONS = {
    "jetting": {"tool": "jet_truck",
                "does": "high-pressure water jetting from the surface to clear deposits"},
    "cctv_inspection": {"tool": "cctv_crawler",
                        "does": "camera crawler survey to find and grade what is there"},
    "vacuum": {"tool": "vacuum_truck",
               "does": "vacuum eduction of grit and debris from the chamber and pipe"},
    "hand_rodding": {"tool": "manual_rodding",
                     "does": "hand rodding from inside the chamber, for short small-bore runs"},
    "level_logger": {"tool": None,
                     "does": "a temporary level logger in the chamber, so a blockage here "
                             "becomes visible to the detector"},
    "readiness": {"tool": None,
                  "does": "pre-storm readiness: clear gullies and inlets, check "
                          "non-return valves, stage barriers and warn; no cleaning adds "
                          "capacity to a pipe that is simply too small for the storm"},
    "pump_check": {"tool": None,
                   "does": "attend the pump station: restore power or bring a standby pump"},
}
TOOL_ACTION = {v["tool"]: k for k, v in ACTIONS.items() if v["tool"]}
DEPOSITION = {"no_self_cleansing", "flat_gradient", "adverse_gradient"}

# the blockage fraction a preventive clean is sized for: partial deposits, not a
# full choke. It only scales the work-time estimate.
PREVENTIVE_SEVERITY = 0.3
LOGGER_SIGMA = 0.194       # config.ASSUMED_NEW_SENSOR_SIGMA, what a new logger is credited with
LOGGER_Z = 4.0             # how many of those a logger must see to count


@dataclass
class Recommendation:
    id: str
    trigger: str                          # confirmed | preventive | readiness | instrument
    provenance: str                       # recommended_action, always
    derived_from: str                     # confirmed_incident | predicted_risk | forecast
    action: str
    does: str
    targets: list[str]
    chamber: str | None = None
    tool: str | None = None
    covers: list[str] = field(default_factory=list)
    covered_probability: float | None = None
    minutes: dict = field(default_factory=dict)
    hose_run_m: float | None = None
    route_nodes: list[int] = field(default_factory=list)
    deadline_min: float | None = None
    deadline_basis: str = ""
    start_by_min: float | None = None
    urgency: str = ""
    safety: dict | None = None
    refused: list[dict] = field(default_factory=list)
    rationale: list[str] = field(default_factory=list)
    status: str = "recommended"           # recommended | refused | advisory

    def to_dict(self) -> dict:
        d = dataclasses.asdict(self)
        d["route_nodes"] = self.route_nodes[:400]
        return d


class DepthSource:
    """Where the entry check reads a chamber's future depth from.

    ``forecast`` is an :class:`~draintwin.forecast.Ensemble`: the worst member is
    used. ``series`` is a plain mapping from chamber to (times, depth), which is
    how the live replay passes its hindcast, labelled as such.
    """

    def __init__(self, forecast=None, series: dict | None = None, basis: str = "",
                 offset_min: float = 0.0):
        self.forecast = forecast
        self.series = series or {}
        self.offset = offset_min
        self.basis = basis or ("forecast ensemble, worst of "
                               f"{forecast.n} members" if forecast is not None else "none")

    def get(self, chamber: str) -> tuple[np.ndarray, np.ndarray] | tuple[None, None]:
        if self.forecast is not None:
            env = self.forecast.depth_envelope(chamber)
            if env is None:
                return None, None
            t = self.forecast.times - self.offset
            keep = t >= 0
            return t[keep], env[keep]
        if callable(self.series):
            return self.series(chamber)
        if chamber in self.series:
            return self.series[chamber]
        return None, None


def _urgency(deadline: float | None, total: float,
             none: str = "routine: nothing in the forecast horizon becomes critical"
             ) -> tuple[str, float | None]:
    if deadline is None:
        return none, None
    slack = deadline - total
    if slack < 0:
        return (f"too late to finish before the predicted critical time (+{deadline:.0f} min, "
                f"the visit takes {total:.0f}); pre-position, or act once the storm has "
                "passed", slack)
    if slack < 60:
        return f"immediate: start within {slack:.0f} min", slack
    return f"before the storm: start by +{slack:.0f} min", slack


class Recommender:
    def __init__(self, planner: AccessPlanner, depth: DepthSource):
        self.planner = planner
        self.depth = depth
        self.twin = planner.twin

    # ------------------------------------------------------------- plumbing

    def _check(self, plan: AccessPlan) -> S.EntryCheck:
        t, d = self.depth.get(plan.chamber)
        ch = self.planner.chambers.get(plan.chamber)
        arrival = plan.travel_min + plan.setup_min
        return S.verify_entry(plan.chamber, d, t, arrival, plan.work_min,
                              plan.confined_space, self.depth.basis,
                              rim_depth_m=ch.depth if ch else None)

    def _choose(self, posterior: dict[str, float], actions: list[str], severity: float,
                rec: Recommendation, max_plans: int = 4) -> bool:
        """Fill ``rec`` with the first safe option, recording every refusal."""
        for action in actions:
            tool = ACTIONS[action]["tool"]
            if tool is None:
                continue
            plans = self.planner.plans(posterior, severity=severity, tools=[tool],
                                       max_plans=max_plans)
            if not plans:
                rec.refused.append({"action": action, "tool": tool, "chamber": None,
                                    "reason": f"no chamber from which a {tool.replace('_', ' ')} "
                                              "reaches the target (hose length, bore or bends)"})
                continue
            for p in plans:
                chk = self._check(p)
                if not chk.allowed:
                    rec.refused.append({"action": action, "tool": tool, "chamber": p.chamber,
                                        "minutes": p.total_min, "reason": "; ".join(chk.reasons),
                                        "safety": chk.to_dict()})
                    continue
                rec.action, rec.does, rec.tool, rec.chamber = action, ACTIONS[action]["does"], tool, p.chamber
                rec.covers = p.covered
                rec.covered_probability = round(p.covered_mass, 3)
                rec.minutes = {"travel": p.travel_min, "setup": p.setup_min,
                               "work": p.work_min, "total": p.total_min}
                rec.hose_run_m = p.hose_run_m
                rec.route_nodes = p.route_nodes
                rec.safety = chk.to_dict()
                if p.notes:
                    rec.rationale.append("on site: " + "; ".join(p.notes))
                return True
        return False

    def _finish(self, rec: Recommendation, ok: bool) -> Recommendation:
        if not ok:
            rec.status = "refused"
            rec.urgency = "no safe plan: every option was refused (reasons listed)"
            return rec
        none = ("as soon as practical: a confirmed blockage is not left for the next storm"
                if rec.trigger == "confirmed" else
                "routine: nothing in the forecast horizon becomes critical")
        rec.urgency, slack = _urgency(rec.deadline_min, rec.minutes["total"], none)
        rec.start_by_min = None if slack is None else round(slack, 0)
        return rec

    # ------------------------------------------------------------ triggers

    def confirmed(self, incident_id: str, posterior: dict[str, float], severity: float,
                  deadline_min: float | None = None, deadline_basis: str = "") -> Recommendation:
        """The gate asserted a blockage: clear it, choosing tool and chamber jointly."""
        rec = Recommendation(
            id=f"confirmed:{incident_id}", trigger="confirmed", provenance="recommended_action",
            derived_from="confirmed_incident", action="", does="",
            targets=sorted(posterior, key=lambda c: -posterior[c]),
            deadline_min=deadline_min, deadline_basis=deadline_basis)
        # every tool competes on probability cleared per hour; the safety check
        # then removes those that cannot go ahead
        best: list[tuple[float, str, AccessPlan]] = []
        for action in ("jetting", "vacuum", "hand_rodding", "cctv_inspection"):
            for p in self.planner.plans(posterior, severity=severity,
                                        tools=[ACTIONS[action]["tool"]], max_plans=3):
                best.append((p.mass_per_hour, action, p))
        best.sort(key=lambda x: -x[0])
        ok = False
        for _, action, p in best:
            chk = self._check(p)
            if not chk.allowed:
                rec.refused.append({"action": action, "tool": p.tool, "chamber": p.chamber,
                                    "minutes": p.total_min, "reason": "; ".join(chk.reasons),
                                    "safety": chk.to_dict()})
                continue
            rec.action, rec.does, rec.tool, rec.chamber = action, ACTIONS[action]["does"], p.tool, p.chamber
            rec.covers, rec.covered_probability = p.covered, round(p.covered_mass, 3)
            rec.minutes = {"travel": p.travel_min, "setup": p.setup_min,
                           "work": p.work_min, "total": p.total_min}
            rec.hose_run_m, rec.route_nodes, rec.safety = p.hose_run_m, p.route_nodes, chk.to_dict()
            ok = True
            break
        rec.rationale.append(
            f"the gate asserted a blockage; the chosen chamber and tool clear "
            f"{(rec.covered_probability or 0):.0%} of the shortlist's probability "
            f"for the time it takes, the best of {len(best)} options that were tested")
        if ok and rec.action != "cctv_inspection":
            rec.rationale.append("follow with a camera survey from the same chamber to grade "
                                 "the cause (roots, fat, collapse) before the job is closed")
        return self._finish(rec, ok)

    def preventive(self, item: dict, deadline_min: float | None = None,
                   own_deadline: bool = True) -> Recommendation:
        """A pipe ranked by consequence: inspect or clean it before the storm.

        ``own_deadline`` lets the item's own time to critical stand in when no
        deadline is given; a ranking borrowed from another storm must not.
        """
        c = item["conduit"]
        st = item.get("structural") or {}
        flags = st.get("flags") or []
        # deposits settle where flow is slow or the gradient fails; those pipes
        # are jetted, the rest are looked at first
        deposit = bool(set(st.get("codes") or []) & DEPOSITION)
        actions = (["jetting", "vacuum", "hand_rodding"] if deposit
                   else ["cctv_inspection", "jetting"])
        dl = deadline_min
        if dl is None and own_deadline:
            dl = item.get("minutes_to_first_new_critical")
        rec = Recommendation(
            id=f"preventive:{c}", trigger="preventive", provenance="recommended_action",
            derived_from="predicted_risk", action="", does="", targets=[c],
            deadline_min=dl,
            deadline_basis=("minutes until the first chamber would reach a critical state "
                            "if this pipe were blocked, in the forecast storm"))
        rec.rationale.append(
            f"ranked {item.get('rank', '?')} by harm if blocked: "
            f"{item['delta_flood_m3']:+.0f} m3 flooding, "
            f"{len(item['new_surcharged_chambers'])} more chambers surcharged, "
            f"{len(item['new_flooding_chambers'])} more flooding")
        rec.rationale.append(
            ("deposition indicators: " + "; ".join(flags)) if flags else
            "no deposition indicator, so its condition is unknown: inspect first")
        rec.rationale.append("this is a consequence ranking, not a prediction that the pipe "
                             "is blocked")
        ok = self._choose({c: 1.0}, actions, PREVENTIVE_SEVERITY, rec)
        return self._finish(rec, ok)

    def readiness(self, node: dict) -> Recommendation:
        """A chamber the healthy forecast floods. Preparation, not maintenance."""
        n = node["node"]
        rec = Recommendation(
            id=f"readiness:{n}", trigger="readiness", provenance="recommended_action",
            derived_from="forecast", action="readiness", does=ACTIONS["readiness"]["does"],
            targets=[n], chamber=n, deadline_min=node.get("minutes_to_flood"),
            deadline_basis="minutes until the forecast has water leaving the network here",
            status="advisory")
        rec.rationale.append(
            f"floods in {node['p_flood']:.0%} of forecast members with every pipe clear, "
            f"up to {node['flood_m3_max']:.0f} m3")
        self._route_to(rec, n)
        return rec

    def pump_check(self, pumps: list[str], deadline: float | None) -> Recommendation:
        link = self.twin.links.get(pumps[0])
        well = link.us if link else pumps[0]
        rec = Recommendation(
            id=f"pump:{','.join(pumps)}", trigger="readiness", provenance="recommended_action",
            derived_from="forecast", action="pump_check", does=ACTIONS["pump_check"]["does"],
            targets=pumps, chamber=well, deadline_min=deadline,
            deadline_basis="minutes until the wet well or the chambers above it reach a "
                           "critical state with the pumps down", status="advisory")
        rec.rationale.append("the scenario holds the station's pumps off for the whole storm")
        self._route_to(rec, well)
        return rec

    def instrument(self, item: dict, case_depth: dict | None,
                   healthy_depth: dict | None) -> Recommendation | None:
        """A harmful blockage no meter would see: test a logger at each end first."""
        c = item["conduit"]
        link = self.twin.links[c]
        best, gain = None, 0.0
        for end in (link.us, link.ds):
            if not case_depth or not healthy_depth or end not in case_depth or end not in healthy_depth:
                continue
            r = np.asarray(case_depth[end]) - np.asarray(healthy_depth[end])
            z = float(np.max(np.abs(r))) / LOGGER_SIGMA
            if z > gain:
                best, gain = end, z
        if best is None:
            return None
        rec = Recommendation(
            id=f"instrument:{c}", trigger="instrument", provenance="recommended_action",
            derived_from="predicted_risk", action="level_logger",
            does=ACTIONS["level_logger"]["does"], targets=[c], chamber=best, status="advisory")
        seen = gain >= LOGGER_Z
        rec.rationale.append(
            f"a {item['severity']:.0%} blockage here does {item['harm_index']:.0f} m3-equivalent "
            f"of harm and the existing meters would read {item['evidence_sigma']:.1f} sigma of "
            f"the {item['threshold_sigma']:.1f} needed")
        rec.rationale.append(
            f"a logger at {best} would move {gain:.1f} sigma (at the {LOGGER_SIGMA} m spread a "
            f"new instrument is credited with), "
            + ("enough to register" if seen else "still too little; this pipe stays a blind spot"))
        if not seen:
            rec.status = "refused"
        self._route_to(rec, best)
        return rec

    def _route_to(self, rec: Recommendation, node: str) -> None:
        ch = self.planner.chambers.get(node)
        if ch is None:
            return
        travel = self.planner.travel_minutes("van").get(ch.road_node)
        if travel is None:
            return
        rec.minutes = {"travel": round(travel, 1), "setup": 0.0, "work": 0.0,
                       "total": round(travel, 1)}
        rec.route_nodes = self.planner.roads.route(self.planner.depot_node, ch.road_node, "van")
        if rec.deadline_min is not None:
            rec.urgency, slack = _urgency(rec.deadline_min, travel)
            rec.start_by_min = None if slack is None else round(slack, 0)
        else:
            rec.urgency = "routine: nothing in the forecast horizon becomes critical"


def merge_worklist(confirmed: dict | None, preventive: list[dict]) -> dict:
    """One work list from a confirmed incident and the forecast's preventive items.

    This is where a prediction hands over to a confirmed fault. A preventive
    visit to a pipe that is now on a confirmed incident's shortlist is not sent
    twice: it is marked superseded, and the clearance takes its place at the top.
    Preventive items elsewhere keep their own deadlines.
    """
    items: list[dict] = []
    overlap: list[str] = []
    claimed = set()
    if confirmed:
        claimed = set(confirmed.get("covers") or []) | set(confirmed.get("targets") or [])
    for p in preventive:
        hit = sorted(set(p.get("targets") or []) & claimed)
        if confirmed and hit:
            overlap += hit
            items.append(dict(p) | {
                "status": "superseded", "superseded_by": confirmed["id"],
                "note": (f"{', '.join(hit)} is now on a confirmed incident's shortlist; the "
                         "preventive visit becomes the clearance and is not sent separately")})
        else:
            items.append(dict(p))
    live = [x for x in items if x.get("status") != "superseded"]
    live.sort(key=lambda r: (r.get("start_by_min") is None, r.get("start_by_min") or 0))
    head = [dict(confirmed) | {"supersedes": [x["id"] for x in items
                                                if x.get("status") == "superseded"]}] if confirmed else []
    return {"items": head + live + [x for x in items if x.get("status") == "superseded"],
            "transition": bool(overlap), "overlap": sorted(set(overlap)),
            "confirmed": confirmed["id"] if confirmed else None}
