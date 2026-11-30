#!/usr/bin/env python3
"""Self-contained and workspace integration tests for the A9 K2 lock."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest


REPO = Path(__file__).resolve().parents[2]
CHECKER_PATH = REPO / "scripts/check_k2_capability_manifest.py"
MANIFEST_PATH = REPO / "contracts/k2_final_candidates/capability_manifest.json"
SPEC = importlib.util.spec_from_file_location("k2_capability_checker", CHECKER_PATH)
assert SPEC and SPEC.loader
checker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checker)


class K2CapabilityManifestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.document = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    def test_canonical_manifest_is_exact(self) -> None:
        checker.validate_manifest(self.document)
        self.assertEqual(
            checker.capability_digest(self.document),
            checker.EXPECTED_CAPABILITY_SHA256,
        )

    def test_all_negative_mutations_are_killed(self) -> None:
        killed = checker.run_negative_mutations(self.document)
        self.assertEqual(len(killed), len(checker.NEGATIVE_MUTATIONS))
        self.assertEqual(len(killed), len(set(killed)))

    def test_contract_only_executable(self) -> None:
        run = subprocess.run(
            [sys.executable, str(CHECKER_PATH), "--contract-only",
             "--negative-mutations"],
            cwd=REPO, capture_output=True, text=True,
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("A9_K2_CAPABILITY_CHECK_PASS", run.stdout)
        self.assertIn(
            f"mutations_killed={len(checker.NEGATIVE_MUTATIONS)}", run.stdout
        )

    def test_pinned_workspace_revisions_and_files_when_available(self) -> None:
        workspace = REPO.parent
        roots = {name: workspace / name for name in ("a2", "a3", "a7")}
        if not all((root / ".git").exists() for root in roots.values()):
            self.skipTest("sibling A2/A3/A7 repositories are not installed")
        checked = checker.verify_sources(self.document, roots)
        expected = sum(
            len(candidate["source_files"]) + len(candidate.get("contract_files", {}))
            for candidate in self.document["candidates"].values()
        )
        self.assertEqual(checked, expected)


if __name__ == "__main__":
    unittest.main()
