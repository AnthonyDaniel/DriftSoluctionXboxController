# Thony Controller Fix

Free, open-source **stick-drift compensation for Xbox controllers on Windows**, plus a
read-only research path for persistent hardware calibration.

The project reads a physical controller through **XInput**, filters the sticks in
software, and exposes the corrected input to games through a **virtual Xbox 360
controller** backed by the signed **ViGEmBus** driver. No driver replacement, no
kernel driver, and no administrator rights are required for the correction path.

> **AI-assisted development.** This project was built in part with AI assistance
> (Claude Code). Hardware-facing behavior was verified on the target controller;
> see [docs/INSTALL_VERIFICATION.md](docs/INSTALL_VERIFICATION.md) and
> [docs/PERFORMANCE.md](docs/PERFORMANCE.md). Treat AI-assisted code as you would
> any other open-source code: review it, test it, and report issues.

**Status: verified end-to-end on the target hardware.**

| Item | Value |
|---|---|
| Controller | Xbox One S 1708, USB `045e:02ea`, serial `3033363030303437383636383130` |
| Firmware | 5.11.3118.0 (USB `bcdDevice` 0x050b) |
| OS | Windows 11 |
| Virtual pad | ViGEmBus + vgamepad 0.1.0 (signed driver installed by the user) |
| GUI | PySide6 6.12 |

Measured on the target controller: the left stick rests at `(-0.018, +0.498)`
(49.8% of full scale). With the default `drift_repair` profile the virtual Xbox 360
pad reports `(0.000, 0.000)`. The right stick (about 2.8%) is also centered.

---

## What it does

- **Physical input** — reads the controller through XInput. No driver replacement,
  no kernel driver, no administrator rights.
- **Filtering engine** — independent left/right configuration; radial, per-axis
  (elliptical and asymmetric) and digital modes; asymmetric positive/negative
  thresholds; hysteresis; linear, exponential, aggressive and custom curves; input
  clamping; full output after crossing the deadzone.
- **Windows bridge** — physical controller → filter → virtual Xbox 360 pad. Buttons,
  D-pad, triggers and stick clicks pass through. Rumble requested by the game is
  forwarded from the virtual pad to the physical motors. A disconnect or error sends
  a neutral report immediately.
- **Calibration** — multi-sample resting-position analysis (median, p50/p95/max
  drift, jitter, MAD outliers, per-direction recommendations, stability score,
  circularity) with a percentile + safety-margin recommendation. A guided
  eight-direction capture releases the stick in each direction and measures the
  resting distribution and directional hysteresis.
- **Capture analysis** — decode GIP packets from a USBPcap pcap file.
- **Firmware audit** — fetch Microsoft's official feed, verify the package SHA-256,
  and parse its `rdhm` components without touching the controller.
- **Background application** — automatic start at logon, system tray, single
  instance, auto-detect/reconnect, neutral output on disconnect, resume recovery,
  and a crash-safe HidHide watchdog.
- **Desktop GUI** — dashboard, live input, deadzone editor, calibration, hardware
  diagnostics, diagnostics export, settings with light/dark themes.
- **GIP research probe** — GIP frame encoding/decoding, calibration read request
  and reply parsing, USB descriptor inspection, read-only by design.

---

## How it works on Windows

```text
┌──────────────────┐   XInput    ┌────────────────┐   vgamepad   ┌───────────────┐
│ Physical Xbox pad│ ──────────> │ Filter engine  │ ───────────> │ ViGEmBus      │
│ (Microsoft driver)│            │ (deadzone/curve)│              │ virtual X360  │
└──────────────────┘             └────────────────┘              └───────┬───────┘
        ▲                                  ▲                            │
        │ rumble forwarded                 │ profile / calibration      ▼
        └──────────────────────────────────┴──────────────────────>  Game
```

1. **Read.** The app opens one XInput slot and reads raw thumb values. XInput's own
   recommended deadzone is **not** applied, because the filter needs the true
   hardware center.
2. **Filter.** `FilterEngine` applies the active profile to the left and right sticks
   independently: deadzone shape, threshold, hysteresis, response curve and clamping.
   Buttons and triggers are forwarded unchanged.
3. **Write.** The corrected state is written to a virtual Xbox 360 controller through
   `vgamepad`, which talks to the signed ViGEmBus bus driver.
