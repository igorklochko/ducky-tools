# Ducky keyboard tools

Linux tools for the firmware of Ducky keyboards, and documentation of their hardware, stock firmware and
bootloaders. The flasher installs [QMK](https://qmk.fm) builds or puts Ducky's own firmware back.

This is an unofficial project, not connected with Ducky.

## Supported keyboards

| Keyboard | Stock | Bootloader | QMK | Tested on |
|---|---|---|---|---|
| [One 2 TKL, non-backlit](keyboards/one2tkl_nl/hardware.md) | `04d9:0295` | `04d9:1295` | `445b:0295` | One keyboard, US layout |

Run `lsusb` to see your keyboard's ID. **The flasher refuses every other model**, including the RGB and
white-backlit One 2 TKL, which have different hardware. Changing the IDs in the code to get past that can leave
a keyboard unusable; see [Adding a keyboard](docs/adding-a-keyboard.md).

## Risks

Flashing erases the firmware. The bootloader stays, so a failed attempt can normally be repeated, but
firmware that hangs in the wrong way may need an SWD adapter and opening the case. Have a second keyboard
ready. You do this at your own risk.

## Install

Needs Python 3.9 or newer and nothing else. Either run `python3 ducky_flash.py` from this folder, or:

    pipx install git+https://github.com/igorklochko/ducky-tools

To use it without `sudo`, install the udev rule and replug the keyboard:

    sudo cp udev/70-ducky.rules /etc/udev/rules.d/
    sudo udevadm control --reload

The rule lets any program you run talk to the keyboard's update interface.

## Use

| Command | What it does |
|---|---|
| `ducky_flash check FILE` | Checks an image. Never touches the keyboard |
| `ducky_flash info` | Shows version and bootloader details. Stock firmware or bootloader only |
| `ducky_flash flash FILE` | **Erases and rewrites the firmware**, after asking you to type `FLASH` |
| `ducky_flash enter-bootloader`, `exit-bootloader` | Restarts the keyboard, writes nothing |
| `ducky_flash dip-info` | Shows the DIP switches. Only for QMK builds that answer `DIPINFO` |

Stock firmware is restarted into the bootloader for you. If the keyboard runs QMK, the tool asks you to
press **Fn+Esc**. If that does nothing, unplug it and plug it back in while holding **Esc**.

With the QMK port, `make ducky/one2tkl_nl:default:flash` builds the firmware and then runs this tool.

Keep the computer awake while flashing:

    systemd-inhibit --what=sleep:idle:handle-lid-switch ducky_flash flash FILE

If flashing fails three times, **leave the keyboard plugged in** and run the command again.

## Going back to Ducky's firmware

Ducky's firmware is copyrighted and not included. For the One 2 TKL non-backlit, download the official updater
`One2_TKL_NL_V1.00.07_295.exe` from Ducky and extract it, without running it:

    python3 extract_fw.py One2_TKL_NL_V1.00.07_295.exe stock_firmware
    ducky_flash flash stock_firmware/US_Layout.bin

Tested in both directions: from QMK to the stock US firmware and back to QMK.

## Documentation

General:

- [Bootloader and update protocol](docs/bootloader.md)
- [Updater file format](docs/updater-format.md)
- [Adding a keyboard](docs/adding-a-keyboard.md)

One 2 TKL, non-backlit:

- [Hardware](keyboards/one2tkl_nl/hardware.md): chip, key matrix, DIP switches, lock LEDs, clock
- [Stock firmware](keyboards/one2tkl_nl/stock-firmware.md)
- [Notes for the QMK port](keyboards/one2tkl_nl/qmk-port.md)

## Development

    python3 tests/test_flash.py

This uses a simulated bootloader and never opens a device. Set `DUCKY_UPDATER` to the path of Ducky's
updater to also compare with the official data. The scripts in
`keyboards/one2tkl_nl/analysis/` run the stock and QMK firmware in an emulator; see the
[QMK notes](keyboards/one2tkl_nl/qmk-port.md).

## Credits and licence

GPL-3.0-or-later, see [LICENSE](LICENSE). The updater format, the encoding key and parts of the protocol come
from [pok3rtool](https://github.com/pok3r-custom/pok3rtool). The
[pok3r_re_firmware](https://github.com/pok3r-custom/pok3r_re_firmware) project's work on the related Vortex
Cypher explained the bootloader's start checks.

Much of the code, analysis and documentation was written with an AI assistant (Claude).
