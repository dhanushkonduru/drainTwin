"""The evidence gate.

Nothing here decides where a blockage is. It decides whether the evidence is
good enough to say so out loud, by making the blockage hypothesis compete
against the explanations that most often masquerade as one: a faulty
instrument, a rainfall input that is wrong, and a model that simply needs
recalibrating.

The gate has a fourth verdict that most systems lack. When the evidence names a
set of pipes rather than one, and a single trip can cover that whole set, the
ambiguity does not matter operationally and the gate passes anyway. Diagnosis
and access are decided together.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .localize import Localisation

ASSERT = "assert"
INSUFFICIENT = "insufficient"
NO_FAULT = "no_fault"


@dataclass
class Hypothesis:
    name: str
    kind: str                 # blockage | sensor | rainfall | calibration
    similarity: float
    note: str = ""


@dataclass
class Verdict:
    decision: str
    reason: str
    hypotheses: list[Hypothesis] = field(default_factory=list)
    margin: float = 0.0
    concentration: float = 0.0
    coverable: bool = False
    requested_evidence: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = dict(self.__dict__)
        d["hypotheses"] = [h.__dict__ for h in self.hypotheses]
        return d


def single_channel_share(z: np.ndarray) -> float:
    """Fraction of residual energy carried by the single largest channel."""
    energy = float(np.linalg.norm(z))
    if energy <= 0:
        return 0.0
    return float(np.max(np.abs(z)) / energy)


def explained_by_one_channel(z: np.ndarray, threshold_minus_one: float) -> bool:
    """Does the residual collapse into noise once one instrument is set aside?

    A real blockage moves several hydraulically connected channels together, so
    removing any single one leaves the rest still anomalous. A drifting or stuck
    instrument does not: drop it and nothing remains. This is a stronger test
    than the share of energy in the largest channel, which a noisy but genuine
    fault can also fail.
    """
    if z.size < 2:
        return True
    order = np.argsort(-np.abs(z))
    rest = np.delete(z, order[0])
    return bool(np.linalg.norm(rest) < threshold_minus_one)


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    if na == 0 or nb == 0:
        return 0.0
    return float(a @ b / (na * nb))


class EvidenceGate:
    def __init__(self, alternatives: dict[str, np.ndarray],
                 min_margin: float = 0.08,
                 min_top_probability: float = 0.45,
                 sensor_share_threshold: float = 0.88,
                 threshold_minus_one: float | None = None):
        """``alternatives`` maps a non-blockage hypothesis name to its signature.

        ``threshold_minus_one`` is the detection threshold for one fewer
        channel, used to ask whether a single instrument accounts for the whole
        residual.
        """
        self.alternatives = alternatives
        self.min_margin = min_margin
        self.min_top_probability = min_top_probability
        self.sensor_share_threshold = sensor_share_threshold
        self.threshold_minus_one = threshold_minus_one

    def evaluate(self, z: np.ndarray, loc: Localisation,
                 coverable: bool = False,
                 covered_mass: float = 0.0) -> Verdict:
        if not loc.detected:
            return Verdict(NO_FAULT, "residual is within the noise of the twin",
                           concentration=0.0)

        hyps: list[Hypothesis] = []
        best_blockage = loc.candidates[0]
        hyps.append(Hypothesis(best_blockage.target, "blockage",
                               best_blockage.similarity,
                               f"posterior {best_blockage.probability:.2f}"))

        share = single_channel_share(z)
        one_channel = (self.threshold_minus_one is not None
                       and explained_by_one_channel(z, self.threshold_minus_one))
        if one_channel:
            # a residual that vanishes when one instrument is set aside is that
            # instrument, and outranks any blockage that happens to look similar
            hyps.append(Hypothesis("single instrument", "sensor", 1.0,
                                   "setting one channel aside leaves no anomaly"))
        elif share >= self.sensor_share_threshold:
            hyps.append(Hypothesis("single instrument", "sensor", float(share),
                                   f"{share:.0%} of the residual sits in one channel"))

        for name, sig in self.alternatives.items():
            kind = "rainfall" if name.startswith("rain") else "calibration"
            hyps.append(Hypothesis(name, kind, cosine(z, sig)))

        hyps.sort(key=lambda h: -h.similarity)
        best_other = next((h for h in hyps if h.kind != "blockage"), None)
        margin = best_blockage.similarity - (best_other.similarity if best_other else 0.0)

        top_p = best_blockage.probability
        verdict = Verdict(ASSERT, "", hyps, round(margin, 3), round(top_p, 3),
                          coverable)

        if best_other is not None and margin < self.min_margin:
            verdict.decision = INSUFFICIENT
            verdict.reason = (
                f"a blockage at {best_blockage.target} explains the evidence no better "
                f"than {best_other.name} ({best_blockage.similarity:.2f} against "
                f"{best_other.similarity:.2f})")
            verdict.requested_evidence = _requests(best_other)
            return verdict

        if top_p < self.min_top_probability and not (coverable and covered_mass >= 0.8):
            verdict.decision = INSUFFICIENT
            verdict.reason = (
                f"the evidence names {len(loc.credible_set)} pipes and no single trip "
                f"covers them, leading candidate at {top_p:.0%}")
            verdict.requested_evidence = [
                "camera inspection from a chamber covering the credible set",
                "a temporary level logger between the candidates",
            ]
            return verdict

        if top_p < self.min_top_probability:
            verdict.reason = (
                f"leading candidate at {top_p:.0%}, but one trip covers "
                f"{covered_mass:.0%} of the credible set, so the ambiguity does not "
                f"change what the crew does")
        else:
            verdict.reason = (
                f"blockage at {best_blockage.target} outscores the best alternative "
                f"by {margin:.2f} and holds {top_p:.0%} of the posterior")
        return verdict


def _requests(alt: Hypothesis) -> list[str]:
    if alt.kind == "sensor":
        return ["a field check or a second instrument at the affected structure"]
    if alt.kind == "rainfall":
        return ["radar rainfall over the catchment for the event window",
                "a check of the rain gauge against its neighbours"]
    return ["recalibration of the district against the last dry-weather week",
            "a survey check of invert levels on the suspect reach"]
