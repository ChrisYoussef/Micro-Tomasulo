import unittest

from src.branch import BranchUnit, RecoveryManager, TwoBitPredictor
from src.execute.alu import ExecutionUnit
from src.issue.issue_stage import (
    Instruction,
    IssueStage,
    RegisterFile,
    ReservationStation,
)


def registers(prefix, values=None):
    return RegisterFile.create([f"{prefix}{i}" for i in range(8)], values)


def int_pool(count=1):
    return [ReservationStation(f"INT{i + 1}", "int") for i in range(count)]


class PredictorTests(unittest.TestCase):
    def test_bits_start_at_11_and_predict_taken(self):
        predictor = TwoBitPredictor()
        self.assertEqual(predictor.bits, "11")
        self.assertTrue(predictor.predict())

    def test_standard_state_diagram(self):
        predictor = TwoBitPredictor()
        steps = [
            (False, "10", True),   # 11 -> 10, still predicts taken
            (False, "01", False),  # 10 -> 01, flips to not taken
            (False, "00", False),
            (False, "00", False),  # saturates at 00
            (True, "01", False),
            (True, "10", True),
            (True, "11", True),
            (True, "11", True),    # saturates at 11
        ]
        for taken, bits, prediction in steps:
            predictor.update(taken)
            self.assertEqual((predictor.bits, predictor.predict()), (bits, prediction))

    def test_snapshot_and_validation(self):
        [view] = TwoBitPredictor(initial_state=2).snapshot()
        self.assertEqual(
            view,
            {"index": 0, "bits": "10", "counter": 2, "state": "weakly taken",
             "prediction": "taken"},
        )
        for bad in (4, -1, True, 1.0):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                TwoBitPredictor(bad)


