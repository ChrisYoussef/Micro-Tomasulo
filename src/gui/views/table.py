"""Small table helper shared by every read-only panel."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
)

from src.gui.theme import MUTED_TEXT


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.4g}"
    return str(value)


class Table(QTableWidget):
    def __init__(self, headers: list[str]) -> None:
        super().__init__(0, len(headers))
        self.setHorizontalHeaderLabels(headers)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(24)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def load(
        self,
        rows: list[list[object]],
        *,
        row_colours: list[str | None] | None = None,
        cell_colours: dict[tuple[int, int], str] | None = None,
        muted: set[int] | None = None,
        bold: set[tuple[int, int]] | None = None,
        tooltips: list[str | None] | None = None,
    ) -> None:
        """Fill the table. Optional styling: a background per row or per cell,
        grey text for ``muted`` rows, bold cells, and a tooltip per row."""
        cell_colours = cell_colours or {}
        muted = muted or set()
        bold = bold or set()
        self.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            row_colour = row_colours[row_index] if row_colours else None
            tip = tooltips[row_index] if tooltips else None
            for column, value in enumerate(row):
                item = QTableWidgetItem(_cell(value))
                colour = cell_colours.get((row_index, column), row_colour)
                if colour:
                    item.setBackground(QBrush(QColor(colour)))
                if row_index in muted:
                    item.setForeground(QBrush(QColor(MUTED_TEXT)))
                if (row_index, column) in bold:
                    font = QFont(item.font())
                    font.setBold(True)
                    item.setFont(font)
                if tip:
                    item.setToolTip(tip)
                self.setItem(row_index, column, item)
