#!/usr/bin/env python3
# Copyright 2026 Igor Klochko
# SPDX-License-Identifier: GPL-3.0-or-later
# Encoding key and parts of the protocol are from pok3rtool (GPL-3.0-or-later),
# https://github.com/pok3r-custom/pok3rtool
"""Linux flasher for the Ducky One 2 TKL non-backlit (04d9:0295, bootloader 04d9:1295).

Protocol taken from the official V1.00.07 updater, the stock firmware and pok3rtool.
Standard library only; talks to /dev/hidraw*.

  check FILE           offline: validate an image, never opens the keyboard
  info                 read-only queries
  enter-bootloader     reboot the keyboard into its bootloader
  exit-bootloader      reboot from the bootloader into the installed firmware
  dip-info             read-only: DIP switch positions, only from a QMK build that answers DIPINFO
  flash FILE           ERASES and rewrites the firmware
"""
import argparse, glob, hashlib, os, select, signal, struct, sys, time, zlib

APP_ID, BOOT_ID, QMK_ID = (0x04D9, 0x0295), (0x04D9, 0x1295), (0x445B, 0x0295)
APP_BASE, PAGE = 0x3200, 0x200
CHUNK = 52
RAM_END = 0x20003FE0
# Block the stock application holds at 0x3bf8. Without it the bootloader's sum and CRC read 0.
MARKER_OFFSET, MARKER = 0x3BF8 - APP_BASE, bytes.fromhex("000004040100003404000200")
STOCK_SHA = {"a9326e9246a0d5edb79738c63b4c053b51e03bd45951c8b2ef538e574fd483bd": "stock V1.00.07 US",
             "2b46f04af7f672401a9b7e5ebc7be653748900ce440b46f852c5725cca3fba57": "stock V1.00.07 EU"}
XOR_KEY = (0xE7C29474, 0x79084B10, 0x53D54B0D, 0xFC1E8F32, 0x48E81A9B, 0x773C808E, 0xB7483552,
           0xD9CB8C76, 0x2A8C8BC6, 0x0967ADA8, 0xD4520F5C, 0xD0C3279D, 0xEAC091C5)


def version_page(text):
    """The 180-byte block at 0x3000, as the official updater writes it. Not encoded."""
    page = bytearray(b"\xff" * 180)
    page[0:30] = struct.pack("<I", 26) + text.encode("utf-16le").ljust(26, b"\0")
    struct.pack_into("<10I", page, 0x78, 0x100004, 0x10007, 0xE0, 0xEFFFFFFF, 1, 0, 0x29504D9, *[0xFFFFFFFF] * 3)
    page[0xB0:] = bytes.fromhex("a55a1c00")
    return bytes(page)


class FlashError(Exception):
    pass


class NoAnswer(FlashError):
    """Command rejected or not answered."""


# ---------------------------------------------------------------- images

def xor_crypt(data):
    assert len(data) % 4 == 0
    return b"".join(struct.pack("<I", w ^ XOR_KEY[i % 13])
                    for i, (w,) in enumerate(struct.iter_unpack("<I", data)))


def checksum(data):
    return sum(w for (w,) in struct.iter_unpack("<I", data)) & 0xFFFFFFFF


class Image:
    def __init__(self, path):
        with open(path, "rb") as f:
            raw = f.read()
        self.path, self.sha = path, hashlib.sha256(raw).hexdigest()
        self.stock = STOCK_SHA.get(self.sha)
        if len(raw) < 0x400 or len(raw) > 0xC000:
            raise FlashError(f"implausible image size: {len(raw)} bytes")
        self.data = raw + b"\xff" * (-len(raw) % 4)
        v = struct.unpack_from("<48I", raw)
        if not 0x20000000 < v[0] <= RAM_END or v[0] % 8:
            raise FlashError(f"bad initial stack pointer {v[0]:#x}")
        for i, x in enumerate(v[1:], 1):
            if x in (0, 0xFFFFFFFF) and i not in (1, 2, 3):
                continue
            if not x & 1 or not APP_BASE + 0xC0 <= x < APP_BASE + len(raw):
                raise FlashError(f"vector {i} = {x:#x} is outside the image; "
                                 "not built for address 0x3200?")
        if raw[MARKER_OFFSET:MARKER_OFFSET + len(MARKER)] != MARKER:
            raise FlashError("the bootloader's marker at 0x3bf8 is missing; it could not verify this image")
        if not self.stock and b"D\0u\0c\0k\0y\0" not in raw:
            raise FlashError("neither a known stock image nor a build of this keyboard")
        self.info = version_page("V1.00.07" if self.stock else "V0.01.00")

    def describe(self):
        kind = self.stock or "custom (QMK) build"
        return f"{self.path}\n  {kind}, {len(self.data)} bytes\n  SHA-256 {self.sha}"


