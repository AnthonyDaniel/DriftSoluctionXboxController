"""Measure the real cost of one bridge frame on this machine.

Run from the repository root:

    .venv/Scripts/python.exe scripts/benchmark.py

The first measurement isolates XInput reads plus filtering; the second adds
vgamepad writes through ViGEmBus. Values are printed, not asserted, so the
report in PERFORMANCE.md is always a real measurement.
"""

from __future__ import annotations

import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from controller_fix.devices.xinput import XInputReader
from controller_fix.filters.engine import FilterEngine
from controller_fix.profiles.defaults import DEFAULT_PROFILES
from controller_fix.services.bridge import ControllerBridge
from controller_fix.virtual_controller import VgamepadController
from controller_fix.virtual_controller.base import GamepadOutput


class NullOutput:
    def __init__(self) -> None:
        self.frames = 0

    def apply(self, output: GamepadOutput) -> None:
        self.frames += 1

    def neutral(self) -> None:
        return

    def close(self) -> None:
        return


def measure(bridge: ControllerBridge, frames: int) -> dict[str, float]:
    samples: list[float] = []
    cpu_start = time.process_time()
    wall_start = time.perf_counter()
    for _ in range(frames):
        step_start = time.perf_counter()
        bridge.step()
        samples.append(time.perf_counter() - step_start)
    wall = time.perf_counter() - wall_start
    cpu = time.process_time() - cpu_start
    ordered = sorted(samples)
    return {
        "frames": float(frames),
        "frames_per_second": frames / wall,
        "cpu_percent_one_core": cpu / wall * 100.0,
        "mean_ms": statistics.fmean(samples) * 1000.0,
        "p95_ms": ordered[int(len(ordered) * 0.95)] * 1000.0,
        "max_ms": ordered[-1] * 1000.0,
    }


def report(label: str, values: dict[str, float]) -> None:
    print(
        f"{label}: {values['frames_per_second']:.0f} frames/s | "
        f"mean {values['mean_ms']:.3f} ms | p95 {values['p95_ms']:.3f} ms | "
        f"max {values['max_ms']:.3f} ms | CPU {values['cpu_percent_one_core']:.2f}% of one core"
    )


def main() -> int:
    reader = XInputReader()
    slots = reader.connected_indices()
    if not slots:
        print("No XInput controller connected; benchmark needs the physical device.")
        return 1
    slot = slots[0]

    null_output = NullOutput()
    bridge = ControllerBridge(
        reader,
        FilterEngine(DEFAULT_PROFILES["drift_repair"]),
        null_output,
        source_slot=slot,
        poll_hz=1000.0,
    )
    report("read+filter", measure(bridge, 4000))

    output = VgamepadController()
    try:
        bridge = ControllerBridge(
            reader,
            FilterEngine(DEFAULT_PROFILES["drift_repair"]),
            output,
            source_slot=slot,
            poll_hz=1000.0,
        )
        report("read+filter+virtual", measure(bridge, 2000))
    finally:
        output.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
