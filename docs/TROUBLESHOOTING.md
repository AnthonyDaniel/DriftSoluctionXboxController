# Troubleshooting

## The controller is not detected

1. Connect by USB first; Bluetooth pairing can take a few seconds.
2. `python -m controller_fix devices` must list an XInput slot.
3. Windows Settings -> Bluetooth & devices -> Controllers should show it.
4. Another application can still read it; XInput supports multiple readers. If in
   doubt, close Xbox Accessories and Steam.
5. If only the HID child (`045e:02ff`) exists without `045e:02ea`, the composite
   driver did not bind. Unplug and replug; check Device Manager for warnings.

## The virtual pad does not appear

- Install the signed ViGEmBus driver from
  <https://github.com/nefarius/ViGEmBus/releases>, then reboot.
- Check `Get-Service ViGEmBus` in PowerShell; it must exist.
- `vgamepad` must be installed in the same environment:
  `python -m pip install vgamepad`.
- After starting the bridge, `python -m controller_fix devices` should show two slots.
  The physical controller stays in its original slot; the virtual pad takes another.

## The virtual pad sits at -10% / -5% before any input

This is a verified ViGEmBus quirk: a freshly created target is at uninitialized
values and ignores an all-zero first report. The backend sends one small non-zero
report and then neutralizes. If you see off-center rest values, an older build is
running without that fix.

## "Input feedback loop detected"

The selected XInput slot is returning what the bridge wrote. That happens if the
virtual pad is selected as the source, or if the physical controller disappeared and
another device took its slot. Stop the bridge, reconnect the physical controller,
and select the slot that reports real stick movement.

## "Cannot configure device / operation not supported" in the Hardware tab

The Microsoft `dc1-controller` driver owns the vendor interface, so libusb cannot
claim it. This is expected and does not affect the correction path. For read-only GIP
research, bind the vendor interface of `VID_045E&PID_02EA` to WinUSB with Zadig.
Revert from Device Manager afterwards. The target firmware 5.11.3118.0 is below the
documented calibration floor, so the read is expected to time out or be rejected.

## Calibration recommends a very large deadzone

- The stick must be untouched for the whole capture.
- A worn potentiometer can rest tens of percent off-center; the recommendation is
  the 99th percentile plus 10%. Reduce the safety margin in code if it is too
  conservative for your tolerance.
- Outliers are excluded from the recommendation but still shown in `drift max`.
- If the resting position moves depending on the last movement, run the capture
  several times and use the largest recommendation.

## The bridge uses more CPU than expected

- At rest with a deadzone profile, duplicate reports are suppressed: about 1.6% of
  one core at 250 Hz on a Ryzen 5 5500G.
- While the sticks move, expect about 5% at 250 Hz. Lower the bridge rate to 125 Hz
  in Settings to roughly halve that.
- The GUI live view polls at 60 Hz; raising it to 250 Hz increases GUI cost.

## The game still drifts

- The bridge must be running and the game must read the **virtual** pad.
- Some games cache the controller list; restart the game after starting the bridge.
- If the game picks the physical pad, stop the bridge and start it before launching
  the game, or use HidHide to hide the physical pad from that game (not installed by
  this project).
- Bluetooth and USB expose the same controller; do not run two bridges for one pad.

## Rumble does not reach the controller

- Rumble is forwarded from the virtual pad to the physical motors through
  `XInputSetState`. The physical controller must be in the slot selected at bridge
  start.
- Stopping the bridge sends zero motor speeds; a rumble left running by a game is
  cleared on stop.
- This path is implemented and exercised by a zero-speed hardware test, but it has
  not been verified with a specific game title.

## Emergency recovery

- Click "Emergency stop"; the virtual pad is neutralized and closed.
- Close the app; the bridge thread is stopped and neutralized on exit.
- Unplugging the physical controller makes the bridge send neutral and stop updating.
- Uninstalling ViGEmBus removes the virtual pad; the physical controller is untouched.
