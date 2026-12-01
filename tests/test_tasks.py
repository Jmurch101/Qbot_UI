"""Tasks expose Quanser SP0/SP1 scripts, observers, and window counts."""

from __future__ import annotations

import base64
import subprocess
import unittest
from pathlib import Path

from qbotui.tasks import (
    DESKTOP_REMOTE_ROOT,
    LAB_PYTHONPATH,
    QUANSER_REMOTE_ROOT,
    TaskCatalog,
    prepare_lab_script,
    rewrite_ip_host,
)


class TaskCatalogTest(unittest.TestCase):
    def test_named_tasks_match_quanser_labs(self) -> None:
        names = [task.name for task in TaskCatalog.ALL]
        self.assertEqual(
            names,
            [
                "Startup",
                "Play",
                "Forward kin.",
                "Inverse kin.",
                "Line follow",
                "Object detection",
            ],
        )
        by_key = {task.key: task for task in TaskCatalog.ALL}
        self.assertEqual(by_key["startup"].window_count, 4)
        self.assertEqual(by_key["startup"].startup_script, "quick_start_qbot_platform.py")
        self.assertEqual(by_key["play"].window_count, 1)
        self.assertEqual(by_key["play"].startup_script, "play.py")
        self.assertIn("play_qbot", by_key["play"].resource_path)
        self.assertEqual(by_key["forward_kin"].window_count, 3)
        self.assertEqual(by_key["forward_kin"].startup_script, "for_kin.py")
        self.assertEqual(by_key["inverse_kin"].window_count, 3)
        self.assertEqual(by_key["inverse_kin"].startup_script, "inv_kin.py")
        self.assertEqual(by_key["line_follow"].window_count, 2)
        self.assertEqual(by_key["line_follow"].startup_script, "line_following.py")
        self.assertIn("l3_line_following", by_key["line_follow"].resource_path)
        self.assertEqual(by_key["object_detection"].window_count, 2)
        self.assertEqual(by_key["object_detection"].startup_script, "obstacle_detection.py")
        scripts = {task.startup_script for task in TaskCatalog.ALL}
        self.assertEqual(len(scripts), len(TaskCatalog.ALL))

    def test_remote_command_targets_quanser_lab_folder(self) -> None:
        task = TaskCatalog.PLAY
        command = task.remote_command("192.168.2.204")
        self.assertIn(QUANSER_REMOTE_ROOT, command)
        self.assertIn("play_qbot/hardware/python", command)
        self.assertIn("play.py", command)
        self.assertIn("python3", command)
        encoded_ip = base64.b64encode(
            b"ipHost, ipDriver = '192.168.2.204', 'localhost'"
        ).decode()
        self.assertIn(encoded_ip, command)
        self.assertIn("os.fork()", command)
        self.assertIn(LAB_PYTHONPATH, command)
        self.assertIn("driver settle sleep not found", command)
        self.assertIn("exited before the driver started", command)
        self.assertIn("/tmp/qbotui_play.pid", command)
        self.assertIn("/tmp/qbotui_play.py", command)
        startup = TaskCatalog.STARTUP
        self.assertEqual(startup.remote_dir, DESKTOP_REMOTE_ROOT)
        startup_command = startup.remote_command("192.168.2.204")
        self.assertIn("/home/nvidia/Desktop", startup_command)
        self.assertIn("quick_start_qbot_platform.py", startup_command)
        self.assertIn("/tmp/qbotui_startup.pid", startup_command)
        subprocess.run(["bash", "-n", "-c", startup_command], check=True)
        stop = startup.remote_stop_command()
        self.assertIn("kill -INT", stop)
        self.assertIn("quarc_run -q", stop)
        self.assertIn("/tmp/qbotui_startup.pid", stop)
        subprocess.run(["bash", "-n", "-c", stop], check=True)

    def test_rewrite_ip_host_on_every_lab_script(self) -> None:
        root = Path(__file__).resolve().parents[1] / "Quanser"
        laptop = "192.168.2.204"
        for task in TaskCatalog.ALL:
            if task.key == "startup":
                script = root / task.startup_script
            else:
                script = root / task.resource_path / task.startup_script
            original = script.read_text()
            updated = rewrite_ip_host(original, laptop)
            self.assertIn(f"ipHost, ipDriver = '{laptop}', 'localhost'", updated)
            self.assertNotEqual(original, updated)
            self.assertIn("ipHost, ipDriver =", original)
            prepared = prepare_lab_script(original, laptop)
            self.assertIn("time.sleep(12)", prepared)
            self.assertNotIn("time.sleep(3)", prepared.split("quarc_run -r", 1)[1][:400])

    def test_local_quanser_scripts_exist(self) -> None:
        root = Path(__file__).resolve().parents[1] / "Quanser"
        self.assertTrue((root / "quick_start_qbot_platform.py").is_file())
        for task in TaskCatalog.ALL:
            if task.key == "startup":
                script = root / task.startup_script
            else:
                script = root / task.resource_path / task.startup_script
            self.assertTrue(script.is_file(), msg=f"missing {script}")
            if task.observer.observer_script.startswith("6_teaching"):
                observer = root / task.observer.observer_script
                self.assertTrue(observer.is_file(), msg=f"missing {observer}")
