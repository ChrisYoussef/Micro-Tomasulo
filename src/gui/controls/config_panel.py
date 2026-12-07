"""All user-tunable parameters, with the ranges the spec allows."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.engine import Config

LATENCIES = ("add", "mul", "int", "load", "store", "branch")
STATIONS = ("add", "mul", "int", "load", "store", "branch")


class ConfigPanel(QWidget):
    def __init__(self, config: Config) -> None:
        super().__init__()
        self.latency_boxes: dict[str, QSpinBox] = {}
        self.station_boxes: dict[str, QSpinBox] = {}

        layout = QVBoxLayout(self)

        latency_group = QGroupBox("Execution latency (cycles)")
        latency_form = QFormLayout(latency_group)
        for name in LATENCIES:
            box = _spin(1, 100, config.latencies.get(name, 1))
            self.latency_boxes[name] = box
            latency_form.addRow(name, box)
        layout.addWidget(latency_group)

        station_group = QGroupBox("Station / buffer sizes")
        station_form = QFormLayout(station_group)
        for name in STATIONS:
            box = _spin(0, 64, config.stations.get(name, 0))
            self.station_boxes[name] = box
            station_form.addRow(name, box)
        layout.addWidget(station_group)

        cache_group = QGroupBox("Cache and memory")
        cache_form = QFormLayout(cache_group)
        self.cache_size = _spin(8, 65536, config.cache_size, step=8)
        self.block_size = _spin(4, 1024, config.block_size, step=4)
        self.hit_latency = _spin(1, 100, config.cache_hit_latency)
        self.miss_penalty = _spin(0, 1000, config.cache_miss_penalty)
        self.memory_size = _spin(64, 65536, config.memory_size, step=64)
        self.memory_ports = _spin(1, 2, config.memory_ports)
        self.branch_entries = _spin(1, 1024, config.branch_entries)
        cache_form.addRow("Cache size (bytes)", self.cache_size)
        cache_form.addRow("Block size (bytes)", self.block_size)
        cache_form.addRow("Hit latency", self.hit_latency)
        cache_form.addRow("Miss penalty", self.miss_penalty)
        cache_form.addRow("Memory size (bytes)", self.memory_size)
        cache_form.addRow("Memory ports", self.memory_ports)
        cache_form.addRow("Branch entries", self.branch_entries)
        layout.addWidget(cache_group)

        self.in_order = QCheckBox("In-order issue (one instruction at a time)")
        self.in_order.setChecked(config.in_order)
        layout.addWidget(self.in_order)
        layout.addStretch(1)

    def build_config(self) -> Config:
        return Config(
            latencies={name: box.value() for name, box in self.latency_boxes.items()},
            stations={name: box.value() for name, box in self.station_boxes.items()},
            cache_size=self.cache_size.value(),
            block_size=self.block_size.value(),
            cache_hit_latency=self.hit_latency.value(),
            cache_miss_penalty=self.miss_penalty.value(),
            memory_size=self.memory_size.value(),
            memory_ports=self.memory_ports.value(),
            branch_entries=self.branch_entries.value(),
            in_order=self.in_order.isChecked(),
        )


def _spin(low: int, high: int, value: int, *, step: int = 1) -> QSpinBox:
    box = QSpinBox()
    box.setRange(low, high)
    box.setSingleStep(step)
    box.setValue(value)
    return box
