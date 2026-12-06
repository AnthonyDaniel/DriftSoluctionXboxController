# Android feasibility and delivered app

## Delivered

`dist/ThonyControllerFix-android-debug.apk`

This is a fork of [GhostPad v3.2](https://github.com/Foxnet-Lab/GhostPad) (MIT)
configured for the requested deadzones:

- left stick: **60%** radial,
- right stick: **5%** radial,
- remaining travel rescaled to full range,
- deadzone slider extended to 95%.

It uses Shizuku (wireless ADB, **no root**), `EVIOCGRAB` to take the physical
controller exclusively, and `/dev/uhid` to present a genuine Xbox Wireless
Controller (`BUS_BLUETOOTH`, `045e:02fd`) to Android. This avoids duplicate
physical input and is accepted by games that reject `uinput`/`BUS_VIRTUAL`
devices. The Gradle source lives under `android/`; build it with
`.\gradlew assembleDebug` (or `./gradlew assembleDebug` on WSL/Linux).

## Requirements and one-time setup

1. Android 8.0+.
2. Shizuku installed and running (Wireless debugging or ADB).
3. Shizuku permission granted to the app.
4. Controller connected by Bluetooth or USB-OTG.
5. Start the service, then launch the game.

There is no zero-setup, non-root, system-wide route on stock Android: ordinary
apps cannot create a system input device, and Accessibility cannot synthesize
analog gamepad axes. Shizuku is the practical rootless bridge; the previous
"no root, no Shizuku" conclusion still applies.

## What was and was not verified

| Item | Status |
|---|---|
| APK build | Verified (`assembleDebug`, 14.7 MB) |
| Defaults 60% / 5% | Changed in source; fresh install |
| Android runtime | **Not tested**: no device attached (`adb devices` empty) |
| Genshin Impact | Not tested; inherits GhostPad's uhid approach |
| Anti-cheat | No bypass, no injection; the game sees a standard controller |

Do not interpret the build as proof that every game accepts it. Install it on
the phone with Shizuku and report the result.

## Why not a plain Android app

- `android.hardware.input.VirtualGamepad` is `@hide`/system-only.
- `InputManager.injectInputEvent` requires the signature-level `INJECT_EVENTS`
  permission.
- Accessibility can inject keys/touch, not a global analog gamepad.
- Root + `uinput` works but requires root (out of scope by default).
- Shizuku + `uhid` is the best rootless path and is what GhostPad implements.

## Why the Windows virtual pad is not an Android solution

The Windows bridge corrects input on the PC where it runs. A controller on
Android reports raw values; Android does not run the Windows driver or the
virtual pad.
