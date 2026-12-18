#!/usr/bin/env python3
"""mkpak.py OUT FILE...: read-only data pack for the flash filesystem (libc_backend.c).

Header: magic "WPAK", count, then count x {name[16] (lower case, NUL padded), offset, len};
offsets from the pack start, each file 4-byte aligned.
"""
import os
import struct
import sys

MAGIC = 0x4B415057
NAME_LEN = 16
ALIGN = 4


def main():
    out, files = sys.argv[1], sys.argv[2:]
    header_size = 8 + len(files) * (NAME_LEN + 8)
    entries, blob = [], bytearray()
    for path in files:
        name = os.path.basename(path).lower().encode()
        if len(name) >= NAME_LEN:
            sys.exit("mkpak: name too long: %s" % path)
        while (header_size + len(blob)) % ALIGN:
            blob.append(0)
        data = open(path, "rb").read()
        entries.append((name, header_size + len(blob), len(data)))
        blob += data
    with open(out, "wb") as f:
        f.write(struct.pack("<2I", MAGIC, len(entries)))
        for name, offset, length in entries:
            f.write(struct.pack("<%dsII" % NAME_LEN, name, offset, length))
        f.write(blob)


if __name__ == "__main__":
    main()