4. **Feedback and safety.** If the selected XInput slot is actually the virtual pad,
   the app detects the feedback loop and stops instead of feeding its own output back.
   On disconnect or error it sends a neutral report, so games never keep a stuck input.
5. **Duplicate handling.** The virtual pad is created at startup, so it is controller 0
   when the physical pad connects afterwards. If the physical pad was already connected
   at login, the tray warns that controller 0 is the physical one; reconnect the
   controller once. Optional **HidHide** support hides the physical HID device from
   games on USB only. See [docs/HIDHIDE_FINDINGS.md](docs/HIDHIDE_FINDINGS.md).

---

## Requirements

- **Windows 10 or 11, x64.**
- **Python 3.11+** (3.12 is used by the scripts).
- **Signed ViGEmBus driver.** The project never installs drivers automatically.
  Download it from <https://github.com/nefarius/ViGEmBus/releases> and approve the
  installer yourself. The driver installer needs administrator rights; the correction
  path itself does not.
- **Optional: HidHide**, for hiding the physical controller from games. Download it
  from the Nefarius releases page. The installer is **not** bundled in this repository.
- The **hardware research path** (GIP calibration read) needs the vendor interface
  bound to WinUSB (for example with Zadig). It is **not** needed for the software
  fallback.

---

## Quick start (from source)

```powershell
# from the repository root
.\scripts\setup.ps1     # create .venv and install dependencies
.\scripts\build.ps1     # run tests, then build with PyInstaller
.\scripts\install.ps1   # install per user and start in the tray
```

`install.ps1` copies the packaged application to
`%LOCALAPPDATA%\Programs\ThonyControllerFix`, creates a per-user logon task (with a
Startup-folder fallback if Task Scheduler denies it), installs a one-minute watchdog
task, registers the app with HidHide when present, creates a Start Menu shortcut, and
starts the application hidden in the system tray.

Closing the window hides it to the tray. The tray menu has correction on/off, start
with Windows, restart, restore original controller, logs and quit.

### Run without installing

```powershell
.\scripts\setup.ps1
.\scripts\run.ps1
```

### Manual setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,gui,virtual-controller,hardware]"
.\.venv\Scripts\python.exe -m controller_fix gui
```

### Recovery scripts

```powershell
.\scripts\emergency-recovery.ps1   # stop app, uncloak/unhide, restore access
.\scripts\disable-startup.ps1
.\scripts\enable-startup.ps1
.\scripts\uninstall.ps1
```

---

## Using the app

The desktop GUI has these pages:

| Page | Purpose |
|---|---|
| Dashboard | Connection status, drift severity, active profile, recommendation. |
| Live input | Raw and corrected stick values in real time. |
| Deadzone editor | Shape, threshold, hysteresis, curve and clamping per stick. |
| Calibration | Resting-position analysis and the guided eight-direction capture. |
| Hardware | Read-only GIP probe and controller information. |
| Diagnostics | Export a diagnostic bundle for troubleshooting. |
| Settings | Profiles, poll rate, themes, start-with-Windows. |

The GUI polls at 60 Hz. The bridge defaults to 250 Hz (configurable from 125 to
500 Hz). At 125 Hz the active cost roughly halves.

---

## Command line

```text
python -m controller_fix devices
python -m controller_fix monitor --profile drift_repair --seconds 10
python -m controller_fix calibrate --stick left --seconds 8 --json
python -m controller_fix bridge --profile drift_repair --hz 250
python -m controller_fix hardware --read-calibration
python -m controller_fix firmware --download
python -m controller_fix captures usb-capture.pcap --raw
python -m controller_fix gui
```

`monitor` shows raw and corrected values. `bridge` is the actual correction path games
use. `hardware` is read-only research and needs the vendor interface bound to WinUSB
(Zadig); it is not needed for the software fallback.

---

## Profiles

| Profile | Left | Right |
|---|---|---|
| `drift_repair` | radial 60% | radial 5% |
| `casual_gaming` | radial 10%, aggressive curve | radial 5%, aggressive curve |
| `keyboard_style` | digital, 40% per axis | radial 5% |
| `original` | no correction | no correction |

`asymmetric_repair` is generated from calibration data rather than a fixed preset
(`controller_fix.profiles.defaults.asymmetric_repair_from`). User profiles are saved
as JSON under `%LOCALAPPDATA%\ThonyControllerFix\profiles`.

---

## Architecture

```text
src/controller_fix/
    core/               configuration models and validation
    devices/            XInput reader (ctypes)
    protocols/          GIP framing and calibration messages
    hardware/           PyUSB transport and read-only probe
    calibration/        resting-position statistics
    filters/            stateful deadzone filters
    virtual_controller/ virtual pad contract and vgamepad backend
    services/           physical -> filter -> virtual bridge
    profiles/           built-in profiles and JSON storage
    diagnostics/        USBPcap capture reader
    firmware/           read-only firmware feed and package parsing
    gui/                PySide6 application
