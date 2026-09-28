"""The HTTP API, exercised through a real server on a spare port.

Needs the live feeds; the scenario routes also need scripts/build_forecast.py.
"""

from __future__ import annotations

import json
import sys
import threading
import urllib.error
import urllib.request
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import scripts.serve as SV  # noqa: E402
from draintwin import forecast as FC  # noqa: E402
from draintwin import live as LV  # noqa: E402
from draintwin import room as R  # noqa: E402

_srv = None
BASE = ""


def _start():
    global _srv, BASE
    if _srv is None:
        ThreadingHTTPServer.daemon_threads = True
        _srv = ThreadingHTTPServer(("127.0.0.1", 0), SV.Handler)
        threading.Thread(target=_srv.serve_forever, daemon=True).start()
        BASE = f"http://127.0.0.1:{_srv.server_address[1]}"
    return BASE


def get(path, timeout=300):
    try:
        with urllib.request.urlopen(_start() + path, timeout=timeout) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def post(path, body, raw=None):
    data = raw if raw is not None else json.dumps(body).encode()
    req = urllib.request.Request(_start() + path, data=data, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def _live():
    return (LV.LIVE / "replay.npz").exists()


def _tick(stamp):
    import pandas as pd
    return int((pd.Timestamp(stamp) - pd.Timestamp("2020-07-18 00:00")) / pd.Timedelta(minutes=5))


def test_the_scenario_list_says_what_is_built():
    code, d = get("/api/scenarios")
    assert code == 200
    names = {s["name"]: s for s in d["scenarios"]}
    assert set(FC.SCENARIOS) == set(names)
    assert all("build" in s for s in d["scenarios"])


def test_a_built_scenario_comes_with_risk_series_and_a_work_list():
    if not (FC.FORECAST / "heavy" / "summary.json").exists() or not _live():
        print("   skipped: heavy scenario or feeds not built")
        return
    code, d = get("/api/forecast/scenario?name=heavy")
    assert code == 200, d
    assert d["summary"]["provenance"] == "forecast"
    s = d["series"]
    assert len(s["depth"]) == len(s["times"]) and len(s["depth"][0]) == len(s["nodes"])
    plan = d["plan"]
    assert plan["preventive"], "no preventive work for a heavy storm"
    for r in plan["preventive"]:
        assert r["provenance"] == "recommended_action" and r["derived_from"] == "predicted_risk"
        assert r["status"] == "refused" or (r["chamber"] and r["tool"] and r["safety"])


def test_unknown_things_are_404_and_bad_input_is_400():
    assert get("/api/forecast/scenario?name=no_such")[0] == 404
    assert get("/api/nothing_here")[0] == 404
    assert get("/api/room/state?room=../../etc")[0] == 400
    assert post("/api/room/note", None, raw=b"{not json")[0] == 400
    if _live():
        code, d = post("/api/intervene", {"feed": "replay", "i": 5})
        assert code == 400 and "no asserted incident" in d["error"], (code, d)


def test_lifecycle_and_recommendation_ride_on_the_incident():
    if not _live():
        print("   skipped: no feeds")
        return
    code, d = get(f"/api/incident?feed=replay&i={_tick('2020-07-23 21:10')}")
    assert code == 200
    inc = d["incident"]
    assert inc["lifecycle"]["state"] == "asserted", inc["lifecycle"]["state"]
    rec = inc["recommendation"]
    assert rec["trigger"] == "confirmed" and rec["safety"]["basis"]
    code, lc = get(f"/api/lifecycle?feed=replay&i={_tick('2020-07-21 12:00')}")
    assert lc["state"] == "dismissed", lc["state"]


def test_the_stream_carries_the_lifecycle_on_every_tick():
    if not _live():
        print("   skipped: no feeds")
        return
    i = _tick("2020-07-23 21:00")
    with urllib.request.urlopen(f"{_start()}/api/stream?feed=replay&from={i}&speed=60", timeout=60) as r:
        events, cur = [], {}
        for raw in r:
            line = raw.decode().strip()
            if line.startswith("event:"):
                cur = {"event": line[6:].strip()}
            elif line.startswith("data:"):
                cur["data"] = json.loads(line[5:])
                events.append(cur)
                if sum(e["event"] == "tick" for e in events) >= 4:
                    break
    ticks = [e["data"] for e in events if e["event"] == "tick"]
    assert all("lifecycle" in t for t in ticks)
    assert any(t.get("incident") and t["incident"].get("lifecycle") for t in ticks)
    assert {t["lifecycle"]["state"] for t in ticks} <= {"evaluating", "asserted"}


def test_the_worklist_route_merges_confirmed_and_preventive_work():
    if not _live() or not (FC.FORECAST / "heavy" / "summary.json").exists():
        print("   skipped: needs feeds and the heavy scenario")
        return
    code, w = get(f"/api/worklist?feed=replay&i={_tick('2020-07-23 21:10')}&scenario=heavy")
    assert code == 200 and w["confirmed"] and w["items"][0]["trigger"] == "confirmed", w.get("confirmed")
    code, quiet = get(f"/api/worklist?feed=replay&i={_tick('2020-07-19 12:00')}&scenario=heavy")
    assert quiet["confirmed"] is None and quiet["items"]


def test_two_operators_see_each_other_and_share_notes():
    room = f"test-{uuid.uuid4().hex[:8]}"
    try:
        assert post("/api/room/presence", {"room": room, "user": "a", "name": "Ana",
                                            "camera": [1, 2, 3], "target": [0, 0, 0]})[0] == 200
        assert post("/api/room/presence", {"room": room, "user": "b", "name": "Bo",
                                            "selected": "G71F265_G71F070_l2"})[0] == 200
        code, st = get(f"/api/room/state?room={room}")
        assert {p["name"] for p in st["presence"]} == {"Ana", "Bo"}
        code, n = post("/api/room/note", {"room": room, "user": "a", "name": "Ana",
                                          "asset": "pipe:G71F265_G71F070_l2", "text": "jetted 2019"})
        assert code == 200 and n["id"]
        assert post("/api/room/note", {"room": room, "user": "a", "name": "Ana",
                                       "asset": "nonsense", "text": "x"})[0] == 400
        with urllib.request.urlopen(f"{_start()}/api/room/stream?room={room}", timeout=20) as r:
            first = [r.readline().decode().strip() for _ in range(2)]
        assert first[0] == "event: snapshot" and "jetted 2019" in first[1], first
        assert post("/api/room/note/delete", {"room": room, "id": n["id"]})[1]["removed"]
        post("/api/room/leave", {"room": room, "user": "b"})
        assert {p["name"] for p in get(f"/api/room/state?room={room}")[1]["presence"]} == {"Ana"}
    finally:
        (R.ROOMS / f"{room}.json").unlink(missing_ok=True)


def main() -> int:
    tests = [v for k, v in globals().items() if k.startswith("test_") and callable(v)]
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
