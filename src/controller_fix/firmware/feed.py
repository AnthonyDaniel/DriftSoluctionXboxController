"""Microsoft's Xbox Accessories firmware feed (read-only).

The feed is the JSON index the Xbox Accessories app uses. Files carry their
base64url SHA-256 in the file name, so a download can be verified without a
separate signature file. Nothing here talks to the controller.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

FEED_URL = "https://aka.ms/xboxaccessoriesfwcdnpcga"
_MAX_PACKAGE_BYTES = 64 * 1024 * 1024
_USER_AGENT = "ThonyControllerFix/0.1 (local firmware audit)"


class FirmwareFeedError(ValueError):
    """Raised when the firmware feed or a package cannot be trusted."""


@dataclass(frozen=True, order=True, slots=True)
class Version:
    parts: tuple[int, int, int, int]

    @classmethod
    def parse(cls, text: str) -> Version:
        pieces = text.strip().split(".")
        if len(pieces) != 4 or not all(piece.isdigit() for piece in pieces):
            raise ValueError(f"invalid firmware version: {text!r}")
        return cls(tuple(int(piece) for piece in pieces))  # type: ignore[arg-type]

    @classmethod
    def from_le(cls, data: bytes) -> Version:
        if len(data) != 8:
            raise ValueError("a version needs 8 bytes")
        parts = tuple(
            int.from_bytes(data[index : index + 2], "little") for index in range(0, 8, 2)
        )
        return cls(parts)  # type: ignore[arg-type]

    def to_le(self) -> bytes:
        return b"".join(part.to_bytes(2, "little") for part in self.parts)

    def __str__(self) -> str:
        return ".".join(str(part) for part in self.parts)


@dataclass(frozen=True, slots=True)
class FeedFile:
    name: str
    tag: str
    version: Version
    expected_hash: str

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> FeedFile:
        name = data.get("p")
        if not isinstance(name, str):
            raise FirmwareFeedError("feed file has no name")
        if "/" in name or "\\" in name or name.startswith("."):
            raise FirmwareFeedError(f"refusing unexpected firmware file name {name!r}")
        start = name.find("_v_")
        end = name.find("_h_", start + 3)
        if start < 0 or end < 0 or not name.endswith(".bin"):
            raise FirmwareFeedError(f"cannot parse firmware file name {name!r}")
        version = Version.parse(name[start + 3 : end].replace("_", "."))
        expected = name[end + 3 : -4]
        if not expected:
            raise FirmwareFeedError(f"firmware file name has no hash: {name!r}")
        tag = data.get("__t", "")
        return cls(
            name=name,
            tag=tag if isinstance(tag, str) else "",
            version=version,
            expected_hash=expected,
        )


@dataclass(frozen=True, slots=True)
class FeedDevice:
    identifier: str
    codename: str
    required: tuple[Version, ...]
    files: tuple[FeedFile, ...]

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> FeedDevice:
        identifier = data.get("id")
        if not isinstance(identifier, str):
            raise FirmwareFeedError("feed device has no id")
        codename = data.get("__n", "")
        required: list[Version] = []
        for entry in data.get("req", []) or []:
            if isinstance(entry, dict) and isinstance(entry.get("v"), str):
                required.append(Version.parse(entry["v"]))
        files = tuple(
            FeedFile.from_json(entry)
            for entry in data.get("f", []) or []
            if isinstance(entry, dict)
        )
        return cls(
            identifier=identifier,
            codename=codename if isinstance(codename, str) else "",
            required=tuple(required),
            files=files,
        )


@dataclass(frozen=True, slots=True)
class Feed:
    name: str
    version: str
    base_url: str
    devices: tuple[FeedDevice, ...]

    def device(self, vendor_id: int, product_id: int) -> FeedDevice | None:
        wanted = f"{vendor_id:04X}_{product_id:04X}"
        for device in self.devices:
            if device.identifier.upper() == wanted:
                return device
        return None


def parse_feed(text: str) -> Feed:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FirmwareFeedError(f"invalid firmware feed JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise FirmwareFeedError("firmware feed is not a JSON object")
    base_url = data.get("p")
    if not isinstance(base_url, str) or not base_url.endswith("/"):
        raise FirmwareFeedError("firmware feed has no usable base URL")
    devices = data.get("d")
    if not isinstance(devices, list):
        raise FirmwareFeedError("firmware feed has no device list")
    return Feed(
        name=str(data.get("g", "")),
        version=str(data.get("v", "")),
        base_url=base_url,
        devices=tuple(
            FeedDevice.from_json(entry) for entry in devices if isinstance(entry, dict)
        ),
    )


def fetch_feed(timeout: float = 20.0) -> Feed:
    request = urllib.request.Request(FEED_URL, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return parse_feed(response.read().decode("utf-8"))


def verify_file(data: bytes, expected_hash: str) -> bool:
    actual = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode("ascii")
    return actual == expected_hash


def cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / ".cache"
    return root / "ThonyControllerFix" / "firmware"


def download(
    feed: Feed,
    file: FeedFile,
    directory: Path | None = None,
    timeout: float = 120.0,
) -> Path:
    """Download a feed file and verify the SHA-256 in its name.

    An existing verified copy is reused. Nothing is written to the controller.
    """
    target_dir = directory if directory is not None else cache_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / file.name
    if target.is_file():
        existing = target.read_bytes()
        if verify_file(existing, file.expected_hash):
            return target

    url = feed.base_url + file.name
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(_MAX_PACKAGE_BYTES + 1)
    if len(data) > _MAX_PACKAGE_BYTES:
        raise FirmwareFeedError("firmware package is larger than 64 MiB")
    if not verify_file(data, file.expected_hash):
        actual = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode("ascii")
        raise FirmwareFeedError(
            f"firmware hash mismatch: got {actual}, expected {file.expected_hash}"
        )
    staging = target.with_name(target.name + ".part")
    staging.write_bytes(data)
    staging.replace(target)
    return target
