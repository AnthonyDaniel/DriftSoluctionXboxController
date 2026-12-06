"""HidHide integration through its official CLI and IOCTL contract.

Verified behavior on HidHide 1.5.230 / Windows 11:

- Hiding a **USB** controller's HID interface does not remove its XInput device
  from games, so it only helps raw-HID/DirectInput consumers.
- Hiding a **Bluetooth** controller's HID interface *also* removes XInput, for
  every process including our own, because the XInput stack opens that HID
  device. Bluetooth devices are therefore never hidden here.

The signed 1.5.230 driver does not implement the session blacklist IOCTLs
(2056/2057) from upstream master, so a crash can leave a persistent hide. The
session state file plus the independent watchdog/emergency scripts handle that.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

GENERIC_READ = 0x80000000
OPEN_EXISTING = 3
FILE_SHARE_ALL = 7

IOCTL_GET_BLACKLIST = 0x80016008
IOCTL_SET_BLACKLIST = 0x8001600C
IOCTL_GET_ACTIVE = 0x80016010
IOCTL_SET_ACTIVE = 0x80016014

_CREATE_NO_WINDOW = 0x08000000
_XBOX_VENDOR = "VID_045E"
_STATE_FILE = "hidhide_state.json"


class HidHideError(RuntimeError):
    """Raised when HidHide is unavailable or rejects an operation."""


@dataclass(frozen=True, slots=True)
class GamingDevice:
    instance_path: str
    base_container: str
    symbolic_link: str
    description: str

    @property
    def is_usb(self) -> bool:
        return self.base_container.upper().startswith("USB\\")

    @property
    def is_bluetooth(self) -> bool:
        return self.base_container.upper().startswith("BTH")

    @property
    def is_virtual_xbox360(self) -> bool:
        # ViGEm's virtual pad is HID VID_045E/PID_028E; never hide it.
        return "PID_028E" in self.instance_path.upper() or "PID_028E" in self.base_container.upper()

    @property
    def is_physical_usb(self) -> bool:
        return (
            self.is_usb
            and not self.is_virtual_xbox360
            and (
                "PID_02EA" in self.base_container.upper()
                or "PID_02FF" in self.instance_path.upper()
            )
        )

    @property
    def is_physical_controller(self) -> bool:
        if self.is_virtual_xbox360:
            return False
        if self.is_physical_usb:
            return True
        return self.is_bluetooth and "VID_045E" in self.instance_path.upper()


@dataclass(frozen=True, slots=True)
class HideSnapshot:
    paths: tuple[str, ...]
    previous_active: bool


class HidHideClient:
    """Typed wrapper over the official CLI JSON and the driver IOCTLs."""

    def __init__(self, cli_path: Path | None = None) -> None:
        resolved = cli_path if cli_path is not None else find_cli()
        if resolved is None:
            raise HidHideError("HidHideCLI.exe not found")
        self._cli: Path = resolved

    @classmethod
    def probe(cls) -> HidHideClient | None:
        try:
            return cls()
        except HidHideError:
            return None

    @property
    def cli_path(self) -> Path:
        return self._cli

    def _open(self) -> int:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [
            ctypes.c_wchar_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
        ]
        kernel.CreateFileW.restype = ctypes.c_void_p
        handle = kernel.CreateFileW(
            "\\\\.\\HidHide",
            GENERIC_READ,
            FILE_SHARE_ALL,
            None,
            OPEN_EXISTING,
            0,
            None,
        )
        if handle == ctypes.c_void_p(-1).value:
            raise HidHideError(f"cannot open HidHide device ({ctypes.get_last_error()})")
        return int(handle)

    @staticmethod
    def _close(handle: int) -> None:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.CloseHandle.restype = ctypes.c_int
        kernel.CloseHandle(ctypes.c_void_p(handle))

    def _ioctl(self, code: int, payload: bytes | None, output_size: int = 0) -> bytes:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.DeviceIoControl.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_void_p,
        ]
        kernel.DeviceIoControl.restype = ctypes.c_int
        handle = self._open()
        try:
            input_buffer = (
                None if payload is None else ctypes.create_string_buffer(payload, len(payload))
            )
            output_buffer = ctypes.create_string_buffer(output_size) if output_size else None
            needed = ctypes.c_uint32(0)
            ok = kernel.DeviceIoControl(
                handle,
                code,
                input_buffer,
                0 if payload is None else len(payload),
                output_buffer,
                output_size,
                ctypes.byref(needed),
                None,
            )
            if not ok:
                raise HidHideError(f"IOCTL {code:#x} failed ({ctypes.get_last_error()})")
            return output_buffer.raw[: needed.value] if output_buffer is not None else b""
        finally:
            self._close(handle)

    def active(self) -> bool:
        data = self._ioctl(IOCTL_GET_ACTIVE, None, 1)
        return bool(data[0])

    def blacklist(self) -> tuple[str, ...]:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.DeviceIoControl.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_void_p,
        ]
        kernel.DeviceIoControl.restype = ctypes.c_int
        handle = self._open()
        try:
            size = ctypes.c_uint32(0)
            kernel.DeviceIoControl(
                handle, IOCTL_GET_BLACKLIST, None, 0, None, 0, ctypes.byref(size), None
            )
            buffer = ctypes.create_string_buffer(size.value)
            if not kernel.DeviceIoControl(
                handle,
                IOCTL_GET_BLACKLIST,
                None,
                0,
                buffer,
                size.value,
                ctypes.byref(size),
                None,
            ):
                raise HidHideError(f"cannot read blacklist ({ctypes.get_last_error()})")
            text = buffer.raw[: size.value].decode("utf-16-le")
            return tuple(part for part in text.split("\0") if part)
        finally:
            self._close(handle)

    def set_blacklist(self, paths: tuple[str, ...]) -> None:
        payload = ("\0".join(paths) + "\0\0").encode("utf-16-le")
        self._ioctl(IOCTL_SET_BLACKLIST, payload)

    def set_active(self, active: bool) -> None:
        self._ioctl(IOCTL_SET_ACTIVE, b"\x01" if active else b"\x00")

    def ensure_whitelisted(self, executable: Path) -> None:
        result = self._run("--app-reg", str(executable))
        if result.returncode != 0:
            raise HidHideError(result.stderr.strip() or "app-reg failed")

    def gaming_devices(self) -> list[GamingDevice]:
        result = self._run("--dev-gaming")
        if result.returncode != 0:
            raise HidHideError(result.stderr.strip() or "dev-gaming failed")
        payload = json.loads(result.stdout)
        devices: list[GamingDevice] = []
        for group in payload:
            for device in group.get("devices", []):
                devices.append(
                    GamingDevice(
                        instance_path=device.get("deviceInstancePath", ""),
                        base_container=device.get("baseContainerDeviceInstancePath", ""),
                        symbolic_link=device.get("symbolicLink", ""),
                        description=device.get("description", ""),
                    )
                )
        return devices

    def controller_devices(self) -> list[GamingDevice]:
        return [
            device
            for device in self.gaming_devices()
            if _XBOX_VENDOR in device.instance_path.upper()
        ]

    def hide(self, paths: tuple[str, ...]) -> HideSnapshot | None:
        unique = tuple(dict.fromkeys(paths))
        if not unique:
            return None
        previous_active = self.active()
        current = self.blacklist()
        merged = tuple(dict.fromkeys((*current, *unique)))
        self.set_blacklist(merged)
        self.set_active(True)
        return HideSnapshot(paths=unique, previous_active=previous_active)

    def restore(self, snapshot: HideSnapshot) -> None:
        current = self.blacklist()
        remaining = tuple(path for path in current if path not in snapshot.paths)
        self.set_blacklist(remaining)
        self.set_active(snapshot.previous_active)

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(self._cli), *args],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=_CREATE_NO_WINDOW,
            check=False,
        )


def find_cli() -> Path | None:
    candidates = [
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        / "Nefarius Software Solutions"
        / "HidHide"
        / "x64"
        / "HidHideCLI.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
        / "Nefarius Software Solutions"
        / "HidHide"
        / "x64"
        / "HidHideCLI.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def state_path() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home()
    return root / "ThonyControllerFix" / _STATE_FILE


def save_snapshot(snapshot: HideSnapshot) -> None:
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"paths": list(snapshot.paths), "previous_active": snapshot.previous_active}
        ),
        encoding="utf-8",
    )


def load_snapshot() -> HideSnapshot | None:
    path = state_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return HideSnapshot(
            paths=tuple(str(item) for item in data["paths"]),
            previous_active=bool(data["previous_active"]),
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None


def clear_snapshot() -> None:
    state_path().unlink(missing_ok=True)
