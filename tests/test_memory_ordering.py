import unittest

from src.branch import RecoveryManager
from src.branch.memory_ordering import can_execute, issue_clash, make_memory_gate
from src.engine import Config, TomasuloEngine
from src.issue.issue_stage import RegisterFile
from src.memory.load_store_buffers import (
    OPCODE_TO_DATA_TYPE,
    BufferState,
    LoadBufferEntry,
    StoreBufferEntry,
)
from src.memory.memory import DataType
from src.parser import parse_program


def entry(kind, inst_id, op, address, state=BufferState.WAITING_MEM):
    item = (LoadBufferEntry if kind == "load" else StoreBufferEntry)(f"{kind}{inst_id}")
    item.busy = True
    item.inst_id = inst_id
    item.op = op
    item.data_type = OPCODE_TO_DATA_TYPE[op]
    item.address = address
    item.state = state
    return item


class AddressClashTests(unittest.TestCase):
    def test_load_waits_for_older_store_to_same_address(self):
        store = entry("store", 1, "S.D", 0)
        load = entry("load", 2, "L.D", 0)
        self.assertFalse(can_execute(load, [load], [store]))
        store.clear()  # store finished writing
        self.assertTrue(can_execute(load, [load], [store]))

    def test_load_waits_for_older_store_with_unknown_address(self):
        store = entry("store", 1, "S.D", None, BufferState.WAITING_ADDR)
        load = entry("load", 2, "L.D", 64)
        self.assertFalse(can_execute(load, [load], [store]))

    def test_different_addresses_do_not_clash(self):
        store = entry("store", 1, "S.D", 0)
        load = entry("load", 2, "L.D", 8)
        self.assertTrue(can_execute(load, [load], [store]))

    def test_partial_overlap_is_a_clash(self):
        store = entry("store", 1, "S.D", 0)  # bytes 0..7
        load = entry("load", 2, "LW", 4)  # bytes 4..7
        self.assertFalse(can_execute(load, [load], [store]))
        word = entry("store", 1, "SW", 0)  # bytes 0..3
        self.assertTrue(can_execute(load, [load], [word]))

    def test_younger_store_does_not_block_older_load(self):
        load = entry("load", 1, "L.D", 0)
        store = entry("store", 2, "S.D", 0)
        self.assertTrue(can_execute(load, [load], [store]))

    def test_store_waits_for_older_load_until_it_has_read(self):
        load = entry("load", 1, "L.D", 0, BufferState.EXECUTING)
        store = entry("store", 2, "S.D", 0)
        self.assertFalse(can_execute(store, [load], [store]))
        load.state = BufferState.DONE
        self.assertTrue(can_execute(store, [load], [store]))

    def test_store_waits_for_older_store_to_same_address(self):
        first = entry("store", 1, "SD", 16)
        second = entry("store", 2, "SD", 16)
        self.assertFalse(can_execute(second, [], [first, second]))
        self.assertTrue(can_execute(first, [], [first, second]))

    def test_loads_never_block_each_other(self):
        first = entry("load", 1, "L.D", 0, BufferState.EXECUTING)
        second = entry("load", 2, "L.D", 0)
        self.assertTrue(can_execute(second, [first, second], []))

    def test_lecture_13_slide_26_example_runs_in_program_order(self):
        # LD F0,10(R1) / SD F1,12(R2) / LD F2,14(R3) / SD F3,16(R4)
        # with R1=10, R2=8, R3=6, R4=4: every access is to address 20.
        ld1 = entry("load", 1, "L.D", 10 + 10)
        sd1 = entry("store", 2, "S.D", 12 + 8)
        ld2 = entry("load", 3, "L.D", 14 + 6)
        sd2 = entry("store", 4, "S.D", 16 + 4)
        loads, stores = [ld1, ld2], [sd1, sd2]

        def ready():
            waiting = [e for e in loads + stores if e.busy and e.state != BufferState.DONE]
            return [e.inst_id for e in waiting if can_execute(e, loads, stores)]

        self.assertEqual(ready(), [1])  # SD1 waits for LD1 (WAR), LD2 for SD1 (RAW), SD2 for all
        ld1.state = BufferState.DONE  # LD1 has read memory
        self.assertEqual(ready(), [2])
        sd1.clear()  # SD1 has written memory
        self.assertEqual(ready(), [3])
        ld2.state = BufferState.DONE
        self.assertEqual(ready(), [4])

    def test_gate_blocks_memory_access_behind_unresolved_branch(self):
        names = [f"R{i}" for i in range(2)]
        recovery = RecoveryManager(RegisterFile.create(["F0"]), RegisterFile.create(names))
        gate = make_memory_gate(recovery)
        load = entry("load", 5, "L.D", 0)
        recovery.on_branch_issue(4)
        self.assertFalse(gate(load, [load], []))
        recovery.confirm(4)
        self.assertTrue(gate(load, [load], []))


