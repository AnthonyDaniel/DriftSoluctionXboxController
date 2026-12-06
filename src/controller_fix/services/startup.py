"""Task Scheduler integration for automatic start at user logon."""

from __future__ import annotations

import subprocess
from pathlib import Path

TASK_NAME = "ThonyControllerFix"
_CREATE_NO_WINDOW = 0x08000000


def startup_command(executable: Path) -> str:
    return f'"{executable}" --background'


def enable_command(command: str) -> bool:
    result = subprocess.run(
        [
            "schtasks",
            "/Create",
            "/F",
            "/SC",
            "ONLOGON",
            "/TN",
            TASK_NAME,
            "/TR",
            command,
        ],
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=_CREATE_NO_WINDOW,
        check=False,
    )
    return result.returncode == 0


def enable(executable: Path) -> bool:
    return enable_command(startup_command(executable))


def disable() -> bool:
    result = subprocess.run(
        ["schtasks", "/Delete", "/F", "/TN", TASK_NAME],
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=_CREATE_NO_WINDOW,
        check=False,
    )
    return result.returncode == 0


def is_enabled() -> bool:
    result = subprocess.run(
        ["schtasks", "/Query", "/TN", TASK_NAME],
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=_CREATE_NO_WINDOW,
        check=False,
    )
    return result.returncode == 0
