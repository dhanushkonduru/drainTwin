"""The forecast twin: what the network will do under rain that has not fallen yet.

The detection twin in :mod:`draintwin.live` is always driven by rain that was
measured, because comparing instruments with a twin driven by a forecast would
turn every forecast error into an apparent fault. This module is the other
twin. It is driven by a scenario, a forecast or a what-if, and it answers a
different question: given this rain and this state of the network, where will
water rise above the pipe crowns, where will it leave the network at a cover,
and how long is there before it does.

Three things are kept honest here.

Forecast uncertainty is represented by an ensemble, but the ensemble is a
stated perturbation model (a depth multiplier and a timing shift per member),
not a calibrated meteorological ensemble. Its spread is an assumption and is
reported as one.

Design storms are Chicago hyetographs of a stated depth and duration. They are
not Odense's official intensity-duration-frequency curves and no return period
is claimed for them.

Every number is a simulation of the model in the repository. The model has no
pervious surfaces and SWMM is a one-dimensional network model, so "flooding"
means water leaving the network at a node, not the extent of water on the
street.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import math
import re
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from . import config as C
from . import faults as F
from .inp import InpFile
from .network import Twin
from .rain import design_storm
from .runner import FullResult, Scenario

FORECAST = C.RUNS / "forecast"
RAIN_FILE = "scenario_rain.dat"
REPORT_MIN = 5

# Tolerances for calling a state, in metres and m3/s. A head a centimetre over
# the crown is noise in a model that is itself out by decimetres; a litre a
# second leaving a cover is not.
SURCHARGE_TOL_M = 0.02
FLOOD_RATE = 1e-3
FULL_CAPACITY = 0.98

# Self-cleansing: a pipe whose dry-weather flow never reaches this velocity in a
# day is one where solids settle. 0.6 m/s is the usual design rule of thumb for
# foul sewers; it is a heuristic, not a measured property of Bellinge.
SELF_CLEANSING_M_S = 0.6


# ------------------------------------------------------------------ scenarios


@dataclass(frozen=True)
class Disturbance:
    """Something other than rain that the scenario changes in the network."""

    kind: str            # blockage | pump_failure | outfall_stage | roughness | rain_scale
    target: str = ""     # conduit, pump (comma separated), outfall or "all", district
    value: float = 0.0   # blockage fraction, stage above invert (m), multiplier

    @property
    def label(self) -> str:
        return f"{self.kind}:{self.target}@{self.value:g}"

    def describe(self) -> str:
        if self.kind == "blockage":
            return f"partial blockage of {self.target}, {self.value:.0%} of flow area lost"
        if self.kind == "pump_failure":
            return f"pump failure: {self.target} held off for the whole run"
        if self.kind == "outfall_stage":
            where = "every outfall" if self.target == "all" else f"outfall {self.target}"
            return f"elevated downstream water level, {self.value:.2f} m above invert at {where}"
        if self.kind == "roughness":
            return f"pipe roughness x{self.value:g} in district {self.target} (ageing or sediment)"
        if self.kind == "rain_scale":
            return f"rain gauge reads x{self.value:g} of the true rain"
        return self.label


@dataclass(frozen=True)
class RainPlan:
    """The rain a scenario is driven by, after the moment the forecast is issued."""

    kind: str = "design"            # design | historical | none | series
    depth_mm: float = 0.0           # design: total depth
    duration_min: int = 120         # design: burst length
    peak_position: float = 0.4      # design: where the peak sits
    delay_min: int = 60             # minutes from issue to the first rain
    start: str = ""                 # historical: ISO start of the stretch to replay
    scale: float = 1.0              # historical: multiplier on the record
    series: tuple = ()              # series: mm per minute from issue time


@dataclass(frozen=True)
class ScenarioSpec:
    name: str
    title: str
    rain: RainPlan
    disturbances: tuple = ()
    horizon_h: float = 18.0
    spin_h: float = 12.0
    members: int = 8
    depth_cv: float = 0.25          # spread of the depth multiplier across members
    shift_min: float = 30.0         # members shift the rain by up to this, either way
    seed: int = 0
    issued: str = "2024-06-01T06:00:00"
    note: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["disturbances"] = [asdict(x) | {"text": x.describe()} for x in self.disturbances]
        d["rain"] = {k: v for k, v in asdict(self.rain).items() if k != "series"}
        return d


# The station that lifts G71's inlet basin, and the downstream water level a
# swollen receiving watercourse would impose. The throttle pipe is the one the
# utility documented as blocked in July 2020.
PUMP_STATION = "G71F12Pp1,G71F12Pp2"
THROTTLE = "G71F265_G71F070_l2"

SCENARIOS: dict[str, ScenarioSpec] = {s.name: s for s in [
    ScenarioSpec("dry", "Dry weather", RainPlan("none"), members=1,
                 note="control: sewage only. Also the dry-weather run that the "
                      "self-cleansing check reads."),
    ScenarioSpec("heavy", "Heavy rain, 25 mm in 2 h",
                 RainPlan("design", 25.0, 120)),
    ScenarioSpec("extreme", "Extreme burst, 50 mm in 1 h",
                 RainPlan("design", 50.0, 60, peak_position=0.35)),
    ScenarioSpec("prolonged", "Prolonged rain, 60 mm over 12 h",
                 RainPlan("design", 60.0, 720, peak_position=0.5), horizon_h=24.0),
    ScenarioSpec("historical", "29 June 2012 storm, scaled x1.5",
                 RainPlan("historical", start="2012-06-29T03:00:00", scale=1.5,
                          delay_min=0),
                 note="the evaluated storm from the gauge record, made half as heavy again"),
    ScenarioSpec("heavy_blockage", "Heavy rain with the throttle pipe 75% blocked",
                 RainPlan("design", 25.0, 120),
                 (Disturbance("blockage", THROTTLE, 0.75),)),
    ScenarioSpec("heavy_pump_failure", "Heavy rain with pump station G71F12P down",
                 RainPlan("design", 25.0, 120),
                 (Disturbance("pump_failure", PUMP_STATION),)),
    ScenarioSpec("heavy_high_outfall", "Heavy rain into a high receiving water",
                 RainPlan("design", 25.0, 120),
                 (Disturbance("outfall_stage", "all", 1.0),)),
    ScenarioSpec("compound", "Extreme burst, pumps down, high receiving water",
                 RainPlan("design", 50.0, 60, peak_position=0.35),
                 (Disturbance("pump_failure", PUMP_STATION),
                  Disturbance("outfall_stage", "all", 1.0))),
]}


def get_scenario(name: str) -> ScenarioSpec:
    if name not in SCENARIOS:
        raise KeyError(f"no scenario {name!r}; known: {', '.join(SCENARIOS)}")
    return SCENARIOS[name]


# --------------------------------------------------------------------- rain


def gauges(inp: InpFile) -> list[str]:
    return [r[0] for r in inp.rows("RAINGAGES")]


def read_record(start: dt.datetime, end: dt.datetime,
                path: Path | None = None) -> dict[str, dict[dt.datetime, float]]:
    """Measured rain per gauge between two times, minute by minute, from the record."""
    path = Path(path or C.INP.parent / "rg_bellinge_Jun2010_Aug2021.dat")
    out: dict[str, dict[dt.datetime, float]] = {}
    lo, hi = (start.year, start.month, start.day), (end.year, end.month, end.day)
    with path.open() as fh:
        for line in fh:
            p = line.split()
            if len(p) < 7:
                continue
            try:
                key = (int(p[1]), int(p[2]), int(p[3]))
            except ValueError:
                continue
            if key < lo or key > hi:
                continue
            t = dt.datetime(int(p[1]), int(p[2]), int(p[3]), int(p[4]), int(p[5]))
            if start <= t < end:
                out.setdefault(p[0], {})[t] = out.get(p[0], {}).get(t, 0.0) + float(p[6])
    return out


def member_perturbation(spec: ScenarioSpec, k: int) -> tuple[float, float]:
    """(depth multiplier, shift in minutes) for member k. Member 0 is the central one."""
    if k == 0 or spec.members <= 1:
        return 1.0, 0.0
    rng = np.random.default_rng(spec.seed * 1000 + k)
    sigma = math.sqrt(math.log(1 + spec.depth_cv ** 2))
    mult = float(rng.lognormal(-0.5 * sigma ** 2, sigma))
    shift = float(rng.uniform(-spec.shift_min, spec.shift_min))
    return mult, round(shift)


def forecast_rain(spec: ScenarioSpec, issued: dt.datetime, mult: float = 1.0,
                  shift: float = 0.0) -> dict[dt.datetime, float]:
    """Minute-by-minute rain after the issue time for one member, gauge-independent."""
    r = spec.rain
    out: dict[dt.datetime, float] = {}
    if r.kind == "none":
        return out
    if r.kind == "design":
        st = design_storm(r.depth_mm, r.duration_min, step_min=1,
                          peak_position=r.peak_position)
        t = issued + dt.timedelta(minutes=r.delay_min + shift)
        for d in st.depths_mm:
            if d > 0:
                out[t] = float(d) * mult
            t += dt.timedelta(minutes=1)
        return out
    if r.kind == "historical":
        a = dt.datetime.fromisoformat(r.start)
        rec = read_record(a, a + dt.timedelta(hours=spec.horizon_h))
        # the catchment mean of the gauges, so both gauges see one storm
        mins: dict[dt.datetime, list[float]] = {}
        for series in rec.values():
            for t, v in series.items():
                mins.setdefault(t, []).append(v)
        n = max(len(rec), 1)
        for t, vals in mins.items():
            tt = issued + (t - a) + dt.timedelta(minutes=r.delay_min + shift)
            out[tt] = sum(vals) / n * r.scale * mult
        return out
    if r.kind == "series":
        t = issued + dt.timedelta(minutes=r.delay_min + shift)
        for d in r.series:
            if d > 0:
                out[t] = float(d) * mult
            t += dt.timedelta(minutes=1)
        return out
    raise ValueError(f"unknown rain kind {r.kind!r}")


def write_rain(path: Path, gauge_names: list[str],
               measured: dict[str, dict[dt.datetime, float]] | None,
               future: dict[dt.datetime, float], anchor: dt.datetime) -> Path:
    """One SWMM rain file: the measured past per gauge, then the forecast for all.

    Every gauge gets a dry minute at ``anchor``, because SWMM refuses a gauge
    with no record inside the run at all, and a dry scenario has none.
    """
    lines = []
    for g in gauge_names:
        rows = dict((measured or {}).get(g, {}))
        for t, v in future.items():
            rows[t] = rows.get(t, 0.0) + v
        rows.setdefault(anchor, 0.0)
        for t in sorted(rows):
            if rows[t] > 0 or t == anchor:
                lines.append(f"{g} {t.year} {t.month} {t.day} {t.hour} {t.minute} {rows[t]:.5f}")
    path.write_text("\n".join(lines) + "\n")
    return path


def point_gauges(inp: InpFile, filename: str = RAIN_FILE) -> None:
    for row in inp.rows("RAINGAGES"):
        new = [row[0], row[1], row[2], row[3], "FILE", f'"{filename}"', row[0], "MM"]
        inp.set_row("RAINGAGES", row[0], new)


# ------------------------------------------------------------- disturbances


def _set_window(inp: InpFile, start: dt.datetime, report: dt.datetime, end: dt.datetime) -> None:
    for key, t in (("START", start), ("REPORT_START", report), ("END", end)):
        inp.set_option(f"{key}_DATE", t.strftime("%m/%d/%Y"))
        inp.set_option(f"{key}_TIME", t.strftime("%H:%M:%S"))
    inp.set_option("REPORT_STEP", f"00:{REPORT_MIN:02d}:00")
    inp.set_option("THREADS", "1")
    # the model's own sweep and dry-days settings refer to 2012; they are
    # irrelevant with no pollutants but SWMM checks them
    inp.set_option("DRY_DAYS", "0")


def fail_pumps(inp: InpFile, pumps: list[str]) -> None:
    """Hold pumps off for the whole run.

    The pump row is set off with no start-up depth, every control rule that
    names the pump is removed, and a rule is added that switches it off at every
    rule step. The three together survive whatever the model's own controls
    would have done.
    """
    known = {r[0] for r in inp.rows("PUMPS")}
    missing = [p for p in pumps if p not in known]
    if missing:
        raise KeyError(f"no such pump: {', '.join(missing)}")
    for p in pumps:
        row = inp.get_row("PUMPS", p)
        row = (row + ["0"] * 7)[:7]
        row[4], row[5], row[6] = "OFF", "0", "0"
        inp.set_row("PUMPS", p, row)
    lines = inp.sections.get("CONTROLS", [])
    blocks: list[list[str]] = []
    for line in lines:
        if line.strip().upper().startswith("RULE ") or not blocks:
            blocks.append([line])
        else:
            blocks[-1].append(line)
    names = {p.upper() for p in pumps}
    kept = []
    for b in blocks:
        text = " ".join(b).upper()
        if any(re.search(rf"\bPUMP\s+{re.escape(n)}\b", text) for n in names):
            continue
        kept.extend(b)
    for p in pumps:
        kept += ["", f"RULE DT_FAIL_{p}", "IF SIMULATION TIME > 0",
                 f"THEN PUMP {p} STATUS = OFF", "PRIORITY 99"]
    inp.sections["CONTROLS"] = kept


def raise_outfalls(inp: InpFile, target: str, stage_m: float) -> None:
    """Fix outfall water levels at a height above their inverts."""
    rows = inp.rows("OUTFALLS")
    hit = [r for r in rows if target == "all" or r[0] == target]
    if not hit:
        raise KeyError(f"no such outfall: {target}")
    for r in hit:
        elev = float(r[1])
        inp.set_row("OUTFALLS", r[0], [r[0], r[1], "FIXED", f"{elev + stage_m:.3f}", "NO"])


def apply_disturbance(inp: InpFile, twin: Twin, d: Disturbance) -> None:
    if d.kind == "blockage":
        if d.target not in twin.links:
            raise KeyError(f"no such conduit: {d.target}")
        F.apply(inp, twin, F.Fault("blockage", d.target, d.value))
    elif d.kind == "pump_failure":
        fail_pumps(inp, [p.strip() for p in d.target.split(",") if p.strip()])
    elif d.kind == "outfall_stage":
        raise_outfalls(inp, d.target or "all", d.value)
    elif d.kind == "roughness":
        F.apply(inp, twin, F.Fault("roughness", d.target, d.value))
    elif d.kind == "rain_scale":
        F.apply(inp, twin, F.Fault("rain_scf", "all", d.value))
    else:
        raise ValueError(f"unknown disturbance {d.kind!r}")


# ---------------------------------------------------------------- one member


def build_member(spec: ScenarioSpec, k: int, workdir: Path,
                 measured: dict[str, dict[dt.datetime, float]] | None = None,
                 extra: tuple = (), model: Path | None = None) -> tuple[Scenario, dict]:
    """The runnable model for member k, and what was done to it."""
    model = Path(model or C.INP)
    sc = Scenario.from_file(model)
    twin = Twin(InpFile.read(model))
    issued = dt.datetime.fromisoformat(spec.issued)
    start = issued - dt.timedelta(hours=spec.spin_h)
    end = issued + dt.timedelta(hours=spec.horizon_h)
    _set_window(sc.inp, start, issued, end)
    mult, shift = member_perturbation(spec, k)
    future = forecast_rain(spec, issued, mult, shift)
    rain_path = write_rain(workdir / f"rain_{k}.dat", gauges(sc.inp), measured, future,
                           anchor=start)
    point_gauges(sc.inp)
    sc.extras[RAIN_FILE] = rain_path
    for d in tuple(spec.disturbances) + tuple(extra):
        apply_disturbance(sc.inp, twin, d)
    info = {"member": k, "depth_multiplier": round(mult, 3), "shift_min": shift,
            "forecast_rain_mm": round(sum(future.values()), 2),
            "peak_mm_per_h": round(max(future.values(), default=0.0) * 60, 1)}
    return sc, info


# ---------------------------------------------------------------- the network


@dataclass
class Geometry:
    """What a state is judged against at every node: crown and rim."""

    nodes: list[str]
    kinds: list[str]
    invert: np.ndarray
    ground: np.ndarray
    crown: np.ndarray            # highest connected conduit crown, inf if none
    links: list[str]
    conduit: np.ndarray          # bool per link
    diameter: np.ndarray
    qfull: np.ndarray

    @classmethod
    def of(cls, twin: Twin, nodes: list[str], links: list[str]) -> "Geometry":
        crown = {n: -np.inf for n in nodes}
        for l in twin.conduits():
            for end, off in ((l.us, l.in_offset), (l.ds, l.out_offset)):
                nd = twin.nodes.get(end)
                if nd is not None and end in crown:
                    crown[end] = max(crown[end], nd.invert + off + l.geom1)
        get = twin.nodes.get
        return cls(
            nodes=nodes,
            kinds=[get(n).kind if get(n) else "?" for n in nodes],
            invert=np.array([get(n).invert if get(n) else np.nan for n in nodes]),
            ground=np.array([get(n).ground if get(n) else np.nan for n in nodes]),
            crown=np.array([crown[n] if np.isfinite(crown[n]) else np.inf for n in nodes]),
            links=links,
            conduit=np.array([twin.links[l].is_conduit if l in twin.links else False
                              for l in links]),
            diameter=np.array([twin.links[l].geom1 if l in twin.links else 0.0 for l in links]),
            qfull=np.array([twin.links[l].qfull if l in twin.links else 0.0 for l in links]),
        )


def _first(mask: np.ndarray, times: np.ndarray) -> np.ndarray:
    """First time each row is true, NaN where it never is."""
    hit = mask.any(axis=1)
    idx = np.argmax(mask, axis=1)
    return np.where(hit, times[idx], np.nan)


def summarise(res: FullResult, geo: Geometry) -> dict:
    """Per-node and per-conduit state of one run, judged against the geometry."""
    t = res.times
    dt_s = (t[1] - t[0]) * 60.0 if t.size > 1 else REPORT_MIN * 60.0
    junction = np.array([k in ("JUNCTION", "STORAGE") for k in geo.kinds])
    surcharged = (res.head > geo.crown[:, None] + SURCHARGE_TOL_M) & junction[:, None]
    rim = geo.ground - geo.invert
    at_rim = (res.depth >= (rim[:, None] - 0.005)) & (rim[:, None] > 0) & junction[:, None]
    flooding = ((res.flooding > FLOOD_RATE) | at_rim) & junction[:, None]
    full = (res.capacity >= FULL_CAPACITY) & geo.conduit[:, None]
    return {
        "t_surcharge": _first(surcharged, t),
        "t_flood": _first(flooding, t),
        "peak_depth": res.depth.max(axis=1),
        "peak_head": res.head.max(axis=1),
        "freeboard": geo.ground - res.head.max(axis=1),
        "flood_m3": res.flooding.sum(axis=1) * dt_s,
        "surcharge_min": surcharged.sum(axis=1) * dt_s / 60.0,
        "t_full": _first(full, t),
        "peak_capacity": res.capacity.max(axis=1),
        "peak_flow": np.abs(res.flow).max(axis=1),
        "peak_velocity": np.abs(res.velocity).max(axis=1),
    }


# ----------------------------------------------------------- run in parallel


def _worker(args: dict) -> dict:
    """One member in a spawned process. Writes its summaries and series, returns metadata."""
    spec = ScenarioSpec(**args["spec"])
    out = Path(args["out"])
    k = args["member"]
    extra = tuple(Disturbance(**d) for d in args.get("extra", []))
    measured = args.get("measured")
    if measured:
        measured = {g: {dt.datetime.fromisoformat(t): v for t, v in rows.items()}
                    for g, rows in measured.items()}
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="dtf_") as tmp:
        sc, info = build_member(spec, k, Path(tmp), measured, extra, args.get("model"))
        with contextlib.redirect_stdout(io.StringIO()):
            res = sc.run_full(Path(tmp) / "run")
    info["seconds"] = round(time.time() - t0, 1)
    if not res.ok:
        return info | {"ok": False, "error": res.error}
    twin = Twin(InpFile.read(args.get("model") or C.INP))
    geo = Geometry.of(twin, res.nodes, res.links)
    s = summarise(res, geo)
    keep_links = set(args.get("keep_links") or [])
    li = [i for i, l in enumerate(res.links) if l in keep_links] if keep_links else []
    # a consequence run keeps depth only where it is read (the instruments),
    # because a hundred and seventy whole-network series add up
    slim = args.get("keep_nodes")
    ni = [i for i, n in enumerate(res.nodes) if n in set(slim)] if slim else None
    depth = res.depth if ni is None else res.depth[ni]
    np.savez_compressed(
        out / f"{args['tag']}.npz",
        times=res.times.astype(np.float32),
        nodes=np.array(res.nodes), links=np.array(res.links),
        depth=depth.astype(np.float16),
        depth_nodes=np.array(res.nodes if ni is None else [res.nodes[i] for i in ni]),
        flow_keep=res.flow[li].astype(np.float32),
        keep_links=np.array([res.links[i] for i in li]),
        **{f"s_{k2}": np.asarray(v, dtype=np.float32) for k2, v in s.items()},
    )
    return info | {"ok": True, "tag": args["tag"]}


def run_parallel(jobs: list[dict], workers: int) -> list[dict]:
    import multiprocessing as mp
    if workers <= 1 or len(jobs) == 1:
        return [_worker(j) for j in jobs]
    ctx = mp.get_context("spawn")
    with ctx.Pool(processes=min(workers, len(jobs))) as pool:
        return list(pool.imap_unordered(_worker, jobs, chunksize=1))


def _spec_args(spec: ScenarioSpec) -> dict:
    d = asdict(spec)
    d["rain"] = RainPlan(**d["rain"])
    d["disturbances"] = tuple(Disturbance(**x) for x in d["disturbances"])
    return d


def studied_links(twin: Twin, districts: list[str] | None = None) -> list[str]:
    out = []
    for d in districts or C.DISTRICTS:
        out += [l.name for l in twin.district(d)]
    return out


def run_scenario(spec: ScenarioSpec, out_dir: Path | None = None, workers: int = 8,
                 measured: dict | None = None, force: bool = False,
                 model: Path | None = None) -> Path:
    """Run every member of a scenario. Cached on the scenario's name."""
    out = Path(out_dir or FORECAST / spec.name)
    out.mkdir(parents=True, exist_ok=True)
    meta_path = out / "members.json"
    if meta_path.exists() and not force:
        meta = json.loads(meta_path.read_text())
        if meta.get("spec") == json.loads(json.dumps(spec.to_dict())):
            return out
    twin = Twin(InpFile.read(model or C.INP))
    # the studied pipes for the 3D view, and every pump, because pump flow is
    # an instrument channel and the forecast is compared with it
    keep = studied_links(twin) + [l.name for l in twin.links.values() if l.kind == "PUMP"]
    meas = None
    if measured:
        meas = {g: {t.isoformat(): v for t, v in rows.items()} for g, rows in measured.items()}
    jobs = [{"spec": _spec_args(spec), "member": k, "out": str(out), "tag": f"member_{k}",
             "keep_links": keep, "measured": meas, "model": str(model) if model else None}
            for k in range(spec.members)]
    rows = sorted(run_parallel(jobs, workers), key=lambda r: r["member"])
    bad = [r for r in rows if not r.get("ok")]
    if bad:
        raise RuntimeError(f"{len(bad)} member(s) of {spec.name} failed: {bad[0].get('error')}")
    meta_path.write_text(json.dumps({"spec": spec.to_dict(), "members": rows}, indent=1))
    return out


