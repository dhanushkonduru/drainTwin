"""The life of an incident, from the first reading over the line to its close.

:mod:`draintwin.live` decides, tick by tick, whether the evidence is over the
threshold and what the gate makes of it. This module names the state that
leaves the incident in and keeps the record of how it got there:

``normal``      no incident open; dry or storm weather within the noise
``anomaly``     over the threshold, not yet for long enough to open an incident
``evaluating``  an incident is open and the gate has not asserted
``asserted``    the gate asserted a blockage while the evidence holds
``persistent``  asserted, and the evidence has gone quiet because the rain has
                stopped; a blockage does not clear when it stops raining, so the
                incident and its plan stay in force
``verifying``   a crew has reported work; the system is waiting for a storm
                that can tell a cleared pipe from a blocked one
``resolved``    verification passed: the post-work evidence matches the
                repaired twin better than the still-blocked one
``dismissed``   the evidence fell back without the gate ever asserting

A failed verification returns the incident to ``asserted`` with the reason,
because the fault is still there or was never where the crew went.
"""

from __future__ import annotations

from dataclasses import dataclass, field

NORMAL = "normal"
ANOMALY = "anomaly"
EVALUATING = "evaluating"
ASSERTED = "asserted"
PERSISTENT = "persistent"
VERIFYING = "verifying"
RESOLVED = "resolved"
DISMISSED = "dismissed"

STATES = (NORMAL, ANOMALY, EVALUATING, ASSERTED, PERSISTENT, VERIFYING, RESOLVED, DISMISSED)

# which moves are allowed, so a bug that jumps a state shows up in the tests
ALLOWED = {
    NORMAL: {ANOMALY, EVALUATING},
    ANOMALY: {NORMAL, EVALUATING},
    EVALUATING: {ASSERTED, DISMISSED},
    ASSERTED: {PERSISTENT, VERIFYING},
    PERSISTENT: {ASSERTED, VERIFYING},
    VERIFYING: {RESOLVED, ASSERTED, VERIFYING},
    RESOLVED: {NORMAL, ANOMALY, EVALUATING},
    DISMISSED: {NORMAL, ANOMALY, EVALUATING},
}


@dataclass
class Intervention:
    tick: int
    at: str
    chamber: str
    tool: str
    covers: list[str]
    note: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class Event:
    tick: int
    at: str
    to: str
    reason: str

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class Lifecycle:
    state: str
    since_tick: int | None
    since: str | None
    events: list[Event] = field(default_factory=list)
    intervention: Intervention | None = None
    verification: dict | None = None

    def to_dict(self) -> dict:
        return {"state": self.state, "since_tick": self.since_tick, "since": self.since,
                "events": [e.to_dict() for e in self.events],
                "intervention": self.intervention.to_dict() if self.intervention else None,
                "verification": self.verification}


def valid_path(events: list[Event]) -> bool:
    """Every consecutive pair of states is an allowed move."""
    prev = NORMAL
    for e in events:
        if e.to != prev and e.to not in ALLOWED.get(prev, set()):
            return False
        prev = e.to
    return True


def derive(i: int, state_at: list[str], episodes: list[dict], stamp,
           interventions: list[Intervention], verification_of) -> Lifecycle:
    """Replay the record up to tick ``i`` and say where the incident stands.

    ``state_at`` is the engine's per-tick evidence state (dry, storm, anomaly,
    alarm). ``episodes`` are the engine's alarm stretches with, for each, the
    tick at which the gate first asserted or None. ``verification_of`` returns
    the verification result for an intervention as of tick ``i``, or None while
    it is still being computed.
    """
    events: list[Event] = []

    def go(tick: int, to: str, reason: str) -> None:
        if events and events[-1].to == to:
            return
        events.append(Event(tick, stamp(tick), to, reason))

    open_asserted: dict | None = None
    done: set[int] = set()
    for ep in episodes:
        first, last, asserted_at = ep["first"], ep["last"], ep.get("asserted_at")
        if first > i:
            break
        # the anomaly that preceded the alarm, if any is visible
        a = first
        while a - 1 >= 0 and state_at[a - 1] == "anomaly":
            a -= 1
        if a < first and (not events or events[-1].to in (NORMAL, DISMISSED, RESOLVED)):
            go(a, ANOMALY, "evidence over the threshold")
        if open_asserted is not None:
            # a new alarm while an asserted incident is still open is the same
            # fault showing itself again in the next storm
            go(first, ASSERTED, "the evidence has returned with the next storm")
            if asserted_at is None:
                asserted_at = first
        else:
            go(first, EVALUATING, "over the threshold long enough to open an incident")
        if asserted_at is not None and asserted_at <= i:
            go(asserted_at, ASSERTED, "the gate asserted a blockage")
            open_asserted = ep
        if last < i:
            if open_asserted is not None:
                go(last + 1, PERSISTENT, "the rain has passed and the evidence gone quiet; "
                   "a blockage does not clear when it stops raining")
            else:
                go(last + 1, DISMISSED, ep.get("reason") or "evidence fell back without "
                   "the gate asserting")
                done.add(first)

        # interventions reported against this incident
        for iv in interventions:
            if open_asserted is None or iv.tick > i or iv.tick < first:
                continue
            nxt = next((e["first"] for e in episodes if e["first"] > first), None)
            if nxt is not None and iv.tick >= nxt:
                continue
            go(iv.tick, VERIFYING, f"crew reported {iv.tool.replace('_', ' ')} at {iv.chamber}")
            v = verification_of(iv, i)
            if v is None or v.get("result") in ("pending", "running", None):
                continue
            at = v.get("decided_tick", iv.tick)
            if v["result"] == "pass":
                go(at, RESOLVED, v.get("reason", "verification passed"))
                open_asserted = None
            elif v["result"] == "fail":
                go(at, ASSERTED, "verification failed: " + v.get("reason", ""))
            else:
                go(at, VERIFYING, "verification not attributable: " + v.get("reason", ""))

    cur = state_at[i] if 0 <= i < len(state_at) else "dry"
    last_ev = events[-1] if events else None
    state = last_ev.to if last_ev else NORMAL
    if state in (NORMAL, DISMISSED, RESOLVED) and cur == "anomaly":
        a = i
        while a - 1 >= 0 and state_at[a - 1] == "anomaly":
            a -= 1
        go(a, ANOMALY, "evidence over the threshold")
        state = ANOMALY
    elif state == ANOMALY and cur in ("dry", "storm"):
        go(i, NORMAL, "evidence fell back before an incident opened")
        state = NORMAL
    last_ev = events[-1] if events else None
    iv = next((v for v in reversed(interventions) if v.tick <= i), None)
    ver = verification_of(iv, i) if iv is not None and state in (VERIFYING, RESOLVED, ASSERTED) else None
    return Lifecycle(state, last_ev.tick if last_ev else None, last_ev.at if last_ev else None,
                     events, iv if ver is not None or state == VERIFYING else None, ver)
