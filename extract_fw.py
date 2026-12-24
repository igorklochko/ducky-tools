#!/usr/bin/env python3
# Copyright 2026 Igor Klochko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Extract the firmware images from a Ducky .maaV102 updater, offline.

Usage: extract_fw.py UPDATER.exe OUTDIR

Writes NAME.bin (decoded firmware) and NAME.bin.info (version page) for every layout. The format and
key are from pok3rtool (GPL-3.0-or-later), https://github.com/pok3r-custom/pok3rtool. One difference:
the official updater leaves the final 5-byte group alone when the length is a multiple of 5.
"""
import hashlib, os, re, struct, sys

from ducky_flash import STOCK_SHA, xor_crypt

STRINGS, STRING_SIZE = 4, 0x208
SECTIONS, SECTION_SIZE = 9, 0x50
SECTION_TABLE = 0x26 + STRINGS * STRING_SIZE + 2
TRAILER = SECTION_TABLE + SECTIONS * SECTION_SIZE + 12


def decode(data):
    b = bytearray(data)
    for i in range(4, len(b) - 1, 5):
        b[i - 4], b[i] = b[i], b[i - 4]
    for i in range(1, len(b), 2):
        b[i - 1], b[i] = b[i], b[i - 1]
    return bytes((((x - 7) << 4) + (x >> 4)) & 0xFF for x in b)


def text(b):
    return b.decode("utf-16le", "replace").split("\0")[0]


def images(raw):
    """Yield (name, firmware, version page) for every image in the updater."""
    t = decode(raw[-TRAILER:])
    if len(raw) < TRAILER or t[-11:-3] != b".maaV102":
        raise ValueError("not a .maaV102 updater")
    table = [t[SECTION_TABLE + i * SECTION_SIZE:][:SECTION_SIZE] for i in range(SECTIONS)]
    found = [(text(s[8:68]), *struct.unpack_from("<II", s)) for s in table if any(s[:4])]
    pos = len(raw) - TRAILER - sum(fw + info for _, fw, info in found)
    if pos < 0:
        raise ValueError("damaged updater")
    for name, fw, info in found:
        yield name, xor_crypt(decode(raw[pos:pos + fw])), decode(raw[pos + fw:pos + fw + info])
        pos += fw + info


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    with open(sys.argv[1], "rb") as f:
        raw = f.read()
    os.makedirs(sys.argv[2], exist_ok=True)
    try:
        for name, fw, info in images(raw):
            path = os.path.join(sys.argv[2], re.sub(r"[^A-Za-z0-9_-]", "_", name) + ".bin")
            for p, data in ((path, fw), (path + ".info", info)):
                with open(p, "wb") as f:
                    f.write(data)
            sha = hashlib.sha256(fw).hexdigest()
            print(f"{path}\n  {len(fw)} bytes, SHA-256 {sha}\n  {STOCK_SHA.get(sha, 'unknown image')}")
    except ValueError as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
