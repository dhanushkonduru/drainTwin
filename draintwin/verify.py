"""Counterfactual verification of an intervention.

Comparing flow before and after cleaning credits the intervention with whatever
else changed. This module compares the observed post-work behaviour against two
simulations instead: the twin with the fault still in place, and the twin with
it removed. Channels the fault could not have touched act as negative controls.

Verification is gated in the same way diagnosis is. If the window after the
work contains no hydraulic event large enough to tell the two simulations
apart, the honest verdict is that verification is pending.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

PASS = "pass"
FAIL = "fail"
PENDING = "pending"
INVALID = "invalid"


@dataclass
class Verification:
    result: str
    reason: str
    discriminability: float = 0.0     # how far apart the two twins are, in sigma
    distance_to_repaired: float = 0.0
    distance_to_still_faulty: float = 0.0
    control_drift: float = 0.0
    affected_channels: list[str] = field(default_factory=list)
    control_channels: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def split_channels(signature: np.ndarray, channel_names: list[str],
                   affected_sigma: float = 2.0, control_sigma: float = 0.3
                   ) -> tuple[list[int], list[int]]:
    """Channels the fault moved, and channels it provably did not."""
    mag = np.abs(signature)
    affected = [i for i in range(len(channel_names)) if mag[i] >= affected_sigma]
    control = [i for i in range(len(channel_names)) if mag[i] <= control_sigma]
    return affected, control


def verify(observed: np.ndarray, repaired: np.ndarray, still_faulty: np.ndarray,
           sigma: np.ndarray, signature: np.ndarray, channel_names: list[str],
           min_discriminability: float = 3.0,
           control_tolerance: float = 2.5) -> Verification:
    """Compare an observed post-intervention window against both counterfactuals.

    ``repaired`` and ``still_faulty`` are twin runs over the same window, driven
    by the same rainfall as the observation.
    """
    affected, control = split_channels(signature, channel_names)
    if not affected:
        return Verification(INVALID, "the fault has no channel it measurably moved",
                            affected_channels=[], control_channels=[])

    def dist(a: np.ndarray, b: np.ndarray, rows: list[int]) -> float:
        if not rows:
            return 0.0
        d = (a[rows] - b[rows]) / sigma[rows, None]
        return float(np.sqrt((d ** 2).mean(axis=1)).mean())

    discrim = dist(repaired, still_faulty, affected)
    to_repaired = dist(observed, repaired, affected)
    to_faulty = dist(observed, still_faulty, affected)
    control_drift = dist(observed, repaired, control)

    out = Verification(
        PENDING, "", round(discrim, 2), round(to_repaired, 2), round(to_faulty, 2),
        round(control_drift, 2),
        [channel_names[i] for i in affected], [channel_names[i] for i in control])

    if discrim < min_discriminability:
        out.result = PENDING
        out.reason = (
            f"the two counterfactuals differ by only {discrim:.1f} sigma over this "
            f"window, so the observation cannot separate them; awaiting a qualifying "
            f"hydraulic event")
        return out

    if control_drift > control_tolerance:
        out.result = INVALID
        out.reason = (
            f"control channels moved by {control_drift:.1f} sigma, so something other "
            f"than the intervention changed and the comparison is not attributable")
        return out

    if to_repaired < to_faulty:
        out.result = PASS
        out.reason = (
            f"observed behaviour sits {to_repaired:.1f} sigma from the repaired twin "
            f"and {to_faulty:.1f} from the still-faulty one, with controls flat")
    else:
        out.result = FAIL
        out.reason = (
            f"observed behaviour still matches the faulty twin ({to_faulty:.1f} sigma) "
            f"better than the repaired one ({to_repaired:.1f}); the fault is not cleared "
            f"or was not where we thought")
    return out
