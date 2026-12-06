"""Light and dark themes for the desktop interface."""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

_TOKENS = {
    "light": {
        "window": "#f4f6f8",
        "base": "#ffffff",
        "text": "#1b1f24",
        "muted": "#5b6470",
        "border": "#d5dae1",
        "accent": "#0969da",
        "danger": "#cf222e",
    },
    "dark": {
        "window": "#0d1117",
        "base": "#161b22",
        "text": "#e6edf3",
        "muted": "#8b949e",
        "border": "#30363d",
        "accent": "#2f81f7",
        "danger": "#f85149",
    },
}


def tokens(dark: bool) -> dict[str, str]:
    return _TOKENS["dark" if dark else "light"]


def apply_theme(app: QApplication, dark: bool) -> None:
    palette_tokens = tokens(dark)
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(palette_tokens["window"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(palette_tokens["text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(palette_tokens["base"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(palette_tokens["window"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(palette_tokens["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(palette_tokens["base"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(palette_tokens["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(palette_tokens["accent"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(palette_tokens["muted"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(palette_tokens["base"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(palette_tokens["text"]))
    app.setPalette(palette)

    accent = palette_tokens["accent"]
    window = palette_tokens["window"]
    base = palette_tokens["base"]
    text = palette_tokens["text"]
    muted = palette_tokens["muted"]
    border = palette_tokens["border"]
    app.setStyleSheet(
        f"""
        QWidget {{ background: {window}; color: {text}; font-size: 13px; }}
        QMainWindow, QDialog {{ background: {window}; }}
        QTabWidget::pane {{ border: 1px solid {border}; border-radius: 6px; }}
        QTabBar::tab {{ padding: 8px 14px; color: {muted}; }}
        QTabBar::tab:selected {{ color: {accent}; border-bottom: 2px solid {accent}; }}
        QGroupBox {{
            border: 1px solid {border}; border-radius: 6px;
            margin-top: 12px; padding: 10px;
        }}
        QGroupBox::title {{
            subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {muted};
        }}
        QPushButton {{
            background: {base}; border: 1px solid {border};
            border-radius: 4px; padding: 6px 12px;
        }}
        QPushButton:hover {{ border-color: {accent}; }}
        QPushButton:checked {{ border-color: {accent}; color: {accent}; }}
        QPushButton:disabled {{ color: {muted}; }}
        QComboBox, QSpinBox, QDoubleSpinBox {{
            background: {base}; border: 1px solid {border};
            border-radius: 4px; padding: 4px 6px; min-height: 20px;
        }}
        QComboBox QAbstractItemView {{ background: {base}; color: {text}; }}
        QSlider::groove:horizontal {{
            height: 4px; background: {border}; border-radius: 2px;
        }}
        QSlider::handle:horizontal {{
            width: 14px; margin: -5px 0; border-radius: 7px; background: {accent};
        }}
        QPlainTextEdit, QTextEdit {{
            background: {base}; border: 1px solid {border}; border-radius: 4px;
        }}
        QProgressBar {{
            border: 1px solid {border}; border-radius: 4px;
            background: {base}; text-align: center;
        }}
        QProgressBar::chunk {{ background: {accent}; border-radius: 3px; }}
        QStatusBar {{ color: {muted}; }}
        """
    )
