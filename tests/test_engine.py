import unittest

from src.engine import STAGE_ORDER, Config, Stage, StatsCollector, TomasuloEngine
from src.issue.issue_stage import Instruction
from src.memory.memory import DataType


class ConfigTests(unittest.TestCase):
    def test_defaults_are_valid_and_cache_geometry_is_derived(self):
        config = Config()
        self.assertEqual(config.cache_blocks, config.cache_size // config.block_size)
        self.assertEqual(config.execution_latencies(), {"add": 2, "mul": 4, "int": 1})
        self.assertEqual(config.station_counts(), {"add": 3, "mul": 2, "int": 2})

    def test_cache_size_must_divide_into_whole_blocks(self):
        with self.assertRaisesRegex(ValueError, "multiple of the block size"):
            Config(cache_size=100, block_size=16)

    def test_invalid_latencies_and_station_sizes_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown execution unit"):
            Config(latencies={"bogus": 1})
        with self.assertRaisesRegex(ValueError, "integer >= 1"):
            Config(latencies={"add": 0})
        with self.assertRaisesRegex(ValueError, "Unknown station pool"):
            Config(stations={"bogus": 1})
        with self.assertRaisesRegex(ValueError, "integer >= 0"):
            Config(stations={"add": -1})

    def test_initial_register_values_are_range_and_type_checked(self):
        Config(fp_initial_values={"F31": 1.5}, int_initial_values={"R31": 7})
        with self.assertRaisesRegex(ValueError, "outside the 32-register file"):
            Config(fp_initial_values={"F32": 1.5})
        with self.assertRaisesRegex(ValueError, "must be an integer"):
            Config(int_initial_values={"R1": 1.5})
        with self.assertRaisesRegex(ValueError, "Invalid register name"):
            Config(int_initial_values={"F1": 1})


class StatsTests(unittest.TestCase):
    def test_record_lifecycle_and_ipc(self):
        stats = StatsCollector()
        stats.tick()
        stats.record_issue(pc=0, text="ADD.D F1, F2, F3")
        stats.record_exec_start(pc=0)
        stats.tick()
        stats.record_exec_end(pc=0)
        stats.record_writeback(pc=0)
        stats.record_mispredict()

        record = stats.records[0]
        self.assertEqual((record.issue, record.exec_start, record.exec_end, record.writeback),
                         (1, 1, 2, 2))
        self.assertEqual(stats.completed, 1)
        self.assertEqual(stats.ipc, 0.5)
        self.assertEqual(stats.to_dict()["mispredicts"], 1)

    def test_exec_start_is_not_moved_by_later_calls(self):
        stats = StatsCollector()
        stats.record_issue(pc=4, cycle=1)
        stats.record_exec_start(pc=4, cycle=3)
        stats.record_exec_start(pc=4, cycle=9)
        self.assertEqual(stats.records[4].exec_start, 3)


class StageOrderTests(unittest.TestCase):
    def test_stage_order_is_fixed(self):
        self.assertEqual(
            STAGE_ORDER,
            (Stage.WRITEBACK, Stage.EXECUTE, Stage.MEMORY, Stage.BRANCH,
             Stage.ISSUE, Stage.FETCH, Stage.STATS),
        )


def fast_config(**overrides):
    defaults = {
        "latencies": {"add": 1, "mul": 1, "int": 1},
        "stations": {"add": 2, "mul": 1, "int": 2},
    }
    defaults.update(overrides)
    return Config(**defaults)


class EngineTests(unittest.TestCase):
    def test_two_integer_adds_run_to_completion(self):
        engine = TomasuloEngine(fast_config())
        engine.load_program([
            Instruction("ADDI", "R1", "R0", immediate=5),
            Instruction("ADDI", "R2", "R1", immediate=3),
        ])
        snapshot = engine.run()

        self.assertTrue(snapshot.halted)
        self.assertEqual(snapshot.note, "")
        self.assertEqual(engine.int_registers.values["R1"], 5)
        self.assertEqual(engine.int_registers.values["R2"], 8)
        self.assertEqual(snapshot.stats["completed"], 2)
        self.assertGreater(snapshot.cycle, 2)

    def test_waw_keeps_only_the_youngest_producer_value(self):
        engine = TomasuloEngine(fast_config(
            fp_initial_values={"F2": 2.0, "F3": 3.0},
        ))
        engine.load_program([
            Instruction("ADD.D", "F1", "F0", "F0"),
            Instruction("ADD.D", "F1", "F2", "F3"),
        ])
        snapshot = engine.run()

        self.assertEqual(engine.fp_registers.values["F1"], 5.0)
        writebacks = [item["writeback"] for item in snapshot.stats["instructions"]]
        self.assertEqual(writebacks, sorted(set(writebacks)))

    def test_in_order_mode_never_has_two_stations_busy(self):
        engine = TomasuloEngine(fast_config(
            in_order=True, latencies={"add": 4, "mul": 1, "int": 1},
        ))
        engine.load_program([
            Instruction("ADD.D", "F1", "F0", "F0"),
            Instruction("ADD.D", "F2", "F0", "F0"),
        ])
        while not engine.halted:
            busy = sum(1 for station in engine.issue_stage.stations if station.busy)
            self.assertLessEqual(busy, 1)
            engine.step()

    def test_unsupported_opcode_halts_with_a_note(self):
        engine = TomasuloEngine(fast_config())
        engine.load_program([Instruction("JAL")])
        snapshot = engine.step()

        self.assertTrue(snapshot.halted)
        self.assertIn("JAL", snapshot.note)
        self.assertIn("not supported", snapshot.note)

    def test_step_on_a_halted_engine_does_not_advance(self):
        engine = TomasuloEngine(fast_config())
        snapshot = engine.step()
        self.assertEqual(snapshot.cycle, 0)
        self.assertTrue(snapshot.halted)

    def test_reset_restores_initial_register_values(self):
        engine = TomasuloEngine(fast_config())
        engine.load_program([Instruction("ADDI", "R1", "R0", immediate=5)])
        engine.run()
        engine.reset()

        snapshot = engine.snapshot()
        self.assertEqual(snapshot.cycle, 0)
        self.assertEqual(engine.int_registers.values["R1"], 0)
        self.assertEqual(len(snapshot.queue), 1)

    def test_loading_raw_text_is_rejected(self):
        engine = TomasuloEngine(fast_config())
        with self.assertRaisesRegex(TypeError, "parsing"):
            engine.load_program("ADDI R1, R0, #5")

    def test_store_then_load_round_trips_through_the_cache(self):
        engine = TomasuloEngine(fast_config(
            stations={"add": 1, "mul": 1, "int": 1, "load": 1, "store": 1},
            memory_size=64, cache_size=16, block_size=8,
            cache_hit_latency=1, cache_miss_penalty=1,
        ))
        engine.load_program([
            Instruction("ADDI", "R1", "R0", immediate=16),
            Instruction("S.D", "F0", "R1", immediate=0),
            Instruction("L.D", "F1", "R1", immediate=0),
        ])
        snapshot = engine.run()

        self.assertTrue(snapshot.halted)
        self.assertEqual(snapshot.note, "")
        self.assertEqual(engine.fp_registers.values["F1"], 0.0)
        self.assertEqual(engine.memory.read_value(16, DataType.DOUBLE_FLOAT), 0.0)

    def test_snapshot_exposes_buffers_cache_and_memory(self):
        engine = TomasuloEngine(fast_config(
            stations={"add": 1, "mul": 1, "int": 1, "load": 2, "store": 2},
            memory_size=64, cache_size=16, block_size=8,
        ))
        engine.load_program([Instruction("L.D", "F1", "R0", immediate=0)])
        snapshot = engine.step()
        snapshot = engine.step()

        self.assertEqual([entry["tag"] for entry in snapshot.load_buffer], ["Load1", "Load2"])
        self.assertTrue(snapshot.load_buffer[0]["busy"])
        self.assertIn("lines", snapshot.cache)
        self.assertEqual(len(snapshot.memory), 64)

    def test_memory_op_without_buffers_halts_with_a_note(self):
        engine = TomasuloEngine(fast_config(
            stations={"add": 1, "mul": 1, "int": 1, "load": 0, "store": 0},
        ))
        engine.load_program([Instruction("L.D", "F1", "R0", immediate=0)])
        snapshot = engine.step()

        self.assertTrue(snapshot.halted)
        self.assertIn("load buffers", snapshot.note)



class CdbAndTimingTests(unittest.TestCase):
    """Youssef's part: CDB arbitration, the one-cycle CDB timing rule, per-iteration stats."""

    def make(self, **overrides):
        values = {
            "latencies": {"add": 2, "mul": 10, "int": 1, "branch": 1},
            "stations": {"add": 3, "mul": 2, "int": 2, "load": 3, "store": 3},
            # miss = hit (1) + penalty (1) = 2 cycles, zay "LD needs 2 cycles" fel lecture
            "cache_hit_latency": 1,
            "cache_miss_penalty": 1,
        }
        values.update(overrides)
        return TomasuloEngine(Config(**values))

    def rows(self, snapshot):
        return [
            (item["issue"], item["exec_start"], item["exec_end"], item["writeback"])
            for item in snapshot.stats["instructions"]
        ]

    def test_full_lecture_example_with_loads_and_div_40(self):
        # Lecture 11/12 Example 1: ADD 2, MUL 10, DIV 40, LD 2 -> DIV yekteb fi cycle 57
        engine = self.make(
            latencies={"add": 2, "mul": 10, "DIV.D": 40, "int": 1},
            int_initial_values={"R2": 0, "R3": 100},
            fp_initial_values={"F4": 2.0},
        )
        engine.load_program([
            Instruction("L.D", "F6", "R2", immediate=32),
            Instruction("L.D", "F2", "R3", immediate=44),
            Instruction("MUL.D", "F0", "F2", "F4"),
            Instruction("SUB.D", "F8", "F2", "F6"),
            Instruction("DIV.D", "F10", "F0", "F6"),
            Instruction("ADD.D", "F6", "F8", "F2"),
        ])
        # el values mesh mohemma hena, bas el DIV mayenfa3sh ye2sem 3ala 0
        for address in (32, 144):
            engine.memory.write_value(address, 3.0, DataType.DOUBLE_FLOAT)
        snapshot = engine.run()
        self.assertEqual(self.rows(snapshot), [
            (1, 2, 3, 4),      # L.D F6
            (2, 3, 4, 5),      # L.D F2
            (3, 6, 15, 16),    # MUL.D: grabs F2 in 5, starts in 6
            (4, 6, 7, 8),      # SUB.D
            (5, 17, 56, 57),   # DIV.D: grabs F0 in 16, starts in 17
            (6, 9, 10, 11),    # ADD.D: grabs F8 in 8, starts in 9
        ])

    def test_load_and_alu_finishing_together_oldest_wins_the_cdb(self):
        engine = self.make(latencies={"add": 1, "mul": 1, "int": 1})
        engine.load_program([
            Instruction("L.D", "F1", "R0", immediate=0),   # exec 2-3 -> 3ayez el CDB fi 4
            Instruction("ADD.D", "F2", "F3", "F4"),        # exec 3   -> 3ayez el CDB fi 4
        ])
        engine.step(), engine.step(), engine.step()
        snapshot = engine.step()  # cycle 4
        self.assertEqual(snapshot.broadcast["tag"], "Load1")
        self.assertEqual(snapshot.broadcast["waiting"], ["ADD1"])
        snapshot = engine.run()
        self.assertEqual([row[3] for row in self.rows(snapshot)], [4, 5])
        self.assertEqual(snapshot.stats["cdb_conflicts"], 1)

    def test_opcode_latency_wins_over_its_unit(self):
        config = Config(latencies={"mul": 10, "DIV.D": 40})
        self.assertEqual(config.latency_of("MUL.D", "mul"), 10)
        self.assertEqual(config.latency_of("DIV.D", "mul"), 40)

    def test_practice_assignment_7_course_solution(self):
        # el solution bta3et el doctor: 22 cycles, CDB conflicts fi 8 w 9
        engine = self.make(
            latencies={"add": 4, "mul": 6, "int": 1},
            fp_initial_values={f"F{i}": float(i) for i in range(1, 12)},
        )
        engine.load_program([
            Instruction("MUL.D", "F3", "F1", "F2"),
            Instruction("ADD.D", "F5", "F3", "F4"),
            Instruction("ADD.D", "F7", "F2", "F6"),
            Instruction("ADD.D", "F10", "F8", "F9"),
            Instruction("MUL.D", "F11", "F7", "F10"),
            Instruction("ADD.D", "F5", "F5", "F11"),
        ])
        snapshot = engine.run()
        self.assertEqual(snapshot.cycle, 22)
        self.assertEqual(self.rows(snapshot), [
            (1, 2, 7, 8),
            (2, 9, 12, 13),    # grabs F3 in 8 -> starts in 9
            (3, 4, 7, 9),      # done in 7, loses the CDB to M1 in 8
            (4, 5, 8, 10),     # loses to A2 in 9
            (5, 11, 16, 17),   # grabs F10 in 10 -> starts in 11
            (10, 18, 21, 22),  # A2 freed in 9 -> reused in 10
        ])
        self.assertEqual(snapshot.stats["cdb_conflicts"], 2)

    def test_write_to_r0_is_ignored(self):
        engine = self.make()
        engine.load_program([
            Instruction("ADDI", "R0", "R0", immediate=5),
            Instruction("ADDI", "R1", "R0", immediate=1),
        ])
        engine.run()
        self.assertEqual(engine.int_registers.values["R0"], 0)

    def test_every_loop_iteration_gets_its_own_row_and_branches_count(self):
        engine = self.make()
        engine.load_program([
            Instruction("ADDI", "R1", "R0", immediate=0),
            Instruction("ADDI", "R2", "R0", immediate=3),
            Instruction("ADDI", "R1", "R1", immediate=1),      # LOOP (pc 8)
            Instruction("BNE", None, "R1", "R2", immediate=8),
        ])
        snapshot = engine.run()
        rows = snapshot.stats["instructions"]
        body = [row for row in rows if row["pc"] == 8 and not row["flushed"]]
        self.assertEqual([row["iteration"] for row in body], [1, 2, 3])
        # 2 + 3 x (ADDI, BNE) = 8 instructions 7a2i2eya; el BNE bte2ra complete
        self.assertEqual(snapshot.stats["completed"], 8)
        self.assertEqual(snapshot.stats["ipc"], 8 / snapshot.cycle)
        self.assertEqual(
            snapshot.stats["flushed"], sum(1 for row in rows if row["flushed"])
        )

    def test_bad_program_stops_with_a_note_instead_of_crashing(self):
        for program in (
            [Instruction("L.D", "F0", "R0", immediate=5000)],   # barra el memory
            [Instruction("DIV.D", "F0", "F1", "F2")],           # 3ala 0
        ):
            engine = self.make()
            engine.load_program(program)
            snapshot = engine.run()
            self.assertTrue(snapshot.halted)
            self.assertTrue(snapshot.note.startswith("Cycle "))

    def test_endless_loop_hits_the_cycle_limit(self):
        engine = self.make()
        engine.load_program([
            Instruction("ADDI", "R1", "R0", immediate=1),
            Instruction("BNE", None, "R1", "R0", immediate=4),
        ])
        snapshot = engine.run()
        self.assertIn("Cycle limit", snapshot.note)


if __name__ == "__main__":
    unittest.main()