class BranchUnitTests(unittest.TestCase):
    def test_bne_waits_for_tag_then_resolves_after_latency(self):
        ints = registers("R", {"R2": 3})
        ints.rename("R1", "INT2")
        unit = BranchUnit(ints, int_pool(), latency=2)
        bne = Instruction("BNE", None, "R1", "R2", immediate=8, pc=20)
        station = unit.issue(bne, sequence=5, predicted_taken=True)
        self.assertEqual((station.name, station.tag1), ("INT1", "INT2"))

        self.assertEqual(unit.step(lambda _: True), [])  # still waiting on R1
        station.capture("INT2", 1)  # CDB broadcast
        self.assertEqual(unit.step(lambda _: True), [])  # first of two cycles
        [outcome] = unit.step(lambda _: True)
        self.assertTrue(outcome.taken)
        self.assertFalse(outcome.mispredicted)
        self.assertEqual((outcome.next_pc, outcome.sequence), (8, 5))
        self.assertFalse(station.busy)
        self.assertFalse(unit.holds_branch(station))

    def test_beq_not_taken_falls_through_and_reports_mispredict(self):
        unit = BranchUnit(registers("R", {"R1": 1, "R2": 2}), int_pool(), latency=1)
        unit.issue(Instruction("BEQ", None, "R1", "R2", immediate=0, pc=12), 0, True)
        [outcome] = unit.step(lambda _: True)
        self.assertFalse(outcome.taken)
        self.assertTrue(outcome.mispredicted)
        self.assertEqual(outcome.next_pc, 16)

    def test_branch_does_not_start_while_gate_says_no(self):
        unit = BranchUnit(registers("R"), int_pool(), latency=1)
        station = unit.issue(Instruction("BEQ", None, "R0", "R0", immediate=0), 3, False)
        self.assertEqual(unit.step(lambda _: False), [])
        self.assertFalse(station.executing)
        self.assertEqual(len(unit.step(lambda _: True)), 1)

    def test_full_pool_stalls_and_bad_branches_are_rejected(self):
        unit = BranchUnit(registers("R"), int_pool(), latency=1)
        self.assertIsNotNone(unit.issue(Instruction("BNE", None, "R0", "R1", immediate=0), 0, False))
        self.assertIsNone(unit.issue(Instruction("BNE", None, "R0", "R1", immediate=0), 1, False))
        bad = [
            Instruction("BNE", "R1", "R0", "R1", immediate=0),  # has destination
            Instruction("BNE", None, "F0", "R1", immediate=0),  # FP source
            Instruction("BNE", None, "R0", None, immediate=0),  # missing source
            Instruction("BNE", None, "R0", "R1", immediate=6),  # not word aligned
            Instruction("BNE", None, "R0", "R1", immediate=None),
            Instruction("JMP", None, "R0", "R1", immediate=0),
        ]
        for instruction in bad:
            with self.subTest(instruction=instruction), self.assertRaises(ValueError):
                unit.validate(instruction)

    def test_branch_shares_integer_stations_with_addi(self):
        """Spec: integer ops AND branches use the integer reservation stations."""
        ints = registers("R")
        issue = IssueStage(registers("F"), ints, {"add": 0, "mul": 0, "int": 2})
        unit = BranchUnit(ints, issue.stations, latency=1)
        branch = unit.issue(Instruction("BNE", None, "R0", "R1", immediate=0), 0, False)
        addi = issue.issue(Instruction("ADDI", "R2", "R0", immediate=1))
        self.assertEqual((branch.name, addi.name), ("INT1", "INT2"))
        self.assertIsNone(issue.issue(Instruction("ADDI", "R3", "R0", immediate=1)))
        # The ALU skips the branch (no destination) and only runs the ADDI.
        results = ExecutionUnit({"int": 1}).step(issue.stations)
        self.assertEqual([result.tag for result in results], ["INT2"])
        self.assertFalse(branch.executing)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.fp = registers("F", {"F2": 3.0, "F3": 4.0, "F4": 10.0, "F5": 1.0})
        self.ints = registers("R")
        self.issue = IssueStage(self.fp, self.ints, {"add": 3, "mul": 0, "int": 1})
        self.recovery = RecoveryManager(self.fp, self.ints)

    def entries(self, order):
        return [
            (order[station.name], station.name, station.clear)
            for station in self.issue.stations
            if station.busy
        ]

    def test_speculation_window(self):
        self.recovery.on_branch_issue(4)
        self.assertFalse(self.recovery.is_speculative(3))
        self.assertFalse(self.recovery.is_speculative(4))
        self.assertTrue(self.recovery.is_speculative(5))
        self.recovery.confirm(4)
        self.assertFalse(self.recovery.is_speculative(5))

    def test_flush_clears_younger_stations_and_restores_rename_table(self):
        older = self.issue.issue(Instruction("ADD.D", "F1", "F2", "F3"))  # seq 0
        self.recovery.on_branch_issue(1)
        wrong = self.issue.issue(Instruction("SUB.D", "F6", "F4", "F5"))  # seq 2
        self.assertEqual(self.fp.status["F6"], wrong.name)

        order = {older.name: 0, wrong.name: 2}
        flushed = self.recovery.flush(1, self.entries(order))

        self.assertEqual(flushed, [wrong.name])
        self.assertFalse(wrong.busy)
        self.assertTrue(older.busy)
        self.assertIsNone(self.fp.status["F6"])
        self.assertEqual(self.fp.status["F1"], older.name)
        self.assertEqual(self.recovery.unresolved_branches(), [])

    def test_older_result_hidden_by_wrong_path_rename_survives_flush(self):
        """The case from the design doc: ADD.D F1 / BNE (wrong) / SUB.D F1."""
        older = self.issue.issue(Instruction("ADD.D", "F1", "F2", "F3"))
        self.recovery.on_branch_issue(1)
        wrong = self.issue.issue(Instruction("SUB.D", "F1", "F4", "F5"))
        self.assertEqual(self.fp.status["F1"], wrong.name)

        # ADD1 broadcasts 7.0; the register file refuses it because F1 now says ADD2.
        older.finished = True
        self.assertFalse(self.fp.write_if_current("F1", older.name, 7.0))
        self.issue.receive_broadcast(older.name, 7.0)
        self.recovery.on_broadcast(older.name, 7.0)

        self.recovery.flush(1, self.entries({wrong.name: 2}))
        self.assertEqual(self.fp.values["F1"], 7.0)
        self.assertIsNone(self.fp.status["F1"])

    def test_nested_branch_flush_drops_younger_checkpoints(self):
        self.recovery.on_branch_issue(1)
        self.recovery.on_branch_issue(3)
        self.recovery.flush(1, [])
        self.assertEqual(self.recovery.unresolved_branches(), [])

    def test_flush_calls_memory_flush_after(self):
        calls = []

        class Memory:
            def flush_after(self, branch_inst_id):
                calls.append(branch_inst_id)

        self.recovery.on_branch_issue(7)
        self.recovery.flush(7, [], Memory())
        self.assertEqual(calls, [7])

    def test_flush_of_unknown_branch_and_out_of_order_registration_rejected(self):
        with self.assertRaises(ValueError):
            self.recovery.flush(9, [])
        self.recovery.on_branch_issue(5)
        with self.assertRaises(ValueError):
            self.recovery.on_branch_issue(2)


if __name__ == "__main__":
    unittest.main()
