"""The loop around a live feed: forecast, act, check the work, look again.

:class:`draintwin.live.Engine` judges a feed tick by tick. This module adds
what happens around that judgement, on the same clock:

* a forecast can be issued at any tick. The forecast twin is spun up on the rain
  the gauges recorded up to that moment and then driven by the forecast rain,
  as an ensemble, in the background. For a replay there is no archived weather
  forecast, so the sources on offer are stated for what they are: ``oracle``
  is the rain that later fell, perturbed per member (a pseudo-forecast whose
  skill is flattered by construction), ``dry`` assumes no more rain, ``heavy``
  puts a 25 mm design storm an hour out.
* once issued, the forecast is compared with the instruments as readings
  arrive. A forecast the measurements have left behind says so and asks to be
  re-issued; it is never silently kept.
* the recommendation for an asserted incident is made by
  :class:`draintwin.maintenance.Recommender`, with the entry check reading the
  forecast when one covers the moment and the hindcast (labelled) otherwise.
* a crew's report of work opens verification. In a drill the next storm is
  simulated twice, with the fault cleared and still in place, and the synthetic
  instruments are compared with both (:mod:`draintwin.verify`). In a replay the
  recorded readings after the report are the evidence; with no qualifying storm
  after it the verdict is pending, which is the honest answer.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import threading
import traceback
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C
from . import forecast as FC
from . import incident as I
from . import localize as L
from . import maintenance as M
from . import verify as V

LIVE_FC = FC.FORECAST / "live"
VERIFY_DIR = C.RUNS / "verify_live"
VERIFY_REGIME = "verify_wet"
QUALIFYING_MM = 2.0            # rain after the work before a replay can verify anything
SOURCES = ("oracle", "dry", "heavy")
FORECAST_HORIZON_H = 12.0
FORECAST_MEMBERS = 6
TRACK_Z = 3.0                  # sigma outside the envelope that counts as a miss
TRACK_TICKS = 3                # consecutive misses before a forecast is superseded


class ClosedLoop:
    def __init__(self, engine, workers: int = 6):
        self.e = engine
        self.workers = workers
        self.interventions: dict[str, list[I.Intervention]] = {}
        self._verif: dict[tuple, dict] = {}
        self._fc: dict[tuple, dict] = {}
        self._recs: dict[tuple, dict] = {}
        self._lock = threading.Lock()

    # ============================================================ lifecycle

    def lifecycle(self, run, i: int) -> dict:
        e = self.e
        eps = e.episode_records(run, i)
        ivs = self.interventions.get(run.key, [])
        lc = I.derive(i, run.state, eps, e.feed.stamp, ivs,
                      lambda iv, at: self.verification(run, iv, at))
        return lc.to_dict()

    # ======================================================== interventions

    def intervene(self, run, tick: int, chamber: str = "", tool: str = "",
                  covers: list[str] | None = None, note: str = "") -> I.Intervention:
        """Record that a crew did the work. Defaults to the current recommendation."""
        inc = self.e.incident(run, tick)
        if inc is None or inc.get("dispatch") is None:
            raise ValueError("there is no asserted incident to report work against")
        rec = self.recommendation(run, tick) or {}
        chamber = chamber or rec.get("chamber") or inc["dispatch"]["access"]["open_chamber"]
        tool = tool or rec.get("tool") or inc["dispatch"]["access"]["tool"]
        covers = covers or rec.get("covers") or inc["dispatch"]["access"]["clears_candidates"]
        iv = I.Intervention(tick, self.e.feed.stamp(tick), chamber, tool, list(covers), note)
        with self._lock:
            lst = self.interventions.setdefault(run.key, [])
            lst[:] = [x for x in lst if x.tick != tick] + [iv]
            lst.sort(key=lambda x: x.tick)
        return iv

    def verification(self, run, iv: I.Intervention | None, i: int) -> dict | None:
        if iv is None or iv.tick > i:
            return None
        if self.e.feed.observed is None:
            return self._verify_drill(run, iv)
        return self._verify_replay(run, iv, i)

    def _verify_replay(self, run, iv: I.Intervention, i: int) -> dict:
        """Recorded readings after the report are the only evidence there is."""
        f, e = self.e.feed, self.e
        after = slice(iv.tick + 1, i + 1)
        rain_after = float(f.rain[after].sum())
        basis = "recorded instruments after the reported work"
        # the evidence is a trailing window, so it remembers the fault for one
        # window length after the work whatever the crew did
        settled = iv.tick + e.W
        if i < settled:
            when = (f"judging from {f.stamp(settled)}" if settled < f.T else
                    "and the recorded feed ends before it clears, so this stays pending")
            return {"result": "pending", "basis": basis, "rain_after_mm": round(rain_after, 1),
                    "reason": (f"the {e.W * f.meta['step_min'] / 60:.0f} h evidence window still "
                               f"holds readings from before the work, {when}")}
        states = run.state[settled:i + 1]
        if "alarm" in states:
            k = settled + states.index("alarm")
            inc = e.incident(run, k)
            names = set(inc["latest"].get("credible_set") or []) if inc else set()
            same = bool(names & set(iv.covers)) or not names
            held = all(st == "alarm" for st in run.state[iv.tick:settled + 1])
            return {"result": "fail", "decided_tick": k, "decided_at": f.stamp(k),
                    "basis": basis, "rain_after_mm": round(rain_after, 1),
                    "reason": (("the evidence never fell back after the work"
                                if held else "the alarm returned after the work")
                               + (" and still points at the pipes that were worked on"
                                  if same else ""))}
        if rain_after < QUALIFYING_MM:
            return {"result": "pending", "basis": "recorded instruments after the reported work",
                    "reason": (f"{rain_after:.1f} mm has fallen since the work; a blocked and a "
                               f"cleared pipe look the same without rain (needs "
                               f"{QUALIFYING_MM:.0f} mm)"),
                    "rain_after_mm": round(rain_after, 1)}
        wet = [k for k in range(iv.tick + 1, i + 1) if f.rain[k] > 0]
        return {"result": "pass", "decided_tick": wet[-1], "decided_at": f.stamp(wet[-1]),
                "basis": "recorded instruments after the reported work",
                "reason": (f"{rain_after:.1f} mm fell after the work and the instruments stayed "
                           "within the twin's noise"),
                "rain_after_mm": round(rain_after, 1)}

    def _verify_drill(self, run, iv: I.Intervention) -> dict:
        """Simulate the next storm with the fault cleared and still in place."""
        key = (run.key, iv.tick, tuple(iv.covers))
        with self._lock:
            got = self._verif.get(key)
            if got is None:
                self._verif[key] = got = {"result": "running", "basis":
                                          f"simulated next storm ({C.REGIMES[VERIFY_REGIME]['note']})",
                                          "reason": "simulating the next storm twice: cleared "
                                                    "and still blocked"}
                threading.Thread(target=self._drill_job, args=(run, iv, key), daemon=True).start()
        return dict(got)

    def _drill_job(self, run, iv, key) -> None:
        from .library import Library, build
        e = self.e
        try:
            inc = e.incident(run, iv.tick)
            hyp = inc["dispatch"]["candidates"][0]["conduit"]
            sev = e.lib.severity
            cases = [(VERIFY_REGIME, "none", "", 0.0),
                     (VERIFY_REGIME, "blockage", hyp, sev)]
            if run.truth and run.truth != hyp:
                cases.append((VERIFY_REGIME, "blockage", run.truth, sev))
            VERIFY_DIR.mkdir(parents=True, exist_ok=True)
            build(cases, VERIFY_DIR, workers=min(3, len(cases)), manifest_name="manifest.json")
            lib = Library(VERIFY_REGIME, VERIFY_DIR)
            healthy = lib.baseline
            hyp_s = lib.series(f"{VERIFY_REGIME}__blockage__{hyp}__{sev:g}")
            cleared = run.truth is None or run.truth in iv.covers
            if cleared:
                reality = healthy
            elif run.truth == hyp:
                reality = hyp_s
            else:
                reality = lib.series(f"{VERIFY_REGIME}__blockage__{run.truth}__{sev:g}")
            # deterministic across processes, unlike hash()
            seed = int(run.key.split('|')[-1] or 0) * 100003 + iv.tick
            observed = L.add_noise(reality, e.channels, np.random.default_rng(seed), scale=e.sig)
            sig_ = L.descriptor(hyp_s, healthy, e.sig, "peak", 6)
            v = V.verify(observed, healthy, hyp_s, e.sig, sig_, e.channels)
            out = v.to_dict() | {
                "basis": f"simulated next storm ({C.REGIMES[VERIFY_REGIME]['note']})",
                "decided_tick": iv.tick, "hypothesis": hyp,
                "note": ("drill instruments after the work are synthetic: the cleared or "
                         "still-blocked twin with the measured noise added")}
        except Exception as exc:
            traceback.print_exc()
            out = {"result": "invalid", "reason": f"verification could not run: {exc}"}
        with self._lock:
            self._verif[key] = out

    # ============================================================= forecast

    def issue_forecast(self, run, i: int, source: str = "oracle",
                       wait: bool = False) -> dict:
        if source not in SOURCES:
            raise KeyError(f"no forecast source {source!r}; known: {', '.join(SOURCES)}")
        f = self.e.feed
        key = (f.name, i, source)
        with self._lock:
            job = self._fc.get(key)
            if job is None:
                job = self._fc[key] = {"status": "running", "tick": i, "issued_at": f.stamp(i),
                                       "source": source, "feed": f.name}
                th = threading.Thread(target=self._forecast_job, args=(key,), daemon=True)
                th.start()
                job["_thread"] = th
        if wait and "_thread" in job:
            job["_thread"].join()
        return self.forecast_view(run, key, i)

    def _spec(self, i: int, source: str) -> FC.ScenarioSpec:
        f = self.e.feed
        issued = pd.Timestamp(f.stamp(i)).to_pydatetime()
        name = f"live_{f.name}_{i}_{source}"
        if source == "dry":
            rain = FC.RainPlan("none")
        elif source == "heavy":
            rain = FC.RainPlan("design", 25.0, 120)
        else:
            rec = FC.read_record(issued, issued + dt.timedelta(hours=FORECAST_HORIZON_H))
            mins: dict[dt.datetime, list[float]] = {}
            for series in rec.values():
                for t, v in series.items():
                    mins.setdefault(t, []).append(v)
            n = max(len(rec), 1)
            steps = int(FORECAST_HORIZON_H * 60)
            ser = tuple(sum(mins.get(issued + dt.timedelta(minutes=m), [0.0])) / n
                        for m in range(steps))
            rain = FC.RainPlan("series", series=ser, delay_min=0)
        return FC.ScenarioSpec(name, f"forecast issued {issued:%d %b %H:%M} ({source})", rain,
                               horizon_h=FORECAST_HORIZON_H, spin_h=12.0,
                               members=FORECAST_MEMBERS if source != "dry" else 1,
                               issued=issued.isoformat(), seed=i)

    def _forecast_job(self, key) -> None:
        name, i, source = key
        try:
            spec = self._spec(i, source)
            issued = dt.datetime.fromisoformat(spec.issued)
            measured = FC.read_record(issued - dt.timedelta(hours=spec.spin_h), issued)
            out = FC.run_scenario(spec, LIVE_FC / name / f"{i}_{source}",
                                  workers=self.workers, measured=measured)
            ens = FC.Ensemble.load(out)
            summ = FC.summary(ens, self.e.twin)
            with self._lock:
                self._fc[key].update({"status": "ready", "dir": str(out), "ensemble": ens,
                                      "summary": summ})
        except Exception as exc:
            traceback.print_exc()
            with self._lock:
                self._fc[key].update({"status": "failed", "error": str(exc)})

    def latest_forecast(self, i: int) -> tuple | None:
        """The most recent forecast issued at or before tick i that has finished."""
        f = self.e.feed
        ready = [k for k, v in self._fc.items()
                 if k[0] == f.name and k[1] <= i and v["status"] == "ready"]
        return max(ready, key=lambda k: k[1]) if ready else None

    def forecast_view(self, run, key, i: int) -> dict:
        job = self._fc.get(key)
        if job is None:
            return {"status": "none"}
        out = {k: v for k, v in job.items() if not k.startswith("_") and k not in ("ensemble",)}
        if job["status"] == "ready":
            out["tracking"] = self.tracking(run, key, i)
            out["series"] = self._display_series(job["ensemble"])
        return out

    def _display_series(self, ens: FC.Ensemble) -> dict:
        """Per-chamber median depth and per-pipe median flow for the 3D view, 15-min steps."""
        m = self.e.feed.meta
        step = 3
        di = [ens.node_index[n] for n in m["nodes"] if n in ens.node_index]
        dn = [n for n in m["nodes"] if n in ens.node_index]
        fi = {l: k for k, l in enumerate(ens.keep_links)}
        cl = [c for c in m["conduits"] if c in fi]
        depth = np.median(ens.depth[:, di, ::step], axis=0)
        flow = np.median(ens.flow[:, [fi[c] for c in cl], ::step], axis=0)
        return {"times": ens.times[::step].round(1).tolist(), "nodes": dn, "conduits": cl,
                "depth": np.round(depth.T, 3).tolist(), "flow": np.round(flow.T, 4).tolist()}

    def tracking(self, run, key, i: int) -> dict:
        """How the measured readings sit against the forecast since it was issued."""
        job = self._fc[key]
        ens: FC.Ensemble = job["ensemble"]
        e, f = self.e, self.e.feed
        issued = key[1]
        kinds = f.meta.get("channel_kinds", ["node"] * len(e.channels))
        fi = {l: k for k, l in enumerate(ens.keep_links)}
        rows = []
        miss_streak, superseded_at = 0, None
        for j in range(issued + 1, min(i, issued + ens.times.size - 1) + 1):
            k = j - issued
            worst = 0.0
            for c, (ch, kind) in enumerate(zip(e.channels, kinds)):
                obs = run.observed[c, j]
                if not np.isfinite(obs):
                    continue
                if kind == "node" and ch in ens.node_index:
                    band = ens.depth[:, ens.node_index[ch], k]
                elif kind == "link" and ch in fi:
                    band = ens.flow[:, fi[ch], k]
                else:
                    continue
                lo, hi = float(band.min()), float(band.max())
                out_by = max(lo - obs, obs - hi, 0.0) / e.sig[c]
                worst = max(worst, out_by)
            miss_streak = miss_streak + 1 if worst > TRACK_Z else 0
            if miss_streak >= TRACK_TICKS and superseded_at is None:
                superseded_at = j
            rows.append(round(worst, 2))
        return {
            "ticks_compared": len(rows),
            "worst_sigma_outside_envelope": rows[-24:],
            "inside_share": round(float(np.mean([r <= TRACK_Z for r in rows])), 3) if rows else None,
            "superseded": superseded_at is not None,
            "superseded_at": f.stamp(superseded_at) if superseded_at is not None else None,
            "advice": ("the measurements have left the forecast envelope; issue a new forecast "
                       "from the current tick" if superseded_at is not None else
                       "measurements within the forecast envelope" if rows else
                       "no readings since the forecast was issued"),
            "note": ("envelope is the ensemble min to max at each instrument, widened by "
                     f"{TRACK_Z:g} measured sigma; this checks consistency, it is not a skill score"),
        }

    # ======================================================= recommendation

    def depth_source(self, i: int) -> M.DepthSource:
        f = self.e.feed
        key = self.latest_forecast(i)
        if key is not None:
            ens: FC.Ensemble = self._fc[key]["ensemble"]
            offset = (i - key[1]) * f.meta["step_min"]
            if offset <= ens.times[-1]:
                src = M.DepthSource(ens, offset_min=offset)
                src.basis = (f"forecast issued {self._fc[key]['issued_at']} ({key[2]}), worst "
                             f"of {ens.n} members")
                return src
        idx = self.e.node_index
        times = f.times[i:] - f.times[i]

        def hindcast(chamber):
            k = idx.get(chamber)
            if k is None:
                return None, None
            return times, f.depth[k, i:].astype(float)

        src = M.DepthSource(series=None, basis=(
            "hindcast: the healthy twin on the rain that was later recorded. It stands in "
            "for a forecast in a replay and knows the future perfectly; issue a forecast "
            "to replace it"))
        src.series = hindcast
        return src

    def recommendation(self, run, i: int) -> dict | None:
        inc = self.e.incident(run, i)
        if inc is None or inc.get("dispatch") is None:
            return None
        d = inc["dispatch"]
        fc_key = self.latest_forecast(i)
        # a recommendation is revised when the incident is, or a new forecast lands
        key = (run.key, d["tick"], fc_key)
        with self._lock:
            if key in self._recs:
                return self._recs[key]
        planner = self.e.planner()
        if planner is None:
            return None
        posterior = {c["conduit"]: c["probability"] for c in d["candidates"]}
        sev = float(d.get("severity", {}).get("estimate") or self.e.lib.severity)
        deadline, basis = None, "no forecast issued, so no deadline; the hindcast bounds safety only"
        if fc_key is not None:
            summ = self._fc[fc_key]["summary"]
            ends = {x for c in posterior for x in (self.e.twin.links[c].us, self.e.twin.links[c].ds)
                    if c in self.e.twin.links}
            offset = (i - fc_key[1]) * self.e.feed.meta["step_min"]
            ts = [r["minutes_to_surcharge"] - offset for r in summ["nodes"]
                  if r["node"] in ends and r["minutes_to_surcharge"] is not None
                  and r["minutes_to_surcharge"] >= offset]
            if ts:
                deadline = min(ts)
            basis = ("forecast: minutes until the shortlist's chambers surcharge with the "
                     "pipes clear; with the blockage in place it comes sooner"
                     if ts else "the forecast does not surcharge the shortlist's chambers")
        rec = M.Recommender(planner, self.depth_source(max(i, d["tick"])))
        r = rec.confirmed(str(inc["id"]), posterior, sev, deadline, basis).to_dict()
        roads = self.e._roads
        if roads is not None:
            r["route_xy"] = [list(roads.xy[n]) for n in r["route_nodes"] if n in roads.xy]
        with self._lock:
            self._recs[key] = r
        return r
