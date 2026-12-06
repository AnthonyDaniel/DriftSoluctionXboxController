"""Automatic controller session: virtual pad, bridge, reconnect and HidHide.

The virtual pad is created at startup, before the physical controller is
scanned. If the controller connects afterwards it takes the next XInput slot,
leaving the corrected pad as controller 0, which is what single-controller
games read. USB HID hiding is applied only where it is safe (never Bluetooth,
where hiding also removes XInput).
"""

from __future__ import annotations

import contextlib
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast

from controller_fix.core.config import ControllerConfig
from controller_fix.devices.xinput import XInputError, XInputReader
from controller_fix.filters.engine import FilterEngine
from controller_fix.services.bridge import ControllerBridge
from controller_fix.services.hidhide import (
    HideSnapshot,
    HidHideClient,
    HidHideError,
    clear_snapshot,
    load_snapshot,
    save_snapshot,
)
from controller_fix.virtual_controller import VgamepadController, VirtualControllerError
from controller_fix.virtual_controller.base import GamepadOutput

LogFunction = Callable[[str], None]


class _Reader(Protocol):
    def connected_indices(self) -> list[int]: ...


class _VirtualOutput(Protocol):
    xinput_index: int

    def apply(self, output: GamepadOutput) -> None: ...
    def neutral(self) -> None: ...
    def close(self) -> None: ...


class _Bridge(Protocol):
    def run(self, stop_event: threading.Event) -> object: ...
    def neutral(self) -> None: ...
    def update_engine(self, engine: FilterEngine) -> None: ...
    def close(self) -> None: ...


_DEFAULT_OUTPUT_FACTORY = cast(Callable[..., _VirtualOutput], VgamepadController)
_DEFAULT_BRIDGE_FACTORY = cast(Callable[..., _Bridge], ControllerBridge)

# Distinctive report used to identify which XInput slot is our own virtual pad.
_PROBE_OUTPUT = GamepadOutput(
    left=(0.137, -0.271),
    right=(-0.319, 0.173),
    left_trigger=0.37,
    right_trigger=0.61,
    buttons=frozenset(),
)


@dataclass
class SessionStatus:
    enabled: bool = True
    connected: bool = False
    physical_slot: int | None = None
    virtual_slot: int | None = None
    bridge_running: bool = False
    hidden_devices: tuple[str, ...] = ()
    error: str | None = None
    polls: int = 0


