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

from src.engine import Snapshot, create_engine
from src.parser import ParseError, parse_program_file

from .controls import ConfigPanel, RunControls
from .mock_engine import DEMO_PROGRAM, demo_config
from .report import build_report
from .views import (
    CachePanel,
    LoadBufferPanel,
    MemoryPanel,
    PipelinePanel,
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
        self.engine = create_engine(self.config)
        self.engine.load_program(DEMO_PROGRAM)
        self.program = list(DEMO_PROGRAM)

        self.config_panel = ConfigPanel(self.config)
        self.config_panel.changed.connect(self._config_edited)
        self.run_controls = RunControls()
        self.run_controls.step_requested.connect(self.step)
        self.run_controls.run_requested.connect(self.start_run)
        self.run_controls.pause_requested.connect(self.pause)
        self.run_controls.run_to_end_requested.connect(self.run_to_end)
        self.run_controls.reset_requested.connect(self.reset)
        self.run_controls.speed_changed.connect(lambda ms: self.timer.setInterval(ms))
        self.run_controls.set_program_name("built-in demo", len(self.program))

        dock = QDockWidget("Configuration", self)
        dock_body = QWidget()
        dock_layout = QVBoxLayout(dock_body)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.config_panel)
        dock_layout.addWidget(scroll)
        self.buttons: dict[str, QPushButton] = {}
        for caption, slot in (
            ("Apply configuration", self.apply_config),
            ("Load program...", self.load_program),
            ("Export report...", self.export_report),
        ):
            button = QPushButton(caption)
            button.clicked.connect(slot)
            dock_layout.addWidget(button)
            self.buttons[caption] = button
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
        self.pipeline = PipelinePanel()

        tabs = QTabWidget()
        tabs.addTab(self._grid([(self.queue, 0, 0, 1, 2), (self.stations, 1, 0, 1, 2),
                                (self.load_buffers, 2, 0), (self.store_buffers, 2, 1)]), "Execution")
        tabs.addTab(self._grid([(self.registers, 0, 0, 1, 1)]), "Registers")
        tabs.addTab(self._grid([(self.memory, 0, 0), (self.cache, 0, 1), (self.stats, 1, 0),
                                (self.predictor, 1, 1)]), "Memory && cache")
        tabs.addTab(self._grid([(self.timing, 0, 0, 1, 2), (self.stats, 1, 0),
                                (self.predictor, 1, 1)]), "Timing")
        # Regular pipeline: the Tutorial 2 style timing table (one column per cycle).
        tabs.addTab(self._grid([(self.pipeline, 0, 0, 1, 2), (self.stats, 1, 0),
                                (self.predictor, 1, 1)]), "Pipeline timing")
        self.tabs = tabs
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self.run_controls)
        layout.addWidget(tabs)
        self.setCentralWidget(central)

        self.timer = QTimer(self)
        self.timer.setInterval(self.run_controls.speed.value())
        self.timer.timeout.connect(self.step)
        self.refresh(self.engine.snapshot())

    def _panels(self) -> tuple:
        return (
            self.queue, self.stations, self.load_buffers, self.store_buffers,
            self.registers, self.cache, self.memory, self.predictor,
            self.stats, self.timing, self.pipeline,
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
        self._show_tabs_for(snapshot.mode)
        if snapshot.note:
            state = f"stopped: {snapshot.note}"
        elif snapshot.halted:
            state = "finished" if snapshot.cycle else "empty program"
        else:
            state = "ready" if snapshot.cycle == 0 else "running"
        self.run_controls.set_status(snapshot.cycle, snapshot.mode, state)
        self._update_buttons()

    def _show_tabs_for(self, mode: str) -> None:
        """Only the active architecture's views: stations/buffers or the pipeline table."""
        pipeline = mode == "pipeline"
        for index in range(self.tabs.count()):
            name = self.tabs.tabText(index)
            if name in ("Execution", "Timing"):
                self.tabs.setTabVisible(index, not pipeline)
            elif name == "Pipeline timing":
                self.tabs.setTabVisible(index, pipeline)

    def _update_buttons(self) -> None:
        self.run_controls.set_state(
            has_program=bool(self.program),
            running=self.timer.isActive(),
            halted=self.engine.halted,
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
            self._update_buttons()

    def pause(self) -> None:
        self.timer.stop()
        self._update_buttons()

    def run_to_end(self) -> None:
        self.pause()
        self.refresh(self.engine.run())

    def reset(self) -> None:
        self.pause()
        self.engine.reset()
        self.refresh(self.engine.snapshot())

    def _config_edited(self) -> None:
        self.buttons["Apply configuration"].setText("Apply configuration *")

    def apply_config(self) -> bool:
        """Validate the form and restart the loaded program with it."""
        try:
            config = self.config_panel.build_config()
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid configuration", str(exc))
            return False
        problems = self.config_panel.check_program(self.program)
        if problems:
            QMessageBox.warning(self, "Configuration does not fit the program", "\n".join(problems))
            return False
        self.pause()
        self.config = config
        self.engine = create_engine(config)
        self.engine.load_program(self.program)
        self.buttons["Apply configuration"].setText("Apply configuration")
        self.refresh(self.engine.snapshot())
        return True

    def load_program(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Load assembly program", "programs", "Assembly (*.asm *.s *.txt);;All files (*)"
        )
        if path:
            self.open_program(path)

    def open_program(self, path: str | Path) -> bool:
        """Parse ``path`` and restart the engine on it; errors go to a dialog."""
        try:
            program = parse_program_file(path, register_count=self.config.fp_registers)
        except ParseError as exc:
            QMessageBox.warning(self, "Syntax error", f"{Path(path).name}, {exc}")
            return False
        except (OSError, UnicodeDecodeError) as exc:
            QMessageBox.warning(self, "Cannot read file", str(exc))
            return False
        problems = self.config_panel.check_program(program.instructions)
        if problems:
            QMessageBox.warning(
                self, "Configuration does not fit the program",
                "\n".join(problems) + "\n\nChange the sizes and press Apply configuration.",
            )
        self.pause()
        self.program = program.instructions
        self.engine = create_engine(self.config)
        self.engine.load_program(self.program)
        self.run_controls.set_program_name(Path(path).name, len(program))
        self.refresh(self.engine.snapshot())
        return True

    def export_report(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save report", "report.txt", "Text (*.txt)")
        if not path:
            return
        snapshot = self.engine.snapshot()
        Path(path).write_text(build_report(self.config, snapshot), encoding="utf-8")


def main() -> int:
    application = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
