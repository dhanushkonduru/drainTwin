"""Reading a utility's recorded measurements and putting them on the twin's clock.

Two things make this less trivial than loading a CSV.

A utility exports whatever its historian produces, so the columns are never
named the same way twice, and the value may be an elevation above sea level or
a depth above some local plate. Guessing wrong inverts the sign of every
residual, so the choice is inferred from the model's own geometry and then
stated, rather than assumed.

And observations are recorded on a wall clock at whatever interval the logger
uses, while a simulation produces samples at its own reporting step from its
own start date. The two have to be put on one clock before a difference between
them means anything.
"""

from __future__ import annotations

import gzip
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .network import Twin
from .site import Site

TIME_NAMES = ("time", "timestamp", "datetime", "date", "t")
VALUE_NAMES = ("value_no_errors", "value", "level", "depth", "reading",
               "measurement", "flow", "result")
ID_NAMES = ("node", "sensor", "location", "tag", "id", "station", "name")


@dataclass
class Series:
    channel: str
    values: pd.Series          # indexed by timestamp, in the twin's own units
    reading: str               # elevation | depth | flow
    source: Path
    column: str = ""           # which column the values came from
    dropped: int = 0           # rows removed by quality flags
    repaired: bool = False     # values come from a gap-filled column
    note: str = ""


def _open(path: Path):
    return gzip.open(path, "rt") if path.suffix == ".gz" else path.open("r")


def _pick(columns, names, exclude=()) -> str | None:
    lower = {c.lower().replace(" ", "").replace("_", ""): c for c in columns}
    for n in names:
        key = n.replace("_", "")
        if key in lower and lower[key] not in exclude:
            return lower[key]
    return None


def _candidates(columns, exclude=()) -> list[str]:
    """Every column that could hold the measurement, best name first."""
    lower = {c.lower().replace(" ", "").replace("_", ""): c for c in columns}
    return [lower[n.replace("_", "")] for n in VALUE_NAMES
            if n.replace("_", "") in lower and lower[n.replace("_", "")] not in exclude]


def _choose_column(df, cols: list[str]) -> tuple[str, bool, str]:
    """Which column to believe, given that cleaned columns are often empty.

    An archive's error-free column is the honest one: where cleaning could not
    salvage a reading it leaves a gap. But some instruments are mostly gaps, and
    a channel dropped for that reason is a channel the operator loses entirely.
    So a much fuller column is used instead when the clean one is nearly empty,
    and the series is marked as repaired so that nothing downstream reports a
    confident number derived from filled-in values without saying so.
    """
    cover = {c: float(pd.to_numeric(df[c], errors="coerce").notna().mean()) for c in cols}
    first = cols[0]
    if cover[first] >= 0.5:
        return first, False, ""
    better = max(cols, key=lambda c: cover[c])
    if cover[better] > cover[first] + 0.3:
        return better, True, (
            f"{first!r} was {1 - cover[first]:.0%} empty, which is the archive "
            f"marking those readings as errors; fell back to {better!r}, which "
            "is gap-filled. Treat anything measured here as provisional.")
    return first, False, ""


def infer_reading(values: pd.Series, twin: Twin, node: str) -> str:
    """Is this column an elevation above datum, or a depth above the invert?

    Decided against the model rather than against a convention: a depth lives
    between zero and the chamber depth, an elevation lives around the invert
    level, and in a real network those two ranges are hundreds of metres apart.
    """
    n = twin.nodes.get(node)
    med = float(np.nanmedian(values.values)) if len(values) else 0.0
    if n is None:
        return "elevation" if abs(med) > 50 else "depth"
    if n.invert - 2.0 <= med <= n.ground + 5.0 and abs(n.invert) > 5.0:
        return "elevation"
    if -0.5 <= med <= max(n.max_depth, 1.0) + 3.0:
        return "depth"
    return "elevation" if abs(med - n.invert) < abs(med) else "depth"


def read_folder(folder: str | Path, site: Site, twin: Twin,
                quality_flags: tuple[str, ...] = ("frozen", "outlier", "outbound",
                                                  "frozen_high", "man_remove")
                ) -> dict[str, Series]:
    """Every observation file in a folder, keyed by the channel it belongs to.

    A file is tied to a channel by an identifier column if it has one, and
    otherwise by its own filename, because exports are very often one file per
    instrument named after the instrument.
    """
    folder = Path(folder)
    known = {s.name.lower(): s for s in site.sensors if s.matched}
    known |= {s.node.lower(): s for s in site.sensors if s.matched}

    out: dict[str, Series] = {}
    for path in sorted(folder.glob("*.csv")) + sorted(folder.glob("*.csv.gz")):
        with _open(path) as fh:
            df = pd.read_csv(fh)
        if df.empty:
            continue
        tcol = _pick(df.columns, TIME_NAMES)
        if tcol is None:
            continue

        idcol = _pick(df.columns, ID_NAMES)
        tag = str(df[idcol].iloc[0]) if idcol else path.name.split(".")[0]
        sensor = known.get(tag.lower())
        if sensor is None:                       # try the filename as a prefix
            stem = path.name.split(".")[0].lower()
            sensor = next((s for k, s in known.items() if stem.startswith(k)), None)
        if sensor is None:
            continue

        cols = _candidates(df.columns, exclude=(tcol,))
        if not cols:
            continue
        vcol, repaired, note = _choose_column(df, cols)

        keep = pd.Series(True, index=df.index)
        dropped = 0
        for flag in quality_flags:
            if flag in df.columns:
                bad = df[flag].astype(str).str.lower().isin(("true", "1", "yes"))
                dropped += int(bad.sum())
                keep &= ~bad

        values = pd.to_numeric(df[vcol], errors="coerce").where(keep)
        idx = pd.to_datetime(df[tcol], errors="coerce")
        ser = pd.Series(values.values, index=idx).sort_index()
        ser = ser[~ser.index.duplicated() & ser.index.notna()]
        if ser.dropna().empty:
            continue

        kind = ("flow" if sensor.kind == "flow"
                else infer_reading(ser.dropna(), twin, sensor.node))
        if kind == "elevation":
            ser = ser - sensor.zero              # onto the twin's depth-above-invert
            kind = "depth"

        prev = out.get(sensor.node)
        if prev is not None and prev.values.notna().sum() >= ser.notna().sum():
            continue                            # keep whichever record is fuller
        out[sensor.node] = Series(sensor.node, ser, kind, path, vcol,
                                  dropped, repaired, note)
    return out


def align(series: dict[str, Series], start: pd.Timestamp,
          minutes: np.ndarray, tolerance_min: float = 3.0) -> dict[str, np.ndarray]:
    """Resample observations onto the simulation's own sample times.

    Nearest-value with a tolerance, not interpolation: a gap in the record
    should stay a gap, because a detector that quietly invents readings across
    an outage will report the outage as a fault.
    """
    stamps = start + pd.to_timedelta(np.asarray(minutes, dtype=float), unit="m")
    tol = pd.Timedelta(minutes=tolerance_min)
    return {name: s.values.reindex(stamps, method="nearest", tolerance=tol).values
            for name, s in series.items()}


def window_start(regime: dict) -> pd.Timestamp:
    """The wall-clock instant a simulation's reported samples begin at."""
    return pd.Timestamp(f"{regime['report_date']} {regime['report_time']}")


def coverage(aligned: dict[str, np.ndarray]) -> dict[str, float]:
    return {k: round(float(np.isfinite(v).mean()), 3) for k, v in aligned.items()}
