"""ISL mark shown in the window headers."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel, QWidget

_LOGO = Path(__file__).resolve().parent / "assets" / "isl_logo.png"


def isl_logo(height: int = 56, parent: QWidget | None = None) -> QLabel:
    """Wide ISL logo, scaled to the header and kept transparent."""
    label = QLabel(parent)
    label.setObjectName("islLogo")
    pixmap = QPixmap(str(_LOGO))
    if pixmap.isNull():
        label.setText("ISL")
        return label
    scaled = pixmap.scaledToHeight(height, Qt.TransformationMode.SmoothTransformation)
    label.setPixmap(scaled)
    label.setFixedSize(scaled.size())
    return label
