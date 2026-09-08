"""Physical fault injection into a SWMM model.

Four fault families are supported, chosen because they are the ones a residual
pattern most often confuses with each other:

``blockage``      loss of effective cross-section in one conduit
``sensor_drift``  a level sensor reading offset by a constant
``sensor_stuck``  a level sensor frozen at its last value
``roughness``     a calibration error, not a physical fault at all
``rain_scf``      a rainfall input that is wrong, which is not a fault either

The last two families exist so the evidence gate has something to be wrong
about. A system that can only hypothesise blockages will always find one.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .inp import InpFile
from .network import Twin

MAX_LOCAL_LOSS = 10.0


@dataclass(frozen=True)
class Fault:
    kind: str                     # blockage | sensor_drift | sensor_stuck | roughness | none
    target: str = ""              # conduit or sensor name
    severity: float = 0.0         # blockage fraction B, drift in m, roughness multiplier
    meta: dict = field(default_factory=dict)

    @property
    def label(self) -> str:
        if self.kind == "none":
            return "none"
        return f"{self.kind}:{self.target}@{self.severity:g}"


def blockage_geometry(shape: str, geom1: float, geom2: float, b: float) -> tuple[float, float]:
    """Scale a cross-section so the flow area drops by exactly the fraction ``b``."""
    s = math.sqrt(max(1e-4, 1.0 - b))
    if shape in ("RECT_CLOSED", "RECT_OPEN", "TRAPEZOIDAL", "PARABOLIC"):
        return geom1 * s, geom2 * s
    return geom1 * s, geom2


def local_loss(b: float) -> float:
    """Borda-Carnot expansion loss downstream of the constriction."""
    if b <= 0:
        return 0.0
    k = (b / max(1e-3, 1.0 - b)) ** 2
    return float(min(k, MAX_LOCAL_LOSS))


def apply(inp: InpFile, twin: Twin, fault: Fault) -> InpFile:
    """Return the input file with the fault applied. Mutates and returns ``inp``."""
    if fault.kind in ("none", "sensor_drift", "sensor_stuck"):
        # sensor faults are applied to the observation, not to the physics
        return inp

    if fault.kind == "blockage":
        link = twin.links[fault.target]
        g1, g2 = blockage_geometry(link.shape, link.geom1, link.geom2, fault.severity)
        row = inp.get_row("XSECTIONS", fault.target)
        if row is None:
            raise KeyError(f"no XSECTIONS row for {fault.target}")
        row = list(row)
        while len(row) < 7:
            row.append("0")
        row[2] = f"{g1:.6g}"
        # For CUSTOM and IRREGULAR sections Geom2 names a shape curve, not a
        # dimension, so it must be carried through untouched.
        if link.shape in ("RECT_CLOSED", "RECT_OPEN", "TRAPEZOIDAL", "PARABOLIC"):
            row[3] = f"{g2:.6g}"
        inp.set_row("XSECTIONS", fault.target, row)

        k = local_loss(fault.severity)
        loss = inp.get_row("LOSSES", fault.target)
        if loss is None:
            inp.set_row("LOSSES", fault.target,
                        [fault.target, "0", "0", f"{k:.4g}", "NO", "0"])
        else:
            loss = list(loss)
            while len(loss) < 6:
                loss.append("0")
            loss[3] = f"{max(k, float(loss[3] or 0)):.4g}"
            inp.set_row("LOSSES", fault.target, loss)
        return inp

    if fault.kind == "rain_scf":
        # the rainfall driving the twin is wrong by a constant factor
        for row in inp.rows("RAINGAGES"):
            new = list(row)
            while len(new) < 4:
                new.append("1")
            new[3] = f"{float(new[3]) * fault.severity:.4g}"
            inp.set_row("RAINGAGES", row[0], new)
        return inp

    if fault.kind == "roughness":
        # a whole-district calibration error, applied as a multiplier on Manning n
        prefix = fault.target
        for row in inp.rows("CONDUITS"):
            if not row[0].startswith(prefix):
                continue
            new = list(row)
            new[4] = f"{float(row[4]) * fault.severity:.6g}"
            inp.set_row("CONDUITS", row[0], new)
        return inp

    raise ValueError(f"unknown fault kind {fault.kind!r}")


def apply_sensor_fault(series: np.ndarray, fault: Fault, rng: np.random.Generator) -> np.ndarray:
    """Corrupt one observed channel. Physical faults leave the series untouched."""
    if fault.kind == "sensor_drift":
        ramp = np.linspace(0.0, 1.0, series.size)
        return series + fault.severity * ramp
    if fault.kind == "sensor_stuck":
        freeze = int(series.size * fault.meta.get("from_frac", 0.35))
        out = series.copy()
        out[freeze:] = out[freeze] if freeze < out.size else out[-1]
        return out
    return series


def candidate_conduits(twin: Twin, prefix: str, min_length: float = 8.0,
                       min_diameter: float = 0.15,
                       shapes: tuple[str, ...] = ("CIRCULAR", "RECT_CLOSED", "CUSTOM"),
                       ) -> list[str]:
    """Conduits in a district that a blockage can meaningfully sit in."""
    out = []
    for link in twin.district(prefix):
        if link.length < min_length or link.geom1 < min_diameter:
            continue
        if link.shape not in shapes:
            continue
        out.append(link.name)
    return sorted(out)
