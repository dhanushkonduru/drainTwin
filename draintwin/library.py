"""Build and load the fault signature library.

One simulation per (regime, fault). Results are stored as raw channel series so
any feature definition can be recomputed later without re-running SWMM, which
is by far the expensive part.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np

from . import config as C
from . import faults as F
from .inp import InpFile
from .network import Twin
from .runner import Scenario


def _apply_regime(inp: InpFile, regime: str | dict,
                  report_step: str | None = None) -> None:
    """Set the simulation window on a model.

    ``regime`` is either a window dict or the name of one in the case-study
    table. Taking the dict is what lets a site supply its own storms instead of
    borrowing Bellinge's.
    """
    r = regime if isinstance(regime, dict) else C.REGIMES[regime]
    inp.set_option("START_DATE", r["start_date"])
    inp.set_option("START_TIME", r["start_time"])
    inp.set_option("REPORT_START_DATE", r["report_date"])
    inp.set_option("REPORT_START_TIME", r["report_time"])
    inp.set_option("END_DATE", r["end_date"])
    inp.set_option("END_TIME", r["end_time"])
    inp.set_option("REPORT_STEP", report_step or C.REPORT_STEP)
    inp.set_option("THREADS", "1")


def _as_case(c) -> dict:
    """Normalise a case into a dict.

    The older positional form is still accepted, because three build scripts
    pass it, and there is nothing to gain from breaking them.
    """
    if isinstance(c, dict):
        return dict(c)
    d = {"regime": c[0], "kind": c[1], "target": c[2], "severity": c[3]}
    if len(c) > 4 and c[4]:
        d["channels"] = [tuple(x) for x in c[4]]
    return d


def run_case(case) -> dict:
    """Worker entry point. Returns a manifest row; writes an ``.npz`` per case.

    Everything the run needs travels in the case itself: which model, which
    window, which channels to record. Nothing is read from the case-study
    configuration, because a worker process running a second city must not
    inherit the first one's model by accident.
    """
    case = _as_case(case)
    regime = case["regime"]
    kind = case.get("kind", "none")
    target = case.get("target", "")
    severity = float(case.get("severity", 0.0))
    outdir = Path(case["outdir"])
    model = Path(case.get("model") or C.INP)
    channels = [tuple(c) for c in case.get("channels") or C.CHANNELS]
    window = case.get("window")            # a regime dict, when the site supplies one
    report_step = case.get("report_step")

    fault = F.Fault(kind=kind, target=target, severity=severity)
    name = regime if isinstance(regime, str) else case.get("regime_name", "window")
    tag = f"{name}__{fault.label.replace(':', '__').replace('@', '__')}"
    path = outdir / f"{tag}.npz"
    if path.exists():
        return {"tag": tag, "regime": name, "kind": kind, "target": target,
                "severity": severity, "ok": True, "cached": True}

    t0 = time.time()
    scenario = Scenario.from_file(model)
    twin = Twin(InpFile.read(model))
    _apply_regime(scenario.inp, window if window is not None else regime, report_step)
    if kind != "none":
        F.apply(scenario.inp, twin, fault)

    want_nodes = [n for k, n in channels if k == "node"]
    want_links = [n for k, n in channels if k == "link"]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = scenario.run(nodes=want_nodes, links=want_links)

    row = {"tag": tag, "regime": name, "kind": kind, "target": target,
           "severity": severity, "ok": bool(result.ok), "cached": False,
           "seconds": round(time.time() - t0, 1), "error": result.error[:200]}
    if not result.ok:
        return row

    mat = result.vector(channels)
    np.savez_compressed(path, series=mat.astype(np.float32),
                        times=result.times.astype(np.float32),
                        channels=np.array([n for _, n in channels]))
    row["steps"] = int(mat.shape[1])
    return row


def build(cases: list[tuple], outdir: Path, workers: int = 8,
          manifest_name: str = "manifest.json") -> list[dict]:
    """Run every case, in parallel, writing a manifest as it goes."""
    import multiprocessing as mp

    outdir.mkdir(parents=True, exist_ok=True)
    args = [_as_case(c) | {"outdir": str(outdir)} for c in cases]
    rows: list[dict] = []
    manifest_path = outdir / manifest_name
    ctx = mp.get_context("spawn")
    with ctx.Pool(processes=workers) as pool:
        for i, row in enumerate(pool.imap_unordered(run_case, args, chunksize=1), 1):
            rows.append(row)
            if i % 10 == 0 or i == len(args):
                manifest_path.write_text(json.dumps(rows, indent=1))
                done = sum(1 for r in rows if r.get("ok"))
                print(f"[{i}/{len(args)}] ok={done} last={row['tag']} "
                      f"{row.get('seconds', 0)}s", flush=True)
    manifest_path.write_text(json.dumps(rows, indent=1))
    return rows


# ---------------------------------------------------------------- loading


class Library:
    """Loaded signature library for one regime."""

    def __init__(self, regime: str, directory: Path):
        self.regime = regime
        self.dir = Path(directory)
        base = self.dir / f"{regime}__none.npz"
        self.times: np.ndarray | None = None
        if base.exists():
            with np.load(base, allow_pickle=False) as z:
                self.channels = [str(c) for c in z["channels"]]
                self.times = z["times"].astype(float)
        else:
            self.channels = list(C.CHANNEL_NAMES)
        self.baseline = self._load(f"{regime}__none")
        self.cases: dict[str, np.ndarray] = {}
        for p in sorted(self.dir.glob(f"{regime}__*.npz")):
            tag = p.stem
            if tag.endswith("__none"):
                continue
            self.cases[tag] = None  # lazy
        self._paths = {p.stem: p for p in self.dir.glob(f"{regime}__*.npz")}

    @property
    def severity(self) -> float:
        """The blockage level this library was simulated at.

        Read from the filenames rather than from configuration, because the
        build takes a flag and a library on disk may not have been built at
        today's default. Severity is inferred by comparing an observed response
        against this number, so taking the wrong one scales every estimate.
        """
        levels = set()
        for tag in self.cases:
            part = tag.rsplit("__", 1)[-1]
            try:
                levels.add(float(part))
            except ValueError:
                continue
        return levels.pop() if len(levels) == 1 else (
            max(levels) if levels else C.LIBRARY_SEVERITY)

    def _load(self, tag: str) -> np.ndarray | None:
        p = self.dir / f"{tag}.npz"
        if not p.exists():
            return None
        with np.load(p, allow_pickle=False) as z:
            return z["series"].astype(float)

    def series(self, tag: str) -> np.ndarray:
        if self.cases.get(tag) is None:
            self.cases[tag] = self._load(tag)
        return self.cases[tag]

    @staticmethod
    def parse_tag(tag: str) -> tuple[str, str, str, float]:
        regime, rest = tag.split("__", 1)
        kind, rest = rest.split("__", 1)
        target, sev = rest.rsplit("__", 1)
        return regime, kind, target, float(sev)