# ---------------------------------------------------------------- transport

def find_hidraw(ids, prefix=b"\x06\x00\xff"):
    """hidraw nodes with one of the given IDs whose report descriptor starts with `prefix`."""
    out = []
    for d in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            with open(d + "/device/uevent") as f:
                hid = next(l for l in f if l.startswith("HID_ID=")).strip().split("=")[1]
            with open(d + "/device/report_descriptor", "rb") as f:
                desc = f.read()
        except (OSError, StopIteration):
            continue
        dev = tuple(int(x, 16) for x in hid.split(":")[1:])
        if dev in ids and desc.startswith(prefix):
            out.append((dev, "/dev/" + os.path.basename(d)))
    return out


class Hidraw:
    def __init__(self, path, size=64):
        self.size = size
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except PermissionError:
            raise FlashError(f"no permission to open {path}; install the udev rule or run with sudo")

    def send(self, pkt):
        try:
            n = os.write(self.fd, b"\0" + pkt.ljust(self.size, b"\0"))
        except OSError as e:
            raise FlashError(f"USB write failed: {e.strerror}")
        if n != self.size + 1:
            raise FlashError("short USB write")

    def recv(self, timeout):
        try:
            if not select.select([self.fd], [], [], timeout)[0]:
                return None
            return os.read(self.fd, self.size)
        except OSError as e:
            raise FlashError(f"USB read failed: {e.strerror}")

    def close(self):
        os.close(self.fd)


# ---------------------------------------------------------------- protocol

