# HidHide findings (Windows 11, HidHide 1.5.230)

Tested on the target controller with the official signed HidHide 1.5.230 driver.
The goal was to hide the physical controller from games while keeping it
available to this application.

## Results (corrected after the whitelist test)

| Transport | What was hidden | Non-whitelisted games see | Whitelisted app sees | Verdict |
|---|---|---|---|---|
| USB (`045e:02ea`, HID child `02ff`) | HID interface | **XInput slot still present** | XInput works | HID/DirectInput hidden; XInput duplicate remains on USB |
| Bluetooth (`045e:0b20`) | HID interface | **XInput slot disappears** | **XInput still works** | Duplicate eliminated; this is the production path |
| USB, IOCTL session blacklist | — | — | — | Not implemented in the signed 1.5.230 driver |
| Bluetooth, IOCTL session blacklist | — | — | — | Same |

Exact observations:

1. USB HID hidden: a non-whitelisted process still read XInput slot 0. The USB
   XInput path is independent of the HID interface.
2. Bluetooth HID hidden: a non-whitelisted process reports
   `No XInput controller detected`, while a **whitelisted executable**
   (`dist\xinput_probe.exe`, registered with `--app-reg`) still reads the
   physical slot. This is the feeder behavior the app uses.
3. The 1.5.230 release does not contain the `IOCTL_ADD_SESSION_BLACKLIST`
   (2056) / `IOCTL_CLR_SESSION_BLACKLIST` (2057) implementation present in
   upstream master. The signed driver returns `ERROR_INVALID_PARAMETER` (87).
4. Whitelisting `python.exe` was unreliable (a test process could not open the
   hidden HID), but the packaged `ThonyControllerFix.exe` and a small probe
   `.exe` are recognized correctly. The app self-verifies after hiding: if its
   own XInput loses the physical slot, it immediately unhides.

## Current behavior

- The packaged app registers itself in the HidHide whitelist and hides all
  physical Xbox HID devices (USB and Bluetooth), never the virtual pad
  (`PID_028E`).
- After hiding, the app reads its own XInput slot. If the physical is still
  visible to the app, the hide stays; if not, it is rolled back.
- **Bluetooth:** games see only the virtual pad. This forces Genshin (and other
  XInput titles) to use the corrected controller.
- **USB:** hiding does not remove the physical XInput from games, so the
  duplicate remains on USB; use Bluetooth for the complete fix.
- The virtual pad is created at startup. If the physical is connected later it
  takes slot 1; the app rehomes the virtual pad to slot 0 when the physical
  disconnects.

A crash-safe restore is provided by `scripts/watchdog.ps1` and
`scripts/emergency-recovery.ps1`: they run `--cloak-off` and `--dev-unhide` for
the paths saved in `%LOCALAPPDATA%\ThonyControllerFix\hidhide_state.json`.

## Why not disable the physical device automatically

`pnputil /disable-device` followed by recreating the virtual pad and enabling
the physical was tested. It returned `3010` (reboot required), did not move the
virtual pad to slot 0 reliably, and left the Bluetooth controller without XInput
until the device was re-enabled/restarted. It is not used by the application.

## Reproduction

```powershell
# USB HID hidden, XInput still visible:
HidHideCLI.exe --dev-hide "HID\VID_045E&PID_02FF&IG_00\..."
HidHideCLI.exe --cloak-on
python -m controller_fix devices

# Bluetooth hidden, XInput disappears:
HidHideCLI.exe --dev-hide "HID\{00001812-...}&Dev&VID_045e&PID_0b20..."
HidHideCLI.exe --cloak-on
python -m controller_fix devices
HidHideCLI.exe --cloak-off
HidHideCLI.exe --dev-unhide ...
```
