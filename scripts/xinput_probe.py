"""Diagnostic: read all XInput slots from a whitelisted process."""
import ctypes


class GAMEPAD(ctypes.Structure):
    _fields_ = [
        ("wButtons", ctypes.c_ushort),
        ("bLeftTrigger", ctypes.c_ubyte),
        ("bRightTrigger", ctypes.c_ubyte),
        ("sThumbLX", ctypes.c_short),
        ("sThumbLY", ctypes.c_short),
        ("sThumbRX", ctypes.c_short),
        ("sThumbRY", ctypes.c_short),
    ]


class STATE(ctypes.Structure):
    _fields_ = [("dwPacketNumber", ctypes.c_uint32), ("Gamepad", GAMEPAD)]


xinput = ctypes.WinDLL("xinput1_4.dll")
xinput.XInputGetState.argtypes = [ctypes.c_uint32, ctypes.POINTER(STATE)]
xinput.XInputGetState.restype = ctypes.c_uint32

for slot in range(4):
    state = STATE()
    result = xinput.XInputGetState(slot, ctypes.byref(state))
    if result == 0:
        gamepad = state.Gamepad
        print(
            f"slot {slot}: packet={state.dwPacketNumber} "
            f"L=({gamepad.sThumbLX},{gamepad.sThumbLY}) "
            f"R=({gamepad.sThumbRX},{gamepad.sThumbRY})",
            flush=True,
        )
    else:
        print(f"slot {slot}: disconnected ({result})", flush=True)
