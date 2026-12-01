"""One labeled image pane styled as a Platform WINDOWS cell."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QResizeEvent
from PySide6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget


class FeedCanvas(QWidget):
    """Paint one camera frame scaled to the tile.

    QLabel pixmaps of Format_RGB888 and Format_Grayscale8 drop most of the
    picture on Windows, which leaves a blank tile or a few faint lines.
    Format_RGB32 drawn in paintEvent keeps every pixel and follows the tile size.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("feedCanvas")
        self.setMinimumSize(160, 120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._image: QImage | None = None
        self._scaled: QImage | None = None
        self._scaled_for: tuple[int, int] | None = None

    def set_frame(self, image: QImage) -> None:
        converted = image.convertToFormat(QImage.Format.Format_RGB32)
        self._image = converted.copy()
        self._scaled = None
        self._scaled_for = None
        self.update()

    def clear_frame(self) -> None:
        self._image = None
        self._scaled = None
        self._scaled_for = None
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(4, 12, 24))
        if self._image is None or self._image.isNull():
            self._draw_placeholder(painter)
            painter.end()
            return
        target = self.rect().adjusted(4, 4, -4, -4)
        if target.width() < 2 or target.height() < 2:
            painter.end()
            return
        key = (target.width(), target.height())
        if self._scaled is None or self._scaled_for != key:
            self._scaled = self._image.scaled(
                target.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._scaled_for = key
        scaled = self._scaled
        x = target.x() + (target.width() - scaled.width()) // 2
        y = target.y() + (target.height() - scaled.height()) // 2
        painter.drawImage(x, y, scaled)
        painter.end()

    def _draw_placeholder(self, painter: QPainter) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(90, 168, 255))
        pen.setWidth(2)
        painter.setPen(pen)
        cx = self.width() // 2
        cy = self.height() // 2
        body_w = max(min(self.width(), self.height()) // 5, 18)
        body_h = max(body_w // 2, 12)
        painter.drawRoundedRect(cx - body_w, cy - body_h // 2, body_w * 2, body_h, 6, 6)
        lens = max(body_h // 2, 8)
        painter.drawEllipse(cx - lens // 2, cy - lens // 2, lens, lens)


class FeedTile(QWidget):
    """Compact camera viewport with a name, the picture, and a status line."""

    def __init__(self, label: str, index: int = 1, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._label = label
        self._index = index
        self.setObjectName("viewerCardHost")
        self.setMinimumSize(180, 140)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._frame = QWidget()
        self._frame.setObjectName("viewerCard")

        self._caption = QLabel(label)
        self._caption.setObjectName("feedCaption")
        self._caption.setWordWrap(True)
        self._caption.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        self._view = FeedCanvas()
        self._view.setToolTip(label)

        self._state = QLabel("no image yet")
        self._state.setObjectName("mutedLabel")
        self._state.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        inner = QVBoxLayout(self._frame)
        inner.setContentsMargins(8, 6, 8, 6)
        inner.setSpacing(4)
        inner.addWidget(self._caption)
        inner.addWidget(self._view, 1)
        inner.addWidget(self._state)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._frame)

    @property
    def label(self) -> str:
        return self._label

    def set_detail(self, text: str) -> None:
        tip = f"{self._label} · {text}" if text else self._label
        self._view.setToolTip(tip)
        self._caption.setToolTip(tip)
        if text:
            self._state.setText(text)

    def show_frame(self, image: QImage) -> None:
        self._view.set_frame(image)
        if self._state.text() in ("", "no image yet"):
            self._state.setText("receiving")

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._view.update()
