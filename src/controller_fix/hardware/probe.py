"""Read-only calibration probe.

Sends a single documented calibration read (``1e 10 <seq> 02 0f <mask>``),
acknowledges the reply if the controller asks for it, and returns every packet
seen. No write command that changes controller state is implemented here.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from controller_fix.hardware.usb_transport import GipUsbTransport
from controller_fix.protocols.gip import (
    CMD_ACK,
    CMD_CALIBRATION,
    CalibrationReply,
    ControlMask,
    GipPacket,
    GipProtocolError,
    SequenceCounter,
    build_ack,
    build_calibration_read,
    decode_packet,
    encode_packet,
    parse_calibration_reply,
)


@dataclass(frozen=True, slots=True)
class CalibrationProbeResult:
    calibration: CalibrationReply | None
    packets: tuple[GipPacket, ...]
    timed_out: bool


def read_calibration(
    transport: GipUsbTransport,
    *,
    mask: ControlMask = ControlMask.ALL,
    timeout_seconds: float = 1.0,
) -> CalibrationProbeResult:
    sequence = SequenceCounter()
    transport.send(encode_packet(build_calibration_read(sequence.take(), mask)))

    packets: list[GipPacket] = []
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        data = transport.receive()
        if data is None:
            continue
        try:
            packet = decode_packet(data)
        except GipProtocolError:
            continue
        packets.append(packet)
        if packet.command == CMD_CALIBRATION:
            parsed = parse_calibration_reply(packet.payload)
            if parsed is not None:
                if packet.requests_ack:
                    transport.send(encode_packet(build_ack(packet)))
                return CalibrationProbeResult(parsed, tuple(packets), False)
        if packet.requests_ack and packet.command != CMD_ACK:
            transport.send(encode_packet(build_ack(packet)))
    return CalibrationProbeResult(None, tuple(packets), True)
