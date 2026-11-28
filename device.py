"""USB control for Agent Input Keyboard (Windows and macOS)."""
import argparse
import ctypes as c
import sys
import time
import uuid
from contextlib import contextmanager

VID, PID = 0x2886, 0x0056
REPORT_ID = 6
COMMANDS = {"signal": 1, "debug": 2, "keyboard": 3, "bootloader": 4, "led-test": 5, "question": 6, "confirm": 7}


@contextmanager
def windows_interface():
    from ctypes import wintypes as w

    cfg = c.WinDLL("cfgmgr32")
    kernel = c.WinDLL("kernel32", use_last_error=True)
    hid = c.WinDLL("hid", use_last_error=True)
    kernel.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID,
                                   w.DWORD, w.DWORD, w.HANDLE]
    kernel.CreateFileW.restype = w.HANDLE
    guid = c.create_string_buffer(uuid.UUID("4d1e55b2-f16f-11cf-88cb-001111000030").bytes_le)
    size = w.ULONG()
    if cfg.CM_Get_Device_Interface_List_SizeW(c.byref(size), guid, None, 0):
        raise OSError("Cannot enumerate HID devices")
    paths = c.create_unicode_buffer(size.value)
    if cfg.CM_Get_Device_Interface_ListW(guid, None, paths, size, 0):
        raise OSError("USB device list changed, retry")
    matches = []
    try:
        for path in paths[:].split("\0"):
            if "vid_2886&pid_0056" not in path.lower():
                continue
            h = kernel.CreateFileW(path, 0xc0000000, 3, None, 3, 0, None)
            if h == w.HANDLE(-1).value:
                continue
            h = w.HANDLE(h)
            probe = c.create_string_buffer(bytes([REPORT_ID]) + bytes(8), 9)
            if hid.HidD_GetFeature(h, probe, 9) and probe.raw[1:5] == b"AGT1":
                matches.append((h, probe.raw[5]))
            else:
                kernel.CloseHandle(h)
        if len(matches) != 1:
            raise RuntimeError(f"Expected one Agent Input control interface, found {len(matches)}")
        handle, mode = matches[0]

        def send(report):
            if not hid.HidD_SetFeature(handle, report, len(report)):
                raise c.WinError(c.get_last_error())
        yield mode, send
    finally:
        for handle, _ in matches:
            kernel.CloseHandle(handle)


@contextmanager
def mac_interface():
    import hid  # package: hidapi
    matches = []
    try:
        for item in hid.enumerate(VID, PID):
            if item.get("usage_page") != 0xff00:
                continue
            dev = hid.device()
            dev.open_path(item["path"])
            try:
                probe = bytes(dev.get_feature_report(REPORT_ID, 9))
                if probe[1:5] != b"AGT1":
                    continue
                matches.append((dev, probe[5]))
            finally:
                if not any(device is dev for device, _ in matches):
                    dev.close()
        if len(matches) != 1:
            raise RuntimeError(f"Expected one Agent Input control interface, found {len(matches)}")
        dev, mode = matches[0]

        def send(report):
            if dev.send_feature_report(report) != len(report):
                raise OSError("Incomplete HID report")
        yield mode, send
    finally:
        for dev, _ in matches:
            dev.close()


def control(command, hz=0):
    if command == "questions":
        command, hz = "question", 0
    elif command == "question" and not hz:
        hz = 4
    interface = windows_interface if sys.platform == "win32" else mac_interface
    with interface() as (mode, send):
        if command == "status":
            print({2: "debug", 3: "keyboard"}[mode])
        elif COMMANDS[command] != mode:
            send(bytes([REPORT_ID]) + b"AGT1" + bytes([COMMANDS[command]]) +
                 hz.to_bytes(2, "little") + b"\0")


def monitor():
    import serial
    from serial.tools.list_ports import comports
    control("debug")
    for _ in range(60):
        ports = [p.device for p in comports() if (p.vid, p.pid) == (VID, PID)
                 and (p.serial_number or "").upper().startswith("AGENTDEBUG")]
        if len(ports) == 1:
            break
        time.sleep(.2)
    else:
        raise RuntimeError("Debug serial port did not appear")
    with serial.Serial(ports[0], 115200, timeout=.5) as port:
        print(f"{port.name} | Ctrl+C to stop", flush=True)
        port.write(b"LOG\n")
        while True:
            line = port.readline()
            if line:
                print(line.decode(errors="replace").rstrip(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=[*COMMANDS, "questions", "monitor", "status", "tones", "confirm-tones"])
    parser.add_argument("variant", nargs="?", type=int, choices=range(1, 6), help="question 1–5 or confirm 1–3")
    parser.add_argument("--hz", type=int, help="single tone frequency for signal or confirm")
    args = parser.parse_args()
    command = args.command
    if args.variant is not None and command not in ("question", "confirm"):
        parser.error("variant requires question or confirm")
    if command == "confirm" and args.variant and args.variant > 3:
        parser.error("confirm supports 1, 2 or 3 voices")
    if args.hz is not None:
        minimum = {"signal": 1000, "confirm": 400}.get(command)
        if minimum is None or args.variant is not None or not minimum <= args.hz <= 5000:
            parser.error("use signal --hz 1000..5000 or confirm --hz 400..5000")
    try:
        if command == "monitor":
            monitor()
        elif command == "confirm-tones":
            for number, hz in enumerate((400, 600, 850, 1200, 1600, 2000), 1):
                print(f"{number}: {hz} Hz", flush=True)
                control("confirm", hz)
                time.sleep(1.09)
        elif command == "tones":
            for number, hz in enumerate((2000, 2500, 3000, 3500, 4000), 1):
                print(f"{number}: {hz} Hz", flush=True)
                control("signal", hz)
                time.sleep(.9)
        else:
            control(command, args.variant or args.hz or 0)
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError, ImportError) as error:
        sys.exit(str(error))
