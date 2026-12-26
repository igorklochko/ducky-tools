#!/usr/bin/env python3
# Copyright 2026 Igor Klochko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline: run the stock firmware's DIP switch code for all 16 settings and list the keys it remaps.
Usage: emulate_dip.py STOCK.bin"""
import sys
from unicorn import *
from unicorn.arm_const import *
image = open(sys.argv[1], "rb").read()
STOP, DIP, MAP, POS = 0x1F000000, 0x20000030, 0x20000068, 0x200001C8
def machine():
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(0, 0x20000); u.mem_map(0x20000000, 0x4000); u.mem_map(STOP, 0x1000)
    u.mem_write(0x3200, image)
    return u
def call(u, addr, *args):
    for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), args): u.reg_write(r, v)
    u.reg_write(UC_ARM_REG_SP, 0x20003C00); u.reg_write(UC_ARM_REG_LR, STOP | 1)
    u.emu_start(addr | 1, STOP, count=2_000_000)
    assert u.reg_read(UC_ARM_REG_PC) & ~1 == STOP, "did not return"
def keymap(dip):
    u = machine()
    u.mem_write(DIP, bytes([dip])); call(u, 0x6E98, 0)
    return bytes(u.mem_read(MAP, 128)), bytes(u.mem_read(POS, 32))
NAMES = {0x39: "Caps", 0x65: "App", 0xD8: "Fn", 0xE0: "LCtrl", 0xE1: "LShift", 0xE2: "LAlt", 0xE3: "LGUI",
         0xE4: "RCtrl", 0xE5: "RShift", 0xE6: "RAlt", 0xE7: "RGUI", 0: "none"}
name = lambda c: NAMES.get(c, f"{c:02x}")
base, pos = keymap(0)
raw = image[0x9D6E - 0x3200:][:128]
print("setting 0 vs table in flash:", [(f"c{i//8}r{i%8}", name(a), name(b)) for i, (a, b) in enumerate(zip(raw, base)) if a != b])
for dip in range(16):
    m, _ = keymap(dip)
    print("switches", "".join("1" if dip >> i & 1 else "0" for i in range(4)), "(C0..C3)",
          ", ".join(f"c{i//8}r{i%8} {name(a)}->{name(b)}" for i, (a, b) in enumerate(zip(base, m)) if a != b) or "no change")
