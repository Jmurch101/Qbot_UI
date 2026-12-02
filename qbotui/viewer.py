"""Owns the confirmed address and the probe servers for the active observer."""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, Signal

from qbotui.bind_policy import BindPolicy, BindRejected
from qbotui.contract import ProbeContract, ProbeStream
from qbotui.probe_server import PortState, ProbeServer


class Viewer(QObject):
    """Start and stop PC listeners for the selected streams. No camera device."""

    servers_changed = Signal()

    def __init__(self, policy: BindPolicy, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._policy = policy
        self._active = False
        self._servers: dict[str, ProbeServer] = {}
        self._stream_order: tuple[str, ...] = ()
        self._active_labels: frozenset[str] = frozenset()
        self.set_streams(ProbeContract.STREAMS)

    @property
    def servers(self) -> tuple[ProbeServer, ...]:
        return tuple(
            self._servers[label] for label in self._stream_order if label in self._servers
        )

    def server_for(self, label: str) -> ProbeServer:
        return self._servers[label]

    @property
    def confirmed_address(self) -> str | None:
        return self._policy.confirmed_address

    @property
    def listeners_active(self) -> bool:
        return self._active

    @property
    def active_labels(self) -> frozenset[str]:
        return self._active_labels

    def set_streams(self, streams: tuple[ProbeStream, ...]) -> None:
        if self._active:
            raise BindRejected("Changing observer streams is allowed only while servers are stopped")
        if not streams:
            raise BindRejected("Observer must expose at least one stream")
        labels = [stream.label for stream in streams]
        if len(labels) != len(set(labels)):
            raise BindRejected("Observer stream labels must be unique")

        for server in self._servers.values():
            server.request_stop()
            server.join(1.0)
            server.deleteLater()
        self._servers = {
            stream.label: ProbeServer(stream, self._policy, parent=self)
            for stream in streams
        }
        self._stream_order = tuple(labels)
        self._active_labels = frozenset(labels)
        self.servers_changed.emit()

    def clear_address(self) -> None:
        """Forget the detected laptop IP. Only while listeners are stopped."""
        if self._active:
            raise BindRejected("Changing address is allowed only while servers are stopped")
        self._policy.release()

    def confirm_address(self, host: str) -> str:
        if self._active:
            raise BindRejected("Changing address is allowed only while servers are stopped")
        candidate = self._policy.validated_host(host)
        current = self._policy.confirmed_address
        if current is not None and current != candidate:
            self._policy.release()
        return self._policy.confirm(candidate)

    def wait_until_listening(self, timeout: float = 5.0) -> None:
        """Block until every active port is accepting connections.

        The robot script dials once these ports are waiting and then retries
        from its own loop. Starting that script before bind finishes makes the
        first dial miss this PC.
        """
        if not self._active:
            raise BindRejected("Listeners are not started")
        deadline = time.monotonic() + timeout
        labels = [label for label in self._stream_order if label in self._active_labels]
        while True:
            if not self._active:
                raise BindRejected("Listeners were stopped before they were waiting")
            failed: list[str] = []
            waiting: list[str] = []
            for label in labels:
                server = self._servers[label]
                state = server.state
                if state == PortState.BIND_FAILURE:
                    failed.append(f"{label} ({server.port})")
                elif state not in (PortState.LISTENING, PortState.CONNECTED):
                    waiting.append(label)
            if failed:
                raise BindRejected("Listener failed to bind: " + ", ".join(failed))
            if not waiting:
                return
            if time.monotonic() >= deadline:
                raise BindRejected(
                    "Listeners are not waiting yet: " + ", ".join(waiting)
                )
            time.sleep(0.05)

    def start(self) -> None:
        if self._active:
            return
        host = self._policy.confirmed_address
        if host is None:
            raise BindRejected("Confirm one IPv4 before starting listeners")
        self._active = True
        for label, server in self._servers.items():
            if label not in self._active_labels:
                server.mark_stopped()
                continue
            try:
                server.start(host)
            except BindRejected:
                server.mark_bind_failure()

    def stop(self) -> None:
        for server in self._servers.values():
            server.request_stop()
        for server in self._servers.values():
            server.join(3.0)
        for server in self._servers.values():
            server.mark_stopped()
        self._active = False
