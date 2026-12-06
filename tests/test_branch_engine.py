import unittest

from src.engine import Config, TomasuloEngine
from src.issue.issue_stage import Instruction


def config(**overrides):
    values = {
        "latencies": {"add": 1, "mul": 1, "int": 1, "branch": 1},
        "stations": {"add": 2, "mul": 1, "int": 2, "branch": 2},
    }
    values.update(overrides)
    return Config(**values)


# Byte PCs: instruction i sits at pc 4*i, so LOOP (index 2) is pc 8.
COUNTING_LOOP = [
    Instruction("ADDI", "R1", "R0", immediate=0),
    Instruction("ADDI", "R2", "R0", immediate=3),
    Instruction("ADDI", "R3", "R3", immediate=5),  # LOOP:
    Instruction("ADDI", "R1", "R1", immediate=1),
    Instruction("BNE", None, "R1", "R2", immediate=8),
    Instruction("ADDI", "R4", "R0", immediate=9),
]


class BranchEngineTests(unittest.TestCase):
    def run_loop(self, **overrides):
        engine = TomasuloEngine(config(**overrides))
        engine.load_program(COUNTING_LOOP)
        snapshot = engine.run()
        self.assertTrue(snapshot.halted)
        self.assertEqual(snapshot.note, "")
        return engine, snapshot

    def test_loop_runs_three_times_with_two_mispredicts(self):
        engine, snapshot = self.run_loop()
        values = engine.int_registers.values
        self.assertEqual((values["R1"], values["R3"], values["R4"]), (3, 15, 9))
        # Iteration 1: predict not taken (wrong). 2: taken (right). 3: taken (wrong, exit).
        self.assertEqual(snapshot.stats["mispredicts"], 2)
        self.assertEqual(engine.predictor.counters[4], 2)  # 1 -> 2 -> 3 -> 2
        self.assertTrue(all(tag is None for tag in engine.int_registers.status.values()))

    def test_loop_gives_same_result_in_order(self):
        engine, _ = self.run_loop(in_order=True)
        values = engine.int_registers.values
        self.assertEqual((values["R1"], values["R3"], values["R4"]), (3, 15, 9))

    def test_loop_with_slow_branch_and_small_pools(self):
        engine, _ = self.run_loop(
            latencies={"add": 1, "mul": 1, "int": 3, "branch": 4},
            stations={"add": 1, "mul": 1, "int": 1, "branch": 1},
        )
        values = engine.int_registers.values
        self.assertEqual((values["R1"], values["R3"], values["R4"]), (3, 15, 9))

    def test_older_result_survives_flush_of_wrong_path_rename(self):
        engine = TomasuloEngine(config(
            latencies={"add": 5, "mul": 1, "int": 1, "branch": 6},
            fp_initial_values={"F2": 2.0, "F3": 3.0, "F4": 10.0, "F5": 1.0},
        ))
        engine.load_program([
            Instruction("ADD.D", "F1", "F2", "F3"),            # finishes while BEQ is pending
            Instruction("BEQ", None, "R0", "R0", immediate=12),  # taken; predicted not taken
            Instruction("SUB.D", "F1", "F4", "F5"),            # wrong path, renames F1
            Instruction("ADDI", "R5", "R0", immediate=1),
        ])
        saw_wrong_path_rename = False
        while not engine.halted:
            engine.step()
            stations = engine.issue_stage.stations
            if any(s.busy and s.instruction.opcode == "SUB.D" for s in stations):
                saw_wrong_path_rename |= engine.fp_registers.status["F1"] is not None
                self.assertFalse(
                    any(s.executing for s in stations if s.instruction
                        and s.instruction.opcode == "SUB.D"),
                    "wrong-path instruction must not execute",
                )
        self.assertTrue(saw_wrong_path_rename)
        self.assertEqual(engine.note, "")
        self.assertEqual(engine.fp_registers.values["F1"], 5.0)
        self.assertIsNone(engine.fp_registers.status["F1"])
        self.assertEqual(engine.int_registers.values["R5"], 1)
        self.assertEqual(engine.stats.mispredicts, 1)

    def test_correct_prediction_does_not_flush(self):
        engine = TomasuloEngine(config())
        engine.load_program([
            Instruction("BNE", None, "R0", "R0", immediate=0),  # never taken
            Instruction("ADDI", "R1", "R0", immediate=4),
        ])
        snapshot = engine.run()
        self.assertEqual(snapshot.stats["mispredicts"], 0)
        self.assertEqual(engine.int_registers.values["R1"], 4)

    def test_snapshot_shows_branch_stations_and_predictor(self):
        engine = TomasuloEngine(config(branch_entries=8))
        engine.load_program(COUNTING_LOOP)
        snapshot = engine.snapshot()
        self.assertIn("BR1", [station["name"] for station in snapshot.stations])
        self.assertEqual(len(snapshot.predictor), 8)
        self.assertIn("BNE R1, R2, @8", [item["text"] for item in snapshot.queue])

    def test_missing_branch_pool_halts_with_note(self):
        engine = TomasuloEngine(config(stations={"add": 1, "int": 1}))
        engine.load_program([Instruction("BNE", None, "R0", "R1", immediate=0)])
        snapshot = engine.step()
        self.assertTrue(snapshot.halted)
        self.assertIn("branch stations", snapshot.note)

    def test_branch_outside_program_halts_with_note(self):
        engine = TomasuloEngine(config())
        engine.load_program([Instruction("BNE", None, "R0", "R1", immediate=400)])
        snapshot = engine.step()
        self.assertTrue(snapshot.halted)
        self.assertIn("outside the program", snapshot.note)


if __name__ == "__main__":
    unittest.main()
