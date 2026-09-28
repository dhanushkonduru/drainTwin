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


# ------------------------------------------------------------ entry check
#
# The window above answers "how long from now". A crew is not in the chamber
# now: it is on the road, then setting up. The check below asks the question
# at the moment someone would actually go down, against the worst member of a
# forecast ensemble rather than a single run, and lists every reason a plan
# fails instead of the first one. It is decision support placed in front of a
# statutory confined-space procedure (permit, gas monitoring, rescue plan),
# never a substitute for one; gas is not modelled at all.

DISCLAIMER = ("Decision support only. It bounds the hydraulic hazard the twin can "
              "predict and does not replace the statutory confined-space procedure: "
              "permit to work, atmospheric testing, rescue plan and standby person. "
              "Gas is not modelled.")


@dataclass
class EntryCheck:
    chamber: str
    entry_required: bool
    basis: str                        # what the depth series is: forecast envelope, hindcast
    arrival_min: float                # minutes from now until work would start
    work_min: float
    evacuation_min: float
    horizon_min: float                # how far the depth series reaches
    depth_at_arrival_m: float | None
    peak_depth_m: float | None
    max_rate_m_per_min: float | None
    window_min: float                 # safe minutes from arrival, less evacuation
    limiting: str
    allowed: bool
    reasons: list[str]
    checks: list[dict]
    disclaimer: str = DISCLAIMER

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def verify_entry(chamber: str, depth_series: np.ndarray | None, times_min: np.ndarray | None,
                 arrival_min: float, work_min: float, entry_required: bool,
                 basis: str, rim_depth_m: float | None = None,
                 unsafe_depth: float = UNSAFE_DEPTH_M,
                 unsafe_rate: float = UNSAFE_RATE_M_PER_MIN,
                 evacuation: float = EVACUATION_MINUTES) -> EntryCheck:
    """May this plan proceed at the chamber it names, from the moment work starts?

    ``depth_series`` is the depth at the chamber over ``times_min`` measured
    from now. For an ensemble pass its upper envelope, so the check holds for
    the worst member. A plan with no entry is still refused if the chamber is
    predicted to be spilling at the cover when the crew arrives.
    """
    checks: list[dict] = []
    reasons: list[str] = []

    def check(name: str, ok: bool, detail: str) -> bool:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            reasons.append(detail)
        return ok

    if depth_series is None or times_min is None or len(depth_series) < 2:
        check("prediction available", False,
              f"no predicted level series for {chamber}; entry cannot be cleared blind")
        return EntryCheck(chamber, entry_required, basis, arrival_min, work_min, evacuation,
                          0.0, None, None, None, 0.0, "no prediction", False, reasons, checks)

    d = np.asarray(depth_series, dtype=float)
    t = np.asarray(times_min, dtype=float)
    horizon = float(t[-1])
    need = arrival_min + work_min + (evacuation if entry_required else 0.0)
    check("prediction reaches the end of the work", horizon >= need,
          f"the prediction runs to +{horizon:.0f} min but the work would end at "
          f"+{need:.0f} min" if horizon < need else
          f"prediction covers the work (to +{horizon:.0f} min, work ends +{need:.0f})")

    k = int(np.searchsorted(t, arrival_min, side="left"))
    k = min(k, len(t) - 1)
    d_arr = float(d[k])
    tail_d, tail_t = d[k:], t[k:]
    rate = np.diff(tail_d) / np.maximum(np.diff(tail_t), 1e-9) if tail_d.size > 1 else np.zeros(1)
    peak = float(tail_d.max())
    max_rate = float(rate.max()) if rate.size else 0.0

    if rim_depth_m is not None and rim_depth_m > 0:
        check("not spilling at the cover on arrival", d_arr < rim_depth_m - 0.05,
              f"water is predicted at the cover ({d_arr:.2f} m of {rim_depth_m:.2f} m) "
              "when the crew arrives; no work at this chamber"
              if d_arr >= rim_depth_m - 0.05 else
              f"{rim_depth_m - d_arr:.2f} m below the cover on arrival")

    limiting, window = "end of prediction", float(tail_t[-1] - tail_t[0])
    if entry_required:
        check("depth on arrival below the entry limit", d_arr < unsafe_depth,
              f"{d_arr:.2f} m of water predicted on arrival, over the {unsafe_depth:.2f} m limit"
              if d_arr >= unsafe_depth else
              f"{d_arr:.2f} m on arrival, under the {unsafe_depth:.2f} m limit")
        sw = window_fn(chamber, tail_d, tail_t - tail_t[0], unsafe_depth=unsafe_depth,
                       unsafe_rate=unsafe_rate, evacuation=evacuation)
        window, limiting = sw.minutes_available, sw.limiting
        check("rate of rise under the limit before work ends",
              not (sw.limiting == "predicted rate of rise" and window < work_min),
              f"level predicted to rise faster than {unsafe_rate * 60:.1f} m/h within "
              f"the work period" if (sw.limiting == "predicted rate of rise"
                                     and window < work_min) else
              f"peak rise {max_rate * 60:.2f} m/h")
        check("work fits inside the safe window less evacuation", window >= work_min,
              f"{work_min:.0f} min of work does not fit the {window:.0f} min safe window "
              f"({limiting}, {evacuation:.0f} min kept for evacuation)"
              if window < work_min else
              f"{window:.0f} min available after {evacuation:.0f} min evacuation allowance, "
              f"{work_min:.0f} needed")
    allowed = all(c["ok"] for c in checks)
    return EntryCheck(chamber, entry_required, basis, round(arrival_min, 1), round(work_min, 1),
                      evacuation, round(horizon, 1), round(d_arr, 3), round(peak, 3),
                      round(max_rate, 4), round(window, 1), limiting, allowed, reasons, checks)


window_fn = window
