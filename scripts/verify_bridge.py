"""Manual hardware check: physical controller -> virtual Xbox 360 pad.

Run from the repository root:

    .venv/Scripts/python.exe scripts/verify_bridge.py --seconds 5

It starts the bridge, then reads every XInput slot from the same process to
show that the physical drift disappears on the virtual pad. This is a
diagnostic, not a test fixture: it needs a real controller and ViGEmBus.
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from controller_fix.devices.xinput import XInputReader
from controller_fix.filters.engine import FilterEngine
from controller_fix.profiles.defaults import DEFAULT_PROFILES
from controller_fix.services.bridge import BridgeError, ControllerBridge
from controller_fix.virtual_controller import VgamepadController


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=5.0)
    parser.add_argument("--profile", choices=sorted(DEFAULT_PROFILES), default="drift_repair")
    parser.add_argument("--slot", type=int, default=None)
    args = parser.parse_args()

    reader = XInputReader()
    slots = reader.connected_indices()
    if not slots:
        print("No physical controller detected.")
        return 1
    physical = args.slot if args.slot is not None else slots[0]
    print(f"physical slots before bridge: {slots} (using {physical})")

    output = VgamepadController(
        vibration_sink=lambda left, right: reader.set_vibration(physical, left, right)
    )
    bridge = ControllerBridge(
        reader,
        FilterEngine(DEFAULT_PROFILES[args.profile]),
        output,
        source_slot=physical,
    )
    stop = threading.Event()
    thread = threading.Thread(target=bridge.run, args=(stop,), daemon=True)
    thread.start()

    started = time.monotonic()
    try:
        while time.monotonic() - started < args.seconds:
            time.sleep(0.25)
            current = reader.connected_indices()
            parts = []
            for slot in current:
                state = reader.read(slot)
                if state is not None:
                    parts.append(
                        f"slot{slot}=L({state.left.x:+.3f},{state.left.y:+.3f}) "
                        f"R({state.right.x:+.3f},{state.right.y:+.3f})"
                    )
            print(f"t={time.monotonic() - started:4.1f}s slots={current} " + " ".join(parts))
    finally:
        stop.set()
        thread.join(timeout=2.0)
        output.close()

    print(f"stats: polls={bridge.stats.polls} disconnects={bridge.stats.disconnects}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BridgeError as exc:
        print(f"bridge error: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
