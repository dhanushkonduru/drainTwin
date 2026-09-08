"""Round-trippable reader/writer for EPA SWMM 5 ``.inp`` files.

The file is kept as an ordered list of sections, each holding its raw lines.
Nothing is normalised on read, so a parse/write cycle with no edits reproduces
the original file apart from line endings. Edits replace whole rows, which is
all the fault injection in :mod:`draintwin.faults` needs.
"""

from __future__ import annotations

import re
from collections import OrderedDict
from pathlib import Path

SECTION_RE = re.compile(r"^\s*\[([A-Za-z_]+)\]\s*$")


def _is_comment(line: str) -> bool:
    return line.lstrip().startswith(";")


class InpFile:
    """An in-memory SWMM input file."""

    def __init__(self, sections: "OrderedDict[str, list[str]]", preamble: list[str]):
        self.sections = sections
        self.preamble = preamble

    # ------------------------------------------------------------------ io

    @classmethod
    def read(cls, path: str | Path) -> "InpFile":
        text = Path(path).read_text(encoding="utf-8", errors="replace")
        sections: "OrderedDict[str, list[str]]" = OrderedDict()
        preamble: list[str] = []
        current: str | None = None
        for raw in text.splitlines():
            m = SECTION_RE.match(raw)
            if m:
                current = m.group(1).upper()
                sections.setdefault(current, [])
                continue
            if current is None:
                preamble.append(raw)
            else:
                sections[current].append(raw)
        return cls(sections, preamble)

    def write(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        out: list[str] = list(self.preamble)
        for name, lines in self.sections.items():
            out.append(f"[{name}]")
            out.extend(lines)
            out.append("")
        path.write_text("\n".join(out) + "\n", encoding="utf-8")
        return path

    # --------------------------------------------------------------- rows

    def rows(self, section: str) -> list[list[str]]:
        """Data rows of a section, whitespace-split, comments dropped."""
        out = []
        for line in self.sections.get(section.upper(), []):
            if _is_comment(line) or not line.strip():
                continue
            out.append(line.split())
        return out

    def row_index(self, section: str) -> dict[str, int]:
        """Map first-token key to the physical line index within a section."""
        idx: dict[str, int] = {}
        for i, line in enumerate(self.sections.get(section.upper(), [])):
            if _is_comment(line) or not line.strip():
                continue
            idx[line.split()[0]] = i
        return idx

    def get_row(self, section: str, key: str) -> list[str] | None:
        i = self.row_index(section).get(key)
        if i is None:
            return None
        return self.sections[section.upper()][i].split()

    def set_row(self, section: str, key: str, tokens: list[str]) -> None:
        """Replace the row keyed by ``key``, or append it if absent."""
        section = section.upper()
        self.sections.setdefault(section, [])
        line = _format_row(tokens)
        i = self.row_index(section).get(key)
        if i is None:
            self.sections[section].append(line)
        else:
            self.sections[section][i] = line

    def set_field(self, section: str, key: str, col: int, value: str) -> None:
        row = self.get_row(section, key)
        if row is None:
            raise KeyError(f"{key!r} not found in [{section.upper()}]")
        while len(row) <= col:
            row.append("0")
        row[col] = value
        self.set_row(section, key, row)

    # ------------------------------------------------------------ options

    def option(self, name: str, default: str | None = None) -> str | None:
        for row in self.rows("OPTIONS"):
            if row[0].upper() == name.upper() and len(row) > 1:
                return row[1]
        return default

    def set_option(self, name: str, value: str) -> None:
        self.set_row("OPTIONS", name, [name, value])

    def set_period(self, start: str, end: str, report_start: str | None = None) -> None:
        """Set simulation dates as ``MM/DD/YYYY`` strings."""
        self.set_option("START_DATE", start)
        self.set_option("REPORT_START_DATE", report_start or start)
        self.set_option("END_DATE", end)


def _format_row(tokens: list[str]) -> str:
    """Pad tokens into SWMM-ish fixed columns; SWMM itself is whitespace-free-form."""
    widths = [16, 17, 17, 11, 11, 11, 11, 11, 11, 11, 11, 11]
    parts = []
    for i, tok in enumerate(tokens):
        w = widths[i] if i < len(widths) else 11
        parts.append(tok.ljust(w) if i < len(tokens) - 1 else tok)
    return " ".join(parts).rstrip()
