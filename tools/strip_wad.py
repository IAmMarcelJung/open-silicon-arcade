#!/usr/bin/env python3
"""
strip_wad.py — shrink a Doom IWAD by dropping lumps the greyhound_v1 port never
uses, so the firmware + WAD image fits the board's 4 MB SPI flash.

The port has no sound and no music (i_sound.c and riscv/s_sound.c are no-ops),
so all sound, music, and MIDI-instrument lumps are dead weight and safe to drop:

    DS*       digital sound effects (DMX format)
    DP*       PC-speaker sound effects
    D_*       music (MUS format)
    GENMIDI   OPL2 instrument table
    DMXGUS*   Gravis UltraSound patch maps

DEMO1..DEMO3 are KEPT: the attract/title loop calls W_GetNumForName("demo1")
and would I_Error fatally if they were missing — and the demo loop is exactly
what we rely on to show the game running with no input.

The demos' version byte is bumped 109 -> 110: the engine (linuxdoom 1.10)
rejects v1.9 demos ("Demo is from a different game version"), although 1.10 is
the 1.9 game code; without this the attract loop never shows gameplay.

Everything else (graphics, sprites, flats, textures, maps, palettes, markers)
is kept byte-for-byte. Zero-length marker lumps are preserved.

Usage:
    python3 tools/strip_wad.py doom1.wad doom1-min.wad
    python3 tools/strip_wad.py --keep DSPISTOL,DSSHOTGN doom1.wad doom1-snd.wad   # SOUND=1: keep these lumps
"""

import struct
import sys

# Lumps to drop. Prefix matches use startswith on the uppercased lump name;
# exact matches use the full name.
DROP_PREFIXES = ("DS", "DP", "D_", "DMXGUS")
DROP_EXACT = ("GENMIDI",)

DEMO_PREFIX = "DEMO"
DEMO_VERSION_FROM = 109
DEMO_VERSION_TO = 110   # engine VERSION (doomdef.h)


def lump_name(raw8: bytes) -> str:
    """Decode an 8-byte, NUL-padded lump name."""
    return raw8.split(b"\x00", 1)[0].decode("latin1").upper()


def should_drop(name: str, keep=frozenset()) -> bool:
    if name in keep:
        return False
    if name in DROP_EXACT:
        return True
    return any(name.startswith(p) for p in DROP_PREFIXES)


def fix_demo(name: str, payload: bytes) -> bytes:
    if name.startswith(DEMO_PREFIX) and payload and payload[0] == DEMO_VERSION_FROM:
        return bytes([DEMO_VERSION_TO]) + payload[1:]
    return payload


def strip_wad(src_path: str, dst_path: str, keep=frozenset()) -> None:
    with open(src_path, "rb") as f:
        data = f.read()

    magic, numlumps, infotableofs = struct.unpack("<4sII", data[:12])
    if magic not in (b"IWAD", b"PWAD"):
        raise SystemExit(f"not a WAD file: magic={magic!r}")

    # Parse the directory.
    entries = []  # (name, original_bytes)
    for i in range(numlumps):
        off = infotableofs + i * 16
        filepos, size = struct.unpack("<II", data[off:off + 8])
        name = lump_name(data[off + 8:off + 16])
        payload = data[filepos:filepos + size] if size else b""
        entries.append((name, data[off + 8:off + 16], payload))

    # Filter; fix demo versions.
    kept = [(raw_name, fix_demo(name, payload))
            for (name, raw_name, payload) in entries
            if not should_drop(name, keep)]
    dropped = numlumps - len(kept)

    # Repack: 12-byte header, then lump payloads back-to-back, then directory.
    header = struct.pack("<4sII", magic, len(kept), 0)  # infotableofs patched below
    body = bytearray()
    directory = bytearray()
    pos = len(header)
    for raw_name, payload in kept:
        if payload:
            filepos = pos
            body += payload
            pos += len(payload)
        else:
            filepos = 0  # zero-length marker lump
        directory += struct.pack("<II", filepos, len(payload)) + raw_name

    infotableofs = len(header) + len(body)
    header = struct.pack("<4sII", magic, len(kept), infotableofs)

    with open(dst_path, "wb") as f:
        f.write(header)
        f.write(body)
        f.write(directory)

    out_size = len(header) + len(body) + len(directory)
    print(f"{src_path}: {numlumps} lumps, {len(data):,} B")
    print(f"{dst_path}: {len(kept)} lumps ({dropped} dropped), {out_size:,} B "
          f"({out_size / 1024 / 1024:.2f} MB)")
    print(f"saved {len(data) - out_size:,} B")


if __name__ == "__main__":
    args = sys.argv[1:]
    keep = frozenset()
    if len(args) == 4 and args[0] == "--keep":
        keep = frozenset(n.upper() for n in args[1].split(",") if n)
        args = args[2:]
    if len(args) != 2:
        sys.exit(f"usage: {sys.argv[0]} [--keep LUMP,LUMP,...] <in.wad> <out.wad>")
    strip_wad(args[0], args[1], keep)
