# Installation verification (Windows 11)

Date: 2026-12-04. Installed build: **0.2.0**.

## Installed state

| Item | Value |
|---|---|
| Install directory | `%LOCALAPPDATA%\Programs\ThonyControllerFix` |
| Executable | `ThonyControllerFix.exe` (PyInstaller onedir, windowed) |
| Logon task | `ThonyControllerFix`, action `"...\ThonyControllerFix.exe" --background`, logon mode interactive |
| Watchdog | `ThonyControllerFixWatchdog`, every minute |
| Start Menu | `Thony Controller Fix.lnk` |
| HidHide | Signed 1.5.230 installed; app registered in the whitelist |
| ViGEmBus | Already installed by the user |
| Logs | `%LOCALAPPDATA%\ThonyControllerFix\logs\app.log` |

The task was created from an elevated install because non-elevated
`schtasks /Create /SC ONLOGON` returned "Access is denied". The task runs as the
logged-in user (`/RL LIMITED`), not elevated.

## Observed behavior

- Background start: process running from the installed path; no console window.
- Virtual pad: `Virtual pad identified at XInput slot 0` when no physical
  controller is present.
- Physical reconnect: log line
  `Correction active: physical slot 1 -> virtual 0` when the controller
  connected after startup. The handshake distinguishes the virtual pad from
  `ViGEmClient.get_index()` (which returned 1 once while XInput exposed slot 0).
- Single instance: a second launch exits; process count stays at 1.
- CPU at rest (virtual pad, no physical input): **0.31% of one core** over 5 s.
- Working set: **78.7 MB**.
- Emergency recovery: `emergency-recovery.ps1` stopped the app/task, uncloaked
  HidHide, and the task restarted the app with the virtual pad at slot 0.
- Full logoff/logon was not performed; the task action and manual `/Run` were
  verified.

## HidHide behavior (verified)

- The packaged app is whitelisted. With its **Bluetooth** physical HID hidden,
  a non-whitelisted process (a game) sees only the virtual pad; the whitelisted
  app still reads the physical XInput slot. This forces Genshin to the corrected
  virtual pad.
- On **USB**, hiding the HID does not remove the physical XInput from games;
  Bluetooth is the complete path.
- The app self-verifies after hiding: if its own XInput loses the physical slot,
  it immediately unhides. A one-minute watchdog and emergency script restore the
  device after a crash.
- The signed 1.5.230 driver lacks the upstream session-blacklist IOCTLs.

Latest observed state: external non-whitelisted `controller_fix devices` sees
only `slot 0` (virtual, neutral); the app log reports
`Correction active: physical slot 1 -> virtual 0` while the physical BT HID is
on the HidHide blacklist.

## Test status

- `pytest`: **140 passed, 1 skipped** (full run).
- `pytest -m hardware`: **2 skipped** when only the virtual pad is present
  (the physical controller was off at that moment).
- `ruff check .`: clean.
- `mypy --strict`: clean.
- The original 131 tests are preserved.

## Not verified

- Steam, Xbox Game Pass, Genshin Impact and the Windows Game Controller Tester
  UI: those applications are not installed on this PC. XInput slot visibility
  and the virtual pad were verified with `controller_fix devices`, not with each
  game.
- Sleep/resume: the 10-second gap recovery path is implemented, but no sleep
  cycle was performed.
- Android runtime: the APK was built, but no Android device was attached
  (`adb devices` empty).

## Repro

```powershell
Get-Process ThonyControllerFix
schtasks /Query /TN ThonyControllerFix /V /FO LIST
python -m controller_fix devices
Get-Content "$env:LOCALAPPDATA\ThonyControllerFix\logs\app.log" -Tail 20
```
