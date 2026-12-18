#!/usr/bin/env python3
"""vswap_flash.py IN OUT: VSWAP re-laid for reading in place (id_pm_flash.cpp).

Pages are written back to back in page order with the padding of Wolf4SDL's PM_Startup
(sprite pages and the last page start 2-byte aligned relative to the data start); sparse pages
become empty pages at the current position. Header layout is unchanged (count, sprite start,
sound start, offsets, lengths), offsets now point into OUT and page i ends at offset i+1.
"""
import struct
import sys

HDR_FMT = "<3H"


def main():
    src, dst = sys.argv[1], sys.argv[2]
    data = open(src, "rb").read()
    chunks, sprite_start, sound_start = struct.unpack_from(HDR_FMT, data, 0)
    pos = struct.calcsize(HDR_FMT)
    offsets = list(struct.unpack_from("<%dI" % chunks, data, pos))
    pos += 4 * chunks
    lengths = list(struct.unpack_from("<%dH" % chunks, data, pos))
    header_size = pos + 2 * chunks
    offsets.append(len(data))

    out = bytearray()
    new_offsets = []
    for i in range(chunks):
        if (sprite_start <= i < sound_start or i == chunks - 1) and (len(out) & 1):
            out.append(0)
        new_offsets.append(header_size + len(out))
        if not offsets[i]:
            continue
        size = lengths[i] if not offsets[i + 1] else offsets[i + 1] - offsets[i]
        out += data[offsets[i]:offsets[i] + size]

    with open(dst, "wb") as f:
        f.write(struct.pack(HDR_FMT, chunks, sprite_start, sound_start))
        f.write(struct.pack("<%dI" % chunks, *new_offsets))
        f.write(struct.pack("<%dH" % chunks, *lengths))
        f.write(out)


if __name__ == "__main__":
    main()
