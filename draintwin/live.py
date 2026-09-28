"""Detection on a moving clock.

Everything else in the library answers a question about one storm, handed over
as a finished window. A control room does not get finished windows. Readings
arrive every five minutes and the question is asked again each time: given the
last twelve hours, is the network behaving like the twin says a healthy one
would?

This module asks that question tick by tick. It adds nothing to the
statistics. The residual, the descriptor, the threshold, the matcher, the gate
and the access planner are the same objects the evaluation measured, applied
to a trailing window instead of a fixed one, so a verdict seen live is the
verdict the evaluation would have given for the same twelve hours.

It changes one thing, and only for recorded data. The published threshold is
read off a null of white noise, which is right for the synthetic evaluation,
whose noise is white by construction. Real twin error is not: at a five-minute
step the residual at most structures is almost the same number twice running
(lag-one correlation 0.94 to 0.996 over the calibration storm), so smoothing
removes far less of it than the white null assumes, and a threshold built that
way fires on a healthy storm. For a recorded feed the null is therefore drawn
from an AR(1) process with each channel's own lag-one correlation, measured on
the same healthy storm the spreads were measured on and nowhere else.

What it does add is state that only exists over time. An alarm has to hold for
a few consecutive readings before it opens an incident, because one reading
over the line is what noise does at a rate of alpha per tick. An incident, once
open, stays open when the storm passes and the residual falls back, because a
blockage does not clear itself when it stops raining; it only becomes invisible
again.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C
from . import gate as G
from . import localize as L
from . import report as R
from . import safety as S
from .access import AccessPlanner, RoadNetwork, build_chambers
from .closedloop import ClosedLoop
from .faults import candidate_conduits
from .library import Library
from .network import Twin
from .site import Site

LIVE = C.RUNS / "live"

MODE = "peak"
SMOOTH = 6
ALPHA = 1e-3
CONFIRM_TICKS = 3          # 15 minutes over the line before an incident opens
REVISE_EVERY = 6           # re-localise every half hour while the alarm holds
WET_MM = 0.2               # rain in the trailing window that makes the network observable
DISPLAY_SMOOTH = 6         # trailing mean for the per-channel residual shown live

DRY, STORM, ANOMALY, ALARM = "dry", "storm", "anomaly", "alarm"


@dataclass
class Feed:
    """Arrays written by scripts/build_live.py, plus what they mean."""

    name: str
    meta: dict
    times: np.ndarray
    twin: np.ndarray                  # channels x T, healthy twin at the instruments
    observed: np.ndarray | None       # channels x T, None for a drill
    depth: np.ndarray                 # chambers x T, healthy twin
    flow: np.ndarray                  # pipes x T, healthy twin
    rain: np.ndarray                  # T, mm per step

    @classmethod
    def load(cls, name: str) -> "Feed":
        path = LIVE / f"{name}.npz"
        if not path.exists():
            raise FileNotFoundError(
                f"no live feed {name!r}. Build it:\n"
                "  ./.venv/bin/python scripts/build_live.py")
        meta = json.loads((LIVE / f"{name}.json").read_text())
        with np.load(path) as z:
            obs = z["observed"].astype(float) if "observed" in z.files else None
            return cls(name, meta, z["times"].astype(float), z["twin"].astype(float),
                       obs, z["depth"], z["flow"], z["rain"].astype(float))

    @property
    def T(self) -> int:
        return len(self.times)

    @property
    def start(self) -> pd.Timestamp:
        return pd.Timestamp(self.meta["start"])

    def stamp(self, i: int) -> str:
        return (self.start + pd.Timedelta(minutes=float(self.times[i]))).isoformat()


@dataclass
class Run:
    """One playthrough: what the instruments read, and what that meant at each tick."""

    key: str
    observed: np.ndarray              # channels x T
    z: np.ndarray                     # T x channels, the descriptor over the trailing window
    zinst: np.ndarray                 # T x channels, the recent residual in sigma
    energy: np.ndarray                # T
    state: list[str]
    truth: str | None = None
    verdicts: dict[int, dict] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)


class Engine:
    """Everything needed to judge one feed, built once and shared by every viewer."""

    def __init__(self, feed_name: str, site_path: Path | None = None):
        self.feed = Feed.load(feed_name)
        meta = self.feed.meta
        self.site = Site.load(site_path or C.DATA / "sites" / "bellinge.json")
        self.twin = Twin.from_file(self.site.model)

        self.lib = Library(meta["regime_library"], C.RUNS / meta["library_dir"])
        if self.lib.baseline is None:
            raise FileNotFoundError(f"no signature library in {meta['library_dir']}")
        if list(self.lib.channels) != list(meta["channels"]):
            raise ValueError("the feed and its signature library record different "
                             f"channels: {meta['channels']} against {self.lib.channels}")
        self.channels = list(meta["channels"])

        # The replay is judged with this site's own calibrated spread, as
        # detect.py does; the drill with the spread the evaluation used.
        measured = self.site.sigma if self.feed.observed is not None else None
        self.sig = L.sigma(self.lib.baseline, self.channels, measured=measured)
        self.W = self.lib.baseline.shape[1]
        n = len(self.channels)
        # A feed starts with less than a full window behind it, and the peak
        # of a short window has a different null, so each length gets its own.
        self.memory = None
        if self.feed.observed is not None:
            self.memory = self._memory(meta.get("calibration_window", "jul2020_pre"))
        self.thresholds = window_thresholds(n, self.W, self.memory)
        self.threshold = float(self.thresholds[-1])
        self.threshold_minus_one = float(window_thresholds(
            n - 1, self.W, None if self.memory is None else self.memory[1:])[-1])

        targets: list[str] = []
        for d in self.site.districts or C.DISTRICTS:
            targets += candidate_conduits(self.twin, d)
        self.matcher, _ = L.build_matcher(self.lib, targets, MODE, self.threshold,
                                          smooth=SMOOTH)
        self.observable = self.matcher.observable()
        self.credible_mass = 0.8
        self.alternatives: dict[str, np.ndarray] = {}
        if self.feed.observed is None:
            # the drill replays the evaluated setting, so it uses the evaluated
            # posterior temperature and the competing explanations built for it
            res = C.RUNS / "results.json"
            if res.exists():
                r = json.loads(res.read_text())
                self.matcher.kappa = r.get("kappa", self.matcher.kappa)
                self.credible_mass = r.get("credible_mass_nominal", self.credible_mass)
            self.alternatives = _alternatives(meta["regime_library"], self.lib.baseline,
                                              self.sig)
        self.gate = G.EvidenceGate(self.alternatives,
                                   threshold_minus_one=self.threshold_minus_one)

        self.node_index = {n: i for i, n in enumerate(meta["nodes"])}
        self._runs: dict[str, Run] = {}
        self._planner: AccessPlanner | None = None
        self._roads: RoadNetwork | None = None
        self._planner_lock = threading.Lock()
        self._match_lock = threading.Lock()
        self.loop = ClosedLoop(self)
        threading.Thread(target=self._warm, daemon=True).start()

    def _warm(self) -> None:
        """Judge the default playthrough ahead of anyone asking, so seeking is instant."""
        self.planner()
        run = self.run()
        for first, last in self.episodes(run):
            for k in range(first, last + 1, REVISE_EVERY):
                self._revision(run, k, first)

    def _memory(self, regime: str) -> np.ndarray:
        """Lag-one correlation of each channel's residual over a healthy storm.

        Measured on the calibration window only. A channel with no readings
        there is NaN: it contributes nothing to the live energy either, since a
        gap counts as no evidence, so it is left out of the null as well.
        """
        f = self.feed
        window = self.site.regimes.get(regime) or C.REGIMES[regime]
        from .observations import window_start
        a = int(round((window_start(window) - f.start) / pd.Timedelta(minutes=f.meta["step_min"])))
        if a < 0 or a + self.W > f.T:
            raise ValueError(f"the calibration window {regime!r} is not inside this feed")
        resid = (f.observed - f.twin)[:, a:a + self.W]
        phi = np.full(len(self.channels), np.nan)
        for k, row in enumerate(resid):
            x = row[np.isfinite(row)]
            if x.size < 24:
                continue
            x = x - x.mean()
            phi[k] = float(np.clip(np.corrcoef(x[:-1], x[1:])[0, 1], 0.0, 0.999))
        return phi

    # ------------------------------------------------------------ describe

    def describe(self) -> dict:
        m = self.feed.meta
        sensors = []
        for i, ch in enumerate(self.channels):
            kind = m.get("channel_kinds", ["node"] * len(self.channels))[i]
            node = ch if kind == "node" else self.twin.links[ch].us
            inst = self.site.sensor_at(ch)
            n = self.twin.nodes.get(node)
            sensors.append({
                "channel": ch, "kind": "flow" if kind == "link" else "level",
                "label": inst.name if inst else ch, "node": node,
                "x": n.x if n else None, "y": n.y if n else None,
                "sigma": round(float(self.sig[i]), 3),
                "unit": "m3/s" if kind == "link" else "m",
                "note": inst.note if inst else "",
            })
        return {
            "name": self.feed.name, "title": m.get("title", self.feed.name),
            "start": m["start"], "step_min": m["step_min"], "samples": self.feed.T,
            "synthetic": self.feed.observed is None,
            "threshold": round(self.threshold, 2), "window_samples": self.W,
            "null": "white" if self.memory is None else "ar1",
            "memory": None if self.memory is None else
                      {ch: (None if not np.isfinite(v) else round(float(v), 3))
                       for ch, v in zip(self.channels, self.memory)},
            "confirm_ticks": CONFIRM_TICKS,
            "sensors": sensors, "nodes": m["nodes"], "conduits": m["conduits"],
            "observable": [t for t, ok in zip(self.matcher.targets, self.observable) if ok],
            "library_severity": self.lib.severity,
            "documented": m.get("documented"),
            "rain": np.round(self.feed.rain, 2).tolist(),
            "source": m.get("source", ""),
        }

    # ----------------------------------------------------------------- runs

    def run(self, fault: str = "", seed: int = 0) -> Run:
        """The playthrough for this feed, with a hidden blockage for a drill."""
        key = f"{fault}|{seed}"
        if key in self._runs:
            return self._runs[key]
        truth = None
        if self.feed.observed is not None:
            observed = self.feed.observed
        else:
            if fault == "random":
                rng = np.random.default_rng(seed)
                pool = [t for t, ok in zip(self.matcher.targets, self.observable) if ok]
                fault = str(rng.choice(pool))
            if fault:
                tag = f"{self.lib.regime}__blockage__{fault}__{self.lib.severity:g}"
                series = self.lib.series(tag)
                if series is None:
                    raise KeyError(f"no library run for {fault}")
                truth = fault
            else:
                series = self.lib.baseline
            rng = np.random.default_rng(1000 + seed)
            observed = L.add_noise(series, self.channels, rng, scale=self.sig)
        run = self._judge(key, observed)
        run.truth = truth
        self._runs[key] = run
        return run

    def _judge(self, key: str, observed: np.ndarray) -> Run:
        f = self.feed
        T, n = f.T, len(self.channels)
        z = np.zeros((T, n))
        energy = np.zeros(T)
        resid = observed - f.twin
        # a missing reading is no evidence either way, as in detect.py
        resid = np.where(np.isfinite(resid), resid, 0.0)
        for i in range(T):
            a = max(0, i - self.W + 1)
            zi = L.descriptor(resid[:, a:i + 1], np.zeros((n, i + 1 - a)),
                              self.sig, MODE, SMOOTH)
            z[i] = zi
            energy[i] = float(np.linalg.norm(zi))
        k = DISPLAY_SMOOTH
        c = np.cumsum(np.pad(resid, ((0, 0), (1, 0))), axis=1)
        lo = np.maximum(np.arange(T) - k + 1, 0)
        trailing = (c[:, np.arange(T) + 1] - c[:, lo]) / (np.arange(T) + 1 - lo)
        zinst = (trailing / self.sig[:, None]).T

        rain_c = np.concatenate([[0.0], np.cumsum(f.rain)])
        state, streak = [], 0
        for i in range(T):
            wet = rain_c[i + 1] - rain_c[max(0, i - self.W + 1)] >= WET_MM
            over = energy[i] >= self.thresholds[min(i, self.W - 1)]
            streak = streak + 1 if over else 0
            if streak >= CONFIRM_TICKS:
                state.append(ALARM)
            elif over:
                state.append(ANOMALY)
            else:
                state.append(STORM if wet else DRY)
        return Run(key, observed, z, zinst, energy, state)

    # --------------------------------------------------------------- verdict

    def episodes(self, run: Run) -> list[tuple[int, int]]:
        """Stretches of consecutive alarm ticks, as (first, last)."""
        out, start = [], None
        for k, st in enumerate(run.state + [DRY]):
            if st == ALARM and start is None:
                start = k
            elif st != ALARM and start is not None:
                out.append((start, k - 1))
                start = None
        return out

    def episode_records(self, run: Run, i: int) -> list[dict]:
        """Each alarm stretch up to tick i, with the tick the gate first asserted."""
        out = []
        for first, last in self.episodes(run):
            if first > i:
                break
            asserted_at, reason = None, ""
            for k in range(first, min(i, last) + 1, REVISE_EVERY):
                v = self._revision(run, k, first)
                if asserted_at is None and v["gate"]["decision"] == G.ASSERT:
                    asserted_at = k
                reason = v["gate"]["reason"]
            out.append({"first": first, "last": last, "asserted_at": asserted_at,
                        "reason": reason})
        return out

    def incident(self, run: Run, i: int) -> dict | None:
        """What the console should say about the latest incident, as of tick i.

        Each stretch of alarm is judged when it opens and again every half hour
        while it holds. An incident the gate never asserted closes when the
        alarm ends: the instruments disagreed with the twin for a while and the
        evidence never pointed at a pipe. An asserted one stays open after the
        alarm ends, because a blockage does not clear when it stops raining,
        and the crew plan it produced stands until someone reports back.
        """
        eps = [e for e in self.episodes(run) if e[0] <= i]
        if not eps:
            return None
        history = []
        for first, last in eps:
            upto = min(i, last)
            revisions = []
            for k in range(first, upto + 1, REVISE_EVERY):
                revisions.append(self._revision(run, k, first))
            asserted = next((v for v in revisions if v["gate"]["decision"] == G.ASSERT), None)
            history.append({"first": first, "last": last, "latest": revisions[-1],
                            "asserted": asserted, "live": i <= last})
        open_ = next((h for h in reversed(history) if h["asserted"]), None)
        cur = history[-1]
        focus = cur if (cur["live"] or open_ is None) else open_
        status = ("asserted" if focus["asserted"] else
                  "evaluating" if focus["live"] else "dismissed")
        out = {
            "id": focus["first"], "status": status, "live": focus["live"],
            "opened_at": self.feed.stamp(focus["first"]),
            "closed_at": None if focus["live"] else self.feed.stamp(focus["last"]),
            "latest": focus["latest"],
            "dispatch": focus["asserted"],
            "past": [{"opened_at": self.feed.stamp(h["first"]),
                      "closed_at": self.feed.stamp(h["last"]),
                      "status": "asserted" if h["asserted"] else "dismissed",
                      "reason": h["latest"]["gate"]["reason"]}
                     for h in history if h is not focus and not h["live"]],
        }
        return out

    def incident_full(self, run: Run, i: int) -> dict | None:
        """The incident with its lifecycle and the current recommendation."""
        inc = self.incident(run, i)
        if inc is None:
            return None
        inc["lifecycle"] = self.loop.lifecycle(run, i)
        inc["recommendation"] = (self.loop.recommendation(run, i)
                                 if inc.get("dispatch") else None)
        return inc

    def _revision(self, run: Run, k: int, opened: int) -> dict:
        with run.lock:
            if k not in run.verdicts:
                run.verdicts[k] = self._assess(run, k, opened)
            return run.verdicts[k]

    def _assess(self, run: Run, i: int, opened: int) -> dict:
        f = self.feed
        z = run.z[i]
        thr = float(self.thresholds[min(i, self.W - 1)])
        with self._match_lock:            # the matcher is shared between viewers
            self.matcher.detect_threshold = thr
            loc = self.matcher.localise(z, credible_mass=self.credible_mass,
                                        restrict=self.observable)
            self.matcher.detect_threshold = self.threshold
        plan, roads = None, None
        planner = self.planner()
        if loc.detected and planner is not None:
            posterior = {c.target: c.probability for c in loc.candidates
                         if c.target in loc.credible_set}
            plans = planner.plans(posterior, severity=self.lib.severity, max_plans=3)
            plan = plans[0] if plans else None
            roads = self._roads
        verdict = self.gate.evaluate(
            z, loc, coverable=bool(plan and plan.covered_mass >= 0.8),
            covered_mass=plan.covered_mass if plan else 0.0)
        answer = R.build_answer(loc, self.twin, self.site.frame, thr,
                                self.lib.severity, plan=plan, roads=roads)
        out = answer.to_dict()
        out.update({
            "tick": i, "opened_tick": opened, "at": f.stamp(i), "opened_at": f.stamp(opened),
            "gate": verdict.to_dict(),
            "residuals": {ch: round(float(v), 2) for ch, v in zip(self.channels, z)},
            "ranked": [{"conduit": c.target, "p": round(c.probability, 3),
                        "similarity": round(c.similarity, 3)}
                       for c in loc.candidates[:8]],
            "credible_set": loc.credible_set,
        })
        if plan is not None:
            out["access"]["route_xy"] = [list(roads.xy[n]) for n in plan.route_nodes
                                         if n in roads.xy]
            out["safety"] = self._safety(plan, i)
        return out

    def _safety(self, plan, i: int) -> dict | None:
        """Can someone go down, using the twin's own look ahead at that chamber."""
        k = self.node_index.get(plan.chamber)
        if k is None:
            return None
        sw = S.window(plan.chamber, self.feed.depth[k].astype(float), self.feed.times,
                      start_index=i)
        allowed, note = S.gate_plan(plan.confined_space, sw, plan.work_min)
        # the twin's depth from here on was run on rain that was recorded later,
        # so in a replay this look-ahead knows the future; say so
        return sw.to_dict() | {"plan_allowed": allowed, "gate_note": note,
                               "basis": "hindcast: healthy twin on the rain later recorded"}

    def planner(self) -> AccessPlanner | None:
        with self._planner_lock:
            if self._planner is None:
                path = self.site.roads or C.DATA / "raw" / "osm_roads.json"
                if not Path(path).exists():
                    return None
                roads = RoadNetwork.from_osm(path, frame=self.site.frame)
                chambers = build_chambers(self.twin, roads)
                depot = (float(np.mean([c.x for c in chambers.values()])),
                         float(np.mean([c.y for c in chambers.values()])))
                self._roads = roads
                self._planner = AccessPlanner(self.twin, roads, chambers, depot)
            return self._planner

    # ----------------------------------------------------------------- ticks

    def tick(self, run: Run, i: int) -> dict:
        f = self.feed
        obs = run.observed[:, i]
        return {
            "i": i, "t": f.stamp(i), "rain": round(float(f.rain[i]), 2),
            "observed": [None if not np.isfinite(v) else round(float(v), 3) for v in obs],
            "twin": [round(float(v), 3) for v in f.twin[:, i]],
            "z": [round(float(v), 2) for v in run.zinst[i]],
            "energy": round(float(run.energy[i]), 2),
            "threshold": round(float(self.thresholds[min(i, self.W - 1)]), 2),
            "state": run.state[i],
            "lifecycle": _brief(self.loop.lifecycle(run, i)),
            "depth": np.round(f.depth[:, i].astype(float), 3).tolist(),
            "flow": np.round(f.flow[:, i].astype(float), 4).tolist(),
        }

    def history(self, run: Run, to: int, n: int) -> dict:
        f = self.feed
        a = max(0, to - n + 1)
        sl = slice(a, to + 1)
        obs = run.observed[:, sl]
        return {
            "from": a, "to": to,
            "t": [f.stamp(k) for k in range(a, to + 1)],
            "rain": np.round(f.rain[sl], 2).tolist(),
            "observed": [[None if not np.isfinite(v) else round(float(v), 3) for v in row]
                         for row in obs],
            "twin": np.round(f.twin[:, sl], 3).tolist(),
            "z": np.round(run.zinst[sl].T, 2).tolist(),
            "energy": np.round(run.energy[sl], 2).tolist(),
            "threshold": [round(float(self.thresholds[min(k, self.W - 1)]), 2)
                          for k in range(a, to + 1)],
            "state": run.state[a:to + 1],
        }


