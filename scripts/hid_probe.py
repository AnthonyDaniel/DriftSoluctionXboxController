"""Diagnostic: open a HID device by path, optionally while HidHide hides it."""
import sys
import time

from pywinusb import hid

path = sys.argv[1]
try:
    device = hid.HidDevice(path)
    device.open()
    print("OPEN_OK", flush=True)
    reports = device.find_input_reports()
    print("REPORTS", len(reports), flush=True)
    if reports:
        report = reports[0]
        print("USAGES", [hex(u) for u in report.get_usages()], flush=True)

        def handler(data: bytes) -> None:
            try:
                report.set_raw_data(data)
                print("RAW", bytes(data).hex(" "), flush=True)
                print("VALUES", list(report.values()), flush=True)
            except Exception as exc:
                print("HANDLER_ERR", repr(exc), flush=True)

        device.set_raw_data_handler(handler)
    time.sleep(5)
    device.close()
    print("CLOSED", flush=True)
except Exception as exc:
    print("OPEN_FAIL", repr(exc), flush=True)
    raise SystemExit(2) from None
