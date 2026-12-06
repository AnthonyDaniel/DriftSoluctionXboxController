# Performance measurements

Measured 2026-12-04 on the development machine:

| Component | Value |
|---|---|
| CPU | AMD Ryzen 5 5500G |
| OS | Windows 11 Pro 26300 |
| Python | 3.12.3 |
| GPU | NVIDIA RTX 3060 (unused) |
| Controller | Xbox One S 1708, USB |
| Virtual pad | ViGEmBus, vgamepad |

## Tight-loop throughput (`scripts/benchmark.py`)

| Path | Mean | p95 | Max | Throughput |
|---|---|---|---|---|
| XInput read + filter, null output | 0.013 ms | 0.020 ms | 0.097 ms | 79,028 frames/s |
| XInput read + filter + vgamepad update | 0.034 ms | 0.070 ms | 0.755 ms | 29,497 frames/s |

The benchmark runs as fast as possible, so its CPU percentage is not meaningful for
normal use; the per-frame cost is.

## Sustained bridge

| Scenario | Poll rate | CPU (one core) |
|---|---|---|
| At rest, 60% deadzone, duplicate reports suppressed | 273 polls/s | 1.56% |
| At rest, before duplicate suppression | 272 polls/s | 5.08% |
| Tight loop, sticks changing every frame | 29,497 frames/s | about 92% while spinning |

At 250 Hz with changing input, the estimated cost is `0.034 ms * 250 = 0.85%` of a
core for the read/filter/write work; the measured 5% before suppression includes
per-frame driver submissions. Suppressing identical reports removes that cost at
rest. Lower the bridge rate to 125 Hz to halve active cost.

`Event.wait(timeout)` was replaced with `time.sleep` in the bridge loop: on this
machine the former consumed about 1.6% of a core at 250 Hz versus 0.35% for the
latter. Stop latency remains one poll interval (4 ms at 250 Hz).

## GUI

The GUI reads at 60 Hz by default and paints two stick views. It is responsive in
the offscreen smoke test; no GPU acceleration is required. The live rate is
configurable from 30 to 250 Hz in Settings.

## Not measured

- Bluetooth input latency (only USB was tested).
- Long-run memory growth (the bridge allocates one small dataclass per frame; no
  unbounded buffers).
- CPU on other CPUs or under a full game load.
