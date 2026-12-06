from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from controller_fix.services import startup


class Result:
    def __init__(self, returncode: int) -> None:
        self.returncode = returncode


def test_startup_command_quotes_the_executable() -> None:
    assert (
        startup.startup_command(Path(r"C:\Apps\Thony\ThonyControllerFix.exe"))
        == r'"C:\Apps\Thony\ThonyControllerFix.exe" --background'
    )


def test_enable_command_uses_logon_task(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[str]] = []

    def fake_run(args: list[str], **_: object) -> Result:
        captured.append(args)
        return Result(0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert startup.enable_command(r'"C:\App.exe" --background') is True
    args = captured[0]
    assert "/Create" in args
    assert "/SC" in args and args[args.index("/SC") + 1] == "ONLOGON"
    assert args[args.index("/TN") + 1] == startup.TASK_NAME
    assert args[args.index("/TR") + 1] == r'"C:\App.exe" --background'


def test_disable_reports_missing_task(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: Result(1))
    assert startup.disable() is False
    assert startup.is_enabled() is False
