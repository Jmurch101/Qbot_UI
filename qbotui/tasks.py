"""Lab tasks bound to exact Quanser startup scripts and observer layouts."""

from __future__ import annotations

import base64
import ipaddress
import re
from dataclasses import dataclass

from qbotui.contract import ProbeStream
from qbotui.observers import ObserverCatalog, ObserverProfile

# Lab scripts assign both addresses on one line. Only ipHost is replaced.
IP_HOST_ASSIGNMENT = re.compile(
    r"ipHost\s*,\s*ipDriver\s*=\s*['\"][^'\"]+['\"]\s*,\s*['\"][^'\"]+['\"]"
)
# The line after the driver model is loaded. 3 seconds is not enough on a
# cold start: the cameras open before they have frames and then stay black.
DRIVER_SETTLE = re.compile(
    r"(qbot_platform_driver_physical\.rt-linux_qbot_platform[^\n]*\n)"
    r"[ \t]*time\.sleep\(\s*3(?:\.0)?\s*\)"
)
DRIVER_SETTLE_SLEEP = "12"
# pal and hal live here. A non-login SSH python does not get this from bashrc.
LAB_PYTHONPATH = "/home/nvidia/Documents/Quanser/0_libraries/python"

# Measured on qbp-66042:
# - quick_start lives flat on Desktop
# - full Quanser tree is under Documents (not Desktop); qbp_files/Quanser is a smaller package
DESKTOP_REMOTE_ROOT = "/home/nvidia/Desktop"
QUANSER_REMOTE_ROOT = "/home/nvidia/Documents/Quanser"


@dataclass(frozen=True)
class TaskProfile:
    """One Connect target: Quanser observer windows + robot startup script."""

    key: str
    name: str
    observer: ObserverProfile
    startup_script: str
    resource_path: str
    remote_root: str = QUANSER_REMOTE_ROOT

    @property
    def remote_dir(self) -> str:
        if not self.resource_path or self.resource_path == ".":
            return self.remote_root.rstrip("/")
        return f"{self.remote_root.rstrip('/')}/{self.resource_path.strip('/')}"

    @property
    def stream_labels(self) -> tuple[str, ...]:
        return self.observer.stream_labels

    def streams(self) -> tuple[ProbeStream, ...]:
        return self.observer.streams()

    @property
    def window_count(self) -> int:
        return len(self.observer.panels)

    def remote_command(self, ip_host: str) -> str:
        """Stage a temp copy aimed at this laptop, then detach the lab script.

        The original file on the QBot is left unchanged. The shell prints the
        new pid and exits, so SSH does not stay open for the 90 second loop.
        Call this only after the PC listeners are already waiting.
        """
        normalized = str(ipaddress.IPv4Address(ip_host.strip()))
        script = _shell_quote(self.startup_script)
        directory = _shell_quote(self.remote_dir)
        staged = _shell_quote(f"/tmp/qbotui_{self.key}.py")
        pattern_b64 = base64.b64encode(IP_HOST_ASSIGNMENT.pattern.encode()).decode()
        replacement = f"ipHost, ipDriver = '{normalized}', 'localhost'"
        replacement_b64 = base64.b64encode(replacement.encode()).decode()
        settle_b64 = base64.b64encode(DRIVER_SETTLE.pattern.encode()).decode()
        settle_repl_b64 = base64.b64encode(
            f"\\1time.sleep({DRIVER_SETTLE_SLEEP})".encode()
        ).decode()
        patch = (
            "import base64, pathlib, re, sys\n"
            "src = pathlib.Path(sys.argv[1]).read_text()\n"
            "pattern = base64.b64decode(sys.argv[2]).decode()\n"
            "repl = base64.b64decode(sys.argv[3]).decode()\n"
            "out, count = re.subn(pattern, repl, src, count=1)\n"
            "if count != 1:\n"
            "    sys.stderr.write('ipHost assignment not found\\n')\n"
            "    sys.exit(2)\n"
            "settle_pat = base64.b64decode(sys.argv[5]).decode()\n"
            "settle_repl = base64.b64decode(sys.argv[6]).decode()\n"
            "out, settle_count = re.subn(settle_pat, settle_repl, out, count=1)\n"
            "if settle_count != 1:\n"
            "    sys.stderr.write('driver settle sleep not found\\n')\n"
            "    sys.exit(3)\n"
            "pathlib.Path(sys.argv[4]).write_text(out)\n"
        )
        pidfile = _shell_quote(f"/tmp/qbotui_{self.key}.pid")
        log = _shell_quote(f"/tmp/qbotui_{self.key}.log")
        detach = (
            "import os, sys\n"
            "script, pidfile, logfile = sys.argv[1:]\n"
            "pid = os.fork()\n"
            "if pid > 0:\n"
            '    handle = open(pidfile, "w")\n'
            "    handle.write(str(pid))\n"
            "    handle.close()\n"
            "    print(pid)\n"
            "    raise SystemExit(0)\n"
            "os.setsid()\n"
            'lab = "/home/nvidia/Documents/Quanser/0_libraries/python"\n'
            'current = os.environ.get("PYTHONPATH", "")\n'
            'os.environ["PYTHONPATH"] = lab if not current else lab + ":" + current\n'
            "log = os.open(logfile, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)\n"
            "os.dup2(log, 1)\n"
            "os.dup2(log, 2)\n"
            'devnull = os.open("/dev/null", os.O_RDONLY)\n'
            "os.dup2(devnull, 0)\n"
            'os.execvp("python3", ["python3", script])\n'
        )
        return (
            f"cd {directory} && "
            f"python3 -c {_shell_quote(patch)} {script} {_shell_quote(pattern_b64)} "
            f"{_shell_quote(replacement_b64)} {staged} {_shell_quote(settle_b64)} "
            f"{_shell_quote(settle_repl_b64)} && "
            f"python3 -c {_shell_quote(detach)} {staged} {pidfile} {log} && "
            f"sleep 2 && pid=$(cat {pidfile}) && "
            f'if ! kill -0 "$pid" 2>/dev/null; then '
            f'echo "QBot script exited before the driver started" >&2; '
            f"tail -n 40 {log} >&2; exit 3; fi && "
            f'echo "$pid"'
        )

    def remote_stop_command(self) -> str:
        """Interrupt the staged script, then unload the platform driver.

        The lab script leaves the QUARC model loaded on exit, and that model
        is what keeps the platform light blinking. The quit command is the
        same one quick_start runs before it deploys the driver.
        """
        pidfile = _shell_quote(f"/tmp/qbotui_{self.key}.pid")
        return (
            f"pid=$(cat {pidfile} 2>/dev/null || true); "
            'if [ -n "$pid" ]; then '
            'kill -INT "$pid" 2>/dev/null || true; '
            "i=0; "
            'while [ "$i" -lt 8 ] && kill -0 "$pid" 2>/dev/null; do '
            "sleep 0.25; i=$((i+1)); "
            "done; "
            'if kill -0 "$pid" 2>/dev/null; then kill -TERM "$pid" 2>/dev/null || true; fi; '
            "fi; "
            "quarc_run -q -Q -t tcpip://localhost:17000 *.rt-linux_qbot_platform -d /tmp; "
            "rc=$?; "
            f"rm -f {pidfile}; "
            'if [ "$rc" -ne 0 ]; then echo "driver unload failed ($rc)" >&2; exit "$rc"; fi; '
            "echo standby"
        )


