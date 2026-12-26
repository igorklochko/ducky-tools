# Bootloader and update protocol

Labels: **Confirmed** = read directly from the firmware, updater or USB descriptors, or seen on the
keyboard. **Likely** = strong inference.

Everything here comes from the [One 2 TKL non-backlit](../keyboards/one2tkl_nl/hardware.md), stock firmware V1.00.07
US. Other Ducky models may use the same protocol, but their IDs, addresses, key and marker must be checked first.

The bootloader occupies the flash below the application. The updater does not contain it and it has not been
read out, so what it does internally is inferred.

| Address | Content |
|---|---|
| `0x0000` | Bootloader |
| `0x3000` | Version page |
| `0x3200` | Application (vector table) |
| `0x3bf8` | Marker the application must contain, see below |
| `0x1fdff` | End of the update area (`0x1ce00` bytes, 231 pages of `0x200`) |

It enumerates as `04d9:1295`, model `KB0295`.

## Entering it

The firmware writes a word to `0x20003ffc` and resets the CPU:

| Word | Meaning |
|---|---|
| `0x55AAFAF5` | Stay in the bootloader (command `11/0`) |
| `0x55AAFAF0` | Run the application (command `11/1`) |

The stock main loop slowly counts this word back down to `...F0`, which fits a counter of failed starts, see
below. The top of RAM, `0x20003fec`-`0x20003fff`, is shared with the bootloader and must stay unused.
Whether the bootloader has a key combination of its own is unknown.

## Update protocol

Taken from the official updater's code and the stock firmware, and confirmed on the keyboard.

64-byte packets on interface 1: `cmd, sub, crc16 (sent as 0), 60 data bytes`. Integers are
little-endian. Replies echo `cmd, sub`; an error reply starts with bytes `ff aa`.
Addresses are relative to `0x3000`: 0 is the version page, `0x200` the application.

| cmd/sub | Meaning |
|---|---|
| `10/2` | Ping |
| `11/0`, `11/1` | Reset to bootloader / application. No reply expected |
| `12/0` | Info: bootloader VID/PID at data +8, page unit, count and app offset at +0x20 |
| `12/2` | Mode: 0 bootloader, 1 application |
| `12/20+n` | Version page, 60 bytes per part |
| `1d/0` | Erase (start, size) |
| `1d/1`, `1d/2` | Sum of words / CRC-32 (address, size). The updater uses only the sum |
| `1e/0`, `1e/1` | Get / set address |
| `1f/len` | Write up to 52 bytes; the reply holds the next address |

The updater's order: read info, erase everything, write the application, compare the sum,
write the version page **last**, read it back, reset to application. Up to 3 attempts for
the version page. The stock application handles only `10`, `11` and `12`, so erase and write
work only in the bootloader.

The application part is XOR-encoded with a repeating 13-word key and stored decoded. The 180-byte version page
is not encoded: length `0x1a`, UTF-16 version text, ID words at +0x78, magic `a5 5a 1c 00` at +0xb0.

## Application marker

The application must contain `00 00 04 04 01 00 00 34 04 00 02 00` at `0x3bf8`. Both stock images do. Without it,
the bootloader answers 0 to every sum query, so the image cannot be verified.

The Vortex Cypher bootloader (`cypher_bootloader.bin` in pok3r_re_firmware) is a close relative with the same
application address, and explains this:

- `0x1384`: sum and CRC return 0 unless the word at `0x3bf8` matches and the byte at `0x3bfc` is 1. The byte at
  `0x3bff` (`0x34` = 52) is the block size used to re-encode for the sum.
- `0x1c30`: it starts the application only if the stack pointer is in RAM, the reset vector is inside the
  application, the marker matches and the version page is valid. Otherwise it stays in update mode.
- `0x1c98`: the boot word goes up by 1 per watchdog reset. At `...F5` it stays in update mode, so about 5
  watchdog resets in a row recover a hanging application. This is untested on the Ducky.

## Tested on the keyboard

- Bootloader round trip, info, mode and version queries.
- Erase, address, write, sum, CRC-32 and version page read-back, with the stock US image and with QMK.
- Going from QMK to stock and back.

Clearing the chip's read protection over SWD would erase the bootloader too, and no copy of it is known.
