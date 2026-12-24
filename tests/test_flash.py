#!/usr/bin/env python3
# Copyright 2026 Igor Klochko
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests ducky_flash.py against a simulated bootloader. Never opens a real device.

Runs without any Ducky files. To also compare with Ducky's own data, set
DUCKY_UPDATER=/path/to/One2_TKL_NL_V1.00.07_295.exe
"""
import hashlib, os, struct, subprocess, sys, tempfile, unittest, zlib
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import ducky_flash as D
import extract_fw

UPDATER = os.environ.get("DUCKY_UPDATER")
TMP = tempfile.TemporaryDirectory()

def fake_qmk(size=27004):
    """An image that passes the offline checks: vectors, marker and USB manufacturer string."""
    b = bytearray((i * 37 + (i >> 8)) & 0xFF for i in range(size))
    struct.pack_into("<48I", b, 0, 0x20000400, *[D.APP_BASE + 0x1001] * 47)
    b[D.MARKER_OFFSET:D.MARKER_OFFSET + len(D.MARKER)] = D.MARKER
    b[0x3000:0x300A] = "Ducky".encode("utf-16le")
    return bytes(b)

def save(name, data):
    p = os.path.join(TMP.name, name)
    with open(p, "wb") as f: f.write(data)
    return p

QMK = save("qmk", fake_qmk())
STOCK = {}
if UPDATER:
    with open(UPDATER, "rb") as f: RAW = f.read()
    STOCK = {n: (save(n, fw), info) for n, fw, info in extract_fw.images(RAW)}

def _forbidden(*a, **k): raise AssertionError("test tried to open a real device")
D.Hidraw.__init__ = _forbidden
SIZE = 0x10000

class Sim:
    """Bootloader model. Flash address 0 here is 0x3000 on the chip. Stores wire bytes."""
    def __init__(self, vid=0x4D9, pid=0x1295, offset=0x200, size=SIZE, boot=True, fault=None):
        self.v = (vid, pid, offset, size); self.boot = boot; self.fault = fault or (lambda *a: None)
        self.mem = bytearray(b"\x5A" * SIZE); self.addr = 0; self.q = []; self.log = []; self.n = 0
    def recv(self, timeout): return self.q.pop(0) if self.q else None
    def reply(self, c, s, d=b""): self.q.append((struct.pack("<BBH", c, s, 0) + d).ljust(64, b"\0"))
    def send(self, p):
        p = p.ljust(64, b"\0"); c, s = p[0], p[1]; d = p[4:]; self.n += 1
        self.log.append((c, s, self.addr))
        f = self.fault(self, c, s, d)
        if f == "drop": return
        if f == "reject": self.q.append(b"\xff\xaa".ljust(64, b"\0")); return
        if c == 0x12 and s == 0:
            vid, pid, off, size = self.v
            r = bytearray(0x34); struct.pack_into("<HH", r, 8, vid, pid)
            struct.pack_into("<HHH", r, 0x20, 0x200, size // 0x200, off); r[0x26:0x2a] = b"SIM\0"
            self.reply(c, s, bytes(r))
        elif c == 0x12 and s == 2: self.reply(c, s, bytes([0 if self.boot else 1]))
        elif c == 0x12 and s >= 0x20: o = (s - 0x20) * 60; self.reply(c, s, bytes(self.mem[o:o + 60]))
        elif c == 0x1D and s == 0:
            a, n = struct.unpack_from("<II", d); self.mem[a:a + n] = b"\xff" * n; self.reply(c, s)
        elif c == 0x1D:
            a, n = struct.unpack_from("<II", d); x = bytes(self.mem[a:a + n])
            m = 0x200 + D.MARKER_OFFSET
            app = D.xor_crypt(bytes(self.mem[0x200:m + 12]))    # real one stores it decrypted
            ok = app[-12:-8] == D.MARKER[:4] and app[-8] == 1
            self.reply(c, s, struct.pack("<I", 0 if not ok else D.checksum(x) if s == 1 else zlib.crc32(x)))
        elif c == 0x1E:
            if s == 1: self.addr, = struct.unpack_from("<I", d)
            self.reply(c, s, struct.pack("<I", self.addr))
        elif c == 0x1F:
            x = bytearray(d[:s])
            if f == "corrupt": x[0] ^= 1
            if any(b != 0xFF for b in self.mem[self.addr:self.addr + s]): raise AssertionError("write to unerased flash")
            self.mem[self.addr:self.addr + s] = x; self.addr += s
            self.reply(0x1E, 2, struct.pack("<I", self.addr))
        else: self.q.append(b"\xff\xaa".ljust(64, b"\0"))

def go(sim, path=QMK):
    out = []; img = D.Image(path)
    D.program(D.Ducky(sim), img, log=out.append, sleep=lambda s: None); return img, out
def erased(sim): return any(c == 0x1D and s == 0 for c, s, _ in sim.log)

class T(unittest.TestCase):
    def ok(self, sim, img):
        self.assertEqual(D.xor_crypt(bytes(sim.mem[0x200:0x200 + len(img.data)])), img.data)
        self.assertEqual(bytes(sim.mem[:180]), img.info)
        self.assertEqual(set(sim.mem[0x200 + len(img.data):]), {0xFF})
    def test_flash_all_images(self):
        for p in (QMK, save("odd", fake_qmk(27001)), *(p for p, _ in STOCK.values())):
            with self.subTest(p): s = Sim(); self.ok(s, go(s, p)[0])
    @unittest.skipUnless(UPDATER, "DUCKY_UPDATER not set")
    def test_matches_official_updater(self):
        """Extracted images are the known ones, and we send exactly the bytes Ducky's updater holds."""
        self.assertEqual({D.Image(p).stock for p, _ in STOCK.values()}, set(D.STOCK_SHA.values()))
        pos = 0x2D7A00
        for name, (p, info) in STOCK.items():
            with self.subTest(name):
                s = Sim(); img, _ = go(s, p); n = len(img.data); wire = bytes(s.mem[0x200:0x200 + n])
                self.assertEqual(extract_fw.decode(RAW[pos:pos + n]), wire)
                pos += n + len(info)
                self.assertEqual(bytes(s.mem[:180]), info)
    def test_version_page(self):
        self.assertEqual(hashlib.sha256(D.version_page("V1.00.07")).hexdigest(),
                         "8f51b2b9fce2d992506367d16e7cfc3ce42d14c5d0e14eef0b93f57adf0b5f6f")
    def test_wait_for_press(self):
        saved = D.find_hidraw, D.open_one; polls = []
        try:
            D.open_one = lambda ids: (ids[0], "opened")
            D.find_hidraw = lambda ids, prefix=b"": polls.append(1) or (["x"] if len(polls) > 5 else [])
            self.assertEqual(D.wait_for_press(sleep=lambda s: None), "opened")
            D.find_hidraw = lambda ids, prefix=b"": []
            with self.assertRaisesRegex(D.FlashError, "Nothing was erased"): D.wait_for_press(sleep=lambda s: None)
        finally: D.find_hidraw, D.open_one = saved
    def test_version_page_written_last(self):
        s = Sim(); go(s); w = [a for c, _, a in s.log if c == 0x1F]
        first = w.index(0); self.assertTrue(all(a >= 0x200 for a in w[:first])); self.assertTrue(all(a < 0x200 for a in w[first:]))
    def test_wrong_devices_never_erased(self):
        for kw in ({"pid": 0x1304}, {"vid": 0x1234}, {"offset": 0x400}, {"size": 0x4000}, {"size": 0x40000}, {"boot": False}):
            with self.subTest(kw): 
                s = Sim(**kw)
                with self.assertRaises(D.FlashError): go(s)
                self.assertFalse(erased(s))
    def test_transient_faults_recover(self):
        for kind in ("drop", "reject", "corrupt"):
            with self.subTest(kind):
                hit = []
                def f(sim, c, s, d, kind=kind):
                    if c == 0x1F and sim.addr > 0x2000 and not hit: hit.append(1); return kind
                s = Sim(fault=f); img, out = go(s); self.ok(s, img); self.assertTrue(any("failed" in x for x in out))
    def test_bad_version_page_recovers(self):
        hit = []
        def f(sim, c, s, d):
            if c == 0x1F and sim.addr < 0x200 and not hit: hit.append(1); return "corrupt"
        s = Sim(fault=f); self.ok(s, go(s)[0])
    def test_permanent_fault_stays_in_bootloader(self):
        s = Sim(fault=lambda sim, c, s, d: "drop" if c == 0x1F and sim.addr > 0x3000 else None)
        with self.assertRaisesRegex(D.FlashError, "DO NOT UNPLUG"): go(s)
        self.assertEqual(set(s.mem[:0x200]), {0xFF})      # never marked valid
        self.assertFalse(any(c == 0x11 for c, _, _ in s.log))  # never told to boot it
    def test_missing_crc_command_is_ok(self):
        for kind in ("reject", "drop"):
            s = Sim(fault=lambda sim, c, s, d, k=kind: k if (c, s) == (0x1D, 2) else None)
            img, out = go(s); self.ok(s, img); self.assertFalse(any("failed" in x for x in out))
    def test_missing_checksum_is_fatal(self):
        s = Sim(fault=lambda sim, c, s, d: "reject" if (c, s) == (0x1D, 1) else None)
        with self.assertRaises(D.FlashError): go(s)
        self.assertEqual(set(s.mem[:0x200]), {0xFF})
    def test_unplugged(self):
        def f(sim, c, s, d):
            if c == 0x1F and sim.addr > 0x3000: raise D.FlashError("USB write failed: No such device")
        with self.assertRaisesRegex(D.FlashError, "run the same command again"): go(Sim(fault=f))
    def test_missing_marker_reads_zero(self):
        """Reproduces the failure seen on the real keyboard with the first QMK build."""
        img = D.Image(QMK); img.data = img.data[:D.MARKER_OFFSET] + b"\0" * 12 + img.data[D.MARKER_OFFSET + 12:]
        s = Sim(); out = []
        with self.assertRaises(D.FlashError): D.program(D.Ducky(s), img, log=out.append, sleep=lambda s: None)
        self.assertTrue(any("checksum mismatch: 0x00000000" in x for x in out)); self.assertEqual(set(s.mem[:0x200]), {0xFF})
    def test_stale_reply_ignored(self):
        s = Sim(); s.q.append(b"\x99" * 64); self.ok(s, go(s)[0])
    def test_bad_images_rejected(self):
        good = fake_qmk()
        bad = {"empty": b"", "random": bytes(range(256)) * 90, "no marker": good[:D.MARKER_OFFSET] + b"\0" * 12 + good[D.MARKER_OFFSET + 12:], "truncated": good[:0x2000], "huge": good + b"\0" * 0x10000,
               "linked for another address": struct.pack("<48I", *[x + 0x10000 if i else x for i, x in enumerate(struct.unpack_from("<48I", good))]) + good[192:],
               "other keyboard": good.replace("Ducky".encode("utf-16le"), b"\0" * 10)}
        for n, b in bad.items():
            with self.subTest(n), tempfile.TemporaryDirectory() as t:
                open(t + "/x", "wb").write(b)
                with self.assertRaises(D.FlashError): D.Image(t + "/x")
    def test_cli_refuses_without_confirmation(self):
        for a in (["flash", QMK], ["enter-bootloader"]):
            r = subprocess.run([sys.executable, "-I", ROOT + "/ducky_flash.py", *a], stdin=subprocess.DEVNULL, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0); self.assertIn("cancelled", r.stderr)
if __name__ == "__main__": unittest.main(verbosity=2, warnings="ignore")
