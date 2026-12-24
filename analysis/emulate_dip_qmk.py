#!/usr/bin/env python3
# Copyright 2026 Igor Klochko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline: close each DIP switch on simulated pins, let the QMK build scan its matrix, and compare the
resulting keys with the stock firmware. Usage: emulate_dip_qmk.py STOCK.bin FIRMWARE.elf FIRMWARE.bin NM"""
import subprocess, sys
from unicorn import *
from unicorn.arm_const import *
stock, elf, binf, nm = sys.argv[1:5]
STOP, GPIO = 0x1F000000, 0x400B0000
sym = {l.split()[2]: int(l.split()[0], 16) for l in subprocess.check_output([nm, elf], text=True).splitlines() if len(l.split()) == 3}
ROWS = [(2, 4), (0, 5), (0, 6), (0, 7), (2, 8), (1, 10), (1, 11), (1, 12)]
COLS = [(3,1),(2,1),(3,0),(1,8),(0,11),(0,0),(0,1),(0,2),(0,3),(0,4),(2,5),(2,9),(2,13),(0,10),(1,1),(0,8)]

def call(u, addr, *args):
    for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1), args): u.reg_write(r, v)
    u.reg_write(UC_ARM_REG_SP, 0x20003C00); u.reg_write(UC_ARM_REG_LR, STOP | 1)
    u.emu_start(addr | 1, STOP, count=5_000_000)
    assert u.reg_read(UC_ARM_REG_PC) & ~1 == STOP, "did not return"
    return u.reg_read(UC_ARM_REG_R0)

def stock_keymap(dip):
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(0, 0x20000); u.mem_map(0x20000000, 0x4000); u.mem_map(STOP, 0x1000)
    u.mem_write(0x3200, open(stock, "rb").read())
    u.mem_write(0x20000030, bytes([dip])); call(u, 0x6E98, 0)
    return u.mem_read(0x20000068, 128)

class Qmk:
    def __init__(self):
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.mem_map(0, 0x20000); u.mem_map(0x20000000, 0x4000); u.mem_map(STOP, 0x1000)
        img = open(binf, "rb").read(); u.mem_write(0x3200, img)
        d, a, b = sym["__textdata_base__"], sym["__data_base__"], sym["__data_end__"]
        u.mem_write(a, img[d - 0x3200:d - 0x3200 + b - a])
        self.closed, self.regs, self.now, self.cleared = set(), {}, 0, 0
        u.mmio_map(0x40000000, 0x100000, self.read, None, self.write, None)
        u.mmio_map(0xE0000000, 0x10000, lambda *a: 0, None, lambda *a: None, None)
        for name in ("clear_keyboard", "layer_clear", "matrix_io_delay", "timer_read", "timer_read32"):
            u.hook_add(UC_HOOK_CODE, self.stub, name, sym[name] & ~1, sym[name] & ~1)
    def stub(self, u, addr, size, name):
        self.cleared += name == "clear_keyboard"
        if name.startswith("timer"): u.reg_write(UC_ARM_REG_R0, self.now & (0xFFFF if name == "timer_read" else ~0))
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
    def port(self, p, off): return self.regs.get(GPIO + p * 0x2000 + off - 0x40000000, 0)
    def read(self, u, off, size, _):
        p, r = divmod(off + 0x40000000 - GPIO, 0x2000)
        if 0 <= p < 4 and r == 0x1C:
            v = 0xFFFF
            for row, col in self.closed:
                cp, cb = COLS[col]
                if ROWS[row][0] == p and self.port(cp, 0) >> cb & 1 and not self.port(cp, 0x20) >> cb & 1:
                    v &= ~(1 << ROWS[row][1])
            return v
        return self.regs.get(off, 0)
    def write(self, u, off, size, value, _):
        p, r = divmod(off + 0x40000000 - GPIO, 0x2000)
        if 0 <= p < 4 and r in (0x24, 0x28):
            out = off - r + 0x20; old = self.regs.get(out, 0)
            self.regs[out] = old | value if r == 0x24 else old & ~value
        else: self.regs[off] = value
    def loop(self, n):
        for _ in range(n):
            self.now += 1; call(self.u, sym["matrix_scan"]); call(self.u, sym["dip_switch_task"])
    def key(self, layer, row, col): return call(self.u, sym["keymap_key_to_keycode"], layer, row << 8 | col) & 0xFFFF

ok = True
def check(name, good, detail=""):
    global ok; ok &= bool(good); print("PASS" if good else "FAIL", name, detail)

ref = Qmk(); call(ref.u, sym["matrix_init"]); FN = ref.key(0, 4, 7)
check("Fn key is MO(1)", FN == 0x5221, hex(FN))
places = [(r, c) for c in range(15) for r in range(8)]
for dip in range(16):
    q = Qmk(); call(q.u, sym["matrix_init"])
    q.closed = {(3 - i, 15) for i in range(4) if dip >> i & 1}
    q.loop(20)
    want = stock_keymap(dip); base = stock_keymap(0); bad = []
    for r, c in places:
        code = want[c * 8 + r]
        expect = FN if code == 0xD8 else 0x65 if code == 0x65 else ref.key(0, r, c)
        if q.key(0, r, c) != expect: bad.append((r, c))
    nkro = int.from_bytes(q.u.mem_read(sym["keymap_config"], 2), "little") >> 7 & 1
    held = any(call(q.u, sym["matrix_get_row"], r) & 0xFFFF for r in range(8))
    layer1 = all(q.key(1, r, c) == ref.key(1, r, c) for r, c in places)
    check(f"switches {dip:04b}: keys as stock, layer 1 unchanged, no held keys, 6-key={dip >> 3}",
          not bad and layer1 and not held and nkro == (not dip >> 3), f"{bad} nkro={nkro} held={held}")
q = Qmk(); call(q.u, sym["matrix_init"]); q.loop(600); n = q.cleared
q.closed = {(3, 15)}; q.loop(40)
check("moving a switch while running takes effect once", q.key(0, 6, 6) == FN and q.cleared == n + 1, f"cleared {q.cleared - n}")
q.closed = {(3, 15), (4, 0)}; q.loop(40)
check("normal keys still register", call(q.u, sym["matrix_get_row"], 4) & 0xFFFF == 1)
print("ALL PASS" if ok else "SOME FAILED"); sys.exit(not ok)
