"""Task views: kinematics scopes, line binary, and object-detection plots."""

from __future__ import annotations

import unittest

import numpy as np
from PySide6.QtGui import QImage

from qbotui.contract import ProbeContract
from qbotui.frame_codec import FrameCodec


def _scope_packet(time_s: float, *signals: float) -> bytes:
    return np.asarray([time_s, *signals], dtype="<f8").tobytes()


class LabViewTest(unittest.TestCase):
    def test_motor_scope_draws_a_trace(self) -> None:
        codec = FrameCodec()
        first = _scope_packet(0.0, 0.0, 0.0, 0.0, 0.0)
        codec.present(ProbeContract.MOTOR_SCOPE, first)
        second = _scope_packet(1.0, 1.5, -0.4, 1.2, -0.2)
        presented = codec.present(ProbeContract.MOTOR_SCOPE, second)
        self.assertEqual(presented.image.format(), QImage.Format.Format_RGB888)
        self.assertEqual(presented.image.height(), 360)
        self.assertIn("Left cmd", presented.detail)
        self.assertIn("1.50", presented.detail)
        bright = 0
        for y in range(40, 330, 3):
            for x in range(60, 700, 3):
                color = presented.image.pixelColor(x, y)
                if color.red() > 140 or color.green() > 140:
                    bright += 1
        self.assertGreater(bright, 8)

    def test_scope_resets_when_time_rewinds(self) -> None:
        codec = FrameCodec()
        codec.present(ProbeContract.BODY_SCOPE, _scope_packet(5.0, 1.0, 0.0, 0.2))
        presented = codec.present(ProbeContract.BODY_SCOPE, _scope_packet(0.1, 0.0, 0.5, 0.0))
        self.assertIn("Turn", presented.detail)
        self.assertIn("0.50", presented.detail)

    def test_binary_line_is_stretched_and_visible(self) -> None:
        plane = np.zeros((50, 320, 1), dtype=np.uint8)
        plane[24, 40:280] = 1
        presented = FrameCodec().present(ProbeContract.LINE_BINARY, plane.tobytes())
        self.assertEqual(presented.image.format(), QImage.Format.Format_Grayscale8)
        self.assertGreaterEqual(presented.image.height(), 200)
        self.assertEqual(presented.image.pixelColor(160, 96).red(), 255)
        self.assertEqual(presented.image.pixelColor(10, 10).red(), 0)
        self.assertIn("white is the line", presented.detail)

    def test_binary_is_derived_from_the_dark_line(self) -> None:
        raw = np.full((100, 160, 1), 160, dtype=np.uint8)
        raw[40:70, 70:90] = 20
        presented = FrameCodec().present_line_binary(raw)
        self.assertEqual(presented.image.pixelColor(80, 55).red(), 255)
        self.assertEqual(presented.image.pixelColor(10, 10).red(), 0)
        self.assertIn("white is the line", presented.detail)

    def test_empty_binary_stays_black(self) -> None:
        plane = np.zeros((50, 320, 1), dtype=np.uint8)
        presented = FrameCodec().present(ProbeContract.LINE_BINARY, plane.tobytes())
        self.assertEqual(presented.image.pixelColor(0, 0).red(), 0)
        self.assertIn("empty", presented.detail)

    def test_object_plot_marks_a_return(self) -> None:
        points = np.zeros((410, 2), dtype="<f4")
        points[0, 0] = 1.0
        points[0, 1] = 0.0
        presented = FrameCodec().present(ProbeContract.OD_PLOT, points.tobytes())
        self.assertEqual(presented.image.width(), 400)
        self.assertEqual(presented.image.height(), 400)
        self.assertIn("1 return", presented.detail)
        mark = presented.image.pixelColor(200, 150)
        self.assertGreater(mark.red(), 180)
        self.assertGreater(mark.green(), 80)

    def test_obstacle_plot_draws_focus_and_safety_arc(self) -> None:
        points = np.zeros((420, 2), dtype="<f4")
        points[:102, 0] = 2.0
        points[:102, 1] = np.linspace(-0.4, 0.4, 102, dtype=np.float32)
        presented = FrameCodec().present_obstacle_plot(points)
        self.assertIn("safety arc 1.0 m", presented.detail)
        self.assertEqual(presented.image.width(), 400)
        measured = presented.image.pixelColor(200, 100)
        safety = presented.image.pixelColor(200, 150)
        self.assertGreater(measured.red(), 160)
        self.assertGreater(safety.blue(), 160)
        self.assertGreater(safety.green(), 140)

    def test_torn_plotting_packet_is_not_a_lidar_cloud(self) -> None:
        noise = np.random.default_rng(0).normal(size=(410, 2)).astype("<f4") * 1e6
        self.assertFalse(FrameCodec().lidar_plausible(noise))

    def test_empty_lidar_still_draws_the_chart(self) -> None:
        points = np.zeros((420, 2), dtype="<f4")
        presented = FrameCodec().present(ProbeContract.OD_LIDAR, points.tobytes())
        self.assertIn("no lidar returns", presented.detail)
        center = presented.image.pixelColor(200, 200)
        self.assertGreater(center.blue(), 40)
