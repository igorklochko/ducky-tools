# Notes for the QMK port

The port is `keyboards/ducky/one2tkl_nl` in QMK. It was not part of QMK when this was written.

## What a firmware for this board needs

- Vector table at `0x3200`, and VTOR set by the application.
- The marker at `0x3bf8`, see [bootloader.md](bootloader.md). The linker script places it and starts the code at
  `0x3c04`.
- The top 32 bytes of RAM left alone.
- The PLL fed from HSI (`HT32_PLL_USE_HSE FALSE`), with the USB trim switched on.
- Matrix pins switched to GPIO mode. QMK's GPIO helpers do not do this on HT32.

## Pitfalls

- ChibiOS aligns the vector table to 1024 bytes, which silently moved the image to `0x3400`. The linker script
  sets `__vectors_align__ = 512` and asserts the address.
- `make` does not relink when only the linker script changes.
- A DIP switch that is on looks like a held key and would keep waking a sleeping host. The switch column is masked
  out with `MATRIX_MASKED`.
- QMK can skip the USB wakeup event while connecting, so the LEDs are started from the main loop.

## Ways back to the bootloader

1. Hold Esc while plugging in, checked before the OS and USB start.
2. Fn+Esc. With DIP switches 1-3 all on there is no Fn key.
3. Three starts in a row that hang or crash; a 2-second watchdog turns hangs into resets.

1 and 2 have been used on the keyboard, 3 only in emulation. All of them rely on the bootloader honouring its
boot word.

## Status on hardware

Tested with builds made before the port was reorganised for submission: keys, Caps and Scroll Lock lights, DIP
switches, one short suspend, both manual ways into the bootloader. The reorganised version has been flashed and
starts; the individual features still need repeating on it.

Not supported: saved settings and the third light. ISO layouts are untested.

## Emulation

`analysis/` needs `pip install unicorn`, the extracted stock firmware, a QMK build and `arm-none-eabi-nm`.
Each script prints its arguments at the top of the file.

| Script | Checks |
|---|---|
| `emulate_boot.py` | Start-up, watchdog, pins, failed-boot counter, Esc check |
| `emulate_leds.py` | Signals sent to the LED driver, stock against QMK |
| `emulate_dip.py` | What the stock firmware does for each DIP setting |
| `emulate_dip_qmk.py` | Every key for every DIP setting, stock against QMK |

They do not cover USB, interrupts, real clock accuracy or the bootloader.
