# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# ret_decode (MicroPython and CPython): retention frames (layout in ret_map.py / rtl/retention.sv) and their comparison
# with an expected image.
import ret_map as rm


class Parser:
    """feed(bytes) -> list of ("frame", dict) / ("crc", 1) / ("junk", n bytes skipped)"""

    def __init__(self):
        self.buf = bytearray()

    def feed(self, data):
        self.buf.extend(data)
        out = []
        while True:
            b = self.buf
            k = 0
            while k + 1 < len(b) and not (b[k] == rm.MAGIC and b[k + 1] == rm.VERSION):
                k += 1
            if k:
                out.append(("junk", k))
                self.buf = b = b[k:]
            if len(b) < rm.N_BYTES:
                return out
            f = b[:rm.N_BYTES]
            end = rm.HDR + rm.DATA_BYTES
            if f[-1] != rm.TRAIL or rm.crc16(f[:end]) != f[end] | f[end + 1] << 8:
                out.append(("crc", 1))
                self.buf = b[1:]          # resync on the next magic
                continue
            self.buf = b[rm.N_BYTES:]
            st = f[rm.IDX_STATUS]
            out.append(("frame", {"seq": f[rm.IDX_SEQ], "wcnt": st >> rm.WCNT_SHIFT,
                                  "after_wr": bool(st & rm.STATUS_AFTER_WR), "seed": f[rm.IDX_SEED],
                                  "data": bytes(f[rm.HDR:end])}))


def encode(seq, wcnt, after_wr, seed, data):
    """frame bytes as the RTL sends them (host mock / checks)"""
    f = bytearray([rm.MAGIC, rm.VERSION, seq & rm.BYTE_MASK,
                   (wcnt & rm.NIB_MASK) << rm.WCNT_SHIFT | (rm.STATUS_AFTER_WR if after_wr else 0),
                   seed & rm.BYTE_MASK])
    f.extend(data)
    c = rm.crc16(f)
    f.extend(bytes([c & rm.BYTE_MASK, c >> 8, rm.TRAIL]))
    return bytes(f)


def compare(exp, got):
    """per memory of ret_map.tiles(): words changed, bits 0 -> 1, bits 1 -> 0"""
    res = []
    for name, u, n in rm.tiles():
        base = rm.unit_base(u)
        w = up = down = 0
        for i in range(base, base + rm.UNITS[u]):
            e, g = exp[i], got[i]
            if n is not None:
                e, g = e >> (rm.NIB * n) & rm.NIB_MASK, g >> (rm.NIB * n) & rm.NIB_MASK
            x = e ^ g
            if x:
                w += 1
                up += bin(x & g).count("1")
                down += bin(x & e).count("1")
        res.append((name, w, up, down))
    return res