tests/
    unit/               filtering, calibration, protocol, bridge, config
    integration/        hardware bridge, hardware read, GUI smoke
    fixtures/           real measurements from the target controller
scripts/                setup, run, test, build, diagnostics, verification
docs/                   troubleshooting, installation, performance, firmware, Android
```

All code comments, docstrings and documentation are in **English** so the project is
usable by people who do not speak Spanish.

---

## Build a distributable

```powershell
.\scripts\build.ps1
```

Produces `dist\ThonyControllerFix\` and `dist\ThonyControllerFix-windows-x64.zip`
through PyInstaller. The build script does **not** install drivers.

---

## Tests

```powershell
.\scripts\test.ps1              # ruff + mypy + unit tests
.\scripts\test.ps1 -Hardware    # adds the physical controller tests
```

Coverage is 100% for `controller_fix.filters` and `controller_fix.calibration`
(statements and branches). Hardware tests **skip**, never fake, when no controller or
ViGEmBus is present.

---

## Measured performance

Hardware: AMD Ryzen 5 5500G, Windows 11, Python 3.12, ViGEmBus installed. Measured
2026-12-04 with `scripts/benchmark.py` and a sustained 250 Hz run.

| Path | Result |
|---|---|
| Read + filter, tight loop | 0.013 ms/frame mean, 0.020 ms p95, 79,028 frames/s |
| Read + filter + virtual pad, tight loop | 0.034 ms/frame mean, 0.070 ms p95 |
| Sustained 250 Hz at rest, duplicate reports suppressed | 1.56% of one core, 273 polls/s |
| Sustained 250 Hz while the sticks move | about 5% of one core |

No GPU is used and no network access is required at runtime.

---

## Known limitations

- **Persistent hardware deadzones on this controller.** The documented GIP calibration
  command (`0x1e`, read `0x0f`) is a stick/trigger range calibration, not a deadzone
  setting. xboxctl reports that the One S refuses calibration even on its latest
  firmware 5.23, and the target is on `5.11.3118.0`. The latest official package is
  5.23.6.0 (beta); no package adds a deadzone command, and no full firmware backup or
  rollback exists. See [docs/FIRMWARE_AUDIT.md](docs/FIRMWARE_AUDIT.md).
- **Android without root.** The Android OS does not allow a non-root app to remap
  gamepad input system-wide. Persistent hardware correction would have been the only
  route; it is unavailable on this firmware. See [docs/ANDROID.md](docs/ANDROID.md).
- **Writing controller calibration/NVMEM.** Disabled: no validated write command for
  this firmware, and no verified rollback.
- **pcapng.** Not parsed; export USBPcap captures as pcap.

---

## Troubleshooting

Start with [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md). Installation and live
verification evidence is in [docs/INSTALL_VERIFICATION.md](docs/INSTALL_VERIFICATION.md).
HidHide behavior is documented in [docs/HIDHIDE_FINDINGS.md](docs/HIDHIDE_FINDINGS.md).

---

## Safety and privacy

- **No persistent writes, no firmware flashing, no unsigned drivers.** These are out of
  scope by construction.
- The only driver involved in the normal path is the signed **ViGEmBus** bus driver,
  installed by the user.
- The hardware probe is **read-only**.
- The application runs locally. It needs no network access at runtime and sends no
  telemetry. Logs are written under `%LOCALAPPDATA%\ThonyControllerFix\logs`.

---

## Android

The `android/` directory contains a GhostPad-based fork (MIT) with the requested
60% left / 5% right default deadzones. It requires Shizuku (wireless ADB, no root) and
a connected controller. Build it locally with Gradle; the APK is **not** shipped in this
repository. It was built but not runtime-tested here because no Android device was
connected. See [docs/ANDROID.md](docs/ANDROID.md).

---

## License

MIT. See [LICENSE](LICENSE). Third-party research clones under `research/` are not
redistributed and keep their original licenses. The GhostPad fork under `android/`
keeps its MIT license and attribution.