class ControllerSession:
    """Owns the automatic lifecycle; call :meth:`tick` about once per second."""

    def __init__(
        self,
        reader: _Reader,
        config: ControllerConfig,
        *,
        poll_hz: float = 250.0,
        hidhide: HidHideClient | None = None,
        executable: Path | None = None,
        output_factory: Callable[..., _VirtualOutput] = _DEFAULT_OUTPUT_FACTORY,
        bridge_factory: Callable[..., _Bridge] = _DEFAULT_BRIDGE_FACTORY,
        log: LogFunction | None = None,
        recover_state: bool = True,
    ) -> None:
        self._reader = reader
        self._config = config
        self._poll_hz = poll_hz
        self._hidhide = hidhide
        self._executable = executable or Path(sys.executable)
        self._output_factory = output_factory
        self._bridge_factory = bridge_factory
        self._log = log or (lambda message: None)
        self._enabled = True
        self._output: _VirtualOutput | None = None
        self._virtual_slot: int | None = None
        self._rehome_attempted = False
        self._last_hide_attempt = 0.0
        self._bridge: _Bridge | None = None
        self._thread: threading.Thread | None = None
        self._stop: threading.Event | None = None
        self._physical_slot: int | None = None
        self._bridge_source: int | None = None
        self._snapshot: HideSnapshot | None = None
        self._backoff_until = 0.0
        self._bridge_failure: str | None = None
        self._status = SessionStatus()
        if recover_state:
            self._recover_stale_hide()

    @property
    def status(self) -> SessionStatus:
        return self._status

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_config(self, config: ControllerConfig) -> None:
        self._config = config
        if self._bridge is not None:
            self._bridge.update_engine(FilterEngine(config))

    def set_poll_hz(self, poll_hz: float) -> None:
        self._poll_hz = poll_hz
        if self._bridge is not None:
            self._stop_bridge()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        if not enabled:
            self._stop_bridge()
            self._close_output()
            self._restore_hidhide()

    def tick(self) -> SessionStatus:
        if not self._enabled:
            self._status = SessionStatus(enabled=False)
            return self._status

        if self._bridge is not None and self._thread is not None and not self._thread.is_alive():
            failure = self._bridge_failure or "bridge thread stopped"
            self._bridge_failure = None
            self._log(f"Bridge stopped unexpectedly: {failure}")
            self._stop_bridge()
            self._backoff_until = time.monotonic() + 2.0

        if self._output is None:
            if time.monotonic() < self._backoff_until:
                return self._status
            try:
                self._output = self._output_factory(vibration_sink=self._vibrate)
                self._virtual_slot = self._identify_virtual_slot()
                self._log(f"Virtual pad identified at XInput slot {self._virtual_slot}")
            except VirtualControllerError as exc:
                self._status.error = str(exc)
                self._log(f"Virtual pad unavailable: {exc}")
                self._backoff_until = time.monotonic() + 5.0
                return self._status

        try:
            slots = self._reader.connected_indices()
        except XInputError as exc:
            self._status.error = str(exc)
            self._log(f"XInput error: {exc}")
            slots = []

        if self._virtual_slot is None or self._virtual_slot not in slots:
            self._virtual_slot = self._identify_virtual_slot()
        virtual_slot = self._virtual_slot
        physical_slot = next((slot for slot in slots if slot != virtual_slot), None)
        self._physical_slot = physical_slot
        self._status.virtual_slot = virtual_slot

        if physical_slot is None:
            self._stop_bridge()
            with contextlib.suppress(Exception):
                self._output.neutral()
            self._status = SessionStatus(
                enabled=True,
                connected=False,
                physical_slot=None,
                virtual_slot=virtual_slot,
                bridge_running=False,
                hidden_devices=(),
                error=self._status.error,
            )
            if self._virtual_slot not in (None, 0) and not self._rehome_attempted:
                # The physical pad was controller 0 and has gone. Recreate the
                # virtual pad so the next physical connection takes slot 1.
                self._rehome_attempted = True
                self._log("Recreating virtual pad to claim XInput slot 0")
                self._close_output()
                self._status.virtual_slot = None
            return self._status

        assert self._bridge is None or self._thread is not None
        if (
            self._bridge is not None
            and self._thread is not None
            and self._thread.is_alive()
            and self._bridge_source != physical_slot
        ):
            self._log(f"Physical controller moved to slot {physical_slot}; restarting bridge")
            self._stop_bridge()
        if self._bridge is None or self._thread is None or not self._thread.is_alive():
            if time.monotonic() < self._backoff_until:
                return self._status
            try:
                bridge = self._bridge_factory(
                    self._reader,
                    FilterEngine(self._config),
                    self._output,
                    source_slot=physical_slot,
                    poll_hz=self._poll_hz,
                )
            except (ValueError, VirtualControllerError) as exc:
                self._status.error = str(exc)
                self._log(f"Cannot start bridge: {exc}")
                self._backoff_until = time.monotonic() + 2.0
                return self._status
            stop = threading.Event()
            thread = threading.Thread(
                target=self._bridge_worker,
                args=(bridge, stop),
                name="ControllerBridge",
                daemon=True,
            )
            self._bridge = bridge
            self._bridge_source = physical_slot
            self._stop = stop
            self._thread = thread
            thread.start()
            self._apply_hidhide()
            self._log(f"Correction active: physical slot {physical_slot} -> virtual {virtual_slot}")

        self._rehome_attempted = False
        if time.monotonic() - self._last_hide_attempt >= 10.0:
            self._last_hide_attempt = time.monotonic()
            self._apply_hidhide()
        self._status = SessionStatus(
            enabled=True,
            connected=True,
            physical_slot=physical_slot,
            virtual_slot=virtual_slot,
            bridge_running=True,
            hidden_devices=self._snapshot.paths if self._snapshot else (),
            error=None,
        )
        return self._status

    def shutdown(self) -> None:
        self._enabled = False
        self._stop_bridge()
        self._close_output()
        self._restore_hidhide()

    def recover(self) -> None:
        """Reconnect after sleep/removal; keep the virtual pad so its slot is stable."""
        self._stop_bridge()
        output = self._output
        if output is not None:
            try:
                _ = output.xinput_index
            except Exception:
                self._close_output()
        self._virtual_slot = None
        self._rehome_attempted = False
        self._backoff_until = 0.0

    def _bridge_worker(self, bridge: _Bridge, stop: threading.Event) -> None:
        try:
            bridge.run(stop)
        except Exception as exc:  # surface any failure on the next tick
            self._bridge_failure = str(exc)

    def _stop_bridge(self) -> None:
        stop = self._stop
        if stop is not None:
            stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._bridge = None
        self._thread = None
        self._stop = None
        self._bridge_source = None

    def _close_output(self) -> None:
        output = self._output
        self._output = None
        self._virtual_slot = None
        if output is not None:
            with contextlib.suppress(Exception):
                output.close()

    def _identify_virtual_slot(self) -> int | None:
        """Find our own XInput slot by writing a distinctive report.

        ViGEm's ``get_index`` is a user index and can disagree with the XInput
        slot after re-enumeration. Reading back a unique report is unambiguous
        and also proves the virtual pad is alive.
        """
        output = self._output
        if output is None:
            return None
        read = getattr(self._reader, "read", None)
        if read is None:
            return output.xinput_index
        try:
            output.apply(_PROBE_OUTPUT)
            time.sleep(0.03)
            for slot in range(4):
                state = read(slot)
                if state is None:
                    continue
                if (
                    abs(state.left.x - _PROBE_OUTPUT.left[0]) <= 0.02
                    and abs(state.left.y - _PROBE_OUTPUT.left[1]) <= 0.02
                    and abs(state.right.x - _PROBE_OUTPUT.right[0]) <= 0.02
                    and abs(state.right.y - _PROBE_OUTPUT.right[1]) <= 0.02
                    and abs(state.left_trigger - 0.37) <= 0.02
                    and abs(state.right_trigger - 0.61) <= 0.02
                ):
                    return slot
        finally:
            with contextlib.suppress(Exception):
                output.neutral()
        return output.xinput_index

    def _apply_hidhide(self) -> None:
        if self._hidhide is None:
            return
        try:
            devices = self._hidhide.controller_devices()
            paths = tuple(
                device.instance_path
                for device in devices
                if device.is_physical_controller
            )
            if not paths:
                return
            known = set(self._snapshot.paths) if self._snapshot else set()
            new_paths = tuple(path for path in paths if path not in known)
            if not new_paths:
                return
            self._hidhide.ensure_whitelisted(self._executable)
            snapshot = self._hidhide.hide(new_paths)
            if snapshot is None:
                return
            merged_paths = tuple(
                dict.fromkeys((*(self._snapshot.paths if self._snapshot else ()), *snapshot.paths))
            )
            self._snapshot = HideSnapshot(
                paths=merged_paths,
                previous_active=(
                    self._snapshot.previous_active
                    if self._snapshot is not None
                    else snapshot.previous_active
                ),
            )
            save_snapshot(self._snapshot)
            # Hiding can transiently re-enumerate the controller. Poll until the
            # whitelisted process sees ANY non-virtual XInput slot again.
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                try:
                    visible = any(
                        slot != self._virtual_slot
                        for slot in self._reader.connected_indices()
                    )
                except XInputError:
                    visible = False
                if visible:
                    break
                time.sleep(0.1)
            else:
                self._restore_hidhide()
                self._log(
                    "HidHide hid the physical controller from this process; "
                    "hiding was disabled"
                )
                return
            self._log(f"HidHide: hiding physical HID device(s): {', '.join(merged_paths)}")
        except (HidHideError, OSError) as exc:
            self._log(f"HidHide unavailable: {exc}")

    def _restore_hidhide(self) -> None:
        snapshot = self._snapshot
        self._snapshot = None
        if snapshot is None:
            clear_snapshot()
            return
        clear_snapshot()
        if self._hidhide is None:
            return
        try:
            self._hidhide.restore(snapshot)
            self._log("HidHide: USB HID hiding restored")
        except HidHideError as exc:
            self._log(f"HidHide restore failed: {exc}")

    def _recover_stale_hide(self) -> None:
        snapshot = load_snapshot()
        if snapshot is None:
            return
        client = self._hidhide
        if client is None:
            clear_snapshot()
            return
        try:
            client.restore(snapshot)
            clear_snapshot()
            self._log("HidHide: recovered a hide left by a previous crash")
        except HidHideError as exc:
            self._log(f"HidHide recovery failed: {exc}")

    def _vibrate(self, left: float, right: float) -> None:
        slot = self._physical_slot
        if slot is None or not isinstance(self._reader, XInputReader):
            return
        self._reader.set_vibration(slot, left, right)
