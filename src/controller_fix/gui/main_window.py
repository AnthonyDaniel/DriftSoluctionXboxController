"""Main window: dashboard, live input, deadzone editor and tools."""

from __future__ import annotations

import json
import logging
import math
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSettings, QTimer, QUrl
from PySide6.QtGui import QAction, QCloseEvent, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStyle,
    QSystemTrayIcon,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from controller_fix import __version__
from controller_fix.calibration.analysis import (
    RestAnalysis,
    Sample,
    analyze_directional,
    analyze_rest,
)
from controller_fix.core.config import (
    AxisDeadzone,
    ControllerConfig,
    DeadzoneMode,
    ResponseCurve,
    StickConfig,
)
from controller_fix.devices.xinput import StickState, XInputError, XInputReader
from controller_fix.filters.engine import FilterEngine
from controller_fix.gui.theme import apply_theme
from controller_fix.gui.widgets import LabeledSlider, SamplePlot, StickView
from controller_fix.hardware import (
    GipUsbTransport,
    UsbTransportError,
    UsbUnavailableError,
    describe_device,
    find_xbox_devices,
    read_calibration,
)
from controller_fix.profiles.defaults import DEFAULT_PROFILES
from controller_fix.profiles.store import (
    ProfileError,
    ProfileStore,
    config_from_dict,
    config_to_dict,
)
from controller_fix.protocols.gip import CalibrationRead, CalibrationRejected
from controller_fix.services import startup
from controller_fix.services.hidhide import HidHideClient
from controller_fix.services.session import ControllerSession, SessionStatus
from controller_fix.utils.logging import log_directory


@dataclass
class StickEditor:
    mode: QComboBox
    radius: LabeledSlider
    x_positive: LabeledSlider
    x_negative: LabeledSlider
    y_positive: LabeledSlider
    y_negative: LabeledSlider
    hysteresis: LabeledSlider
    curve: QComboBox
    exponent: QDoubleSpinBox
    diagonal: QCheckBox


GUIDED_DIRECTIONS = (
    "left",
    "right",
    "up",
    "down",
    "up-left",
    "up-right",
    "down-left",
    "down-right",
)
GUIDED_MOVE_SECONDS = 1.5
GUIDED_REST_SECONDS = 1.5


def _severity(magnitude: float) -> str:
    if magnitude < 0.02:
        return "none"
    if magnitude < 0.10:
        return "mild"
    if magnitude < 0.25:
        return "moderate"
    if magnitude < 0.60:
        return "severe"
    return "extreme"


