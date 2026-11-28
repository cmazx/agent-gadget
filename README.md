# Agent Gadget

Hardware for AI agent notifications and human feedback.

Agent Gadget is a USB device built around a Seeed Studio XIAO ESP32S3 Sense.
An agent plays a sound when it needs your attention, and you answer with one
of two physical buttons. In keyboard mode, each button types its number and
presses Enter in the focused application.

The current firmware supports buttons, sound notifications, and USB control on
Windows and macOS. Voice input, gesture control, and a display are planned;
they are not implemented yet. The camera and microphone on the Sense expansion
board are not used by the current firmware.

## Hardware

- Seeed Studio XIAO ESP32S3 or XIAO ESP32S3 Sense.
- Two normally open momentary buttons.
- A passive piezo buzzer and a 330-ohm series resistor.
- A USB-C data cable.

| Connection | Board pin | GPIO | Other terminal |
| --- | --- | --- | --- |
| Button 1 | D0 | GPIO1 | GND |
| Button 2 | D1 | GPIO2 | GND |
| Buzzer, through 330 ohms | D3 | GPIO4 | GND |

The button inputs use internal pull-up resistors. A press is accepted after
25 ms of stable input. Holding a button does not repeat the answer.

Pin layout below: look at the metal shield side of the main board, with USB-C
at the top. Looking from the camera side swaps the left and right columns.

```text
          USB-C
     Left       Right
       D0       5V
       D1       GND
       D2       3V3
       D3       D10
       D4       D9
       D5       D8
       D6       D7
```

## Quick start

1. Wire the buttons and buzzer as shown above.
2. Flash the firmware using one of the methods below.
3. Connect the device to your computer. It starts in keyboard mode.
4. From the project directory, run:

   ```sh
   python device.py status
   python device.py signal
   ```

5. Focus the agent's input field and press button 1 or 2 to submit an answer.

On macOS, use `python3` instead of `python` throughout this README.

### Python dependencies

Use Python 3.8 or newer. On Windows, HID control uses the standard library.
Install `pyserial` if you want to use the serial monitor:

```sh
python -m pip install pyserial
```

On macOS, install both HID and serial support in the Python environment you use
to run the scripts:

```sh
python3 -m pip install hidapi pyserial
```

Connect exactly one Agent Gadget when running the control commands. Other XIAO
boards with the same USB IDs are ignored unless they expose the Agent Gadget
control protocol.

## Device modes

| Mode | Button behavior | USB interfaces |
| --- | --- | --- |
| Keyboard | Types `1` or `2`, followed by Enter | Keyboard and vendor HID control |
| Debug | Records button presses and releases without typing | Serial console and vendor HID control |

Both modes support notifications and button confirmation sounds. A button press
interrupts the current sound and plays a 90 ms confirmation: 600 Hz for button 1
or 466 Hz for button 2.

Changing modes restarts the device and reconnects USB. A power cycle returns it
to keyboard mode. The current USB product names are `Agent Input Keyboard` and
`Agent Input Debug`.

## Commands

Run these from the project directory:

| Command | Action |
| --- | --- |
| `python device.py signal` | Play the default notification: 1450 Hz, a 90 ms pause, then 1725 Hz |
| `python device.py signal --hz 3000` | Play a 150 ms tone; accepts 1000-5000 Hz |
| `python device.py question` | Play notification variant 4, the default |
| `python device.py question 3` | Play one notification variant, numbered 1-5 |
| `python device.py questions` | Preview all five variants with one-second gaps |
| `python device.py confirm` | Play a 90 ms, 600 Hz confirmation |
| `python device.py confirm --hz 850` | Play a 90 ms confirmation; accepts 400-5000 Hz |
| `python device.py confirm 2` | Play a two-voice confirmation: 2000 and 2500 Hz |
| `python device.py confirm 3` | Play a three-voice confirmation: 2000, 2500, and 3000 Hz |
| `python device.py confirm-tones` | Preview 400, 600, 850, 1200, 1600, and 2000 Hz confirmations |
| `python device.py tones` | Preview 2000, 2500, 3000, 3500, and 4000 Hz notifications |
| `python device.py led-test` | Drive D3 high for three two-second pulses, with two-second gaps |
| `python device.py debug` | Switch to debug mode |
| `python device.py monitor` | Switch to debug mode and open the serial event monitor |
| `python device.py keyboard` | Return to keyboard mode |
| `python device.py status` | Print `keyboard` or `debug` |
| `python device.py bootloader` | Enter the ESP32-S3 ROM bootloader for flashing |

`led-test` controls D3, not the board's built-in LED. To see its output, connect
an external LED with a suitable series resistor in place of the buzzer.

### Serial console

