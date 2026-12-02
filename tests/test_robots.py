"""Lab QBot presets expose the three known SSH addresses."""

from __future__ import annotations

import unittest

from qbotui.robots import RobotCatalog, host_from_last_digits


class RobotCatalogTest(unittest.TestCase):
    def test_three_qbots_on_lab_lan(self) -> None:
        self.assertEqual(len(RobotCatalog.ALL), 3)
        by_key = {robot.key: robot for robot in RobotCatalog.ALL}
        self.assertEqual(by_key["qbot1"].host, "192.168.2.145")
        self.assertEqual(by_key["qbot2"].host, "192.168.2.25")
        self.assertEqual(by_key["qbot3"].host, "192.168.2.128")
        self.assertEqual(by_key["qbot1"].name, "QBot 1")
        self.assertEqual(by_key["qbot2"].last_digits, "25")
        self.assertIn("25", by_key["qbot2"].label)
        self.assertNotIn("192.168", by_key["qbot2"].label)

    def test_lookup_helpers(self) -> None:
        self.assertEqual(RobotCatalog.by_key("qbot3").name, "QBot 3")
        self.assertEqual(RobotCatalog.by_host("192.168.2.145"), RobotCatalog.QBOT1)
        self.assertIsNone(RobotCatalog.by_host("10.0.0.1"))
        with self.assertRaises(KeyError):
            RobotCatalog.by_key("missing")

    def test_last_digits_become_the_lab_subnet(self) -> None:
        self.assertEqual(host_from_last_digits("145"), "192.168.2.145")
        self.assertEqual(host_from_last_digits(".25"), "192.168.2.25")
        self.assertEqual(host_from_last_digits("025"), "192.168.2.25")
        with self.assertRaises(ValueError):
            host_from_last_digits("192.168.2.145")
        with self.assertRaises(ValueError):
            host_from_last_digits("999")
