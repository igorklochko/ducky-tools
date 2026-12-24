# Hardware

Labels: **Confirmed** = read directly from the firmware, updater or USB descriptors, or seen on the
keyboard. **Likely** = strong inference. Addresses are in stock firmware V1.00.07, US build.

| Item | Value | Confidence |
|---|---|---|
| USB ID | `04d9:0295`, bootloader `04d9:1295` | Confirmed |
| MCU | Holtek HT32F52352 family (Cortex-M0+), possibly marked `HT50F52352` | Likely |
| RAM | 16 KB | Likely (initial stack pointer `0x20003fe0`) |
| Flash | 128 KB | Likely (update area ends at `0x1fdff`) |
| Matrix | 16 columns x 8 rows | Confirmed |

The case has not been opened, so chip markings and the SWD pads are unknown. The evidence for the MCU:

- The interrupts in use (17, 18, 22, 29) match BFTM0, BFTM1, SPI1 and USB on this family.
- Peripheral addresses match Holtek's HT32F5xxxx headers, and QMK built for this family runs.
- TechPowerUp found an `HT50F52352` in the non-backlit
  [One 2 Skyline](https://www.techpowerup.com/review/ducky-one-2-skyline/4.html).

## USB (stock firmware)

Full speed, bus powered, 100 mA. `bcdDevice` is 1.07 in the US build and 2.07 in the EU build.

| Interface | Purpose | Endpoints |
|---|---|---|
| 0 | Boot keyboard | `0x81` IN, 8 bytes |
| 1 | Update interface, usage page `0xFF00`, 64-byte reports | `0x83` IN, `0x04` OUT |
| 2 | Media, system, mouse and NKRO reports (IDs 1-4) | One endpoint |

## Key matrix (Confirmed)

Two separate tables agree: pin setup at `0x9dee`/`0x9dfe`, scan table at `0x9e20`.

- Columns are driven **low** one at a time. Rows are read, and low means pressed.
- QMK equivalent: `"diode_direction": "ROW2COL"`.
- Key index is `column * 8 + row`. Base keymap is at `0x9d6e`.

```
cols: D1 C1 D0 B8 A11 A0 A1 A2 A3 A4 C5 C9 C13 A10 B1 A8
rows: C4 A5 A6 A7 C8 B10 B11 B12
```

| Col | Pin | R0 | R1 | R2 | R3 | R4 | R5 | R6 | R7 |
|---|---|---|---|---|---|---|---|---|---|
| 0 | D1 | `` ` `` | 1 | Tab | Q | Caps | A | LShift | Z |
| 1 | C1 | 2 | 3 | W | E | S | D | X | C |
| 2 | D0 | 4 | 5 | R | T | F | G | V | B |
| 3 | B8 | 6 | 7 | Y | U | H | J | N | M |
| 4 | A11 | 8 | 9 | I | O | K | L | , | . |
| 5 | A0 | 0 | - | P | [ | ; | ' | / | RShift |
| 6 | A1 | = | Backspace | ] | \ | Enter | | RCtrl | |
| 7 | A2 | Insert | Home | Delete | End | Fn (`D8`) | Up | Down | Left |
| 8 | A3 | PgUp | Intl5 | PgDn | F10 | F11 | F12 | Right | |
| 9 | A4 | | | | | | | | |
| 10 | C5 | | | | | | | | |
| 11 | C9 | Intl4 | Intl2 | LGUI | LCtrl | LAlt | Space | RAlt | RGUI |
| 12 | C13 | Esc | F1 | F2 | F3 | Intl3 | Intl1 | PrtSc | ScrLk |
| 13 | A10 | F4 | F5 | F6 | Pause | `C9` | `CA` | `CB` | `C8` |
| 14 | B1 | F7 | F8 | F9 | ISO key (`64`) | | | | |
| 15 | A8 | `C3` | `C2` | `C1` | `C0` | | | | |

- `D8` is Fn, `65` is Menu, `C0`-`C3` are the DIP switches.
- `C8`-`CB` are probably extra keys of larger models.
- Columns 9 and 10 are empty, probably the number pad of the full-size model.

## DIP switches (Confirmed)

They sit in the key matrix: column A8, rows C4 A5 A6 A7 = `C3 C2 C1 C0`. The stock handler `0x3cf4` stores them
as bits 0-3 of `0x20000030`, for switches 1-4. `0x5260` rebuilds the keymap once all keys are up. Running that
code for all 16 settings (`analysis/emulate_dip.py`, US and EU agree) gives:

| Switches 1 2 3 | Fn key is on | Original Fn key becomes |
|---|---|---|
| 0 0 0 | its normal place | (Fn) |
| 1 0 0 | Right Ctrl | Menu |
| 0 1 0 | Right Win | Menu |
| 1 1 0 | Right Alt | Menu |
| 0 0 1 | Left Alt | Menu |
| 1 0 1 | Left Win | Menu |
| 0 1 1 | Left Ctrl | Menu |
| 1 1 1 | nowhere, no Fn key | Menu |

Switch 4 on: a 7th simultaneous key is ignored (`0x471a`). Off: N-key rollover.

## Lock LEDs (Confirmed)

Caps Lock and Scroll Lock hang off a 16-channel PWM LED driver whose protocol resembles the Macroblock
MBI5042. The stock code sends data for three chained drivers, but reading the configuration back gave
`d2bc ffff ffff`, so this board seems to have only one.

| Pin | Use |
|---|---|
| A14 | Driver clock |
| A15 | Driver latch |
| C12 | Driver data in |
| B0 | Driver data out (read-back) |
| C11 | Driver power enable, active low |
| C10 | Driver PWM clock, 4 MHz (GPTM1 channel 0, AF4, reload 11, compare 5) |
| C15 C14 B5 B4 B3 B2 D3 D2 | LED rows 0-7, active **high** |

- Channel 13, rows 4, 5 and 6 are the only outputs that light anything, one light each. Row 4 is Caps Lock and
  row 5 is Scroll Lock. The stock use of row 6 is unknown.
- Status routine `0x58e8`: host lock byte `0x20000766`, bit 1 (Caps) sets LED `0x6c`, bit 2 (Scroll) LED `0x6d`.
  LED number = `channel * 8 + row`.
- Stock scans one row per 1.17 ms (BFTM1).
- Driver command = clock edges while the latch is high: 1 store channel, 3 show, 5 read configuration, 11 write
  configuration, 15 enable configuration write.
- Configuration words `12bc 92bc d2bc`. A frame is channels 15 to 0, 3 x 16 bits each, MSB first.
- Brightness levels at `0x9cbb`: 00 24 48 6c 90 b4, looked up in the 16-bit curve at `0x9ec2`.

## Clock and watchdog

- 48 MHz from the PLL, fed by the **internal** 8 MHz oscillator (HSI), feedback divider 6.
- HSI is trimmed through the low byte of `0x40088040`: `0x23` while USB is active, `0x11` in suspend.
- The stock firmware enables the watchdog itself (MR1 `0x5fff`, MR0 `0x1a7d0`, about 2 s).

## Open questions

- Exact MCU and LED driver markings, SWD, reset and boot pads.
- What SPI1 is used for, possibly external flash.
