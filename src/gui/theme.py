"""Colours, the application style sheet and small helpers for legends and chips.

Display only: nothing here changes what the simulator does.
"""

from __future__ import annotations

# State colours (backgrounds), reused by every panel so a colour always means
# the same thing.
FREE = None
WAITING = "#fff3cd"  # waiting for an operand / address / the memory port
EXECUTING = "#d6e9ff"  # counting down its latency / accessing the cache
DONE = "#d9f2dc"  # finished: result ready or written
FLUSHED = "#eeeeee"  # removed by a branch mispredict
HIGHLIGHT = "#ffe8a3"
MUTED_TEXT = "#9aa0a6"
ACCENT = "#2563eb"

# Pipeline timing table: one colour per kind of stage.
STAGE_COLOURS = {
    "IF": "#e4e7ff",
    "ID": "#efe4ff",
    "EX": "#d6e9ff",
    "FP": "#cdf3f5",  # A1.., M1.., DIV1..
    "MEM": "#fff0c2",
    "WB": "#d9f2dc",
    "s": "#ffd9d9",
}


def stage_colour(label: str) -> str | None:
    if not label:
        return None
    if label == "s":
        return STAGE_COLOURS["s"]
    if label in ("IF", "ID", "WB"):
        return STAGE_COLOURS[label]
    if label.startswith("MEM"):
        return STAGE_COLOURS["MEM"]
    if label.startswith("EX"):
        return STAGE_COLOURS["EX"]
    return STAGE_COLOURS["FP"]


def chip(text: str, background: str, colour: str = "#1f2937") -> str:
    """A small rounded label, as rich text."""
    return (
        f"<span style='background:{background}; color:{colour}; "
        f"padding:2px 8px; border-radius:8px;'>&nbsp;{text}&nbsp;</span>"
    )


def legend(items: list[tuple[str, str | None]]) -> str:
    """Rich-text legend: a coloured square and a word for every (text, colour)."""
    parts = []
    for text, colour in items:
        swatch = colour or "#ffffff"
        parts.append(
            f"<span style='background:{swatch}; border:1px solid #b8bcc4;'>"
            f"&nbsp;&nbsp;&nbsp;&nbsp;</span>&nbsp;{text}"
        )
    return "&nbsp;&nbsp;&nbsp;".join(parts)


STYLE_SHEET = f"""
QMainWindow, QWidget {{
    font-family: 'Segoe UI', 'Helvetica Neue', Arial, sans-serif;
    font-size: 10pt;
    color: #1f2937;
}}
QMainWindow {{ background: #f4f6f9; }}
QFrame#card {{
    background: #ffffff;
    border: 1px solid #dde1e7;
    border-radius: 8px;
}}
QLabel#cardTitle {{ font-size: 11pt; font-weight: 600; color: #111827; }}
QLabel#cardHint {{ color: #6b7280; }}
QLabel#cdbBanner {{
    background: #eef4ff;
    border: 1px solid #c7d7fe;
    border-radius: 6px;
    padding: 6px 10px;
}}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{
    background: #e5e7eb;
    color: #374151;
    padding: 7px 16px;
    margin-right: 3px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}}
QTabBar::tab:selected {{ background: #ffffff; color: {ACCENT}; font-weight: 600; }}
QPushButton {{
    background: #ffffff;
    border: 1px solid #c9ced6;
    border-radius: 6px;
    padding: 6px 14px;
}}
QPushButton:hover {{ background: #f0f4ff; border-color: {ACCENT}; }}
QPushButton:disabled {{ color: #a3a8b0; background: #f3f4f6; border-color: #e1e4e8; }}
QPushButton#primary {{ background: {ACCENT}; color: white; border-color: {ACCENT}; font-weight: 600; }}
QPushButton#primary:hover {{ background: #1d4ed8; }}
QPushButton#primary:disabled {{ background: #9db7f5; border-color: #9db7f5; }}
QGroupBox {{
    font-weight: 600;
    border: 1px solid #dde1e7;
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 8px;
    background: #ffffff;
}}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #374151; }}
QTableWidget {{
    background: #ffffff;
    gridline-color: #e5e7eb;
    border: 1px solid #e5e7eb;
    border-radius: 4px;
}}
QHeaderView::section {{
    background: #f3f4f6;
    color: #374151;
    font-weight: 600;
    border: none;
    border-right: 1px solid #e5e7eb;
    border-bottom: 1px solid #d1d5db;
    padding: 4px 6px;
}}
QDockWidget::title {{ background: #e5e7eb; padding: 6px; font-weight: 600; }}
QSpinBox, QComboBox {{ padding: 2px 4px; }}
"""
