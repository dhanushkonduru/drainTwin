"""Matching real instruments to the model, and calibrating what they report.

A utility knows an instrument by a tag and a position. The twin knows a manhole
by a name a modeller invented. Nothing connects the two except geometry, so the
link is made by distance and then checked, rather than typed in.

The harder half is the datum. A level instrument reports depth above some local
reference: a mounting bracket, a weir crest, a surveyed plate. The twin reports
depth above the modelled invert. Those two references are never the same, and
an unnoticed difference between them is a constant offset that a change
detector will read as a permanent fault. So the offset is measured against a
period believed to be healthy, and the spread that remains after removing it is
the real uncertainty the detector has to beat.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .network import Twin
from .site import Site, Sensor

# Link types that carry a flow an instrument could plausibly be measuring.
FLOW_LINKS = ("PUMP", "ORIFICE", "WEIR", "OUTLET", "CONDUIT")


# ------------------------------------------------------------- matching


@dataclass
class Match:
    sensor: str
    node: str
    distance_m: float
    channel: str          # the node or link the channel actually reads
    kind: str
    note: str = ""


def match_to_model(site: Site, twin: Twin, tolerance_m: float | None = None
                   ) -> list[Match]:
    """Attach every sensor to the model asset it is standing in.

    A level instrument reads the manhole it sits in. A flow instrument at a
    pumping station reads a link, not a node, so the nearest manhole is found
    first and the pump attached to it is what the channel becomes.
    """
    from .site import MATCH_TOLERANCE_M
    tol = MATCH_TOLERANCE_M if tolerance_m is None else tolerance_m

    placed = [n for n in twin.nodes.values() if not math.isnan(n.x)]
    if not placed:
        raise ValueError("the model has no node coordinates to match against")
    names = [n.name for n in placed]
    xs = np.array([n.x for n in placed])
    ys = np.array([n.y for n in placed])

    out: list[Match] = []
    for s in site.sensors:
        if s.kind == "rain":
            s.note = "rain gauge; an input to the model, not a diagnostic channel"
            continue
        if s.node and s.lat is None:
            out.append(Match(s.name, s.node, 0.0, s.node, s.kind, "given by name"))
            continue
        if s.lat is None or s.lon is None:
            s.note = "no position and no node name; cannot be placed"
            continue

        x, y = site.frame.to_xy(s.lon, s.lat)
        d = np.hypot(xs - x, ys - y)
        i = int(np.argmin(d))
        node, dist = names[i], float(d[i])

        channel, note = node, ""
        if s.kind == "flow":
            link = _flow_link_at(twin, node)
            if link is None:
                note = f"no pump or weir at {node}; read as a level instead"
                s.kind = "level"
            else:
                channel = link
                note = f"reads link {link} at manhole {node}"

        s.node = channel
        s.match_m = round(dist, 1)
        if dist > tol:
            note = (note + "; " if note else "") + "beyond match tolerance"
        s.note = note
        out.append(Match(s.name, node, round(dist, 1), channel, s.kind, note))
    return out


def _flow_link_at(twin: Twin, node: str) -> str | None:
    """A pumped or controlled link touching this manhole, preferring pumps."""
    touching = [l for l in twin.links.values() if l.us == node or l.ds == node]
    for kind in FLOW_LINKS:
        for l in touching:
            if l.kind == kind:
                return l.name
    return None


def seed_datums_from_model(site: Site, twin: Twin) -> int:
    """Give every unset level sensor the modelled invert as a first datum.

    This is a starting point, not an answer. It is right to within however far
    the instrument sits above the invert and however wrong the surveyed invert
    is, which is exactly the error :func:`calibrate` then measures away. Its
    value is that a site becomes runnable before any observation exists.
    """
    n = 0
    for s in site.sensors:
        if s.kind != "level" or not s.matched or s.zero_source != "unset":
            continue
        node = twin.nodes.get(s.node)
        if node is None:
            continue
        s.zero = round(node.invert, 3)
        s.zero_source = "model_invert"
        n += 1
    return n


# ---------------------------------------------------------- calibration


@dataclass
class Calibration:
    channel: str
    offset: float          # what to subtract from the reading, m
    spread: float          # sd of twin minus observation once the offset is gone
    n: int
    coverage: float        # fraction of the window with a usable reading
    note: str = ""

    def to_dict(self) -> dict:
        return {"channel": self.channel, "offset": round(self.offset, 3),
                "spread": round(self.spread, 3), "samples": self.n,
                "coverage": round(self.coverage, 3), "note": self.note}


def calibrate(observed: np.ndarray, simulated: np.ndarray, channel: str,
              min_coverage: float = 0.5) -> Calibration | None:
    """Measure the standing offset and the residual spread over a healthy window.

    The offset is taken as a median rather than a mean, so a few hours of a
    stuck instrument do not move it. The spread is taken after the offset is
    removed, because what a detector has to clear is the width of the noise and
    not the height of a constant bias.
    """
    obs = np.asarray(observed, dtype=float)
    sim = np.asarray(simulated, dtype=float)
    n = min(obs.size, sim.size)
    if n == 0:
        return None
    obs, sim = obs[:n], sim[:n]

    good = np.isfinite(obs) & np.isfinite(sim)
    coverage = float(good.sum()) / n
    if good.sum() < 10 or coverage < min_coverage:
        return Calibration(channel, 0.0, float("nan"), int(good.sum()), coverage,
                           "too little overlapping data to calibrate")

    diff = obs[good] - sim[good]
    offset = float(np.median(diff))
    spread = float(np.std(diff - offset))
    note = ""
    if spread > 0.5:
        note = "twin and instrument disagree strongly; treat detections here with care"
    elif np.isclose(spread, 0.0):
        note = "no variation in the window; the instrument may be frozen"
    return Calibration(channel, offset, spread, int(good.sum()), coverage, note)


def apply_calibration(site: Site, cals: dict[str, Calibration]) -> list[str]:
    """Write measured bias and spread back onto the site's sensors.

    The bias is recorded, not absorbed into the datum. Folding it in would
    centre the residuals just as well and would also erase the evidence that
    the twin is half a metre out at a particular structure, which is the single
    most useful thing calibration discovers.
    """
    touched = []
    for s in site.sensors:
        c = cals.get(s.node)
        if c is None or not np.isfinite(c.spread):
            continue
        s.bias = round(float(c.offset), 3)
        s.sigma = round(float(c.spread), 3)
        if c.note:
            s.note = c.note
        touched.append(s.node)
    return touched


def worst_biases(site: Site, n: int = 5) -> list[tuple[str, float]]:
    """Structures where the twin disagrees most with reality, largest first.

    Worth printing after any calibration. A large bias is not a fault and will
    not raise an alarm, but it is a statement about where the model should not
    be trusted to predict an absolute level.
    """
    rows = [(s.node, s.bias) for s in site.sensors if s.bias is not None]
    return sorted(rows, key=lambda r: -abs(r[1]))[:n]


def resolvable(site: Site) -> tuple[bool, str]:
    """Can this site support localisation at all, before anything is simulated?

    Three channels is the floor: with fewer the residual has no direction for a
    signature to be compared against, only a magnitude, and every candidate
    pipe looks identical.
    """
    n = len(site.channels)
    if n < 3:
        return False, (f"{n} usable channels. Localisation compares the "
                       "direction of a response across channels, which needs "
                       "at least three.")
    return True, f"{n} channels: {len(site.level_sensors)} level, {len(site.flow_sensors)} flow"