# ------------------------------------------------------------- the ensemble


@dataclass
class Ensemble:
    """A scenario's members, loaded, with what they agree and disagree on."""

    spec: dict
    members: list[dict]
    times: np.ndarray
    nodes: list[str]
    links: list[str]
    depth: np.ndarray                 # members x nodes x times
    keep_links: list[str]
    flow: np.ndarray                  # members x keep_links x times
    s: dict[str, np.ndarray]          # name -> members x elements
    node_index: dict[str, int] = field(default_factory=dict)
    link_index: dict[str, int] = field(default_factory=dict)

    @classmethod
    def load(cls, directory: Path) -> "Ensemble":
        directory = Path(directory)
        meta = json.loads((directory / "members.json").read_text())
        depth, flow, s = [], [], {}
        for r in meta["members"]:
            with np.load(directory / f"{r['tag']}.npz", allow_pickle=False) as z:
                times = z["times"].astype(float)
                nodes = [str(x) for x in z["nodes"]]
                links = [str(x) for x in z["links"]]
                keep = [str(x) for x in z["keep_links"]]
                depth.append(z["depth"].astype(np.float32))
                flow.append(z["flow_keep"])
                for key in z.files:
                    if key.startswith("s_"):
                        s.setdefault(key[2:], []).append(z[key])
        e = cls(meta["spec"], meta["members"], times, nodes, links, np.stack(depth),
                keep, np.stack(flow), {k: np.stack(v) for k, v in s.items()})
        e.node_index = {n: i for i, n in enumerate(nodes)}
        e.link_index = {l: i for i, l in enumerate(links)}
        return e

    @property
    def n(self) -> int:
        return len(self.members)

    def depth_envelope(self, node: str, q: float = 1.0) -> np.ndarray | None:
        """Upper envelope of depth at a node across members; q=1 is the worst member."""
        i = self.node_index.get(node)
        if i is None:
            return None
        d = self.depth[:, i, :]
        return d.max(axis=0) if q >= 1.0 else np.quantile(d, q, axis=0)


