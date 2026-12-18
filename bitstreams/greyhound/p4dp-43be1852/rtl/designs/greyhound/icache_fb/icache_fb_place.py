# nextpnr --pre-place for every icache_fb variant: pin the cells on the one-clock paths.
#   SRAMs (X10Y<2..14>), top down: the tag holder (next to the CPU_IF FFs), the code data, the fb.
#   GNT X8Y14 under CPU_IF_2 (X8Y15), RVALID X9Y14 (own SR net; one per tile).
#   RDATA[15:0] under CPU_IF_0 (X5Y15),
#   RDATA[31:16] under CPU_IF_1 (X6Y15), two tiles each.
#   Comb LUTs (optional, TAG_IN_FB): tag compare slices X9Y13, tagged-block address X9Y12..X9Y11.
import os
import re

SRAM_X, SRAM_Y_TOP, SRAM_DY, NUM_SRAM = 10, 14, 2, 7
LC_LETTERS = "ABCDEFGH"
HALF_BITS = 16
RDATA_COL = {0: 5, 1: 6}                  # RDATA half -> CPU_IF tile column
RDATA_ROW_TOP = 14
PIN = {"top.GNT": "X8Y14/A", "top.RVALID": "X9Y14/A"}
for bit in range(2 * HALF_BITS):
    half, k = divmod(bit, HALF_BITS)
    row, lc = divmod(k, len(LC_LETTERS))
    PIN[f"top.RDATA[{bit}]"] = f"X{RDATA_COL[half]}Y{RDATA_ROW_TOP - row}/{LC_LETTERS[lc]}"


EQ_TILE, ADDR_TILES = "X9Y13", ("X9Y12", "X9Y11")
MAX_EQ, SRAM_ADDR_BITS = 5, 10
LUT_PIN = {f"top.tag_eq_part[{k}]": f"{EQ_TILE}/{LC_LETTERS[k]}" for k in range(MAX_EQ)}
LUT_PIN["top.tag_eq"] = f"{EQ_TILE}/{LC_LETTERS[MAX_EQ]}"   # AND of the slices, next to them
OPT_PIN = {"top.hit_q": f"{EQ_TILE}/{LC_LETTERS[MAX_EQ + 1]}"}   # HIT_REG only: registered match
for k in range(SRAM_ADDR_BITS):
    tile, lc = divmod(k, len(LC_LETTERS))
    LUT_PIN[f"top.g_fb[4].g_tagged.a[{k}]"] = f"{ADDR_TILES[tile]}/{LC_LETTERS[lc]}"


def sram_rank(name):
    """0 = holds the tags (fb444: the palette), 1 = code data (by bank), 2 = plain fb (by block),
    3 = icache_fb COLOR 2 palette (bottom, by the scan-out)."""
    if "g_opal" in name:
        return (3, 0)
    if "tag_sram" in name or "g_tagged" in name or "pal_sram" in name:   # fb444: palette -> VGA pins
        return (0, 0)
    m = re.search(r"g_data\[(\d+)\]", name)
    if m:
        return (1, int(m.group(1)))
    m = re.search(r"g_fb\[(\d+)\]", name)
    return (2, int(m.group(1)) if m else 0)


srams = []                                # plain for: the cell iterator has no __iter__
for name, cell in ctx.cells:
    if str(cell.type) == "IHP_SRAM_1024x32":
        srams.append((name, cell))
srams.sort(key=lambda nc: sram_rank(nc[0]))
if len(srams) > NUM_SRAM:
    raise RuntimeError(f"pre-place: {len(srams)} SRAMs")
for i, (name, cell) in enumerate(srams):
    cell.setAttr("BEL", f"X{SRAM_X}Y{SRAM_Y_TOP - SRAM_DY * i}/A")

