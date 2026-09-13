"""Serve DrainTwin-X from localhost: the live console, its data, and the reports.

    ./.venv/bin/python scripts/serve.py

The address opens on the live console. It streams instrument readings one
five-minute tick at a time and judges each tick as it arrives, with the same
residual, gate and planner the evaluation measured (see draintwin/live.py).
Two feeds are offered: the real July 2020 archive around a documented
blockage, and a drill on the evaluated 2012 storm where a blockage can be put
into any pipe.

The reports that already existed are gathered into site/ and served under
/reports/. Nothing here regenerates results; a page or feed that has not been
built is listed with the command that builds it.

API

    GET /api/feeds                              what can be played
    GET /api/feed/<name>                        channels, sensors, thresholds, rain
    GET /api/scene                              the network geometry
    GET /api/history?feed=&to=&n=[&fault=&seed=]
    GET /api/incident?feed=&i=[&fault=&seed=]
    GET /api/stream?feed=&from=&speed=[&fault=&seed=]   server-sent events
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import shutil
import sys
import threading
import time
import traceback
import webbrowser
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SITE = ROOT / "site"
CONSOLE = ROOT / "web" / "dist"
SCENE = ROOT / "runs" / "scene.json"
FEEDS = ("replay", "drill")

PAGES = [
    {
        "file": "viewer.html",
        "src": ROOT / "viewer" / "draintwin_viewer.html",
        "title": "Static viewer",
        "blurb": "The first 3D viewer: coverage, one worked example and the visit.",
        "build": "scripts/export_scene.py then scripts/build_viewer.py",
    },
    {
        "file": "streetmap.html",
        "src": None,           # written by scripts/export_map.py, per site
        "glob": "map_*.html",
        "title": "Street map",
        "blurb": "The network and the current answer on a real basemap.",
        "build": "scripts/detect.py then scripts/export_map.py --site <site>",
    },
    {
        "file": "coverage.html",
        "src": ROOT / "runs" / "coverage_report.html",
        "title": "Coverage report",
        "blurb": "Which pipes the meters can cover and where the next three should go.",
        "build": "scripts/coverage_report.py",
    },
    {
        "file": "results.html",
        "src": ROOT / "runs" / "report.html",
        "title": "Results",
        "blurb": "Every number, how it was measured, and what is still weak.",
        "build": "scripts/evaluate.py, then the report is written by hand",
    },
    {
        "file": "guide.html",
        "src": ROOT / "runs" / "speaker_guide.html",
        "title": "Speaker guide",
        "blurb": "What every panel is and the questions you will be asked.",
        "build": "written by hand",
    },
]


# ------------------------------------------------------------------ reports


def resolve(page: dict) -> Path | None:
    if page.get("src") is not None:
        return page["src"] if page["src"].exists() else None
    hits = sorted(SITE.glob(page["glob"]), key=lambda q: q.stat().st_mtime)
    return hits[-1] if hits else None


def build(quiet: bool = False) -> list[dict]:
    """Copy whatever reports exist into site/, and say what is missing."""
    SITE.mkdir(exist_ok=True)
    ready = []
    for p in PAGES:
        src = resolve(p)
        if src is None:
            if not quiet:
                print(f"  MISSING {p['title']:<16} build it: {p['build']}")
            continue
        if src.resolve() != (SITE / p["file"]).resolve():
            shutil.copy2(src, SITE / p["file"])
        ready.append({"file": p["file"], "title": p["title"], "blurb": p["blurb"]})
        if not quiet:
            print(f"  ok  {p['title']:<16} {src.relative_to(ROOT)}")
    return ready


# ------------------------------------------------------------------ engines


class Engines:
    """One engine per feed, loaded in the background at start-up."""

    def __init__(self):
        self._engines: dict[str, object] = {}
        self._errors: dict[str, str] = {}
        self._lock = threading.Lock()
        self._loading: dict[str, threading.Event] = {}

    def preload(self) -> None:
        for name in FEEDS:
            threading.Thread(target=self.get, args=(name,), daemon=True).start()

    def get(self, name: str):
        if name not in FEEDS:
            raise KeyError(f"no feed called {name!r}")
        with self._lock:
            if name in self._engines:
                return self._engines[name]
            if name in self._errors:
                raise RuntimeError(self._errors[name])
            ev = self._loading.get(name)
            mine = ev is None
            if mine:
                ev = self._loading[name] = threading.Event()
        if not mine:
            ev.wait()
            return self.get(name)
        try:
            from draintwin.live import Engine
            engine = Engine(name)
            with self._lock:
                self._engines[name] = engine
        except Exception as exc:  # a feed that is not built is reported, not fatal
            with self._lock:
                self._errors[name] = str(exc)
        finally:
            ev.set()
        return self.get(name)

    def status(self) -> list[dict]:
        out = []
        for name in FEEDS:
            with self._lock:
                e = self._engines.get(name)
                err = self._errors.get(name)
            if e is not None:
                m = e.feed.meta
                out.append({"name": name, "title": m.get("title", name), "ready": True,
                            "synthetic": e.feed.observed is None,
                            "samples": e.feed.T, "start": m["start"]})
            else:
                out.append({"name": name, "ready": False, "error": err,
                            "build": "./.venv/bin/python scripts/build_live.py"})
        return out


ENGINES = Engines()


# ------------------------------------------------------------------ handler


class Handler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):        # keep the console readable
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    # -- helpers

    def _json(self, obj, status: int = 200) -> None:
        body = json.dumps(obj, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: Path) -> None:
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        data = path.read_bytes()
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _run(self, engine, q):
        fault = q.get("fault", [""])[0]
        seed = int(q.get("seed", ["0"])[0] or 0)
        return engine.run(fault, seed)

    # -- routes

    def do_GET(self):
        url = urlparse(self.path)
        q = parse_qs(url.query)
        try:
            if url.path.startswith("/api/"):
                return self._api(url.path[5:], q)
            if url.path.startswith("/reports/"):
                return self._file(SITE / Path(url.path[9:]).name)
            return self._console(url.path)
        except (BrokenPipeError, ConnectionResetError):
            return
        except KeyError as exc:
            return self._json({"error": str(exc)}, 404)
        except Exception as exc:
            traceback.print_exc()
            return self._json({"error": str(exc)}, 500)

    def _console(self, path: str):
        if not (CONSOLE / "index.html").exists():
            body = ("<meta charset=utf-8><title>DrainTwin</title>"
                    "<p style='font:14px system-ui;padding:24px'>The console has not "
                    "been built. Run <code>cd web && npm install && npm run build</code>, "
                    "then reload. The reports are at <a href='/reports/'>/reports/</a>.")
            data = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        target = (CONSOLE / path.lstrip("/")).resolve()
        if CONSOLE.resolve() in target.parents and target.is_file():
            return self._file(target)
        return self._file(CONSOLE / "index.html")

    def _api(self, route: str, q: dict):
        if route == "feeds":
            return self._json({"feeds": ENGINES.status(), "reports": build(quiet=True)})
        if route == "scene":
            return self._file(SCENE)
        if route.startswith("feed/"):
            return self._json(ENGINES.get(route[5:]).describe())

        engine = ENGINES.get(q.get("feed", ["replay"])[0])
        run = self._run(engine, q)
        T = engine.feed.T
        if route == "history":
            to = min(max(int(q.get("to", ["0"])[0]), 0), T - 1)
            n = min(max(int(q.get("n", ["288"])[0]), 1), 5000)
            return self._json(engine.history(run, to, n) | {"tick": engine.tick(run, to)})
        if route == "incident":
            i = min(max(int(q.get("i", ["0"])[0]), 0), T - 1)
            return self._json({"incident": engine.incident(run, i)})
        if route == "stream":
            return self._stream(engine, run, q)
        raise KeyError(f"no route {route!r}")

    def _stream(self, engine, run, q):
        """One tick at a time, at the requested pace, until the feed ends.

        Pausing, seeking and changing speed all close the stream and open a
        new one from another tick, so the server keeps no per-viewer state.
        """
        T = engine.feed.T
        i = min(max(int(q.get("from", ["0"])[0]), 0), T - 1)
        speed = min(max(float(q.get("speed", ["4"])[0]), 0.25), 60.0)
        random_fault = q.get("fault", [""])[0] == "random"

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        def send(event: str, data) -> None:
            payload = json.dumps(data, separators=(",", ":"))
            self.wfile.write(f"event: {event}\ndata: {payload}\n\n".encode())
            self.wfile.flush()

        send("hello", {"from": i, "samples": T, "speed": speed,
                       "truth": None if random_fault else run.truth})
        last_key = None
        next_at = time.monotonic()
        while i < T:
            tick = engine.tick(run, i)
            inc = engine.incident(run, i)
            key = None if inc is None else (inc["id"], inc["status"], inc["live"],
                                            inc["latest"]["tick"])
            if key != last_key:
                tick["incident"] = inc
                last_key = key
            send("tick", tick)
            i += 1
            next_at += 1.0 / speed
            delay = next_at - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                next_at = time.monotonic()
        send("end", {"truth": run.truth})


# ------------------------------------------------------------------- main


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--build-only", action="store_true",
                    help="gather the reports into site/ and stop")
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()

    print("gathering reports")
    build()
    if args.build_only:
        return 0
    if not (CONSOLE / "index.html").exists():
        print("\nthe console is not built yet: cd web && npm install && npm run build")
    if not SCENE.exists():
        print("\nno network geometry: ./.venv/bin/python scripts/export_scene.py")

    ENGINES.preload()
    ThreadingHTTPServer.allow_reuse_address = True
    ThreadingHTTPServer.daemon_threads = True
    for port in range(args.port, args.port + 20):
        try:
            httpd = ThreadingHTTPServer((args.host, port), Handler)
            break
        except OSError:
            continue
    else:
        print(f"no free port between {args.port} and {args.port + 19}")
        return 1

    url = f"http://{args.host}:{port}/"
    print(f"\nthe console is at {url}\nreports are under {url}reports/\n"
          "press ctrl+c to stop\n")
    if not args.no_open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