class IssueClashTests(unittest.TestCase):
    """Check 1 (Lecture 13 slides 32-34): a clashing load/store is not issued."""

    def test_load_is_not_issued_while_a_store_to_the_same_address_is_active(self):
        store = entry("store", 1, "S.D", 20)
        self.assertIs(issue_clash(True, 20, DataType.DOUBLE_FLOAT, [], [store]), store)
        self.assertIsNone(issue_clash(True, 28, DataType.DOUBLE_FLOAT, [], [store]))
        store.clear()
        self.assertIsNone(issue_clash(True, 20, DataType.DOUBLE_FLOAT, [], [store]))

    def test_slide_34_store_is_not_issued_while_a_load_of_address_20_waits(self):
        load = entry("load", 1, "L.D", 20)  # issued, not executed yet, A = 20
        # step 1: 12 + R2 (= 8) = 20; step 2: the A field matches, don't issue
        self.assertIs(issue_clash(False, 12 + 8, DataType.DOUBLE_FLOAT, [load], []), load)
        load.state = BufferState.DONE  # the load has read its value: no WAR any more
        self.assertIsNone(issue_clash(False, 20, DataType.DOUBLE_FLOAT, [load], []))

    def test_store_is_not_issued_while_an_older_store_overlaps(self):
        store = entry("store", 1, "S.D", 16)  # bytes 16..23
        self.assertIs(issue_clash(False, 20, DataType.WORD, [], [store]), store)

    def test_loads_do_not_block_a_new_load(self):
        load = entry("load", 1, "L.D", 0)
        self.assertIsNone(issue_clash(True, 0, DataType.DOUBLE_FLOAT, [load], []))

    def test_entry_waiting_for_its_address_step_uses_base_plus_offset(self):
        store = entry("store", 1, "S.D", None, BufferState.WAITING_ADDR)
        store.v_base, store.offset = 8, 8
        self.assertIs(issue_clash(True, 16, DataType.DOUBLE_FLOAT, [], [store]), store)
        self.assertIsNone(issue_clash(True, 24, DataType.DOUBLE_FLOAT, [], [store]))


class EngineIssueClashTests(unittest.TestCase):
    def run_program(self, source, **config):
        engine = TomasuloEngine(Config(**config))
        engine.load_program(parse_program(source).instructions)
        waits = {}
        while not engine.halted:
            snapshot = engine.step()
            if snapshot.issue_wait:
                waits[snapshot.cycle] = snapshot.issue_wait
        return engine, snapshot, waits

    def test_clashing_load_stays_out_of_the_load_buffer(self):
        engine, snapshot, waits = self.run_program(
            "S.D F2, 0(R0)\nL.D F4, 0(R0)\n",
            fp_initial_values={"F2": 5.0},
        )
        self.assertEqual(snapshot.note, "")
        self.assertEqual(snapshot.registers["F"]["F4"], 5.0)
        self.assertTrue(waits)
        self.assertTrue(all("address clash with Store1" in why for why in waits.values()))
        rows = {row["pc"]: row for row in snapshot.stats["instructions"]}
        store_done, load_issue = rows[0]["writeback"], rows[4]["issue"]
        # the store writes memory in its last execute cycle (memory stage runs
        # before issue), so the clash is gone and the load issues that same cycle
        self.assertEqual(load_issue, store_done)

    def test_load_waits_for_its_base_register_before_issue(self):
        _, snapshot, waits = self.run_program("ADDI R1, R0, #8\nL.D F0, 0(R1)\n")
        self.assertEqual(snapshot.note, "")
        self.assertIn("R1 not ready (waiting for INT1)", waits.values())

    def test_independent_addresses_issue_back_to_back(self):
        _, snapshot, waits = self.run_program(
            "S.D F2, 0(R0)\nL.D F4, 8(R0)\n", fp_initial_values={"F2": 5.0}
        )
        self.assertEqual(waits, {})
        rows = {row["pc"]: row for row in snapshot.stats["instructions"]}
        self.assertEqual((rows[0]["issue"], rows[4]["issue"]), (1, 2))


if __name__ == "__main__":
    unittest.main()
