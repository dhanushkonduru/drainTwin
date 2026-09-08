"""Pull date windows out of the Bellinge sensor archive.

The cleaned archive is several gigabytes of minute data per instrument, so rows
are filtered by a date prefix on the way in rather than loaded and then sliced.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from draintwin import config as C

CLEANED = C.DATA / "raw" / "cleaned" / "2_cleaned_data"

# instrument file -> (model node, what it measures)
SOURCES = {
    "G71F04R_Level1_iFixp3": ("G71F090", "level"),
    "G71F04R_Level1_iFixp4": ("G71F090", "level"),
    "G71F04R_Level1_System2000p1": ("G71F090", "level"),
    "G71F04R_Level1_System2000p2": ("G71F090", "level"),
    "G71F05R_LevelInlet_iFixp1": ("G72K020", "level"),
    "G71F05R_LevelInlet_System2000p1": ("G72K020", "level"),
    "G71F05R_LevelBasin_iFixp1": ("G71F05R_skyl", "level"),
    "G71F05R_LevelBasin_System2000p1": ("G71F05R_skyl", "level"),
    "G71F06R_LevelInlet_iFixp1": ("G71F06R", "level"),
    "G71F06R_LevelInlet_System2000p1": ("G71F06R", "level"),
    "G71F68Y_LevelPS_iFixp1": ("G71F68Y", "level"),
    "G71F68Y_LevelPS_System2000p1": ("G71F68Y", "level"),
    "G71F68Yp1_iFixp1": ("G71F68Yp1", "flow"),
    "G71F68Yp1_System2000p1": ("G71F68Yp1", "flow"),
    "G80F11B_Level1_iFixp1": ("G80F11B", "level"),
    "G80F66Y_Level1_iFixp1": ("G80F66Y", "level"),
    "G80F13P_LevelPS_iFixp1": ("G80F13P", "level"),
    "G80F13P_LevelPS_System2000p1": ("G80F13P", "level"),
    "G73F010_Danovap1": ("G73F010", "level"),
    "G72F040_Danovap1": ("G72F040", "level"),
}


def extract(path: Path, prefixes: tuple[str, ...]) -> list[tuple[str, str, str]]:
    """Rows whose timestamp starts with one of ``prefixes``: (time, level, flags)."""
    out: list[tuple[str, str, str]] = []
    with path.open("r", newline="") as fh:
        header = next(csv.reader(fh))
        try:
            i_time = header.index("time")
            i_level = header.index("level")
        except ValueError:
            return out
        i_clean = header.index("value_no_errors") if "value_no_errors" in header else None
        started = False
        for line in fh:
            # a cheap prefix test before paying for CSV parsing
            hit = False
            for p in prefixes:
                if p in line[:40]:
                    hit = True
                    break
            if not hit:
                if started:
                    started = False
                continue
            started = True
            row = next(csv.reader([line]))
            if len(row) <= max(i_time, i_level):
                continue
            out.append((row[i_time], row[i_level],
                        row[i_clean] if i_clean is not None and i_clean < len(row) else ""))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--windows", default="2020-07-1,2020-07-2,2020-07-3,2020-08-0",
                    help="comma separated date prefixes to keep")
    ap.add_argument("--name", default="jul2020")
    args = ap.parse_args()

    prefixes = tuple(args.windows.split(","))
    outdir = C.DATA / "observations" / args.name
    outdir.mkdir(parents=True, exist_ok=True)

    for stem, (node, kind) in SOURCES.items():
        src = CLEANED / f"{stem}_proc_v6.csv"
        if not src.exists():
            continue
        rows = extract(src, prefixes)
        if not rows:
            print(f"{stem:38s} no rows in window")
            continue
        dst = outdir / f"{stem}.csv.gz"
        with gzip.open(dst, "wt", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["time", "level", "value_no_errors", "node", "kind"])
            for t, lv, vn in rows:
                w.writerow([t, lv, vn, node, kind])
        print(f"{stem:38s} {len(rows):7d} rows -> {dst.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
