"""Xbox Gaming Input Protocol (GIP) framing and calibration messages.

The frame layout and calibration command are taken from the open-source
xboxctl project (0BSD) and its protocol documentation, which were verified
against Series X|S firmware 5.23.6.0. This module implements only unfragmented
packets, which is enough for calibration reads (two payload bytes and a reply
smaller than 60 bytes).

Hardware note: xboxctl reports that controllers below firmware 5.19.3221.0 do
not answer calibration reads. The target Xbox One S on 5.11.3118.0 is expected
to reject or ignore these requests; the probe treats both outcomes as data.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntFlag

CMD_ACK = 0x01
CMD_DEVICE_ARRIVAL = 0x02
CMD_STATUS = 0x03
CMD_DESCRIPTOR = 0x04
CMD_SET_DEVICE_STATE = 0x05
CMD_RUMBLE = 0x09
CMD_FIRMWARE = 0x0C
CMD_CALIBRATION = 0x1E
CMD_INPUT = 0x20

FLAG_ACK_REQUEST = 0x10
FLAG_SYSTEM = 0x20
FLAG_INITIAL_FRAGMENT = 0x40
FLAG_FRAGMENT = 0x80

PACKET_MAX = 64
SINGLE_PACKET_MAX_PAYLOAD = PACKET_MAX - 4

CALIBRATION_READ = 0x0F
CALIBRATION_START = 0x10


class GipProtocolError(ValueError):
    """Raised when a GIP packet cannot be encoded or decoded."""


class ControlMask(IntFlag):
    LEFT_STICK = 0x01
    RIGHT_STICK = 0x02
    LEFT_TRIGGER = 0x04
    RIGHT_TRIGGER = 0x08
    BOTH_STICKS = LEFT_STICK | RIGHT_STICK
    BOTH_TRIGGERS = LEFT_TRIGGER | RIGHT_TRIGGER
    ALL = BOTH_STICKS | BOTH_TRIGGERS


@dataclass(frozen=True, slots=True)
class GipPacket:
    command: int
    flags: int
    sequence: int
    payload: bytes

    def __post_init__(self) -> None:
        for name in ("command", "flags", "sequence"):
            value = getattr(self, name)
            if not 0 <= value <= 0xFF:
                raise GipProtocolError(f"{name} must fit in one byte, got {value}")
        if not isinstance(self.payload, bytes):
            raise GipProtocolError("payload must be bytes")

    @property
    def requests_ack(self) -> bool:
        return bool(self.flags & FLAG_ACK_REQUEST) and self.command != CMD_ACK

    @property
    def is_fragment(self) -> bool:
        return bool(self.flags & FLAG_FRAGMENT)


class SequenceCounter:
    """Monotonic GIP sequence numbers; zero is never used."""

    def __init__(self, start: int = 1) -> None:
        if not 0 <= start <= 0xFF:
            raise ValueError(f"sequence start must fit in one byte, got {start}")
        self._next = start or 1

    def take(self) -> int:
        value = self._next
        self._next = 1 if value >= 0xFF else value + 1
        return value


def encode_varint(value: int) -> bytes:
    if value < 0:
        raise GipProtocolError(f"varint must be non-negative, got {value}")
    encoded = bytearray()
    while True:
        chunk = value & 0x7F
        value >>= 7
        if value:
            encoded.append(chunk | 0x80)
        else:
            encoded.append(chunk)
            return bytes(encoded)


def decode_varint(data: bytes, offset: int = 0) -> tuple[int, int]:
    value = 0
    for shift in range(0, 28, 7):
        if offset >= len(data):
            raise GipProtocolError("truncated varint")
        byte = data[offset]
        offset += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, offset
    raise GipProtocolError("varint is too long")


def encode_packet(packet: GipPacket) -> bytes:
    if packet.flags & FLAG_FRAGMENT:
        raise GipProtocolError("fragmented GIP packets are not implemented")
    if len(packet.payload) > SINGLE_PACKET_MAX_PAYLOAD:
        raise GipProtocolError(
            f"payload of {len(packet.payload)} bytes needs fragmentation "
            f"(max {SINGLE_PACKET_MAX_PAYLOAD})"
        )
    header = bytes([packet.command, packet.flags, packet.sequence])
    return header + encode_varint(len(packet.payload)) + packet.payload


def decode_packet(data: bytes) -> GipPacket:
    if len(data) < 4:
        raise GipProtocolError(f"GIP packet needs at least 4 bytes, got {len(data)}")
    command, flags, sequence = data[0], data[1], data[2]
    length, offset = decode_varint(data, 3)
    end = offset + length
    if end > len(data):
        raise GipProtocolError(
            f"payload claims {length} bytes but only {len(data) - offset} are available"
        )
    return GipPacket(
        command=command,
        flags=flags,
        sequence=sequence,
        payload=bytes(data[offset:end]),
    )


def build_calibration_read(sequence: int, mask: ControlMask = ControlMask.ALL) -> GipPacket:
    return GipPacket(
        command=CMD_CALIBRATION,
        flags=FLAG_ACK_REQUEST,
        sequence=sequence,
        payload=bytes([CALIBRATION_READ, int(mask)]),
    )


def build_ack(
    acked: GipPacket,
    *,
    sequence_received: int | None = None,
    remaining: int = 0,
) -> GipPacket:
    """Build the host acknowledgement for one received packet."""
    received = acked.sequence if sequence_received is None else sequence_received
    payload = bytearray(9)
    payload[1] = acked.command
    payload[2] = FLAG_SYSTEM
    payload[3:5] = received.to_bytes(2, "little")
    payload[7:9] = remaining.to_bytes(2, "little")
    return GipPacket(
        command=CMD_ACK,
        flags=FLAG_SYSTEM,
        sequence=acked.sequence,
        payload=bytes(payload),
    )


@dataclass(frozen=True, slots=True)
class StickCalibration:
    horizontal_min: int
    horizontal_max: int
    vertical_min: int
    vertical_max: int

    @property
    def center_x(self) -> float:
        return (self.horizontal_min + self.horizontal_max) / 2.0

    @property
    def center_y(self) -> float:
        return (self.vertical_min + self.vertical_max) / 2.0

    @property
    def is_configured(self) -> bool:
        return any(
            value
            for value in (
                self.horizontal_min,
                self.horizontal_max,
                self.vertical_min,
                self.vertical_max,
            )
        )


@dataclass(frozen=True, slots=True)
class TriggerCalibration:
    minimum: int
    maximum: int

    @property
    def is_configured(self) -> bool:
        return self.minimum != 0 or self.maximum != 0


@dataclass(frozen=True, slots=True)
class CalibrationRead:
    status: int
    sticks: dict[str, StickCalibration]
    triggers: dict[str, TriggerCalibration]


@dataclass(frozen=True, slots=True)
class CalibrationRejected:
    subcommand: int
    code: int


CalibrationReply = CalibrationRead | CalibrationRejected


def parse_calibration_reply(payload: bytes) -> CalibrationReply | None:
    """Parse the payload of a ``0x1e`` calibration reply, or return None."""
    if len(payload) < 2:
        return None
    subcommand = payload[0]
    if subcommand == CALIBRATION_READ:
        if len(payload) == 2:
            if payload[1] == 0:
                return None
            return CalibrationRejected(subcommand=subcommand, code=payload[1])
        status = payload[2]
        rest = memoryview(payload)[3:]
        sticks: dict[str, StickCalibration] = {}
        triggers: dict[str, TriggerCalibration] = {}
        while rest:
            mask = rest[0]
            if mask in (ControlMask.LEFT_STICK, ControlMask.RIGHT_STICK):
                if len(rest) < 9:
                    return None
                _, h_min, h_max, v_min, v_max = struct.unpack_from("<BHHHH", rest)
                name = "left" if mask == ControlMask.LEFT_STICK else "right"
                sticks[name] = StickCalibration(h_min, h_max, v_min, v_max)
                rest = rest[9:]
            elif mask in (ControlMask.LEFT_TRIGGER, ControlMask.RIGHT_TRIGGER):
                if len(rest) < 6:
                    return None
                _, _flag, minimum, maximum = struct.unpack_from("<BBHH", rest)
                name = "left" if mask == ControlMask.LEFT_TRIGGER else "right"
                triggers[name] = TriggerCalibration(minimum, maximum)
                rest = rest[6:]
            else:
                return None
        return CalibrationRead(status=status, sticks=sticks, triggers=triggers)
    if subcommand == CALIBRATION_START:
        return None
    return None
