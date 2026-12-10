"""Every program in programs/ gives the results listed in programs/README.md.

Settings: the GUI's start-up settings (``demo_config``), plus the initial
registers given in each program's header comment.
"""

import unittest
from dataclasses import replace

from src.engine import create_engine
from src.gui.mock_engine import demo_config
from src.parser import parse_program_file

# name: (initial FP registers, registers to check, {architecture: (cycles, mispredicts)})
EXPECTED = {
    "raw_hazard": ({"F2": 2.0, "F3": 3.0, "F5": 5.0, "F7": 7.0, "F9": 9.0},
                   {"F1": 5.0, "F4": 0.0, "F6": 35.0, "F8": 14.0},
                   {"tomasulo": (9, 0), "pipeline": (11, 0)}),
    "war_hazard": ({"F2": 2.0, "F3": 3.0, "F5": 5.0, "F6": 6.0, "F7": 7.0},
                   {"F1": 6.0, "F4": 11.0, "F5": -1.0},
                   {"tomasulo": (9, 0), "pipeline": (11, 0)}),
    "waw_hazard": ({"F2": 2.0, "F3": 3.0, "F4": 4.0, "F5": 5.0, "F7": 7.0},
                   {"F1": 9.0, "F6": 16.0},
                   {"tomasulo": (8, 0), "pipeline": (10, 0)}),
    "fp_units": ({"F2": 6.0, "F3": 2.0},
                 {"F1": 8.0, "F4": 4.0, "F5": 12.0, "F6": 3.0},
                 {"tomasulo": (9, 0), "pipeline": (11, 0)}),
    "memory_clash": ({"F2": 5.0, "F8": 9.0},
                     {"R1": 16, "F4": 5.0, "F10": 9.0},
                     {"tomasulo": (27, 0), "pipeline": (30, 0)}),
    "clash_lecture": ({"F1": 11.0, "F3": 33.0}, {"F2": 11.0, "R5": 7, "R6": 7},
                      {"tomasulo": (36, 0), "pipeline": (45, 0)}),
    "branch_mispredict": ({}, {"R1": 5, "R2": 5, "R3": 1, "R4": 2},
                          {"tomasulo": (8, 1), "pipeline": (11, 1)}),
    "int_loop": ({}, {"R1": 0, "R2": 30, "R5": 30},
                 {"tomasulo": (29, 1), "pipeline": (31, 1)}),
    "spec_loop": ({"F4": 2.0, "F6": 1.0}, {"R1": 32, "R2": 32},
                  {"tomasulo": (69, 1), "pipeline": (90, 1)}),
}


class ExampleProgramTests(unittest.TestCase):
    def test_programs_give_the_documented_results(self):
        for name, (initial, registers, runs) in EXPECTED.items():
            for architecture, (cycles, mispredicts) in runs.items():
                with self.subTest(program=name, architecture=architecture):
                    config = replace(demo_config(), architecture=architecture,
                                     fp_initial_values=initial)
                    engine = create_engine(config)
                    engine.load_program(parse_program_file(f"programs/{name}.asm").instructions)
                    snapshot = engine.run()
                    self.assertEqual(snapshot.note, "")
                    self.assertEqual(snapshot.cycle, cycles)
                    self.assertEqual(snapshot.stats["mispredicts"], mispredicts)
                    values = {**engine.fp_registers.values, **engine.int_registers.values}
                    for register, value in registers.items():
                        self.assertEqual(values[register], value, register)


if __name__ == "__main__":
    unittest.main()
