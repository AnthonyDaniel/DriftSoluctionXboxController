from __future__ import annotations

import base64
import hashlib
import json
import struct
from pathlib import Path

import pytest

from controller_fix.firmware import (
    FeedFile,
    FirmwareFeedError,
    RdhmError,
    Version,
    download,
    parse_feed,
    parse_rdhm,
    verify_file,
)


def _hash(data: bytes) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode("ascii")


def _feed_json(base_url: str, data_hash: str, tag: str = "beta") -> str:
    name = f"CRET_045E_02EA_v_5_23_6_0_h_{data_hash}.bin"
    return json.dumps(
        {
            "g": "pc_ga",
            "v": "1.0.0.23",
            "p": base_url,
            "d": [
                {
                    "__n": "cret",
                    "id": "045E_02EA",
                    "f": [{"__t": tag, "p": name}],
                    "req": [{"v": "3.1.1221.0"}],
                }
            ],
        }
    )


def test_version_parsing_and_ordering() -> None:
    assert str(Version.parse("5.23.6.0")) == "5.23.6.0"
    assert Version.parse("5.23.6.0") > Version.parse("5.11.3118.0")
    assert Version.from_le(bytes([5, 0, 23, 0, 6, 0, 0, 0])) == Version.parse("5.23.6.0")
    with pytest.raises(ValueError):
        Version.parse("5.23.6")


def test_parse_feed_finds_the_one_s_entry() -> None:
    feed = parse_feed(_feed_json("https://example.invalid/", "abc="))
    device = feed.device(0x045E, 0x02EA)
    assert device is not None
    assert device.codename == "cret"
    assert device.required == (Version.parse("3.1.1221.0"),)
    assert device.files[0].version == Version.parse("5.23.6.0")
    assert device.files[0].tag == "beta"
    assert device.files[0].expected_hash == "abc="


def test_parse_feed_rejects_invalid_documents() -> None:
    with pytest.raises(FirmwareFeedError):
        parse_feed("{not json")
    with pytest.raises(FirmwareFeedError):
        parse_feed('{"g":"x","d":[]}')
    with pytest.raises(FirmwareFeedError):
        parse_feed('{"p":"https://example.invalid/","d":{}}')


def test_feed_file_rejects_path_traversal() -> None:
    with pytest.raises(FirmwareFeedError):
        FeedFile.from_json({"p": "../evil_v_5_0_0_0_h_abc=.bin"})


def test_verify_file_uses_base64url_sha256() -> None:
    data = b"firmware"
    assert verify_file(data, _hash(data))
    assert not verify_file(data, _hash(b"other"))


def build_rdhm(
    components: list[tuple[int, int, int, tuple[int, int, int, int], bytes]],
    *,
    version: tuple[int, int, int, int] = (5, 23, 6, 0),
    vendor_id: int = 0x045E,
    product_id: int = 0x02EA,
) -> bytes:
    table_end = 0x40 + 0x40 * len(components)
    header = bytearray(table_end)
    header[0:4] = b"rdhm"
    struct.pack_into("<I", header, 4, 1)
    struct.pack_into("<H", header, 8, vendor_id)
    struct.pack_into("<H", header, 10, product_id)
    struct.pack_into("<HHHH", header, 0x0C, *version)
    struct.pack_into("<I", header, 0x1C, len(components))
    payload = bytearray()
    for index, (identifier, flags, address, component_version, data) in enumerate(components):
        entry = 0x40 + index * 0x40
        offset = table_end + len(payload)
        struct.pack_into(
            "<IIIIII", header, entry, identifier, flags, offset, len(data), address, 0
        )
        struct.pack_into("<HHHH", header, entry + 0x18, *component_version)
        payload += data
    return bytes(header + payload)


def test_parse_rdhm_reads_the_component_table() -> None:
    package = parse_rdhm(
        build_rdhm(
            [
                (1, 1, 0x10000000, (5, 9, 2709, 0), b"boot"),
                (3, 0, 0x10027000, (5, 23, 6, 0), b"app"),
            ]
        )
    )

    assert package.vendor_id == 0x045E
    assert package.product_id == 0x02EA
    assert str(package.version) == "5.23.6.0"
    assert [component.identifier for component in package.components] == [1, 3]
    assert package.components[0].is_critical is True
    assert package.components[1].is_critical is False
    assert package.components[1].data == b"app"


def test_parse_rdhm_rejects_malformed_packages() -> None:
    with pytest.raises(RdhmError):
        parse_rdhm(b"nope")
    with pytest.raises(RdhmError):
        parse_rdhm(build_rdhm([]))
    package = bytearray(build_rdhm([(1, 0, 0x1000, (1, 0, 0, 0), b"x")]))
    package[0x40 + 8 : 0x40 + 12] = struct.pack("<I", 0xFFFF)
    with pytest.raises(RdhmError):
        parse_rdhm(bytes(package))


def test_download_verifies_and_caches(tmp_path: Path) -> None:
    payload = build_rdhm([(1, 0, 0x1000, (5, 23, 6, 0), b"data")])
    source = tmp_path / "source"
    source.mkdir()
    file = FeedFile.from_json(
        {"__t": "beta", "p": f"CRET_045E_02EA_v_5_23_6_0_h_{_hash(payload)}.bin"}
    )
    (source / file.name).write_bytes(payload)
    feed = parse_feed(_feed_json(source.as_uri() + "/", file.expected_hash))

    destination = tmp_path / "cache"
    path = download(feed, file, destination)
    assert path.read_bytes() == payload
    assert download(feed, file, destination) == path


def test_download_rejects_a_corrupt_file(tmp_path: Path) -> None:
    payload = b"real package"
    wrong_hash = _hash(b"different package")
    source = tmp_path / "source"
    source.mkdir()
    file = FeedFile.from_json(
        {"__t": "beta", "p": f"CRET_045E_02EA_v_5_23_6_0_h_{wrong_hash}.bin"}
    )
    (source / file.name).write_bytes(payload)
    feed = parse_feed(_feed_json(source.as_uri() + "/", wrong_hash))

    with pytest.raises(FirmwareFeedError):
        download(feed, file, tmp_path / "cache")
