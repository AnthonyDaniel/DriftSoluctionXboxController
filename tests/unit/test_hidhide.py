from __future__ import annotations

from controller_fix.services.hidhide import GamingDevice


def test_transport_detection() -> None:
    usb = GamingDevice(
        instance_path="HID\\VID_045E&PID_02FF&IG_00\\usb",
        base_container="USB\\VID_045E&PID_02EA\\serial",
        symbolic_link="",
        description="",
    )
    bluetooth = GamingDevice(
        instance_path="HID\\VID_045E&PID_0B20\\bt",
        base_container="BTHLE\\DEV_EC83504698B5\\serial",
        symbolic_link="",
        description="",
    )
    virtual = GamingDevice(
        instance_path="HID\\VID_045E&PID_028E&IG_00\\virtual",
        base_container="USB\\VID_045E&PID_028E\\virtual",
        symbolic_link="",
        description="",
    )
    assert usb.is_usb is True
    assert usb.is_physical_usb is True
    assert usb.is_physical_controller is True
    assert usb.is_bluetooth is False
    assert bluetooth.is_usb is False
    assert bluetooth.is_bluetooth is True
    assert bluetooth.is_physical_usb is False
    assert bluetooth.is_physical_controller is True
    assert virtual.is_virtual_xbox360 is True
    assert virtual.is_physical_usb is False
    assert virtual.is_physical_controller is False
