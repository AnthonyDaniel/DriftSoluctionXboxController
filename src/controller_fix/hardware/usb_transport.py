"""PyUSB transport for Xbox GIP devices.

On Windows, libusb can only claim an interface that is bound to WinUSB (or
libusbK). An Xbox controller bound to the Microsoft ``dc1-controller`` driver
is enumerable but not claimable; the error messages here say so instead of
pretending otherwise. This layer is read-only by convention: the only caller
in the project sends calibration *read* requests.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import Any

import usb.core
import usb.util

from controller_fix.protocols.gip import PACKET_MAX

XBOX_VENDOR_ID = 0x045E
XBOX_ONE_S_PRODUCT_ID = 0x02EA
XBOX_SERIES_PRODUCT_ID = 0x0B12
XBOX_BLUETOOTH_PRODUCT_ID = 0x0B20
KNOWN_XBOX_PRODUCT_IDS = frozenset(
    {XBOX_ONE_S_PRODUCT_ID, XBOX_SERIES_PRODUCT_ID, XBOX_BLUETOOTH_PRODUCT_ID}
)

_ENDPOINT_TYPES = {
    usb.util.ENDPOINT_TYPE_CTRL: "control",
    usb.util.ENDPOINT_TYPE_ISO: "isochronous",
    usb.util.ENDPOINT_TYPE_BULK: "bulk",
    usb.util.ENDPOINT_TYPE_INTR: "interrupt",
}

_WINDOWS_DRIVER_HELP = (
    "The controller's GIP interface is not bound to WinUSB, so libusb cannot "
    "claim it. On Windows use Zadig to bind the vendor interface of "
    "VID_045E&PID_02EA to WinUSB. This is only needed for hardware research; "
    "the software correction path uses XInput and needs no driver change."
)


class UsbUnavailableError(RuntimeError):
    """Raised when no libusb backend is available."""


class UsbTransportError(RuntimeError):
    """Raised when a USB device cannot be configured or used."""


@dataclass(frozen=True, slots=True)
class UsbEndpointInfo:
    address: int
    direction: str
    transfer_type: str
    max_packet_size: int


@dataclass(frozen=True, slots=True)
class UsbDeviceInfo:
    vendor_id: int
    product_id: int
    bus: int
    address: int
    bcd_device: int
    serial_number: str | None
    manufacturer: str | None
    product: str | None
    endpoints: tuple[UsbEndpointInfo, ...]


def _load_backend() -> Any:
    try:
        import libusb_package

        backend = libusb_package.get_libusb1_backend()
        if backend is not None:
            return backend
    except (ImportError, OSError):
        pass
    try:
        import usb.backend.libusb1 as libusb1

        backend = libusb1.get_backend()
    except (ImportError, OSError):
        backend = None
    if backend is None:
        raise UsbUnavailableError(
            "no libusb-1.0 backend found; install the hardware extra: "
            "pip install -e '.[hardware]'"
        )
    return backend


def find_xbox_devices(product_ids: frozenset[int] | None = None) -> list[Any]:
    """Return Xbox USB devices visible to libusb (enumerable, not necessarily claimable)."""
    backend = _load_backend()
    devices = usb.core.find(find_all=True, idVendor=XBOX_VENDOR_ID, backend=backend) or []
    wanted = product_ids if product_ids is not None else KNOWN_XBOX_PRODUCT_IDS
    return [device for device in devices if device.idProduct in wanted]


def _safe_descriptor(device: Any, attribute: str) -> str | None:
    # pyusb raises NotImplementedError or USBError for descriptors Windows
    # does not expose to libusb; partial device information is still useful.
    try:
        value = getattr(device, attribute)
    except Exception:
        return None
    return None if value is None else str(value)


def _endpoint_info(endpoint: Any) -> UsbEndpointInfo:
    direction = (
        "in"
        if usb.util.endpoint_direction(endpoint.bEndpointAddress) == usb.util.ENDPOINT_IN
        else "out"
    )
    transfer_type = _ENDPOINT_TYPES.get(
        usb.util.endpoint_type(endpoint.bmAttributes), "unknown"
    )
    return UsbEndpointInfo(
        address=endpoint.bEndpointAddress,
        direction=direction,
        transfer_type=transfer_type,
        max_packet_size=endpoint.wMaxPacketSize,
    )


def describe_device(device: Any) -> UsbDeviceInfo:
    endpoints: list[UsbEndpointInfo] = []
    try:
        for configuration in device:
            for interface in configuration:
                for endpoint in interface:
                    endpoints.append(_endpoint_info(endpoint))
    except Exception:
        # Configuration descriptors are unavailable while another driver owns
        # the device; identity fields below are usually still readable.
        pass
    return UsbDeviceInfo(
        vendor_id=int(device.idVendor),
        product_id=int(device.idProduct),
        bus=int(device.bus),
        address=int(device.address),
        bcd_device=int(getattr(device, "bcdDevice", 0)),
        serial_number=_safe_descriptor(device, "serial_number"),
        manufacturer=_safe_descriptor(device, "manufacturer"),
        product=_safe_descriptor(device, "product"),
        endpoints=tuple(endpoints),
    )


class GipUsbTransport:
    """Owns one claimed GIP interface and its interrupt endpoint pair."""

    def __init__(self, device: Any, *, timeout_ms: int = 100) -> None:
        self._device = device
        self._timeout_ms = timeout_ms
        self._interface_number = -1
        self._out: Any = None
        self._in: Any = None
        self._open()

    def _open(self) -> None:
        try:
            self._device.set_configuration()
        except (usb.core.USBError, NotImplementedError) as exc:
            raise UsbTransportError(
                f"cannot configure device: {exc}. {_WINDOWS_DRIVER_HELP}"
            ) from exc

        configuration = self._device.get_active_configuration()
        for interface in configuration:
            inbound: Any = None
            outbound: Any = None
            for endpoint in interface:
                if usb.util.endpoint_direction(endpoint.bEndpointAddress) == usb.util.ENDPOINT_IN:
                    inbound = endpoint
                else:
                    outbound = endpoint
            if inbound is not None and outbound is not None:
                self._interface_number = int(interface.bInterfaceNumber)
                self._in = inbound
                self._out = outbound
                break
        if self._interface_number < 0:
            raise UsbTransportError("no interface with both IN and OUT endpoints was found")

        try:
            usb.util.claim_interface(self._device, self._interface_number)
        except (usb.core.USBError, NotImplementedError) as exc:
            raise UsbTransportError(
                f"cannot claim interface: {exc}. {_WINDOWS_DRIVER_HELP}"
            ) from exc

    def send(self, data: bytes) -> None:
        try:
            written = self._out.write(data, timeout=self._timeout_ms)
        except (usb.core.USBError, NotImplementedError) as exc:
            raise UsbTransportError(f"USB write failed: {exc}") from exc
        if written != len(data):
            raise UsbTransportError(f"short USB write: {written} of {len(data)} bytes")

    def receive(self, size: int = PACKET_MAX) -> bytes | None:
        try:
            data = self._in.read(size, timeout=self._timeout_ms)
        except usb.core.USBError as exc:
            if getattr(exc, "errno", None) == 110 or "timeout" in str(exc).lower():
                return None
            raise UsbTransportError(f"USB read failed: {exc}") from exc
        except NotImplementedError as exc:
            raise UsbTransportError(f"USB read failed: {exc}") from exc
        return bytes(data)

    def close(self) -> None:
        if self._interface_number >= 0:
            with contextlib.suppress(usb.core.USBError):
                usb.util.release_interface(self._device, self._interface_number)
        with contextlib.suppress(Exception):
            usb.util.dispose_resources(self._device)

    def __enter__(self) -> GipUsbTransport:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
