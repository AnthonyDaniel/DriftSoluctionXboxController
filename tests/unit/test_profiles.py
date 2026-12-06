from __future__ import annotations

import json

import pytest

from controller_fix.calibration.analysis import Sample, analyze_rest
from controller_fix.core.config import ControllerConfig, DeadzoneMode, ResponseCurve, StickConfig
from controller_fix.profiles.defaults import DEFAULT_PROFILES, asymmetric_repair_from
from controller_fix.profiles.store import (
    ProfileError,
    ProfileStore,
    config_from_dict,
    config_to_dict,
)


def test_drift_repair_profile_matches_the_requested_defaults() -> None:
    config = DEFAULT_PROFILES["drift_repair"]
    assert config.left.mode is DeadzoneMode.RADIAL
    assert config.left.radius == pytest.approx(0.60)
    assert config.right.radius == pytest.approx(0.05)


def test_keyboard_style_profile_uses_digital_left_stick() -> None:
    config = DEFAULT_PROFILES["keyboard_style"]
    assert config.left.mode is DeadzoneMode.DIGITAL
    assert config.left.x.positive == pytest.approx(0.40)
    assert config.right.mode is DeadzoneMode.RADIAL


def test_original_profile_applies_no_correction() -> None:
    config = DEFAULT_PROFILES["original"]
    assert config.left.radius == 0.0
    assert config.right.radius == 0.0


def test_casual_gaming_profile_uses_aggressive_curve() -> None:
    config = DEFAULT_PROFILES["casual_gaming"]
    assert config.left.curve is ResponseCurve.AGGRESSIVE
    assert config.left.exponent == pytest.approx(2.0)


def test_asymmetric_profile_is_built_from_measurements() -> None:
    samples = [Sample(0.20, 0.0)] * 20 + [Sample(-0.40, 0.0)] * 20
    analysis = analyze_rest(samples)
    config = asymmetric_repair_from(analysis)

    assert config.left.mode is DeadzoneMode.PER_AXIS
    assert config.left.x.positive == pytest.approx(analysis.recommended_x.positive)
    assert config.left.x.negative == pytest.approx(analysis.recommended_x.negative)
    assert config.right.radius == pytest.approx(0.05)


def test_configuration_dict_round_trip() -> None:
    original = DEFAULT_PROFILES["keyboard_style"]
    restored = config_from_dict(json.loads(json.dumps(config_to_dict(original))))
    assert restored == original


def test_profile_store_saves_loads_lists_and_deletes(tmp_path: object) -> None:
    store = ProfileStore(tmp_path)  # type: ignore[arg-type]
    config = ControllerConfig(left=StickConfig(radius=0.25))

    path = store.save("mine", config)
    assert path.exists()
    assert store.list() == ["mine"]
    assert store.load("mine") == config
    assert store.delete("mine") is True
    assert store.list() == []
    assert store.delete("mine") is False


def test_profile_store_rejects_path_traversal(tmp_path: object) -> None:
    store = ProfileStore(tmp_path)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        store.save("../escape", ControllerConfig())
    with pytest.raises(ValueError):
        store.load("bad/name")


def test_profile_store_reports_corrupted_files(tmp_path: object) -> None:
    directory = tmp_path  # type: ignore[assignment]
    (directory / "broken.json").write_text("{not valid json", encoding="utf-8")  # type: ignore[operator]
    store = ProfileStore(directory)  # type: ignore[arg-type]

    with pytest.raises(ProfileError):
        store.load("broken")


def test_profile_store_reports_a_missing_configuration(tmp_path: object) -> None:
    directory = tmp_path  # type: ignore[assignment]
    (directory / "empty.json").write_text('{"version": 1}', encoding="utf-8")  # type: ignore[operator]
    store = ProfileStore(directory)  # type: ignore[arg-type]

    with pytest.raises(ProfileError):
        store.load("empty")


def test_invalid_configuration_dict_is_rejected() -> None:
    with pytest.raises(ProfileError):
        config_from_dict({"left": {"mode": "bogus"}, "right": {}})
