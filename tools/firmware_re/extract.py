"""Download and extract the official CRET and MERL firmware components.

Read-only: this script never talks to a controller. It verifies the SHA-256 in
each file name before parsing the rdhm container.
"""

from __future__ import annotations

import sys
from pathlib import Path

from controller_fix.firmware import download, fetch_feed, parse_rdhm

MODELS = {
    "cret": (0x045E, 0x02EA),
    "merl": (0x045E, 0x0B12),
}
OUTPUT = Path("build/firmware-analysis")
CACHE = Path("build/firmware-cache")


def main() -> int:
    feed = fetch_feed()
    for label, (vendor_id, product_id) in MODELS.items():
        device = feed.device(vendor_id, product_id)
        if device is None or not device.files:
            print(f"{label}: no feed entry", file=sys.stderr)
            continue
        file = device.files[0]
        path = download(feed, file, CACHE)
        package = parse_rdhm(path.read_bytes())
        destination = OUTPUT / f"{label}-{package.version}"
        destination.mkdir(parents=True, exist_ok=True)
        print(f"{label}: {file.version} [{file.tag}] -> {path}")
        for component in package.components:
            output = destination / f"component-{component.identifier}.bin"
            output.write_bytes(component.data)
            print(
                f"  component {component.identifier}: {component.version} "
                f"{len(component.data)} bytes at {component.target_address:#010x}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
