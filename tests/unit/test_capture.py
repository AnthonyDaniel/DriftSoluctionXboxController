from __future__ import annotations

import struct
from pathlib import Path

import pytest

from controller_fix.diagnostics.capture import (
    USBPcapError,
    extract_gip_packets,
    read_usbpcap,
)
from controller_fix.protocols.gip import GipPacket, encode_packet


def build_pcap(payloads: list[bytes], *, link_type: int = 249, magic: int = 0xA1B2C3D4) -> bytes:
    data = bytearray(struct.pack("<IHHiIII", magic, 2, 4, 0, 0, 65535, link_type))
    for payload in payloads:
        pseudo = (
            struct.pack("<HQIHBHHBBI", 27, 1, 0, 0, 0, 2, 93, 0x82, 1, len(payload)) + payload
        )
        data += struct.pack("<IIII", 1, 500000, len(pseudo), len(pseudo))
        data += pseudo
    return bytes(data)


def test_reads_a_usbpcap_transfer(tmp_path: Path) -> None:
    payload = encode_packet(GipPacket(0x1E, 0x10, 3, b"\x0f\x00\x00"))
    path = tmp_path / "capture.pcap"
    path.write_bytes(build_pcap([payload]))

    transfers = read_usbpcap(path)

    assert len(transfers) == 1
    transfer = transfers[0]
    assert transfer.endpoint == 0x82
    assert transfer.direction == "in"
    assert transfer.transfer_name == "interrupt"
    assert transfer.data == payload
    assert transfer.timestamp == pytest.approx(1.5)


def test_extracts_gip_packets_from_transfers(tmp_path: Path) -> None:
    packet = GipPacket(0x1E, 0x10, 4, b"\x0f\x00\x00")
    path = tmp_path / "capture.pcap"
    path.write_bytes(build_pcap([encode_packet(packet), b"\xff\xff"]))

    packets = extract_gip_packets(read_usbpcap(path))

    assert packets == [packet]


def test_rejects_pcapng(tmp_path: Path) -> None:
    path = tmp_path / "capture.pcapng"
    path.write_bytes(b"\x0a\x0d\x0d\x0a" + b"\x00" * 32)
    with pytest.raises(USBPcapError):
        read_usbpcap(path)


def test_rejects_other_link_types(tmp_path: Path) -> None:
    path = tmp_path / "ethernet.pcap"
    path.write_bytes(build_pcap([], link_type=1))
    with pytest.raises(USBPcapError):
        read_usbpcap(path)


def test_rejects_truncated_records(tmp_path: Path) -> None:
    raw = build_pcap([b"\x1e\x10\x01\x00"])
    path = tmp_path / "truncated.pcap"
    path.write_bytes(raw[:-3])
    with pytest.raises(USBPcapError):
        read_usbpcap(path)
