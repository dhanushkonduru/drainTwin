"""Checks on detection over a moving clock.

The first three are fast and need no data. The last two replay the July 2020
archive through the live engine and need the feed built first
(scripts/build_live.py); they are skipped, and say so, when it is not there.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from draintwin import live as LV
from draintwin import localize as L


def test_white_null_reproduces_the_published_threshold():
    # same seed, same draws, same descriptor: the live threshold for a full
    # window must be the one the evaluation reported, not merely close to it
    got = LV.window_thresholds(15, 145)[-1]
    want = L.detection_threshold(15, 145, LV.MODE, LV.SMOOTH, LV.ALPHA)
    assert abs(got - want) < 1e-9, (got, want)


def test_memory_raises_the_threshold():
    # residuals that stay put are not averaged away by smoothing, so the same
    # false-alarm rate needs a higher line
    white = LV.window_thresholds(10, 145)[-1]
    ar = LV.window_thresholds(10, 145, np.full(10, 0.95))[-1]
    assert ar > white * 1.3, (white, ar)


def test_a_channel_with_no_readings_is_left_out_of_the_null():
    with_gap = LV.window_thresholds(10, 145, np.r_[np.full(9, 0.9), np.nan])[-1]
    nine = LV.window_thresholds(9, 145, np.full(9, 0.9))[-1]
    ten = LV.window_thresholds(10, 145, np.full(10, 0.9))[-1]
    assert abs(with_gap - nine) < abs(with_gap - ten), (with_gap, nine, ten)


def _replay():
    if not (LV.LIVE / "replay.npz").exists():
        return None
    return LV.Engine("replay")


def _at(engine, stamp: str) -> int:
    f = engine.feed
    return int((pd.Timestamp(stamp) - f.start) / pd.Timedelta(minutes=f.meta["step_min"]))


def test_the_healthy_storm_is_not_called_a_blockage():
    e = _replay()
    if e is None:
        print("   skipped: no replay feed, run scripts/build_live.py")
        return
    run = e.run()
    inc = e.incident(run, _at(e, "2020-07-21 12:00"))
    # the 20 July storm may disagree with the twin, but the gate must not
    # blame a pipe for it: nothing was blocked until the 23rd
    assert inc is None or inc["status"] == "dismissed", inc and inc["status"]


def test_the_documented_blockage_is_found_and_named():
    e = _replay()
    if e is None:
        print("   skipped: no replay feed, run scripts/build_live.py")
        return
    run = e.run()
    inc = e.incident(run, _at(e, "2020-07-26 12:00"))
    assert inc is not None and inc["status"] == "asserted", inc and inc["status"]
    opened = pd.Timestamp(inc["opened_at"])
    assert pd.Timestamp("2020-07-23") <= opened < pd.Timestamp("2020-07-24"), opened
    shortlist = [c["conduit"] for c in inc["latest"]["candidates"]]
    assert e.feed.meta["documented"]["conduit"] in shortlist, shortlist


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
