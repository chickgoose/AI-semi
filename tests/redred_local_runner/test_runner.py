from __future__ import annotations

import ast
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
PROGRAM = ROOT / "tools/redred_local_runner/runner.py"
MANIFEST = ROOT / "tools/redred_local_runner/manifest.json"


def load_runner():
    spec = importlib.util.spec_from_file_location("redred_local_runner_test", PROGRAM)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RUNNER = load_runner()


PRODUCTION_INVENTORY = {
    "native_campaign": (Path("tests/redred_single_edge_campaign"), 112),
    "native_aggregate_adversarial": (
        Path("tests/redred_native_adapter_aggregate_adversarial"), 13),
    "endpoint_physical_local_compatibility": (Path("tests/k2_single_edge_endpoint"), 41),
    "vectorless_diagnostic": (Path("tests/k2_single_edge_vectorless"), 30),
    "system_goal_policy": (Path("tests/redred_system_goal"), 36),
    "current_final_selection": (Path("tests/redred_final_selection"), 19),
    "source_structure_pdk": (Path("tests/redred_single_edge_pdk_legality"), 17),
    "source_cdc_rdc": (Path("tests/redred_single_edge_cdc_rdc"), 23),
    "known_motion_coordinate": (Path("tests/known_motion_coordinate"), 24),
    "historical_selector_quarantine": (Path("tests/k2_final_selection"), 10),
}


