"""Twin-predicted safety window for working in a chamber.

People are killed in sewers by gas and by sudden inflow. The twin already
computes how fast a chamber fills under a given rainfall forecast, so the
window during which entry is defensible is a quantity the system can state and
revoke rather than a judgement left to the crew at the cover.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Depth of flow in the chamber at which work must stop, and the rate of rise
# that means the crew should already be out before that depth is reached.
UNSAFE_DEPTH_M = 0.5
UNSAFE_RATE_M_PER_MIN = 0.02
EVACUATION_MINUTES = 15.0


@dataclass
class SafetyWindow:
    chamber: str
    entry_allowed: bool
    minutes_available: float
    limiting: str
    peak_depth_m: float
    max_rate_m_per_min: float
    note: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def window(chamber: str, depth_series: np.ndarray, times_min: np.ndarray,
           start_index: int = 0, unsafe_depth: float = UNSAFE_DEPTH_M,
           unsafe_rate: float = UNSAFE_RATE_M_PER_MIN,
           evacuation: float = EVACUATION_MINUTES) -> SafetyWindow:
    """Minutes of safe working time from ``start_index`` in a forecast run."""
    d = np.asarray(depth_series, dtype=float)[start_index:]
    t = np.asarray(times_min, dtype=float)[start_index:]
    if d.size < 2:
        return SafetyWindow(chamber, False, 0.0, "no forecast", 0.0, 0.0,
                            "no predicted level series for this chamber")

    t0 = t[0]
    dt = np.diff(t)
    rate = np.diff(d) / np.where(dt > 0, dt, 1.0)

    if d[0] >= unsafe_depth:
        return SafetyWindow(chamber, False, 0.0, "already surcharged",
                            float(d.max()), float(np.abs(rate).max()),
                            f"chamber already holds {d[0]:.2f} m of water")

    depth_hit = np.argmax(d >= unsafe_depth) if (d >= unsafe_depth).any() else None
    rate_hit = np.argmax(rate >= unsafe_rate) if (rate >= unsafe_rate).any() else None

    limits: list[tuple[float, str]] = []
    if depth_hit is not None:
        limits.append((float(t[depth_hit] - t0), "predicted surcharge"))
    if rate_hit is not None:
        limits.append((float(t[rate_hit] - t0), "predicted rate of rise"))

    if not limits:
        return SafetyWindow(chamber, True, float(t[-1] - t0), "end of forecast",
                            float(d.max()), float(rate.max() if rate.size else 0.0),
                            "no unsafe level predicted within the forecast horizon")

    raw, limiting = min(limits, key=lambda kv: kv[0])
    available = max(0.0, raw - evacuation)
    return SafetyWindow(
        chamber, available > 0.0, round(available, 1), limiting,
        float(d.max()), float(rate.max() if rate.size else 0.0),
        f"{limiting} at +{raw:.0f} min, less {evacuation:.0f} min to evacuate")


def gate_plan(plan_confined: bool, sw: SafetyWindow, work_minutes: float) -> tuple[bool, str]:
    """Would this plan be allowed to proceed as scheduled?"""
    if not plan_confined:
        return True, "no entry required"
    if not sw.entry_allowed:
        return False, f"entry refused: {sw.note}"
    if work_minutes > sw.minutes_available:
        return False, (f"entry refused: {work_minutes:.0f} min of work exceeds the "
                       f"{sw.minutes_available:.0f} min safe window")
    return True, (f"entry permitted, {sw.minutes_available:.0f} min window, "
                  f"limited by {sw.limiting}")
