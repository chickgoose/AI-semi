"""Root launch cannot rely on an old, incomplete or skipped test receipt."""
import json
from pathlib import Path
import tempfile
import unittest

from benchmarks.redred_predictor_comparison_v1.continuous_campaign import (
    REQUIRED_CONTINUOUS_SUITES, validated_correctness,
)
from benchmarks.redred_predictor_comparison_v1.engine import ReplayError


class CorrectnessAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "correctness.json"
        self.code = {"benchmarks/example.py": "a" * 64}
        self.receipt = {
            "status": "PASS", "test_count": 150, "failures": 0, "errors": 0,
            "skips": 0, "implementation_unchanged": True,
            "implementation_sha256": self.code,
            "suites": sorted(REQUIRED_CONTINUOUS_SUITES),
        }

    def put(self, value):
        self.path.write_text(json.dumps(value))

    def test_bound_complete_receipt_accepted(self):
        self.put(self.receipt)
        self.assertEqual(validated_correctness(self.path, self.code), self.receipt)

    def test_zero_skips_errors_failures_required(self):
        for key in ("failures", "errors", "skips"):
            with self.subTest(key=key):
                self.put(dict(self.receipt, **{key: 1}))
                with self.assertRaises(ReplayError):
                    validated_correctness(self.path, self.code)

    def test_current_implementation_binding_required(self):
        self.put(self.receipt)
        with self.assertRaises(ReplayError):
            validated_correctness(self.path, {"benchmarks/example.py": "b" * 64})

    def test_all_continuous_suites_required(self):
        for missing in REQUIRED_CONTINUOUS_SUITES:
            with self.subTest(missing=missing):
                self.put(dict(self.receipt, suites=sorted(REQUIRED_CONTINUOUS_SUITES - {missing})))
                with self.assertRaises(ReplayError):
                    validated_correctness(self.path, self.code)

    def test_status_count_and_unchanged_required(self):
        for change in ({"status": "FAIL"}, {"test_count": 0}, {"implementation_unchanged": False}):
            with self.subTest(change=change):
                self.put(dict(self.receipt, **change))
                with self.assertRaises(ReplayError):
                    validated_correctness(self.path, self.code)


if __name__ == "__main__":
    unittest.main()
