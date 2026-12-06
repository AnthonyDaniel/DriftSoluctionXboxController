from __future__ import annotations

import sys

import pytest

from controller_fix.devices.xinput import (
    XINPUT_GAMEPAD,
    XInputReader,
    normalize_thumb,
    normalize_trigger,
    state_from_gamepad,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(-32768, -1.0), (-16384, -16384 / 32767), (0, 0.0), (16384, 16384 / 32767), (32767, 1.0)],
)
def test_normalize_thumb_maps_signed_range(raw: int, expected: float) -> None:
    assert normalize_thumb(raw) == pytest.approx(expected)


def test_normalize_trigger_maps_unsigned_range() -> None:
    assert normalize_trigger(0) == 0.0
    assert normalize_trigger(255) == 1.0
    assert normalize_trigger(128) == pytest.approx(128 / 255)


def test_state_from_gamepad_maps_axes_triggers_and_buttons() -> None:
    gamepad = XINPUT_GAMEPAD()
    gamepad.sThumbLX = 16384
    gamepad.sThumbLY = -32768
    gamepad.sThumbRX = 0
    gamepad.sThumbRY = 32767
    gamepad.bLeftTrigger = 128
    gamepad.bRightTrigger = 0
    gamepad.wButtons = 0x1000 | 0x0010  # A + start

    state = state_from_gamepad(7, gamepad)

    assert state.packet_number == 7
    assert state.left.x == pytest.approx(16384 / 32767)
    assert state.left.y == -1.0
    assert state.right.x == 0.0
    assert state.right.y == 1.0
    assert state.left_trigger == pytest.approx(128 / 255)
    assert state.right_trigger == 0.0
    assert state.pressed_buttons == frozenset({"a", "start"})


@pytest.mark.skipif(sys.platform != "win32", reason="XInput is Windows-only")
def test_reader_rejects_out_of_range_slot() -> None:
    with pytest.raises(ValueError):
        XInputReader().read(4)
