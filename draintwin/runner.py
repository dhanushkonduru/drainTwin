"""Run SWMM and pull the series the rest of the system reasons about.

A "scenario" is one ``.inp`` plus the auxiliary files it references (rain
series, curves). Runs are executed in an isolated directory so parallel fault
simulations never collide on SWMM's scratch files.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .inp import InpFile


@dataclass
class RunResult:
    """Sensor-observable series from one simulation."""
    times: np.ndarray                     # minutes from report start
    node_depth: dict[str, np.ndarray]     # m above node invert
    link_flow: dict[str, np.ndarray]      # m3/s
    ok: bool = True
    error: str = ""
    mass_balance_error: float = 0.0

    def vector(self, channels: list[tuple[str, str]]) -> np.ndarray:
        """Stack selected channels into one (n_channels, n_times) array."""
        rows = []
        for kind, name in channels:
            src = self.node_depth if kind == "node" else self.link_flow
            rows.append(src.get(name, np.full_like(self.times, np.nan, dtype=float)))
        return np.vstack(rows) if rows else np.zeros((0, len(self.times)))


class Scenario:
    """An ``.inp`` plus its support files, runnable in a scratch directory."""

    def __init__(self, inp: InpFile, support_dir: Path, support_files: list[str]):
        self.inp = inp
        self.support_dir = Path(support_dir)
        self.support_files = support_files

    @classmethod
    def from_file(cls, inp_path: str | Path) -> "Scenario":
        inp_path = Path(inp_path)
        inp = InpFile.read(inp_path)
        support = [p.name for p in inp_path.parent.iterdir()
                   if p.is_file() and p.suffix.lower() in (".dat", ".txt", ".csv")]
        return cls(inp, inp_path.parent, support)

    def run(self, workdir: Path | None = None, keep: bool = False,
            nodes: list[str] | None = None, links: list[str] | None = None) -> RunResult:
        tmp = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="dtx_"))
        tmp.mkdir(parents=True, exist_ok=True)
        for name in self.support_files:
            src = self.support_dir / name
            dst = tmp / name
            if src.exists() and not dst.exists():
                try:
                    os.link(src, dst)
                except OSError:
                    shutil.copy2(src, dst)
        inp_path = tmp / "model.inp"
        self.inp.write(inp_path)
        try:
            result = _execute(inp_path, nodes=nodes, links=links)
        finally:
            if not keep and workdir is None:
                shutil.rmtree(tmp, ignore_errors=True)
        return result


def _execute(inp_path: Path, nodes=None, links=None) -> RunResult:
    import pyswmm
    from pyswmm import Output
    from swmm.toolkit.shared_enum import NodeAttribute, LinkAttribute

    rpt = inp_path.with_suffix(".rpt")
    out = inp_path.with_suffix(".out")
    try:
        sim = pyswmm.Simulation(str(inp_path), str(rpt), str(out))
        with sim:
            sim.execute()
        mbe = float(getattr(sim, "flow_routing_error", 0.0) or 0.0)
    except Exception as exc:  # SWMM raises on fatal model errors
        return RunResult(np.zeros(0), {}, {}, ok=False, error=str(exc)[:400])

    node_depth: dict[str, np.ndarray] = {}
    link_flow: dict[str, np.ndarray] = {}
    times: np.ndarray = np.zeros(0)
    try:
        with Output(str(out)) as o:
            want_nodes = nodes if nodes is not None else list(o.nodes.keys())
            want_links = links if links is not None else list(o.links.keys())
            for n in want_nodes:
                if n not in o.nodes:
                    continue
                series = o.node_series(n, NodeAttribute.INVERT_DEPTH)
                keys = list(series.keys())
                vals = np.array([series[k] for k in keys], dtype=float)
                node_depth[n] = vals
                if times.size == 0:
                    t0 = keys[0]
                    times = np.array([(k - t0).total_seconds() / 60.0 for k in keys])
            for l in want_links:
                if l not in o.links:
                    continue
                series = o.link_series(l, LinkAttribute.FLOW_RATE)
                link_flow[l] = np.array(list(series.values()), dtype=float)
    except Exception as exc:
        return RunResult(times, node_depth, link_flow, ok=False, error=str(exc)[:400])

    return RunResult(times, node_depth, link_flow, ok=True, mass_balance_error=mbe)
