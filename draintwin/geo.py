"""The coordinate layer: degrees at the edges, metres in the middle.

Every hydraulic and access calculation in this project is a distance. Pipe
length, hose reach, the walk from a carriageway to a cover: none of them can be
done in degrees, because a degree of longitude is 111 km at the equator and
64 km in Denmark. So the working coordinate system is always a projected one in
metres, and latitude and longitude exist only where the system meets the
outside world -- a utility's GIS export coming in, a web map going out.

A city is not asked which grid it uses. The grid is read from whatever metadata
the source carries, and inferred from the numbers themselves when it carries
none.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from pyproj import CRS, Transformer

WGS84 = "EPSG:4326"

# A comment line the importer leaves in a written .inp so the model remembers
# which grid its coordinates are in. SWMM has no field for this.
CRS_TAG = ";; DRAINTWIN-CRS:"


# ------------------------------------------------------------------ parsing


def parse_crs(hint: str | None) -> CRS | None:
    """Best effort read of whatever a layer offered as its coordinate system.

    Accepts the WKT out of a shapefile ``.prj``, the ``crs`` member of a
    GeoJSON, a bare ``EPSG:25832`` or a bare number. Returns None rather than
    raising, because an unreadable hint is normal and is handled by inference.
    """
    if not hint:
        return None
    text = str(hint).strip()
    if not text:
        return None

    # a GeoJSON crs member, which nests the name a couple of levels down
    if text.startswith("{"):
        try:
            obj = json.loads(text)
        except ValueError:
            return None
        name = (obj.get("properties") or {}).get("name") or obj.get("name")
        if not name:
            return None
        text = str(name)
        # urn:ogc:def:crs:EPSG::25832
        if "::" in text:
            text = "EPSG:" + text.rsplit("::", 1)[1]

    for attempt in (text, f"EPSG:{text}"):
        try:
            return CRS.from_user_input(attempt)
        except Exception:
            continue
    try:
        return CRS.from_wkt(text)
    except Exception:
        return None


def looks_like_degrees(points) -> bool:
    """Do these coordinates sit inside the range longitude and latitude occupy?

    Projected grids in metres carry six- and seven-figure numbers, so the test
    is not close. A city whose easting genuinely falls under 180 would have to
    sit on a grid with no false easting, which none of the national ones do.
    """
    n = ok = 0
    for x, y in points:
        if x is None or y is None or math.isnan(x) or math.isnan(y):
            continue
        n += 1
        if -180.0 <= x <= 180.0 and -90.0 <= y <= 90.0:
            ok += 1
    return n > 0 and ok == n


def utm_for(lon: float, lat: float) -> CRS:
    """The UTM zone containing a point, as a metre grid.

    UTM is the right default working grid for a city: it is metric, it is
    defined worldwide, and distortion inside one zone is under a part in a
    thousand, which is far below the accuracy of any invert level in a utility
    database.
    """
    zone = int((lon + 180.0) // 6.0) + 1
    zone = min(max(zone, 1), 60)
    return CRS.from_epsg((32600 if lat >= 0 else 32700) + zone)


# ------------------------------------------------------------------ frame


@dataclass
class Frame:
    """A city's coordinate frame: the grid its data is in, and how to leave it.

    ``source`` is what the incoming layer used. ``working`` is the metre grid
    everything downstream computes in. Usually they are the same object, and
    the conversion is a no-op; they differ when the source arrived in degrees.
    """

    source: CRS
    working: CRS

    # ------------------------------------------------------------ builders

    @classmethod
    def from_hint(cls, hint: str | None, points=()) -> "Frame":
        """Resolve a frame from layer metadata, falling back to the numbers."""
        crs = parse_crs(hint)
        if crs is None:
            crs = CRS.from_user_input(WGS84) if looks_like_degrees(points) else None
        if crs is None:
            raise ValueError(
                "could not determine the coordinate system of this layer. "
                "Supply it explicitly, for example --crs EPSG:25832")
        return cls.from_crs(crs, points)

    @classmethod
    def from_crs(cls, crs: CRS | str, points=()) -> "Frame":
        crs = crs if isinstance(crs, CRS) else CRS.from_user_input(crs)
        if crs.is_projected and _is_metric(crs):
            return cls(crs, crs)
        # geographic, or projected in feet: pick a metre grid from the centroid
        pts = [p for p in points if p[0] is not None and not math.isnan(p[0])]
        if not pts:
            raise ValueError("a geographic layer needs at least one point to "
                             "choose a working grid from")
        if crs.is_geographic:
            lon = sum(p[0] for p in pts) / len(pts)
            lat = sum(p[1] for p in pts) / len(pts)
        else:
            to_deg = Transformer.from_crs(crs, WGS84, always_xy=True)
            lons, lats = zip(*(to_deg.transform(x, y) for x, y in pts))
            lon, lat = sum(lons) / len(lons), sum(lats) / len(lats)
        return cls(crs, utm_for(lon, lat))

    # --------------------------------------------------------- conversions

    def __post_init__(self) -> None:
        self._in = Transformer.from_crs(self.source, self.working, always_xy=True)
        self._to_deg = Transformer.from_crs(self.working, WGS84, always_xy=True)
        self._from_deg = Transformer.from_crs(WGS84, self.working, always_xy=True)

    def ingest(self, x: float, y: float) -> tuple[float, float]:
        """A source coordinate as working metres."""
        if self.source == self.working:
            return float(x), float(y)
        return self._in.transform(x, y)

    def to_lonlat(self, x: float, y: float) -> tuple[float, float]:
        """Working metres as (longitude, latitude) in degrees."""
        return self._to_deg.transform(x, y)

    def to_xy(self, lon: float, lat: float) -> tuple[float, float]:
        """(longitude, latitude) in degrees as working metres."""
        return self._from_deg.transform(lon, lat)

    def bounds_lonlat(self, points) -> tuple[float, float, float, float]:
        """(min lon, min lat, max lon, max lat) around working-metre points."""
        deg = [self.to_lonlat(x, y) for x, y in points
               if x is not None and not math.isnan(x)]
        if not deg:
            raise ValueError("no points to bound")
        lons = [d[0] for d in deg]
        lats = [d[1] for d in deg]
        return min(lons), min(lats), max(lons), max(lats)

    # --------------------------------------------------------- persistence

    @property
    def epsg(self) -> str:
        code = self.working.to_epsg()
        return f"EPSG:{code}" if code else self.working.to_wkt()

    def describe(self) -> dict:
        return {
            "source": _name(self.source),
            "working": _name(self.working),
            "reprojected": self.source != self.working,
        }


def _is_metric(crs: CRS) -> bool:
    try:
        return crs.axis_info[0].unit_name in ("metre", "meter")
    except (IndexError, AttributeError):
        return False


def _name(crs: CRS) -> str:
    code = crs.to_epsg()
    return f"EPSG:{code}" if code else crs.name


# ------------------------------------------------- remembering it in a model


def tag_inp(text: str, frame: Frame) -> str:
    """Stamp a model's coordinate system into its own header."""
    line = f"{CRS_TAG} {frame.epsg}"
    lines = [l for l in text.splitlines() if not l.startswith(CRS_TAG)]
    return "\n".join([line] + lines) + "\n"


def crs_of_inp(path: str | Path) -> CRS | None:
    """Read back a stamp left by :func:`tag_inp`, if there is one."""
    with Path(path).open("r", encoding="utf-8", errors="replace") as fh:
        for _ in range(40):
            line = fh.readline()
            if not line:
                break
            if line.startswith(CRS_TAG):
                return parse_crs(line[len(CRS_TAG):].strip())
    return None
