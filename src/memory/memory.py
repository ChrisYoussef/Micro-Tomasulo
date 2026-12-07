from enum import Enum
import random
import struct


class DataType(Enum):
    WORD = "WORD"                  # LW / SW   -> 4-byte little-endian signed int
    DOUBLE_INT = "DOUBLE_INT"      # LD / SD   -> 8-byte little-endian signed int
    DOUBLE_FLOAT = "DOUBLE_FLOAT"  # L.D / S.D -> 8-byte little-endian float


BYTE_SIZES = {
    DataType.WORD: 4,
    DataType.DOUBLE_INT: 8,
    DataType.DOUBLE_FLOAT: 8,
}

STRUCT_FORMATS = {
    DataType.WORD: "<i",
    DataType.DOUBLE_INT: "<q",
    DataType.DOUBLE_FLOAT: "<d",
}


def pack_value(value: int | float, data_type: DataType) -> list[int]:
    """Turn a Python int/float into a list of Little-Endian bytes (0..255)."""
    fmt = STRUCT_FORMATS[data_type]
    if data_type == DataType.DOUBLE_FLOAT:
        raw = struct.pack(fmt, float(value))
    else:
        # Like MIPS, SW keeps only the low 32 bits (SD the low 64) of the register,
        # wrapped to a signed value, instead of crashing on a big number
        bits = 8 * BYTE_SIZES[data_type]
        wrapped = int(value) & ((1 << bits) - 1)
        if wrapped >= 1 << (bits - 1):
            wrapped -= 1 << bits
        raw = struct.pack(fmt, wrapped)
    return list(raw)


def unpack_value(raw_bytes: list[int], data_type: DataType) -> int | float:
    """Turn a list of Little-Endian bytes back into a Python int or float."""
    expected_size = BYTE_SIZES[data_type]
    if len(raw_bytes) != expected_size:
        raise ValueError(
            f"Expected {expected_size} bytes for {data_type.name}, got {len(raw_bytes)}"
        )
    fmt = STRUCT_FORMATS[data_type]
    return struct.unpack(fmt, bytes(raw_bytes))[0]


class Memory:
    """Flat byte-addressable RAM (1 element = 1 byte = 8 bits)."""

    def __init__(self, size: int = 1024, seed: int | None = None):
        if size <= 0:
            raise ValueError("Memory size must be positive.")
        self.size = size
        rng = random.Random(seed)
        # Pre-filled with random values from 1 to 10
        self.data: list[int] = [rng.randint(1, 10) for _ in range(size)]

    def _check_bounds(self, address: int, num_bytes: int) -> None:
        if address < 0 or address + num_bytes > self.size:
            raise IndexError(
                f"Memory access out of bounds: address={address}, bytes={num_bytes}, size={self.size}"
            )

    def read_bytes(self, address: int, num_bytes: int) -> list[int]:
        """Return a copy of `num_bytes` starting at `address`."""
        self._check_bounds(address, num_bytes)
        return self.data[address : address + num_bytes]

    def write_bytes(self, address: int, raw_bytes: list[int]) -> None:
        """Write a list of byte values (0..255) starting at `address`."""
        self._check_bounds(address, len(raw_bytes))
        for b in raw_bytes:
            if not (0 <= b <= 255):
                raise ValueError(f"Invalid byte value: {b} (must be 0..255)")
        self.data[address : address + len(raw_bytes)] = raw_bytes

    def read_value(self, address: int, data_type: DataType) -> int | float:
        """Read and unpack a full word or double directly from RAM."""
        raw = self.read_bytes(address, BYTE_SIZES[data_type])
        return unpack_value(raw, data_type)

    def write_value(self, address: int, value: int | float, data_type: DataType) -> None:
        """Pack and write a full word or double directly to RAM."""
        raw = pack_value(value, data_type)
        self.write_bytes(address, raw)

    def snapshot(self) -> list[int]:
        """Return a safe copy of RAM for the GUI snapshot."""
        return list(self.data)