Debug mode exposes a USB serial console at 115200 baud. You can leave the
monitor open and send HID commands from another terminal.

The console accepts these newline-terminated commands:

- `LOG`: print the most recent 32 signal/button events, then `LIVE`.
- `SIGNAL`: play the default notification.

New events are printed as they happen. Event history survives mode changes,
but is cleared by a power cycle or a non-software reset. Closing the monitor
leaves the device in debug mode; use `python device.py keyboard` to restore
keyboard input.

## Agent integration

Hook examples are grouped by agent in [`hooks/claude`](hooks/claude) and
[`hooks/codex`](hooks/codex). Both agents use the shared
[macOS installer](hooks/install_macos.py).

The simplest integration is to run `python device.py signal` before asking the
user a question, then offer answers numbered 1 and 2. The buttons submit those
numbers to the currently focused application.

### Windows hooks

Example hook configurations are provided in:

- [`hooks/claude/windows.json`](hooks/claude/windows.json) for Claude Code:
  merge its hook entries into `%USERPROFILE%\.claude\settings.json`.
- [`hooks/codex/windows.json`](hooks/codex/windows.json) for
  Codex question tools: merge its entries into `%USERPROFILE%\.codex\hooks.json`
  or the hooks file under `CODEX_HOME` if it is set.

Preserve any existing settings and hook entries when merging. Review and trust
the hooks in your agent application if prompted.

These Windows examples signal through the keyboard's Num Lock LED reports and
do not need Python. They require keyboard mode and an interactive Windows
session. They leave Num Lock off.

In keyboard mode, an off-on-off Num Lock sequence within one second plays a
notification. The first LED report after connection establishes the initial
state. Any subsequent change to Scroll Lock enters the ROM bootloader, so
avoid toggling Scroll Lock during normal use.

### macOS hooks

The installer adds HID-based notifications for questions and permission
requests while preserving other settings:

```sh
python3 hooks/install_macos.py claude
python3 hooks/install_macos.py codex
```

Use `both` to configure both agents in one run. The installer records the
absolute paths of the project and Python interpreter. If you move either,
update the installed hook commands to the new paths. HID signaling works in
both keyboard and debug modes.

Hook configuration references:
[Claude Code](https://code.claude.com/docs/en/hooks) and
[Codex](https://learn.chatgpt.com/docs/hooks).

## Build and flash

The project pins PlatformIO's Espressif32 platform to `7.0.1` and uses
Arduino-ESP32 `2.0.17`. The firmware uses that core's USB, LEDC, and legacy RMT
APIs; upgrading the Arduino core requires checking those APIs.

The build remaps project and framework file paths to relative paths so that
firmware diagnostics do not contain paths from the build computer.

### Build from source

Install PlatformIO Core and esptool 4.x, then build:

```sh
python -m pip install platformio "esptool>=4,<5"
pio run -e xiao
```

To flash, first enter the bootloader:

```sh
python device.py bootloader
```

Alternatively, hold BOOT, press and release RESET, then release BOOT. Find the
new serial port with `pio device list` and replace `PORT` below with its name
(for example, `COM5` on Windows or `/dev/cu.usbmodem...` on macOS):

```sh
pio run -e xiao -t upload --upload-port PORT
```

### Flash the supplied binaries

The [`images`](images) directory contains a complete set of flash images for
the board's 8 MB flash. Install esptool 4.x:

```sh
python -m pip install "esptool>=4,<5"
```

Enter the ROM bootloader, replace `PORT`, and run:

```sh
python -m esptool --chip esp32s3 -p PORT write_flash --flash_mode dio --flash_freq 80m --flash_size 8MB 0x0 images/bootloader.bin 0x8000 images/partitions.bin 0xe000 images/boot_app0.bin 0x10000 images/firmware.bin
```

The older `windows/enter-bootloader.py` and `mac/enter-bootloader.c` helpers use
keyboard LED reports and require keyboard mode. Prefer `device.py bootloader`,
which works in both modes. To build the macOS helper:

```sh
clang mac/enter-bootloader.c -framework IOKit -framework CoreFoundation -o enter-bootloader
```

## Development checks

Run the Python tests without connecting a device, then compile the firmware:

```sh
python -m unittest discover -s tests -v
pio run -e xiao
```

The tests cover HID command encoding, command-line validation, device handle
cleanup, and hook installation. They do not replace testing the physical
buttons, buzzer, or USB reconnection on the target operating systems.

## License

The project's own source code is licensed under the [MIT License](LICENSE).
The firmware also uses third-party components, including
[Arduino-ESP32](https://github.com/espressif/arduino-esp32/tree/2.0.17), whose
package is licensed under LGPL-2.1-or-later. Dependencies and bundled components
retain their respective licenses; the project's MIT license does not replace
them.
