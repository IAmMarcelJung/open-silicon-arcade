# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# ret_map (MicroPython and CPython): constants of rtl/retention.sv, the write pattern, the frame CRC, unit names.
# Data bytes: units 0..5 = RegFile pairs (32 words: low nibble X4Y(2u+1), high nibble X4Y(2u+2)),
# units 6..11 = GF_SRAM X8Y2 .. X8Y12 (512 bytes each).
BAUD_DIV = 16
CMD_W, CMD_R, R_KEY = 0x57, 0x52, 0xAD
MAGIC, VERSION, TRAIL = 0xA5, 0x01, 0x5A
BYTE_MASK = 0xFF
NIB = 4
NIB_MASK = 0xF
UART_BITS = 10
NRP, NSR = 6, 6
RF_WORDS, SR_WORDS = 32, 512
UNITS = [RF_WORDS] * NRP + [SR_WORDS] * NSR      # words per unit
RF_BYTES = NRP * RF_WORDS
DATA_BYTES = RF_BYTES + NSR * SR_WORDS
IDX_SEQ, IDX_STATUS, IDX_SEED = 2, 3, 4
HDR = 5
N_BYTES = HDR + DATA_BYTES + 3                    # + crc lo, crc hi, trailer
STATUS_AFTER_WR = 0x01
WCNT_SHIFT = 4
LFSR_TAPS = 0xB400
CRC_POLY, CRC_INIT = 0x8408, 0xFFFF
RF_Y0, SR_Y0, SR_DY = 1, 2, 2


def unit_of(i):
    """data byte index -> (unit, address)"""
    if i < RF_BYTES:
        return i // RF_WORDS, i % RF_WORDS
    j = i - RF_BYTES
    return NRP + j // SR_WORDS, j % SR_WORDS


def unit_base(u):
    return u * RF_WORDS if u < NRP else RF_BYTES + (u - NRP) * SR_WORDS


def tiles():
    """reported memories: (name, unit, nibble or None for a whole SRAM byte)"""
    out = []
    for u in range(NRP):
        for n in range(2):
            out.append(("X4Y%d" % (RF_Y0 + 2 * u + n), u, n))
    for j in range(NSR):
        out.append(("X8Y%d" % (SR_Y0 + SR_DY * j), NRP + j, None))
    return out


def pattern(seed):
    """the data bytes a write with `seed` leaves (LFSR stream, one step per word)"""
    lf = (seed & BYTE_MASK) << 8 | (~seed & BYTE_MASK)
    out = bytearray(DATA_BYTES)
    for i in range(DATA_BYTES):
        out[i] = lf & BYTE_MASK
        lf = (lf >> 1) ^ LFSR_TAPS if lf & 1 else lf >> 1
    return out


def _table():
    t = []
    for b in range(256):
        c = b
        for _ in range(8):
            c = (c >> 1) ^ CRC_POLY if c & 1 else c >> 1
        t.append(c)
    return t


_CRC_T = _table()


def crc16(data, c=CRC_INIT):
    """reflected CRC-16 (0x8408), bytes LSB first as the UART sends them"""
    t = _CRC_T
    for b in data:
        c = (c >> 8) ^ t[(c ^ b) & BYTE_MASK]
    return c
