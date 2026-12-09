from src.memory.memory import (
    BYTE_SIZES,
    DataType,
    Memory,
    pack_value,
    unpack_value,
)


class CacheLine:
    """One slot in the data cache holding a single block of bytes."""

    def __init__(self, block_size: int):
        self.valid: bool = False
        self.tag: int | None = None      # Block number (address // block_size)
        self.last_used: int = 0          # Cycle number when last read/written (for LRU)
        self.data: list[int] = [0] * block_size


class DataCache:
    """Fully associative data cache with LRU replacement and Write-Through + Write-Allocate."""

    def __init__(
        self,
        memory: Memory,
        cache_size: int,
        block_size: int,
        hit_latency: int,
        miss_penalty: int,
    ):
        if cache_size <= 0 or block_size <= 0:
            raise ValueError("cache_size and block_size must be positive.")
        if cache_size % block_size != 0:
            raise ValueError("cache_size must be divisible by block_size.")
        if hit_latency < 1 or miss_penalty < 0:
            raise ValueError("hit_latency must be >= 1 and miss_penalty must be >= 0.")

        self.memory = memory
        self.cache_size = cache_size
        self.block_size = block_size
        self.hit_latency = hit_latency
        self.miss_penalty = miss_penalty

        self.num_lines = cache_size // block_size
        self.lines: list[CacheLine] = [CacheLine(block_size) for _ in range(self.num_lines)]

        # Tracking stats
        self.hits: int = 0
        self.misses: int = 0
        self.compulsory_misses: int = 0
        self.seen_blocks: set[int] = set()

    def _find_line(self, tag: int) -> CacheLine | None:
        """Search all cache slots for a valid line with the given block tag."""
        for line in self.lines:
            if line.valid and line.tag == tag:
                return line
        return None

    def _pick_slot_to_fill(self) -> CacheLine:
        """Pick an empty slot first; if full, pick the Least Recently Used (LRU) slot."""
        for line in self.lines:
            if not line.valid:
                return line

        # All slots are full: find the one with the smallest last_used cycle
        oldest_line = self.lines[0]
        for line in self.lines[1:]:
            if line.last_used < oldest_line.last_used:
                oldest_line = line
        return oldest_line

    def _get_block_tags(self, address: int, num_bytes: int) -> list[int]:
        """Return all block numbers touched by [address .. address + num_bytes - 1]."""
        first_block = address // self.block_size
        last_block = (address + num_bytes - 1) // self.block_size
        return list(range(first_block, last_block + 1))

    def _load_block_from_memory(self, tag: int, cycle: int) -> CacheLine:
        """Fetch one full block from RAM into a cache slot."""
        block_start = tag * self.block_size
        block_bytes = self.memory.read_bytes(block_start, self.block_size)

        slot = self._pick_slot_to_fill()
        slot.valid = True
        slot.tag = tag
        slot.last_used = cycle
        slot.data = block_bytes
        return slot

    def check_access(self, address: int, data_type: DataType) -> tuple[bool, int]:
        """
        Check if an access is a hit or miss and return (is_hit, total_cycles).
        Called when a Load/Store buffer STARTS executing so it knows how long to count down.
        """
        num_bytes = BYTE_SIZES[data_type]
        tags = self._get_block_tags(address, num_bytes)

        is_hit = True
        for tag in tags:
            if self._find_line(tag) is None:
                is_hit = False
                break

        if is_hit:
            return True, self.hit_latency
        return False, self.hit_latency + self.miss_penalty

    def begin_access(self, address: int, data_type: DataType) -> int:
        """Start an access: count it as a hit or miss now and return its latency.

        Counting here (not when the data arrives) keeps the hit/miss counters equal
        to the latencies that were charged. A second access to a block that is still
        being brought in by an earlier miss is charged and counted as a miss too.
        The data itself is moved by ``read``/``write`` with ``count=False``.
        """
        tags = self._get_block_tags(address, BYTE_SIZES[data_type])
        missing = [tag for tag in tags if self._find_line(tag) is None]
        if not missing:
            self.hits += 1
            return self.hit_latency
        self.misses += 1
        for tag in missing:
            if tag not in self.seen_blocks:
                self.compulsory_misses += 1
                self.seen_blocks.add(tag)
        return self.hit_latency + self.miss_penalty

    def _ensure_blocks_loaded(
        self, address: int, num_bytes: int, cycle: int, count: bool = True
    ) -> bool:
        """
        Make sure every block needed for this access is in the cache.
        Updates hit/miss counters and returns True if it was a hit, False if a miss.
        """
        tags = self._get_block_tags(address, num_bytes)
        all_hit = True

        for tag in tags:
            line = self._find_line(tag)
            if line is not None:
                line.last_used = cycle
            else:
                all_hit = False
                if count and tag not in self.seen_blocks:
                    self.compulsory_misses += 1
                    self.seen_blocks.add(tag)
                self._load_block_from_memory(tag, cycle)

        if count:
            if all_hit:
                self.hits += 1
            else:
                self.misses += 1

        return all_hit

    def read(
        self, address: int, data_type: DataType, cycle: int, count: bool = True
    ) -> int | float:
        """Read a value through the cache (called when a Load buffer's timer hits 0)."""
        num_bytes = BYTE_SIZES[data_type]
        self._ensure_blocks_loaded(address, num_bytes, cycle, count)

        # Gather the requested bytes from the cache
        raw_bytes: list[int] = []
        for byte_addr in range(address, address + num_bytes):
            tag = byte_addr // self.block_size
            offset = byte_addr % self.block_size
            line = self._find_line(tag)
            raw_bytes.append(line.data[offset])

        return unpack_value(raw_bytes, data_type)

    def write(
        self,
        address: int,
        value: int | float,
        data_type: DataType,
        cycle: int,
        count: bool = True,
    ) -> None:
        """
        Write a value through the cache (Write-Through + Write-Allocate).
        Called when a Store buffer's timer hits 0.
        """
        raw_bytes = pack_value(value, data_type)
        num_bytes = len(raw_bytes)
        self._ensure_blocks_loaded(address, num_bytes, cycle, count)

        # 1. Update bytes in the cache
        for i, byte_addr in enumerate(range(address, address + num_bytes)):
            tag = byte_addr // self.block_size
            offset = byte_addr % self.block_size
            line = self._find_line(tag)
            line.data[offset] = raw_bytes[i]

        # 2. Write-Through: update RAM immediately so RAM always matches the cache
        self.memory.write_bytes(address, raw_bytes)

    def snapshot(self) -> dict:
        """Return a safe copy of cache contents and stats for the GUI."""
        return {
            "lines": [
                {
                    "slot": i,
                    "valid": line.valid,
                    "tag": line.tag,
                    "last_used": line.last_used,
                    "data": list(line.data),
                }
                for i, line in enumerate(self.lines)
            ],
            "hits": self.hits,
            "misses": self.misses,
            "compulsory_misses": self.compulsory_misses,
        }