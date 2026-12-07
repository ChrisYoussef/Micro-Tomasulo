"""Step / run / pause / reset controls and the cycle readout."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget


class RunControls(QWidget):
    step_requested = Signal()
    run_requested = Signal()
    pause_requested = Signal()
    reset_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.status = QLabel("cycle 0")
        self.step_button = QPushButton("Step")
        self.run_button = QPushButton("Run")
        self.pause_button = QPushButton("Pause")
        self.reset_button = QPushButton("Reset")
        self.step_button.clicked.connect(self.step_requested)
        self.run_button.clicked.connect(self.run_requested)
        self.pause_button.clicked.connect(self.pause_requested)
        self.reset_button.clicked.connect(self.reset_requested)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in (
            self.step_button,
            self.run_button,
            self.pause_button,
            self.reset_button,
            self.status,
        ):
            layout.addWidget(widget)
