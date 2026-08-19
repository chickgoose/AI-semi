from pathlib import Path
import re
import unittest


REPO = Path(__file__).resolve().parents[2]
WRAPPER = (
    REPO
    / "rtl/candidates/a2_batched_iwrr_single_edge"
    / "a2_batched_iwrr_single_edge_top.sv"
)


class A2SingleEdgeAcceptGateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = WRAPPER.read_text()

    def test_source_accept_uses_ready_mask_without_count_gate(self) -> None:
        match = re.search(r"assign\s+source_accept_o\s*=\s*([^;]+);", self.source)
        self.assertIsNotNone(match)
        expression = re.sub(r"\s+", "", match.group(1))
        self.assertEqual(expression, "scheduler_bitmap&{16{scheduler_ready}}")
        self.assertNotIn("scheduler_commit", expression)
        self.assertNotIn("scheduler_count", expression)

    def test_scheduler_commit_and_state_update_semantics_are_preserved(self) -> None:
        compact = re.sub(r"\s+", "", self.source)
        self.assertIn(
            "assignscheduler_commit=(scheduler_count!=2'd0)&&scheduler_ready;",
            compact,
        )
        self.assertIn(".bundle_ready(scheduler_ready)", compact)
        self.assertIn("elseif(scheduler_ready)begin", compact)
        self.assertIn("buffer_valid_q<=(scheduler_count!=2'd0);", compact)

    def test_count_zero_scheduler_bitmap_is_checked_by_wrapper(self) -> None:
        compact = re.sub(r"\s+", "", self.source)
        self.assertIn("expected_bitmap=16'd0;", compact)
        self.assertIn("(scheduler_bitmap!=expected_bitmap)", compact)


if __name__ == "__main__":
    unittest.main()
