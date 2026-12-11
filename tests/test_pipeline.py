"""Regular pipeline: timing checked against Tutorial 2 (Practice assignment 2)."""

import unittest
from pathlib import Path

from src.engine import Config, create_engine
from src.memory.memory import DataType
from src.parser import parse_program
from src.pipeline import RegularPipeline

# Tutorial 2, Exercise 1 with our opcodes: DSUB R4,R3,R2 -> SUBI R4,R2,#8 and
# BNEZ R4 -> BNE R4,R0 (same dependencies). R2: 0 -> 4 -> 8, so two iterations.
EXERCISE_1 = """
LOOP: LD R1, 0(R2)
ADDI R1, R1, #1
SD R1, 0(R2)
ADDI R2, R2, #4
SUBI R4, R2, #8
BNE R4, R0, LOOP
"""

# Tutorial 2, Exercise 2: "..." are independent integer instructions.
EXERCISE_2 = """
MUL.D F0, F4, F6
ADDI R5, R5, #1
ADDI R6, R6, #1
ADD.D F2, F4, F6
ADDI R7, R7, #1
ADDI R8, R8, #1
L.D F2, 0(R2)
"""


def run(source, **overrides):
    values = {"architecture": "pipeline", "cache_miss_penalty": 0}
    values.update(overrides)
    pipeline = RegularPipeline(Config(**values))
    pipeline.load_program(parse_program(source).instructions)
    return pipeline, pipeline.run()


def row(snapshot, index):
    cells = snapshot.pipeline[index]["cells"]
    return " ".join(cells.get(cycle, ".") for cycle in range(1, snapshot.cycle + 1)).rstrip(" .")


class TutorialTwoTests(unittest.TestCase):
    def test_exercise_1d_forwarding_predict_taken_resolve_in_decode(self):
        # Same table as the Tutorial 2 solution, part D (bits 11 = predict taken).
        _, snapshot = run(EXERCISE_1, memory_fill="integer")
        expected = [
            "IF ID EX MEM WB",
            ". IF ID s EX MEM WB",
            ". . IF s ID EX MEM WB",
            ". . . . IF ID EX MEM WB",
            ". . . . . IF ID EX MEM WB",
            ". . . . . . IF s ID EX MEM WB",
            ". . . . . . . . IF ID EX MEM WB",  # next iteration's LD, fetched in cycle 9
        ]
        for index, cells in enumerate(expected):
            self.assertEqual(row(snapshot, index), cells, snapshot.pipeline[index]["text"])

    def test_exercise_1_loop_exit_is_the_only_mispredict(self):
        pipeline, snapshot = run(EXERCISE_1, memory_fill="integer")
        self.assertEqual(snapshot.note, "")
        self.assertEqual(snapshot.stats["mispredicts"], 1)
        self.assertEqual(pipeline.predictor.bits, "10")
        self.assertEqual(pipeline.int_registers.values["R2"], 8)
        self.assertEqual(pipeline.int_registers.values["R4"], 0)
        # The instruction fetched after the exit branch is flushed.
        self.assertTrue(snapshot.pipeline[-1]["flushed"])
        self.assertEqual(list(snapshot.pipeline[-1]["cells"].values()), ["IF"])

    def test_exercise_2_pipelined_fp_units_and_write_port_conflict(self):
        _, snapshot = run(EXERCISE_2, latencies={"add": 4, "mul": 7, "int": 1, "branch": 1})
        # Cycles 1-10 are exactly the Tutorial 2 solution.
        self.assertEqual(row(snapshot, 0), "IF ID M1 M2 M3 M4 M5 M6 M7 MEM WB")
        self.assertEqual(row(snapshot, 3), ". . . IF ID A1 A2 A3 A4 MEM s WB")
        self.assertEqual(row(snapshot, 6), ". . . . . . IF ID EX MEM s s WB")
        # Cycle 11: three results want the one write port; the oldest goes first.
        writebacks = [r["cells"] for r in snapshot.pipeline]
        cycles = [next(c for c, label in cells.items() if label == "WB") for cells in writebacks]
        self.assertEqual(len(set(cycles)), len(cycles))


