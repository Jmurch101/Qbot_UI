"""Camera tiles paint the received frame instead of a blank pixmap."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class FeedTilePaintTest(unittest.TestCase):
    def test_rgb888_frame_fills_the_tile(self) -> None:
        try:
            from PySide6.QtGui import QColor, QImage
            from PySide6.QtWidgets import QApplication
        except Exception as exc:
            self.skipTest(f"Qt unavailable: {exc}")
        app = QApplication.instance() or QApplication([])
        if app.platformName() != "offscreen":
            self.skipTest(f"Qt platform is {app.platformName()!r}, not offscreen")

        from qbotui.feed_tile import FeedTile

        tile = FeedTile("RealSense RGB Image")
        tile.resize(480, 360)
        frame = QImage(320, 240, QImage.Format.Format_RGB888)
        frame.fill(QColor(220, 20, 30))
        tile.show_frame(frame)

        buffer = QImage(tile.size(), QImage.Format.Format_RGB32)
        buffer.fill(QColor(0, 0, 0))
        tile.render(buffer)

        center = buffer.pixelColor(buffer.width() // 2, buffer.height() // 2)
        self.assertGreater(center.red(), 180)
        self.assertLess(center.green(), 80)
        self.assertLess(center.blue(), 80)
