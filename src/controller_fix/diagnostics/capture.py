"""Minimal USBPcap (pcap) reader for offline GIP analysis.

Wireshark can export USBPcap traffic as a classic pcap file (link type 249).
This module extracts USB transfer payloads and attempts to decode them as GIP
packets. pcapng is not parsed; export as "USBPcap pcap" instead.

Layout references: pcap global header (24 bytes), per-packet header (16 bytes),
USBPcap pseudo-header (27 bytes, little-endian on Windows).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

from controller_fix.protocols.gip import GipPacket, GipProtocolError, decode_packet

PCAP_MAGIC_LE = b"\xd4\xc3\xb2\xa1"
PCAP_MAGIC_BE = b"\xa1\xb2\xc3\xd4"
PCAPNG_MAGIC = b"\x0a\x0d\x0d\x0a"
LINKTYPE_USBPCAP = 249
_USBPCAP_HEADER = struct.Struct("<HQIHBHHBBI")
_PCAP_PACKET = struct.Struct("IIII")

_TRANSFER_NAMES = {0: "isochronous", 1: "interrupt", 2: "control", 3: "bulk"}


class USBPcapError(ValueError):
    """Raised when a capture cannot be read as USBPcap pcap."""


@dataclass(frozen=True, slots=True)
class CapturedTransfer:
    timestamp: float
    bus: int
    device: int
    endpoint: int
    transfer: int
    data: bytes

    @property
    def direction(self) -> str:
        return "in" if self.endpoint & 0x80 else "out"

    @property
    def transfer_name(self) -> str:
        return _TRANSFER_NAMES.get(self.transfer, f"type{self.transfer}")


def read_usbpcap(path: Path) -> list[CapturedTransfer]:
    raw = path.read_bytes()
    if raw[:4] == PCAPNG_MAGIC:
        raise USBPcapError("pcapng is not supported; export the capture as USBPcap pcap")
    if len(raw) < 24:
        raise USBPcapError("file is too short to be a pcap capture")
    magic = raw[:4]
    if magic == PCAP_MAGIC_LE:
        endian = "<"
    elif magic == PCAP_MAGIC_BE:
        endian = ">"
    else:
        raise USBPcapError("not a pcap file")

    link_type = struct.unpack_from(f"{endian}I", raw, 20)[0]
    if link_type != LINKTYPE_USBPCAP:
        raise USBPcapError(
            f"unsupported link type {link_type}; expected USBPcap ({LINKTYPE_USBPCAP})"
        )

    transfers: list[CapturedTransfer] = []
    offset = 24
    packet_header = struct.Struct(f"{endian}IIII")
    while offset + 16 <= len(raw):
        ts_sec, ts_usec, included, _original = packet_header.unpack_from(raw, offset)
        offset += 16
        record = raw[offset : offset + included]
        offset += included
        if len(record) < included:
            raise USBPcapError("truncated pcap record")
        transfers.append(
            _parse_usbpcap_record(record, ts_sec + ts_usec / 1_000_000.0)
        )
    return transfers


def _parse_usbpcap_record(record: bytes, timestamp: float) -> CapturedTransfer:
    if len(record) < _USBPCAP_HEADER.size:
        raise USBPcapError("truncated USBPcap pseudo-header")
    (header_len, _irp, _status, _function, _info, bus, device, endpoint, transfer, data_len) = (
        _USBPCAP_HEADER.unpack_from(record, 0)
    )
    if header_len < _USBPCAP_HEADER.size or header_len > len(record):
        raise USBPcapError(f"invalid USBPcap header length {header_len}")
    payload = record[header_len : header_len + data_len]
    if len(payload) < data_len:
        raise USBPcapError("truncated USB transfer payload")
    return CapturedTransfer(
        timestamp=timestamp,
        bus=bus,
        device=device,
        endpoint=endpoint,
        transfer=transfer,
        data=payload,
    )


def extract_gip_packets(transfers: list[CapturedTransfer]) -> list[GipPacket]:
    packets: list[GipPacket] = []
    for transfer in transfers:
        if not transfer.data:
            continue
        try:
            packets.append(decode_packet(transfer.data))
        except GipProtocolError:
            continue
    return packets
