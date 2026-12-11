"""Read-only panels. Each one only reads a ``Snapshot`` and never the engine.

Every panel is a white "card" with a title, a one-line hint saying what it shows,
an optional colour legend, and a table. Colours mean the same thing everywhere
(see ``src/gui/theme.py``): yellow = waiting, blue = executing, green = done,
grey = free or flushed.
"""

from __future__ import annotations

import struct

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QHeaderView, QLabel, QVBoxLayout

from src.engine.snapshot import Snapshot
from src.gui.theme import (
    DONE,
    EXECUTING,
    FLUSHED,
    HIGHLIGHT,
    STAGE_COLOURS,
    WAITING,
    chip,
    legend,
    stage_colour,
)

from .table import Table

STATE_LEGEND = legend([("free / not issued", None), ("waiting", WAITING),
                       ("executing", EXECUTING), ("finished", DONE)])


class Panel(QFrame):
    title = ""
    hint = ""
    legend_html = ""

    def __init__(self, headers: list[str] | None) -> None:
        super().__init__()
        self.setObjectName("card")
        self.caption = QLabel(self.title)
        self.caption.setObjectName("cardTitle")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(4)
        layout.addWidget(self.caption)
        if self.hint:
            hint = QLabel(self.hint)
            hint.setObjectName("cardHint")
            hint.setWordWrap(True)
            layout.addWidget(hint)
        if self.legend_html:
            key = QLabel(self.legend_html)
            key.setObjectName("cardHint")
            key.setTextFormat(Qt.TextFormat.RichText)
            layout.addWidget(key)
        if headers is not None:
            self.table = Table(headers)
            layout.addWidget(self.table)

    def update_snapshot(self, snapshot: Snapshot) -> None:  # pragma: no cover - GUI
        raise NotImplementedError


def _timing(snapshot: Snapshot) -> dict[int, dict[str, object]]:
    return {item["pc"]: item for item in snapshot.stats["instructions"]}


def _pair(value: object, tag: object) -> str:
    """An operand: its value, or which station it is waiting for."""
    if tag:
        return str(tag)  # the station whose result it is waiting for
    if value is None:
        return ""
    return f"{value:.4g}" if isinstance(value, float) else str(value)


def _progress(record: dict[str, object]) -> tuple[str, str | None]:
    """Status text and colour of one instruction from its timing record."""
    if not record:
        return "not issued", None
    if record.get("flushed"):
        return "flushed", FLUSHED
    if record.get("writeback") is not None:
        return "written", DONE
    if record.get("exec_end") is not None:
        return "finished", DONE
    if record.get("exec_start") is not None:
        return "executing", EXECUTING
    return "issued, waiting", WAITING


