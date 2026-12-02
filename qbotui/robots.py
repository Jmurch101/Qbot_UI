"""Known QBot Platform devices on the lab LAN."""

from __future__ import annotations

from dataclasses import dataclass

# Every lab QBot is on this subnet. The picker asks only for the last digits.
LAB_SUBNET = "192.168.2."


@dataclass(frozen=True)
class RobotProfile:
    """One physical QBot with its SSH address."""

    key: str
    name: str
    host: str

    @property
    def last_digits(self) -> str:
        return self.host.rsplit(".", 1)[-1]

    @property
    def label(self) -> str:
        return f"{self.name}  ·  {self.last_digits}"


def host_from_last_digits(digits: str) -> str:
    """Build 192.168.2.x from the last octet the operator typed."""
    text = digits.strip().lstrip(".")
    if not text.isdigit():
        raise ValueError("Type the last digits of the QBot, for example 145")
    octet = int(text)
    if not 0 <= octet <= 255:
        raise ValueError("Last digits must be a number from 0 to 255")
    return f"{LAB_SUBNET}{octet}"


class RobotCatalog:
    """The three lab QBots (IPs as used on Quanser_UVS)."""

    QBOT1 = RobotProfile(key="qbot1", name="QBot 1", host="192.168.2.145")
    QBOT2 = RobotProfile(key="qbot2", name="QBot 2", host="192.168.2.25")
    QBOT3 = RobotProfile(key="qbot3", name="QBot 3", host="192.168.2.128")

    ALL: tuple[RobotProfile, ...] = (QBOT1, QBOT2, QBOT3)

    @classmethod
    def by_key(cls, key: str) -> RobotProfile:
        for robot in cls.ALL:
            if robot.key == key:
                return robot
        raise KeyError(key)

    @classmethod
    def by_host(cls, host: str) -> RobotProfile | None:
        needle = host.strip()
        for robot in cls.ALL:
            if robot.host == needle:
                return robot
        return None
