# Updater file and stock firmware

`One2_TKL_NL_V1.00.07_295.exe`, SHA-256
`8207da457e358eeef6545706df3dbc9f73d80544c2410c66b01af7ff79fa80b1`, is a Windows MFC program (`FWUpdate`) with
data appended at `0x2d7a00` in the `.maaV102` container format. Its trailer is 2852 bytes and holds the texts
`KB upgrade`, `IAP Version V1.0.0`, `295` and `V1.00.07`.

| Image | Size | SHA-256 |
|---|---|---|
| US Layout | 30700 | `a9326e9246a0d5edb79738c63b4c053b51e03bd45951c8b2ef538e574fd483bd` |
| EU Layout | 30708 | `2b46f04af7f672401a9b7e5ebc7be653748900ce440b46f852c5725cca3fba57` |

Each image is followed by a 180-byte version page. The two images have the same matrix pins and base keymap.
They first differ at `0x339c`.

## Decoding

1. In each group of 5 bytes, swap the first and last. Leave the final group alone when the length is a multiple
   of 5.
2. Swap the bytes in each pair.
3. For each byte: `((x - 7) << 4) + (x >> 4)`, modulo 256.
4. Firmware images only: XOR with a repeating 13-word (52-byte) key.

pok3rtool, as read in December 2026, also swaps that final group. The official updater does not (loop bound at
`0x401000`). For the US image this changes two bytes near the end, and it damages the version page's magic. The
version page read back from a real keyboard matches the decoding above.

## Addresses

| Address | Content |
|---|---|
| `0x9d6e` | Base keymap, `column * 8 + row` |
| `0x9dee`, `0x9dfe` | Row and column pins |
| `0x9e20` | Matrix scan table |
| `0xa0d0` | LED row pins |
| `0xa2d8` | USB device descriptor |
| `0x475c` | Key event handler |
| `0x3cf4`, `0x5260` | DIP switches: store state, rebuild keymap |
| `0x345c` | LED row scan interrupt |
| `0x703c`, `0x6fdc`, `0x6f60` | LED driver enable, disable, pin setup |
| `0x70e8` | Send configuration or one row to the LED driver |
| `0x58e8` | Status LEDs |
