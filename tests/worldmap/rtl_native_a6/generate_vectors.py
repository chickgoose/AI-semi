#!/usr/bin/env python3
"""Generate deterministic native RTL vectors from the frozen finite ERP ABI."""

from __future__ import annotations

import argparse
import hashlib
import random
import sys
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from worldmap.erp_constants import project_fixed  # noqa: E402

CONFIGS = ((2, 1), (3, 2), (9, 8), (11, 10))
RAY_MIN = -(1 << 23)
RAY_MAX = (1 << 23) - 1


def _pack_signed(value: int) -> int:
    return value & ((1 << 24) - 1)


def _directed() -> list[tuple[int, int, int]]:
    m, p = RAY_MIN, RAY_MAX
    return [
        (0, 0, 0), (1, 0, 0), (-1, 0, 0), (0, 1, 0),
        (0, -1, 0), (0, 0, 1), (0, 0, -1),
        (p, 0, 1), (p, 0, -1), (m, 0, 1), (m, 0, -1),
        (1, p, 1), (1, m, 1), (p, p, p), (m, m, m),
        (m, p, 0), (0, m, p), (p, 0, m), (1, 1, 1),
        (-1, 1, 1), (1, -1, 1), (1, 1, -1),
        (4096, 1, 1), (1, 4096, 1), (1, 1, 4096),
        (m, 1, 1), (1, m, 1), (1, 1, m),
    ]


def rays_for(width_log2: int, height_log2: int) -> list[tuple[int, int, int]]:
    rays = _directed()
    if (width_log2, height_log2) == (2, 1):
        rays.extend(product(range(-4, 5), repeat=3))
    elif (width_log2, height_log2) == (3, 2):
        rays.extend(product(range(-8, 9), repeat=3))
    else:
        seed = 20260909 + 100 * width_log2 + height_log2
        rng = random.Random(seed)
        for _ in range(4096):
            rays.append(tuple(rng.randint(RAY_MIN, RAY_MAX) for _ in range(3)))
        # Finite-boundary stress around common rational directions and extremes.
        for a in (1, 2, 3, 7, 31, 255, 4095, RAY_MAX):
            for delta in (-1, 0, 1):
                b = max(0, min(RAY_MAX, a + delta))
                rays.extend(((a, b, 1), (a, 1, b), (1, a, b),
                             (-a, b, 1), (a, -b, 1), (a, b, -1)))
    # Preserve order while eliminating exact duplicate vectors.
    return list(dict.fromkeys(tuple(int(v) for v in ray) for ray in rays))


def render(width_log2: int, height_log2: int) -> str:
    lines = []
    for ray in rays_for(width_log2, height_log2):
        address, error = project_fixed(ray, width_log2, height_log2)
        packed = (_pack_signed(ray[0]) << 81) | (_pack_signed(ray[1]) << 57)
        packed |= (_pack_signed(ray[2]) << 33) | (address << 1) | int(error)
        lines.append(f"{packed:027x}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for width_log2, height_log2 in CONFIGS:
        path = Path(__file__).resolve().parent / (
            f"vectors_w{width_log2}_h{height_log2}.mem")
        text = render(width_log2, height_log2)
        if args.check:
            if not path.is_file() or path.read_text() != text:
                raise SystemExit(f"vector mismatch: {path}")
        else:
            path.write_text(text)
        digest = hashlib.sha256(text.encode()).hexdigest()
        print(width_log2, height_log2, len(text.splitlines()), digest, path.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
