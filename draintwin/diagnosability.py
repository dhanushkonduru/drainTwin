"""How much of the network can the current sensors actually resolve?

Two limits, both properties of the instrumentation rather than of any
algorithm. A fault is *invisible* when its signature never rises above the
noise. Two faults are *indistinguishable* when their signatures point in the
same direction, so no amount of evidence separates them. Grouping pipes by the
second relation partitions the network into resolution cells, and that
partition is the blind-spot map.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .localize import SignatureMatcher


@dataclass
class Cell:
    """A set of conduits the sensor layout cannot tell apart."""
    cid: int
    members: list[str]
    detectable: bool
    mean_energy: float


@dataclass
class DiagnosabilityMap:
    cells: list[Cell]
    of_conduit: dict[str, int]              # conduit -> cell id
    energy: dict[str, float]                # conduit -> ||signature||
    confuser: dict[str, tuple[str, float]]  # conduit -> (nearest other, cosine)

    def cell_of(self, conduit: str) -> Cell | None:
        cid = self.of_conduit.get(conduit)
        return None if cid is None else self.cells[cid]

    def resolution(self, conduit: str) -> int:
        """Number of conduits a fault here would be confounded with."""
        cell = self.cell_of(conduit)
        return 0 if cell is None else len(cell.members)

    def summary(self, lengths: dict[str, float] | None = None) -> dict:
        detectable = [c for c in self.cells if c.detectable]
        det_members = [m for c in detectable for m in c.members]
        all_members = [m for c in self.cells for m in c.members]
        unique = [c for c in detectable if len(c.members) == 1]
        out = {
            "conduits": len(all_members),
            "detectable": len(det_members),
            "invisible": len(all_members) - len(det_members),
            "cells": len(detectable),
            "uniquely_resolved": len(unique),
            "largest_cell": max((len(c.members) for c in detectable), default=0),
            "median_cell_size": float(np.median([len(c.members) for c in detectable]))
            if detectable else 0.0,
        }
        if lengths:
            tot = sum(lengths.get(m, 0.0) for m in all_members)
            det = sum(lengths.get(m, 0.0) for m in det_members)
            uni = sum(lengths.get(m, 0.0) for c in unique for m in c.members)
            out["length_km"] = round(tot / 1000, 2)
            out["detectable_length_pct"] = round(100 * det / tot, 1) if tot else 0.0
            out["uniquely_resolved_length_pct"] = round(100 * uni / tot, 1) if tot else 0.0
        return out


def build_map(matcher: SignatureMatcher, cos_threshold: float = 0.995
              ) -> DiagnosabilityMap:
    """Partition the library's targets into resolution cells."""
    n = len(matcher.targets)
    detectable = matcher.observable()
    cos = matcher.unit @ matcher.unit.T
    np.fill_diagonal(cos, -1.0)

    confuser: dict[str, tuple[str, float]] = {}
    for i, t in enumerate(matcher.targets):
        j = int(np.argmax(cos[i]))
        confuser[t] = (matcher.targets[j], float(cos[i, j]))

    # connected components of the "cannot be told apart" graph, over
    # detectable entries only; undetectable ones each form their own cell
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    idx = np.where(detectable)[0]
    for a in range(len(idx)):
        for b in range(a + 1, len(idx)):
            i, j = idx[a], idx[b]
            if cos[i, j] >= cos_threshold:
                union(int(i), int(j))

    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(find(i) if detectable[i] else -(i + 1), []).append(i)

    cells: list[Cell] = []
    of_conduit: dict[str, int] = {}
    for members in groups.values():
        cid = len(cells)
        names = [matcher.targets[i] for i in members]
        cells.append(Cell(cid, names, bool(detectable[members[0]]),
                          float(np.mean(matcher.norms[members]))))
        for nm in names:
            of_conduit[nm] = cid

    energy = {t: float(matcher.norms[i]) for i, t in enumerate(matcher.targets)}
    return DiagnosabilityMap(cells, of_conduit, energy, confuser)


# ------------------------------------------------------- sensor placement


def score_channels(full_signatures: np.ndarray, cols: list[int],
                   detect_threshold: float, cos_threshold: float = 0.995) -> dict:
    """Detectability and ambiguity of the whole target set under one sensor set."""
    sub = full_signatures[:, cols]
    norms = np.linalg.norm(sub, axis=1)
    det = norms >= detect_threshold
    unit = sub / np.where(norms > 0, norms, 1.0)[:, None]
    cos = unit @ unit.T
    np.fill_diagonal(cos, -1.0)
    idx = np.where(det)[0]
    s = cos[np.ix_(idx, idx)] if idx.size else np.zeros((0, 0))
    return {"detectable": int(det.sum()),
            "ambiguous_pairs": int(np.triu(s >= cos_threshold, k=1).sum()),
            "mean_energy": float(norms.mean()),
            "detectable_mask": det}


def greedy_placement(full_signatures: np.ndarray, current: list[int],
                     pool: list[int], detect_threshold: float,
                     rounds: int = 3, cos_threshold: float = 0.995
                     ) -> list[dict]:
    """Add sensors one at a time, each time taking the largest gain in coverage."""
    chosen = list(current)
    remaining = [c for c in pool if c not in chosen]
    out = []
    base = score_channels(full_signatures, chosen, detect_threshold, cos_threshold)
    for _ in range(rounds):
        best, best_score = None, None
        for c in remaining:
            s = score_channels(full_signatures, chosen + [c], detect_threshold,
                               cos_threshold)
            key = (s["detectable"], -s["ambiguous_pairs"])
            if best_score is None or key > best_score:
                best, best_score, best_full = c, key, s
        if best is None:
            break
        chosen.append(best)
        remaining.remove(best)
        out.append({"channel_index": best,
                    "detectable": best_full["detectable"],
                    "ambiguous_pairs": best_full["ambiguous_pairs"],
                    "gain": best_full["detectable"] - base["detectable"]})
        base = best_full
    return out


def placement_gain(full_signatures: np.ndarray, targets: list[str],
                   current: list[int], pool: list[int],
                   detect_threshold: float = 3.0,
                   cos_threshold: float = 0.995) -> list[tuple[int, dict]]:
    """Score each candidate new channel by how much it improves resolution.

    ``full_signatures`` is (n_targets, n_candidate_channels) in sigma units, so
    adding a sensor is just admitting one more column to the comparison.
    """
    def score(cols: list[int]) -> dict:
        sub = full_signatures[:, cols]
        norms = np.linalg.norm(sub, axis=1)
        det = norms >= detect_threshold
        unit = sub / np.where(norms > 0, norms, 1.0)[:, None]
        cos = unit @ unit.T
        np.fill_diagonal(cos, -1.0)
        idx = np.where(det)[0]
        sub = cos[np.ix_(idx, idx)] if idx.size else np.zeros((0, 0))
        pairs = int(np.triu(sub >= cos_threshold, k=1).sum())
        return {"detectable": int(det.sum()), "ambiguous_pairs": pairs,
                "mean_energy": float(norms.mean())}

    base = score(current)
    out = []
    for c in pool:
        s = score(current + [c])
        out.append((c, {
            **s,
            "gain_detectable": s["detectable"] - base["detectable"],
            "gain_pairs_resolved": base["ambiguous_pairs"] - s["ambiguous_pairs"],
        }))
    out.sort(key=lambda kv: (-kv[1]["gain_detectable"], -kv[1]["gain_pairs_resolved"]))
    return out
