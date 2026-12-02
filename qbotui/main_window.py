"""Control-center main window with Init and Platform screens."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QThread, Signal, Slot
from PySide6.QtGui import QCloseEvent, QResizeEvent
from PySide6.QtWidgets import QMainWindow, QStackedWidget, QVBoxLayout, QWidget

from qbotui.bind_policy import BindPolicy, BindRejected
from qbotui.connection_panel import ConnectionPanel
from qbotui.feed_workspace import FeedWorkspace
from qbotui.frame_codec import FrameCodec
from qbotui.interface_directory import InterfaceDirectory, choose_lab_address
from qbotui.platform_screen import PlatformScreen
from qbotui.ssh_launcher import SshLaunchError, SshTarget, launch_remote_script, run_remote_command
from qbotui.tasks import TaskCatalog, TaskProfile
from qbotui.theme import CONTROL_CENTER_QSS
from qbotui.viewer import Viewer


class _FrameSink(QObject):
    """GUI-thread receiver for one probe's raw frames."""

    def __init__(self, label: str, window: QbotMainWindow) -> None:
        super().__init__(window)
        self._label = label
        self._window = window

    @Slot(bytes)
    def accept(self, payload: bytes) -> None:
        self._window._show_payload(self._label, payload)


class _SshStartWorker(QThread):
    """Wait until PC listeners are accepting, then start the task over SSH."""

    succeeded = Signal(str)
    failed = Signal(str)
    progress = Signal(str)

    def __init__(
        self,
        target: SshTarget,
        task: TaskProfile,
        viewer: Viewer,
        ip_host: str,
        cancel: threading.Event,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._target = target
        self._task = task
        self._viewer = viewer
        self._ip_host = ip_host
        self._cancel = cancel

    def run(self) -> None:
        try:
            self._viewer.wait_until_listening(5.0)
        except BindRejected as exc:
            self.failed.emit(str(exc))
            return
        except Exception as exc:
            self.failed.emit(f"Listeners did not start waiting: {exc}")
            return
        self.progress.emit(
            f"Listeners are waiting on {self._ip_host}. "
            f"Starting {self._task.startup_script} on {self._target.host}…"
        )
        if self._cancel.is_set():
            self.failed.emit("Start cancelled before the QBot script was launched.")
            return
        try:
            result = launch_remote_script(
                self._target,
                self._task.remote_command(self._ip_host),
                self._task.startup_script,
            )
        except SshLaunchError as exc:
            self.failed.emit(str(exc))
            return
        except Exception as exc:
            self.failed.emit(f"SSH start failed: {exc}")
            return
        self.succeeded.emit(
            f"{result.detail}. QBot dials ipHost {self._ip_host}."
        )


class _SshStopWorker(QThread):
    """Interrupt the lab script and unload the platform driver."""

    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        target: SshTarget,
        task: TaskProfile,
        start_worker: QThread | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._target = target
        self._task = task
        self._start_worker = start_worker

    def run(self) -> None:
        previous = self._start_worker
        if previous is not None and previous.isRunning():
            previous.wait(20000)
        try:
            exit_status, out, err = run_remote_command(
                self._target,
                self._task.remote_stop_command(),
                timeout=25,
            )
        except SshLaunchError as exc:
            self.failed.emit(str(exc))
            return
        except Exception as exc:
            self.failed.emit(f"QBot standby failed: {exc}")
            return
        if exit_status != 0:
            detail = err or out or f"exit {exit_status}"
            self.failed.emit(
                "Listeners are closed, but the QBot driver may still be running: "
                + detail
            )
            return
        self.succeeded.emit(
            "QBot script stopped and driver unloaded. "
            "The platform light should leave the blinking run state."
        )


class QbotMainWindow(QMainWindow):
    """Select a task, connect listeners, and start that task on the SSH device."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("QBot Platform - Robotics Control & Management System")
        self.resize(1280, 900)
        self.setMinimumSize(520, 640)
        self.setStyleSheet(CONTROL_CENTER_QSS)
        self._layout_width = 0

        self._directory = InterfaceDirectory()
        self._policy = BindPolicy()
        self._codec = FrameCodec()
        self._viewer = Viewer(self._policy, parent=self)
        self._device_name: str | None = None
        self._task = TaskCatalog.default()
        self._ssh_worker: QThread | None = None
        self._cancel_start = threading.Event()
        self._robot_armed = False
        self._robot_plot_live = False
        self._binary_live = False

        self._connection = ConnectionPanel()
        self._connection.refresh_requested.connect(self._reload_addresses)
        self._connection.confirm_requested.connect(self._confirm_address)
        self._connection.execute_requested.connect(self._execute_task)
        self._connection.start_requested.connect(self._connect_session)
        self._connection.disconnect_requested.connect(self._disconnect_session)
        self._connection.standby_requested.connect(self._standby_robot)
        self._connection.open_platform_requested.connect(lambda: self._show_screen(1))
        self._connection.task_changed.connect(self._on_task_changed)
        self._address_list = self._connection.address_chooser

        self._workspace = FeedWorkspace()
        self._workspace.apply_observer(self._task.observer)

        listen_labels = [stream.label for stream in self._task.streams()]
        self._platform = PlatformScreen(
            listen_labels or list(self._task.stream_labels),
            self._workspace,
        )
        self._platform.back_requested.connect(lambda: self._show_screen(0))
        self._status = self._platform.status_board

        self._sinks: list[_FrameSink] = []
        self._viewer.servers_changed.connect(self._wire_viewer_servers)
        self._wire_viewer_servers()

        self._screens = QStackedWidget()
        self._screens.setObjectName("screenStack")
        self._screens.addWidget(self._connection)
        self._screens.addWidget(self._platform)

        outer = QVBoxLayout()
        outer.setContentsMargins(16, 16, 16, 16)
        outer.setSpacing(0)
        outer.addWidget(self._screens, 1)

        central = QWidget()
        central.setLayout(outer)
        self.setCentralWidget(central)

        self._viewer.set_streams(self._task.streams())
        self._reload_addresses()
        self._sync_controls()
        self._apply_responsive_layout(self.width())
        self._show_screen(0)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._apply_responsive_layout(event.size().width())

    def _apply_responsive_layout(self, width: int) -> None:
        if width == self._layout_width:
            return
        self._layout_width = width
        self._connection.apply_breakpoint(width)
        # Use half-window width for mosaic column decisions (WINDOWS cell ~50%).
        self._workspace.set_host_width(max(width // 2, 1))

    def _wire_viewer_servers(self) -> None:
        self._sinks = []
        for server in self._viewer.servers:
            server.state_changed.connect(self._status.set_state)
            server.activity.connect(self._status.set_activity)
            sink = _FrameSink(server.label, self)
            self._sinks.append(sink)
            server.frame_ready.connect(sink.accept)

    def _show_screen(self, index: int) -> None:
        self._screens.setCurrentIndex(index)

    def set_platform_power(self, voltage: float | None, battery_percent: float | None) -> None:
        """Update platform voltage (V) and battery charge (%)."""
        self._platform.set_voltage(voltage)
        self._platform.set_battery_percent(battery_percent)

    @Slot(str, bytes)
    def _show_payload(self, label: str, payload: bytes) -> None:
        panel = self._task.observer.panel_for_stream(label)
        if panel is None:
            return
        tile_label = panel.label
        if tile_label not in self._workspace.feeds:
            return
        stream = next(
            (item for item in self._task.streams() if item.label == label),
            None,
        )
        if stream is None:
            return
        if stream.label == "Plotting":
            self._show_robot_plot(tile_label, stream, payload)
            return
        if stream.label == "Downward Facing Binary":
            self._show_robot_binary(tile_label, stream, payload)
            return
        try:
            presented = self._codec.present(stream, payload)
        except Exception as exc:
            self._workspace.set_detail(tile_label, f"frame error: {exc}")
            return
        self._workspace.show_frame(tile_label, presented.image)
        if presented.detail:
            self._workspace.set_detail(tile_label, presented.detail)
        if (
            stream.kind == "lidar"
            and "Plotting" in self._workspace.feeds
            and not self._robot_plot_live
        ):
            self._show_derived_plot(payload, stream.shape[0])
        if (
            stream.label == "Downward Facing Raw"
            and "Downward Facing Binary" in self._workspace.feeds
            and not self._binary_live
        ):
            self._show_derived_binary(payload, stream)

    def _show_robot_plot(self, tile_label: str, stream, payload: bytes) -> None:
        """Use the robot's plotting packet only when it is a real lidar cloud."""
        try:
            points = self._codec.decode_lidar(payload, rows=stream.shape[0])
        except Exception as exc:
            self._workspace.set_detail(tile_label, f"frame error: {exc}")
            return
        if not self._codec.lidar_plausible(points):
            return
        self._robot_plot_live = True
        try:
            presented = self._codec.present(stream, payload)
        except Exception as exc:
            self._workspace.set_detail(tile_label, f"frame error: {exc}")
            return
        self._workspace.show_frame(tile_label, presented.image)
        if presented.detail:
            self._workspace.set_detail(tile_label, presented.detail)

    def _show_robot_binary(self, tile_label: str, stream, payload: bytes) -> None:
        """Show the robot's binary mask when it is a real threshold image."""
        try:
            presented = self._codec.present(stream, payload)
            plane = self._codec.decode_image(payload, *stream.shape)
        except Exception as exc:
            self._workspace.set_detail(tile_label, f"frame error: {exc}")
            return
        if not self._codec.binary_plausible(plane):
            return
        self._binary_live = True
        self._workspace.show_frame(tile_label, presented.image)
        if presented.detail:
            self._workspace.set_detail(tile_label, presented.detail)

    def _show_derived_binary(self, payload: bytes, stream) -> None:
        """Binary window for the lab script, which sends no binary image."""
        try:
            decoded = self._codec.decode_image(payload, *stream.shape)
            presented = self._codec.present_line_binary(decoded)
        except Exception as exc:
            self._workspace.set_detail("Downward Facing Binary", f"frame error: {exc}")
            return
        self._workspace.show_frame("Downward Facing Binary", presented.image)
        if presented.detail:
            self._workspace.set_detail("Downward Facing Binary", presented.detail)

    def _show_derived_plot(self, payload: bytes, rows: int) -> None:
        """Plotting window for the lab script, which sends no rangesP/anglesP."""
        try:
            points = self._codec.decode_lidar(payload, rows=rows)
            presented = self._codec.present_obstacle_plot(points)
        except Exception as exc:
            self._workspace.set_detail("Plotting", f"frame error: {exc}")
            return
        self._workspace.show_frame("Plotting", presented.image)
        if presented.detail:
            self._workspace.set_detail("Plotting", presented.detail)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._disconnect_session()
        worker = self._ssh_worker
        if worker is not None and worker.isRunning():
            worker.wait(20000)
        self._workspace.shutdown()
        self._viewer.stop()
        event.accept()

    def _show_note(self, message: str) -> None:
        """Show feedback on Init (always) and Platform console."""
        self._connection.show_note(message)
        self._status.show_note(message)

    def _reload_addresses(self) -> None:
        try:
            rows = self._directory.list_addresses()
        except OSError as exc:
            self._address_list.replace_rows([])
            self._show_note(f"Could not read this computer's addresses: {exc}")
            return
        self._address_list.replace_rows(rows)
        picked = choose_lab_address(rows)
        if picked is None:
            if not self._viewer.listeners_active:
                self._viewer.clear_address()
            robot = self._connection.current_robot()
            self._connection.set_confirmed(robot.name if robot else None, None)
            self._show_note(
                "No 192.168.2 address on this computer. Join Quanser_UVS, then press Refresh."
            )
            self._sync_controls()
            return
        name, ip = picked
        self._address_list.select_address(ip)
        if self._viewer.listeners_active:
            current = self._viewer.confirmed_address
            self._show_note(
                f"Listeners are using {current}. Stop them before switching the laptop IP."
            )
            return
        try:
            confirmed = self._viewer.confirm_address(ip)
        except BindRejected as exc:
            self._show_note(str(exc))
            return
        self._device_name = name
        robot = self._connection.current_robot()
        shown = robot.name if robot else name
        self._connection.set_confirmed(shown, confirmed)
        self._show_note(
            f"Laptop IP set to {confirmed} ({name}). The QBot dials this address."
        )
        self._sync_controls()

    def _confirm_address(self) -> None:
        self._reload_addresses()

    def _execute_task(self) -> None:
        task = self._connection.current_task()
        if self._viewer.listeners_active:
            self._show_note("Disconnect before switching tasks.")
            return
        self._apply_task(task)
        self._show_note(f"Task ready: {task.name} · {task.startup_script}")

    def _on_task_changed(self, key: str) -> None:
        if self._viewer.listeners_active:
            return
        self._apply_task(TaskCatalog.by_key(key))

    def _apply_task(self, task: TaskProfile) -> None:
        self._codec.reset()
        self._robot_plot_live = False
        self._binary_live = False
        self._task = task
        try:
            self._viewer.set_streams(task.streams())
        except BindRejected as exc:
            self._status.show_note(str(exc))
            return
        self._workspace.apply_observer(task.observer)
        listen_labels = [stream.label for stream in task.streams()]
        self._platform.set_labels(listen_labels or list(task.stream_labels))
        self._show_note(f"{task.name} · {task.startup_script}")
        self._sync_controls()

    def _connect_session(self) -> None:
        if self._ssh_worker is not None and self._ssh_worker.isRunning():
            self._show_note("A QBot SSH command is already in progress.")
            return
        ssh_target = self._connection.ssh_target()
        if not ssh_target.host:
            self._show_note("Select a QBot, or type the last digits of its 192.168.2 address.")
            return
        if self._viewer.confirmed_address is None:
            self._reload_addresses()
            if self._viewer.confirmed_address is None:
                return
        if not ssh_target.username:
            self._show_note("Enter the SSH username (usually nvidia).")
            return

        task = self._connection.current_task()
        self._apply_task(task)
        try:
            self._viewer.set_streams(task.streams())
            self._viewer.start()
            self._robot_armed = True
        except BindRejected as exc:
            self._show_note(str(exc))
            self._sync_controls()
            return

        robot = self._connection.current_robot()
        name = robot.name if robot else self._device_name
        self._connection.set_confirmed(name, self._viewer.confirmed_address)
        ip_host = self._viewer.confirmed_address
        assert ip_host is not None
        self._show_note(
            f"Opening listeners on {ip_host}. "
            f"{task.startup_script} starts only after they are waiting."
        )
        self._sync_controls()
        self._connection.set_session_enabled(False)
        self._show_screen(1)

        self._cancel_start.clear()
        worker = _SshStartWorker(
            ssh_target,
            task,
            self._viewer,
            ip_host,
            self._cancel_start,
            parent=self,
        )
        worker.progress.connect(self._show_note)
        worker.succeeded.connect(self._on_ssh_succeeded)
        worker.failed.connect(self._on_ssh_failed)
        worker.finished.connect(self._on_ssh_finished)
        self._ssh_worker = worker
        worker.start()

    def _standby_robot(self) -> None:
        """Unload the driver even if this window did not start the current session."""
        self._robot_armed = True
        self._disconnect_session()

    def _disconnect_session(self) -> None:
        if isinstance(self._ssh_worker, _SshStopWorker) and self._ssh_worker.isRunning():
            self._show_note("QBot standby is already in progress.")
            return
        self._cancel_start.set()
        previous = self._ssh_worker
        armed = self._robot_armed
        self._robot_armed = False
        self._release_ssh_worker()
        self._viewer.stop()
        target = self._connection.ssh_target()
        if not armed:
            self._show_note("Listeners closed.")
            self._sync_controls()
            return
        if not target.host or not target.username:
            self._show_note("Listeners closed. No QBot SSH target was set, so the driver was left as-is.")
            self._sync_controls()
            return
        self._show_note(
            "Listeners closed. Stopping the QBot script and unloading the driver…"
        )
        worker = _SshStopWorker(target, self._task, previous, parent=self)
        worker.succeeded.connect(self._on_ssh_succeeded)
        worker.failed.connect(self._on_ssh_failed)
        worker.finished.connect(self._on_ssh_finished)
        self._ssh_worker = worker
        worker.start()
        self._sync_controls()

    @Slot(str)
    def _on_ssh_succeeded(self, detail: str) -> None:
        self._show_note(detail)

    @Slot(str)
    def _on_ssh_failed(self, message: str) -> None:
        self._show_note(message)

    @Slot()
    def _on_ssh_finished(self) -> None:
        self._ssh_worker = None
        self._sync_controls()

    def _release_ssh_worker(self) -> None:
        worker = self._ssh_worker
        if worker is None:
            return
        self._ssh_worker = None
        for signal_name, slot in (
            ("succeeded", self._on_ssh_succeeded),
            ("failed", self._on_ssh_failed),
            ("finished", self._on_ssh_finished),
            ("progress", self._show_note),
        ):
            signal = getattr(worker, signal_name, None)
            if signal is None:
                continue
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass

    def _sync_controls(self) -> None:
        locked = self._viewer.listeners_active
        busy = self._ssh_worker is not None and self._ssh_worker.isRunning()
        self._connection.set_listening(locked)
        self._connection.set_task_enabled(not locked and not busy)
        self._connection.set_ssh_enabled(not locked and not busy)
        self._connection.set_address_enabled(not locked and not busy)
        self._connection.set_session_enabled(not busy)
        if self._viewer.confirmed_address is not None:
            self._connection.set_confirmed(
                self._device_name,
                self._viewer.confirmed_address,
            )
        self._platform.set_platform_identity(
            device_name=self._device_name,
            ip_host=self._viewer.confirmed_address,
            network_connected=locked,
            task_name=self._task.name,
        )
