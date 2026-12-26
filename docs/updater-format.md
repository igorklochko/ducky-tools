# Updater file format

Ducky's Windows updaters carry the firmware in a container appended to the `.exe`. `extract_fw.py` reads the
`.maaV102` variant. Only one updater has been tried, the one for the
[One 2 TKL non-backlit](../keyboards/one2tkl_nl/stock-firmware.md).

pok3rtool also knows `.maaV101`, `.maaV105` and `.maaV106`. The signature is near the end of the file, but it is
encoded, so a plain text search does not find it.

## Decoding

1. In each group of 5 bytes, swap the first and last. Leave the final group alone when the length is a multiple
   of 5.
2. Swap the bytes in each pair.
3. For each byte: `((x - 7) << 4) + (x >> 4)`, modulo 256.
4. Firmware images only: XOR with a repeating 13-word (52-byte) key.

pok3rtool, as read in December 2026, also swaps that final group. The official updater does not (loop bound at
`0x401000`). For the US image this changes two bytes near the end, and it damages the version page's magic. The
version page read back from a real keyboard matches the decoding above.
