# Firmware audit: Xbox One S 1708 (CRET)

Date: 2026-12-04. Device: `045e:02ea`, serial `3033363030303437383636383130`,
reported firmware `5.11.3118.0`, USB `bcdDevice 0x050b`.

## Decision

**No firmware was written.** The update is technically available but fails the
preconditions required for a safe permanent modification:

1. There is no firmware readback, so the original image cannot be backed up.
2. Microsoft's feed publishes only the latest package; the installed
   `5.11.3118.0` package is not available for rollback.
3. The latest package is tagged **beta**.
4. Even after updating, this model cannot store a deadzone: xboxctl documents
   that an Xbox One S refuses calibration even on its latest firmware 5.23
   (reply `0f 01`), and no GIP command configures a deadzone.

A flash would therefore risk the controller for no functional gain.

## Official feed (verified live)

`https://aka.ms/xboxaccessoriesfwcdnpcga` → feed `pc_ga 1.0.0.23`

| Field | Value |
|---|---|
| Device id | `045E_02EA` |
| Codename | `cret` |
| Required minimum | `3.1.1221.0` |
| Latest file | `CRET_045E_02EA_v_5_23_6_0_h_AZDo_HtQUW8EyQpUwUP66UomNyKFDktVpGrJvaXjcR0=.bin` |
| Latest version | **5.23.6.0** |
| Tag | **beta** |
| SHA-256 (base64url, in file name) | `AZDo_HtQUW8EyQpUwUP66UomNyKFDktVpGrJvaXjcR0=` |

`python -m controller_fix firmware --download` downloads the file, verifies the
SHA-256 from its name, and parses the `rdhm` container. Verified package:

| Component | Version | Bytes | Target address |
|---|---|---|---|
| 4 | 5.23.330.0 | 516,096 | `0x10027000` |
| 3 | 5.23.6.0 | 516,096 | `0x10027000` |
| 2 | 5.23.6.0 | 139,264 | `0x10005000` |

The bootloader component (id 1) is not present in the package, so UFU does not
write it. That reduces one failure mode; it is not a rollback mechanism.

## Why this cannot produce the requested deadzones

- xboxctl's `docs/index.md`: the One S has **no calibration code** on its latest
  firmware 5.23 and refuses the calibration read; `src/gip/calibration.rs` records
  the exact reply `0f 01` from a One S on 5.22.
- Calibration, where supported, changes the reported minimum/maximum and center
  mapping. It is stored by the controller in NVM, but it is **not** an inner
  deadzone, sensitivity curve, or per-axis threshold.
- The firmware strings scan of the verified package contains factory calibration
  NVM record handling (`InitializeNvData: ... Calibration record`), but no
  deadzone setting and no evidence of a user-facing deadzone command.
- No public GIP command configures a deadzone. The Xbox Accessories calibration
  path on Series controllers is still range/center calibration.

Therefore requirement 7 (60% left / 5% right radial deadzone in NVM) has no
protocol path on this model, before or after a firmware update.

## Windows execution path

- xboxctl releases target Linux (x86_64/aarch64) and Apple Silicon macOS; there
  is no Windows build. It uses libusb (`rusb`).
- On this PC, libusb enumerates `045e:02ea` (`bcdDevice 0x050b`, interrupt
  endpoints `0x02`/`0x82`) but cannot open it: the Microsoft `dc1-controller`
  driver owns the vendor interface.
- A Windows run would require binding that interface to WinUSB (Zadig) or
  passing the device to WSL/`usbipd`. Neither changes the outcome above.

## 1708 → 1914 conversion

Not executed and not recommended.

- DriftGuard's public controller page does not document a 1708-to-1914
  conversion; it only lists Xbox One S/X calibration support.
- Third-party coverage describes such a conversion as experimental, requiring
  specific firmware versions, WinUSB and a firmware flasher, with an explicit
  brick warning; no procedure, commands or rollback are published.
- Model 1914 is different hardware (Series controller). A firmware identity
  change does not add a hardware deadzone setting, and it is not reversible with
  public tools.
- The user explicitly required specific approval, compatibility verification and
  a recovery path before this conversion. None of those exist publicly.

## DriftGuard reference

DriftGuard claims permanent calibration (center/range) written to controller
memory for Xbox One S/X 1708, including via Android. That is calibration, not a
deadzone. Its protocol and implementation are proprietary; this project does not
copy, bypass or reproduce them. Using the free web tool would still not store a
60%/5% deadzone.

## What would make a flash defensible

1. A verified full firmware dump of the exact installed version, or an official
   recovery image for `5.11.3118.0`.
2. A vendor-supported recovery procedure if an update fails mid-write.
3. A stable (not beta) package, or explicit written acceptance of the brick risk.
4. Evidence that the target firmware adds the desired capability. Today the
   evidence says the opposite for One S calibration and there is no deadzone
   command at all.

Until 1-3 exist, the safe and working correction remains the Windows virtual-pad
bridge, which was verified on this exact controller (physical 49.8% drift →
virtual `0.000, 0.000`).

## Sources

- [xboxctl protocol documentation](https://bb441db.github.io/xboxctl/protocol/)
- [xboxctl calibration source](https://github.com/bb441db/xboxctl/blob/main/src/gip/calibration.rs)
- [xboxctl usage and calibration notes](https://bb441db.github.io/xboxctl/)
- [Microsoft firmware feed](https://aka.ms/xboxaccessoriesfwcdnpcga)
- [DriftGuard controllers page](https://driftguard.app/controllers.html)
- [Windows Central: DriftGuard calibration coverage](https://www.windowscentral.com/gaming/xbox/driftguard-xbox-stick-drift)
- [El Chapuzas Informático: conversion report](https://elchapuzasinformatico.com/2026/05/driftguard-calibrar-mando-xbox-problemas-de-drift/)
