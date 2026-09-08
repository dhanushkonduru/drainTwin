"""Residual generation, signature matching and the localisation set.

The output is deliberately not a single pipe. With sparse instrumentation a
fault is only resolvable to a set of pipes, and the size of that set is a
property of the sensor layout rather than of the algorithm. Reporting the set
is what makes the answer usable by someone who knows the network.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import config as C


# --------------------------------------------------------------- residuals


def sigma(baseline: np.ndarray, channel_names: list[str],
          measured: dict[str, float] | None = None,
          instrument: dict[str, float] | None = None) -> np.ndarray:
    """Per-channel standard deviation: instrument noise plus model uncertainty.

    ``measured`` is what calibration found at this city's own structures, and
    overrides the heuristic wherever it exists. Passing a site's values is what
    stops a second city inheriting Bellinge's error levels, which would be a
    quiet and serious mistake: the heuristic is optimistic by an order of
    magnitude at large structures.
    """
    measured_map = C.EMPIRICAL_MODEL_SIGMA if measured is None else measured
    instrument_map = C.SENSOR_SIGMA if instrument is None else instrument
    out = np.zeros(baseline.shape[0])
    for i, name in enumerate(channel_names):
        sensor = instrument_map.get(name, 0.01)
        measured_v = measured_map.get(name)
        if measured_v is not None:
            model = measured_v
        else:
            rng = float(np.nanmax(baseline[i]) - np.nanmin(baseline[i]))
            model = max(C.MODEL_SIGMA_FLOOR, C.MODEL_SIGMA_FRACTION * rng)
        out[i] = float(np.hypot(sensor, model))
    return out


def smooth_rows(a: np.ndarray, k: int) -> np.ndarray:
    """Centred moving average along time.

    A blockage holds a structure at the wrong level for as long as it is there,
    while instrument and model noise does not, so a short average costs almost
    no signal and buys a real reduction in the noise the detector has to beat.
    """
    if k <= 1 or a.shape[1] < k:
        return a
    kern = np.ones(k) / k
    return np.vstack([np.convolve(row, kern, mode="same") for row in a])


def descriptor(observed: np.ndarray, baseline: np.ndarray, sig: np.ndarray,
               mode: str = "peak", smooth: int = 6) -> np.ndarray:
    """Reduce a residual time series to one normalised number per channel."""
    r = smooth_rows(observed - baseline, smooth)
    if mode == "mean":
        d = r.mean(axis=1)
    elif mode == "rms":
        d = np.sign(r.mean(axis=1)) * np.sqrt((r ** 2).mean(axis=1))
    else:  # peak: signed value at the moment of largest deviation
        idx = np.argmax(np.abs(r), axis=1)
        d = r[np.arange(r.shape[0]), idx]
    return d / np.where(sig > 0, sig, 1.0)


def add_noise(series: np.ndarray, channel_names: list[str],
              rng: np.random.Generator, scale: np.ndarray | None = None
              ) -> np.ndarray:
    """Perturb a simulated observation.

    With ``scale`` omitted only instrument noise is added, which flatters the
    detector. Passing the full residual sigma makes the synthetic experiment
    face the same uncertainty the gate claims to allow for, and is what the
    evaluation uses.
    """
    out = series.copy()
    for i, name in enumerate(channel_names):
        sd = float(scale[i]) if scale is not None else C.SENSOR_SIGMA.get(name, 0.01)
        out[i] += rng.normal(0.0, sd, size=out.shape[1])
    return out


def detection_threshold(n_channels: int, n_samples: int, mode: str = "peak",
                        smooth: int = 6, alpha: float = 1e-3,
                        trials: int = 4000, seed: int = 0) -> float:
    """||z|| above which a residual is not plausibly noise.

    Taking a peak over a window inflates the null far above chi-square, so the
    threshold is read off a simulated null for the descriptor and window length
    actually in use rather than assumed.
    """
    rng = np.random.default_rng(seed)
    zero = np.zeros((n_channels, n_samples))
    ones = np.ones(n_channels)
    norms = np.empty(trials)
    for i in range(trials):
        noise = rng.normal(0.0, 1.0, size=(n_channels, n_samples))
        norms[i] = np.linalg.norm(descriptor(noise, zero, ones, mode, smooth))
    return float(np.quantile(norms, 1.0 - alpha))


# ------------------------------------------------------------ the matcher


@dataclass
class Candidate:
    target: str
    similarity: float
    probability: float
    magnitude_ratio: float


@dataclass
class Localisation:
    detected: bool
    energy: float                       # ||z||, in sigma units
    candidates: list[Candidate] = field(default_factory=list)
    credible_set: list[str] = field(default_factory=list)
    credible_mass: float = 0.0
    note: str = ""

    @property
    def top(self) -> str | None:
        return self.candidates[0].target if self.candidates else None

    def probability_of(self, target: str) -> float:
        for c in self.candidates:
            if c.target == target:
                return c.probability
        return 0.0


class SignatureMatcher:
    """Matches an observed residual vector against a precomputed library.

    Direction identifies the location, magnitude identifies the severity, so
    signatures are unit-normalised before comparison and the library needs only
    one severity level per candidate.
    """

    def __init__(self, targets: list[str], signatures: np.ndarray,
                 detect_threshold: float = 3.0, kappa: float = 12.0):
        self.targets = list(targets)
        raw = np.asarray(signatures, dtype=float)
        self.norms = np.linalg.norm(raw, axis=1)
        safe = np.where(self.norms > 0, self.norms, 1.0)[:, None]
        self.unit = raw / safe
        self.detect_threshold = detect_threshold
        self.kappa = kappa

    def observable(self, min_energy: float | None = None) -> np.ndarray:
        """Boolean mask of library entries the sensor set can actually see."""
        thr = self.detect_threshold if min_energy is None else min_energy
        return self.norms >= thr

    def localise(self, z: np.ndarray, credible_mass: float = 0.8,
                 restrict: np.ndarray | None = None) -> Localisation:
        energy = float(np.linalg.norm(z))
        if energy < self.detect_threshold:
            return Localisation(False, energy, note="residual below detection threshold")

        unit = self.unit if restrict is None else self.unit[restrict]
        targets = (self.targets if restrict is None
                   else [t for t, m in zip(self.targets, restrict) if m])
        norms = self.norms if restrict is None else self.norms[restrict]
        if not targets:
            return Localisation(False, energy, note="no observable candidates")

        cos = unit @ (z / energy)
        logits = self.kappa * cos
        logits -= logits.max()
        p = np.exp(logits)
        p /= p.sum()

        order = np.argsort(-p)
        cands = [Candidate(targets[i], float(cos[i]), float(p[i]),
                           float(energy / norms[i]) if norms[i] > 0 else float("nan"))
                 for i in order]

        cum, chosen = 0.0, []
        for c in cands:
            chosen.append(c.target)
            cum += c.probability
            if cum >= credible_mass:
                break
        return Localisation(True, energy, cands, chosen, float(cum))


def build_matcher(library, targets: list[str], mode: str = "peak",
                  detect_threshold: float = 3.0, kappa: float = 12.0,
                  smooth: int = 6) -> tuple[SignatureMatcher, np.ndarray]:
    """Turn a loaded :class:`~draintwin.library.Library` into a matcher."""
    baseline = library.baseline
    sig = sigma(baseline, library.channels)
    rows, kept = [], []
    for t in targets:
        tag = f"{library.regime}__blockage__{t}__{C.LIBRARY_SEVERITY:g}"
        series = library.series(tag)
        if series is None:
            continue
        rows.append(descriptor(series, baseline, sig, mode, smooth))
        kept.append(t)
    return SignatureMatcher(kept, np.vstack(rows), detect_threshold, kappa), sig


def calibrate_credible_mass(matcher: "SignatureMatcher",
                            observations: list[tuple[np.ndarray, str]],
                            target: float = 0.8,
                            restrict: np.ndarray | None = None) -> float:
    """Pick the nominal posterior mass whose sets actually contain the truth.

    A set built to hold 80% of the posterior does not contain the true conduit
    80% of the time, because the posterior is not perfectly calibrated. The
    nominal level is therefore chosen on held-out simulations so that the
    achieved coverage meets the target, in the spirit of conformal prediction.
    """
    grid = np.linspace(0.5, 0.995, 34)
    for q in grid:
        hits, n = 0, 0
        for z, truth in observations:
            loc = matcher.localise(z, credible_mass=float(q), restrict=restrict)
            if not loc.detected:
                continue
            n += 1
            hits += truth in loc.credible_set
        if n and hits / n >= target:
            return float(q)
    return float(grid[-1])


def calibrate_kappa(matcher: SignatureMatcher, observations: list[tuple[np.ndarray, str]],
                    grid: np.ndarray | None = None) -> float:
    """Pick the softmax temperature that maximises held-out log-likelihood.

    Without this the posterior is an arbitrary monotone function of similarity
    and the credible set means nothing.
    """
    grid = np.geomspace(1.0, 200.0, 40) if grid is None else grid
    best, best_ll = matcher.kappa, -np.inf
    for k in grid:
        ll = 0.0
        for z, truth in observations:
            energy = np.linalg.norm(z)
            if energy < matcher.detect_threshold:
                continue
            cos = matcher.unit @ (z / energy)
            logits = k * cos
            logits -= logits.max()
            p = np.exp(logits)
            p /= p.sum()
            try:
                ll += np.log(max(p[matcher.targets.index(truth)], 1e-12))
            except ValueError:
                continue
        if ll > best_ll:
            best_ll, best = ll, float(k)
    matcher.kappa = best
    return best
