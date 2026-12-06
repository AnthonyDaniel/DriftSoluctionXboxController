from __future__ import annotations

import pytest

from controller_fix.protocols.gip import (
    CMD_ACK,
    CMD_CALIBRATION,
    FLAG_ACK_REQUEST,
    FLAG_SYSTEM,
    CalibrationRead,
    CalibrationRejected,
    ControlMask,
    GipPacket,
    GipProtocolError,
    SequenceCounter,
    StickCalibration,
    TriggerCalibration,
    build_ack,
    build_calibration_read,
    decode_packet,
    decode_varint,
    encode_packet,
    encode_varint,
    parse_calibration_reply,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0, b"\x00"), (1, b"\x01"), (127, b"\x7f"), (128, b"\x80\x01"), (300, b"\xac\x02")],
)
def test_varint_encoding(value: int, expected: bytes) -> None:
    assert encode_varint(value) == expected
    assert decode_varint(expected) == (value, len(expected))


def test_calibration_read_encodes_exact_bytes() -> None:
    packet = build_calibration_read(1, ControlMask.ALL)
    assert encode_packet(packet) == b"\x1e\x10\x01\x02\x0f\x0f"


def test_decode_packet_round_trip() -> None:
    original = GipPacket(
        command=CMD_CALIBRATION,
        flags=FLAG_ACK_REQUEST,
        sequence=7,
        payload=b"\x0f\x00",
    )
    assert decode_packet(encode_packet(original)) == original


def test_decode_packet_rejects_truncated_payload() -> None:
    with pytest.raises(GipProtocolError):
        decode_packet(b"\x1e\x10\x01\x05\x0f")


def test_encode_packet_rejects_fragmentation() -> None:
    packet = GipPacket(command=1, flags=0x80, sequence=1, payload=b"")
    with pytest.raises(GipProtocolError):
        encode_packet(packet)


def test_encode_packet_rejects_oversized_payload() -> None:
    packet = GipPacket(command=1, flags=0, sequence=1, payload=b"\x00" * 61)
    with pytest.raises(GipProtocolError):
        encode_packet(packet)


def test_sequence_counter_wraps_without_zero() -> None:
    counter = SequenceCounter(start=254)
    assert counter.take() == 254
    assert counter.take() == 255
    assert counter.take() == 1


def test_ack_encodes_exact_bytes() -> None:
    acked = GipPacket(command=CMD_CALIBRATION, flags=FLAG_ACK_REQUEST, sequence=5, payload=b"")
    ack = build_ack(acked)

    assert ack.command == CMD_ACK
    assert ack.flags == FLAG_SYSTEM
    assert ack.sequence == 5
    assert ack.payload == b"\x00\x1e\x20\x05\x00\x00\x00\x00\x00"
    assert encode_packet(ack) == b"\x01\x20\x05\x09\x00\x1e\x20\x05\x00\x00\x00\x00\x00"


def test_parse_stick_calibration_block() -> None:
    # 0f 00 status=00, then left-stick block: mask 01, four little-endian u16.
    payload = bytes(
        [
            0x0F,
            0x00,
            0x00,
            0x01,
            0x40,
            0x06,  # horizontal min 1600
            0xFF,
            0x0F,  # horizontal max 4095
            0x08,
            0x07,  # vertical min 1800
            0xD0,
            0x07,  # vertical max 2000
        ]
    )
    parsed = parse_calibration_reply(payload)

    assert isinstance(parsed, CalibrationRead)
    assert parsed.status == 0
    assert parsed.sticks["left"] == StickCalibration(1600, 4095, 1800, 2000)
    assert parsed.sticks["left"].center_x == pytest.approx(2847.5)
    assert parsed.sticks["left"].center_y == pytest.approx(1900.0)
    assert parsed.sticks["left"].is_configured is True


def test_parse_trigger_calibration_block_matches_documented_example() -> None:
    payload = bytes([0x0F, 0x00, 0x00, 0x04, 0x02, 0x6D, 0x04, 0xDF, 0x09])
    parsed = parse_calibration_reply(payload)

    assert isinstance(parsed, CalibrationRead)
    assert parsed.triggers["left"] == TriggerCalibration(1133, 2527)


def test_parse_multiple_blocks() -> None:
    payload = bytes(
        [
            0x0F,
            0x00,
            0x00,
            0x01,
            0x00,
            0x00,
            0xFF,
            0x0F,
            0x00,
            0x00,
            0xFF,
            0x0F,
            0x02,
            0x00,
            0x00,
            0xFF,
            0x0F,
            0x00,
            0x00,
            0xFF,
            0x0F,
        ]
    )
    parsed = parse_calibration_reply(payload)

    assert isinstance(parsed, CalibrationRead)
    assert set(parsed.sticks) == {"left", "right"}


def test_parse_rejection() -> None:
    assert parse_calibration_reply(b"\x0f\x01") == CalibrationRejected(subcommand=0x0F, code=1)


def test_parse_unknown_block_returns_none() -> None:
    assert parse_calibration_reply(b"\x0f\x00\x00\x7f") is None


def test_zero_limits_mean_unconfigured() -> None:
    assert StickCalibration(0, 0, 0, 0).is_configured is False
    assert TriggerCalibration(0, 0).is_configured is False
