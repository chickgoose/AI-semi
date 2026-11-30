#!/usr/bin/env python3
"""Generate and consume the finite Q30 ERP boundary constants used by RTL.

This is deliberately not an ideal-angle oracle.  ``project_fixed`` below is an
independent executable statement of the integer comparison contract shared with
``wm_erp_mapper``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Sequence

CONST_FRAC = 30
SCALE = 1 << CONST_FRAC
MAX_WIDTH_LOG2 = 11
MAX_HEIGHT_LOG2 = 10
MAX_AZ_LOCAL = 1 << (MAX_WIDTH_LOG2 - 2)
MAX_HEIGHT = 1 << MAX_HEIGHT_LOG2
ROOT = Path(__file__).resolve().parents[1]
JSON_PATH = ROOT / "worldmap/generated/erp_constants_q30.json"
SVH_PATH = ROOT / "rtl/worldmap/wm_erp_constants_q30.svh"


def _round_nonnegative(value: float) -> int:
    return math.floor(value * SCALE + 0.5)


def build_constants() -> dict[str, object]:
    az_sin = [_round_nonnegative(math.sin(j * math.pi / (2 * MAX_AZ_LOCAL)))
              for j in range(MAX_AZ_LOCAL + 1)]
    az_cos = [_round_nonnegative(math.cos(j * math.pi / (2 * MAX_AZ_LOCAL)))
              for j in range(MAX_AZ_LOCAL + 1)]
    elev_sin2 = [_round_nonnegative(
        math.sin(math.pi / 2 - r * math.pi / MAX_HEIGHT) ** 2)
        for r in range(MAX_HEIGHT + 1)]
    return {
        "schema": "worldmap.erp_finite_boundaries/v1",
        "coordinate_convention": (
            "longitude=atan2(+X,+Z);elevation=atan2(+Y,hypot(X,Z));"
            "north=+Y;seam=(X=0,Z<0)"
        ),
        "constant_fraction_bits": CONST_FRAC,
        "scale": SCALE,
        "max_width_log2": MAX_WIDTH_LOG2,
        "max_height_log2": MAX_HEIGHT_LOG2,
        "rounding": "floor(nonnegative_real*2^30+0.5)",
        "elevation_constant_definition":
            "floor((sin(beta)**2)*2^30+0.5), one rounding after square",
        "azimuth_local_sin": az_sin,
        "azimuth_local_cos": az_cos,
        "elevation_sin_squared": elev_sin2,
    }


CONSTANTS = build_constants()


def _quadrant_uv(x: int, y: int) -> tuple[int, int, int]:
    if y < 0:
        return (0, -x, -y) if x < 0 else (1, -y, x)
    if x > 0:
        return 2, x, y
    if y > 0:
        return 3, y, -x
    # The only non-pole possibility is the canonical -X seam.
    return 0, -x, 0


def project_fixed(ray_int: Sequence[int], width_log2: int,
                  height_log2: int) -> tuple[int, bool]:
    """Return ``(flat_address, error)`` for the frozen finite classifier."""
    if len(ray_int) != 3:
        raise ValueError("ray_int must contain exactly three components")
    if not 2 <= width_log2 <= MAX_WIDTH_LOG2:
        raise ValueError("width_log2 outside supported range 2..11")
    if not 1 <= height_log2 <= MAX_HEIGHT_LOG2:
        raise ValueError("height_log2 outside supported range 1..10")
    x, y, z = (int(v) for v in ray_int)
    if any(v < -(1 << 23) or v >= (1 << 23) for v in (x, y, z)):
        raise ValueError("ray component does not fit signed 24 bits")
    if x == 0 and y == 0 and z == 0:
        return 0, True

    width = 1 << width_log2
    height = 1 << height_log2
    if x == 0 and z == 0:
        row = 0 if y > 0 else height - 1
        return row << width_log2, False

    # Camera/world convention: longitude=atan2(+X,+Z).  _quadrant_uv(a,b)
    # classifies atan2(b,a), hence the deliberate (Z,X) permutation.
    quadrant, u, v = _quadrant_uv(z, x)
    local_bins = 1 << (width_log2 - 2)
    low, high = 0, local_bins
    az_sin = CONSTANTS["azimuth_local_sin"]
    az_cos = CONSTANTS["azimuth_local_cos"]
    assert isinstance(az_sin, list) and isinstance(az_cos, list)
    for _ in range(width_log2 - 2):
        mid = (low + high) // 2
        index = mid << (MAX_WIDTH_LOG2 - width_log2)
        if az_cos[index] * v >= az_sin[index] * u:
            low = mid
        else:
            high = mid
    column = quadrant * local_bins + low

    y2 = y * y
    norm2 = x * x + y2 + z * z
    low, high = 0, height
    elev = CONSTANTS["elevation_sin_squared"]
    assert isinstance(elev, list)
    for _ in range(height_log2):
        mid = (low + high) // 2
        if mid < height // 2:
            south = y <= 0 or y2 * SCALE <= elev[
                mid << (MAX_HEIGHT_LOG2 - height_log2)] * norm2
        elif mid == height // 2:
            south = y <= 0
        else:
            south = y < 0 and y2 * SCALE >= elev[
                mid << (MAX_HEIGHT_LOG2 - height_log2)] * norm2
        if south:
            low = mid
        else:
            high = mid
    return (low << width_log2) | column, False


def _render_json(constants: dict[str, object]) -> str:
    return json.dumps(constants, sort_keys=True, separators=(",", ":")) + "\n"


def _case_function(name: str, values: list[int]) -> list[str]:
    lines = [
        f"function automatic logic [WM_ERP_CONST_FRAC:0] {name}(input integer index);",
        "  begin",
        "    case (index)",
    ]
    lines.extend(f"      {i}: {name} = 31'd{value};" for i, value in enumerate(values))
    lines.extend([
        f"      default: {name} = {{(WM_ERP_CONST_FRAC+1){{1'bx}}}};",
        "    endcase",
        "  end",
        "endfunction",
    ])
    return lines


def _render_svh(constants: dict[str, object]) -> str:
    lines = [
        "// Generated by worldmap/erp_constants.py; do not hand-edit.",
        "// Finite Q30 boundaries are authoritative, not ideal-angle equality.",
        f"localparam integer WM_ERP_CONST_FRAC = {CONST_FRAC};",
        f"localparam integer WM_ERP_MAX_WIDTH_LOG2 = {MAX_WIDTH_LOG2};",
        f"localparam integer WM_ERP_MAX_HEIGHT_LOG2 = {MAX_HEIGHT_LOG2};",
        f"localparam logic [WM_ERP_CONST_FRAC:0] WM_ERP_SCALE = 31'd{SCALE};",
    ]
    az_sin = constants["azimuth_local_sin"]
    elev = constants["elevation_sin_squared"]
    assert isinstance(az_sin, list) and isinstance(elev, list)
    # The ABI JSON retains complete tables.  The RTL include folds exact
    # trigonometric symmetries to avoid emitting duplicate case constants.
    lines.extend(_case_function("wm_erp_az_sin", az_sin))
    lines.extend([
        "function automatic logic [WM_ERP_CONST_FRAC:0] wm_erp_az_cos(input integer index);",
        "  begin",
        f"    if ((index >= 0) && (index <= {MAX_AZ_LOCAL}))",
        f"      wm_erp_az_cos = wm_erp_az_sin({MAX_AZ_LOCAL} - index);",
        "    else",
        "      wm_erp_az_cos = {(WM_ERP_CONST_FRAC+1){1'bx}};",
        "  end",
        "endfunction",
    ])
    lines.extend(_case_function("wm_erp_elev_sin2_half", elev[:MAX_HEIGHT // 2 + 1]))
    lines.extend([
        "function automatic logic [WM_ERP_CONST_FRAC:0] wm_erp_elev_sin2(input integer index);",
        "  begin",
        f"    if ((index >= 0) && (index <= {MAX_HEIGHT // 2}))",
        "      wm_erp_elev_sin2 = wm_erp_elev_sin2_half(index);",
        f"    else if ((index > {MAX_HEIGHT // 2}) && (index <= {MAX_HEIGHT}))",
        f"      wm_erp_elev_sin2 = wm_erp_elev_sin2_half({MAX_HEIGHT} - index);",
        "    else",
        "      wm_erp_elev_sin2 = {(WM_ERP_CONST_FRAC+1){1'bx}};",
        "  end",
        "endfunction",
    ])
    return "\n".join(lines) + "\n"


def generated_texts() -> tuple[str, str]:
    constants = build_constants()
    return _render_json(constants), _render_svh(constants)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true",
                        help="fail unless tracked generated files are exact")
    parser.add_argument("--print-sha256", action="store_true")
    args = parser.parse_args()
    json_text, svh_text = generated_texts()
    expected = ((JSON_PATH, json_text), (SVH_PATH, svh_text))
    if args.check:
        mismatches = [str(path) for path, text in expected
                      if not path.is_file() or path.read_text() != text]
        if mismatches:
            raise SystemExit("generated constants differ: " + ", ".join(mismatches))
    else:
        for path, text in expected:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
    if args.print_sha256:
        for path, text in expected:
            print(hashlib.sha256(text.encode()).hexdigest(), path.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
