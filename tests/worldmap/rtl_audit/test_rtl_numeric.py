from __future__ import annotations

import importlib.util
import json
import os
import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
ORACLE_PATH = ROOT / "tests/worldmap/test_geometry_independent.py"
SPEC = importlib.util.spec_from_file_location("worldmap_independent_oracle", ORACLE_PATH)
assert SPEC is not None and SPEC.loader is not None
ORACLE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ORACLE)


def _tool(name: str) -> list[str] | None:
    override = os.environ.get(name.upper())
    if override:
        return [override]
    system = shutil.which(name)
    if system:
        return [system]
    manifest_path = Path("/tmp/worldmap_tools_20260909.json")
    if not manifest_path.is_file():
        return None
    simulator = json.loads(manifest_path.read_text(encoding="utf-8"))["simulator"]
    if name == "iverilog":
        return [simulator["compiler"], *simulator.get("required_compile_prefix_args", [])]
    return [simulator["runtime"], *simulator.get("required_runtime_prefix_args", [])]


def _find_module(rtl_root: Path, module: str) -> Path | None:
    needle = f"module {module}"
    for path in sorted(rtl_root.rglob("*.sv")):
        if needle in path.read_text(encoding="utf-8"):
            return path
    return None


def _rational_vectors(kind: str) -> list[tuple[int, int, int, int, int]]:
    oracle = ORACLE.oct_rational_oracle if kind == "oct" else ORACLE.cube_rational_oracle
    edge = (ORACLE.MIN24, -ORACLE.MAX24, -1, 0, 1, ORACLE.MAX24)
    rays = [
        (x, y, z) for x in edge for y in edge for z in edge
        if (x, y, z) != (0, 0, 0)
    ]
    rng = random.Random(20260909 if kind == "oct" else 20260910)
    rays.extend(tuple(rng.randint(ORACLE.MIN24, ORACLE.MAX24) for _ in range(3)) for _ in range(256))
    return [(x, y, z, oracle((x, y, z), 4, 4), 0) for x, y, z in rays] + [(0, 0, 0, 0, 1)]


def _erp_cardinal_vectors() -> list[tuple[int, int, int, int, int]]:
    # Resolved ABI: atan2(X,Z), vertical Y, -Z seam; 4x4 row-major.
    return [
        (0, 0, 1, 10, 0), (1, 0, 0, 11, 0), (-1, 0, 0, 9, 0),
        (0, 0, -1, 8, 0), (0, 1, 0, 0, 0), (0, -1, 0, 12, 0),
        (0, ORACLE.MIN24, 0, 12, 0), (ORACLE.MIN24, 0, 0, 9, 0),
        (0, 0, ORACLE.MIN24, 8, 0), (0, 0, 0, 0, 1),
    ]


def _erp_shared_finite_vectors() -> list[tuple[int, int, int, int, int]] | None:
    python_root = Path(os.environ.get("WORLDMAP_PYTHON_ROOT", ROOT))
    authority_path = python_root / "worldmap/erp_constants.py"
    if not authority_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("worldmap_shared_erp_authority", authority_path)
    assert spec is not None and spec.loader is not None
    authority = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(authority)
    edge = (ORACLE.MIN24, -ORACLE.MAX24, -1, 0, 1, ORACLE.MAX24)
    rays = [
        (x, y, z) for x in edge for y in edge for z in edge
        if (x, y, z) != (0, 0, 0)
    ]
    rng = random.Random(20260911)
    rays.extend(tuple(rng.randint(ORACLE.MIN24, ORACLE.MAX24) for _ in range(3)) for _ in range(256))
    vectors = []
    for x, y, z in rays:
        address, error = authority.project_fixed((x, y, z), 2, 2)
        vectors.append((x, y, z, address, int(error)))
    return vectors + [(0, 0, 0, 0, 1)]


class IndependentRtlNumericTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.iverilog, cls.vvp = _tool("iverilog"), _tool("vvp")
        cls.rtl_root = Path(os.environ.get("WORLDMAP_RTL_ROOT", ROOT / "rtl/worldmap"))
        if cls.iverilog is None or cls.vvp is None:
            raise unittest.SkipTest("iverilog/vvp unavailable")
        if not cls.rtl_root.is_dir():
            raise unittest.SkipTest(f"RTL root unavailable: {cls.rtl_root}")

    def _run(self, module: str, vectors: list[tuple[int, int, int, int, int]], cells: int) -> None:
        source = _find_module(self.rtl_root, module)
        if source is None:
            self.skipTest(f"{module} not integrated")
        tb = Path(__file__).with_name("wm_mapper_numeric_tb.sv")
        with tempfile.TemporaryDirectory(prefix=f"{module}_independent_") as temporary:
            temp = Path(temporary)
            vector_path = temp / "vectors.txt"
            vector_path.write_text(
                "".join("%d %d %d %d %d\n" % vector for vector in vectors),
                encoding="ascii",
            )
            executable = temp / "sim.vvp"
            command = [
                *self.iverilog, "-g2012", "-I", str(self.rtl_root),
                f"-DDUT_MODULE={module}", "-s", "wm_mapper_numeric_tb",
                f"-Pwm_mapper_numeric_tb.CELL_COUNT={cells}",
                "-o", str(executable), str(tb), str(source),
            ]
            compiled = subprocess.run(command, text=True, capture_output=True, check=False)
            self.assertEqual(0, compiled.returncode, compiled.stdout + compiled.stderr)
            simulated = subprocess.run(
                [*self.vvp, str(executable), f"+VECTORS={vector_path}"],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(0, simulated.returncode, simulated.stdout + simulated.stderr)
            self.assertIn("PASS numeric", simulated.stdout)

    def test_octa_rational_vectors(self) -> None:
        self._run("wm_octa_mapper", _rational_vectors("oct"), 16)

    def test_cube_rational_vectors(self) -> None:
        self._run("wm_cube_mapper", _rational_vectors("cube"), 96)

    def test_erp_resolved_cardinal_vectors(self) -> None:
        self._run("wm_erp_mapper", _erp_cardinal_vectors(), 16)

    def test_erp_shared_generated_finite_vectors(self) -> None:
        vectors = _erp_shared_finite_vectors()
        if vectors is None:
            self.skipTest("worldmap/erp_constants.py shared authority unavailable")
        self._run("wm_erp_mapper", vectors, 16)


if __name__ == "__main__":
    unittest.main()
