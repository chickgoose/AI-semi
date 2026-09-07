import subprocess
import sys
import unittest
from pathlib import Path

from tests.redred_cluster2_scale240.hybrid_mutation_harness import (
    HybridOracle,
    MUTANTS,
    MUTANT_TARGETS,
    SCENARIOS,
    run_mutation_campaign,
    run_scenarios,
)


class HybridOracleAdversarialTest(unittest.TestCase):
    def test_reference_passes_every_adversarial_scenario(self) -> None:
        self.assertEqual(run_scenarios(HybridOracle), {})

    def test_every_mutant_fails_its_named_adversarial_scenario(self) -> None:
        self.assertEqual(set(MUTANTS), set(MUTANT_TARGETS))
        for name, mutant in MUTANTS.items():
            with self.subTest(mutant=name):
                failures = run_scenarios(mutant)
                self.assertIn(MUTANT_TARGETS[name], failures, failures)
                self.assertTrue(
                    failures[MUTANT_TARGETS[name]].startswith("AssertionError:"),
                    failures,
                )

    def test_partial_head_family_covers_both_loss_and_duplication(self) -> None:
        self.assertIn("partial_head_mask_loss", MUTANTS)
        self.assertIn("partial_head_mask_duplication", MUTANTS)
        self.assertEqual(
            MUTANT_TARGETS["partial_head_mask_loss"], "partial_head_mask"
        )
        self.assertEqual(
            MUTANT_TARGETS["partial_head_mask_duplication"], "partial_head_mask"
        )

    def test_campaign_has_no_survivor(self) -> None:
        passed, lines = run_mutation_campaign()
        self.assertTrue(passed, "\n".join(lines))
        self.assertEqual(len(MUTANTS), 8)
        self.assertEqual(len(SCENARIOS), 7)


class HybridMutationCliTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.runner = Path(__file__).with_name("hybrid_mutation_harness.py")

    def run_cli(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(self.runner), *arguments],
            cwd=self.runner.parents[2],
            check=False,
            capture_output=True,
            text=True,
        )

    def test_reference_cli_passes(self) -> None:
        result = self.run_cli("--candidate", "reference")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("CANDIDATE_PASS candidate=reference scenarios=7", result.stdout)

    def test_mutant_cli_fails(self) -> None:
        result = self.run_cli("--candidate", "full_pop_false_drop")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("SCENARIO_FAIL name=full_pop_replacement", result.stdout)
        self.assertIn("CANDIDATE_FAIL", result.stdout)

    def test_campaign_cli_passes_and_reports_all_kills(self) -> None:
        result = self.run_cli("--campaign")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("REFERENCE_PASS scenarios=7", result.stdout)
        for mutant in MUTANTS:
            self.assertIn(f"MUTANT_KILLED name={mutant}", result.stdout)
        self.assertIn("MUTATION_CAMPAIGN_PASS killed=8 survived=0", result.stdout)


if __name__ == "__main__":
    unittest.main()
