"""Checks on the coordinate layer and site resolution. No data download needed."""

from __future__ import annotations

import json
import math
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from draintwin.geo import Frame, parse_crs, looks_like_degrees, utm_for, tag_inp, crs_of_inp
from draintwin.site import Sensor, read_sensor_csv

DANISH_WKT = ('PROJCS["ETRS_1989_UTM_Zone_32N",GEOGCS["GCS_ETRS_1989",'
              'DATUM["D_ETRS_1989",SPHEROID["GRS_1980",6378137.0,298.257222101]],'
              'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],'
              'PROJECTION["Transverse_Mercator"],PARAMETER["False_Easting",500000.0],'
              'PARAMETER["False_Northing",0.0],PARAMETER["Central_Meridian",9.0],'
              'PARAMETER["Scale_Factor",0.9996],PARAMETER["Latitude_Of_Origin",0.0],'
              'UNIT["Meter",1.0]]')


def test_prj_wkt_resolves_to_its_epsg_code():
    assert parse_crs(DANISH_WKT).to_epsg() == 25832


def test_geojson_crs_member_and_bare_codes_resolve():
    member = '{"type":"name","properties":{"name":"urn:ogc:def:crs:EPSG::25832"}}'
    assert parse_crs(member).to_epsg() == 25832
    assert parse_crs("25832").to_epsg() == 25832
    assert parse_crs("EPSG:32643").to_epsg() == 32643
    assert parse_crs("") is None and parse_crs("not a crs") is None


def test_metre_grids_are_not_mistaken_for_degrees():
    assert looks_like_degrees([(10.32, 55.34)])
    assert not looks_like_degrees([(586712.67, 6135376.58)])
    assert not looks_like_degrees([(10.32, 55.34), (586712.0, 6135376.0)])


def test_utm_zone_is_picked_from_the_point():
    assert utm_for(10.3, 55.3).to_epsg() == 32632      # Denmark
    assert utm_for(78.4, 17.4).to_epsg() == 32644      # Hyderabad
    assert utm_for(-74.0, 40.7).to_epsg() == 32618     # New York
    assert utm_for(151.2, -33.9).to_epsg() == 32756    # Sydney, south


def test_projected_round_trip_is_exact_to_a_millimetre():
    f = Frame.from_hint(DANISH_WKT)
    x, y = 586712.670, 6135376.580
    lon, lat = f.to_lonlat(x, y)
    bx, by = f.to_xy(lon, lat)
    assert abs(bx - x) < 0.001 and abs(by - y) < 0.001


def test_a_degree_layer_gets_a_metre_working_grid():
    f = Frame.from_hint(None, [(10.32, 55.34), (10.35, 55.36)])
    assert f.source.to_epsg() == 4326
    assert f.working.to_epsg() == 32632
    # ingest must produce metres, or every length downstream is nonsense
    x0, y0 = f.ingest(10.32, 55.34)
    x1, y1 = f.ingest(10.33, 55.34)
    span = math.hypot(x1 - x0, y1 - y0)
    assert 600 < span < 700, span


def test_an_unlabelled_metre_layer_is_refused_rather_than_guessed():
    try:
        Frame.from_hint(None, [(586712.67, 6135376.58)])
    except ValueError as e:
        assert "coordinate system" in str(e)
    else:
        raise AssertionError("a grid with no metadata must not be guessed at")


def test_a_model_remembers_its_grid():
    f = Frame.from_hint(DANISH_WKT)
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "m.inp"
        p.write_text(tag_inp("[TITLE]\nx\n", f))
        assert crs_of_inp(p).to_epsg() == 25832
        p.write_text("[TITLE]\nx\n")
        assert crs_of_inp(p) is None


def test_sensor_columns_are_matched_however_they_are_spelled():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.csv"
        p.write_text("Station;Latitude;Longitude;Measurement\n"
                     "PS-1;55,3325539;10,3240636;water level\n"
                     "PS-2;55.3327774;10.3256327;pumped flow\n")
        rows = read_sensor_csv(p)
    assert [r["name"] for r in rows] == ["PS-1", "PS-2"]
    assert [r["kind"] for r in rows] == ["level", "flow"]
    assert abs(rows[0]["lat"] - 55.3325539) < 1e-6      # comma decimals accepted
    assert abs(rows[1]["lon"] - 10.3256327) < 1e-6


def test_a_sensor_far_from_its_manhole_is_flagged():
    near = Sensor("a", "level", node="N1", match_m=3.0)
    far = Sensor("b", "level", node="N2", match_m=140.0)
    assert not near.doubtful and far.doubtful


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok  {t.__name__}")
        except Exception as e:
            failed += 1
            print(f"FAIL {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed} of {len(tests)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
