# nextpnr --pre-place for fb444h: pin the cells on one-clock (full-rate) paths.
#   SRAMs in column X10 (Y14, Y12, ...): palette first (PMODVGA), then fb blocks 0..4; each SRAM's MEN
#   copy (fr_men[i]) in X9 next to it. Handshake X9Y14 under CPU_IF_3 (REQ): fr_gnt, ce_hs, fr_rvalid,
#   fr_ce. a-channel capture (one clock from the SoC) under its CPU_IF pins: cap_v / cap_fbw (EN ce_hs)
#   X8Y14; EN fr_gnt: WDATA X5 / X6 (Y14, Y13), ADDR[14:2] X8 (Y13, Y12), decode / WE / BE X9Y12.
#   RDATA (3 live bits) X5Y12.
#   Audio core by its J13 pads as icache_fb (sh X1Y2, nxt X2Y2, lvl X2Y1, write stage X2Y4 / X2Y3).
import re

LC = "ABCDEFGH"
SRAM_X, SRAM_Y_TOP, SRAM_DY = 10, 14, 2
MEN_X = 9
# One EN and one SR net per LUT4AB tile: group pins by control set (cap_* EN ce_hs, no SR).
PIN = {"top.fr_gnt": "X9Y14/A", "top.ce_hs": "X9Y14/B", "top.fr_rvalid": "X9Y14/C", "top.fr_ce": "X9Y14/D",
       "top.cap_v": "X8Y14/A", "top.cap_fbw": "X8Y14/B", "top.ce_aud": "X1Y3/A", "top.ce_frm": "X1Y4/A", "top.cap_ctrl": "X9Y12/A", "top.cap_we": "X9Y12/B"}
BE_BITS, WD_HALF, A_LSB, A_MSB = 4, 16, 2, 14
for i in range(BE_BITS):
    PIN[f"top.cap_be[{i}]"] = f"X9Y12/{LC[2 + i]}"
for bit in range(2 * WD_HALF):
    half, k = divmod(bit, WD_HALF)
    row, lc = divmod(k, len(LC))
    PIN[f"top.cap_wd[{bit}]"] = f"X{5 + half}Y{14 - row}/{LC[lc]}"
A_SLOTS = [f"X8Y13/{c}" for c in LC] + [f"X8Y12/{c}" for c in LC]
for i, bit in enumerate(range(A_LSB, A_MSB + 1)):
    PIN[f"top.cap_a[{bit}]"] = A_SLOTS[i]
OPT = {}
for i, bit in enumerate((0, 8, 9, 10)):
    OPT[f"top.RDATA[{bit}]"] = f"X5Y12/{LC[i]}"
I2S = "top.g_aud."
for i in range(8):
    OPT[f"{I2S}g_i2s.aud.sh[{i}]"] = f"X1Y2/{LC[i]}"
    OPT[f"{I2S}g_i2s.aud.nxt[{i}]"] = f"X2Y2/{LC[i]}"
    OPT[f"{I2S}aud_wd_q[{i}]"] = f"X2Y3/{LC[i]}"
for lvl in ("g_i2s.aud.lvl", "g_i2s.aud.lvl[0]"):
    OPT[f"{I2S}{lvl}"] = "X2Y1/A"
OPT[f"{I2S}aud_wr_q"] = "X2Y4/A"
OPT["top.fr_irq"] = "X3Y14/A"   # under CPU_IRQ X3Y15 (IRQ_FR tops)
for i in range(3):
    OPT[f"{I2S}aud_wsel_q[{i}]"] = f"X2Y4/{LC[i + 1]}"


def rank(name):
    if "pal_sram" in name:
        return (0, 0)
    m = re.search(r"g_fb\[(\d+)\]", name)
    return (1, int(m.group(1)) if m else 0)


srams = []
for name, cell in ctx.cells:
    if str(cell.type) == "IHP_SRAM_1024x32":
        srams.append((name, cell))
srams.sort(key=lambda nc: rank(nc[0]))
n_fb = sum(1 for n, _ in srams if "pal_sram" not in n)
for i, (name, cell) in enumerate(srams):
    y = SRAM_Y_TOP - SRAM_DY * i
    cell.setAttr("BEL", f"X{SRAM_X}Y{y}/A")
    men = "top.fr_men[%d]" % (n_fb if "pal_sram" in name else rank(name)[1])
    PIN[men] = f"X{MEN_X}Y{y - 1}/A"

found = set()
for name, cell in ctx.cells:
    q = cell.ports["Q"] if "Q" in cell.ports else None
    if q is None or q.net is None:
        continue
    n = q.net.name
    if n in PIN or n in OPT:
        cell.setAttr("BEL", PIN.get(n, OPT.get(n)))
        found.add(n)
missing = sorted(set(PIN) - found)
print(f"pre-place: optional not found {sorted(set(OPT) - found)}")
if missing:
    raise RuntimeError(f"pre-place: not found {missing}")
print(f"pre-place: {len(srams)} SRAMs, {len(found)} FFs pinned")
