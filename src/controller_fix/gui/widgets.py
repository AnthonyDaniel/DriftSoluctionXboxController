"""Custom painting widgets for stick positions and calibration samples."""

from __future__ import annotations

import math
from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPalette, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QWidget

from controller_fix.calibration.analysis import Sample


def _unit_to_screen(
    x: float,
    y: float,
    center: QPointF,
    radius: float,
) -> QPointF:
    return QPointF(center.x() + x * radius, center.y() - y * radius)


class StickView(QWidget):
    """Draws raw and corrected positions over a deadzone circle."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._title = title
        self._raw = (0.0, 0.0)
        self._corrected: tuple[float, float] | None = None
        self._deadzone = 0.0
        self.setMinimumSize(230, 230)

    def set_state(
        self,
        raw: tuple[float, float],
        corrected: tuple[float, float] | None,
        deadzone: float,
    ) -> None:
        self._raw = raw
        self._corrected = corrected
        self._deadzone = deadzone
        self.update()

    def clear_state(self) -> None:
        self._raw = (0.0, 0.0)
        self._corrected = None
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        window = palette.color(QPalette.ColorRole.Window)
        base = palette.color(QPalette.ColorRole.Base)
        text = palette.color(QPalette.ColorRole.WindowText)
        muted = palette.color(QPalette.ColorRole.PlaceholderText)
        accent = palette.color(QPalette.ColorRole.Highlight)
        painter.fillRect(event.rect(), window)

        side = float(min(self.width(), self.height()) - 36)
        center = QPointF(self.width() / 2.0, self.height() / 2.0 + 6.0)
        radius = side / 2.0

        painter.setPen(QPen(muted, 1.0))
        painter.setBrush(base)
        painter.drawEllipse(center, radius, radius)
        painter.setPen(QPen(muted, 1.0, Qt.PenStyle.DashLine))
        painter.drawLine(
            QPointF(center.x() - radius, center.y()),
            QPointF(center.x() + radius, center.y()),
        )
        painter.drawLine(
            QPointF(center.x(), center.y() - radius),
            QPointF(center.x(), center.y() + radius),
        )

        if self._deadzone > 0.0:
            zone = QColor(accent)
            zone.setAlpha(45)
            painter.setBrush(zone)
            painter.setPen(QPen(accent, 1.0))
            painter.drawEllipse(center, radius * self._deadzone, radius * self._deadzone)

        raw_point = _unit_to_screen(self._raw[0], self._raw[1], center, radius)
        painter.setPen(QPen(muted, 1.0))
        painter.setBrush(muted)
        painter.drawEllipse(raw_point, 4.0, 4.0)

        if self._corrected is not None:
            fixed = _unit_to_screen(self._corrected[0], self._corrected[1], center, radius)
            painter.setPen(QPen(accent, 2.0))
            painter.drawLine(center, fixed)
            painter.setBrush(accent)
            painter.drawEllipse(fixed, 5.0, 5.0)

        painter.setPen(text)
        painter.drawText(QRectF(8.0, 6.0, self.width() - 16.0, 20.0), self._title)
        values = f"raw {self._raw[0]:+.2f}, {self._raw[1]:+.2f}"
        if self._corrected is not None:
            values += f"   fixed {self._corrected[0]:+.2f}, {self._corrected[1]:+.2f}"
        painter.setPen(muted)
        painter.drawText(
            QRectF(8.0, self.height() - 24.0, self.width() - 16.0, 20.0),
            values,
        )


class SamplePlot(QWidget):
    """Scatter plot of resting samples with the recommended deadzone circle."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._samples: list[Sample] = []
        self._radius = 0.0
        self.setMinimumSize(260, 260)

    def set_samples(self, samples: Sequence[Sample], radius: float) -> None:
        self._samples = list(samples)
        self._radius = radius
        self.update()

    def clear_samples(self) -> None:
        self._samples = []
        self._radius = 0.0
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        painter.fillRect(event.rect(), palette.color(QPalette.ColorRole.Window))
        base = palette.color(QPalette.ColorRole.Base)
        muted = palette.color(QPalette.ColorRole.PlaceholderText)
        accent = palette.color(QPalette.ColorRole.Highlight)
        text = palette.color(QPalette.ColorRole.WindowText)

        side = float(min(self.width(), self.height()) - 36)
        center = QPointF(self.width() / 2.0, self.height() / 2.0 + 6.0)
        radius = side / 2.0
        painter.setPen(QPen(muted, 1.0))
        painter.setBrush(base)
        painter.drawEllipse(center, radius, radius)
        painter.setPen(QPen(muted, 1.0, Qt.PenStyle.DashLine))
        painter.drawLine(
            QPointF(center.x() - radius, center.y()),
            QPointF(center.x() + radius, center.y()),
        )
        painter.drawLine(
            QPointF(center.x(), center.y() - radius),
            QPointF(center.x(), center.y() + radius),
        )

        painter.setPen(QPen(muted, 1.0))
        for sample in self._samples:
            point = _unit_to_screen(sample.x, sample.y, center, radius)
            painter.drawEllipse(point, 1.6, 1.6)

        if self._radius > 0.0:
            zone = QColor(accent)
            zone.setAlpha(35)
            painter.setBrush(zone)
            painter.setPen(QPen(accent, 1.5))
            painter.drawEllipse(center, radius * self._radius, radius * self._radius)

        painter.setPen(text)
        painter.drawText(
            QRectF(8.0, 6.0, self.width() - 16.0, 20.0),
            f"resting samples: {len(self._samples)}",
        )
        painter.setPen(muted)
        painter.drawText(
            QRectF(8.0, self.height() - 24.0, self.width() - 16.0, 20.0),
            f"recommended radius: {self._radius * 100.0:.1f}%",
        )


class LabeledSlider(QWidget):
    """A slider normalized to 0..1 with a percentage label."""

    value_changed = Signal(float)

    def __init__(
        self,
        label: str,
        *,
        maximum: float = 0.95,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._maximum = maximum
        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(0, round(maximum * 1000))
        self._value_label = QLabel("0.0%")
        self._value_label.setMinimumWidth(52)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        title = QLabel(label)
        title.setMinimumWidth(72)
        layout.addWidget(title)
        layout.addWidget(self._slider, 1)
        layout.addWidget(self._value_label)

        self._slider.valueChanged.connect(self._on_changed)

    def _on_changed(self, raw: int) -> None:
        self._value_label.setText(f"{raw / 10.0:.1f}%")
        self.value_changed.emit(raw / 1000.0)

    def value(self) -> float:
        return self._slider.value() / 1000.0

    def set_value(self, value: float) -> None:
        clamped = max(0.0, min(self._maximum, value))
        self._slider.blockSignals(True)
        self._slider.setValue(round(clamped * 1000))
        self._slider.blockSignals(False)
        self._value_label.setText(f"{clamped * 100.0:.1f}%")


def visual_deadzone(radius: float, thresholds: Sequence[float], digital: bool) -> float:
    """Radius to draw for the current mode."""
    if digital or thresholds:
        return max([radius, *thresholds])
    return radius


def magnitude(point: tuple[float, float]) -> float:
    return math.hypot(*point)