def _brief(lc: dict) -> dict:
    return {"state": lc["state"], "since": lc["since"],
            "verification": (lc.get("verification") or {}).get("result")}


def window_thresholds(n_channels: int, W: int, memory: np.ndarray | None = None,
                      trials: int = 4000, seed: int = 0) -> np.ndarray:
    """The detection threshold for every window length from 1 to W samples.

    The same simulated null as :func:`localize.detection_threshold`, with the
    same descriptor, done for all lengths at once. With no ``memory`` the noise
    is white and the full-window value agrees with that function exactly. With
    a lag-one correlation per channel the noise is AR(1) at unit variance,
    which is what recorded twin error looks like. Cached on its inputs.
    """
    tag = "white" if memory is None else "ar1_" + "_".join(f"{v:.3f}" for v in memory)
    tag += "_v2"
    key = f"{n_channels}x{W}_{MODE}_{SMOOTH}_{ALPHA:g}_{tag}"
    import hashlib
    cache = LIVE / f"thresholds_{hashlib.sha1(key.encode()).hexdigest()[:12]}.npy"
    if cache.exists():
        return np.load(cache)
    rng = np.random.default_rng(seed)
    noise = rng.normal(0.0, 1.0, size=(trials, n_channels, W))
    if memory is not None:
        memory = np.asarray(memory, dtype=float)
        absent = ~np.isfinite(memory)
        phi = np.where(absent, 0.0, memory)[None, :]
        # a channel with no memory stays white; the rest are started from the
        # stationary distribution so every window length sees the same process
        innov = np.sqrt(1.0 - phi ** 2)
        for t in range(1, W):
            noise[:, :, t] = phi * noise[:, :, t - 1] + innov * noise[:, :, t]
        noise[:, absent, :] = 0.0
    out = np.empty(W)
    for m in range(1, W + 1):
        x = noise[:, :, :m]
        if m >= SMOOTH:
            # centred moving average with zero padding, as np.convolve "same"
            pad_l = (SMOOTH - 1) // 2 + (SMOOTH % 2 == 0)
            pad_r = SMOOTH - 1 - pad_l
            c = np.cumsum(np.pad(x, ((0, 0), (0, 0), (pad_l + 1, pad_r))), axis=2)
            x = (c[:, :, SMOOTH:] - c[:, :, :-SMOOTH]) / SMOOTH
        idx = np.argmax(np.abs(x), axis=2)
        peak = np.take_along_axis(x, idx[:, :, None], axis=2)[:, :, 0]
        out[m - 1] = np.quantile(np.linalg.norm(peak, axis=1), 1.0 - ALPHA)
    LIVE.mkdir(parents=True, exist_ok=True)
    np.save(cache, out)
    return out


def _alternatives(regime: str, baseline: np.ndarray, sig: np.ndarray) -> dict:
    """Signatures of the explanations that compete with a blockage.

    Named as scripts/evaluate.py names them, so a live verdict reads the same
    as the published one.
    """
    out = {}
    for p in sorted((C.RUNS / "alternatives").glob(f"{regime}__*.npz")):
        if p.stem.endswith("__none"):
            continue
        _, kind, target, sev = Library.parse_tag(p.stem)
        with np.load(p, allow_pickle=False) as zf:
            series = zf["series"].astype(float)
        if series.shape != baseline.shape:
            continue
        name = f"{'rain' if kind == 'rain_scf' else 'calibration'}:{target}x{sev:g}"
        out[name] = L.descriptor(series, baseline, sig, MODE, SMOOTH)
    return out
