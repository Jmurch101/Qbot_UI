"""Address filtering and local interface enumeration."""

from __future__ import annotations

import sys
import unittest

from qbotui.interface_directory import InterfaceDirectory, choose_lab_address


class InterfaceFilterTest(unittest.TestCase):
    def test_list_addresses_finds_non_loopback_on_posix(self) -> None:
        if sys.platform == "win32":
            self.skipTest("posix enumeration path")
        rows = InterfaceDirectory().list_addresses()
        self.assertGreater(len(rows), 0, msg="expected at least one laptop IPv4")
        for name, ipv4 in rows:
            self.assertFalse(ipv4.startswith("127."))
            self.assertFalse(ipv4.startswith("169.254."))
            self.assertTrue(name)

    def test_drops_loopback_apipa_and_down_adapters(self) -> None:
        directory = InterfaceDirectory()
        rows = (
            ("loopback", "127.0.0.1", 1),
            ("loopback-other", "127.0.0.2", 1),
            ("apipa", "169.254.5.5", 1),
            ("down", "10.0.0.8", 2),
            ("up", "10.0.0.8", 1),
        )
        kept = [
            (name, ip)
            for name, ip, status in rows
            if directory.keep_address(ip, status)
        ]
        self.assertEqual(kept, [("up", "10.0.0.8")])
        self.assertFalse(hasattr(directory, "selected"))

    def test_lab_address_prefers_wifi_on_the_robot_subnet(self) -> None:
        rows = [
            ("Ethernet", "10.0.0.8"),
            ("Ethernet 2", "192.168.2.20"),
            ("Wi-Fi", "192.168.2.204"),
        ]
        self.assertEqual(choose_lab_address(rows), ("Wi-Fi", "192.168.2.204"))
        self.assertIsNone(choose_lab_address([("Ethernet", "10.0.0.8")]))

    def test_ipv4_is_bytes_two_through_six_of_sa_data(self) -> None:
        directory = InterfaceDirectory()
        usable = bytes([0x00, 0x50, 10, 1, 2, 3]) + bytes(8)
        loopback = bytes([0x00, 0x00, 127, 0, 0, 1]) + bytes(8)
        self.assertEqual(directory.ipv4_from_sa_data(usable), "10.1.2.3")
        self.assertEqual(directory.ipv4_from_sa_data(loopback), "127.0.0.1")
        self.assertFalse(directory.keep_address(directory.ipv4_from_sa_data(loopback), 1))
