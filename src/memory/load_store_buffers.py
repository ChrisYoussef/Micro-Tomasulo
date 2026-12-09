from enum import Enum

from src.memory.data_cache import DataCache
from src.memory.memory import DataType


class BufferState(Enum):
    WAITING_ADDR = "WAITING_ADDR"  # Waiting for base register (q_base)
    WAITING_MEM = "WAITING_MEM"    # Address ready; waiting for clash check, store data, or cache slot
    EXECUTING = "EXECUTING"        # Counting down cache hit/miss cycles
    DONE = "DONE"                  # Load finished reading; waiting for CDB broadcast


OPCODE_TO_DATA_TYPE = {
    "LW": DataType.WORD,
    "SW": DataType.WORD,
    "LD": DataType.DOUBLE_INT,
    "SD": DataType.DOUBLE_INT,
    "L.D": DataType.DOUBLE_FLOAT,
    "S.D": DataType.DOUBLE_FLOAT,
}


class LoadBufferEntry:
    """One slot in the Load Buffer (e.g., Load1, Load2)."""

    def __init__(self, tag: str):
        self.tag: str = tag
        self.clear()

    def clear(self) -> None:
        self.busy: bool = False
        self.inst_id: int | None = None
        self.op: str | None = None
        self.data_type: DataType | None = None
        self.offset: int = 0
        self.v_base: int | None = None
        self.q_base: str | None = None
        self.address: int | None = None
        self.state: BufferState | None = None
        self.remaining_cycles: int = 0
        self.result: int | float | None = None


class StoreBufferEntry:
    """One slot in the Store Buffer (e.g., Store1, Store2)."""

    def __init__(self, tag: str):
        self.tag: str = tag
        self.clear()

    def clear(self) -> None:
        self.busy: bool = False
        self.inst_id: int | None = None
        self.op: str | None = None
        self.data_type: DataType | None = None
        self.offset: int = 0
        self.v_base: int | None = None
        self.q_base: str | None = None
        self.v_value: int | float | None = None
        self.q_value: str | None = None
        self.address: int | None = None
        self.state: BufferState | None = None
        self.remaining_cycles: int = 0