def git(repo: Path, *arguments: str, input_bytes: bytes | None = None) -> str:
    result = subprocess.run(["git", *arguments], cwd=repo, input=input_bytes,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode:
        raise AssertionError(result.stderr.decode("utf-8", "replace"))
    return result.stdout.decode().strip()


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class ProductionManifestTests(unittest.TestCase):
    def test_manifest_is_exact_325_inventory(self) -> None:
        manifest, _ = RUNNER.load_manifest(ROOT)
        rows = {row["id"]: row["expected_tests"] for row in manifest["suites"]}
        self.assertEqual(rows, {key: value[1] for key, value in PRODUCTION_INVENTORY.items()})
        self.assertEqual(sum(rows.values()), 325)

    def test_source_test_methods_match_manifest_counts(self) -> None:
        observed: dict[str, int] = {}
        for suite_id, (relative, _) in PRODUCTION_INVENTORY.items():
            count = 0
            for path in sorted((ROOT / relative).rglob("test_*.py")):
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
                count += sum(
                    isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name.startswith("test_")
                    for node in ast.walk(tree)
                )
            observed[suite_id] = count
        self.assertEqual(observed, {
            key: value[1] for key, value in PRODUCTION_INVENTORY.items()
        })
        self.assertEqual(sum(observed.values()), 325)

    def test_required_object_closure_is_available_and_ancestral(self) -> None:
        manifest, _ = RUNNER.load_manifest(ROOT)
        expected = git(ROOT, "rev-parse", "HEAD")
        closure = RUNNER.verify_object_closure(
            ROOT, manifest, expected, RUNNER.deterministic_environment())
        self.assertEqual(len(closure), 14)
        self.assertTrue(all(row["available"] and row["ancestor_of_head"] for row in closure))

    def test_environment_inherits_only_path(self) -> None:
        with mock.patch.dict(os.environ, {"REDRED_SECRET": "must-not-leak"}, clear=False):
            environment = RUNNER.deterministic_environment()
        self.assertNotIn("REDRED_SECRET", environment)
        self.assertEqual(environment["GIT_NO_REPLACE_OBJECTS"], "1")
        self.assertEqual(environment["GIT_CONFIG_GLOBAL"], "/dev/null")


class FixtureRepository:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.repo = root / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.name", "Runner Test")
        git(self.repo, "config", "user.email", "runner@example.invalid")
        (self.repo / "tools/redred_local_runner").mkdir(parents=True)
        (self.repo / "fixture").mkdir()
        shutil.copy2(PROGRAM, self.repo / "tools/redred_local_runner/runner.py")
        self.suite = self.repo / "fixture/suite.py"
        self.tracked = self.repo / "fixture/tracked.txt"
        self.suite.write_text(
            "import os, sys\n"
            "assert 'REDRED_SECRET' not in os.environ\n"
            "print('fixture stdout')\n"
            "sys.stderr.write('Ran 325 tests in 0.001s\\n')\n",
            encoding="utf-8",
        )
        self.tracked.write_text("original\n", encoding="utf-8")
        self.commit("fixture base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        self.manifest_path = self.repo / "tools/redred_local_runner/manifest.json"
        self.manifest = {
            "schema": "redred-local-runner-manifest-v1",
            "profile": "redred-related-local-325",
            "expected_total_tests": 325,
            "allowed_parent_environment": ["PATH"],
            "required_git_objects": [{"role": "fixture_base", "commit": self.base}],
            "suites": [{
                "id": "fixture_suite",
                "expected_tests": 325,
                "timeout_seconds": 30,
                "argv": ["{python}", "-B", "fixture/suite.py"],
                "env": {},
            }],
        }
        write_json(self.manifest_path, self.manifest)
        self.commit("fixture manifest")

    @property
    def head(self) -> str:
        return git(self.repo, "rev-parse", "HEAD")

    def commit(self, message: str) -> None:
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", message)

    def update_manifest(self) -> None:
        write_json(self.manifest_path, self.manifest)
        self.commit("update manifest")


class RunnerBehaviorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="redred-runner-tests.")
        self.root = Path(self.temporary.name)
        self.fixture = FixtureRepository(self.root)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def receipt_path(self, name: str = "receipt.json") -> Path:
        return self.root / name

    def test_success_hashes_streams_and_writes_exclusive_receipt(self) -> None:
        with mock.patch.dict(os.environ, {"REDRED_SECRET": "must-not-leak"}, clear=False):
            receipt = RUNNER.run_profile(
                self.fixture.repo, self.fixture.head, self.receipt_path())
        self.assertEqual(receipt["status"], "PASS")
        self.assertEqual(receipt["totals"]["observed"], 325)
        self.assertEqual(receipt["totals"]["suite_count_executed"], 1)
        row = receipt["suites"][0]
        self.assertEqual(row["stdout_sha256"], hashlib.sha256(b"fixture stdout\n").hexdigest())
        self.assertEqual(
            row["stderr_sha256"],
            hashlib.sha256(b"Ran 325 tests in 0.001s\n").hexdigest(),
        )
        persisted = json.loads(self.receipt_path().read_text(encoding="utf-8"))
        unsigned = dict(persisted)
        seal = unsigned.pop("receipt_sha256")
        self.assertEqual(seal, hashlib.sha256(RUNNER.canonical(unsigned)).hexdigest())
        self.assertEqual(self.receipt_path().stat().st_mode & 0o777, 0o600)

    def test_existing_receipt_is_never_overwritten(self) -> None:
        output = self.receipt_path()
        output.write_bytes(b"owner data")
        with self.assertRaisesRegex(RUNNER.RunnerError, "already exists"):
            RUNNER.run_profile(self.fixture.repo, self.fixture.head, output)
        self.assertEqual(output.read_bytes(), b"owner data")

    def test_dirty_tracked_source_fails_before_suite(self) -> None:
        self.fixture.tracked.write_text("dirty\n", encoding="utf-8")
        receipt = RUNNER.run_profile(
            self.fixture.repo, self.fixture.head, self.receipt_path())
        self.assertEqual(receipt["status"], "FAIL")
        self.assertIn("tracked worktree is not clean", receipt["error"])
        self.assertEqual(receipt["suites"], [])

    def test_replace_ref_and_graft_are_rejected(self) -> None:
        git(self.fixture.repo, "replace", self.fixture.base, self.fixture.head)
        replaced = RUNNER.run_profile(
            self.fixture.repo, self.fixture.head, self.receipt_path("replace.json"))
        self.assertEqual(replaced["status"], "FAIL")
        self.assertIn("replacement refs", replaced["error"])
        git(self.fixture.repo, "replace", "-d", self.fixture.base)

        graft = self.fixture.repo / ".git/info/grafts"
        graft.write_text(self.fixture.base + "\n", encoding="ascii")
        grafted = RUNNER.run_profile(
            self.fixture.repo, self.fixture.head, self.receipt_path("graft.json"))
        self.assertEqual(grafted["status"], "FAIL")
        self.assertIn("graft/alternate", grafted["error"])

    def test_missing_and_nonancestor_closure_fail_closed(self) -> None:
        self.fixture.manifest["required_git_objects"][0]["commit"] = "f" * 40
        self.fixture.update_manifest()
        missing = RUNNER.run_profile(
            self.fixture.repo, self.fixture.head, self.receipt_path("missing.json"))
        self.assertEqual(missing["status"], "FAIL")
        self.assertIn("unavailable", missing["error"])

        fixture = FixtureRepository(self.root / "second")
        tree = git(fixture.repo, "mktree", input_bytes=b"")
        side = git(fixture.repo, "commit-tree", tree, "-m", "unreachable side commit")
        fixture.manifest["required_git_objects"][0]["commit"] = side
        fixture.update_manifest()
        nonancestor = RUNNER.run_profile(
            fixture.repo, fixture.head, self.receipt_path("nonancestor.json"))
        self.assertEqual(nonancestor["status"], "FAIL")
        self.assertIn("outside HEAD closure", nonancestor["error"])

    def test_suite_mutation_is_confined_to_isolated_clone(self) -> None:
        self.fixture.suite.write_text(
            "from pathlib import Path\n"
            "import sys\n"
            "Path('fixture/tracked.txt').write_text('mutated\\n')\n"
            "sys.stderr.write('Ran 325 tests in 0.001s\\n')\n",
            encoding="utf-8",
        )
        self.fixture.commit("mutating suite")
        receipt = RUNNER.run_profile(
            self.fixture.repo, self.fixture.head, self.receipt_path())
        self.assertEqual(receipt["status"], "FAIL")
        self.assertIn("tracked worktree is not clean", receipt["error"])
        self.assertEqual(self.fixture.tracked.read_text(encoding="utf-8"), "original\n")
        self.assertEqual(git(self.fixture.repo, "status", "--porcelain"), "")

    def test_manifest_count_drift_is_rejected(self) -> None:
        manifest = copy.deepcopy(self.fixture.manifest)
        manifest["suites"][0]["expected_tests"] = 320
        write_json(self.fixture.manifest_path, manifest)
        with self.assertRaisesRegex(RUNNER.RunnerError, "sums to 320"):
            RUNNER.load_manifest(self.fixture.repo)


if __name__ == "__main__":
    unittest.main()
