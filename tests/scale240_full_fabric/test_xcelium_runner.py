#!/usr/bin/env python3
"""Regression checks for the fail-closed Xcelium full-fabric runner."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
TEST_DIR = ROOT / "tests" / "scale240_full_fabric"
GENERATOR = ROOT / "rtl" / "scale240" / "generate_scale240_full_fabric.py"
MANIFEST = ROOT / "rtl" / "scale240" / "scale240_full_fabric_manifest.json"
FILELIST = TEST_DIR / "xcelium_sources.f"
RUNNER = TEST_DIR / "run_xcelium_smoke.sh"
VERIFIER = TEST_DIR / "verify_generated_artifact.py"


class XceliumRunnerTest(unittest.TestCase):
    def test_filelist_has_exact_ordered_dependencies(self) -> None:
        entries = [
            line
            for line in FILELIST.read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")
        ]
        self.assertEqual(
            entries,
            [
                "rtl/scale240/scale240_hybrid_overflow_leaf_4x4.sv",
                "rtl/scale240/scale240_merge2.sv",
            ],
        )
        self.assertTrue(all(not Path(entry).is_absolute() for entry in entries))

    def test_verifier_accepts_generated_bytes_and_rejects_mutation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="scale240-xrun-verifier-") as tmp:
            artifact = Path(tmp) / "scale240_full_fabric_240x180.sv"
            subprocess.run(
                [sys.executable, "-B", str(GENERATOR), "--output", str(artifact)],
                check=True,
            )
            accepted = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(VERIFIER),
                    "--artifact",
                    str(artifact),
                    "--manifest",
                    str(MANIFEST),
                ],
                check=False,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertEqual(accepted.returncode, 0, accepted.stderr)
            self.assertIn("SCALE240_FULL_FABRIC_MANIFEST_PASS", accepted.stdout)

            artifact.write_bytes(artifact.read_bytes() + b"// mutation\n")
            rejected = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(VERIFIER),
                    "--artifact",
                    str(artifact),
                    "--manifest",
                    str(MANIFEST),
                ],
                check=False,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("SCALE240_FULL_FABRIC_MANIFEST_FAIL", rejected.stderr)

    def test_missing_xrun_returns_hold_77_after_verification(self) -> None:
        environment = dict(os.environ)
        environment["SCALE240_XRUN"] = "scale240_xrun_intentionally_unavailable"
        completed = subprocess.run(
            [str(RUNNER)],
            cwd=ROOT,
            env=environment,
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertEqual(completed.returncode, 77)
        self.assertIn("SCALE240_FULL_FABRIC_MANIFEST_PASS", completed.stdout)
        self.assertIn("HOLD_SIMULATOR", completed.stderr)
        self.assertNotIn("XCELIUM_ELAB_PASS", completed.stdout)

    def test_fake_xrun_receives_complete_elaboration_invocation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="scale240-fake-xrun-") as tmp:
            temporary = Path(tmp)
            fake_xrun = temporary / "fake_xrun"
            argument_receipt = temporary / "arguments.txt"
            filelist_receipt = temporary / "runtime.f"
            fake_xrun.write_text(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "printf '%s\\n' \"$@\" > \"$FAKE_XRUN_ARGUMENTS\"\n"
                "previous=\n"
                "for argument in \"$@\"; do\n"
                "  if [[ \"$previous\" == -f ]]; then\n"
                "    cp \"$argument\" \"$FAKE_XRUN_FILELIST\"\n"
                "  fi\n"
                "  previous=\"$argument\"\n"
                "done\n",
                encoding="utf-8",
            )
            fake_xrun.chmod(0o755)
            environment = dict(os.environ)
            environment["SCALE240_XRUN"] = str(fake_xrun)
            environment["FAKE_XRUN_ARGUMENTS"] = str(argument_receipt)
            environment["FAKE_XRUN_FILELIST"] = str(filelist_receipt)
            completed = subprocess.run(
                [str(RUNNER)],
                cwd=ROOT,
                env=environment,
                check=False,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertIn("SCALE240_FULL_FABRIC_MANIFEST_PASS", completed.stdout)
            self.assertIn("SCALE240_FULL_FABRIC_XCELIUM_ELAB_PASS", completed.stdout)
            arguments = argument_receipt.read_text(encoding="utf-8").splitlines()
            self.assertIn("-64bit", arguments)
            self.assertIn("-sv", arguments)
            self.assertIn("-clean", arguments)
            self.assertIn("-elaborate", arguments)
            self.assertEqual(arguments[arguments.index("-top") + 1],
                             "scale240_full_fabric_240x180")
            runtime_sources = filelist_receipt.read_text(encoding="utf-8").splitlines()
            self.assertEqual(
                runtime_sources[:2],
                [
                    str(ROOT / "rtl/scale240/scale240_hybrid_overflow_leaf_4x4.sv"),
                    str(ROOT / "rtl/scale240/scale240_merge2.sv"),
                ],
            )
            self.assertEqual(len(runtime_sources), 3)
            self.assertTrue(runtime_sources[2].endswith("/scale240_full_fabric_240x180.sv"))

    def test_runner_requests_compile_and_elaboration_in_temporary_tree(self) -> None:
        source = RUNNER.read_text(encoding="utf-8")
        self.assertIn("mktemp -d /tmp/scale240-full-fabric-xrun.XXXXXX", source)
        self.assertIn("--output \"$generated_rtl\"", source)
        self.assertIn("verify_generated_artifact.py", source)
        self.assertLess(source.index("verify_generated_artifact.py"), source.index("command -v"))
        self.assertIn("-top scale240_full_fabric_240x180", source)
        self.assertIn("-snapshot \"$snapshot\" -elaborate", source)
        self.assertIn("-xmlibdirname \"$run_dir/xcelium.d\"", source)
        self.assertIn("-f \"$runtime_filelist\"", source)
        self.assertIn("exit 77", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
