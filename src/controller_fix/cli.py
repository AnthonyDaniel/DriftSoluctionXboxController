"""Command-line diagnostics for physical controllers.

This is the first usable surface of the project: it proves the read path and
the filter engine against the real controller before the GUI or the virtual
controller exist.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from collections.abc import Sequence
from pathlib import Path

from controller_fix.calibration.analysis import RestAnalysis, Sample, analyze_rest
from controller_fix.devices.xinput import (
    MAX_CONTROLLERS,
    ControllerState,
    XInputError,
    XInputReader,
)
from controller_fix.diagnostics import (
    USBPcapError,
    extract_gip_packets,
    read_usbpcap,
)
from controller_fix.filters.engine import FilterEngine
from controller_fix.hardware.probe import read_calibration
from controller_fix.hardware.usb_transport import (
    GipUsbTransport,
    UsbTransportError,
    UsbUnavailableError,
    describe_device,
    find_xbox_devices,
)
from controller_fix.profiles.defaults import DEFAULT_PROFILES, asymmetric_repair_from
from controller_fix.profiles.store import ProfileError, ProfileStore
from controller_fix.protocols.gip import CalibrationRead, CalibrationRejected
from controller_fix.services.bridge import BridgeError, ControllerBridge
from controller_fix.virtual_controller import VgamepadController, VirtualControllerError

_POLL_INTERVAL = 1.0 / 60.0


def _pick_slot(reader: XInputReader, requested: int | None) -> int:
    if requested is not None:
        if not 0 <= requested < MAX_CONTROLLERS:
            raise SystemExit(f"--slot must be in [0, {MAX_CONTROLLERS})")
        if reader.read(requested) is None:
            raise SystemExit(f"no controller in XInput slot {requested}")
        return requested
    indices = reader.connected_indices()
    if not indices:
        raise SystemExit(
            "no XInput controller detected; connect the controller over USB or Bluetooth"
        )
    return indices[0]


def _format_sticks(state: ControllerState) -> str:
    buttons = ",".join(sorted(state.pressed_buttons)) or "-"
    return (
        f"L=({state.left.x:+.3f},{state.left.y:+.3f}) "
        f"R=({state.right.x:+.3f},{state.right.y:+.3f}) "
        f"LT={state.left_trigger:.2f} RT={state.right_trigger:.2f} "
        f"buttons={buttons}"
    )


def command_devices(_: argparse.Namespace) -> int:
    reader = XInputReader()
    connected = reader.connected_indices()
    if not connected:
        print("No XInput controller detected.")
        return 1
    for index in connected:
        state = reader.read(index)
        assert state is not None
        print(f"slot {index}: packet={state.packet_number} {_format_sticks(state)}")
    return 0


def command_monitor(args: argparse.Namespace) -> int:
    reader = XInputReader()
    slot = _pick_slot(reader, args.slot)
    engine = FilterEngine(DEFAULT_PROFILES[args.profile])
    print(f"slot {slot} profile={args.profile} (Ctrl+C to stop)")
    started = time.monotonic()
    try:
        while args.seconds <= 0 or time.monotonic() - started < args.seconds:
            state = reader.read(slot)
            if state is None:
                print("\nController disconnected.")
                return 1
            corrected_left, corrected_right = engine.apply(
                (state.left.x, state.left.y),
                (state.right.x, state.right.y),
            )
            print(
                "\r"
                f"raw L=({state.left.x:+.3f},{state.left.y:+.3f}) "
                f"R=({state.right.x:+.3f},{state.right.y:+.3f}) | "
                f"fixed L=({corrected_left[0]:+.3f},{corrected_left[1]:+.3f}) "
                f"R=({corrected_right[0]:+.3f},{corrected_right[1]:+.3f})",
                end="",
                flush=True,
            )
            time.sleep(_POLL_INTERVAL)
    except KeyboardInterrupt:
        pass
    finally:
        print()
    return 0


def _analysis_to_dict(analysis: RestAnalysis) -> dict[str, object]:
    return {
        "sample_count": analysis.sample_count,
        "center": {"x": analysis.center_x, "y": analysis.center_y},
        "drift": {
            "p50": analysis.drift_p50,
            "p95": analysis.drift_p95,
            "max": analysis.drift_max,
        },
        "jitter_rms": analysis.jitter_rms,
        "stability_score": analysis.stability_score,
        "outlier_count": analysis.outlier_count,
        "recommended_radius": analysis.recommended_radius,
        "recommended_x": {
            "positive": analysis.recommended_x.positive,
            "negative": analysis.recommended_x.negative,
        },
        "recommended_y": {
            "positive": analysis.recommended_y.positive,
            "negative": analysis.recommended_y.negative,
        },
    }


def _percent(value: float) -> str:
    return f"{value * 100.0:.1f}%"


def command_calibrate(args: argparse.Namespace) -> int:
    reader = XInputReader()
    slot = _pick_slot(reader, args.slot)
    print(f"slot {slot}: release the {args.stick} stick and do not touch it for {args.seconds:g}s")
    samples: list[Sample] = []
    started = time.monotonic()
    while time.monotonic() - started < args.seconds:
        state = reader.read(slot)
        if state is None:
            print("\nController disconnected during calibration.")
            return 1
        stick = state.left if args.stick == "left" else state.right
        samples.append(Sample(x=stick.x, y=stick.y))
        time.sleep(1.0 / 250.0)

    if len(samples) < 30:
        print(f"Only {len(samples)} samples collected; calibration needs at least 30.")
        return 1

    analysis = analyze_rest(samples)
    if args.json:
        print(json.dumps(_analysis_to_dict(analysis), indent=2))
    else:
        print(f"samples={analysis.sample_count} outliers={analysis.outlier_count}")
        print(f"center=({analysis.center_x:+.4f},{analysis.center_y:+.4f})")
        print(
            "drift p50/p95/max="
            f"{_percent(analysis.drift_p50)}/{_percent(analysis.drift_p95)}/"
            f"{_percent(analysis.drift_max)}"
        )
        print(
            f"jitter_rms={_percent(analysis.jitter_rms)} "
            f"stability={analysis.stability_score:.2f}"
        )
        print(f"recommended radial deadzone={_percent(analysis.recommended_radius)}")
        print(
            "recommended per-axis "
            f"X=+{_percent(analysis.recommended_x.positive)}/"
            f"-{_percent(analysis.recommended_x.negative)} "
            f"Y=+{_percent(analysis.recommended_y.positive)}/"
            f"-{_percent(analysis.recommended_y.negative)}"
        )

    if args.save:
        config = asymmetric_repair_from(analysis)
        path = ProfileStore().save(args.save, config)
        print(f"saved profile {args.save!r} to {path}")
    return 0


def command_firmware(args: argparse.Namespace) -> int:
    from controller_fix.firmware import (
        FirmwareFeedError,
        Package,
        RdhmError,
        Version,
        download,
        fetch_feed,
        parse_rdhm,
    )

    try:
        feed = fetch_feed()
        device = feed.device(0x045E, 0x02EA)
        if device is None:
            print("Microsoft's feed has no entry for 045E_02EA.", file=sys.stderr)
            return 2
        if not device.files:
            print(f"Feed entry {device.identifier} lists no firmware.", file=sys.stderr)
            return 2
        file = device.files[0]
        current = Version.parse(args.current)
    except (FirmwareFeedError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    package: Package | None = None
    path: Path | None = None
    if args.download:
        try:
            path = download(feed, file)
            package = parse_rdhm(path.read_bytes())
        except (FirmwareFeedError, RdhmError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

    update_available = file.version > current
    if args.json:
        payload: dict[str, object] = {
            "feed": {"name": feed.name, "version": feed.version},
            "device": {
                "id": device.identifier,
                "codename": device.codename,
                "required": [str(version) for version in device.required],
            },
            "latest": {
                "version": str(file.version),
                "tag": file.tag,
                "file": file.name,
                "sha256_base64url": file.expected_hash,
            },
            "current": str(current),
            "update_available": update_available,
            "download": str(path) if path is not None else None,
            "hardware_deadzone_possible": False,
            "firmware_written": False,
        }
        if package is not None:
            payload["package"] = {
                "vendor_id": f"{package.vendor_id:04x}",
                "product_id": f"{package.product_id:04x}",
                "version": str(package.version),
                "components": [
                    {
                        "id": component.identifier,
                        "version": str(component.version),
                        "bytes": len(component.data),
                        "critical": component.is_critical,
                    }
                    for component in package.components
                ],
            }
        print(json.dumps(payload, indent=2))
        return 0

    print(f"feed: {feed.name} {feed.version}")
    print(
        f"device: {device.identifier} ({device.codename}), "
        f"required >= {', '.join(str(version) for version in device.required) or 'none'}"
    )
    print(f"latest: {file.version} [tag={file.tag or 'stable'}] {file.name}")
    print(f"hash: {file.expected_hash} (verified on download)")
    print(f"current: {current} -> {'update available' if update_available else 'up to date'}")
    if package is not None:
        print(
            f"package: {path} -> {package.version} for "
            f"{package.vendor_id:04x}:{package.product_id:04x}"
        )
        for component in package.components:
            critical = " critical" if component.is_critical else ""
            print(
                f"  component {component.identifier}: {component.version} "
                f"{len(component.data)} bytes at {component.target_address:#010x}{critical}"
            )
    print("")
    print("Read-only audit: no firmware was written to the controller.")
    print("Blockers, with sources:")
    print("  - xboxctl reports that an Xbox One S refuses calibration even on its latest")
    print("    firmware 5.23 (reply 0f 01); a firmware update cannot add a deadzone command.")
    print("  - UFU has no firmware readback and the feed publishes only the latest package,")
    print("    so a full backup or verified rollback to 5.11.3118.0 is not available.")
    print("  - The official package is tagged beta and the feed minimum is "
          f"{', '.join(str(version) for version in device.required) or 'unspecified'}.")
    return 0


def command_captures(args: argparse.Namespace) -> int:
    try:
        transfers = read_usbpcap(Path(args.capture))
    except (OSError, USBPcapError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    packets = extract_gip_packets(transfers)
    print(f"USB transfers: {len(transfers)} | GIP packets: {len(packets)}")
    if args.raw:
        for transfer in transfers:
            print(
                f"  {transfer.timestamp:.6f} {transfer.direction} "
                f"{transfer.transfer_name} ep=0x{transfer.endpoint:02x} "
                f"len={len(transfer.data)} {transfer.data.hex(' ')}"
            )
    for packet in packets:
        print(
            f"  cmd=0x{packet.command:02x} flags=0x{packet.flags:02x} "
            f"seq={packet.sequence} payload={packet.payload.hex(' ')}"
        )
    return 0


def command_gui(args: argparse.Namespace) -> int:
    try:
        from controller_fix.gui.app import main as gui_main
    except ImportError as exc:
        print(
            f"PySide6 is required for the GUI: {exc}. Install with: pip install PySide6",
            file=sys.stderr,
        )
        return 1
    return gui_main(["--background"] if args.background else [])


def command_bridge(args: argparse.Namespace) -> int:
    reader = XInputReader()
    slot = _pick_slot(reader, args.slot)
    try:
        output = VgamepadController(
            vibration_sink=lambda left, right: reader.set_vibration(slot, left, right)
        )
    except VirtualControllerError as exc:
        print(f"Virtual controller unavailable: {exc}", file=sys.stderr)
        return 1

    bridge = ControllerBridge(
        reader,
        FilterEngine(DEFAULT_PROFILES[args.profile]),
        output,
        source_slot=slot,
        poll_hz=args.hz,
    )
    stop = threading.Event()
    timer: threading.Timer | None = None
    if args.seconds > 0:
        timer = threading.Timer(args.seconds, stop.set)
        timer.daemon = True
        timer.start()

    print(
        f"physical slot {slot} -> virtual Xbox 360 pad | "
        f"profile={args.profile} | {args.hz:g} Hz"
    )
    print("Ctrl+C stops the bridge and returns the controller to normal.")
    try:
        stats = bridge.run(stop)
    except KeyboardInterrupt:
        stats = bridge.stats
        print()
    except BridgeError as exc:
        print(f"bridge stopped: {exc}", file=sys.stderr)
        return 1
    finally:
        if timer is not None:
            timer.cancel()
        bridge.close()
    print(
        f"polls={stats.polls} disconnects={stats.disconnects} errors={stats.errors}"
    )
    return 0


def command_hardware(args: argparse.Namespace) -> int:
    try:
        devices = find_xbox_devices()
    except UsbUnavailableError as exc:
        print(f"USB backend unavailable: {exc}")
        return 1
    if not devices:
        print(
            "Controller not visible to libusb. If it is connected, the vendor "
            "interface must be bound to WinUSB (Zadig) for GIP access."
        )
        return 1

    for device in devices:
        info = describe_device(device)
        print(
            f"USB {info.vendor_id:04x}:{info.product_id:04x} "
            f"bus={info.bus} address={info.address} bcdDevice=0x{info.bcd_device:04x}"
        )
        print(
            f"  serial={info.serial_number!r} product={info.product!r} "
            f"manufacturer={info.manufacturer!r}"
        )
        for endpoint in info.endpoints:
            print(
                f"  endpoint 0x{endpoint.address:02x} {endpoint.direction} "
                f"{endpoint.transfer_type} max_packet={endpoint.max_packet_size}"
            )

    if not args.read_calibration:
        return 0

    try:
        with GipUsbTransport(devices[0]) as transport:
            result = read_calibration(transport)
    except UsbTransportError as exc:
        print(f"USB transport error: {exc}")
        return 1

    print(f"packets observed: {len(result.packets)}")
    for packet in result.packets:
        print(
            f"  cmd=0x{packet.command:02x} flags=0x{packet.flags:02x} "
            f"seq={packet.sequence} payload={packet.payload.hex(' ')}"
        )
    if result.calibration is None:
        print(
            "No calibration reply. Firmware below 5.19.3221.0 does not answer this "
            "command; the target 5.11.3118.0 is expected to time out or reject it."
        )
        return 1
    if isinstance(result.calibration, CalibrationRejected):
        print(f"Calibration read rejected with code {result.calibration.code}.")
        return 1
    assert isinstance(result.calibration, CalibrationRead)
    print(f"calibration status=0x{result.calibration.status:02x}")
    for name, stick in result.calibration.sticks.items():
        print(
            f"  {name} stick: h=({stick.horizontal_min},{stick.horizontal_max}) "
            f"v=({stick.vertical_min},{stick.vertical_max}) "
            f"center=({stick.center_x:.0f},{stick.center_y:.0f}) "
            f"configured={stick.is_configured}"
        )
    for name, trigger in result.calibration.triggers.items():
        print(
            f"  {name} trigger: range=({trigger.minimum},{trigger.maximum}) "
            f"configured={trigger.is_configured}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="thony-controller-fix",
        description="Xbox controller drift diagnostics and software correction",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    devices = subcommands.add_parser("devices", help="list connected XInput controllers")
    devices.set_defaults(handler=command_devices)

    monitor = subcommands.add_parser("monitor", help="show raw and corrected stick input")
    monitor.add_argument("--profile", choices=sorted(DEFAULT_PROFILES), default="drift_repair")
    monitor.add_argument("--seconds", type=float, default=5.0, help="0 means run forever")
    monitor.add_argument("--slot", type=int, default=None)
    monitor.set_defaults(handler=command_monitor)

    bridge = subcommands.add_parser(
        "bridge", help="filter the physical controller into a virtual Xbox 360 pad"
    )
    bridge.add_argument("--profile", choices=sorted(DEFAULT_PROFILES), default="drift_repair")
    bridge.add_argument("--slot", type=int, default=None)
    bridge.add_argument("--hz", type=float, default=250.0)
    bridge.add_argument("--seconds", type=float, default=0.0, help="0 means run forever")
    bridge.set_defaults(handler=command_bridge)

    calibrate = subcommands.add_parser(
        "calibrate", help="analyze resting positions and recommend a deadzone"
    )
    calibrate.add_argument("--stick", choices=["left", "right"], default="left")
    calibrate.add_argument("--seconds", type=float, default=8.0)
    calibrate.add_argument("--slot", type=int, default=None)
    calibrate.add_argument(
        "--save",
        default=None,
        help="save the generated profile under this name",
    )
    calibrate.add_argument("--json", action="store_true")
    calibrate.set_defaults(handler=command_calibrate)

    hardware = subcommands.add_parser(
        "hardware", help="inspect USB descriptors and read calibration (read-only)"
    )
    hardware.add_argument(
        "--read-calibration",
        action="store_true",
        help="send the documented 0x1e read request (no writes)",
    )
    hardware.set_defaults(handler=command_hardware)

    firmware = subcommands.add_parser(
        "firmware", help="audit Microsoft's official firmware feed (read-only)"
    )
    firmware.add_argument("--current", default="5.11.3118.0")
    firmware.add_argument("--download", action="store_true", help="download and verify the package")
    firmware.add_argument("--json", action="store_true")
    firmware.set_defaults(handler=command_firmware)

    captures = subcommands.add_parser(
        "captures", help="decode GIP packets from a USBPcap pcap file"
    )
    captures.add_argument("capture", help="path to a USBPcap (pcap) capture")
    captures.add_argument("--raw", action="store_true", help="print every USB transfer")
    captures.set_defaults(handler=command_captures)

    gui = subcommands.add_parser("gui", help="open the desktop interface")
    gui.add_argument(
        "--background",
        action="store_true",
        help="start minimized to the system tray (used by the logon task)",
    )
    gui.set_defaults(handler=command_gui)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except (XInputError, ProfileError, UsbTransportError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