def _nanmin(a: np.ndarray, axis=0) -> np.ndarray:
    with np.errstate(all="ignore"):
        allnan = np.all(np.isnan(a), axis=axis)
        filled = np.where(np.isnan(a), np.inf, a)
        m = filled.min(axis=axis)
        return np.where(allnan, np.nan, m)


def _nanmedian(a: np.ndarray, axis=0) -> np.ndarray:
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmedian(a, axis=axis)


def node_risk(e: Ensemble, twin: Twin) -> list[dict]:
    """Every chamber that is predicted to surcharge or flood, worst first."""
    s = e.s
    p_sur = np.mean(~np.isnan(s["t_surcharge"]), axis=0)
    p_fl = np.mean(~np.isnan(s["t_flood"]), axis=0)
    t_sur_first = _nanmin(s["t_surcharge"])
    t_fl_first = _nanmin(s["t_flood"])
    t_sur_med = _nanmedian(s["t_surcharge"])
    t_fl_med = _nanmedian(s["t_flood"])
    out = []
    for i, n in enumerate(e.nodes):
        nd = twin.nodes.get(n)
        if nd is None or nd.kind not in ("JUNCTION", "STORAGE"):
            continue
        if p_sur[i] == 0 and p_fl[i] == 0:
            continue
        level = ("flood" if p_fl[i] >= 0.5 else "flood_possible" if p_fl[i] > 0 else
                 "surcharge" if p_sur[i] >= 0.5 else "surcharge_possible")
        crit = t_fl_first[i] if np.isfinite(t_fl_first[i]) else t_sur_first[i]
        out.append({
            "node": n, "x": nd.x, "y": nd.y, "level": level,
            "p_surcharge": round(float(p_sur[i]), 3), "p_flood": round(float(p_fl[i]), 3),
            "minutes_to_surcharge": _r(t_sur_first[i]),
            "minutes_to_surcharge_median": _r(t_sur_med[i]),
            "minutes_to_flood": _r(t_fl_first[i]),
            "minutes_to_flood_median": _r(t_fl_med[i]),
            "minutes_to_critical": _r(crit),
            "critical_is": "flood" if np.isfinite(t_fl_first[i]) else "surcharge",
            "peak_depth_m": round(float(np.max(s["peak_depth"][:, i])), 3),
            "min_freeboard_m": round(float(np.min(s["freeboard"][:, i])), 3),
            "flood_m3_median": round(float(np.median(s["flood_m3"][:, i])), 1),
            "flood_m3_max": round(float(np.max(s["flood_m3"][:, i])), 1),
            "surcharge_minutes_median": round(float(np.median(s["surcharge_min"][:, i])), 0),
            "chamber_depth_m": round(nd.max_depth, 2),
        })
    rank = {"flood": 0, "flood_possible": 1, "surcharge": 2, "surcharge_possible": 3}
    out.sort(key=lambda r: (rank[r["level"]], -r["p_flood"], -r["p_surcharge"],
                            r["minutes_to_critical"] if r["minutes_to_critical"] is not None else 1e9))
    return out