found, pinned = set(), set()
for name, cell in ctx.cells:
    q = cell.ports["Q"] if "Q" in cell.ports else None
    if q is not None and q.net is not None and q.net.name in PIN:
        cell.setAttr("BEL", PIN[q.net.name])
        found.add(q.net.name)
        pinned.add(name)
        continue
    if q is not None and q.net is not None and q.net.name in OPT_PIN:
        cell.setAttr("BEL", OPT_PIN[q.net.name])
        pinned.add(name)
        continue
    o = cell.ports["O"] if "O" in cell.ports else None
    if o is not None and o.net is not None and o.net.name in LUT_PIN and (q is None or q.net is None):
        cell.setAttr("BEL", LUT_PIN[o.net.name])
        pinned.add(name)
missing = sorted(set(PIN) - found)
if missing:
    raise RuntimeError(f"pre-place: not found {missing}")

# AUDIO_OUT i2s (p8di / p8di2): audio_i2s_core next to its pads, as ../audio_i2s/audio_i2s_place.py (one
# EN/SR set per tile): sh / nxt tiles by ICF_I2S_PADS (Makefile, per top): j3 (plan v1, pads X0Y11-14)
# X1Y12 / X2Y12, j13 (plan v2, pads X0Y1-2, X1-2Y0) X1Y2 / X2Y2. Only when the core is in the netlist.
# (sdin: its FF reaches the pad through an unnamed net after IO mapping; it follows the pad.)
I2S_TILES = {"j3": ("X1Y12", "X2Y12"), "j13": ("X1Y2", "X2Y2")}
I2S_SH_TILE, I2S_NXT_TILE = I2S_TILES[os.environ.get("ICF_I2S_PADS", "j3")]
I2S_PREFIX = "top.g_aud.g_i2s.aud."
I2S_BITS = 8
I2S_PIN = {}
for i in range(I2S_BITS):
    I2S_PIN[f"sh[{i}]"] = f"{I2S_SH_TILE}/{LC_LETTERS[i]}"
    I2S_PIN[f"nxt[{i}]"] = f"{I2S_NXT_TILE}/{LC_LETTERS[i]}"
# j13 (L's tested list, audio_i2s_place.py): + lvl X2Y1/A and icache_fb's registered write-port stage next
# to the core (wr / wsel X2Y4, wd X2Y3): unpinned it crossed the fabric (L standalone -10.4 ns).
I2S_STAGE_PREFIX = "top.g_aud."
I2S_STAGE_PIN = {}                       # optional (by net name under top.g_aud.)
if os.environ.get("ICF_I2S_PADS") == "j13":
    for lvl in ("g_i2s.aud.lvl", "g_i2s.aud.lvl[0]"):   # 1-bit vector: either name
        I2S_STAGE_PIN[lvl] = "X2Y1/A"
    I2S_STAGE_PIN["aud_wr_q"] = "X2Y4/A"
    for i in range(3):
        I2S_STAGE_PIN[f"aud_wsel_q[{i}]"] = f"X2Y4/{LC_LETTERS[i + 1]}"
    for i in range(I2S_BITS):
        I2S_STAGE_PIN[f"aud_wd_q[{i}]"] = f"X2Y3/{LC_LETTERS[i]}"
i2s_found, stage_found = set(), set()
for name, cell in ctx.cells:
    q = cell.ports["Q"] if "Q" in cell.ports else None
    if q is None or q.net is None:
        continue
    n = q.net.name
    if n.startswith(I2S_PREFIX) and n[len(I2S_PREFIX):] in I2S_PIN:
        key = n[len(I2S_PREFIX):]
        cell.setAttr("BEL", I2S_PIN[key])
        i2s_found.add(key)
        pinned.add(name)
    elif n.startswith(I2S_STAGE_PREFIX) and n[len(I2S_STAGE_PREFIX):] in I2S_STAGE_PIN:
        key = n[len(I2S_STAGE_PREFIX):]
        cell.setAttr("BEL", I2S_STAGE_PIN[key])
        stage_found.add(key)
        pinned.add(name)
if stage_found:
    print(f"pre-place: i2s lvl + write stage pinned ({len(stage_found)} FFs: {sorted(stage_found)[:3]} ...)")
if i2s_found and i2s_found != set(I2S_PIN):
    raise RuntimeError(f"pre-place: i2s pins not found {sorted(set(I2S_PIN) - i2s_found)}")
