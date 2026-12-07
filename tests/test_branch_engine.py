import unittest

from src.engine import Config, TomasuloEngine
from src.issue.issue_stage import Instruction


def config(**overrides):
    values = {
        "latencies": {"add": 1, "mul": 1, "int": 1, "branch": 1},
        "stations": {"add": 2, "mul": 1, "int": 3},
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

    def assert_loop_result(self, engine):
        values = engine.int_registers.values
        self.assertEqual((values["R1"], values["R3"], values["R4"]), (3, 15, 9))
        self.assertTrue(all(tag is None for tag in engine.int_registers.status.values()))

    def test_loop_mispredicts_only_on_exit(self):
        engine, snapshot = self.run_loop()
        self.assert_loop_result(engine)
        # Bits start at 11: iterations 1 and 2 are predicted taken correctly,
        # the exit (not taken) is the only mispredict and leaves the bits at 10.
        self.assertEqual(snapshot.stats["mispredicts"], 1)
        self.assertEqual(engine.predictor.bits, "10")

    def test_loop_gives_same_result_in_order(self):
        engine, _ = self.run_loop(in_order=True)
        self.assert_loop_result(engine)

    def test_loop_with_slow_branch_and_one_integer_station(self):
        engine, _ = self.run_loop(
            latencies={"add": 1, "mul": 1, "int": 3, "branch": 4},
            stations={"add": 1, "mul": 1, "int": 1},
        )
        self.assert_loop_result(engine)

    def test_branch_occupies_an_integer_station(self):
        engine = TomasuloEngine(config(latencies={"add": 1, "mul": 1, "int": 1, "branch": 3}))
        engine.load_program(COUNTING_LOOP)
        seen = set()
        while not engine.halted:
            engine.step()
            seen |= {
                (station.name, station.unit)
                for station in engine.issue_stage.stations
                if station.busy and station.instruction.opcode == "BNE"
            }
        self.assertTrue(seen)
        self.assertTrue(all(name.startswith("INT") and unit == "int" for name, unit in seen))

    def test_older_result_survives_flush_of_wrong_path_rename(self):
        # BNE R0, R0 is never taken but the bits (11) predict taken, so fetch
        # goes back to pc 0 and re-issues SUB.D / ADD.D F1 on the wrong path.
        engine = TomasuloEngine(config(
            latencies={"add": 5, "mul": 1, "int": 1, "branch": 6},
            stations={"add": 3, "mul": 1, "int": 2},
            fp_initial_values={"F2": 2.0, "F3": 3.0, "F4": 10.0, "F5": 1.0},
        ))
        engine.load_program([
            Instruction("SUB.D", "F1", "F4", "F5"),
            Instruction("ADD.D", "F1", "F2", "F3"),  # finishes while BNE is pending
            Instruction("BNE", None, "R0", "R0", immediate=0),
        ])
        saw_wrong_path_rename = False
        while not engine.halted:
            engine.step()
            for station in engine.issue_stage.stations:
                sequence = engine._issue_order.get(station.name)
                if station.busy and sequence is not None and engine.recovery.is_speculative(sequence):
                    self.assertFalse(station.executing, "wrong-path work must not execute")
                    saw_wrong_path_rename |= engine.fp_registers.status["F1"] == station.name
        self.assertTrue(saw_wrong_path_rename)
        self.assertEqual(engine.note, "")
        self.assertEqual(engine.fp_registers.values["F1"], 5.0)
        self.assertIsNone(engine.fp_registers.status["F1"])
        self.assertEqual(engine.stats.mispredicts, 1)

    def test_correct_prediction_does_not_flush(self):
        engine = TomasuloEngine(config())
        engine.load_program([
            Instruction("BEQ", None, "R0", "R0", immediate=8),  # always taken
            Instruction("ADDI", "R1", "R0", immediate=4),  # skipped
            Instruction("ADDI", "R2", "R0", immediate=7),
        ])
        snapshot = engine.run()
        self.assertEqual(snapshot.stats["mispredicts"], 0)
        self.assertEqual(engine.int_registers.values["R1"], 0)
        self.assertEqual(engine.int_registers.values["R2"], 7)
        self.assertEqual(engine.predictor.bits, "11")

    def test_snapshot_shows_prediction_bits(self):
        engine = TomasuloEngine(config())
        engine.load_program(COUNTING_LOOP)
        snapshot = engine.snapshot()
        self.assertEqual(snapshot.predictor[0]["bits"], "11")
        self.assertIn("BNE R1, R2, @8", [item["text"] for item in snapshot.queue])

    def test_missing_integer_stations_or_branch_latency_halts_with_note(self):
        cases = [
            config(stations={"add": 1}),
            config(latencies={"add": 1, "int": 1}),
        ]
        for case in cases:
            with self.subTest(config=case):
                engine = TomasuloEngine(case)
                engine.load_program([Instruction("BNE", None, "R0", "R1", immediate=0)])
                snapshot = engine.step()
                self.assertTrue(snapshot.halted)
                self.assertIn("integer stations and a branch latency", snapshot.note)

    def test_branch_outside_program_halts_with_note(self):
        engine = TomasuloEngine(config())
        engine.load_program([Instruction("BNE", None, "R0", "R1", immediate=400)])
        snapshot = engine.step()
        self.assertTrue(snapshot.halted)
        self.assertIn("outside the program", snapshot.note)


if __name__ == "__main__":
    unittest.main()