def conduit_risk(e: Ensemble, twin: Twin) -> list[dict]:
    """Conduits predicted to run full, earliest first."""
    s = e.s
    p_full = np.mean(~np.isnan(s["t_full"]), axis=0)
    t_first = _nanmin(s["t_full"])
    out = []
    for i, l in enumerate(e.links):
        link = twin.links.get(l)
        if link is None or not link.is_conduit or p_full[i] == 0:
            continue
        out.append({
            "conduit": l, "us": link.us, "ds": link.ds,
            "diameter_mm": round(link.geom1 * 1000), "length_m": round(link.length, 1),
            "p_full": round(float(p_full[i]), 3), "minutes_to_full": _r(t_first[i]),
            "peak_capacity": round(float(np.max(s["peak_capacity"][:, i])), 3),
            "peak_flow_m3s": round(float(np.max(s["peak_flow"][:, i])), 4),
            "qfull_m3s": round(link.qfull, 4),
        })
    out.sort(key=lambda r: (-r["p_full"], r["minutes_to_full"] or 1e9))
    return out


def _r(v) -> float | None:
    return None if v is None or not np.isfinite(v) else round(float(v), 0)


def summary(e: Ensemble, twin: Twin) -> dict:
    """The forecast as the console and the recommender read it."""
    nodes = node_risk(e, twin)
    pipes = conduit_risk(e, twin)
    flood_total = e.s["flood_m3"].sum(axis=1)
    return {
        "scenario": e.spec,
        "provenance": "forecast",
        "members": e.members,
        "ensemble_note": (
            f"{e.n} member{'s' if e.n != 1 else ''}; member 0 is the scenario as stated, "
            f"the others scale its depth (cv {e.spec['depth_cv']:.2f}) and shift it by up "
            f"to {e.spec['shift_min']:.0f} min. The spread is an assumed perturbation "
            "model, not a calibrated forecast ensemble, and nothing here has been "
            "validated against a forecast that was later observed."),
        "horizon_min": float(e.times[-1]) if e.times.size else 0.0,
        "step_min": REPORT_MIN,
        "counts": {
            "chambers_flood_likely": sum(r["level"] == "flood" for r in nodes),
            "chambers_flood_possible": sum(r["level"] == "flood_possible" for r in nodes),
            "chambers_surcharge_likely": sum(r["level"] == "surcharge" for r in nodes),
            "chambers_surcharge_possible": sum(r["level"] == "surcharge_possible" for r in nodes),
            "conduits_full": sum(r["p_full"] >= 0.5 for r in pipes),
        },
        "flood_volume_m3": {"median": round(float(np.median(flood_total)), 1),
                            "min": round(float(flood_total.min()), 1),
                            "max": round(float(flood_total.max()), 1)},
        "nodes": nodes,
        "conduits": pipes,
    }
