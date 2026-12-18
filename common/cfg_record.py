#!/usr/bin/env python3
"""cfg_record.py: build / decode the settings record (CONFIG.md) as one 4 KB flash sector image.

  cfg_record.py gen OUT [--sfx-vol N] [--music-vol N]   # N = 0..15, omitted = unset (build default)
  cfg_record.py show FILE                                # decode a sector image (e.g. a flash read-back)
"""
import argparse
import struct
import sys
import zlib

MAGIC = 0x46434847          # "GHCF"
VERSION = 1
REC_SIZE = 16
SECTOR = 4096
UNSET = 0xFF
VOL_MAX = 15
ERASED = b"\xff"


def record(sfx, music):
    body = struct.pack("<IBBBB4s", MAGIC, VERSION, REC_SIZE, sfx, music, ERASED * 4)
    return body + struct.pack("<I", zlib.crc32(body))


def vol(s):
    v = int(s, 0)
    if not 0 <= v <= VOL_MAX:
        raise argparse.ArgumentTypeError("volume must be 0..%d" % VOL_MAX)
    return v


def gen(a):
    rec = record(UNSET if a.sfx_vol is None else a.sfx_vol, UNSET if a.music_vol is None else a.music_vol)
    open(a.out, "wb").write(rec + ERASED * (SECTOR - len(rec)))
    print("%s: sfx_vol %s music_vol %s, CRC %08X" % (a.out, a.sfx_vol, a.music_vol, struct.unpack("<I", rec[-4:])[0]))
    return 0


def show(a):
    d = open(a.file, "rb").read(SECTOR)
    magic, ver, size, sfx, music = struct.unpack("<IBBBB", d[:8])
    if magic != MAGIC or ver < VERSION or size < REC_SIZE:
        print("no record (magic %08X version %d size %d): build defaults" % (magic, ver, size))
        return 1
    ok = zlib.crc32(d[:size - 4]) == struct.unpack("<I", d[size - 4:size])[0]
    print("version %d size %d sfx_vol %s music_vol %s CRC %s" % (ver, size, "unset" if sfx == UNSET else sfx,
                                                              "unset" if music == UNSET else music,
                                                              "OK" if ok else "BAD (build defaults)"))
    return 0 if ok else 1


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)
    g = s.add_parser("gen")
    g.add_argument("out")
    g.add_argument("--sfx-vol", type=vol)
    g.add_argument("--music-vol", type=vol)
    h = s.add_parser("show")
    h.add_argument("file")
    a = p.parse_args()
    return gen(a) if a.cmd == "gen" else show(a)


if __name__ == "__main__":
    sys.exit(main())
