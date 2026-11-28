"""Toggle the Scroll Lock LED on one Agent Input Keyboard. Standard Python 3."""

import ctypes as c
from ctypes import wintypes as w
import time
import uuid


def switch_to_bootloader():
    cfg = c.WinDLL("cfgmgr32")
    kernel = c.WinDLL("kernel32", use_last_error=True)
    open_device = kernel.CreateFileW
    open_device.restype = w.HANDLE
    open_device.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID,
                            w.DWORD, w.DWORD, w.HANDLE]
    keyboard_guid = uuid.UUID("884b96c3-56ef-11d1-bc8c-00a0c91405dd")
    guid = c.create_string_buffer(keyboard_guid.bytes_le)
    size = w.ULONG()
    if cfg.CM_Get_Device_Interface_List_SizeW(c.byref(size), guid, None, 0):
        raise RuntimeError("Cannot enumerate keyboards")
    devices = c.create_unicode_buffer(size.value)
    if cfg.CM_Get_Device_Interface_ListW(guid, None, devices, size, 0):
        raise RuntimeError("Keyboard list changed; run the command again")

    # The XIAO identifier is shared by other firmware. Check the product
    # string on the matching HID interface before touching any LEDs.
    hid = c.WinDLL("hid")
    hid_guid = c.create_string_buffer(uuid.UUID("4d1e55b2-f16f-11cf-88cb-001111000030").bytes_le)
    if cfg.CM_Get_Device_Interface_List_SizeW(c.byref(size), hid_guid, None, 0):
        raise RuntimeError("Cannot enumerate HID interfaces")
    hid_list = c.create_unicode_buffer(size.value)
    if cfg.CM_Get_Device_Interface_ListW(hid_guid, None, hid_list, size, 0):
        raise RuntimeError("HID list changed; run the command again")
    matched = set()
    for path in hid_list[:].split("\0"):
        if "vid_2886&pid_0056" not in path.lower():
            continue
        handle = open_device(path, 0, 3, None, 3, 0, None)
        if handle == w.HANDLE(-1).value:
            continue
        try:
            name = c.create_unicode_buffer(128)
            if hid.HidD_GetProductString(w.HANDLE(handle), name, c.sizeof(name)):
                if name.value == "Agent Input Keyboard":
                    matched.add(path.lower().rsplit("#{", 1)[0])
        finally:
            kernel.CloseHandle(w.HANDLE(handle))
    paths = [path for path in devices[:].split("\0")
             if path.lower().rsplit("#{", 1)[0] in matched]
    if len(paths) != 1:
        raise RuntimeError("Connect exactly one Agent Input Keyboard in keyboard mode")
    handle = open_device(paths[0], 0, 3, None, 3, 0, None)
    if handle == w.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        indicators = (w.WORD * 2)()  # KEYBOARD_INDICATOR_PARAMETERS
        count = w.DWORD()
        if not kernel.DeviceIoControl(w.HANDLE(handle), 0x0B0040, None, 0,
                                      c.byref(indicators), 4, c.byref(count), None):
            raise c.WinError(c.get_last_error())
        initial = indicators[1]
        for flags in (initial, initial ^ 1):  # KEYBOARD_SCROLL_LOCK_ON
            indicators[1] = flags
            if not kernel.DeviceIoControl(w.HANDLE(handle), 0x0B0008,
                                          c.byref(indicators), 4, None, 0,
                                          c.byref(count), None):
                raise c.WinError(c.get_last_error())
            time.sleep(0.1)
    finally:
        kernel.CloseHandle(w.HANDLE(handle))


if __name__ == "__main__":
    switch_to_bootloader()
    print("Scroll Lock sent. The USB serial port should appear in a few seconds.")