class MainWindow(QMainWindow):
    def __init__(self, *, background: bool = False) -> None:
        super().__init__()
        self.reader = XInputReader()
        self.store = ProfileStore()
        self.settings = QSettings("ThonyControllerFix", "ThonyControllerFix")
        self.dark = bool(self.settings.value("theme/dark", True, type=bool))
        self.slot: int | None = None
        self.profile_name = "drift_repair"
        self.config = DEFAULT_PROFILES[self.profile_name]
        self.engine = FilterEngine(self.config)
        self._editors: dict[str, StickEditor] = {}
        self._syncing = False
        self._ui_ready = False
        self._background = background
        self._quitting = False
        self._tray_message_shown = False
        self._last_session_error: str | None = None
        self._last_session_tick = time.monotonic()
        self._ordering_warned = False
        self._last_indices: tuple[int, ...] | None = None
        self._logger = logging.getLogger("controller_fix.gui")

        self._samples: list[Sample] = []
        self._calibration_side = "left"
        self._calibration_started = 0.0
        self._last_analysis: RestAnalysis | None = None
        self._guided = False
        self._guided_index = 0
        self._guided_phase = "move"
        self._guided_phase_started = 0.0
        self._guided_by_direction: dict[str, list[Sample]] = {}

        self._frame_count = 0
        self._fps_started = time.monotonic()
        self._fps = 0.0

        self.setWindowTitle("Thony Controller Fix")
        self.resize(1120, 780)
        self._build_ui()
        self._apply_current_theme()

        self.live_timer = QTimer(self)
        self.live_timer.setInterval(max(4, int(1000 / 60)))
        self.live_timer.timeout.connect(self._tick)
        self.live_timer.start()

        self.capture_timer = QTimer(self)
        self.capture_timer.setInterval(10)
        self.capture_timer.timeout.connect(self._capture_tick)

        self.detect_timer = QTimer(self)
        self.detect_timer.setInterval(2000)
        self.detect_timer.timeout.connect(self._auto_detect)
        if bool(self.settings.value("device/auto_detect", True, type=bool)):
            self.detect_timer.start()

        self._ui_ready = True
        self._refresh_devices()
        self._refresh_profiles()
        self._sync_editor_from_config()

        hidhide = HidHideClient.probe()
        if hidhide is not None:
            self._log("HidHide detected (USB HID hiding; Bluetooth is left untouched)")
        else:
            self._log("HidHide not installed; XInput duplicate handling uses controller order only")
        poll_hz = float(self.bridge_hz_spin.value())
        self.session = ControllerSession(
            self.reader,
            self.config,
            poll_hz=poll_hz,
            hidhide=hidhide,
            executable=Path(sys.executable),
            log=self._log,
        )
        self.session.set_enabled(
            bool(self.settings.value("correction/enabled", True, type=bool))
        )
        self._session_timer = QTimer(self)
        self._session_timer.setInterval(1000)
        self._session_timer.timeout.connect(self._session_tick)
        self._session_timer.start()
        self._build_tray()
        self._sync_correction_ui(self.session.enabled)
        self._session_tick()
        if background and getattr(self, "tray", None) is not None:
            self.hide()
        self._log(f"Thony Controller Fix {__version__} ready")

    # ---------------------------------------------------------------- UI

    def _build_ui(self) -> None:
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self._build_toolbar())

        tabs = QTabWidget()
        tabs.addTab(self._build_dashboard(), "Dashboard")
        tabs.addTab(self._build_live(), "Live input")
        tabs.addTab(self._build_deadzone(), "Deadzone editor")
        tabs.addTab(self._build_calibration(), "Calibration")
        tabs.addTab(self._build_hardware(), "Hardware")
        tabs.addTab(self._build_diagnostics(), "Diagnostics")
        tabs.addTab(self._build_settings(), "Settings")
        layout.addWidget(tabs, 1)
        self.setCentralWidget(central)
        self.statusBar().showMessage("Idle")

    def _build_toolbar(self) -> QWidget:
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 4)

        row.addWidget(QLabel("Controller"))
        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(150)
        self.device_combo.currentIndexChanged.connect(self._on_device_changed)
        row.addWidget(self.device_combo)

        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self._refresh_devices)
        row.addWidget(refresh)

        row.addSpacing(16)
        row.addWidget(QLabel("Profile"))
        self.profile_combo = QComboBox()
        self.profile_combo.setMinimumWidth(170)
        self.profile_combo.currentIndexChanged.connect(self._on_profile_changed)
        row.addWidget(self.profile_combo)

        row.addStretch(1)
        self.bridge_button = QPushButton("Start bridge")
        self.bridge_button.setCheckable(True)
        self.bridge_button.toggled.connect(self._toggle_bridge)
        row.addWidget(self.bridge_button)

        self.emergency_button = QPushButton("Emergency stop")
        self.emergency_button.clicked.connect(self._emergency_stop)
        row.addWidget(self.emergency_button)
        return bar

    def _build_dashboard(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        status_group = QGroupBox("Controller status")
        form = QFormLayout(status_group)
        self.status_label = QLabel("Not connected")
        self.slot_label = QLabel("—")
        self.firmware_label = QLabel("5.11.3118.0 (target device, reported)")
        self.mode_label = QLabel("—")
        self.drift_label = QLabel("—")
        self.severity_label = QLabel("—")
        self.bridge_label = QLabel("Stopped")
        self.recommendation_label = QLabel("Connect a controller to begin.")
        self.recommendation_label.setWordWrap(True)
        form.addRow("Connection", self.status_label)
        form.addRow("XInput slot", self.slot_label)
        form.addRow("Firmware", self.firmware_label)
        form.addRow("Correction mode", self.mode_label)
        form.addRow("Left-stick drift", self.drift_label)
        form.addRow("Drift severity", self.severity_label)
        form.addRow("Virtual pad", self.bridge_label)
        form.addRow("Recommendation", self.recommendation_label)
        layout.addWidget(status_group)

        note = QLabel(
            "Hardware-level deadzone: not supported on firmware 5.11.3118.0 with the "
            "documented GIP calibration command. The Windows virtual-pad fallback is "
            "the verified path."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        return page

    def _build_live(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        views = QHBoxLayout()
        self.left_view = StickView("Left stick")
        self.right_view = StickView("Right stick")
        views.addWidget(self.left_view)
        views.addWidget(self.right_view)
        layout.addLayout(views)

        details = QGroupBox("Details")
        form = QFormLayout(details)
        self.left_values = QLabel("—")
        self.right_values = QLabel("—")
        self.buttons_label = QLabel("—")
        self.buttons_label.setWordWrap(True)
        self.left_trigger_bar = QProgressBar()
        self.left_trigger_bar.setRange(0, 100)
        self.right_trigger_bar = QProgressBar()
        self.right_trigger_bar.setRange(0, 100)
        self.stats_label = QLabel("polling")
        form.addRow("Left raw / fixed", self.left_values)
        form.addRow("Right raw / fixed", self.right_values)
        form.addRow("Buttons", self.buttons_label)
        form.addRow("Left trigger", self.left_trigger_bar)
        form.addRow("Right trigger", self.right_trigger_bar)
        form.addRow("Loop", self.stats_label)
        layout.addWidget(details, 1)
        return page

    def _build_deadzone(self) -> QWidget:
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.addWidget(self._build_stick_editor("left", "Left stick"))
        layout.addWidget(self._build_stick_editor("right", "Right stick"))

        actions = QHBoxLayout()
        reset = QPushButton("Reset to profile")
        reset.clicked.connect(self._reset_profile)
        save = QPushButton("Save profile…")
        save.clicked.connect(self._save_profile)
        export = QPushButton("Export…")
        export.clicked.connect(self._export_profile)
        import_button = QPushButton("Import…")
        import_button.clicked.connect(self._import_profile)
        actions.addWidget(reset)
        actions.addWidget(save)
        actions.addWidget(export)
        actions.addWidget(import_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        return scroll

    def _build_stick_editor(self, side: str, title: str) -> QGroupBox:
        group = QGroupBox(title)
        form = QFormLayout(group)

        mode = QComboBox()
        mode.addItem("Radial (circular)", DeadzoneMode.RADIAL)
        mode.addItem("Per-axis (elliptical / asymmetric)", DeadzoneMode.PER_AXIS)
        mode.addItem("Digital (keyboard style)", DeadzoneMode.DIGITAL)

        radius = LabeledSlider("Radius")
        axis_box = QGroupBox("Axis thresholds")
        grid = QGridLayout(axis_box)
        x_positive = LabeledSlider("X +")
        x_negative = LabeledSlider("X -")
        y_positive = LabeledSlider("Y +")
        y_negative = LabeledSlider("Y -")
        grid.addWidget(x_positive, 0, 0)
        grid.addWidget(x_negative, 0, 1)
        grid.addWidget(y_positive, 1, 0)
        grid.addWidget(y_negative, 1, 1)

        hysteresis = LabeledSlider("Hysteresis", maximum=0.50)
        curve = QComboBox()
        curve.addItem("Linear", ResponseCurve.LINEAR)
        curve.addItem("Exponential", ResponseCurve.EXPONENTIAL)
        curve.addItem("Aggressive", ResponseCurve.AGGRESSIVE)
        curve.addItem("Custom", ResponseCurve.CUSTOM)
        exponent = QDoubleSpinBox()
        exponent.setRange(0.1, 5.0)
        exponent.setSingleStep(0.1)
        exponent.setValue(2.0)
        diagonal = QCheckBox("Normalize diagonal")
        diagonal.setChecked(True)

        form.addRow("Mode", mode)
        form.addRow(radius)
        form.addRow(axis_box)
        form.addRow(hysteresis)
        form.addRow("Response curve", curve)
        form.addRow("Curve exponent", exponent)
        form.addRow(diagonal)

        editor = StickEditor(
            mode=mode,
            radius=radius,
            x_positive=x_positive,
            x_negative=x_negative,
            y_positive=y_positive,
            y_negative=y_negative,
            hysteresis=hysteresis,
            curve=curve,
            exponent=exponent,
            diagonal=diagonal,
        )
        self._editors[side] = editor

        mode.currentIndexChanged.connect(self._editor_changed)
        curve.currentIndexChanged.connect(self._editor_changed)
        exponent.valueChanged.connect(self._editor_changed)
        diagonal.toggled.connect(self._editor_changed)
        for slider in (
            radius,
            x_positive,
            x_negative,
            y_positive,
            y_negative,
            hysteresis,
        ):
            slider.value_changed.connect(self._editor_changed)
        return group

    def _build_calibration(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Stick"))
        self.calibration_stick = QComboBox()
        self.calibration_stick.addItem("Left", "left")
        self.calibration_stick.addItem("Right", "right")
        controls.addWidget(self.calibration_stick)
        controls.addWidget(QLabel("Duration"))
        self.calibration_duration = QSpinBox()
        self.calibration_duration.setRange(3, 30)
        self.calibration_duration.setValue(8)
        self.calibration_duration.setSuffix(" s")
        controls.addWidget(self.calibration_duration)
        self.calibration_start = QPushButton("Start capture")
        self.calibration_start.clicked.connect(self._start_calibration)
        controls.addWidget(self.calibration_start)
        self.guided_button = QPushButton("Guided 8-direction capture")
        self.guided_button.clicked.connect(self._start_guided_calibration)
        controls.addWidget(self.guided_button)
        self.calibration_progress = QProgressBar()
        self.calibration_progress.setRange(0, 100)
        controls.addWidget(self.calibration_progress, 1)
        layout.addLayout(controls)

        self.calibration_instruction = QLabel(
            "Release the stick and leave it untouched during the capture. The analysis "
            "covers the 99th percentile of resting positions with a 10% safety margin. "
            "The guided mode moves through eight directions and measures the resting "
            "position after each release (about 24 seconds)."
        )
        self.calibration_instruction.setWordWrap(True)
        layout.addWidget(self.calibration_instruction)

        body = QHBoxLayout()
        self.sample_plot = SamplePlot()
        body.addWidget(self.sample_plot, 1)
        self.analysis_text = QPlainTextEdit()
        self.analysis_text.setReadOnly(True)
        body.addWidget(self.analysis_text, 1)
        layout.addLayout(body, 1)

        actions = QHBoxLayout()
        self.apply_calibration_button = QPushButton("Apply recommendation")
        self.apply_calibration_button.setEnabled(False)
        self.apply_calibration_button.clicked.connect(self._apply_calibration)
        actions.addWidget(self.apply_calibration_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        return page

    def _build_hardware(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        intro = QLabel(
            "Read-only diagnostics. The Game Input Protocol calibration read needs the "
            "controller's vendor interface bound to WinUSB (Zadig); the Microsoft driver "
            "does not expose it. Writing calibration is disabled: the target firmware "
            "5.11.3118.0 predates the 5.19.3221.0 floor reported by xboxctl."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.hardware_text = QPlainTextEdit()
        self.hardware_text.setReadOnly(True)
        layout.addWidget(self.hardware_text, 1)

        buttons = QHBoxLayout()
        inspect = QPushButton("Inspect USB")
        inspect.clicked.connect(self._inspect_usb)
        read = QPushButton("Read calibration (read-only)")
        read.clicked.connect(self._read_hardware_calibration)
        buttons.addWidget(inspect)
        buttons.addWidget(read)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        disabled = QGroupBox("Persistent hardware changes (unavailable)")
        disabled_layout = QHBoxLayout(disabled)
        for label in ("Write calibration", "Backup", "Restore"):
            button = QPushButton(label)
            button.setEnabled(False)
            button.setToolTip("No validated write command exists for this firmware.")
            disabled_layout.addWidget(button)
        layout.addWidget(disabled)
        return page

    def _build_diagnostics(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.log_text = QPlainTextEdit()
        self.log_text.setReadOnly(True)
        layout.addWidget(self.log_text, 1)
        buttons = QHBoxLayout()
        export = QPushButton("Export session…")
        export.clicked.connect(self._export_diagnostics)
        clear = QPushButton("Clear")
        clear.clicked.connect(self.log_text.clear)
        buttons.addWidget(export)
        buttons.addWidget(clear)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        return page

    def _build_settings(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        form = QFormLayout()

        self.dark_check = QCheckBox("Dark theme")
        self.dark_check.setChecked(self.dark)
        self.dark_check.toggled.connect(self._on_theme_toggled)
        form.addRow("Appearance", self.dark_check)

        self.poll_spin = QSpinBox()
        self.poll_spin.setRange(30, 250)
        poll_hz = self.settings.value("ui/poll_hz", 60)
        self.poll_spin.setValue(poll_hz if isinstance(poll_hz, int) else 60)
        self.poll_spin.setSuffix(" Hz")
        self.poll_spin.valueChanged.connect(self._on_poll_rate_changed)
        form.addRow("Live view poll rate", self.poll_spin)

        self.bridge_hz_spin = QSpinBox()
        self.bridge_hz_spin.setRange(125, 500)
        bridge_hz = self.settings.value("bridge/poll_hz", 250)
        self.bridge_hz_spin.setValue(bridge_hz if isinstance(bridge_hz, int) else 250)
        self.bridge_hz_spin.setSuffix(" Hz")
        self.bridge_hz_spin.valueChanged.connect(self._on_bridge_rate_changed)
        form.addRow("Bridge poll rate", self.bridge_hz_spin)

        self.auto_detect_check = QCheckBox("Detect controller changes automatically")
        self.auto_detect_check.setChecked(
            bool(self.settings.value("device/auto_detect", True, type=bool))
        )
        self.auto_detect_check.toggled.connect(self._on_auto_detect_toggled)
        form.addRow("Devices", self.auto_detect_check)

        self.startup_check = QCheckBox("Start with Windows")
        self.startup_check.setChecked(startup.is_enabled())
        self.startup_check.toggled.connect(self._on_startup_toggled)
        form.addRow("Startup", self.startup_check)

        tray_note = QLabel(
            "Closing the window hides it to the system tray; correction keeps running."
        )
        tray_note.setWordWrap(True)
        form.addRow("Tray", tray_note)

        hidhide_status = (
            "Installed (USB HID hiding; Bluetooth is never hidden)"
            if HidHideClient.probe() is not None
            else "Not installed (duplicate handling uses controller order only)"
        )
        hidhide_label = QLabel(hidhide_status)
        hidhide_label.setWordWrap(True)
        form.addRow("HidHide", hidhide_label)

        reset = QPushButton("Stop bridge and neutralize virtual pad")
        reset.clicked.connect(self._emergency_stop)
        form.addRow("Recovery", reset)

        layout.addLayout(form)
        about = QLabel(
            f"Thony Controller Fix {__version__} — MIT licensed. "
            "No telemetry, no network access at runtime."
        )
        about.setWordWrap(True)
        layout.addWidget(about)
        layout.addStretch(1)
        return page

    # ------------------------------------------------------------ devices

    def _refresh_devices(self) -> None:
        if not self._ui_ready:
            return
        try:
            indices = self.reader.connected_indices()
        except XInputError as exc:
            self._log(f"XInput error: {exc}")
            indices = []
        signature = tuple(indices)
        if signature == self._last_indices and self.device_combo.count() > 0:
            return
        self._last_indices = signature
        current = self.slot
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        if not indices:
            self.device_combo.addItem("No controller", None)
        else:
            for index in indices:
                self.device_combo.addItem(f"XInput slot {index}", index)
            if current not in indices:
                current = indices[0]
            self.device_combo.setCurrentIndex(indices.index(current) if current in indices else 0)
        self.device_combo.blockSignals(False)
        if not indices:
            self._log("No XInput controller detected")

    def _on_device_changed(self, _: int) -> None:
        if not self._ui_ready:
            return
        data = self.device_combo.currentData()
        if isinstance(data, int):
            self._log(f"Controller visible in XInput slot {data} (auto-managed)")

    def _auto_detect(self) -> None:
        if not self._ui_ready:
            return
        try:
            indices = self.reader.connected_indices()
        except XInputError:
            return
        if self.slot is None and indices:
            self._refresh_devices()
        elif self.slot is not None and self.slot not in indices:
            self._log(f"Controller left slot {self.slot}")
            self._refresh_devices()
        elif len(indices) != self.device_combo.count():
            self._refresh_devices()

    # ----------------------------------------------------------- profiles

    def _profile_names(self) -> list[str]:
        names = set(DEFAULT_PROFILES) | set(self.store.list())
        return sorted(names)

    def _refresh_profiles(self) -> None:
        names = self._profile_names()
        if self.profile_name not in names:
            self.profile_name = names[0] if names else "drift_repair"
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItems(names)
        index = self.profile_combo.findText(self.profile_name)
        if index >= 0:
            self.profile_combo.setCurrentIndex(index)
        self.profile_combo.blockSignals(False)

    def _on_profile_changed(self, _: int) -> None:
        if not self._ui_ready:
            return
        name = self.profile_combo.currentText()
        config: ControllerConfig | None
        try:
            if name in self.store.list():
                config = self.store.load(name)
            else:
                config = DEFAULT_PROFILES.get(name)
        except ProfileError as exc:
            QMessageBox.warning(self, "Profile", str(exc))
            return
        if config is None:
            return
        self.profile_name = name
        self.config = config
        self.engine = FilterEngine(config)
        self.session.set_config(self.config)
        self._sync_editor_from_config()
        self._log(f"Profile '{name}' loaded")

    def _reset_profile(self) -> None:
        config = DEFAULT_PROFILES.get(self.profile_name)
        if config is None:
            config = DEFAULT_PROFILES["drift_repair"]
            self.profile_name = "drift_repair"
        self.config = config
        self.engine = FilterEngine(config)
        self.session.set_config(self.config)
        self._sync_editor_from_config()
        self._log(f"Profile '{self.profile_name}' restored")

    def _save_profile(self) -> None:
        name, accepted = QInputDialog.getText(
            self, "Save profile", "Profile name:", text=self.profile_name
        )
        if not accepted or not name:
            return
        try:
            path = self.store.save(name, self.config)
        except (ProfileError, ValueError) as exc:
            QMessageBox.warning(self, "Save profile", str(exc))
            return
        self.profile_name = name
        self._refresh_profiles()
        self._log(f"Saved profile to {path}")

    def _export_profile(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export profile", "", "JSON (*.json)")
        if not path:
            return
        payload = {"version": 1, "config": config_to_dict(self.config)}
        try:
            Path(path).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Export profile", str(exc))
            return
        self._log(f"Exported profile to {path}")

    def _import_profile(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import profile", "", "JSON (*.json)")
        if not path:
            return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise ProfileError("profile must be a JSON object")
            config = config_from_dict(payload.get("config", payload))
        except (OSError, json.JSONDecodeError, ProfileError) as exc:
            QMessageBox.warning(self, "Import profile", str(exc))
            return
        self.config = config
        self.engine = FilterEngine(config)
        self.session.set_config(self.config)
        self._sync_editor_from_config()
        self._log(f"Imported profile from {path}")

    # ------------------------------------------------------------ editor

    def _select_data(self, combo: QComboBox, value: object) -> None:
        for index in range(combo.count()):
            if combo.itemData(index) == value:
                combo.setCurrentIndex(index)
                return

    def _sync_editor_from_config(self) -> None:
        self._syncing = True
        try:
            for side, stick in (("left", self.config.left), ("right", self.config.right)):
                editor = self._editors[side]
                self._select_data(editor.mode, stick.mode)
                self._select_data(editor.curve, stick.curve)
                editor.radius.set_value(stick.radius)
                editor.x_positive.set_value(stick.x.positive)
                editor.x_negative.set_value(stick.x.negative)
                editor.y_positive.set_value(stick.y.positive)
                editor.y_negative.set_value(stick.y.negative)
                editor.hysteresis.set_value(stick.hysteresis)
                editor.exponent.setValue(stick.exponent)
                editor.diagonal.setChecked(stick.digital_normalize_diagonal)
        finally:
            self._syncing = False
        for side in ("left", "right"):
            self._update_mode_enablement(side)
        self._update_mode_label()

    def _update_mode_enablement(self, side: str) -> None:
        editor = self._editors[side]
        mode = editor.mode.currentData()
        radial = mode is DeadzoneMode.RADIAL
        editor.radius.setEnabled(radial)
        for slider in (
            editor.x_positive,
            editor.x_negative,
            editor.y_positive,
            editor.y_negative,
        ):
            slider.setEnabled(not radial)

    def _editor_changed(self, *_: object) -> None:
        if self._syncing or not self._ui_ready:
            return
        try:
            config = self._config_from_editor()
        except (TypeError, ValueError) as exc:
            self._log(f"Invalid configuration: {exc}")
            return
        self.config = config
        self.engine = FilterEngine(config)
        self.session.set_config(self.config)
        for side in ("left", "right"):
            self._update_mode_enablement(side)
        self._update_mode_label()

    def _config_from_editor(self) -> ControllerConfig:
        return ControllerConfig(
            left=self._stick_from_editor("left"),
            right=self._stick_from_editor("right"),
        )

    def _stick_from_editor(self, side: str) -> StickConfig:
        editor = self._editors[side]
        mode = editor.mode.currentData()
        curve = editor.curve.currentData()
        if not isinstance(mode, DeadzoneMode):
            mode = DeadzoneMode.RADIAL
        if not isinstance(curve, ResponseCurve):
            curve = ResponseCurve.LINEAR
        return StickConfig(
            mode=mode,
            radius=editor.radius.value(),
            x=AxisDeadzone(
                positive=editor.x_positive.value(),
                negative=editor.x_negative.value(),
            ),
            y=AxisDeadzone(
                positive=editor.y_positive.value(),
                negative=editor.y_negative.value(),
            ),
            hysteresis=editor.hysteresis.value(),
            curve=curve,
            exponent=editor.exponent.value(),
            digital_normalize_diagonal=editor.diagonal.isChecked(),
        )

    def _update_mode_label(self) -> None:
        self.mode_label.setText(
            f"{self.profile_name}: left {self.config.left.mode.value}, "
            f"right {self.config.right.mode.value}"
        )

    # --------------------------------------------------------------- live

    def _tick(self) -> None:
        if not hasattr(self, "session") or not self.isVisible():
            return
        if self.slot is None:
            self.left_view.clear_state()
            self.right_view.clear_state()
            return
        try:
            state = self.reader.read(self.slot)
        except XInputError as exc:
            self.status_label.setText("Read error")
            self._log(f"XInput read error: {exc}")
            return
        if state is None:
            self.status_label.setText("Disconnected")
            self.left_view.clear_state()
            self.right_view.clear_state()
            self.slot_label.setText("—")
            return

        left, right = self.engine.apply(
            (state.left.x, state.left.y),
            (state.right.x, state.right.y),
        )
        self.left_view.set_state(
            (state.left.x, state.left.y), left, self._visual_deadzone(self.config.left)
        )
        self.right_view.set_state(
            (state.right.x, state.right.y), right, self._visual_deadzone(self.config.right)
        )
        self.left_values.setText(
            f"({state.left.x:+.3f}, {state.left.y:+.3f}) → ({left[0]:+.3f}, {left[1]:+.3f})"
        )
        self.right_values.setText(
            f"({state.right.x:+.3f}, {state.right.y:+.3f}) → "
            f"({right[0]:+.3f}, {right[1]:+.3f})"
        )
        buttons = ", ".join(sorted(state.pressed_buttons)) or "—"
        self.buttons_label.setText(buttons)
        self.left_trigger_bar.setValue(int(state.left_trigger * 100))
        self.right_trigger_bar.setValue(int(state.right_trigger * 100))

        drift = state.left.magnitude
        self.status_label.setText("Connected")
        self.slot_label.setText(str(self.slot))
        self.drift_label.setText(f"{drift * 100.0:.1f}%")
        self.severity_label.setText(_severity(drift))
        status = self.session.status
        self.bridge_label.setText(
            f"Running (virtual slot {status.virtual_slot})"
            if status.bridge_running
            else "Stopped"
        )
        covered = self._profile_covers(state.left.x, state.left.y)
        self.recommendation_label.setText(
            "Current profile covers the resting position."
            if covered
            else "Increase the left deadzone or run calibration."
        )

        self._frame_count += 1
        now = time.monotonic()
        if now - self._fps_started >= 1.0:
            self._fps = self._frame_count / (now - self._fps_started)
            self._frame_count = 0
            self._fps_started = now
            self.stats_label.setText(f"{self._fps:.0f} Hz, profile {self.profile_name}")

    def _profile_covers(self, x: float, y: float) -> bool:
        stick = self.config.left
        if stick.mode is DeadzoneMode.RADIAL:
            return math.hypot(x, y) <= stick.radius
        x_threshold = stick.x.positive if x >= 0.0 else stick.x.negative
        y_threshold = stick.y.positive if y >= 0.0 else stick.y.negative
        return abs(x) <= x_threshold and abs(y) <= y_threshold

    @staticmethod
    def _visual_deadzone(stick: StickConfig) -> float:
        if stick.mode is DeadzoneMode.RADIAL:
            return stick.radius
        return max(
            stick.x.positive, stick.x.negative, stick.y.positive, stick.y.negative
        )

    # ------------------------------------------------------------ session

    def _toggle_bridge(self, checked: bool) -> None:
        self.session.set_enabled(checked)
        self.settings.setValue("correction/enabled", checked)
        self._sync_correction_ui(checked)
        self._session_tick()
        self._log(
            "Correction enabled"
            if checked
            else "Correction disabled; physical controller restored"
        )

    def _sync_correction_ui(self, enabled: bool) -> None:
        self.bridge_button.blockSignals(True)
        self.bridge_button.setChecked(enabled)
        self.bridge_button.blockSignals(False)
        self.bridge_button.setText("Stop bridge" if enabled else "Start bridge")
        if getattr(self, "tray", None) is not None:
            self.tray_correction.blockSignals(True)
            self.tray_correction.setChecked(enabled)
            self.tray_correction.blockSignals(False)

    def _session_tick(self) -> None:
        if not hasattr(self, "session"):
            return
        now = time.monotonic()
        if now - self._last_session_tick > 10.0:
            self._log("Resumed from sleep; resetting controller session")
            self.session.recover()
        self._last_session_tick = now
        status = self.session.tick()
        self.slot = status.physical_slot
        if status.error and status.error != self._last_session_error:
            self._log(f"Correction error: {status.error}")
            self._last_session_error = status.error
        elif not status.error:
            self._last_session_error = None
        self._update_session_status(status)
        self._update_tray(status)
        if (
            status.connected
            and status.virtual_slot not in (None, 0)
            and not self._ordering_warned
        ):
            self._ordering_warned = True
            message = (
                "The corrected pad is not controller 0. Reconnect the controller "
                "after the app starts so games that read only controller 0 use it."
            )
            self._log(message)
            tray = getattr(self, "tray", None)
            if tray is not None:
                tray.showMessage(
                    "Controller order", message, QSystemTrayIcon.MessageIcon.Warning, 6000
                )

    def _update_session_status(self, status: SessionStatus) -> None:
        if status.bridge_running:
            self.bridge_label.setText(f"Running (virtual slot {status.virtual_slot})")
        else:
            self.bridge_label.setText("Stopped")
        if not status.enabled:
            self.status_label.setText("Correction off")
            self.slot_label.setText("—")
        elif status.connected:
            self.status_label.setText("Connected")
            self.slot_label.setText(str(status.physical_slot))
        else:
            self.status_label.setText("Waiting for controller")
            self.slot_label.setText("—")

    def _update_tray(self, status: SessionStatus) -> None:
        tray = getattr(self, "tray", None)
        if tray is None:
            return
        if not status.enabled:
            state = "correction disabled"
        elif status.connected:
            state = f"connected, physical slot {status.physical_slot}"
        else:
            state = "waiting for controller"
        tray.setToolTip(f"Thony Controller Fix — {state}")

    # --------------------------------------------------------------- tray

    def _build_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self._log("System tray unavailable; close will exit")
            self.tray = None
            return
        icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
        self.setWindowIcon(icon)
        self.tray = QSystemTrayIcon(icon, self)
        self.tray.setToolTip("Thony Controller Fix")

        menu = QMenu(self)
        show_action = QAction("Show window", self)
        show_action.triggered.connect(self._show_window)
        menu.addAction(show_action)
        menu.addSeparator()

        self.tray_correction = QAction("Correction enabled", self)
        self.tray_correction.setCheckable(True)
        self.tray_correction.setChecked(self.session.enabled)
        self.tray_correction.triggered.connect(self._on_tray_correction)
        menu.addAction(self.tray_correction)

        self.tray_startup = QAction("Start with Windows", self)
        self.tray_startup.setCheckable(True)
        self.tray_startup.setChecked(startup.is_enabled())
        self.tray_startup.triggered.connect(self._on_startup_toggled)
        menu.addAction(self.tray_startup)

        menu.addSeparator()
        restore = QAction("Restore original controller", self)
        restore.triggered.connect(self._restore_original)
        menu.addAction(restore)
        restart = QAction("Restart application", self)
        restart.triggered.connect(self._restart_application)
        menu.addAction(restart)
        logs = QAction("Open logs folder", self)
        logs.triggered.connect(self._open_logs)
        menu.addAction(logs)
        menu.addSeparator()
        quit_action = QAction("Quit", self)
        quit_action.triggered.connect(self._quit_application)
        menu.addAction(quit_action)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            if self.isVisible():
                self.hide()
            else:
                self._show_window()

    def _on_tray_correction(self, checked: bool) -> None:
        self._toggle_bridge(checked)

    def _show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _open_logs(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_directory())))

    def _restart_application(self) -> None:
        from PySide6.QtCore import QProcess

        self.session.shutdown()
        if getattr(sys, "frozen", False):
            program, arguments = sys.executable, ["--background"]
        else:
            program = sys.executable
            arguments = ["-m", "controller_fix", "gui", "--background"]
        QProcess.startDetached(program, arguments)
        self._quit_application()

    def _quit_application(self) -> None:
        self._quitting = True
        self.session.shutdown()
        if hasattr(self, "tray") and self.tray is not None:
            self.tray.hide()
        QApplication.quit()

    def _on_startup_toggled(self, checked: bool) -> None:
        command = (
            startup.startup_command(Path(sys.executable))
            if getattr(sys, "frozen", False)
            else f'"{sys.executable}" -m controller_fix gui --background'
        )
        ok = startup.enable_command(command) if checked else startup.disable()
        if not ok:
            QMessageBox.warning(
                self,
                "Startup",
                "Could not update the Windows startup task. "
                "Run the installed application (or the install script) and try again.",
            )
            if hasattr(self, "startup_check"):
                self.startup_check.blockSignals(True)
                self.startup_check.setChecked(startup.is_enabled())
                self.startup_check.blockSignals(False)
            if getattr(self, "tray_startup", None) is not None:
                self.tray_startup.blockSignals(True)
                self.tray_startup.setChecked(startup.is_enabled())
                self.tray_startup.blockSignals(False)
            return
        self._log("Start with Windows " + ("enabled" if checked else "disabled"))
        if hasattr(self, "startup_check"):
            self.startup_check.blockSignals(True)
            self.startup_check.setChecked(checked)
            self.startup_check.blockSignals(False)
        if getattr(self, "tray_startup", None) is not None:
            self.tray_startup.blockSignals(True)
            self.tray_startup.setChecked(checked)
            self.tray_startup.blockSignals(False)

    def _restore_original(self) -> None:
        self.session.shutdown()
        self.settings.setValue("correction/enabled", False)
        self._sync_correction_ui(False)
        self._log("Original controller restored (virtual pad closed, HidHide cleared)")

    def _emergency_stop(self) -> None:
        self._restore_original()
        self.statusBar().showMessage(
            "Emergency stop: virtual pad neutral and physical controller restored", 5000
        )

    # -------------------------------------------------------- calibration

    def _prepare_capture(self) -> None:
        self._samples = []
        self._last_analysis = None
        self._guided = False
        self._guided_by_direction = {}
        self._calibration_side = str(self.calibration_stick.currentData())
        self._calibration_started = time.monotonic()
        self.calibration_progress.setValue(0)
        self.calibration_start.setEnabled(False)
        self.guided_button.setEnabled(False)
        self.apply_calibration_button.setEnabled(False)
        self.sample_plot.clear_samples()

    def _start_calibration(self) -> None:
        if self.slot is None:
            self._log("Connect a controller before calibrating")
            return
        self._prepare_capture()
        self.calibration_instruction.setText("Capturing… leave the stick untouched.")
        self.analysis_text.setPlainText("Capturing… leave the stick untouched.")
        self.capture_timer.start()
        self._log(f"Calibration started for {self._calibration_side} stick")

    def _start_guided_calibration(self) -> None:
        if self.slot is None:
            self._log("Connect a controller before calibrating")
            return
        self._prepare_capture()
        self._guided = True
        self._guided_index = 0
        self._guided_phase = "move"
        self._guided_phase_started = time.monotonic()
        self._guided_by_direction = {direction: [] for direction in GUIDED_DIRECTIONS}
        self.calibration_instruction.setText(self._guided_prompt())
        self.analysis_text.setPlainText("Guided capture in progress.")
        self.capture_timer.start()
        self._log("Guided 8-direction calibration started")

    def _guided_prompt(self) -> str:
        direction = GUIDED_DIRECTIONS[self._guided_index]
        if self._guided_phase == "move":
            return f"Move the stick fully {direction} and hold it."
        return f"Release the stick and leave it still ({direction})."

    def _abort_capture(self, reason: str) -> None:
        self.capture_timer.stop()
        self._guided = False
        self.calibration_start.setEnabled(True)
        self.guided_button.setEnabled(True)
        self.calibration_instruction.setText("Capture aborted.")
        self._log(f"Calibration aborted: {reason}")

    def _capture_tick(self) -> None:
        if self.slot is None:
            self._abort_capture("no controller")
            return
        state = self.reader.read(self.slot)
        if state is None:
            self._abort_capture("controller disconnected")
            return
        stick = state.left if self._calibration_side == "left" else state.right
        if self._guided:
            self._guided_tick(stick)
            return
        self._samples.append(Sample(stick.x, stick.y))
        total = self.calibration_duration.value()
        elapsed = time.monotonic() - self._calibration_started
        self.calibration_progress.setValue(min(100, int(elapsed / total * 100)))
        if elapsed >= total:
            self.capture_timer.stop()
            self.calibration_start.setEnabled(True)
            self.guided_button.setEnabled(True)
            self._finish_calibration()

    def _guided_tick(self, stick: StickState) -> None:
        now = time.monotonic()
        elapsed = now - self._guided_phase_started
        direction = GUIDED_DIRECTIONS[self._guided_index]
        if self._guided_phase == "move":
            if elapsed >= GUIDED_MOVE_SECONDS:
                self._guided_phase = "rest"
                self._guided_phase_started = now
                self.calibration_instruction.setText(self._guided_prompt())
        else:
            sample = Sample(stick.x, stick.y)
            self._samples.append(sample)
            self._guided_by_direction[direction].append(sample)
            if elapsed >= GUIDED_REST_SECONDS:
                self._guided_index += 1
                if self._guided_index >= len(GUIDED_DIRECTIONS):
                    self.capture_timer.stop()
                    self.calibration_start.setEnabled(True)
                    self.guided_button.setEnabled(True)
                    self._guided = False
                    self.calibration_progress.setValue(100)
                    self._finish_calibration()
                    return
                self._guided_phase = "move"
                self._guided_phase_started = now
                self.calibration_instruction.setText(self._guided_prompt())
        steps = len(GUIDED_DIRECTIONS) * 2
        done = self._guided_index * 2 + (0 if self._guided_phase == "move" else 1)
        self.calibration_progress.setValue(min(100, int(done / steps * 100)))

    def _finish_calibration(self) -> None:
        if not self._samples:
            self._abort_capture("no samples collected")
            return
        try:
            analysis = analyze_rest(self._samples)
        except ValueError as exc:
            self._abort_capture(f"analysis failed: {exc}")
            return
        self._last_analysis = analysis
        self.sample_plot.set_samples(self._samples, analysis.recommended_radius)
        extra = ""
        if self._guided_by_direction:
            try:
                directional = analyze_directional(
                    self._guided_by_direction, min_samples=5
                )
            except ValueError as exc:
                extra = f"\ndirectional analysis unavailable: {exc}"
            else:
                extra = (
                    f"\ndirectional hysteresis gap: {directional.hysteresis_gap * 100:.1f}%"
                    f"\nmax center shift: {directional.max_center_shift * 100:.1f}%"
                )
        self.analysis_text.setPlainText(self._format_analysis(analysis) + extra)
        self.apply_calibration_button.setEnabled(True)
        self.calibration_instruction.setText(
            "Capture complete. Apply the recommendation or run again."
        )
        self._log(
            f"Calibration finished: {analysis.sample_count} samples, "
            f"recommended radius {analysis.recommended_radius * 100:.1f}%"
        )

    @staticmethod
    def _format_analysis(analysis: RestAnalysis) -> str:
        return "\n".join(
            [
                f"samples: {analysis.sample_count}",
                f"outliers: {analysis.outlier_count}",
                f"center: ({analysis.center_x:+.4f}, {analysis.center_y:+.4f})",
                f"drift p50: {analysis.drift_p50 * 100:.1f}%",
                f"drift p95: {analysis.drift_p95 * 100:.1f}%",
                f"drift max: {analysis.drift_max * 100:.1f}%",
                f"jitter RMS: {analysis.jitter_rms * 100:.1f}%",
                f"stability: {analysis.stability_score:.2f}",
                f"recommended radius: {analysis.recommended_radius * 100:.1f}%",
                "recommended X: "
                f"+{analysis.recommended_x.positive * 100:.1f}% / "
                f"-{analysis.recommended_x.negative * 100:.1f}%",
                "recommended Y: "
                f"+{analysis.recommended_y.positive * 100:.1f}% / "
                f"-{analysis.recommended_y.negative * 100:.1f}%",
            ]
        )

    def _apply_calibration(self) -> None:
        analysis = self._last_analysis
        if analysis is None:
            return
        if self._calibration_side == "left":
            self.config = ControllerConfig(
                left=replace(
                    self.config.left,
                    mode=DeadzoneMode.PER_AXIS,
                    x=analysis.recommended_x,
                    y=analysis.recommended_y,
                ),
                right=self.config.right,
            )
        else:
            self.config = ControllerConfig(
                left=self.config.left,
                right=replace(
                    self.config.right,
                    mode=DeadzoneMode.RADIAL,
                    radius=analysis.recommended_radius,
                ),
            )
        self.engine = FilterEngine(self.config)
        self.session.set_config(self.config)
        self._sync_editor_from_config()
        self._log(f"Applied calibration to the {self._calibration_side} stick")

    # ------------------------------------------------------------ hardware

    def _inspect_usb(self) -> None:
        self.hardware_text.clear()
        try:
            devices = find_xbox_devices()
        except UsbUnavailableError as exc:
            self.hardware_text.setPlainText(f"USB backend unavailable: {exc}")
            return
        if not devices:
            self.hardware_text.setPlainText(
                "No Xbox USB device visible to libusb. If the controller is connected, "
                "its vendor interface is owned by the Microsoft driver."
            )
            return
        lines: list[str] = []
        for device in devices:
            info = describe_device(device)
            lines.append(
                f"USB {info.vendor_id:04x}:{info.product_id:04x} bus={info.bus} "
                f"address={info.address} bcdDevice=0x{info.bcd_device:04x}"
            )
            lines.append(
                f"  serial={info.serial_number!r} product={info.product!r} "
                f"manufacturer={info.manufacturer!r}"
            )
            for endpoint in info.endpoints:
                lines.append(
                    f"  endpoint 0x{endpoint.address:02x} {endpoint.direction} "
                    f"{endpoint.transfer_type} max_packet={endpoint.max_packet_size}"
                )
        self.hardware_text.setPlainText("\n".join(lines))
        self._log("USB descriptors inspected")

    def _read_hardware_calibration(self) -> None:
        try:
            devices = find_xbox_devices()
        except UsbUnavailableError as exc:
            self.hardware_text.setPlainText(f"USB backend unavailable: {exc}")
            return
        if not devices:
            self.hardware_text.setPlainText("No Xbox USB device visible to libusb.")
            return
        transport: GipUsbTransport | None = None
        try:
            transport = GipUsbTransport(devices[0])
            result = read_calibration(transport)
        except UsbTransportError as exc:
            self.hardware_text.setPlainText(f"USB transport error:\n{exc}")
            self._log("Calibration read failed")
            return
        finally:
            if transport is not None:
                transport.close()

        lines = [f"packets observed: {len(result.packets)}"]
        for packet in result.packets:
            lines.append(
                f"  cmd=0x{packet.command:02x} flags=0x{packet.flags:02x} "
                f"seq={packet.sequence} payload={packet.payload.hex(' ')}"
            )
        if result.calibration is None:
            lines.append(
                "No calibration reply. Firmware below 5.19.3221.0 does not answer "
                "this command; the target 5.11.3118.0 is expected to time out."
            )
        elif isinstance(result.calibration, CalibrationRejected):
            lines.append(f"Calibration read rejected with code {result.calibration.code}.")
        elif isinstance(result.calibration, CalibrationRead):
            lines.append(f"status=0x{result.calibration.status:02x}")
            for name, stick in result.calibration.sticks.items():
                lines.append(
                    f"  {name} stick h=({stick.horizontal_min},{stick.horizontal_max}) "
                    f"v=({stick.vertical_min},{stick.vertical_max})"
                )
            for name, trigger in result.calibration.triggers.items():
                lines.append(
                    f"  {name} trigger=({trigger.minimum},{trigger.maximum})"
                )
        self.hardware_text.setPlainText("\n".join(lines))
        self._log("Calibration read completed")

    # --------------------------------------------------------- diagnostics

    def _log(self, message: str) -> None:
        self._logger.info(message)
        if hasattr(self, "log_text"):
            stamp = time.strftime("%H:%M:%S")
            self.log_text.appendPlainText(f"{stamp}  {message}")
        self.statusBar().showMessage(message, 5000)

    def _export_diagnostics(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Export diagnostics", "thony-diagnostics.json", "JSON (*.json)"
        )
        if not path:
            return
        payload: dict[str, Any] = {
            "version": __version__,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "slot": self.slot,
            "profile": self.profile_name,
            "config": config_to_dict(self.config),
            "bridge_running": self.session.status.bridge_running,
            "log": self.log_text.toPlainText(),
        }
        try:
            Path(path).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Export diagnostics", str(exc))
            return
        self._log(f"Diagnostics exported to {path}")

    # ------------------------------------------------------------ settings

    def _apply_current_theme(self) -> None:
        app = QApplication.instance()
        if isinstance(app, QApplication):
            apply_theme(app, self.dark)

    def _on_theme_toggled(self, checked: bool) -> None:
        self.dark = checked
        self.settings.setValue("theme/dark", checked)
        self._apply_current_theme()

    def _on_poll_rate_changed(self, value: int) -> None:
        self.settings.setValue("ui/poll_hz", value)
        self.live_timer.setInterval(max(4, int(1000 / value)))

    def _on_bridge_rate_changed(self, value: int) -> None:
        self.settings.setValue("bridge/poll_hz", value)
        if hasattr(self, "session"):
            self.session.set_poll_hz(float(value))

    def _on_auto_detect_toggled(self, checked: bool) -> None:
        self.settings.setValue("device/auto_detect", checked)
        if checked:
            self.detect_timer.start()
        else:
            self.detect_timer.stop()

    def closeEvent(self, event: QCloseEvent) -> None:
        tray = getattr(self, "tray", None)
        if tray is not None and not self._quitting:
            self.hide()
            event.ignore()
            if not self._tray_message_shown:
                self._tray_message_shown = True
                tray.showMessage(
                    "Thony Controller Fix",
                    "Still running in the system tray. Use Quit to exit.",
                    QSystemTrayIcon.MessageIcon.Information,
                    4000,
                )
            return
        self.capture_timer.stop()
        self.detect_timer.stop()
        self.live_timer.stop()
        self._session_timer.stop()
        self.session.shutdown()
        self.settings.setValue("bridge/poll_hz", self.bridge_hz_spin.value())
        event.accept()
