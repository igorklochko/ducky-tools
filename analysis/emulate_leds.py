#!/usr/bin/env python3
# Copyright 2026 Igor Klochko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline: run the stock LED code and lock_leds.c in an emulator and compare what the LED drivers
receive. Usage: emulate_leds.py STOCK_US.bin FIRMWARE.elf FIRMWARE.bin NM"""
import struct, subprocess, sys
from unicorn import *
from unicorn.arm_const import *
stock, elf, binf, nm = sys.argv[1:5]
PORT = {0x400B0000: "A", 0x400B2000: "B", 0x400B4000: "C", 0x400B6000: "D"}
STOP = 0x1F000000

class Machine:
    def __init__(self, image):
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.mem_map(0, 0x20000); u.mem_map(0x20000000, 0x4000); u.mem_map(STOP, 0x1000)
        u.mem_write(0x3200, image); u.mem_write(STOP, b"\xfe\xe7" * 8)
        u.mem_map(0x40000000, 0x100000); u.mem_map(0xE0000000, 0x100000)
        u.hook_add(UC_HOOK_MEM_WRITE, self.write, begin=0x40000000, end=0x400FFFFF)
        self.pins = dict.fromkeys("ABCD", 0); self.regs = {}; self.reset()
    def reset(self):
        self.events = []; self.le_bits = []; self.le_clocks = 0; self.rows = set()
    def write(self, u, access, addr, size, value, _):
        base, off = addr & ~0x1FFF, addr & 0x1FFF
        if base not in PORT or off not in (0x24, 0x28):
            self.regs[addr] = value; return
        p = PORT[base]; old = self.pins[p]
        new = old | value if off == 0x24 else old & ~value
        self.pins[p] = new
        if p == "A":
            le, was = new >> 15 & 1, old >> 15 & 1
            if new >> 14 & 1 and not old >> 14 & 1:          # rising clock
                self.le_bits.append(self.pins["C"] >> 12 & 1); self.le_clocks += le
            if was and not le:
                if self.le_clocks: self.events.append((self.le_clocks, tuple(self.le_bits)))
                self.le_clocks = 0; self.le_bits = []
        on = [n for n, (q, b) in enumerate((("C",15),("C",14),("B",5),("B",4),("B",3),("B",2),("D",3),("D",2))) if self.pins[q] >> b & 1]
        self.rows |= set(on)
    def call(self, addr, *args, limit=20_000_000):
        u = self.u
        for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args): u.reg_write(r, v)
        u.reg_write(UC_ARM_REG_SP, 0x20003C00); u.reg_write(UC_ARM_REG_LR, STOP | 1)
        u.emu_start(addr | 1, STOP, count=limit)
        assert u.reg_read(UC_ARM_REG_PC) & ~1 == STOP, "did not return"

def decode(events):
    """Driver commands: LE pulse length in clocks, and the last 16 bits: what one driver holds."""
    out = []
    for n, bits in events:
        w = (int("".join(map(str, bits[-16:])), 2),) if len(bits) >= 16 else None
        out.append((n, w if n in (1, 11) else None))
    return out

ok = True
def check(name, good, detail=""):
    global ok; ok &= bool(good); print("PASS" if good else "FAIL", name, detail)

# ---- stock
s = Machine(open(stock, "rb").read())
s.u.mem_write(0x20000000, struct.pack("<II3H", 1, 0xA108, 0x12BC, 0x92BC, 0xD2BC))
s.u.mem_write(0x20001298 + 0x19, b"\x04")                 # brightness level 4 = 0x90
s.u.mem_write(0x20000764 + 2, b"\x06")                    # Caps and Scroll on
s.call(0x58E8); s.call(0x6F00)                            # status LEDs, then brightness to frame
buf = struct.unpack("<384H", s.u.mem_read(0x2000039A, 768))
lit = sorted({(i // 48, i % 48 // 3, i % 3, v) for i, v in enumerate(buf) if v})
print("stock lights (row, channel, chip, value):", [(r, c, k, hex(v)) for r, c, k, v in lit])
check("stock Caps/Scroll are rows 4/5, channel 13, all chips",
      {(r, c, k) for r, c, k, _ in lit} == {(r, 13, k) for r in (4, 5) for k in range(3)})
frame = bytes(s.u.mem_read(0x2000039A, 768))
s.reset(); s.call(0x70E8); boot = decode(s.events)        # configuration
s.u.mem_write(0x20000218, b"\0\4"); s.u.mem_write(0x20000000, b"\0"); s.u.mem_write(0x2000039A, frame)
# Stock leaves LE high after the 16th channel; the latch command that always follows ends it.
s.reset(); s.call(0x70E8); s.call(0x8AC0, 3); sframe = decode(s.events); slatch = sframe[-1:]
s.regs.clear(); s.call(0x6F60); sregs = {a: v for a, v in s.regs.items() if a >> 12 == 0x4006F}

# ---- ours
sym = {l.split()[-1]: int(l.split()[0], 16) for l in subprocess.check_output([nm, elf], text=True).splitlines() if len(l.split()) == 3}
q = Machine(open(binf, "rb").read())
data, start, end = sym["__textdata_base__"], sym["__data_base__"], sym["__data_end__"]
img = open(binf, "rb").read(); q.u.mem_write(start, img[data - 0x3200:data - 0x3200 + end - start])
q.vt = []
def stub(u, addr, size, _):
    if addr == sym["chVTDoSetI"] & ~1: q.vt.append(u.reg_read(UC_ARM_REG_R2)); u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
q.u.hook_add(UC_HOOK_CODE, stub)
q.call(sym["lock_leds_start"]); ours = decode(q.events)
q.u.mem_write(0x20003000, bytes(32)); q.reset(); q.call(q.vt[-1], 0x20003000, 0);
tick = decode(q.events)
check("each tick latches, then resends the same frame", tick[0][0] == 3 and [w for n, w in tick[1:]] == [w for n, w in ours if n == 1])
print("stock config:", boot[:3]); print("ours:        ", ours[:3])
cfg = lambda ev: [w for n, w in ev if n == 11]
check("configuration words match stock", cfg(ours) == cfg(boot) and cfg(ours))
check("command pulse lengths match stock", [n for n, _ in ours[:3]] == [n for n, _ in boot[:3]], str([n for n, _ in ours[:3]]))
of = [w for n, w in ours if n == 1]; sf = [w for n, w in sframe if n == 1]
print("stock frame:", [i for i, w in enumerate(sf) if any(w)], "ours:", [(i, tuple(map(hex, w))) for i, w in enumerate(of) if any(w)])
check("16 channel writes, same channel lit as stock row 4", len(of) == len(sf) == 16 and [bool(any(w)) for w in of] == [bool(any(w)) for w in sf])
check("frame is latched like stock", ours[-1][0] == slatch[0][0] == 3)
bright = {v for *_, v in lit}
check("average brightness equals stock", all(abs(v / 4 - w) <= 1 for v in bright for w in max(of)), f"{sorted(map(hex, bright))}/4 vs {hex(max(of)[0])}")
g = 0x4006F000
check("PWM clock timer matches stock", all(q.regs.get(g + o) == sregs.get(g + o) for o in (0x84, 0x88, 0x90)) and q.regs[g + 0x40] & 7 == sregs[g + 0x40] & 7 and q.regs[g + 0x10] & 1)
check("driver power on, no row on yet", not q.pins["C"] >> 11 & 1 and not q.rows)
check("PC10 is timer output", q.regs[0x40022020 + 0x14] >> 8 & 15 == 4)
for caps in (0, 1):
    for scr in (0, 1):
        q.call(sym["lock_leds_set"], caps, scr); seen = set()
        for _ in range(4):
            q.reset(); q.call(q.vt[-1], 0x20003000, 0)
            on = {n for n, (p, b) in enumerate((("C",15),("C",14),("B",5),("B",4),("B",3),("B",2),("D",3),("D",2))) if q.pins[p] >> b & 1}
            assert len(on) <= 1; seen |= on
        check(f"caps={caps} scroll={scr} lights rows", seen == ({4} if caps else set()) | ({5} if scr else set()), str(sorted(seen)))
if "lock_leds_test" in sym:      # only linked into the safe keymap
    good = True
    for row in range(8):
        for ch in (0, 7, 13, 15):
            q.call(sym["lock_leds_test"], row, 1 << ch)
            for _ in range(2): q.reset(); q.call(q.vt[-1], 0x20003000, 0)
            on = [n for n, (p, b) in enumerate((("C",15),("C",14),("B",5),("B",4),("B",3),("B",2),("D",3),("D",2))) if q.pins[p] >> b & 1]
            w = [w[0] for n, w in decode(q.events) if n == 1]
            good &= on == [row] and [15 - i for i, v in enumerate(w) if v] == [ch]
    check("test mode lights exactly the requested row and channel", good)
    q.call(sym["lock_leds_test"], 0xFF, 0)
print("ALL PASS" if ok else "SOME FAILED"); sys.exit(not ok)
