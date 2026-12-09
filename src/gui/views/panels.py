"""Read-only panels. Each one only reads a ``Snapshot`` and never the engine."""

from __future__ import annotations

import struct

from PySide6.QtWidgets import QHeaderView, QLabel, QVBoxLayout, QWidget

from src.engine.snapshot import Snapshot

from .table import Table


class Panel(QWidget):
    title = ""

    def __init__(self, headers: list[str]) -> None:
        super().__init__()
        self.caption = QLabel(self.title)
        self.caption.setStyleSheet("font-weight: bold;")
        self.table = Table(headers)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.caption)
        layout.addWidget(self.table)

    def update_snapshot(self, snapshot: Snapshot) -> None:  # pragma: no cover - GUI
        raise NotImplementedError


def _timing(snapshot: Snapshot) -> dict[int, dict[str, object]]:
    return {item["pc"]: item for item in snapshot.stats["instructions"]}


def _pair(value: object, tag: object) -> str:
    if tag:
        return f"Q({tag})"
    return "" if value is None else str(value)


class QueuePanel(Panel):
    title = "Instruction queue"

    def __init__(self) -> None:
        super().__init__(["PC", "Instruction", "Issue", "Exec start", "Exec end", "Writeback"])

    def update_snapshot(self, snapshot: Snapshot) -> None:
        timing = _timing(snapshot)
        self.write_count = 0
        rows = []
        for item in snapshot.queue:
            record = timing.get(item["pc"], {})
            rows.append([
                item["pc"],
                item["text"],
                record.get("issue"),
                record.get("exec_start"),
                record.get("exec_end"),
                record.get("writeback"),
            ])
        self.table.load(rows)


class StationPanel(Panel):
    title = "Reservation stations"

    def __init__(self) -> None:
        super().__init__(["Tag", "Unit", "Op", "Dest", "Vj / Qj", "Vk / Qk", "Cycles", "State"])

    def update_snapshot(self, snapshot: Snapshot) -> None:
        rows = []
        for station in snapshot.stations:
            if station["busy"]:
                if station["finished"]:
                    state = "finished"
                elif station["executing"]:
                    state = "executing"
                else:
                    state = "waiting"
            else:
                state = "free"
            rows.append([
                station["name"],
                station["unit"],
                station["opcode"],
                station["destination"],
                _pair(station["value1"], station["tag1"]),
                _pair(station["value2"], station["tag2"]),
                station["remaining"],
                state,
            ])
        self.table.load(rows)


class LoadBufferPanel(Panel):
    title = "Load buffers"

    def __init__(self) -> None:
        super().__init__(["Tag", "Op", "Address", "Base Q", "Cycles", "State", "Value"])

    def update_snapshot(self, snapshot: Snapshot) -> None:
        self.table.load([
            [
                entry["tag"],
                entry["op"] if entry["busy"] else "",
                entry["address"],
                entry["q_base"],
                entry["remaining_cycles"] if entry["busy"] else "",
                entry["state"] if entry["busy"] else "free",
                entry["result"],
            ]
            for entry in snapshot.load_buffer
        ])


class StoreBufferPanel(Panel):
    title = "Store buffers"

    def __init__(self) -> None:
        super().__init__(["Tag", "Op", "Address", "Base Q", "Value Q", "Cycles", "State"])

    def update_snapshot(self, snapshot: Snapshot) -> None:
        self.table.load([
            [
                entry["tag"],
                entry["op"] if entry["busy"] else "",
                entry["address"],
                entry["q_base"],
                entry["q_value"],
                entry["remaining_cycles"] if entry["busy"] else "",
                entry["state"] if entry["busy"] else "free",
            ]
            for entry in snapshot.store_buffer
        ])


class RegisterPanel(Panel):
    title = "Register files"

    def __init__(self) -> None:
        super().__init__(["Register", "Value", "Producer"])
        self.fp_table = Table(["FP register", "Value", "Producer"])
        self.int_table = Table(["Integer register", "Value", "Producer"])
        layout = self.layout()
        layout.addWidget(QLabel("Floating point"))
        layout.addWidget(self.fp_table)
        layout.addWidget(QLabel("Integer"))
        layout.addWidget(self.int_table)

    def update_snapshot(self, snapshot: Snapshot) -> None:
        status = snapshot.registers["status"]
        for table, name in ((self.fp_table, "F"), (self.int_table, "R")):
            table.load([
                [register, value, status.get(register)]
                for register, value in snapshot.registers[name].items()
            ])


