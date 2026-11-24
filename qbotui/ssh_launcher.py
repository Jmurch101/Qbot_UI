"""Start a robot task script over SSH with Paramiko only."""
from __future__ import annotations

import socket
from dataclasses import dataclass


class SshLaunchError(Exception):
    """Remote connect or command failed."""


@dataclass(frozen=True)
class SshTarget:
    host: str
    username: str
    password: str
    port: int = 22


@dataclass(frozen=True)
class SshLaunchResult:
    host: str
    script: str
    remote_pid: str
    detail: str


def _friendly_ssh_error(host: str, exc: Exception) -> str:
    # socket.timeout / TimeoutError often stringify to an empty message,
    # which used to surface as "SSH to <host> failed:" with nothing after it.
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return (
            f"SSH to {host} failed: timed out. "
            "QBot may be off, on another IP, or Wi‑Fi client isolation is blocking you."
        )
    text = str(exc).strip()
    lowered = text.lower()
    if "no route" in lowered or "network is unreachable" in lowered:
        return (
            f"SSH to {host} failed: no route to the QBot. "
            "Rejoin Quanser_UVS Wi‑Fi (en0), confirm ping works, then retry."
        )
    if "timed out" in lowered or "timeout" in lowered:
        return (
            f"SSH to {host} failed: timed out. "
            "QBot may be off, on another IP, or Wi‑Fi client isolation is blocking you."
        )
    if "authentication" in lowered or "auth fail" in lowered or "permission denied" in lowered:
        return (
            f"SSH to {host} failed: login rejected. "
            "Enter the nvidia password in the SSH password field (or set up a key)."
        )
    if not text:
        return f"SSH to {host} failed: {type(exc).__name__}"
    return f"SSH to {host} failed: {text}"


def run_remote_command(
    target: SshTarget,
    remote_command: str,
    timeout: float = 20,
) -> tuple[int, str, str]:
    """Run one remote shell command and return exit status, stdout, and stderr."""
    host = target.host.strip()
    username = target.username.strip()
    if not host:
        raise SshLaunchError("SSH host is empty")
    if not username:
        raise SshLaunchError("SSH username is empty")
    try:
        import paramiko
    except ImportError as exc:
        raise SshLaunchError(
            "Paramiko is not installed. Install it in this environment to start tasks over SSH."
        ) from exc

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(
            hostname=host,
            port=target.port,
            username=username,
            password=target.password if target.password else None,
            look_for_keys=True,
            allow_agent=True,
            timeout=12,
            auth_timeout=12,
            banner_timeout=12,
        )
        _stdin, stdout, stderr = client.exec_command(remote_command, timeout=timeout)
        stdout.channel.settimeout(timeout)
        out = stdout.read().decode("utf-8", errors="replace").strip()
        err = stderr.read().decode("utf-8", errors="replace").strip()
        exit_status = stdout.channel.recv_exit_status()
    except SshLaunchError:
        raise
    except Exception as exc:
        raise SshLaunchError(_friendly_ssh_error(host, exc)) from exc
    finally:
        client.close()
    return exit_status, out, err


def launch_remote_script(target: SshTarget, remote_command: str, script_name: str) -> SshLaunchResult:
    """Open an SSH session and start the task script on the device."""
    host = target.host.strip()
    exit_status, out, err = run_remote_command(target, remote_command, timeout=20)
    if exit_status != 0:
        detail = err or out or f"remote exit status {exit_status}"
        raise SshLaunchError(f"Remote start of {script_name} failed: {detail}")

    pid = out.splitlines()[-1].strip() if out else "(unknown)"
    return SshLaunchResult(
        host=host,
        script=script_name,
        remote_pid=pid,
        detail=f"Started {script_name} on {host} (pid {pid})",
    )
