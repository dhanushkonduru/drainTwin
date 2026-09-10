"""Rain, which a GIS export never contains and a twin cannot work without.

A blockage announces itself when pipes are full. In dry weather the flow is a
trickle and choking a pipe moves no level a meter can resolve, so a network with
no rain is a network with no detectable faults. That is not a modelling opinion:
on a GIS-only import with no rain, the strongest blockage signature across sixty
pipes was 0.2 against a threshold of 3.8.

Two ways to get rain into a model. Point it at the utility's own gauge records,
which is what operational use requires, because matching a real observation only
means something if the twin saw the same storm. Or synthesise a design storm,
which is enough to answer "could we ever see a blockage here" before any data
exists.

The synthetic storm is a Chicago hyetograph: a single peaked burst, front- or
centre-loaded, of a stated depth and duration. Its shape comes from a generic
temperate intensity-duration curve and is not local to anywhere. It is honest
for sizing and coverage work and dishonest for anything compared against a real
measurement, which is why the two paths are kept separate and labelled.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# A generic intensity-duration-frequency curve, i = A / (t + B)^C with t in
# minutes. The constants set the shape of the burst only; the result is
# rescaled to whatever depth is asked for, so they do not set the size.
IDF_A, IDF_B, IDF_C = 750.0, 8.0, 0.78

# Where the peak sits within the storm. 0.4 is the usual choice for urban
# design work: rain arrives, peaks a little before halfway, and tails off.
DEFAULT_PEAK_POSITION = 0.4


@dataclass
class RainSeries:
    """A rain record a SWMM model can be pointed at."""

    gauge: str
    start: dt.datetime
    step_min: int
    depths_mm: np.ndarray          # per step, not intensities
    source: str                    # "measured" or a description of the synthesis

    @property
    def total_mm(self) -> float:
        return float(self.depths_mm.sum())

    @property
    def duration_min(self) -> int:
        return int(len(self.depths_mm) * self.step_min)

    @property
    def peak_mm_per_h(self) -> float:
        return float(self.depths_mm.max()) * (60.0 / self.step_min)

    def window(self, lead_h: float = 2.0, tail_h: float = 10.0) -> dict:
        """A simulation window around this storm.

        The lead lets the model settle into its dry-weather flow before the rain
        arrives, and the tail is long enough for the network to drain, because a
        blockage shows most clearly in how slowly a structure comes back down.
        """
        begin = self.start - dt.timedelta(hours=lead_h)
        end = self.start + dt.timedelta(minutes=self.duration_min) + dt.timedelta(hours=tail_h)
        return {
            "start_date": begin.strftime("%m/%d/%Y"), "start_time": begin.strftime("%H:%M:%S"),
            "report_date": self.start.strftime("%m/%d/%Y"),
            "report_time": self.start.strftime("%H:%M:%S"),
            "end_date": end.strftime("%m/%d/%Y"), "end_time": end.strftime("%H:%M:%S"),
            "note": (f"{self.total_mm:.1f} mm over {self.duration_min / 60:.1f} h, "
                     f"peak {self.peak_mm_per_h:.0f} mm/h ({self.source})"),
        }

    def write_dat(self, path: str | Path) -> Path:
        """SWMM's own rain file format: gauge, then the date and the depth."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = []
        t = self.start
        for d in self.depths_mm:
            lines.append(f"{self.gauge} {t.year} {t.month} {t.day} "
                         f"{t.hour} {t.minute} {d:.5f}")
            t += dt.timedelta(minutes=self.step_min)
        path.write_text("\n".join(lines) + "\n")
        return path


def design_storm(depth_mm: float, duration_min: int = 120, step_min: int = 5,
                 peak_position: float = DEFAULT_PEAK_POSITION,
                 start: dt.datetime | None = None,
                 gauge: str = "rg1") -> RainSeries:
    """A single peaked burst of a stated depth, Chicago-shaped."""
    if duration_min <= 0 or step_min <= 0 or duration_min % step_min:
        raise ValueError("duration must be a positive whole number of steps")
    r = min(max(peak_position, 0.05), 0.95)
    n = duration_min // step_min
    peak_at = r * duration_min

    inten = np.empty(n)
    for i in range(n):
        t = (i + 0.5) * step_min
        if t <= peak_at:
            tb = (peak_at - t) / r
            inten[i] = IDF_A * ((1 - IDF_C) * tb + IDF_B) / (tb + IDF_B) ** (IDF_C + 1)
        else:
            ta = (t - peak_at) / (1 - r)
            inten[i] = IDF_A * ((1 - IDF_C) * ta + IDF_B) / (ta + IDF_B) ** (IDF_C + 1)

    depths = inten / inten.sum() * depth_mm       # shape from the curve, size from the ask
    return RainSeries(gauge, start or dt.datetime(2024, 6, 1, 12, 0), step_min, depths,
                      f"synthetic Chicago storm, peak at {r:.0%} of the duration")


def read_dat(path: str | Path, gauge: str | None = None) -> RainSeries:
    """Read a SWMM rain file, keeping one gauge."""
    rows = []
    for line in Path(path).read_text().splitlines():
        parts = line.split()
        if len(parts) < 7 or line.lstrip().startswith(";"):
            continue
        name = parts[0]
        if gauge and name != gauge:
            continue
        try:
            y, mo, d, h, mi = (int(v) for v in parts[1:6])
            rows.append((dt.datetime(y, mo, d, h, mi), float(parts[6]), name))
        except ValueError:
            continue
    if not rows:
        raise ValueError(f"{path}: no readable rows"
                         + (f" for gauge {gauge!r}" if gauge else ""))
    rows.sort()
    steps = {int((b[0] - a[0]).total_seconds() // 60) for a, b in zip(rows, rows[1:])}
    step = min(s for s in steps if s > 0) if steps else 1
    return RainSeries(rows[0][2], rows[0][0], step,
                      np.array([r[1] for r in rows]), "measured")


def wettest_window(series: RainSeries, hours: float = 6.0) -> tuple[dt.datetime, float]:
    """The heaviest stretch in a long record, which is where a fault will show."""
    span = max(1, int(hours * 60 / series.step_min))
    if span >= len(series.depths_mm):
        return series.start, series.total_mm
    csum = np.concatenate([[0.0], np.cumsum(series.depths_mm)])
    totals = csum[span:] - csum[:-span]
    i = int(np.argmax(totals))
    return (series.start + dt.timedelta(minutes=i * series.step_min),
            float(totals[i]))


def gauge_section(series: RainSeries, filename: str) -> list[str]:
    """The [RAINGAGES] rows pointing a model at a rain file."""
    return [
        ";;Name           Format    Interval SCF      Source",
        f"{series.gauge:<16} VOLUME    {series.step_min // 60:02d}:"
        f"{series.step_min % 60:02d}    1        FILE       "
        f'"{filename}"        {series.gauge}     MM',
    ]
