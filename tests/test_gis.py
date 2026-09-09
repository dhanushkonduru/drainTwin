"""Checks on the GIS importer that run in a second and need no data download."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from draintwin import gis
from draintwin.inp import InpFile
from draintwin.network import Twin


def three_pipe_network():
    """A short falling main: A to B to C to D, drawn one segment backwards."""
    nodes = [
        gis.Feature({"ManholeRef": "A", "CoverLevel": 12.0, "InvertLevel": 10.0}, [(0.0, 0.0)]),
        gis.Feature({"ManholeRef": "B", "CoverLevel": 11.8, "InvertLevel": 9.5}, [(50.0, 0.0)]),
        gis.Feature({"ManholeRef": "C", "CoverLevel": 11.5, "InvertLevel": 9.0}, [(100.0, 0.0)]),
        gis.Feature({"ManholeRef": "D", "CoverLevel": 11.2, "InvertLevel": 8.4}, [(150.0, 0.0)]),
    ]
    nfields = ["ManholeRef", "CoverLevel", "InvertLevel"]
    links = [
        gis.Feature({"PipeRef": "P1", "FromNode": "A", "ToNode": "B",
                     "Length_m": 50.0, "Diameter_mm": 300,
                     "InvertUp": 10.0, "InvertDown": 9.5}, [(0.0, 0.0), (50.0, 0.0)]),
        gis.Feature({"PipeRef": "P2", "FromNode": "B", "ToNode": "C",
                     "Length_m": 50.0, "Diameter_mm": 300,
                     "InvertUp": 9.5, "InvertDown": 9.0}, [(50.0, 0.0), (100.0, 0.0)]),
        # digitised the wrong way round: the levels say it runs C to D
        gis.Feature({"PipeRef": "P3", "FromNode": "D", "ToNode": "C",
                     "Length_m": 50.0, "Diameter_mm": 400,
                     "InvertUp": 8.4, "InvertDown": 9.0}, [(150.0, 0.0), (100.0, 0.0)]),
    ]
    lfields = ["PipeRef", "FromNode", "ToNode", "Length_m", "Diameter_mm",
               "InvertUp", "InvertDown"]
    return nodes, nfields, links, lfields


def test_field_matching_finds_english_names():
    nodes, nfields, links, lfields = three_pipe_network()
    nmap, _ = gis.match_fields(nfields, gis.NODE_ALIASES)
    lmap, _ = gis.match_fields(lfields, gis.LINK_ALIASES)
    assert nmap["id"] == "ManholeRef"
    assert nmap["invert"] == "InvertLevel"
    assert lmap["us_node"] == "FromNode" and lmap["ds_node"] == "ToNode"
    assert lmap["us_invert"] == "InvertUp" and lmap["ds_invert"] == "InvertDown"


def test_short_aliases_do_not_match_by_prefix():
    """'to' must not swallow a field called Total_Length."""
    fields = ["Total_Length", "FromNode", "ToNode"]
    lmap, _ = gis.match_fields(fields, gis.LINK_ALIASES)
    assert lmap.get("ds_node") == "ToNode"
    assert lmap.get("length") == "Total_Length"


def test_diameters_read_as_millimetres():
    scale, note = gis.infer_diameter_units([300.0, 400.0, 225.0])
    assert scale == 0.001 and "millimetres" in note
    scale, _ = gis.infer_diameter_units([0.3, 0.4, 0.225])
    assert scale == 1.0


def test_direction_is_taken_from_levels():
    res = gis.build(*three_pipe_network())
    assert res.ok
    p3 = res.links["P3"]
    assert (p3.us, p3.ds) == ("C", "D"), "pipe drawn backwards should be flipped"
    assert any("direction" in a for a in p3.assumed)


def test_unsized_pipes_are_kept_and_flagged():
    nodes, nfields, links, lfields = three_pipe_network()
    links[1].attrs["Diameter_mm"] = 0
    res = gis.build(nodes, nfields, links, lfields)
    assert "P2" in res.links, "an unsized pipe must not be dropped"
    assert res.links["P2"].size_known is False
    assert res.links["P2"].diameter > 0, "it should inherit a size from its neighbours"
    assert res.report["counts_size"]["links_with_no_recorded_size"] == 1


def test_writes_a_model_the_twin_can_read(tmp_path=None):
    out = Path(tmp_path or "/tmp") / "gis_test.inp"
    res = gis.build(*three_pipe_network())
    gis.write_inp(res, out, dwf_per_node=1e-5)
    twin = Twin(InpFile.read(out))
    assert len(twin.conduits()) == 3
    assert twin.outfalls(), "the network needs somewhere to discharge"
    val = twin.validate()
    assert val["blocking"] == 0
    assert val["counts"]["adverse_slope"] == 0, "all pipes should now fall downhill"


if __name__ == "__main__":
    import tempfile
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    with tempfile.TemporaryDirectory() as td:
        for fn in fns:
            fn(Path(td)) if fn.__code__.co_argcount else fn()
            print(f"ok  {fn.__name__}")
    print(f"\n{len(fns)} checks passed")