class PipelineBehaviourTests(unittest.TestCase):
    def test_cache_miss_costs_hit_latency_plus_penalty(self):
        _, snapshot = run("L.D F0, 0(R0)", cache_hit_latency=2, cache_miss_penalty=5)
        labels = list(snapshot.pipeline[0]["cells"].values())
        memory_cycles = [label for label in labels if label.startswith("MEM")]
        self.assertEqual(memory_cycles, [f"MEM{i}" for i in range(1, 8)])  # 2 + 5 cycles
        self.assertEqual(snapshot.cache["misses"], 1)

    def test_divide_is_pipelined(self):
        _, snapshot = run("DIV.D F0, F2, F4\nDIV.D F6, F2, F4",
                          latencies={"add": 1, "mul": 3, "DIV.D": 5, "int": 1},
                          fp_initial_values={"F2": 8.0, "F4": 2.0})
        self.assertEqual(row(snapshot, 0), "IF ID DIV1 DIV2 DIV3 DIV4 DIV5 MEM WB")
        self.assertEqual(row(snapshot, 1), ". IF ID DIV1 DIV2 DIV3 DIV4 DIV5 MEM WB")

    def test_waw_keeps_the_younger_result(self):
        pipeline, snapshot = run("MUL.D F2, F4, F6\nADD.D F2, F4, F6",
                                 latencies={"add": 1, "mul": 6, "int": 1},
                                 fp_initial_values={"F4": 3.0, "F6": 2.0})
        self.assertEqual(snapshot.note, "")
        self.assertEqual(pipeline.fp_registers.values["F2"], 5.0)  # ADD.D wrote last

    def test_waiting_store_keeps_the_old_value_war(self):
        # S.D F0 wa2ef wara store ta7t cache miss; el ADD.D F0 elly ba3do 5eles
        # w katab F0 el gedida abl ma el S.D yo2af fel MEM. El S.D lazem yekteb
        # el F0 el 2adima (5.0), mesh el gedida (5.0 + 1.0).
        source = """
S.D F4, 16(R0)
S.D F0, 8(R0)
ADD.D F0, F0, F1
"""
        values = {"architecture": "pipeline", "cache_miss_penalty": 5,
                  "fp_initial_values": {"F0": 5.0, "F1": 1.0}}
        pipeline = RegularPipeline(Config(**values))
        pipeline.load_program(parse_program(source).instructions)
        pipeline.run()
        self.assertEqual(pipeline.memory.read_value(8, DataType.DOUBLE_FLOAT), 5.0)
        self.assertEqual(pipeline.fp_registers.values["F0"], 6.0)

    def test_spec_example_runs(self):
        source = Path("programs/spec_loop.asm").read_text(encoding="utf-8")
        pipeline, snapshot = run(source, cache_miss_penalty=10,
                                 fp_initial_values={"F4": 2.0, "F6": 1.0})
        self.assertTrue(snapshot.halted)
        self.assertEqual(snapshot.note, "")
        self.assertEqual(pipeline.int_registers.values["R1"], 32)
        self.assertEqual(snapshot.stats["mispredicts"], 1)
        self.assertEqual((snapshot.cache["hits"], snapshot.cache["misses"]), (6, 2))

    def test_create_engine_picks_one_architecture(self):
        self.assertIsInstance(create_engine(Config(architecture="pipeline")), RegularPipeline)
        self.assertNotIsInstance(create_engine(Config()), RegularPipeline)


class MemoryFillTests(unittest.TestCase):
    def test_memory_values_are_1_to_10(self):
        from src.memory.memory import DataType, Memory

        doubles = Memory(256, seed=1)
        integers = Memory(256, seed=1, fill="integer")
        for address in range(0, 256, 8):
            self.assertIn(doubles.read_value(address, DataType.DOUBLE_FLOAT), range(1, 11))
            self.assertIn(integers.read_value(address, DataType.DOUBLE_INT), range(1, 11))
            self.assertIn(integers.read_value(address, DataType.WORD), range(1, 11))


if __name__ == "__main__":
    unittest.main()
