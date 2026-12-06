"""Hardware integration test: requires a physically connected controller.

Run explicitly with ``pytest -m hardware``. The test skips, never fakes, when
no controller is present.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from controller_fix.devices.xinput import XInputReader, XInputUnavailableError


def _background_app_running() -> bool:
    if sys.platform != "win32":
        return False
    result = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq ThonyControllerFix.exe"],
        capture_output=True,
        text=True,
        check=False,
    )
    return "ThonyControllerFix.exe" in result.stdout


@pytest.mark.hardware
def test_physical_controller_reports_a_normalized_state() -> None:
    hid = pytest.importorskip("pywinusb.hid")
    if not hid.HidDeviceFilter(vendor_id=0x045E).get_devices():
        pytest.skip("no physical Xbox HID device (a virtual pad alone is not enough)")
    try:
        reader = XInputReader()
    except XInputUnavailableError as exc:
        pytest.skip(str(exc))

    indices = reader.connected_indices()
    if not indices:
        pytest.skip("no XInput controller connected")
    if _background_app_running() and len(indices) < 2:
        pytest.skip("only the virtual pad is present; connect the physical controller")

    state = reader.read(indices[0])
    assert state is not None
    for value in (
        state.left.x,
        state.left.y,
        state.right.x,
        state.right.y,
    ):
        assert -1.0 <= value <= 1.0
    assert 0.0 <= state.left_trigger <= 1.0
    assert 0.0 <= state.right_trigger <= 1.0

    # Safe write: both motors at zero, verifying the vibration path exists.
    reader.set_vibration(indices[0], 0.0, 0.0)
