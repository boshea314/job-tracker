"""Text colors that stay readable in both light and dark desktop themes."""

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

# (light theme, dark theme)
TONES = {
    "ok": ("#1b6e2a", "#8fdc99"),
    "warn": ("#8a5a00", "#f3c069"),
    "error": ("#a01818", "#ff9a90"),
    "muted": ("#555555", "#b4b4b4"),
}
ON_FILL = QColor("#1a1a1a")  # text on the pale status fills, whatever the theme


def is_dark() -> bool:
    app = QApplication.instance()
    palette = app.palette() if app else QPalette()
    return palette.color(QPalette.ColorRole.Window).lightness() < 128


def tone(name: str) -> str:
    light, dark = TONES[name]
    return dark if is_dark() else light
