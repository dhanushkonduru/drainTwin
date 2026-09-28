"""Checks on the shared room: presence, notes, persistence, fan-out, refusals."""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from draintwin import room as R


def _room(d, name="ops"):
    return R.Room(name, Path(d))


def test_presence_is_shared_and_forgotten_after_a_quiet_spell():
    with tempfile.TemporaryDirectory() as d:
        r = _room(d)
        r.update("u1", {"name": "Ana", "camera": [1, 2, 3], "selected": "G71F265_G71F070_l2"})
        r.update("u2", {"name": "Bo"})
        snap = r.snapshot()
        assert {p["user"] for p in snap["presence"]} == {"u1", "u2"}
        assert next(p for p in snap["presence"] if p["user"] == "u1")["selected"] == "G71F265_G71F070_l2"
        r.presence["u2"]["seen"] = time.time() - R.PRESENCE_TTL_S - 1
        assert {p["user"] for p in r.snapshot()["presence"]} == {"u1"}


def test_only_known_presence_fields_are_kept():
    with tempfile.TemporaryDirectory() as d:
        r = _room(d)
        e = r.update("u1", {"name": "x" * 99, "password": "no", "view": "crawler"})
        assert "password" not in e and len(e["name"]) == 40 and e["view"] == "crawler"


def test_notes_persist_across_a_restart():
    with tempfile.TemporaryDirectory() as d:
        r = _room(d)
        n = r.annotate("u1", "Ana", "pipe:G71F265_G71F070_l2", "roots seen here in 2019")
        again = _room(d)
        assert [x["id"] for x in again.notes] == [n["id"]]
        assert again.notes[0]["text"] == "roots seen here in 2019"
        assert again.remove(n["id"]) and not _room(d).notes


def test_bad_notes_and_names_are_refused():
    with tempfile.TemporaryDirectory() as d:
        r = _room(d)
        for asset, text in (("pipe G71", "x"), ("pipe:G71F", "   "), ("../etc:passwd", "x")):
            try:
                r.annotate("u1", "Ana", asset, text)
            except ValueError:
                continue
            raise AssertionError(f"accepted {asset!r} {text!r}")
        long = r.annotate("u1", "Ana", "chamber:G71F070", "y" * 2000)
        assert len(long["text"]) == R.MAX_NOTE
    for bad in ("", "Upper", "a/b", "../x", "x" * 40):
        try:
            R.valid_room(bad)
        except ValueError:
            continue
        raise AssertionError(f"room name {bad!r} accepted")
    try:
        R.Room("ok").update("", {})
    except ValueError:
        pass
    else:
        raise AssertionError("an anonymous presence was accepted")


def test_every_subscriber_hears_every_change():
    with tempfile.TemporaryDirectory() as d:
        r = _room(d)
        a, b = r.subscribe(), r.subscribe()
        r.update("u1", {"name": "Ana"})
        r.annotate("u1", "Ana", "pipe:P1", "look here")
        for q in (a, b):
            kinds = [q.get_nowait()[0] for _ in range(2)]
            assert kinds == ["presence", "note"], kinds
        r.unsubscribe(a)
        r.leave("u1")
        assert a.empty() and b.get_nowait()[0] == "left"


def test_rooms_are_kept_apart():
    with tempfile.TemporaryDirectory() as d:
        rooms = R.Rooms(Path(d))
        rooms.get("one").annotate("u", "n", "pipe:P1", "a")
        assert rooms.get("two").snapshot()["notes"] == []
        assert rooms.get("one") is rooms.get("one")


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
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