class CdbBanner(QLabel):
    """One line: what the Common Data Bus carried this cycle."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("cdbBanner")
        self.setTextFormat(Qt.TextFormat.RichText)

    def update_snapshot(self, snapshot: Snapshot) -> None:
        broadcast = snapshot.broadcast
        if not broadcast:
            text = "<b>CDB this cycle:</b> idle (no result was broadcast)"
        else:
            value = broadcast["value"]
            value = f"{value:.4g}" if isinstance(value, float) else value
            target = broadcast["destination"] or "no register"
            text = (f"<b>CDB this cycle:</b> {chip(broadcast['tag'], EXECUTING)} &rarr; "
                    f"<b>{target}</b> = <b>{value}</b>")
            waiting = broadcast.get("waiting") or []
            if waiting:
                text += (f"&nbsp;&nbsp;&nbsp;<span style='color:#b45309'>also finished, waiting "
                         f"for the bus: {', '.join(waiting)}</span>")
        self.setText(text)


class QueuePanel(Panel):
    title = "Instruction queue"
    hint = "The program in order, with the cycle each step happened (latest loop iteration)."

    def __init__(self) -> None:
        super().__init__(["PC", "Instruction", "Issue", "Exec start", "Exec end", "Writeback",
                          "Status"])

    def update_snapshot(self, snapshot: Snapshot) -> None:
        timing = _timing(snapshot)
        self.write_count = 0
        rows, colours = [], []
        for item in snapshot.queue:
            record = timing.get(item["pc"], {})
            status, colour = _progress(record)
            if snapshot.issue_wait and item["index"] == snapshot.pc:
                # the queue head could not issue this cycle (address clash, base not ready, full)
                status, colour = f"not issued: {snapshot.issue_wait}", WAITING
            rows.append([
                item["pc"],
                item["text"],
                record.get("issue"),
                record.get("exec_start"),
                record.get("exec_end"),
                record.get("writeback"),
                status,
            ])
            colours.append(colour)
        self.table.load(rows, row_colours=colours, bold={(r, 1) for r in range(len(rows))})


class StationPanel(Panel):
    title = "Reservation stations"
    hint = ("Vj / Vk: a number is the value; a yellow tag (e.g. MUL1) = waiting for that "
            "station's result on the CDB. INT stations also hold branches.")

    def __init__(self) -> None:
        super().__init__(["Tag", "Unit", "Op", "Dest", "Vj / Qj", "Vk / Qk", "Cycles left",
                          "State"])

    def update_snapshot(self, snapshot: Snapshot) -> None:
        rows, colours, muted, cells = [], [], set(), {}
        for index, station in enumerate(snapshot.stations):
            if station["busy"]:
                if station["finished"]:
                    state, colour = "finished", DONE
                elif station["executing"]:
                    state, colour = "executing", EXECUTING
                else:
                    state, colour = "waiting", WAITING
            else:
                state, colour = "free", None
                muted.add(index)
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
            colours.append(colour)
            for column, tag in ((4, station["tag1"]), (5, station["tag2"])):
                if tag:
                    cells[(index, column)] = HIGHLIGHT
        self.table.load(rows, row_colours=colours, cell_colours=cells, muted=muted)


def _buffer_state(entry: dict[str, object]) -> tuple[str, str | None, str]:
    """(short state, colour, full explanation) of one load/store buffer entry."""
    if not entry["busy"]:
        return "free", None, "Empty: the next load/store can use this buffer."
    state = str(entry["state"])
    if state == "WAITING_ADDR":
        if entry.get("q_base"):
            return ("needs base", WAITING,
                    f"Waiting for the base register from {entry['q_base']} to compute the address.")
        return ("computing address", WAITING,
                "The base register is available; the address (base + offset) is computed in "
                "the next cycle.")
    if state == "WAITING_MEM":
        if entry.get("q_value"):
            return ("needs value", WAITING,
                    f"Address known; waiting for the value to store from {entry['q_value']}.")
        return ("waiting turn", WAITING,
                "Address known. Waits while an older load/store uses the same bytes (address "
                "clash), both memory ports are busy, or an older branch is unresolved.")
    if state == "EXECUTING":
        return ("accessing", EXECUTING,
                f"Reading/writing the cache: {entry['remaining_cycles']} cycle(s) left "
                "(hit latency, plus the miss penalty on a miss).")
    if state == "DONE":
        return ("done", DONE, "Value read from the cache; waiting for its turn on the CDB.")
    return state.lower(), WAITING, state


def _fit_columns(table: Table, narrow: tuple[int, ...] = (0, 1, 2, 5)) -> None:
    """Short columns (tag, op, address, cycles) fit their text; the others share the
    rest of the panel width, so nothing scrolls sideways."""
    header = table.horizontalHeader()
    header.setMinimumSectionSize(36)
    for column in range(table.columnCount()):
        mode = (QHeaderView.ResizeMode.ResizeToContents if column in narrow
                else QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(column, mode)
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    table.setWordWrap(False)


def _tag_cells(rows: list[list[object]], columns: tuple[int, ...]) -> dict[tuple[int, int], str]:
    """Highlight the cells that hold a tag being waited for."""
    return {(r, c): HIGHLIGHT for r, row in enumerate(rows) for c in columns if row[c]}


class LoadBufferPanel(Panel):
    title = "Load buffers"
    hint = "needs base \u2192 waiting turn \u2192 accessing \u2192 done (hover a row for why)"

    def __init__(self) -> None:
        super().__init__(["Tag", "Op", "Address", "Base from", "Cycles", "State", "Value"])
        _fit_columns(self.table, narrow=(0, 1, 2, 4))

    def update_snapshot(self, snapshot: Snapshot) -> None:
        rows, colours, muted, tips = [], [], set(), []
        for index, entry in enumerate(snapshot.load_buffer):
            state, colour, tip = _buffer_state(entry)
            tips.append(tip)
            if not entry["busy"]:
                muted.add(index)
            rows.append([
                entry["tag"],
                entry["op"] if entry["busy"] else "",
                entry["address"],
                entry["q_base"] or "",
                entry["remaining_cycles"] if entry["busy"] else "",
                state,
                entry["result"],
            ])
            colours.append(colour)
        self.table.load(rows, row_colours=colours, muted=muted, tooltips=tips,
                        cell_colours=_tag_cells(rows, (3,)))


class StoreBufferPanel(Panel):
    title = "Store buffers"
    hint = "needs base / value \u2192 waiting turn \u2192 accessing \u2192 freed (hover a row)"

    def __init__(self) -> None:
        super().__init__(["Tag", "Op", "Address", "Base from", "Value from", "Cycles", "State"])
        _fit_columns(self.table)

    def update_snapshot(self, snapshot: Snapshot) -> None:
        rows, colours, muted, tips = [], [], set(), []
        for index, entry in enumerate(snapshot.store_buffer):
            state, colour, tip = _buffer_state(entry)
            tips.append(tip)
            if not entry["busy"]:
                muted.add(index)
            rows.append([
                entry["tag"],
                entry["op"] if entry["busy"] else "",
                entry["address"],
                entry["q_base"] or "",
                entry["q_value"] or "",
                entry["remaining_cycles"] if entry["busy"] else "",
                state,
            ])
            colours.append(colour)
        self.table.load(rows, row_colours=colours, muted=muted, tooltips=tips,
                        cell_colours=_tag_cells(rows, (3, 4)))


class RegisterPanel(Panel):
    title = "Register files"
    hint = ("\"Waiting for\" names the station or instruction that will write the register "
            "next (register renaming). Yellow = a new value is on its way.")

    def __init__(self) -> None:
        super().__init__(None)
        self.fp_table = Table(["FP register", "Value", "Waiting for"])
        self.int_table = Table(["Integer register", "Value", "Waiting for"])
        row = QHBoxLayout()
        for name, table in (("Floating point (F0-F31)", self.fp_table),
                            ("Integer (R0-R31, R0 is always 0)", self.int_table)):
            column = QVBoxLayout()
            label = QLabel(name)
            label.setObjectName("cardHint")
            column.addWidget(label)
            column.addWidget(table)
            row.addLayout(column)
        self.layout().addLayout(row)

    def update_snapshot(self, snapshot: Snapshot) -> None:
        status = snapshot.registers["status"]
        for table, name in ((self.fp_table, "F"), (self.int_table, "R")):
            rows, colours = [], []
            for register, value in snapshot.registers[name].items():
                producer = status.get(register)
                rows.append([register, value, producer])
                colours.append(WAITING if producer else None)
            table.load(rows, row_colours=colours,
                       bold={(r, 0) for r in range(len(rows))})


def _value(raw: list[int]) -> str:
    """Show 8 (or 4) raw bytes as the number a program would load from them.

    Memory only stores bytes. A small whole number (as written by SW/SD, or the
    integer start-up values) is shown as an integer; anything else is shown as
    the double it encodes (as written by S.D, or the double start-up values).
    """
    if len(raw) == 4:
        return str(struct.unpack("<i", bytes(raw))[0])
    if len(raw) != 8:
        return " ".join(f"{byte:02x}" for byte in raw)
    integer = struct.unpack("<q", bytes(raw))[0]
    if abs(integer) < 1 << 31:
        return str(integer)
    return f"{struct.unpack('<d', bytes(raw))[0]:g}"


def _words(data: list[int], start: int) -> list[tuple[int, str]]:
    """(address, value) for every 8-byte word (4-byte if the block is smaller).

    A block smaller than 4 bytes only holds a piece of a number, so its bytes are
    shown as they are, with the word they belong to.
    """
    if len(data) < 4:
        word = start - start % 8
        return [(start + offset, f"byte {byte:#04x} (part of the word at {word})")
                for offset, byte in enumerate(data)]
    step = 8 if len(data) >= 8 else 4
    return [(start + offset, _value(list(data[offset:offset + step])))
            for offset in range(0, len(data) - step + 1, step)]


class CachePanel(Panel):
    title = "Data cache"
    hint = ("Starts empty. Each line holds one block: block = address \u00f7 block size, so "
            "with 8-byte blocks block 2 holds addresses 16-23. The first access to a block is "
            "a miss (hit latency + miss penalty) and copies the block in; later accesses hit. "
            "When the cache is full, the line used longest ago (smallest \"last used\") is "
            "replaced.")
    legend_html = legend([("empty line", None), ("holds a block", DONE)])

    def __init__(self) -> None:
        super().__init__(["Line", "Holds block", "Addresses", "Values in the block",
                          "Last used (cycle)"])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)

    def update_snapshot(self, snapshot: Snapshot) -> None:
        cache = snapshot.cache
        accesses = cache["hits"] + cache["misses"]
        rate = f"{100 * cache['hits'] / accesses:.0f}%" if accesses else "-"
        hits, misses = cache["hits"], cache["misses"]
        self.caption.setText(
            "Data cache   "
            + chip(f"hits {hits}", DONE) + " "
            + chip(f"misses {misses}", WAITING) + " "
            + chip(f"hit rate {rate}", EXECUTING)
        )
        rows, colours, muted = [], [], set()
        for index, line in enumerate(cache["lines"]):
            size = len(line["data"])
            tag = line["tag"]
            if not line["valid"] or tag is None:
                rows.append([line["slot"], "empty", "", "", ""])
                colours.append(None)
                muted.add(index)
                continue
            first = tag * size
            values = "   ".join(f"[{address}] = {value}"
                                for address, value in _words(line["data"], first))
            rows.append([line["slot"], f"block {tag}", f"{first} - {first + size - 1}", values,
                         line["last_used"]])
            colours.append(DONE)
        self.table.load(rows, row_colours=colours, muted=muted,
                        bold={(r, 1) for r in range(len(rows)) if r not in muted})


class PredictorPanel(Panel):
    title = "2-bit branch predictor"
    hint = ("One pair of prediction bits, starting at 11. Taken: move right, not taken: move "
            "left. 10 and 11 predict taken.")

    STATES = (("00", "strongly not taken"), ("01", "weakly not taken"),
              ("10", "weakly taken"), ("11", "strongly taken"))

    def __init__(self) -> None:
        super().__init__(["Entry", "Bits", "State", "Prediction"])
        self.diagram = QLabel()
        self.diagram.setTextFormat(Qt.TextFormat.RichText)
        self.layout().insertWidget(self.layout().count() - 1, self.diagram)
        self.table.setMaximumHeight(56)
        self.layout().addStretch(1)

    def update_snapshot(self, snapshot: Snapshot) -> None:
        entries = snapshot.predictor
        current = f"{entries[0]['counter']:02b}" if entries else ""
        boxes = []
        for bits, name in self.STATES:
            if bits == current:
                boxes.append(chip(f"<b>{bits}</b> {name}", "#2563eb", "white"))
            else:
                boxes.append(chip(f"{bits} {name}", "#eef0f3", "#6b7280"))
        self.diagram.setText(" &harr; ".join(boxes))
        self.table.load([
            [entry["index"], f"{entry['counter']:02b}", entry["state"], entry["prediction"]]
            for entry in entries
        ])


class MemoryPanel(Panel):
    title = "Memory"
    hint = ("Byte addressed: one row per 8 bytes (an L.D / S.D / LD / SD word). Before the "
            "run every word holds a random value from 1 to 10. Green = that block is in the "
            "cache now; yellow = a store changed the value. Hover a row to see its raw bytes.")
    legend_html = legend([("in memory only", None), ("also in the cache", DONE),
                          ("changed by a store", HIGHLIGHT)])

    def __init__(self, row_bytes: int = 8) -> None:
        super().__init__(["Address", "Value", "Cache block", "Status"])
        self.row_bytes = row_bytes
        self._initial: tuple[int, ...] = ()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)

    def update_snapshot(self, snapshot: Snapshot) -> None:
        data = snapshot.memory
        if snapshot.cycle == 0 or len(self._initial) != len(data):
            self._initial = tuple(data)  # values before the program ran
        all_lines = snapshot.cache.get("lines", [])
        block_size = len(all_lines[0]["data"]) if all_lines else None
        cached = {line["tag"] for line in all_lines if line["valid"]}
        rows, colours, cells, tips = [], [], {}, []
        for start in range(0, len(data), self.row_bytes):
            chunk = list(data[start : start + self.row_bytes])
            blocks = (sorted({(start + i) // block_size for i in range(len(chunk))})
                      if block_size else [])
            block = (f"{blocks[0]}" if len(blocks) == 1 else f"{blocks[0]}-{blocks[-1]}"
                     if blocks else None)
            in_cache = bool(blocks) and all(b in cached for b in blocks)
            changed = tuple(chunk) != self._initial[start : start + self.row_bytes]
            status = ", ".join(word for word, flag in (("in cache", in_cache),
                                                       ("changed by a store", changed)) if flag)
            index = len(rows)
            rows.append([start, _value(chunk), block if block is not None else "", status])
            colours.append(DONE if in_cache else None)
            if changed:
                cells[(index, 1)] = HIGHLIGHT
                cells[(index, 3)] = HIGHLIGHT
            tips.append("raw bytes (hex, little endian): "
                        + " ".join(f"{byte:02x}" for byte in chunk))
        self.table.load(rows, row_colours=colours, cell_colours=cells, tooltips=tips,
                        bold={(r, 1) for r in range(len(rows))})


class StatsPanel(Panel):
    title = "Statistics"

    def __init__(self) -> None:
        super().__init__(["Metric", "Value"])

    def update_snapshot(self, snapshot: Snapshot) -> None:
        stats = snapshot.stats
        cache = snapshot.cache
        mode = "Regular pipeline" if snapshot.mode == "pipeline" else "Tomasulo"
        rows = [
            ["Cycle", snapshot.cycle],
            ["Architecture", mode],
            ["Instructions issued", stats["issued"]],
            ["Instructions completed", stats["completed"]],
            ["IPC (completed / cycles)", f"{stats['ipc']:.3f}"],
            ["Stall cycles", stats["stalls"]],
            ["Branch mispredicts", stats["mispredicts"]],
            ["Flushed instructions", stats.get("flushed", 0)],
            ["Cache hits / misses", f"{cache['hits']} / {cache['misses']}"],
            ["Finished", "yes" if snapshot.halted else "no"],
        ]
        if snapshot.mode != "pipeline":
            rows.insert(7, ["CDB conflicts", stats.get("cdb_conflicts", 0)])
        if snapshot.broadcast:
            rows.append([
                "CDB",
                f"{snapshot.broadcast['tag']} -> {snapshot.broadcast['destination']}"
                f" = {snapshot.broadcast['value']}",
            ])
        rows.append(["Note", snapshot.note])
        cells = {(len(rows) - 1, 1): "#ffd9d9"} if snapshot.note else {}
        self.table.load(rows, cell_colours=cells, bold={(r, 0) for r in range(len(rows))})


class TimingPanel(Panel):
    title = "Timing sequence"
    hint = "Cycle of issue, execution (start-end) and write-back for each instruction."
    legend_html = legend([("not issued", None), ("waiting", WAITING),
                          ("executing", EXECUTING), ("finished / written", DONE)])

    def __init__(self) -> None:
        super().__init__(["PC", "Instruction", "Issue", "Exec", "Writeback", "Latency"])

    def update_snapshot(self, snapshot: Snapshot) -> None:
        rows, colours = [], []
        for item in snapshot.queue:
            record = next(
                (entry for entry in reversed(snapshot.stats["instructions"])
                 if entry["pc"] == item["pc"]),
                {},
            )
            start, end = record.get("exec_start"), record.get("exec_end")
            latency = None if start is None or end is None else end - start + 1
            rows.append([
                item["pc"], item["text"], record.get("issue"),
                f"{start}-{end}" if start is not None else None,
                record.get("writeback"), latency,
            ])
            colours.append(_progress(record)[1])
        self.table.load(rows, row_colours=colours)


class PipelinePanel(Panel):
    """Regular pipeline timing sequence, as in Tutorial 2: rows = instructions,
    columns = clock cycles, cells = IF / ID / EX / A1.. / M1.. / DIV1.. / MEM / WB,
    "s" = stalled in the same stage."""

    title = "Pipeline timing sequence"
    hint = ("One row per fetched instruction, one column per clock cycle. A1../M1../DIV1.. are "
            "the pipelined FP adder, multiplier and divider; s = stalled in the same stage.")
    legend_html = legend([("IF", STAGE_COLOURS["IF"]), ("ID", STAGE_COLOURS["ID"]),
                          ("EX", STAGE_COLOURS["EX"]), ("FP unit", STAGE_COLOURS["FP"]),
                          ("MEM", STAGE_COLOURS["MEM"]), ("WB", STAGE_COLOURS["WB"]),
                          ("s = stall", STAGE_COLOURS["s"]), ("flushed", FLUSHED)])

    def __init__(self) -> None:
        super().__init__([])
        # Instruction names live in the row header, so they stay visible while
        # the cycle columns scroll sideways.
        self.table.verticalHeader().setVisible(True)
        # Fixed width: ResizeToContents bey2is kol column kol refresh, fa el GUI
        # byo2af f program tawil (1000 cycle = 20 sanya)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setDefaultSectionSize(48)

    MAX_ROWS = 200  # program tawil: nwarry a5er 200 instruction bas

    def update_snapshot(self, snapshot: Snapshot) -> None:
        rows = snapshot.pipeline
        if not rows:  # Tomasulo mode: mafeesh pipeline table
            self.table.setRowCount(0)
            self.table.setColumnCount(0)
            self.caption.setText(self.title)
            return
        hidden = max(0, len(rows) - self.MAX_ROWS)
        rows = rows[hidden:]
        self.caption.setText(
            f"{self.title} (last {len(rows)} of {len(rows) + hidden} instructions)"
            if hidden else self.title
        )
        last = max(snapshot.cycle, 1)
        first = min((min(row["cells"]) for row in rows if row["cells"]), default=1)
        cycle_range = range(first, last + 1)
        self.table.setColumnCount(len(cycle_range))
        self.table.setHorizontalHeaderLabels([str(cycle) for cycle in cycle_range])
        table_rows, cells, muted, names = [], {}, set(), []
        latest = 0
        for index, row in enumerate(rows):
            flushed = row["flushed"]
            names.append(f"{row['text']}{'  (flushed)' if flushed else ''}  ")
            stages = row["cells"]
            values = [stages.get(cycle, "") for cycle in cycle_range]
            table_rows.append(values)
            if flushed:
                muted.add(index)
            if snapshot.cycle in stages:
                latest = index
            for column, label in enumerate(values):
                colour = FLUSHED if flushed and label else stage_colour(label)
                if colour:
                    cells[(index, column)] = colour
        self.table.load(table_rows, cell_colours=cells, muted=muted)
        self.table.setVerticalHeaderLabels(names)
        if snapshot.cycle and table_rows:
            # Follow the newest work: the current cycle's column, latest row.
            self.table.scrollToItem(self.table.item(latest, len(cycle_range) - 1))
