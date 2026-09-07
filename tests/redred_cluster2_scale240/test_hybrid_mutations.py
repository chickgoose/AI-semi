import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests.redred_cluster2_scale240.hybrid_mutation_harness import (
    HybridOracle,
    MUTANTS,
    MUTANT_TARGETS,
    SCENARIOS,
    run_mutation_campaign,
    run_scenarios,
)
from tests.redred_cluster2_scale240 import production_mutation_adapter as binding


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


class ProductionMutationBindingTest(unittest.TestCase):
    def test_named_registries_are_exactly_bound(self) -> None:
        self.assertEqual(tuple(SCENARIOS), binding.SCENARIO_NAMES)
        self.assertEqual(MUTANT_TARGETS, binding.BOUND_MUTANT_TARGETS)
        self.assertEqual(
            {name: factory.__name__ for name, factory in MUTANTS.items()},
            binding.BOUND_MUTANT_CLASS_NAMES,
        )
        self.assertEqual(
            binding.PRODUCTION_BACKENDS,
            (binding.BUFFER_BACKEND, binding.HYBRID_BACKEND),
        )

    def test_both_production_references_pass_all_named_scenarios(self) -> None:
        receipts = {}
        for backend in binding.PRODUCTION_BACKENDS:
            for scenario in binding.SCENARIO_NAMES:
                with self.subTest(backend=backend, scenario=scenario):
                    receipt = binding.run_production_scenario(backend, scenario)
                    binding.validate_production_receipt(receipt)
                    receipts[backend, scenario] = receipt
                    self.assertEqual(receipt.backend, backend)
                    self.assertEqual(receipt.scenario, scenario)
        for scenario in binding.SCENARIO_NAMES:
            self.assertEqual(
                receipts[binding.BUFFER_BACKEND, scenario].comparable(),
                receipts[binding.HYBRID_BACKEND, scenario].comparable(),
                scenario,
            )
        self.assertEqual(
            receipts[binding.BUFFER_BACKEND, "full_pop_replacement"].callable_origin,
            "benchmarks.redred_cluster2_scale240.buffer_model:run_cycle_model",
        )
        self.assertEqual(
            receipts[binding.HYBRID_BACKEND, "full_pop_replacement"].callable_origin,
            "benchmarks.redred_cluster2_scale240.hybrid_oracle:run_oracle",
        )
        repo_root = Path(__file__).resolve().parents[2]
        self.assertEqual(
            Path(
                receipts[
                    binding.BUFFER_BACKEND, "full_pop_replacement"
                ].callable_file
            ),
            repo_root / "benchmarks/redred_cluster2_scale240/buffer_model.py",
        )
        self.assertEqual(
            Path(
                receipts[
                    binding.HYBRID_BACKEND, "full_pop_replacement"
                ].callable_file
            ),
            repo_root / "benchmarks/redred_cluster2_scale240/hybrid_oracle.py",
        )

    def test_every_mutant_is_killed_at_each_production_boundary(self) -> None:
        expected_reasons = {
            "full_pop_false_drop": "lane-load direct credit was lost",
            "overflow_full_same_cycle_space": "freed slot rejected",
            "partial_head_mask_loss": "accepted/retired conservation failed",
            "partial_head_mask_duplication": "retirement duplicated",
            "new_arrival_bypasses_older_overflow": "older overflow was bypassed",
            "polarity_tag_misalignment": "row polarity/source alignment changed",
            "valid_payload_changes_while_stalled": "stalled payload changed",
            "hidden_reset_loss": "dirty invocation boundary was hidden",
        }
        for backend in binding.PRODUCTION_BACKENDS:
            for mutant, target in MUTANT_TARGETS.items():
                with self.subTest(backend=backend, mutant=mutant, target=target):
                    reference = binding.run_production_scenario(backend, target)
                    binding.validate_production_receipt(reference)
                    mutated = binding.apply_bound_mutant(mutant, reference)
                    with self.assertRaisesRegex(
                        AssertionError, expected_reasons[mutant]
                    ):
                        binding.validate_production_receipt(mutated)

    def test_bound_campaign_reinvokes_real_backend_for_every_kill(self) -> None:
        real_buffer = binding.buffer_model.run_cycle_model
        real_hybrid = binding.hybrid_oracle.run_oracle
        with (
            mock.patch.object(
                binding.buffer_model, "run_cycle_model", wraps=real_buffer
            ) as buffer_call,
            mock.patch.object(
                binding.hybrid_oracle, "run_oracle", wraps=real_hybrid
            ) as hybrid_call,
        ):
            passed, lines = binding.run_production_bindings(
                MUTANTS, MUTANT_TARGETS, run_scenarios
            )
        self.assertTrue(passed, "\n".join(lines))
        expected_calls = len(SCENARIOS) + len(MUTANTS)
        self.assertEqual(buffer_call.call_count, expected_calls)
        self.assertEqual(hybrid_call.call_count, expected_calls)
        for backend in binding.PRODUCTION_BACKENDS:
            self.assertIn(
                f"PRODUCTION_REFERENCE_PASS backend={backend} "
                "direct_scenarios=6 reset_ledger_derived=1 total=7",
                lines,
            )
            for mutant, target in MUTANT_TARGETS.items():
                self.assertTrue(
                    any(
                        f"MUTANT_KILLED backend={backend} name={mutant} "
                        f"target={target}" in line
                        for line in lines
                    ),
                    "\n".join(lines),
                )
        self.assertIn(
            "PRODUCTION_MUTATION_PASS backends=2 killed=16 "
            "normalized_public_behavior=14 reset_ledger_derived=2 survived=0",
            lines,
        )

    def test_same_named_inert_classes_cannot_receive_kill_credit(self) -> None:
        inert_mutants = {
            name: type(class_name, (), {})
            for name, class_name in binding.BOUND_MUTANT_CLASS_NAMES.items()
        }
        passed, lines = binding.run_production_bindings(
            inert_mutants, MUTANT_TARGETS, run_scenarios
        )
        self.assertFalse(passed)
        joined = "\n".join(lines)
        self.assertIn("existing mutant was not killed by named scenario", joined)
        self.assertNotIn("PRODUCTION_MUTATION_PASS", joined)

    def test_campaign_cannot_pass_when_buffer_model_regresses(self) -> None:
        with mock.patch.object(
            binding.buffer_model,
            "run_cycle_model",
            side_effect=RuntimeError("injected buffer production regression"),
        ):
            passed, lines = run_mutation_campaign()
        self.assertFalse(passed)
        joined = "\n".join(lines)
        self.assertIn(
            "PRODUCTION_REFERENCE_FAIL backend=buffer_model", joined
        )
        self.assertIn("MUTATION_CAMPAIGN_FAIL production_bindings=FAIL", joined)

    def test_campaign_cannot_pass_when_hybrid_oracle_regresses(self) -> None:
        with mock.patch.object(
            binding.hybrid_oracle,
            "run_oracle",
            side_effect=RuntimeError("injected hybrid production regression"),
        ):
            passed, lines = run_mutation_campaign()
        self.assertFalse(passed)
        joined = "\n".join(lines)
        self.assertIn(
            "PRODUCTION_REFERENCE_FAIL backend=hybrid_oracle", joined
        )
        self.assertIn("MUTATION_CAMPAIGN_FAIL production_bindings=FAIL", joined)

    def test_late_production_assertion_is_not_miscredited_as_a_kill(self) -> None:
        real_buffer = binding.buffer_model.run_cycle_model
        calls = 0

        def fail_after_reference(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == len(SCENARIOS) + 1:
                raise AssertionError("late production assertion")
            return real_buffer(*args, **kwargs)

        with mock.patch.object(
            binding.buffer_model,
            "run_cycle_model",
            side_effect=fail_after_reference,
        ):
            passed, lines = run_mutation_campaign()
        self.assertFalse(passed)
        joined = "\n".join(lines)
        self.assertIn("PRODUCTION_BINDING_FAIL backend=buffer_model", joined)
        self.assertIn("late production assertion", joined)
        self.assertNotIn(
            "MUTANT_KILLED backend=buffer_model name=full_pop_false_drop",
            joined,
        )

    def test_reset_receipt_scope_is_explicitly_not_a_reset_transition(self) -> None:
        for backend in binding.PRODUCTION_BACKENDS:
            receipt = binding.run_production_scenario(backend, "reset_loss_receipt")
            self.assertIsNotNone(receipt.reset_boundary)
            self.assertEqual(
                receipt.reset_boundary.evidence,
                "DERIVED_FROM_PRODUCTION_LEDGER_NOT_RESET_TRANSITION",
            )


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
            for backend in binding.PRODUCTION_BACKENDS:
                self.assertIn(
                    f"MUTANT_KILLED backend={backend} name={mutant}",
                    result.stdout,
                )
        self.assertIn(
            "PRODUCTION_REFERENCE_PASS backend=buffer_model "
            "direct_scenarios=6 reset_ledger_derived=1 total=7",
            result.stdout,
        )
        self.assertIn(
            "PRODUCTION_REFERENCE_PASS backend=hybrid_oracle "
            "direct_scenarios=6 reset_ledger_derived=1 total=7",
            result.stdout,
        )
        self.assertIn("PRODUCTION_DIFFERENTIAL_PASS scenarios=7", result.stdout)
        self.assertIn(
            "MUTATION_CAMPAIGN_PASS standalone_killed=8 "
            "normalized_public_behavior=14 "
            "reset_ledger_derived=2 survived=0",
            result.stdout,
        )


if __name__ == "__main__":
    unittest.main()
