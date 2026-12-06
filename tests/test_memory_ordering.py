import unittest

from src.branch import RecoveryManager
from src.branch.memory_ordering import can_execute, make_memory_gate
from src.issue.issue_stage import RegisterFile
from src.memory.load_store_buffers import (
    OPCODE_TO_DATA_TYPE,
    BufferState,
    LoadBufferEntry,
    StoreBufferEntry,
)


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

    def test_gate_blocks_memory_access_behind_unresolved_branch(self):
        names = [f"R{i}" for i in range(2)]
        recovery = RecoveryManager(RegisterFile.create(["F0"]), RegisterFile.create(names))
        gate = make_memory_gate(recovery)
        load = entry("load", 5, "L.D", 0)
        recovery.on_branch_issue(4)
        self.assertFalse(gate(load, [load], []))
        recovery.confirm(4)
        self.assertTrue(gate(load, [load], []))


if __name__ == "__main__":
    unittest.main()
