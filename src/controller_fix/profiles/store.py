"""JSON persistence for user profiles."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from pathlib import Path

from controller_fix.core.config import (
    AxisDeadzone,
    ControllerConfig,
    DeadzoneMode,
    ResponseCurve,
    StickConfig,
)

_PROFILE_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SCHEMA_VERSION = 1


class ProfileError(RuntimeError):
    """Raised when a profile cannot be read, written or parsed."""


def default_profile_directory() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / "ThonyControllerFix" / "profiles"
    return Path.home() / ".thony-controller-fix" / "profiles"


def _stick_to_dict(stick: StickConfig) -> dict[str, object]:
    return {
        "mode": stick.mode.value,
        "radius": stick.radius,
        "x": {"positive": stick.x.positive, "negative": stick.x.negative},
        "y": {"positive": stick.y.positive, "negative": stick.y.negative},
        "hysteresis": stick.hysteresis,
        "curve": stick.curve.value,
        "exponent": stick.exponent,
        "digital_normalize_diagonal": stick.digital_normalize_diagonal,
    }


def config_to_dict(config: ControllerConfig) -> dict[str, object]:
    return {
        "left": _stick_to_dict(config.left),
        "right": _stick_to_dict(config.right),
    }


def _axis_from_dict(data: object) -> AxisDeadzone:
    if not isinstance(data, Mapping):
        raise ProfileError("axis deadzone must be an object")
    return AxisDeadzone(
        positive=float(data.get("positive", 0.0)),
        negative=float(data.get("negative", 0.0)),
    )


def _stick_from_dict(data: object) -> StickConfig:
    if not isinstance(data, Mapping):
        raise ProfileError("stick configuration must be an object")
    return StickConfig(
        mode=DeadzoneMode(str(data.get("mode", DeadzoneMode.RADIAL.value))),
        radius=float(data.get("radius", 0.0)),
        x=_axis_from_dict(data.get("x", {})),
        y=_axis_from_dict(data.get("y", {})),
        hysteresis=float(data.get("hysteresis", 0.0)),
        curve=ResponseCurve(str(data.get("curve", ResponseCurve.LINEAR.value))),
        exponent=float(data.get("exponent", 2.0)),
        digital_normalize_diagonal=bool(data.get("digital_normalize_diagonal", True)),
    )


def config_from_dict(data: object) -> ControllerConfig:
    if not isinstance(data, Mapping):
        raise ProfileError("profile configuration must be an object")
    try:
        return ControllerConfig(
            left=_stick_from_dict(data["left"]),
            right=_stick_from_dict(data["right"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ProfileError(f"invalid profile: {exc}") from exc


class ProfileStore:
    """Saves and loads profiles as JSON files in a single directory."""

    def __init__(self, directory: Path | None = None) -> None:
        self._directory = directory if directory is not None else default_profile_directory()

    @property
    def directory(self) -> Path:
        return self._directory

    def _path(self, name: str) -> Path:
        if not _PROFILE_NAME.fullmatch(name):
            raise ValueError(f"invalid profile name: {name!r}")
        return self._directory / f"{name}.json"

    def save(self, name: str, config: ControllerConfig) -> Path:
        path = self._path(name)
        payload = {"version": _SCHEMA_VERSION, "config": config_to_dict(config)}
        try:
            self._directory.mkdir(parents=True, exist_ok=True)
            # Write-then-rename keeps a crash from leaving a truncated profile.
            staging = path.with_name(f"{path.name}.tmp")
            staging.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            staging.replace(path)
        except OSError as exc:
            raise ProfileError(f"cannot save profile {name!r}: {exc}") from exc
        return path

    def load(self, name: str) -> ControllerConfig:
        path = self._path(name)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ProfileError(f"cannot read profile {name!r}: {exc}") from exc
        if not isinstance(payload, Mapping) or "config" not in payload:
            raise ProfileError(f"profile {name!r} has no configuration")
        return config_from_dict(payload["config"])

    def list(self) -> list[str]:
        if not self._directory.is_dir():
            return []
        return sorted(path.stem for path in self._directory.glob("*.json"))

    def delete(self, name: str) -> bool:
        path = self._path(name)
        if not path.exists():
            return False
        try:
            path.unlink()
        except OSError as exc:
            raise ProfileError(f"cannot delete profile {name!r}: {exc}") from exc
        return True