class CachePanel(Panel):
    title = "Data cache"

    def __init__(self) -> None:
        super().__init__(["Slot", "Valid", "Block tag", "Last used", "Data"])

    def update_snapshot(self, snapshot: Snapshot) -> None:
        cache = snapshot.cache
        self.caption.setText(
            f"Data cache - hits {cache['hits']}, misses {cache['misses']}, "
            f"compulsory {cache['compulsory_misses']}"
        )
        self.table.load([
            [
                line["slot"],
                "yes" if line["valid"] else "no",
                line["tag"],
                line["last_used"],
                " ".join(f"{byte:02x}" for byte in line["data"]),
            ]
            for line in cache["lines"]
        ])


class PredictorPanel(Panel):
    title = "2-bit branch predictor"

    def __init__(self) -> None:
        super().__init__(["Entry", "Counter", "State", "Prediction"])

    def update_snapshot(self, snapshot: Snapshot) -> None:
        self.table.load([
            [entry["index"], f"{entry['counter']:02b}", entry["state"], entry["prediction"]]
            for entry in snapshot.predictor
        ])


class MemoryPanel(Panel):
    title = "Memory (byte addressed; each 8-byte row also shown as a double and an integer)"

    def __init__(self, row_bytes: int = 8) -> None:
        super().__init__(["Address", *[f"+{i}" for i in range(row_bytes)], "As double",
                          "As integer"])
        self.row_bytes = row_bytes

    def update_snapshot(self, snapshot: Snapshot) -> None:
        data = snapshot.memory
        rows = []
        for start in range(0, len(data), self.row_bytes):
            chunk = list(data[start : start + self.row_bytes])
            double = integer = None
            if len(chunk) == 8:
                double = struct.unpack("<d", bytes(chunk))[0]
                integer = struct.unpack("<q", bytes(chunk))[0]
            rows.append([start, *(f"{byte:02x}" for byte in chunk), double, integer])
        self.table.load(rows)


class StatsPanel(Panel):
    title = "Statistics"

    def __init__(self) -> None:
        super().__init__(["Metric", "Value"])

    def update_snapshot(self, snapshot: Snapshot) -> None:
        stats = snapshot.stats
        rows = [
            ["Cycle", snapshot.cycle],
            ["Mode", snapshot.mode],
            ["Issued", stats["issued"]],
            ["Completed", stats["completed"]],
            ["IPC", f"{stats['ipc']:.3f}"],
            ["Stalls", stats["stalls"]],
            ["Mispredicts", stats["mispredicts"]],
            ["Halted", "yes" if snapshot.halted else "no"],
            ["Note", snapshot.note],
        ]
        if snapshot.broadcast:
            rows.append([
                "CDB",
                f"{snapshot.broadcast['tag']} -> {snapshot.broadcast['destination']}"
                f" = {snapshot.broadcast['value']}",
            ])
        self.table.load(rows)


class TimingPanel(Panel):
    title = "Timing sequence"

    def __init__(self) -> None:
        super().__init__(["PC", "Instruction", "Issue", "Exec", "Writeback", "Latency"])

    def update_snapshot(self, snapshot: Snapshot) -> None:
        rows = []
        for item in snapshot.queue:
            record = next(
                (entry for entry in snapshot.stats["instructions"] if entry["pc"] == item["pc"]),
                {},
            )
            start, end = record.get("exec_start"), record.get("exec_end")
            latency = None if start is None or end is None else end - start + 1
            rows.append([
                item["pc"], item["text"], record.get("issue"),
                f"{start}-{end}" if start is not None else None,
                record.get("writeback"), latency,
            ])
        self.table.load(rows)


class PipelinePanel(Panel):
    """Regular pipeline timing sequence, as in Tutorial 2: rows = instructions,
    columns = clock cycles, cells = IF / ID / EX / A1.. / M1.. / DIV1.. / MEM / WB,
    "s" = stalled in the same stage."""

    title = "Pipeline timing sequence (s = stall)"

    def __init__(self) -> None:
        super().__init__(["Instruction"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)

    def update_snapshot(self, snapshot: Snapshot) -> None:
        rows = snapshot.pipeline
        cycles = max(snapshot.cycle, 1)
        self.table.setColumnCount(cycles + 1)
        self.table.setHorizontalHeaderLabels(["Instruction", *map(str, range(1, cycles + 1))])
        table_rows = []
        for row in rows:
            text = row["text"] + (" (flushed)" if row["flushed"] else "")
            cells = row["cells"]
            table_rows.append([text, *(cells.get(cycle, "") for cycle in range(1, cycles + 1))])
        self.table.load(table_rows)
