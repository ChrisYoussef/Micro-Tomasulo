import unittest

from src.execute.alu import ExecutionUnit
from src.issue.issue_stage import Instruction, IssueStage, RegisterFile


def make_issue_stage(*, fp_values=None, int_values=None, counts=None):
    fp = RegisterFile.create([f"F{i}" for i in range(32)], fp_values)
    integer = RegisterFile.create([f"R{i}" for i in range(32)], int_values)
    return IssueStage(fp, integer, counts)


class IssueExecuteTests(unittest.TestCase):
    def test_register_initialization_and_reading(self):
        registers = RegisterFile.create(["F1", "F2"], {"f1": 4.5, "F2": 8})
        self.assertEqual(registers.read("F1"), (4.5, None))
        self.assertEqual(registers.read("f2"), (8, None))
        self.assertEqual(registers.status, {"F1": None, "F2": None})
        with self.assertRaisesRegex(KeyError, "Unknown register"):
            registers.read("F99")

    def test_r0_is_constant_zero_and_never_renames_or_accepts_writes(self):
        integer_registers = RegisterFile.create(["R0", "R1"], {"r0": 27})
        self.assertEqual(integer_registers.values["R0"], 0)
        self.assertEqual(integer_registers.read("R0"), (0, None))

        integer_registers.rename("R0", "INT1")
        self.assertIsNone(integer_registers.status["R0"])
        self.assertFalse(integer_registers.write_if_current("R0", "INT1", 28))
        self.assertEqual(integer_registers.read("R0"), (0, None))

        issue = IssueStage(
            RegisterFile.create([f"F{i}" for i in range(32)]), integer_registers,
            {"int": 2},
        )
        issue.issue(Instruction("ADDI", "R0", "R0", immediate=5))
        consumer = issue.issue(Instruction("ADDI", "R1", "R0", immediate=1))
        self.assertIsNotNone(consumer)
        self.assertEqual(consumer.value1, 0)
        self.assertIsNone(consumer.tag1)

    def test_register_file_rename_and_guarded_update(self):
        registers = RegisterFile.create(["F1"], {"F1": 2.5})
        registers.rename("F1", "ADD1")
        self.assertEqual(registers.read("F1"), (None, "ADD1"))
        self.assertFalse(registers.write_if_current("F1", "OLD", 9.0))
        self.assertEqual(registers.values["F1"], 2.5)
        self.assertEqual(registers.status["F1"], "ADD1")
        self.assertTrue(registers.write_if_current("F1", "ADD1", 7.0))
        self.assertEqual(registers.values["F1"], 7.0)
        self.assertIsNone(registers.status["F1"])

    def test_issue_records_raw_dependency_and_broadcast_wakes_it(self):
        issue = make_issue_stage(fp_values={"F2": 3.0, "F3": 4.0, "F5": 1.0})
        producer = issue.issue(Instruction("ADD.D", "F1", "F2", "F3"))
        consumer = issue.issue(Instruction("SUB.D", "F4", "F1", "F5"))
        self.assertIsNotNone(producer)
        self.assertIsNotNone(consumer)
        self.assertEqual(consumer.tag1, producer.name)
        self.assertIsNone(consumer.value1)

        producer.finished = True
        issue.receive_broadcast(producer.name, 7.0)
        self.assertIsNone(consumer.tag1)
        self.assertEqual(consumer.value1, 7.0)
        self.assertFalse(producer.busy)

    def test_broadcast_captures_value_in_both_matching_source_operands(self):
        issue = make_issue_stage(fp_values={"F2": 3.0, "F3": 4.0})
        producer = issue.issue(Instruction("ADD.D", "F1", "F2", "F3"))
        consumer = issue.issue(Instruction("ADD.D", "F4", "F1", "F1"))
        self.assertIsNotNone(producer)
        self.assertIsNotNone(consumer)
        self.assertEqual((consumer.tag1, consumer.tag2), (producer.name, producer.name))

        producer.finished = True
        issue.receive_broadcast(producer.name, 7.0)
        self.assertEqual((consumer.value1, consumer.value2), (7.0, 7.0))
        self.assertEqual((consumer.tag1, consumer.tag2), (None, None))

    def test_issue_stalls_when_matching_station_pool_is_full(self):
        issue = make_issue_stage(counts={"add": 1, "mul": 1, "int": 1})
        first = issue.issue(Instruction("ADD.D", "F1", "F2", "F3"))
        self.assertIsNotNone(first)
        self.assertIsNone(issue.issue(Instruction("SUB.D", "F4", "F5", "F6")))
        self.assertIsNotNone(issue.issue(Instruction("MUL.D", "F7", "F8", "F9")))

    def test_war_hazard_preserves_older_instruction_source_value(self):
        issue = make_issue_stage(
            fp_values={"F1": 10.0, "F2": 2.0, "F3": 5.0, "F4": 3.0}
        )
        older_reader = issue.issue(Instruction("ADD.D", "F6", "F1", "F2"))
        younger_writer = issue.issue(Instruction("ADD.D", "F1", "F3", "F4"))
        self.assertIsNotNone(older_reader)
        self.assertIsNotNone(younger_writer)

        self.assertEqual(older_reader.value1, 10.0)
        self.assertIsNone(older_reader.tag1)
        self.assertEqual(issue.fp_registers.status["F1"], younger_writer.name)

    def test_waw_hazard_only_allows_latest_producer_to_update_register(self):
        issue = make_issue_stage(
            fp_values={"F2": 1.0, "F3": 2.0, "F4": 10.0, "F5": 3.0},
            counts={"add": 2, "mul": 0, "int": 0},
        )
        older_writer = issue.issue(Instruction("ADD.D", "F1", "F2", "F3"))
        younger_writer = issue.issue(Instruction("SUB.D", "F1", "F4", "F5"))
        self.assertIsNotNone(older_writer)
        self.assertIsNotNone(younger_writer)
        self.assertEqual(issue.fp_registers.status["F1"], younger_writer.name)
        execution = ExecutionUnit({"add": 1})

        results = execution.step(issue.stations)
        result_by_tag = {result.tag: result for result in results}
        old_result = result_by_tag[older_writer.name]
        self.assertFalse(
            issue.fp_registers.write_if_current(
                old_result.destination, old_result.tag, old_result.value
            )
        )
        issue.receive_broadcast(old_result.tag, old_result.value)

        pending = execution.step(issue.stations)
        self.assertEqual([item.tag for item in pending], [younger_writer.name])
        new_result = pending[0]
        self.assertTrue(
            issue.fp_registers.write_if_current(
                new_result.destination, new_result.tag, new_result.value
            )
        )
        issue.receive_broadcast(new_result.tag, new_result.value)
        self.assertEqual(issue.fp_registers.values["F1"], 7.0)
        self.assertIsNone(issue.fp_registers.status["F1"])

    def test_alu_arithmetic(self):
        cases = [
            ("ADD.D", 5, 2, 7),
            ("SUB.D", 5, 2, 3),
            ("MUL.D", 5, 2, 10),
            ("DIV.D", 6, 2, 3),
            ("ADDI", 5, 2, 7),
            ("SUBI", 5, 2, 3),
        ]
        for opcode, left, right, expected in cases:
            with self.subTest(opcode=opcode):
                if opcode in {"ADDI", "SUBI"}:
                    instruction = Instruction(opcode, "R1", "R2", immediate=right)
                    issue = make_issue_stage(int_values={"R2": left})
                else:
                    instruction = Instruction(opcode, "F1", "F2", "F3")
                    issue = make_issue_stage(fp_values={"F2": left, "F3": right})
                station = issue.issue(instruction)
                self.assertIsNotNone(station)
                result = ExecutionUnit({"add": 1, "mul": 1, "int": 1}).step([station])
                self.assertEqual(len(result), 1)
                self.assertEqual(result[0].value, expected)
                self.assertEqual(result[0].tag, station.name)
                self.assertTrue(station.finished)

    def test_execution_latency_counts_cycles_after_operands_are_ready(self):
        issue = make_issue_stage(fp_values={"F2": 3.0, "F3": 4.0})
        station = issue.issue(Instruction("ADD.D", "F1", "F2", "F3"))
        self.assertIsNotNone(station)
        execution = ExecutionUnit({"add": 3})
        self.assertEqual(execution.step([station]), [])
        self.assertEqual(station.remaining, 2)
        self.assertEqual(execution.step([station]), [])
        self.assertEqual(station.remaining, 1)
        result = execution.step([station])
        self.assertEqual([item.value for item in result], [7.0])

    def test_latency_one_completes_on_first_execution_step(self):
        issue = make_issue_stage(fp_values={"F2": 2.0, "F3": 6.0})
        station = issue.issue(Instruction("MUL.D", "F1", "F2", "F3"))
        self.assertIsNotNone(station)

        results = ExecutionUnit({"mul": 1}).step([station])

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].value, 12.0)
        self.assertTrue(station.finished)

    def test_division_by_zero_raises_and_does_not_complete_station(self):
        issue = make_issue_stage(fp_values={"F2": 6.0, "F3": 0.0})
        station = issue.issue(Instruction("DIV.D", "F1", "F2", "F3"))
        self.assertIsNotNone(station)
        execution = ExecutionUnit({"mul": 4})

        with self.assertRaisesRegex(ZeroDivisionError, "DIV.D cannot divide by zero"):
            execution.step([station])

        self.assertTrue(station.busy)
        self.assertFalse(station.finished)
        self.assertFalse(station.executing)
        self.assertIsNone(station.remaining)

    def test_simultaneous_completions_remain_until_each_broadcast(self):
        issue = make_issue_stage(
            fp_values={"F2": 1.0, "F3": 2.0, "F4": 10.0, "F5": 3.0},
            counts={"add": 2, "mul": 0, "int": 0},
        )
        first = issue.issue(Instruction("ADD.D", "F1", "F2", "F3"))
        second = issue.issue(Instruction("SUB.D", "F6", "F4", "F5"))
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        execution = ExecutionUnit({"add": 1})

        simultaneous = execution.step(issue.stations)
        self.assertEqual({item.tag for item in simultaneous}, {first.name, second.name})
        self.assertEqual({item.value for item in simultaneous}, {3.0, 7.0})
        pending = execution.step(issue.stations)
        self.assertEqual({item.tag for item in pending}, {first.name, second.name})

        issue.receive_broadcast(first.name, 3.0)
        next_pending = execution.step(issue.stations)
        self.assertEqual([item.tag for item in next_pending], [second.name])
        issue.receive_broadcast(second.name, 7.0)
        self.assertEqual(execution.step(issue.stations), [])

    def test_invalid_station_counts_and_nonpositive_latency_are_rejected(self):
        fp = RegisterFile.create(["F1"])
        integer = RegisterFile.create(["R1"])
        with self.assertRaisesRegex(ValueError, "Unsupported reservation station unit"):
            IssueStage(fp, integer, {"unknown": 1})
        with self.assertRaisesRegex(ValueError, "non-negative integer"):
            IssueStage(fp, integer, {"add": -1})
        with self.assertRaisesRegex(ValueError, "positive integer"):
            ExecutionUnit({"add": 0})

    def test_empty_station_counts_remain_empty_and_none_uses_defaults(self):
        fp = RegisterFile.create(["F1", "F2", "F3"])
        integer = RegisterFile.create(["R1", "R2"])
        self.assertEqual(IssueStage(fp, integer, {}).stations, [])
        self.assertEqual(len(IssueStage(fp, integer).stations), 7)

    def test_station_counts_reject_non_integer_values(self):
        fp = RegisterFile.create(["F1"])
        integer = RegisterFile.create(["R1"])
        for count in (True, 1.5, "2", -1):
            with self.subTest(count=count):
                with self.assertRaisesRegex(ValueError, "non-negative integer"):
                    IssueStage(fp, integer, {"add": count})
        with self.assertRaisesRegex(ValueError, "Unsupported reservation station unit"):
            IssueStage(fp, integer, {"branch": 1})

    def test_instruction_validation_happens_before_station_or_status_mutation(self):
        invalid_instructions = [
            Instruction(None, "F1", "F2", "F3"),
            Instruction("", "F1", "F2", "F3"),
            Instruction("BOGUS", "F1", "F2", "F3"),
            Instruction("ADD.D", None, "F2", "F3"),
            Instruction("ADD.D", "R1", "F2", "F3"),
            Instruction("ADD.D", "F1", None, "F3"),
            Instruction("ADD.D", "F1", "F2", None),
            Instruction("ADD.D", "F99", "F2", "F3"),
            Instruction("ADD.D", "F1", "F99", "F3"),
            Instruction("ADD.D", "F1", "F2", "R1"),
            Instruction("ADD.D", "F1", "F2", "F3", immediate=4),
            Instruction("ADDI", "R1", "R2", immediate=None),
            Instruction("ADDI", "R1", "R2", immediate=1.5),
            Instruction("ADDI", "R1", "R2", immediate=True),
            Instruction("ADDI", "R1", "R2", "R3", immediate=1),
            Instruction("ADDI", "F1", "R2", immediate=1),
            Instruction("ADD.D", "F1", "F2", "F3", pc=True),
            Instruction("ADD.D", "F1", "F2", "F3", pc=1.5),
            Instruction("ADD.D", "F1", "F2", "F3", pc=-1),
        ]
        for instruction in invalid_instructions:
            with self.subTest(instruction=instruction):
                issue = make_issue_stage()
                with self.assertRaises(ValueError):
                    issue.issue(instruction)
                self.assertFalse(any(station.busy for station in issue.stations))
                self.assertTrue(all(tag is None for tag in issue.fp_registers.status.values()))
                self.assertTrue(all(tag is None for tag in issue.int_registers.status.values()))

    def test_issue_rejects_non_instruction_objects(self):
        issue = make_issue_stage()
        with self.assertRaisesRegex(TypeError, "instruction must be an Instruction"):
            issue.issue(object())
        self.assertFalse(any(station.busy for station in issue.stations))

    def test_invalid_broadcast_tags_are_rejected_without_waking_dependents(self):
        issue = make_issue_stage(fp_values={"F2": 3.0, "F3": 4.0})
        producer = issue.issue(Instruction("ADD.D", "F1", "F2", "F3"))
        consumer = issue.issue(Instruction("ADD.D", "F4", "F1", "F3"))
        self.assertIsNotNone(producer)
        self.assertIsNotNone(consumer)
        waiting_tag = consumer.tag1

        for invalid_tag in ("UNKNOWN", "", 4):
            with self.subTest(tag=invalid_tag):
                with self.assertRaises(ValueError):
                    issue.receive_broadcast(invalid_tag, 99.0)
                self.assertEqual(consumer.tag1, waiting_tag)
                self.assertIsNone(consumer.value1)
        with self.assertRaisesRegex(ValueError, "before producing a result"):
            issue.receive_broadcast(producer.name, 7.0)
        self.assertEqual(consumer.tag1, waiting_tag)
        self.assertTrue(producer.busy)

    def test_execution_latencies_reject_invalid_types_and_values(self):
        for latency in (True, 1.5, "2", 0, -1, None):
            with self.subTest(latency=latency):
                with self.assertRaisesRegex(ValueError, "positive integer"):
                    ExecutionUnit({"add": latency})
        with self.assertRaisesRegex(ValueError, "Unsupported execution unit"):
            ExecutionUnit({"branch": 1})
        with self.assertRaisesRegex(TypeError, "must be a dictionary"):
            ExecutionUnit(None)


if __name__ == "__main__":
    unittest.main()
