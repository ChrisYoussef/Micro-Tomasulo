"""Simulator window: configuration on the left, snapshot panels in tabs."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QFileDialog,
    QGridLayout,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.engine import Snapshot, TomasuloEngine

from .controls import ConfigPanel, RunControls
from .mock_engine import DEMO_PROGRAM, demo_config
from .report import build_report
from .views import (
    CachePanel,
    LoadBufferPanel,
    MemoryPanel,
    PredictorPanel,
    QueuePanel,
    RegisterPanel,
    StationPanel,
    StatsPanel,
    StoreBufferPanel,
    TimingPanel,
)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Tomasulo simulator")
        self.resize(1500, 900)

        self.config = demo_config()
        self.engine = TomasuloEngine(self.config)
        self.engine.load_program(DEMO_PROGRAM)
        self.program = list(DEMO_PROGRAM)

        self.config_panel = ConfigPanel(self.config)
        self.run_controls = RunControls()
        self.run_controls.step_requested.connect(self.step)
        self.run_controls.run_requested.connect(self.start_run)
        self.run_controls.pause_requested.connect(self.pause)
        self.run_controls.reset_requested.connect(self.reset)

        dock = QDockWidget("Configuration", self)
        dock_body = QWidget()
        dock_layout = QVBoxLayout(dock_body)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.config_panel)
        dock_layout.addWidget(scroll)
        for caption, slot in (
            ("Apply configuration", self.apply_config),
            ("Load program...", self.load_program),
            ("Export report...", self.export_report),
        ):
            button = QPushButton(caption)
            button.clicked.connect(slot)
            dock_layout.addWidget(button)
        dock.setWidget(dock_body)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)

        self.queue = QueuePanel()
        self.stations = StationPanel()
        self.load_buffers = LoadBufferPanel()
        self.store_buffers = StoreBufferPanel()
        self.registers = RegisterPanel()
        self.cache = CachePanel()
        self.memory = MemoryPanel()
        self.predictor = PredictorPanel()
        self.stats = StatsPanel()
        self.timing = TimingPanel()

        tabs = QTabWidget()
        tabs.addTab(self._grid([(self.queue, 0, 0, 1, 2), (self.stations, 1, 0, 1, 2),
                                (self.load_buffers, 2, 0), (self.store_buffers, 2, 1)]), "Execution")
        tabs.addTab(self._grid([(self.registers, 0, 0, 1, 1)]), "Registers")
        tabs.addTab(self._grid([(self.memory, 0, 0), (self.cache, 0, 1), (self.stats, 1, 0),
                                (self.predictor, 1, 1)]), "Memory & cache")
        tabs.addTab(self._grid([(self.timing, 0, 0, 1, 2), (self.stats, 1, 0),
                                (self.predictor, 1, 1)]), "Timing")
        self.tabs = tabs
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self.run_controls)
        layout.addWidget(tabs)
        self.setCentralWidget(central)

        self.timer = QTimer(self)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.step)
        self.refresh(self.engine.snapshot())

    def _panels(self) -> tuple:
        return (
            self.queue, self.stations, self.load_buffers, self.store_buffers,
            self.registers, self.cache, self.memory, self.predictor,
            self.stats, self.timing,
        )

    @staticmethod
    def _grid(widgets: list[tuple[QWidget, int, int, int, int]]) -> QWidget:
        page = QWidget()
        layout = QGridLayout(page)
        for widget, row, column, *span in widgets:
            row_span, column_span = (span + [1, 1])[:2]
            layout.addWidget(widget, row, column, row_span, column_span)
        return page

    def refresh(self, snapshot: Snapshot) -> None:
        for panel in self._panels():
            panel.update_snapshot(snapshot)
        state = "halted" if snapshot.halted else "running"
        self.run_controls.status.setText(
            f"cycle {snapshot.cycle}  |  {snapshot.mode}  |  {state}"
        )

    def step(self) -> None:
        if self.engine.halted:
            self.pause()
            return
        snapshot = self.engine.step()
        self.refresh(snapshot)
        if snapshot.halted:
            self.pause()

    def start_run(self) -> None:
        if not self.engine.halted:
            self.timer.start()

    def pause(self) -> None:
        self.timer.stop()

    def reset(self) -> None:
        self.pause()
        self.engine.reset()
        self.refresh(self.engine.snapshot())

    def apply_config(self) -> None:
        try:
            config = self.config_panel.build_config()
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid configuration", str(exc))
            return
        self.config = config
        self.engine = TomasuloEngine(config)
        self.engine.load_program(self.program)
        self.refresh(self.engine.snapshot())

    def load_program(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Load assembly program", "programs", "Assembly (*.asm *.s);;All files (*)"
        )
        if not path:
            return
        try:
            instructions = _parse(path)
        except (ImportError, RuntimeError, OSError, ValueError) as exc:
            QMessageBox.warning(self, "Cannot load program", str(exc))
            return
        self.program = list(instructions)
        self.engine = TomasuloEngine(self.config)
        self.engine.load_program(self.program)
        self.refresh(self.engine.snapshot())

    def export_report(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save report", "report.txt", "Text (*.txt)")
        if not path:
            return
        snapshot = self.engine.snapshot()
        Path(path).write_text(build_report(self.config, snapshot), encoding="utf-8")


def _parse(path: str):
    """Person 1 owns the parser; this only calls it if it exists."""
    from src.parser import parser as parser_module

    function = getattr(parser_module, "parse_file", None) or getattr(
        parser_module, "parse", None
    )
    if function is None:
        raise RuntimeError("Parser not implemented yet (Person 1)")
    return function(path)


def main() -> int:
    application = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
