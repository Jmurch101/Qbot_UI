"""Checklist and exit facts. Stop closes the PC listeners and unloads the driver."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTextEdit, QVBoxLayout, QWidget


class SafetyPanel(QWidget):
    """Show the hardware checklist. The window does not perform those steps."""

    stop_requested = Signal()

    CHECKLIST = (
        "The QBot is powered on with the silver button. The LCD IP has been read, ping from the PC succeeds, and the PC is on that same subnet.",
        "The floor is clear.",
        "This is the physical QBot Platform hardware setup. It is not QLabs and not the digital twin.",
        "The Logitech F710 is plugged into the robot and is in mode D.",
        "The real-time model is already on the robot next to quick_start_qbot_platform.py. This PC app does not install it.",
        "This viewer is running and all four ports are listening on the one robot-subnet IPv4 shown for ipHost, and on no other address.",
        "The lab observer.py is not also running on this PC.",
        "START copies the lab script to /tmp with ipHost set to this laptop’s address and leaves the original file unchanged. On the robot, ipDriver stays localhost.",
        "The robot script is started on the robot only after the viewer is listening (Startup: /home/nvidia/Desktop; other labs: /home/nvidia/Documents/Quanser/...).",
        "quick_start_qbot_platform.py is not started on the Windows PC.",
        "A person is at the F710. Right bumper is the e-stop while the robot is moving. STOP also interrupts the script.",
        "The script's own limit is 90 seconds if STOP is not pressed.",
        "STOP and closing this window interrupt the robot script and unload the QUARC driver so the platform light leaves the blinking run state.",
        "The legacy stream is unauthenticated. Anyone on that one subnet can connect. That residual is accepted. The robot script is not edited to add authentication.",
    )
    STATEMENTS = (
        "STOP interrupts the script, then runs quarc_run -q, the same driver unload the lab script uses before startup.",
        "That unload does not send a separate zero wheel command. Right bumper remains the e-stop if the robot is moving.",
        "Until STOP runs, the script keeps its own 90 second limit and can keep applying the gamepad.",
        "Driving stays on the Logitech F710 on the robot, in mode D. Left bumper arms. Right stick commands fore and aft. Left stick turns. Right bumper leaves the robot script loop. This window sends no wheel commands.",
    )
    STOP_SCOPE = "This closes the PC listeners and puts the QBot driver in standby."

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._stop = QPushButton("Stop")
        self._stop.setObjectName("stopServersButton")
        self._stop.clicked.connect(self.stop_requested.emit)
        self._scope = QLabel(self.STOP_SCOPE)
        self._scope.setObjectName("stopScopeLabel")
        self._scope.setWordWrap(True)
        self._text = QTextEdit()
        self._text.setObjectName("safetyText")
        self._text.setReadOnly(True)
        self._text.setPlainText(self.render_text())

        button_row = QHBoxLayout()
        button_row.addWidget(self._stop)
        button_row.addWidget(self._scope, 1)

        layout = QVBoxLayout(self)
        layout.addLayout(button_row)
        layout.addWidget(self._text)

    def render_text(self) -> str:
        lines = ["Checklist. This window does not perform these steps."]
        lines.extend(self.CHECKLIST)
        lines.append("")
        lines.extend(self.STATEMENTS)
        return "\n".join(lines)