if i2s_found:
    print(f"pre-place: i2s core pinned ({len(i2s_found)} FFs, {I2S_SH_TILE} / {I2S_NXT_TILE})")

# Handshake cone next to CPU_IF (p8dna, 25 MHz silicon fail: REQ -> GNT/RVALID logic and the
# FSM FFs sat at X5-X8 Y7-Y11). FFs feeding GNT / RVALID within CONE_DEPTH LUT levels, all
# one-hot state bits and the request tag bits at the compare slices go to whole tiles near
# CPU_IF, one (EN, SR) net pair per tile. Found by connectivity: yosys renames shared FFs.
CONE_ROOTS = ("top.GNT", "top.RVALID")
CONE_DEPTH = 3
STATE_PREFIX = "top.st["
ENGINE_PREFIX = "top.eng."                # engine FFs stay by the Pmod pins
CONE_SKIP = ("top.eng_req",)             # drives the engine: stays between both
TAG_SLICE_PREFIX = "top.tag_eq_part["
CTRL_TILES = ("X8Y13", "X8Y12", "X8Y11", "X6Y12", "X5Y12", "X6Y11")   # wr_go: X8Y11 (was X6Y12: -1..-16 ns)
LUT_IN = ("I0", "I1", "I2", "I3")
CTRL_IN = LUT_IN + ("EN", "SR")


def net_of(cell, port):
    p = cell.ports[port] if port in cell.ports else None
    return p.net if p is not None and p.net is not None else None


drv = {}                                  # net name -> (cell name, cell, "Q" | "O")
for name, cell in ctx.cells:
    for port in ("Q", "O"):
        n = net_of(cell, port)
        if n is not None:
            drv[n.name] = (name, cell, port)

ctrl, seen = {}, set()                    # FF cell name -> cell


def cone(cell, depth, ports):
    for port in ports:
        n = net_of(cell, port)
        if n is None or n.name not in drv:
            continue
        cn, c, kind = drv[n.name]
        if kind == "Q":
            if not n.name.startswith(ENGINE_PREFIX) and n.name not in CONE_ROOTS + CONE_SKIP:
                ctrl[cn] = c
        elif depth < CONE_DEPTH and cn not in seen:
            seen.add(cn)
            cone(c, depth + 1, LUT_IN)


tag_ffs = {}
for name, cell in ctx.cells:
    q, o = net_of(cell, "Q"), net_of(cell, "O")
    if q is not None and q.name in CONE_ROOTS:
        cone(cell, 0, CTRL_IN)
    if q is not None and q.name.startswith(STATE_PREFIX):
        ctrl[name] = cell
    if o is not None and q is None and o.name.startswith(TAG_SLICE_PREFIX):
        for port in LUT_IN:
            n = net_of(cell, port)
            if n is not None and n.name in drv and drv[n.name][2] == "Q":
                tag_ffs[drv[n.name][0]] = drv[n.name][1]
for k in list(tag_ffs) + list(pinned):
    ctrl.pop(k, None)
for k in pinned:
    tag_ffs.pop(k, None)


def en_sr(cell):
    return tuple(n.name if n is not None else "" for n in (net_of(cell, "EN"), net_of(cell, "SR")))


groups = {}                               # (EN, SR) -> cells; tag bits first (nearest the slices)
for c in list(tag_ffs.values()) + list(ctrl.values()):
    groups.setdefault(en_sr(c), []).append(c)
free = list(CTRL_TILES)
for key, cells in groups.items():
    for i in range(0, len(cells), len(LC_LETTERS)):
        if not free:
            print(f"pre-place: no tile left for {[net_of(c, 'Q').name for c in cells[i:]]}")
            break
        tile = free.pop(0)
        for lc, c in zip(LC_LETTERS, cells[i:i + len(LC_LETTERS)]):
            c.setAttr("BEL", f"{tile}/{lc}")
            print(f"pre-place: {tile}/{lc} {net_of(c, 'Q').name} EN/SR {key}")
