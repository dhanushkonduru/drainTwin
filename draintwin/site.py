"""A site: everything about one city that the rest of the system must not assume.

The original configuration was a Python file full of Bellinge. Nine sensor
names, the model node each one sits in, the datum each one reports against, the
storms worth simulating and the measured error at every structure were all
typed in by hand from a PDF. None of that transfers to another city.

A site file carries the same information as data. It names a model, states the
grid the model's coordinates are in, and lists the instruments by latitude and
longitude rather than by the model node they happen to correspond to, because a
utility knows where its sensors are and does not know what a hydraulic modeller
called the manhole.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field, asdict
from pathlib import Path

from .geo import Frame, crs_of_inp

# What a channel measures. Level and flow are read out of a simulation
# directly; rain is an input and is not a diagnostic channel.
KINDS = ("level", "flow", "rain")

# How far an instrument may sit from the manhole it is matched to before the
# match is reported as doubtful. Utility sensor coordinates are usually the
# chamber itself, so a good match is a few metres.
MATCH_TOLERANCE_M = 25.0


@dataclass
class Sensor:
    """One instrument, as the utility knows it plus what matching worked out."""

    name: str
    kind: str = "level"
    lat: float | None = None
    lon: float | None = None

    # filled in by matching against the model, or given directly
    node: str = ""
    match_m: float | None = None      # distance from the instrument to that node
    zero: float = 0.0                 # surveyed datum the instrument reports above, m
    zero_source: str = "unset"        # given | model_invert | unset

    # Measured against a window believed healthy. ``bias`` is the twin's
    # standing disagreement with the instrument and is a property of the model,
    # not of the datum, so it is kept apart from ``zero``: mixing them would
    # quietly relabel model error as survey.
    bias: float | None = None         # m, how far observation sits above the twin
    sigma: float | None = None        # m, spread that remains once bias is gone
    note: str = ""

    @property
    def matched(self) -> bool:
        return bool(self.node)

    @property
    def doubtful(self) -> bool:
        return self.match_m is not None and self.match_m > MATCH_TOLERANCE_M

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in ("", None)}


@dataclass
class Site:
    """One city, ready to run."""

    name: str
    model: Path
    frame: Frame
    sensors: list[Sensor] = field(default_factory=list)
    districts: list[str] = field(default_factory=list)
    regimes: dict = field(default_factory=dict)
    roads: Path | None = None          # the street graph, for access planning
    path: Path | None = None

    # ------------------------------------------------------------ channels

    @property
    def level_sensors(self) -> list[str]:
        return [s.node for s in self.sensors if s.kind == "level" and s.matched]

    @property
    def flow_sensors(self) -> list[str]:
        return [s.node for s in self.sensors if s.kind == "flow" and s.matched]

    @property
    def channels(self) -> list[tuple[str, str]]:
        """(where to read it, what to read) pairs, in a stable order.

        Level is a property of a node and flow is a property of a link, which
        is the whole reason the two lists stay separate this far down.
        """
        return ([("node", n) for n in self.level_sensors]
                + [("link", n) for n in self.flow_sensors])

    @property
    def channel_names(self) -> list[str]:
        return [n for _, n in self.channels]

    def sensor_at(self, node: str) -> Sensor | None:
        for s in self.sensors:
            if s.node == node:
                return s
        return None

    @property
    def sigma(self) -> dict[str, float]:
        """Measured per-channel spread, for channels that have one."""
        return {s.node: s.sigma for s in self.sensors
                if s.matched and s.sigma is not None}

    @property
    def zeros(self) -> dict[str, float]:
        return {s.node: s.zero for s in self.sensors if s.matched}

    @property
    def bias(self) -> dict[str, float]:
        """Standing twin-minus-observation offset per channel, where measured."""
        return {s.node: s.bias for s in self.sensors
                if s.matched and s.bias is not None}

    # ---------------------------------------------------------------- io

    @classmethod
    def load(cls, path: str | Path, resolve: bool = True) -> "Site":
        path = Path(path)
        raw = json.loads(path.read_text())
        model = Path(raw["model"])
        if not model.is_absolute():
            model = (path.parent / model).resolve()
        if not model.exists():
            raise FileNotFoundError(f"site {path} names a model that is not there: {model}")

        sensors = [Sensor(**s) for s in _sensor_rows(raw, path)]
        frame = _resolve_frame(raw.get("crs"), model, sensors)

        site = cls(
            name=raw.get("name") or path.stem,
            model=model,
            frame=frame,
            sensors=sensors,
            districts=list(raw.get("districts") or []),
            regimes=dict(raw.get("regimes") or {}),
            roads=_beside(raw.get("roads"), path),
            path=path,
        )
        if resolve:
            site.resolve()
        return site

    def resolve(self, twin=None) -> "Site":
        """Work out anything the file left for geometry to decide.

        A site may be written by hand, or point at a sensor list that names
        instruments and positions and nothing else. Matching those to manholes
        is deterministic given the model, so it happens on load rather than
        being something the operator has to remember to run. Sensors that
        already carry a channel are left alone.
        """
        from . import sensors as _sensors      # local: sensors imports this module

        if all(s.matched or s.kind == "rain" for s in self.sensors):
            return self
        if twin is None:
            from .network import Twin
            twin = Twin.from_file(self.model)
        _sensors.match_to_model(self, twin)
        _sensors.seed_datums_from_model(self, twin)
        return self

    def save(self, path: str | Path | None = None) -> Path:
        path = Path(path or self.path)
        payload = {
            "name": self.name,
            "model": _relative(self.model, path.parent),
            "crs": self.frame.epsg,
            "districts": self.districts,
            "regimes": self.regimes,
            "sensors": [s.to_dict() for s in self.sensors],
        }
        if self.roads:
            payload["roads"] = _relative(self.roads, path.parent)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=1))
        self.path = path
        return path

    # ------------------------------------------------------------ reports

    def summary(self) -> dict:
        matched = [s for s in self.sensors if s.matched]
        return {
            "site": self.name,
            "model": str(self.model),
            "grid": self.frame.describe(),
            "sensors": len(self.sensors),
            "matched": len(matched),
            "doubtful": sum(1 for s in matched if s.doubtful),
            "unmatched": [s.name for s in self.sensors if not s.matched],
            "level_channels": len(self.level_sensors),
            "flow_channels": len(self.flow_sensors),
            "with_measured_sigma": len(self.sigma),
            "calibrated": len(self.bias),
            "districts": self.districts or ["(whole network)"],
            "regimes": sorted(self.regimes),
        }

    def problems(self) -> list[str]:
        """Everything that would make a run misleading rather than merely fail."""
        out: list[str] = []
        if len(self.channels) < 3:
            out.append(f"only {len(self.channels)} usable channels; localisation "
                       "needs at least three to have a direction at all")
        for s in self.sensors:
            if not s.matched:
                out.append(f"sensor {s.name} matched no manhole")
            elif s.doubtful:
                out.append(f"sensor {s.name} is {s.match_m:.0f} m from manhole "
                           f"{s.node}, which is too far to be the same chamber")
            elif s.kind == "level" and s.zero_source == "unset":
                out.append(f"sensor {s.name} has no datum; its readings cannot "
                           "be compared with the twin until one is set")
        if not self.regimes:
            out.append("no simulation windows defined")
        return out


# --------------------------------------------------------------- helpers


def _sensor_rows(raw: dict, site_path: Path) -> list[dict]:
    """Sensors given inline, or in a CSV the site file points at."""
    if raw.get("sensors"):
        return list(raw["sensors"])
    ref = raw.get("sensor_file")
    if not ref:
        return []
    path = Path(ref)
    if not path.is_absolute():
        path = (site_path.parent / path).resolve()
    return read_sensor_csv(path)


def read_sensor_csv(path: str | Path) -> list[dict]:
    """A sensor list as a utility would export it.

    Column names are matched loosely, because every utility spells them
    differently and a column called ``Latitude`` should not need a code change.
    """
    aliases = {
        "name": ("name", "sensor", "id", "tag", "location", "station", "point"),
        "kind": ("kind", "type", "measure", "measurement", "parameter", "unit"),
        "lat": ("lat", "latitude", "y", "ycoord", "northing"),
        "lon": ("lon", "long", "lng", "longitude", "x", "xcoord", "easting"),
        "zero": ("zero", "datum", "offset", "zeropoint", "reference", "z"),
        "node": ("node", "manhole", "chamber", "structure"),
    }
    text = Path(path).read_text(encoding="utf-8-sig")
    dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t")
    rows = list(csv.DictReader(text.splitlines(), dialect=dialect))
    if not rows:
        return []

    headers = [h for h in (rows[0].keys()) if h]
    picked: dict[str, str] = {}
    for canon, names in aliases.items():
        for h in headers:
            key = "".join(ch for ch in h.lower() if ch.isalnum())
            if key in names and h not in picked.values():
                picked[canon] = h
                break
    if "name" not in picked:
        raise ValueError(f"{path}: no column that could be the sensor name; "
                         f"found {headers}")

    out = []
    for r in rows:
        rec: dict = {"name": str(r[picked["name"]]).strip()}
        if not rec["name"]:
            continue
        for canon in ("kind", "node"):
            if canon in picked and r.get(picked[canon]):
                rec[canon] = str(r[picked[canon]]).strip().lower()
        for canon in ("lat", "lon", "zero"):
            if canon in picked and r.get(picked[canon]) not in (None, ""):
                try:
                    rec[canon] = float(str(r[picked[canon]]).replace(",", "."))
                except ValueError:
                    pass
        rec["kind"] = _normalise_kind(rec.get("kind", "level"))
        out.append(rec)
    return out


def _normalise_kind(value: str) -> str:
    v = (value or "").lower()
    if any(w in v for w in ("flow", "discharge", "m3", "pump")):
        return "flow"
    if any(w in v for w in ("rain", "precip", "gauge", "mm")):
        return "rain"
    return "level"


def _resolve_frame(crs_hint, model: Path, sensors: list[Sensor]) -> Frame:
    """The site's grid: what it says, else what the model was stamped with."""
    if crs_hint:
        return Frame.from_crs(crs_hint)
    stamped = crs_of_inp(model)
    if stamped is not None:
        return Frame.from_crs(stamped)
    raise ValueError(
        f"the site does not say what grid {model.name} is in, and the model "
        "carries no stamp. Add \"crs\": \"EPSG:...\" to the site file.")


def _beside(ref, site_path: Path) -> Path | None:
    """A path stored in a site file, read relative to that file."""
    if not ref:
        return None
    p = Path(ref)
    return p if p.is_absolute() else (site_path.parent / p).resolve()


def _relative(target: Path, base: Path) -> str:
    """A path to the model that means the same thing from wherever the site sits.

    Paths in a site file are read relative to the file, so writing one relative
    to whatever directory the shell happened to be in silently produces a site
    that only loads from that directory. ``os.path.relpath`` walks up with
    ``..`` where it has to, which ``Path.relative_to`` will not do.
    """
    import os
    target, base = Path(target).resolve(), Path(base).resolve()
    if target.drive != base.drive:
        return str(target)
    return os.path.relpath(target, base)
