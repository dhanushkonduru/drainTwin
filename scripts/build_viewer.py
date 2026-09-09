"""Inject the exported scene into the viewer template."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from draintwin import config as C

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", default=str(C.RUNS / "scene.json"))
    ap.add_argument("--template", default=str(ROOT / "viewer" / "template.html"))
    ap.add_argument("--out", default=str(ROOT / "viewer" / "draintwin_viewer.html"))
    args = ap.parse_args()

    scene = Path(args.scene).read_text()
    # the payload sits in a script tag, so only the closing-tag sequence matters
    scene = scene.replace("</", "<\\/")
    html = Path(args.template).read_text().replace("__SCENE_JSON__", scene)
    Path(args.out).write_text(html)
    kb = Path(args.out).stat().st_size / 1024
    print(f"{args.out}  {kb:.0f} kB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
