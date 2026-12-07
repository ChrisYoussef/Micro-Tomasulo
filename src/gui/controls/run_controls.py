"""Step / Run / Pause / Run-to-end / Reset toolbar and the cycle readout (Person 1).

The buttons only emit signals; the main window decides what they do. Call
``set_state`` after every change so only the buttons that make sense are enabled.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSpinBox, QWidget


class RunControls(QWidget):
    step_requested = Signal()
    run_requested = Signal()
    pause_requested = Signal()
    run_to_end_requested = Signal()
    reset_requested = Signal()
    speed_changed = Signal(int)  # milliseconds per cycle while running

    def __init__(self, interval_ms: int = 300) -> None:
        super().__init__()
        self.step_button = QPushButton("Step")
        self.run_button = QPushButton("Run")
        self.pause_button = QPushButton("Pause")
        self.finish_button = QPushButton("Run to end")
        self.reset_button = QPushButton("Reset")
        self.step_button.setToolTip("Advance one clock cycle (Space)")
        self.run_button.setToolTip("Step automatically at the chosen speed")
        self.finish_button.setToolTip("Run every remaining cycle at once")
        self.reset_button.setToolTip("Back to cycle 0 with the same program and configuration")
        self.step_button.setShortcut("Space")

        self.speed = QSpinBox()
        self.speed.setRange(20, 5000)
        self.speed.setSingleStep(50)
        self.speed.setSuffix(" ms/cycle")
        self.speed.setValue(interval_ms)
        self.speed.valueChanged.connect(self.speed_changed)

        self.status = QLabel("cycle 0")
        self.program_label = QLabel("no program loaded")
        self.program_label.setStyleSheet("color: gray;")

        self.step_button.clicked.connect(self.step_requested)
        self.run_button.clicked.connect(self.run_requested)
        self.pause_button.clicked.connect(self.pause_requested)
        self.finish_button.clicked.connect(self.run_to_end_requested)
        self.reset_button.clicked.connect(self.reset_requested)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in (
            self.step_button,
            self.run_button,
            self.pause_button,
            self.finish_button,
            self.reset_button,
            self.speed,
            self.status,
        ):
            layout.addWidget(widget)
        layout.addStretch(1)
        layout.addWidget(self.program_label)
        self.set_state(has_program=False, running=False, halted=True)

    def set_state(self, *, has_program: bool, running: bool, halted: bool) -> None:
        can_advance = has_program and not halted
        self.step_button.setEnabled(can_advance and not running)
        self.run_button.setEnabled(can_advance and not running)
        self.finish_button.setEnabled(can_advance and not running)
        self.pause_button.setEnabled(running)
        self.reset_button.setEnabled(has_program and not running)

    def set_status(self, cycle: int, mode: str, state: str) -> None:
        self.status.setText(f"cycle {cycle}  |  {mode}  |  {state}")

    def set_program_name(self, name: str, count: int) -> None:
        self.program_label.setText(f"{name}  ({count} instructions)")
