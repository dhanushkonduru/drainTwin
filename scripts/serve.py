"""Serve DrainTwin-X from localhost.

    ./.venv/bin/python scripts/serve.py

The map is the site: opening the address lands straight on it. The three
reports are linked from the map's own top bar. Nothing here regenerates
results; it publishes what has already been built and names what has not.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import shutil
import socketserver
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"

PAGES = [
    {
        "file": "index.html",
        "src": ROOT / "viewer" / "draintwin_viewer.html",
        "title": "The map",
        "blurb": "The sewer under a real city, coloured by whether a blockage there "
                 "would be noticed. Press Start on the tour at the bottom.",
        "build": "scripts/export_scene.py then scripts/build_viewer.py",
        "for": "anyone, this is the demo",
    },
    {
        "file": "streetmap.html",
        "src": None,           # written by scripts/export_map.py, per site
        "glob": "map_*.html",
        "title": "Street map",
        "blurb": "The network and the current answer on a real basemap, in latitude "
                 "and longitude, with the chamber to open and the route to it.",
        "build": "scripts/detect.py then scripts/export_map.py --site <site>",
        "for": "the crew being sent out",
    },
    {
        "file": "coverage.html",
        "src": ROOT / "runs" / "coverage_report.html",
        "title": "Coverage report",
        "blurb": "One printable document telling a city which pipes its meters can "
                 "cover and where the next three should go.",
        "build": "scripts/coverage_report.py",
        "for": "a utility with a budget",
    },
    {
        "file": "results.html",
        "src": ROOT / "runs" / "report.html",
        "title": "Results",
        "blurb": "Every number, how it was measured, and a section on what is still "
                 "weak. Open this when someone challenges you.",
        "build": "scripts/evaluate.py, then the report is written by hand",
        "for": "an examiner or a reviewer",
    },
    {
        "file": "guide.html",
        "src": ROOT / "runs" / "speaker_guide.html",
        "title": "Speaker guide",
        "blurb": "What every panel is, what it does, and the sentence to say about "
                 "it. Plus the questions you will be asked.",
        "build": "written by hand",
        "for": "you, before presenting",
    },
]

NAV_CSS = """
#docs { display: flex; gap: 0; margin-left: 14px; }
#docs a {
  font-family: inherit; font-size: 10px; letter-spacing: 0.07em;
  text-transform: uppercase; padding: 6px 10px; text-decoration: none;
  background: transparent; color: var(--ink-3);
  border: 1px solid var(--rule); border-right-width: 0;
}
#docs a:last-child { border-right-width: 1px; }
#docs a:hover { color: var(--ink); border-color: var(--teal); }
#docs a:focus-visible { outline: 2px solid var(--teal); outline-offset: -2px; }
@media (max-width: 700px) { #docs { display: none; } }
"""


def add_nav(html: str, others: list[str]) -> str:
    """Put links to the other pages in the map's own top bar.

    Only the local copy gets these. The published map has nowhere to link to.
    """
    if "id=\"docs\"" in html or "</style>" not in html:
        return html
    links = "\n".join(f'  <a href="{f}">{t}</a>'
                       for f, t in others)
    nav = f'<nav id="docs">\n{links}\n</nav>\n'
    html = html.replace("</style>", NAV_CSS + "</style>", 1)
    marker = '  <div id="modes">'
    if marker in html:
        end = html.index("</div>", html.index(marker)) + len("</div>")
        html = html[:end] + "\n" + nav + html[end:]
    return html


def resolve(page: dict) -> Path | None:
    """Where this page's content is, or None if it has not been built.

    A page may name one file, or a pattern: the street map is written once per
    site, so the newest one is what gets published.
    """
    if page.get("src") is not None:
        return page["src"] if page["src"].exists() else None
    hits = sorted(SITE.glob(page["glob"]), key=lambda q: q.stat().st_mtime)
    return hits[-1] if hits else None


def build(quiet: bool = False) -> tuple[int, int]:
    SITE.mkdir(exist_ok=True)
    found = 0
    sources = {p["file"]: resolve(p) for p in PAGES}
    others = [(p["file"], p["title"]) for p in PAGES[1:] if sources[p["file"]]]
    for i, p in enumerate(PAGES):
        src = sources[p["file"]]
        if src is None:
            if not quiet:
                print(f"  MISSING {p['title']:<18} build it: {p['build']}")
            continue
        if i == 0:
            (SITE / p["file"]).write_text(add_nav(src.read_text(), others))
        elif src.resolve() != (SITE / p["file"]).resolve():
            shutil.copy2(src, SITE / p["file"])
        found += 1
        if not quiet:
            print(f"  ok  {p['title']:<18} {src.relative_to(ROOT)}")
    return found, len(PAGES)


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):        # keep the console readable
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--build-only", action="store_true")
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()

    print("gathering pages")
    found, total = build()
    print(f"\n{found} of {total} pages ready in {SITE}")
    if args.build_only:
        return 0
    if not found:
        print("nothing to serve; build a page first")
        return 1

    handler = functools.partial(Handler, directory=str(SITE))
    socketserver.TCPServer.allow_reuse_address = True
    for port in range(args.port, args.port + 20):
        try:
            httpd = socketserver.TCPServer((args.host, port), handler)
            break
        except OSError:
            continue
    else:
        print(f"no free port between {args.port} and {args.port + 19}")
        return 1

    url = f"http://{args.host}:{port}/"
    print(f"\nthe map is at {url}\nthe reports are linked from its top bar\n"
          f"press ctrl+c to stop\n")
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