def prepare_lab_script(source: str, ip_host: str) -> str:
    """Point ipHost at this laptop and give the driver time to settle."""
    updated = rewrite_ip_host(source, ip_host)
    settled, count = DRIVER_SETTLE.subn(
        rf"\1time.sleep({DRIVER_SETTLE_SLEEP})",
        updated,
        count=1,
    )
    if count != 1:
        raise ValueError("driver settle sleep not found after quarc_run -r")
    return settled


def rewrite_ip_host(source: str, ip_host: str) -> str:
    """Return source with the first ipHost assignment pointed at ip_host."""
    normalized = str(ipaddress.IPv4Address(ip_host.strip()))
    replacement = f"ipHost, ipDriver = '{normalized}', 'localhost'"
    updated, count = IP_HOST_ASSIGNMENT.subn(replacement, source, count=1)
    if count != 1:
        raise ValueError(
            "ipHost assignment not found. Expected ipHost, ipDriver = '<ip>', 'localhost'."
        )
    return updated


def _shell_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


class TaskCatalog:
    """Tasks from the local Quanser/ tree that will ship on the QBots."""

    STARTUP = TaskProfile(
        key="startup",
        name="Startup",
        observer=ObserverCatalog.FULL,
        startup_script="quick_start_qbot_platform.py",
        resource_path=".",
        remote_root=DESKTOP_REMOTE_ROOT,
    )
    PLAY = TaskProfile(
        key="play",
        name="Play",
        observer=ObserverCatalog.PLAY,
        startup_script="play.py",
        resource_path="6_teaching/3_Robotics/sp0_play/play_qbot/hardware/python",
    )
    FORWARD_KIN = TaskProfile(
        key="forward_kin",
        name="Forward kin.",
        observer=ObserverCatalog.FORWARD_KIN,
        startup_script="for_kin.py",
        resource_path=(
            "6_teaching/3_Robotics/sp1_task_automation/"
            "l1_forward_kinematics/hardware/python"
        ),
    )
    INVERSE_KIN = TaskProfile(
        key="inverse_kin",
        name="Inverse kin.",
        observer=ObserverCatalog.INVERSE_KIN,
        startup_script="inv_kin.py",
        resource_path=(
            "6_teaching/3_Robotics/sp1_task_automation/"
            "l2_inverse_kinematics/hardware/python"
        ),
    )
    LINE_FOLLOW = TaskProfile(
        key="line_follow",
        name="Line follow",
        observer=ObserverCatalog.LINE_FOLLOWING,
        startup_script="line_following.py",
        resource_path=(
            "6_teaching/3_Robotics/sp1_task_automation/"
            "l3_line_following/hardware/python"
        ),
    )
    OBJECT_DETECTION = TaskProfile(
        key="object_detection",
        name="Object detection",
        observer=ObserverCatalog.OBJECT_DETECTION,
        startup_script="obstacle_detection.py",
        resource_path=(
            "6_teaching/3_Robotics/sp1_task_automation/"
            "l4_object_detection/hardware/python"
        ),
    )

    ALL: tuple[TaskProfile, ...] = (
        STARTUP,
        PLAY,
        FORWARD_KIN,
        INVERSE_KIN,
        LINE_FOLLOW,
        OBJECT_DETECTION,
    )

    @classmethod
    def by_key(cls, key: str) -> TaskProfile:
        for task in cls.ALL:
            if task.key == key:
                return task
        raise KeyError(key)

    @classmethod
    def default(cls) -> TaskProfile:
        return cls.STARTUP
