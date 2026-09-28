"""A shared room: several operators in the same three-dimensional twin.

This is what "metaverse-enabled" means in this system, and all it means: a
persistent, shared, interactive representation of the network in which each
participant is present, can see where the others are looking and what they
have selected, and can leave notes on assets that everyone sees and that
outlive the session.

Kept deliberately small. Presence is soft state: each viewer reports its camera,
selection and view about once a second and is forgotten after a quiet spell.
Annotations are hard state, written to a JSON file per room, so a note left on
a pipe during one storm is there when someone opens the room for the next.
Nothing here is authenticated: the server binds to localhost, and a deployment
that opened it wider would need an identity layer in front of it first.
"""

from __future__ import annotations

import json
import queue
import re
import threading
import time
import uuid
from pathlib import Path

from . import config as C

ROOMS = C.RUNS / "rooms"
PRESENCE_TTL_S = 15.0
MAX_NOTE = 500
MAX_NOTES = 500
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
ASSET_RE = re.compile(r"^(pipe|chamber|sensor|incident|recommendation):[A-Za-z0-9_.,:\-]{1,120}$")


def valid_room(name: str) -> str:
    if not NAME_RE.match(name or ""):
        raise ValueError("a room name is 1 to 32 lowercase letters, digits or hyphens")
    return name


class Room:
    def __init__(self, name: str, directory: Path | None = None):
        self.name = valid_room(name)
        self.path = Path(directory or ROOMS) / f"{name}.json"
        self.presence: dict[str, dict] = {}
        self.notes: list[dict] = []
        self._subs: list[queue.Queue] = []
        self._lock = threading.Lock()
        if self.path.exists():
            try:
                self.notes = json.loads(self.path.read_text()).get("notes", [])
            except (OSError, ValueError):
                self.notes = []

    # ---------------------------------------------------------- presence

    def update(self, user: str, data: dict) -> dict:
        if not user or len(user) > 64:
            raise ValueError("a user id is required")
        allowed = {"name", "color", "camera", "target", "selected", "view", "mode", "tick"}
        entry = {k: data[k] for k in allowed if k in data}
        entry["name"] = str(entry.get("name") or "operator")[:40]
        entry["user"] = user
        entry["seen"] = time.time()
        with self._lock:
            fresh = user not in self.presence
            self.presence[user] = entry
        self._broadcast("presence", self.snapshot()["presence"] if fresh else [entry])
        return entry

    def leave(self, user: str) -> None:
        with self._lock:
            gone = self.presence.pop(user, None)
        if gone is not None:
            self._broadcast("left", {"user": user})

    def _prune(self) -> None:
        now = time.time()
        with self._lock:
            stale = [u for u, p in self.presence.items() if now - p["seen"] > PRESENCE_TTL_S]
            for u in stale:
                self.presence.pop(u)
        for u in stale:
            self._broadcast("left", {"user": u})

    # --------------------------------------------------------- annotations

    def annotate(self, user: str, name: str, asset: str, text: str) -> dict:
        if not ASSET_RE.match(asset or ""):
            raise ValueError("an asset is kind:id, for example pipe:G71F265_G71F070_l2")
        text = (text or "").strip()
        if not text:
            raise ValueError("an empty note says nothing")
        note = {"id": uuid.uuid4().hex[:12], "asset": asset, "text": text[:MAX_NOTE],
                "user": user, "name": (name or "operator")[:40], "at": time.time()}
        with self._lock:
            self.notes.append(note)
            self.notes = self.notes[-MAX_NOTES:]
            self._save()
        self._broadcast("note", note)
        return note

    def remove(self, note_id: str) -> bool:
        with self._lock:
            before = len(self.notes)
            self.notes = [n for n in self.notes if n["id"] != note_id]
            changed = len(self.notes) != before
            if changed:
                self._save()
        if changed:
            self._broadcast("removed", {"id": note_id})
        return changed

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"room": self.name, "notes": self.notes}, indent=1))
        tmp.replace(self.path)

    # ------------------------------------------------------------ fan-out

    def snapshot(self) -> dict:
        self._prune()
        with self._lock:
            return {"room": self.name, "presence": list(self.presence.values()),
                    "notes": list(self.notes)}

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=256)
        with self._lock:
            self._subs.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subs:
                self._subs.remove(q)

    def _broadcast(self, event: str, data) -> None:
        with self._lock:
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait((event, data))
            except queue.Full:
                pass          # a stalled viewer misses presence; it resyncs on reconnect


class Rooms:
    def __init__(self, directory: Path | None = None):
        self.dir = Path(directory or ROOMS)
        self._rooms: dict[str, Room] = {}
        self._lock = threading.Lock()

    def get(self, name: str) -> Room:
        name = valid_room(name)
        with self._lock:
            if name not in self._rooms:
                self._rooms[name] = Room(name, self.dir)
            return self._rooms[name]
