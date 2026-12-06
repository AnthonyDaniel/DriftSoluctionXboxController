"""Parser for the ``rdhm`` firmware container used by Xbox Accessories.

Layout matches xboxctl's ``src/gip/rdhm.rs`` (0BSD): a 0x40-byte header, a
0x40-byte entry per component, then the component data. This module only reads
metadata and payload lengths; it never sends anything to a controller.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from controller_fix.firmware.feed import Version

HEADER_SIZE = 0x40
ENTRY_SIZE = 0x40
MAX_COMPONENTS = 10
FLAG_CRITICAL = 1


class RdhmError(ValueError):
    """Raised when an rdhm package is malformed or inconsistent."""


@dataclass(frozen=True, slots=True)
class Component:
    identifier: int
    flags: int
    target_address: int
    version: Version
    data: bytes

    @property
    def is_critical(self) -> bool:
        return bool(self.flags & FLAG_CRITICAL)


@dataclass(frozen=True, slots=True)
class Package:
    vendor_id: int
    product_id: int
    version: Version
    components: tuple[Component, ...]


def parse_rdhm(data: bytes) -> Package:
    if len(data) < HEADER_SIZE or data[:4] != b"rdhm":
        raise RdhmError("not an rdhm firmware package")
    header_version = struct.unpack_from("<I", data, 4)[0]
    if header_version != 1:
        raise RdhmError(f"unsupported rdhm header version {header_version}")
    count = struct.unpack_from("<I", data, 0x1C)[0]
    if count == 0 or count > MAX_COMPONENTS:
        raise RdhmError(f"invalid component count {count}")
    table_end = HEADER_SIZE + count * ENTRY_SIZE
    if len(data) < table_end:
        raise RdhmError("truncated component table")

    components: list[Component] = []
    expected_length = table_end
    for index in range(count):
        entry = HEADER_SIZE + index * ENTRY_SIZE
        identifier, flags, offset, size, address, _unused = struct.unpack_from(
            "<IIIIII", data, entry
        )
        end = offset + size
        if offset < table_end or end > len(data):
            raise RdhmError(f"component {index} lies outside the file")
        version = Version.from_le(data[entry + 0x18 : entry + 0x20])
        components.append(
            Component(
                identifier=identifier,
                flags=flags,
                target_address=address,
                version=version,
                data=data[offset:end],
            )
        )
        expected_length += size

    if expected_length != len(data):
        raise RdhmError(
            f"file is {len(data):#x} bytes; header and components describe "
            f"{expected_length:#x}"
        )
    return Package(
        vendor_id=struct.unpack_from("<H", data, 8)[0],
        product_id=struct.unpack_from("<H", data, 10)[0],
        version=Version.from_le(data[0x0C:0x14]),
        components=tuple(components),
    )
