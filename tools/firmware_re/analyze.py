"""Static summary of the extracted CRET and MERL application images.

Produces build/firmware-analysis/report.json with:
- component hashes and vector-table fields
- sdhi trailer layout and SHA-256 verification
- calibration-related strings present in each build
- byte differences between the same component id
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

BASE = Path("build/firmware-analysis")
CALIBRATION_KEYS = (
    b"Calibrating left thumb",
    b"Calibrating right thumb",
    b"Failed to init calibration",
    b"Thumb:%s Event:%s",
    b"Trigger:%s, Event:%s",
)
SIGNATURE_KEYS = (
    b"TritonAuthIndiumHspRsaPkcs1Verify failed",
    b"TritonAuthIndiumHspRsaPkcs1Sha256HashAndVerify failed",
)


def component_dirs() -> dict[str, Path]:
    return {path.name.split("-")[0]: path for path in BASE.iterdir() if path.is_dir()}


def analyze_image(path: Path) -> dict[str, object]:
    data = path.read_bytes()
    tail = data[-0x180:]
    has_trailer = tail[:4] == b"sdhi"
    digest = hashlib.sha256(data[:-0x180]).digest()
    result: dict[str, object] = {
        "file": path.name,
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "initial_sp": f"{int.from_bytes(data[0:4], 'little'):#010x}",
        "reset_vector": f"{int.from_bytes(data[4:8], 'little'):#010x}",
        "has_sdhi_trailer": has_trailer,
        "calibration_strings": [
            key.decode() for key in CALIBRATION_KEYS if key in data
        ],
        "signature_strings": [key.decode() for key in SIGNATURE_KEYS if key in data],
    }
    if has_trailer:
        result.update(
            {
                "sdhi_format": struct.unpack_from("<I", tail, 4)[0],
                "sdhi_version_parts": list(struct.unpack_from("<HH", tail, 8)),
                "sdhi_version_tail": struct.unpack_from("<I", tail, 12)[0],
                "sdhi_marker": struct.unpack_from("<I", tail, 16)[0],
                "target": f"{struct.unpack_from('<I', tail, 24)[0]:#010x}",
                "declared_size": f"{struct.unpack_from('<I', tail, 28)[0]:#010x}",
                "body_hash": digest.hex(),
                "embedded_hash": tail[0x60:0x80].hex(),
                "hash_matches": digest == tail[0x60:0x80],
                "signature_bytes": len(tail[0x80:0x180]),
            }
        )
    return result


def main() -> int:
    directories = component_dirs()
    report: dict[str, object] = {"models": {}}
    for model, directory in sorted(directories.items()):
        images = {}
        for path in sorted(directory.glob("component-*.bin")):
            images[path.stem] = analyze_image(path)
        report["models"][model] = images  # type: ignore[index]

    cret = directories.get("cret")
    merl = directories.get("merl")
    if cret is not None and merl is not None:
        differences = {}
        for name in ("component-2.bin", "component-3.bin", "component-4.bin"):
            a = (cret / name).read_bytes()
            b = (merl / name).read_bytes()
            differences[name] = {
                "same_length": len(a) == len(b),
                "different_bytes": (
                    sum(x != y for x, y in zip(a, b, strict=True))
                    if len(a) == len(b)
                    else None
                ),
            }
        report["cret_vs_merl"] = differences  # type: ignore[index]

    output = BASE / "report.json"
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {output}")
    for model, images in report["models"].items():  # type: ignore[union-attr]
        print(model)
        for name, image in images.items():
            print(
                f"  {name}: reset={image['reset_vector']} "
                f"trailer={image['has_sdhi_trailer']} "
                f"hash_ok={image.get('hash_matches', 'n/a')} "
                f"calibration_strings={len(image['calibration_strings'])}"
            )
    if "cret_vs_merl" in report:
        print("differences:")
        for name, diff in report["cret_vs_merl"].items():  # type: ignore[union-attr]
            print(f"  {name}: {diff['different_bytes']} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