class MemoryUnit:
    """Manages Load Buffers, Store Buffers, and up to 2 simultaneous cache accesses."""

    def __init__(
        self,
        cache: DataCache,
        num_load_buffers: int = 3,
        num_store_buffers: int = 3,
        max_concurrent_ops: int = 2,
    ):
        if num_load_buffers <= 0 or num_store_buffers <= 0:
            raise ValueError("Buffer sizes must be positive.")

        self.cache = cache
        self.max_concurrent_ops = max_concurrent_ops

        self.load_buffers: list[LoadBufferEntry] = [
            LoadBufferEntry(f"Load{i + 1}") for i in range(num_load_buffers)
        ]
        self.store_buffers: list[StoreBufferEntry] = [
            StoreBufferEntry(f"Store{i + 1}") for i in range(num_store_buffers)
        ]

    # --- Issue helpers (called by Person 2) ---

    def has_free_load(self) -> bool:
        return any(not entry.busy for entry in self.load_buffers)

    def has_free_store(self) -> bool:
        return any(not entry.busy for entry in self.store_buffers)

    def issue_load(
        self,
        inst_id: int,
        op: str,
        offset: int,
        v_base: int | None,
        q_base: str | None,
    ) -> str:
        """Put a Load instruction into a free Load Buffer and return its tag."""
        for entry in self.load_buffers:
            if not entry.busy:
                entry.busy = True
                entry.inst_id = inst_id
                entry.op = op
                entry.data_type = OPCODE_TO_DATA_TYPE[op]
                entry.offset = offset
                entry.v_base = v_base
                entry.q_base = q_base
                entry.address = None
                entry.state = BufferState.WAITING_ADDR
                entry.remaining_cycles = 0
                entry.result = None
                return entry.tag
        raise RuntimeError("No free Load Buffer available.")

    def issue_store(
        self,
        inst_id: int,
        op: str,
        offset: int,
        v_base: int | None,
        q_base: str | None,
        v_value: int | float | None,
        q_value: str | None,
    ) -> str:
        """Put a Store instruction into a free Store Buffer and return its tag."""
        for entry in self.store_buffers:
            if not entry.busy:
                entry.busy = True
                entry.inst_id = inst_id
                entry.op = op
                entry.data_type = OPCODE_TO_DATA_TYPE[op]
                entry.offset = offset
                entry.v_base = v_base
                entry.q_base = q_base
                entry.v_value = v_value
                entry.q_value = q_value
                entry.address = None
                entry.state = BufferState.WAITING_ADDR
                entry.remaining_cycles = 0
                return entry.tag
        raise RuntimeError("No free Store Buffer available.")

    # --- CDB snooping & completion (called by Person 3) ---

    def snoop_cdb(self, tag: str, value: int | float) -> None:
        """Grab a broadcast value if any buffer is waiting on `tag`."""
        for entry in self.load_buffers:
            if entry.busy and entry.q_base == tag:
                entry.v_base = int(value)
                entry.q_base = None

        for entry in self.store_buffers:
            if entry.busy and entry.q_base == tag:
                entry.v_base = int(value)
                entry.q_base = None
            if entry.busy and entry.q_value == tag:
                entry.v_value = value
                entry.q_value = None

    def get_ready_loads(self) -> list[tuple[int, str, int | float]]:
        """Return [(inst_id, tag, result), ...] for loads ready to broadcast on the CDB."""
        ready = []
        for entry in self.load_buffers:
            if entry.busy and entry.state == BufferState.DONE:
                ready.append((entry.inst_id, entry.tag, entry.result))
        return ready

    def complete_load(self, tag: str) -> None:
        """Clear a Load Buffer slot after Person 3 broadcasts it on the CDB."""
        for entry in self.load_buffers:
            if entry.tag == tag:
                entry.clear()
                return

    # --- Branch misprediction flush (called by Person 5) ---

    def flush_after(self, branch_inst_id: int) -> None:
        """Cancel any Load or Store issued after a mispredicted branch."""
        for entry in self.load_buffers:
            if entry.busy and entry.inst_id > branch_inst_id:
                entry.clear()
        for entry in self.store_buffers:
            if entry.busy and entry.inst_id > branch_inst_id:
                entry.clear()

    # --- Execute step (called every cycle by Person 3) ---

    def step_execute(self, cycle: int, can_execute_fn=None) -> dict[str, list[int]]:
        """
        Advance all Load/Store buffers by one clock cycle.
        Effective address calculation is bundled with the cache access cycle
        (so a hit takes `hit_latency` total execute cycles and a miss takes
        `hit_latency + miss_penalty` total execute cycles).

        `can_execute_fn(entry, load_buffers, store_buffers) -> bool` is Person 5's
        address-clash checker (if None, assumes no clashes for standalone testing).

        Returns a dict of events for Person 3's instruction timing table:
            {
                "started": [inst_id, ...],         # Loads/Stores that entered cache this cycle
                "finished_loads": [inst_id, ...],  # Loads that reached DONE this cycle
                "finished_stores": [inst_id, ...], # Stores that finished writing this cycle
            }
        """
        started: list[int] = []
        finished_loads: list[int] = []
        finished_stores: list[int] = []

        # 1. Compute effective addresses for any WAITING_ADDR entries whose base reg is ready
        for entry in self.load_buffers + self.store_buffers:
            if entry.busy and entry.state == BufferState.WAITING_ADDR:
                if entry.q_base is None:
                    entry.address = int(entry.v_base) + entry.offset
                    entry.state = BufferState.WAITING_MEM

        # 2. Count how many memory ops are ALREADY executing in the cache
        active_count = 0
        for entry in self.load_buffers + self.store_buffers:
            if entry.busy and entry.state == BufferState.EXECUTING:
                active_count += 1

        # 3. Start waiting ops (oldest first) up to max_concurrent_ops (2)
        waiting = [
            entry
            for entry in self.load_buffers + self.store_buffers
            if entry.busy and entry.state == BufferState.WAITING_MEM
        ]
        waiting.sort(key=lambda e: e.inst_id)

        for entry in waiting:
            if active_count >= self.max_concurrent_ops:
                break

            # Stores also need their value register ready before writing
            if isinstance(entry, StoreBufferEntry) and entry.q_value is not None:
                continue

            # Ask Person 5 if there is an address clash with an older load/store
            if can_execute_fn is not None:
                if not can_execute_fn(entry, self.load_buffers, self.store_buffers):
                    continue

            # Ask cache how many cycles this access will take (hit vs miss); the
            # hit/miss is counted now, so the counters match the charged latency
            latency = self.cache.begin_access(entry.address, entry.data_type)
            entry.remaining_cycles = latency
            entry.state = BufferState.EXECUTING
            started.append(entry.inst_id)
            active_count += 1

        # 4. Count down all EXECUTING ops by 1 cycle and finish any that reach 0
        for entry in self.load_buffers:
            if entry.busy and entry.state == BufferState.EXECUTING:
                entry.remaining_cycles -= 1
                if entry.remaining_cycles == 0:
                    entry.result = self.cache.read(
                        entry.address, entry.data_type, cycle, count=False
                    )
                    entry.state = BufferState.DONE
                    finished_loads.append(entry.inst_id)

        for entry in self.store_buffers:
            if entry.busy and entry.state == BufferState.EXECUTING:
                entry.remaining_cycles -= 1
                if entry.remaining_cycles == 0:
                    self.cache.write(
                        entry.address, entry.v_value, entry.data_type, cycle, count=False
                    )
                    finished_stores.append(entry.inst_id)
                    entry.clear()

        return {
            "started": started,
            "finished_loads": finished_loads,
            "finished_stores": finished_stores,
        }

    # --- GUI Snapshot (called by Person 3 for Person 6) ---

    def snapshot(self) -> dict:
        return {
            "load_buffers": [
                {
                    "tag": e.tag,
                    "busy": e.busy,
                    "inst_id": e.inst_id,
                    "op": e.op,
                    "address": e.address,
                    "q_base": e.q_base,
                    "state": e.state.value if e.state else None,
                    "remaining_cycles": e.remaining_cycles,
                    "result": e.result,
                }
                for e in self.load_buffers
            ],
            "store_buffers": [
                {
                    "tag": e.tag,
                    "busy": e.busy,
                    "inst_id": e.inst_id,
                    "op": e.op,
                    "address": e.address,
                    "q_base": e.q_base,
                    "v_value": e.v_value,
                    "q_value": e.q_value,
                    "state": e.state.value if e.state else None,
                    "remaining_cycles": e.remaining_cycles,
                }
                for e in self.store_buffers
            ],
        }