class Ducky:
    def __init__(self, transport):
        self.t = transport

    def command(self, cmd, sub=0, data=b"", timeout=1.0):
        while self.t.recv(0) is not None:   # drop stale replies
            pass
        self.t.send(struct.pack("<BBH", cmd, sub, 0) + data)
        r = self.t.recv(timeout)
        if r is None:
            raise NoAnswer(f"no reply to command {cmd:#x}/{sub:#x}")
        if len(r) != 64:
            raise FlashError(f"unexpected reply length {len(r)}")
        if r[:2] == b"\xff\xaa":
            raise NoAnswer(f"keyboard rejected command {cmd:#x}/{sub:#x}")
        return r

    def query(self, cmd, sub=0, data=b"", timeout=1.0):
        r = self.command(cmd, sub, data, timeout)
        if r[:2] != bytes((cmd, sub)):
            raise FlashError(f"reply {r[:4].hex()} does not match command {cmd:#x}/{sub:#x}")
        return r[4:]

    def in_bootloader(self):
        mode = self.query(0x12, 2)[0]
        if mode not in (0, 1):
            raise FlashError(f"unknown mode {mode}")
        return mode == 0

    def boot_info(self):
        r = self.query(0x12, 0)
        vid, pid = struct.unpack_from("<HH", r, 8)
        unit, count, offset = struct.unpack_from("<HHH", r, 0x20)
        return {"vid": vid, "pid": pid, "erase_size": unit * count, "app_offset": offset,
                "model": r[0x26:0x30].split(b"\0")[0].decode("ascii", "replace"),
                "raw": r[:0x34]}

    def version_page(self, n=180):
        return b"".join(self.query(0x12, 0x20 + i) for i in range((n + 59) // 60))[:n]

    def reset(self, bootloader):
        self.t.send(struct.pack("<BBH", 0x11, 0 if bootloader else 1, 0))

    def erase(self, size):
        self.command(0x1D, 0, struct.pack("<II", 0, size), timeout=size / 10240 + 10)

    def set_address(self, addr):
        self.command(0x1E, 1, struct.pack("<I", addr))
        got, = struct.unpack_from("<I", self.command(0x1E, 0, b"\xff" * 4), 4)
        if got != addr:
            raise FlashError(f"address is {got:#x}, expected {addr:#x}")

    def write(self, addr, data, progress=None):
        self.set_address(addr)
        for p in range(0, len(data), CHUNK):
            part = data[p:p + CHUNK]
            end, = struct.unpack_from("<I", self.command(0x1F, len(part), part), 4)
            if end != addr + p + len(part):
                raise FlashError(f"write ended at {end:#x}, expected {addr + p + len(part):#x}")
            if progress:
                progress(p + len(part), len(data))

    def verify(self, addr, data):
        """Returns False if only the checksum could be tested. The official updater never asks
        for the CRC, so a bootloader without that command must not count as a failure."""
        arg = struct.pack("<II", addr, len(data))
        for sub, name, want in ((1, "checksum", checksum(data)), (2, "CRC", zlib.crc32(data))):
            try:
                r = self.command(0x1D, sub, arg, timeout=3)
            except NoAnswer:
                if sub == 1:
                    raise
                return False
            if r[:2] != bytes((0x1D, sub)):
                raise FlashError(f"unexpected reply {r[:8].hex()} to the {name} query")
            got, = struct.unpack_from("<I", r, 4)
            if got != want:
                raise FlashError(f"{name} mismatch: {got:#010x}, expected {want:#010x}")
        return True


def check_boot_info(i, image=None):
    """Refuse anything that is not exactly the expected bootloader. Runs before any erase."""
    if (i["vid"], i["pid"]) != BOOT_ID:
        raise FlashError(f"bootloader reports {i['vid']:04x}:{i['pid']:04x}, expected 04d9:1295")
    if i["app_offset"] != PAGE:
        raise FlashError(f"application offset {i['app_offset']:#x}, expected {PAGE:#x}")
    if not 0x7A00 <= i["erase_size"] <= 0x1D000 or i["erase_size"] % PAGE:
        raise FlashError(f"implausible flash size {i['erase_size']:#x}")
    if image and PAGE + len(image.data) > i["erase_size"]:
        raise FlashError("image does not fit")


def program(dev, image, log=print, attempts=3, sleep=time.sleep):
    if not dev.in_bootloader():
        raise FlashError("not in bootloader")
    info = dev.boot_info()
    check_boot_info(info, image)
    wire = xor_crypt(image.data)     # the bootloader stores firmware decrypted
    for n in range(1, attempts + 1):
        try:
            log(f"Erasing (attempt {n} of {attempts})...")
            dev.erase(info["erase_size"])
            sleep(0.2)
            log("Writing firmware...")
            dev.write(info["app_offset"], wire, lambda a, b: log(f"  {100 * a // b}%")
                      if a == b or a // CHUNK % 100 == 0 else None)
            if not dev.verify(info["app_offset"], wire):
                log("  (CRC not supported; checksum matched)")
            log("Firmware verified. Writing version page...")
            sleep(0.1)
            dev.write(0, image.info)  # last, so an interrupted flash is never marked complete
            if dev.version_page(len(image.info)) != image.info:
                raise FlashError("version page read back wrong")
            log("Version page verified.")
            return
        except FlashError as e:
            log(f"  failed: {e}")
            if n == attempts:
                raise FlashError("flashing failed. The keyboard is still in its bootloader. DO NOT "
                                 "UNPLUG IT; run the same command again.") from e
            sleep(1)


# ---------------------------------------------------------------- command line

def open_one(ids):
    found = find_hidraw(ids)
    if len(found) != 1:
        names = ", ".join(f"{v:04x}:{p:04x}" for v, p in ids)
        raise FlashError(f"expected exactly one keyboard ({names}), found {len(found)}. "
                         "If it runs QMK, press Fn+Esc or replug it while holding Esc.")
    return found[0][0], Hidraw(found[0][1])


def wait_for(ids, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if find_hidraw(ids):
            time.sleep(0.5)
            return open_one(ids)
        time.sleep(0.25)
    raise FlashError("keyboard did not reappear")


def wait_for_press(seconds=60, sleep=time.sleep):
    """Bootloader entry by hand, for QMK builds without raw HID. Nothing is erased if it fails."""
    if not find_hidraw([BOOT_ID]):
        print(f"\nNow press Fn+Esc on the Ducky (waiting {seconds} s). If nothing happens, unplug it and"
              "\nplug it back in while holding Esc.", flush=True)
    for _ in range(seconds * 4):
        if find_hidraw([BOOT_ID]):
            sleep(0.5)
            print("Bootloader found.")
            return open_one([BOOT_ID])[1]
        sleep(0.25)
    raise FlashError("the bootloader did not appear. Nothing was erased.")


def confirm(word, message):
    print(message)
    if not sys.stdin.isatty() or input(f'Type {word} to continue: ') != word:
        raise FlashError("cancelled, nothing was changed")


def to_bootloader():
    """Open the bootloader. Stock firmware and QMK builds with our raw HID command are rebooted
    into it; for other QMK builds, wait for Fn+Esc."""
    qmk = find_hidraw([QMK_ID], b"\x06\x60\xff")
    if qmk and not find_hidraw([APP_ID, BOOT_ID]):
        t = Hidraw(qmk[0][1], 32)
        t.send(b"BOOTLOADER")
        t.close()
        return wait_for([BOOT_ID])[1]
    if not find_hidraw([APP_ID, BOOT_ID]) and find_hidraw([QMK_ID], b""):
        return wait_for_press()  # QMK without raw HID
    ident, t = open_one([APP_ID, BOOT_ID])
    if ident == BOOT_ID:
        return t
    dev = Ducky(t)
    if not dev.in_bootloader():
        check_boot_info(dev.boot_info())
        dev.reset(bootloader=True)
        t.close()
        return wait_for([BOOT_ID])[1]
    return t


def show(dev, ident):
    i = dev.boot_info()
    page = dev.version_page()
    n = min(struct.unpack_from("<I", page)[0], 60)
    print(f"USB ID        {ident[0]:04x}:{ident[1]:04x}")
    print(f"Mode          {'bootloader' if dev.in_bootloader() else 'application'}")
    print(f"Version       {page[4:4 + n // 2 * 2].decode('utf-16le', 'replace').rstrip(chr(0))!r}")
    print(f"Bootloader ID {i['vid']:04x}:{i['pid']:04x}  model {i['model']!r}")
    print(f"App offset    {i['app_offset']:#x}   erase size {i['erase_size']:#x}")
    print(f"Raw info      {i['raw'].hex()}\nRaw version   {page.hex()}")
    try:
        check_boot_info(i)
        print("Checks        OK, matches what the flasher expects")
    except FlashError as e:
        print(f"Checks        FAILED: {e}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for c in ("info", "enter-bootloader", "exit-bootloader", "dip-info"):
        sp.add_parser(c)
    sp.add_parser("check").add_argument("file")
    fp = sp.add_parser("flash")
    fp.add_argument("file")
    fp.add_argument("--press", action="store_true",
                    help="always wait for Fn+Esc instead of rebooting the keyboard from here")
    a = ap.parse_args()
    if a.cmd == "check":
        print(Image(a.file).describe() + "\n  OK (offline checks only)")
    elif a.cmd == "info":
        ident, t = open_one([APP_ID, BOOT_ID])
        show(Ducky(t), ident)
    elif a.cmd == "dip-info":
        found = find_hidraw([QMK_ID], b"\x06\x60\xff")
        if len(found) != 1:
            raise FlashError("no QMK build with raw HID found")
        t = Hidraw(found[0][1], 32)
        t.send(b"DIPINFO")
        r = t.recv(2)
        if not r or r[:7] != b"DIPINFO":
            raise FlashError("no answer; this build has no DIP switch support")
        for i in range(4):
            print(f"Switch {i + 1}: {'ON' if r[8] >> i & 1 else 'off'}")
        print("Fn key:  ", ("Fn", "Right Ctrl", "Right Win", "Right Alt", "Left Alt", "Left Win",
                            "Left Ctrl", "none")[r[8] & 7])
        print("Rollover:", "N-key" if r[9] else "6-key")
    elif a.cmd == "enter-bootloader":
        confirm("REBOOT", "The keyboard will stop typing until it leaves the bootloader.")
        show(Ducky(to_bootloader()), BOOT_ID)
    elif a.cmd == "exit-bootloader":
        _, t = open_one([BOOT_ID])
        Ducky(t).reset(bootloader=False)
    elif a.cmd == "flash":
        image = Image(a.file)
        print(image.describe())
        confirm("FLASH", "\nThis ERASES the keyboard's firmware. A bad image can leave it unusable without an"
                "\nSWD adapter. Use a second keyboard, and do not unplug or suspend while it runs.")
        dev = Ducky(wait_for_press() if a.press else to_bootloader())
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C must not stop it half-way
        program(dev, image)
        dev.reset(bootloader=False)
        print("Done. The keyboard is restarting.")


def cli():
    try:
        main()
    except FlashError as e:
        sys.exit(f"error: {e}")
    except OSError as e:
        sys.exit(f"error: {e}")
    except KeyboardInterrupt:
        sys.exit("\ninterrupted")


if __name__ == "__main__":
    cli()
