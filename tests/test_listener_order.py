"""The robot script is launched only after listeners are accepting."""

from __future__ import annotations

import unittest

from qbotui.bind_policy import BindPolicy, BindRejected
from qbotui.viewer import Viewer


class ListenerOrderTest(unittest.TestCase):
    def setUp(self) -> None:
        try:
            import PySide6  # noqa: F401
        except Exception as exc:
            self.skipTest(f"Qt is unavailable: {exc}")
        self.viewer = Viewer(BindPolicy())

    def tearDown(self) -> None:
        self.viewer.stop()

    def test_script_is_not_started_when_ports_cannot_bind(self) -> None:
        self.viewer.confirm_address("192.0.2.1")
        self.viewer.start()
        with self.assertRaises(BindRejected) as raised:
            self.viewer.wait_until_listening(1.0)
        self.assertIn("bind", str(raised.exception).lower())

    def test_wait_rejects_before_start(self) -> None:
        with self.assertRaises(BindRejected):
            self.viewer.wait_until_listening(0.2)
