"""Every user-tunable parameter, validated before it reaches the engine (Person 1).

The spec's list of user inputs maps onto this panel as follows:

* execution latency of each instruction type -> "Execution latency"
* size of each reservation station / buffer  -> "Stations and buffers"
* total cache size, block size, hit latency,
  miss penalty                               -> "Cache"
* register values                            -> "Initial registers" tab

``build_config()`` returns a ``Config`` or raises ``ValueError`` listing every
problem; ``validate()`` returns the same list without raising, and
``check_program()`` adds the checks that depend on the loaded program (e.g. a
MUL.D with zero mul stations would stall forever).
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.engine import Config
from src.issue.issue_stage import Instruction

# (config key, label, opcodes it times)
LATENCIES = (
    ("add", "FP add / sub", "ADD.D, SUB.D"),
    ("mul", "FP multiply", "MUL.D"),
    ("DIV.D", "FP divide", "DIV.D"),
    ("int", "Integer", "ADDI, SUBI"),
    ("branch", "Branch", "BNE, BEQ"),
)
# (config key, label, opcodes that need it). Branches share the int stations.
STATIONS = (
    ("add", "FP add stations", ("ADD.D", "SUB.D")),
    ("mul", "FP mul stations", ("MUL.D", "DIV.D")),
    ("int", "Integer stations", ("ADDI", "SUBI", "BNE", "BEQ")),
    ("load", "Load buffers", ("L.D", "LD", "LW")),
    ("store", "Store buffers", ("S.D", "SD", "SW")),
)
ERROR_STYLE = "QSpinBox { background: #ffd6d6; }"


class ConfigPanel(QWidget):
    """Emits ``changed`` whenever the user edits any value."""

    changed = Signal()

    def __init__(self, config: Config | None = None) -> None:
        super().__init__()
        config = config or Config()
        self._base = config  # keeps values this panel does not show (e.g. load latency)
        self.latency_boxes: dict[str, QSpinBox] = {}
        self.station_boxes: dict[str, QSpinBox] = {}

        tabs = QTabWidget()
        tabs.addTab(self._build_machine_tab(config), "Machine")
        tabs.addTab(self._build_register_tab(config), "Initial registers")

        self.errors = QLabel()
        self.errors.setWordWrap(True)
        self.errors.setStyleSheet("color: #b00020;")
        self.errors.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(tabs)
        layout.addWidget(self.errors)
        self.set_config(config)
        self.changed.connect(self._show_errors)

    # --- construction -------------------------------------------------------

    def _build_machine_tab(self, config: Config) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        mode_group = QGroupBox("Architecture")
        mode_layout = QVBoxLayout(mode_group)
        self.tomasulo_mode = QRadioButton("Tomasulo (out-of-order)")
        self.pipeline_mode = QRadioButton("Regular pipeline (in-order, forwarding)")
        self._mode_buttons = QButtonGroup(self)
        for button in (self.tomasulo_mode, self.pipeline_mode):
            self._mode_buttons.addButton(button)
            mode_layout.addWidget(button)
            button.toggled.connect(self.changed)
        mode_hint = QLabel("Only one architecture runs at a time. Press Apply configuration "
                           "after switching.")
        mode_hint.setWordWrap(True)
        mode_hint.setStyleSheet("color: gray; font-weight: normal;")
        mode_layout.addWidget(mode_hint)
        layout.addWidget(mode_group)

        latency_group = QGroupBox("Execution latency (cycles)")
        latency_form = QFormLayout(latency_group)
        for key, label, opcodes in LATENCIES:
            box = self._spin(1, 100)
            box.setToolTip(opcodes)
            self.latency_boxes[key] = box
            latency_form.addRow(f"{label}  ({opcodes})", box)
        note = QLabel("Loads/stores take the cache hit latency, plus the miss penalty on a miss.")
        note.setWordWrap(True)
        note.setStyleSheet("color: gray;")
        latency_form.addRow(note)
        layout.addWidget(latency_group)

        station_group = QGroupBox("Stations and buffers (Tomasulo)")
        station_form = QFormLayout(station_group)
        for key, label, _ in STATIONS:
            box = self._spin(0, 32)
            self.station_boxes[key] = box
            station_form.addRow(label, box)
        layout.addWidget(station_group)

        cache_group = QGroupBox("Cache (fully associative, data only)")
        cache_form = QFormLayout(cache_group)
        self.cache_size = self._spin(1, 1 << 20)
        self.block_size = self._spin(1, 4096)
        self.hit_latency = self._spin(1, 100)
        self.miss_penalty = self._spin(0, 1000)
        self.memory_size = self._spin(8, 1 << 20)
        self.memory_ports = self._spin(1, 2)
        self.cache_summary = QLabel()
        self.cache_summary.setStyleSheet("color: gray;")
        cache_form.addRow("Cache size (bytes)", self.cache_size)
        cache_form.addRow("Block size (bytes)", self.block_size)
        cache_form.addRow("Hit latency (cycles)", self.hit_latency)
        cache_form.addRow("Miss penalty (cycles)", self.miss_penalty)
        cache_form.addRow(self.cache_summary)
        cache_form.addRow("Memory size (bytes)", self.memory_size)
        cache_form.addRow("Memory ops in parallel", self.memory_ports)
        self.memory_fill = QComboBox()
        self.memory_fill.addItem("doubles 1.0-10.0 (for L.D)", "double")
        self.memory_fill.addItem("integers 1-10 (for LD / LW)", "integer")
        self.memory_fill.currentIndexChanged.connect(self.changed)
        cache_form.addRow("Initial memory values", self.memory_fill)
        layout.addWidget(cache_group)
        layout.addStretch(1)
        return page

    def _build_register_tab(self, config: Config) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        hint = QLabel("Blank = 0. FP registers take decimals, integer registers whole numbers. "
                      "R0 is fixed at 0.")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        tables = QHBoxLayout()
        self.fp_table = self._register_table("F", config.fp_registers)
        self.int_table = self._register_table("R", config.int_registers)
        tables.addWidget(self.fp_table)
        tables.addWidget(self.int_table)
        layout.addLayout(tables)

        clear = QPushButton("Clear all registers")
        clear.clicked.connect(self.clear_registers)
        layout.addWidget(clear)
        return page

    def _register_table(self, prefix: str, count: int) -> QTableWidget:
        table = QTableWidget(count, 1)
        table.setHorizontalHeaderLabels(["FP value" if prefix == "F" else "Integer value"])
        table.setVerticalHeaderLabels([f"{prefix}{index}" for index in range(count)])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.itemChanged.connect(lambda _item: self.changed.emit())
        return table

    def _spin(self, low: int, high: int) -> QSpinBox:
        box = QSpinBox()
        box.setRange(low, high)
        box.valueChanged.connect(self.changed)
        return box

    # --- reading and writing values -----------------------------------------

    def set_config(self, config: Config) -> None:
        """Show ``config`` in the form (used at start-up and by tests)."""
        self._base = config
        for key, box in self.latency_boxes.items():
            # DIV.D falls back to the mul latency when it has no value of its own
            default = config.latencies.get("mul", 1) if key == "DIV.D" else 1
            box.setValue(config.latencies.get(key, default))
        for key, box in self.station_boxes.items():
            box.setValue(config.stations.get(key, 0))
        self.cache_size.setValue(config.cache_size)
        self.block_size.setValue(config.block_size)
        self.hit_latency.setValue(config.cache_hit_latency)
        self.miss_penalty.setValue(config.cache_miss_penalty)
        self.memory_size.setValue(config.memory_size)
        self.memory_ports.setValue(config.memory_ports)
        pipeline = config.architecture == "pipeline"
        (self.pipeline_mode if pipeline else self.tomasulo_mode).setChecked(True)
        self.memory_fill.setCurrentIndex(max(0, self.memory_fill.findData(config.memory_fill)))
        self._load_registers(config)
        self._show_errors()

    def _load_registers(self, config: Config) -> None:
        for table, values in ((self.fp_table, config.fp_initial_values),
                              (self.int_table, config.int_initial_values)):
            table.blockSignals(True)
            prefix = "F" if table is self.fp_table else "R"
            for row in range(table.rowCount()):
                value = values.get(f"{prefix}{row}", values.get(f"{prefix.lower()}{row}"))
                item = QTableWidgetItem("" if value in (None, 0) else str(value))
                if table is self.int_table and row == 0:
                    item = QTableWidgetItem("0")
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                table.setItem(row, 0, item)
            table.blockSignals(False)

    def clear_registers(self) -> None:
        for table in (self.fp_table, self.int_table):
            table.blockSignals(True)
            for row in range(table.rowCount()):
                if table is self.int_table and row == 0:
                    continue
                table.setItem(row, 0, QTableWidgetItem(""))
            table.blockSignals(False)
        self.changed.emit()

    def register_values(self) -> tuple[dict[str, float], dict[str, int], list[str]]:
        """Parse both register tables; returns (fp, int, errors)."""
        errors: list[str] = []
        fp: dict[str, float] = {}
        integer: dict[str, int] = {}
        for table, prefix in ((self.fp_table, "F"), (self.int_table, "R")):
            for row in range(table.rowCount()):
                item = table.item(row, 0)
                text = item.text().strip() if item else ""
                name = f"{prefix}{row}"
                bad = False
                if text:
                    try:
                        if prefix == "F":
                            fp[name] = float(text)
                        else:
                            integer[name] = int(text, 0)
                    except ValueError:
                        bad = True
                        kind = "a number" if prefix == "F" else "a whole number"
                        errors.append(f"{name} must be {kind}, got {text!r}")
                if item is not None:
                    item.setBackground(QColor("#ffd6d6") if bad else QColor(0, 0, 0, 0))
        integer.pop("R0", None)
        fp = {name: value for name, value in fp.items() if value != 0}
        integer = {name: value for name, value in integer.items() if value != 0}
        return fp, integer, errors

    # --- validation ---------------------------------------------------------

    def validate(self) -> list[str]:
        """Every problem with the current form, as user-facing sentences."""
        errors: list[str] = []
        flagged: set[QSpinBox] = set()

        cache, block = self.cache_size.value(), self.block_size.value()
        if block & (block - 1):
            errors.append(f"Block size must be a power of two (got {block}) so an address "
                          "splits cleanly into block number and offset")
            flagged.add(self.block_size)
        if block > cache:
            errors.append(f"Block size ({block}) cannot be larger than the cache ({cache})")
            flagged.update((self.block_size, self.cache_size))
        elif cache % block:
            errors.append(f"Cache size ({cache}) must be a whole number of {block}-byte blocks")
            flagged.add(self.cache_size)
        if self.memory_size.value() % block:
            errors.append(f"Memory size ({self.memory_size.value()}) must be a whole number "
                          f"of {block}-byte blocks")
            flagged.add(self.memory_size)
        if self.memory_size.value() < cache:
            errors.append("Memory cannot be smaller than the cache")
            flagged.add(self.memory_size)

        *_, register_errors = self.register_values()
        errors += register_errors

        for box in (self.cache_size, self.block_size, self.memory_size):
            box.setStyleSheet(ERROR_STYLE if box in flagged else "")
        if not errors:
            try:
                self._make_config()
            except ValueError as exc:  # Config's own checks, as a last line of defence
                errors.append(str(exc))
        return errors

    def check_program(self, program: Sequence[Instruction]) -> list[str]:
        """Problems that only show up with a given program loaded."""
        errors: list[str] = []
        if self.pipeline_mode.isChecked():
            return errors  # the regular pipeline has no stations or buffers
        used = {instruction.opcode.upper() for instruction in program}
        for key, label, opcodes in STATIONS:
            needed = sorted(used.intersection(opcodes))
            if needed and self.station_boxes[key].value() == 0:
                errors.append(f"The program uses {', '.join(needed)} but {label.lower()} is 0")
        return errors

    def build_config(self) -> Config:
        errors = self.validate()
        if errors:
            raise ValueError("\n".join(errors))
        return self._make_config()

    def _make_config(self) -> Config:
        fp, integer, _ = self.register_values()
        latencies = dict(self._base.latencies)
        latencies.update({key: box.value() for key, box in self.latency_boxes.items()})
        if latencies.get("DIV.D") == latencies.get("mul") and "DIV.D" not in self._base.latencies:
            del latencies["DIV.D"]  # same as mul: keep the config as it was
        return Config(
            latencies=latencies,
            stations={key: box.value() for key, box in self.station_boxes.items()},
            cache_size=self.cache_size.value(),
            block_size=self.block_size.value(),
            cache_hit_latency=self.hit_latency.value(),
            cache_miss_penalty=self.miss_penalty.value(),
            cache_write_policy=self._base.cache_write_policy,
            memory_size=self.memory_size.value(),
            memory_ports=self.memory_ports.value(),
            in_order=self._base.in_order,
            architecture="pipeline" if self.pipeline_mode.isChecked() else "tomasulo",
            memory_fill=self.memory_fill.currentData(),
            fp_registers=self._base.fp_registers,
            int_registers=self._base.int_registers,
            fp_initial_values=fp,
            int_initial_values=integer,
        )

    def _show_errors(self) -> None:
        cache, block = self.cache_size.value(), self.block_size.value()
        if block and cache % block == 0:
            self.cache_summary.setText(f"= {cache // block} blocks of {block} bytes")
        else:
            self.cache_summary.setText("")
        errors = self.validate()
        self.errors.setText("\n".join(f"• {error}" for error in errors))
        self.errors.setVisible(bool(errors))
