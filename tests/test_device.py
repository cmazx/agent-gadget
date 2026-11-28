import contextlib
import importlib.util
import io
from pathlib import Path
import runpy
import sys
import types
import unittest
from unittest.mock import Mock, patch


PROJECT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("device", PROJECT / "device.py")
device = importlib.util.module_from_spec(spec)
spec.loader.exec_module(device)


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.send = Mock()
        self.mode = 3

        @contextlib.contextmanager
        def interface():
            yield self.mode, self.send

        self.windows = patch.object(device, "windows_interface", interface)
        self.platform = patch.object(device.sys, "platform", "win32")
        self.windows.start()
        self.platform.start()
        self.addCleanup(self.windows.stop)
        self.addCleanup(self.platform.stop)

    def test_commands_match_the_firmware_feature_protocol(self):
        cases = [
            ("signal", 0, b"\x06AGT1\x01\x00\x00\x00"),
            ("signal", 3000, b"\x06AGT1\x01\xb8\x0b\x00"),
            ("debug", 0, b"\x06AGT1\x02\x00\x00\x00"),
            ("bootloader", 0, b"\x06AGT1\x04\x00\x00\x00"),
            ("led-test", 0, b"\x06AGT1\x05\x00\x00\x00"),
            ("question", 0, b"\x06AGT1\x06\x04\x00\x00"),
            ("question", 3, b"\x06AGT1\x06\x03\x00\x00"),
            ("questions", 0, b"\x06AGT1\x06\x00\x00\x00"),
            ("confirm", 0, b"\x06AGT1\x07\x00\x00\x00"),
            ("confirm", 2, b"\x06AGT1\x07\x02\x00\x00"),
            ("confirm", 850, b"\x06AGT1\x07\x52\x03\x00"),
        ]
        for command, hz, report in cases:
            with self.subTest(command=command, hz=hz):
                self.send.reset_mock()
                device.control(command, hz)
                self.send.assert_called_once_with(report)

    def test_selecting_the_current_mode_does_not_restart_usb(self):
        for mode, command in [(2, "debug"), (3, "keyboard")]:
            self.mode = mode
            with self.subTest(command=command):
                device.control(command)
        self.send.assert_not_called()

    def test_keyboard_command_switches_from_debug(self):
        self.mode = 2
        device.control("keyboard")
        self.send.assert_called_once_with(b"\x06AGT1\x03\x00\x00\x00")

    def test_status_prints_the_mode_without_sending_a_command(self):
        for mode, expected in [(2, "debug\n"), (3, "keyboard\n")]:
            self.mode = mode
            with self.subTest(mode=self.mode):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    device.control("status")
                self.assertEqual(output.getvalue(), expected)
        self.send.assert_not_called()

    def test_macos_uses_the_hidapi_interface(self):
        @contextlib.contextmanager
        def interface():
            yield 3, self.send

        with patch.object(device.sys, "platform", "darwin"), \
                patch.object(device, "mac_interface", interface):
            device.control("signal")
        self.send.assert_called_once_with(b"\x06AGT1\x01\x00\x00\x00")


class MacInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.devices = []
        self.items = []
        self.hid = types.SimpleNamespace(
            enumerate=lambda vid, pid: self.items,
            device=lambda: self.devices.pop(0),
        )
        self.modules = patch.dict(sys.modules, {"hid": self.hid})
        self.modules.start()
        self.addCleanup(self.modules.stop)

    def add_device(self, probe=b"\x06AGT1\x03\x00\x00\x00"):
        handle = Mock()
        handle.get_feature_report.return_value = probe
        handle.send_feature_report.side_effect = len
        self.devices.append(handle)
        self.items.append({"usage_page": 0xff00, "path": b"device"})
        return handle

    def test_unrelated_hid_interfaces_are_ignored(self):
        self.items.append({"usage_page": 1, "path": b"keyboard"})
        handle = self.add_device()
        with device.mac_interface() as (mode, send):
            self.assertEqual(mode, 3)
            send(b"report")
        handle.send_feature_report.assert_called_once_with(b"report")
        handle.close.assert_called_once_with()

    def test_unrelated_firmware_is_closed_and_rejected(self):
        handle = self.add_device(b"\x06OTHER\x00\x00\x00")
        with self.assertRaisesRegex(RuntimeError, "found 0"):
            with device.mac_interface():
                self.fail("Unexpected interface")
        handle.close.assert_called_once_with()

    def test_multiple_matching_devices_are_all_closed(self):
        handles = [self.add_device(), self.add_device()]
        with self.assertRaisesRegex(RuntimeError, "found 2"):
            with device.mac_interface():
                self.fail("Unexpected interface")
        for handle in handles:
            handle.close.assert_called_once_with()

    def test_short_writes_are_reported_and_the_device_is_closed(self):
        handle = self.add_device()
        handle.send_feature_report.side_effect = None
        handle.send_feature_report.return_value = 1
        with self.assertRaisesRegex(OSError, "Incomplete HID report"):
            with device.mac_interface() as (_, send):
                send(b"report")
        handle.close.assert_called_once_with()

    def test_probe_failure_closes_the_device(self):
        handle = self.add_device()
        handle.get_feature_report.side_effect = OSError("USB disconnected")
        with self.assertRaisesRegex(OSError, "USB disconnected"):
            with device.mac_interface():
                self.fail("Unexpected interface")
        handle.close.assert_called_once_with()


class CommandLineTests(unittest.TestCase):
    def test_invalid_arguments_exit_before_opening_usb(self):
        cases = [
            ["signal", "1"],
            ["confirm", "4"],
            ["question", "0"],
            ["question", "6"],
            ["question", "--hz", "1450"],
            ["signal", "--hz", "999"],
            ["signal", "--hz", "5001"],
            ["confirm", "--hz", "399"],
            ["confirm", "2", "--hz", "850"],
        ]
        with patch("ctypes.WinDLL", create=True) as win_dll:
            for arguments in cases:
                with self.subTest(arguments=arguments), \
                        patch.object(sys, "argv", ["device.py", *arguments]), \
                        contextlib.redirect_stderr(io.StringIO()), \
                        self.assertRaises(SystemExit) as exit_status:
                    runpy.run_path(str(PROJECT / "device.py"), run_name="__main__")
                self.assertEqual(exit_status.exception.code, 2)
        win_dll.assert_not_called()


if __name__ == "__main__":
    unittest.main()
