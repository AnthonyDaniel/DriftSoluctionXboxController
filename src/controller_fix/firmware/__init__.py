"""Read-only firmware feed inspection and package parsing.

This package never writes to a controller. It exists so the firmware decision
is based on Microsoft's published feed, a verified SHA-256, and the actual
rdhm component table, not on assumptions.
"""

from controller_fix.firmware.feed import (
    FEED_URL,
    Feed,
    FeedDevice,
    FeedFile,
    FirmwareFeedError,
    Version,
    download,
    fetch_feed,
    parse_feed,
    verify_file,
)
from controller_fix.firmware.rdhm import Component, Package, RdhmError, parse_rdhm

__all__ = [
    "FEED_URL",
    "Component",
    "Feed",
    "FeedDevice",
    "FeedFile",
    "FirmwareFeedError",
    "Package",
    "RdhmError",
    "Version",
    "download",
    "fetch_feed",
    "parse_feed",
    "parse_rdhm",
    "verify_file",
]
