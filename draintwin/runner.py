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


@dataclass
class FullResult:
    """Every node and every link of one simulation, on the report clock.

    What the forecast twin reasons about. Arrays are (elements, times); the
    names give the row order.
    """
    times: np.ndarray                     # minutes from report start
    nodes: list[str]
    links: list[str]
    depth: np.ndarray                     # m above invert
    head: np.ndarray                      # m, hydraulic head
    flooding: np.ndarray                  # m3/s leaving the network at the node
    flow: np.ndarray                      # m3/s
    capacity: np.ndarray                  # fraction of full depth, conduits
    velocity: np.ndarray                  # m/s
    ok: bool = True
    error: str = ""


class Scenario:
    """An ``.inp`` plus its support files, runnable in a scratch directory."""

    def __init__(self, inp: InpFile, support_dir: Path, support_files: list[str],
                 extras: dict[str, Path] | None = None):
        self.inp = inp
        self.support_dir = Path(support_dir)
        self.support_files = support_files
        # files written for this run only, such as a scenario's rain, keyed by
        # the name the model refers to them by
        self.extras: dict[str, Path] = dict(extras or {})

    @classmethod
    def from_file(cls, inp_path: str | Path) -> "Scenario":
        inp_path = Path(inp_path)
        inp = InpFile.read(inp_path)
        support = [p.name for p in inp_path.parent.iterdir()
                   if p.is_file() and p.suffix.lower() in (".dat", ".txt", ".csv")]
        return cls(inp, inp_path.parent, support)

    def _stage(self, workdir: Path | None) -> Path:
        tmp = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="dtx_"))
        tmp.mkdir(parents=True, exist_ok=True)
        files = [(self.support_dir / n, tmp / n) for n in self.support_files]
        files += [(Path(src), tmp / name) for name, src in self.extras.items()]
        for src, dst in files:
            if src.exists() and not dst.exists():
                try:
                    os.link(src, dst)
                except OSError:
                    shutil.copy2(src, dst)
        self.inp.write(tmp / "model.inp")
        return tmp

    def run(self, workdir: Path | None = None, keep: bool = False,
            nodes: list[str] | None = None, links: list[str] | None = None) -> RunResult:
        tmp = self._stage(workdir)
        try:
            result = _execute(tmp / "model.inp", nodes=nodes, links=links)
        finally:
            if not keep and workdir is None:
                shutil.rmtree(tmp, ignore_errors=True)
        return result

    def run_full(self, workdir: Path | None = None) -> FullResult:
        """Run and read back every node and link, not just the instruments."""
        tmp = self._stage(workdir)
        try:
            return _execute_full(tmp / "model.inp")
        finally:
            if workdir is None:
                shutil.rmtree(tmp, ignore_errors=True)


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


def _execute_full(inp_path: Path) -> FullResult:
    """Run, then read whole-network snapshots one report period at a time.

    Reading by period rather than by element is what makes this affordable:
    one call returns an attribute for all thousand nodes at once.
    """
    import pyswmm
    from swmm.toolkit import output
    from swmm.toolkit.shared_enum import ElementType, LinkAttribute, NodeAttribute, Time

    empty = np.zeros((0, 0))
    rpt, out = inp_path.with_suffix(".rpt"), inp_path.with_suffix(".out")
    try:
        with pyswmm.Simulation(str(inp_path), str(rpt), str(out)) as sim:
            sim.execute()
    except Exception as exc:
        return FullResult(np.zeros(0), [], [], empty, empty, empty, empty, empty, empty,
                          ok=False, error=str(exc)[:400])
    h = output.init()
    try:
        output.open(h, str(out))
        n_node, n_link = output.get_proj_size(h)[1:3]
        periods = output.get_times(h, Time.NUM_PERIODS)
        step = output.get_times(h, Time.REPORT_STEP)
        nodes = [output.get_elem_name(h, ElementType.NODE, i) for i in range(n_node)]
        links = [output.get_elem_name(h, ElementType.LINK, i) for i in range(n_link)]

        def grab(fn, attr, n):
            a = np.empty((n, periods), dtype=np.float32)
            for t in range(periods):
                a[:, t] = fn(h, t, attr)
            return a

        res = FullResult(
            times=np.arange(periods) * step / 60.0,      # period 0 is report start
            nodes=nodes, links=links,
            depth=grab(output.get_node_attribute, NodeAttribute.INVERT_DEPTH, n_node),
            head=grab(output.get_node_attribute, NodeAttribute.HYDRAULIC_HEAD, n_node),
            flooding=grab(output.get_node_attribute, NodeAttribute.FLOODING_LOSSES, n_node),
            flow=grab(output.get_link_attribute, LinkAttribute.FLOW_RATE, n_link),
            capacity=grab(output.get_link_attribute, LinkAttribute.CAPACITY, n_link),
            velocity=grab(output.get_link_attribute, LinkAttribute.FLOW_VELOCITY, n_link),
        )
    except Exception as exc:
        res = FullResult(np.zeros(0), [], [], empty, empty, empty, empty, empty, empty,
                         ok=False, error=str(exc)[:400])
    finally:
        output.close(h)
    return res
