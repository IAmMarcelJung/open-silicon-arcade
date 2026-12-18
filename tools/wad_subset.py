#!/usr/bin/env python3
"""wad_subset.py: cut an IWAD (Freedoom) down to a set of maps for a small boot flash.

Keeps the chosen maps and only the wall textures / patches / flats they (and the engine) need; drops sound
(except --keep-sfx), music and PC-speaker lumps; sets demo version 109 -> 110 (engine VERSION, see strip_wad.py).
Engine needs that no map names (read from the engine sources, so the tables stay in one place):
  switch pairs (p_switch.c, all episodes <= the mode's), animated wall/flat ranges (p_spec.c: a range is kept
  whole or dropped whole, its frames are the entries between start and end in WAD order), skies of the kept
  episodes / maps (g_game.c), finale + view border flats (f_finale.c, r_draw.c).
TEXTURE1 + TEXTURE2 are merged into one TEXTURE1 (same order), PNAMES rebuilt. Demos whose map is dropped are
replaced by a directory alias of the first kept demo (no extra bytes), so the attract loop never loads a missing map.
Sprites: only those of the mobj types the kept maps' things can reach (states, spawns in action functions, drops,
weapons picked up; info.c / p_*.c), --sprites all keeps every one. Intermission / finale pages only for the kept
episodes (gfx_needed). Menu, status bar, fonts and palette stay. Retail with a part of the episodes still offers all
four in the menu (a missing one = I_Error): use it for whole-game or rvsim (DOOM_WARP) images.

  tools/wad_subset.py --engine engines/doom_riscv/src --mode shareware --maps E1M1-E1M9 \
      [--keep-sfx DSPISTOL,...|all] [--sfx-rate 11025] [--sprites used|all] [--report] in.wad out.wad
Modes: shareware (episode 1), retail (episodes 1-4), commercial (MAP01-MAP32). --maps all = every map.
"""
import argparse
import re
import struct
import sys

HDR = struct.Struct("<4sII")
DIRENT = struct.Struct("<II8s")
NAME_LEN = 8
MAP_LUMPS = ("THINGS", "LINEDEFS", "SIDEDEFS", "VERTEXES", "SEGS", "SSECTORS", "NODES", "SECTORS", "REJECT",
             "BLOCKMAP")
SIDEDEF = struct.Struct("<hh8s8s8sh")
SECTOR = struct.Struct("<hh8s8shhh")
THING = struct.Struct("<hhhhh")                 # x, y, angle, type, options
NO_TEXTURE = "-"
NO_TEXTURE_INDEX = 0
DROP_PREFIXES = ("DS", "DP", "D_", "DMXGUS")
DROP_EXACT = ("GENMIDI", "DEHACKED")
DEMO_PREFIX = "DEMO"
DEMO_VERSION_FROM, DEMO_VERSION_TO = 109, 110
DEMO_EPISODE_OFS, DEMO_MAP_OFS = 2, 3
MAP_RE = re.compile(r"^(E(\d)M(\d)|MAP(\d\d))$")
SKY_FLAT = "F_SKY1"
SHAREWARE_EPISODE = 1
SWITCH_EPISODE = {"shareware": 1, "retail": 1, "registered": 2, "commercial": 3}   # p_switch.c (retail = 1 there)
BORDER_FLAT = {"commercial": "GRNROCK"}                                           # r_draw.c R_FillBackScreen
BORDER_FLAT_DOOM1 = "FLOOR7_2"
FINALE_FLAT_EPISODE = {1: "FLOOR4_8", 2: "SFLR6_1", 3: "MFLR8_4", 4: "MFLR8_3"}   # f_finale.c
FINALE_FLAT_MAP = {6: "SLIME16", 11: "RROCK14", 20: "RROCK07", 30: "RROCK17", 15: "RROCK13", 31: "RROCK19"}
SKY2_FIRST_MAP, SKY3_FIRST_MAP = 12, 21                                           # g_game.c G_InitNew (commercial)
SKY_COMMERCIAL_DEFAULT = "SKY3"
MAPTEX = struct.Struct("<8siHHiH")      # name, masked, width, height, columndirectory, patchcount
MAPPATCH = struct.Struct("<hhhhh")      # originx, originy, patch, stepdir, colormap


def name8(raw):
    return raw.split(b"\0", 1)[0].decode("latin1").upper()


def raw8(name):
    return name.encode("latin1").ljust(NAME_LEN, b"\0")


def read_wad(path):
    data = open(path, "rb").read()
    magic, n, ofs = HDR.unpack_from(data)
    lumps = []
    for i in range(n):
        pos, size, nm = DIRENT.unpack_from(data, ofs + i * DIRENT.size)
        lumps.append([name8(nm), data[pos:pos + size]])
    return magic, lumps


def engine_tables(src):
    """switch pairs (name1, name2, episode) and animdefs (istexture, end, start) from the engine sources."""
    sw = re.findall(r'\{\s*"(\w+)",\s*"(\w+)",\s*(\d)\s*\}', open(f"{src}/p_switch.c").read())
    an = re.findall(r'\{\s*(true|false),\s*"(\w+)",\s*"(\w+)",\s*\d+\s*\}', open(f"{src}/p_spec.c").read())
    if not sw or not an:
        sys.exit(f"{src}: switch / anim tables not found")
    return [(a.upper(), b.upper(), int(e)) for a, b, e in sw], [(t == "true", e.upper(), s.upper()) for t, e, s in an]


STATE_RE = re.compile(r"\{SPR_(\w+),[^,]*,[^,]*,\{(\w*)\},(S_\w+),[^}]*\},?\s*//\s*(S_\w+)")
MOBJ_RE = re.compile(r"\{\s*//\s*(MT_\w+)(.*?)\n\s*\}", re.S)
FUNC_RE = re.compile(r"^\w[\w\s\*]*?\b(\w+)\s*\([^;{]*\)\s*\{(.*?)^\}", re.S | re.M)
NULL_STATE = "S_NULL"
SPRITE_LEN = 4
DMX = struct.Struct("<HHI")                     # format, rate, length (samples incl. both pads)
DMX_PAD = 16
SFX_PREFIX, SFX_ALL = "DS", "ALL"
ALWAYS_WEAPONS = ("wp_fist", "wp_pistol")       # g_game.c G_PlayerReborn
# Files whose MT_ / S_ literals are always live (player, puffs, blood, fogs, drops, teleports, finale cast);
# p_enemy.c / p_pspr.c literals count only through the action functions that use them.
ALWAYS_FILES = ("p_inter.c", "p_mobj.c", "p_telept.c", "p_map.c", "p_spec.c", "g_game.c")
CAST_FILE = "f_finale.c"
CAST_MAP = 30                                   # commercial: the cast call after MAP30
EPISODE_VICTORY, EPISODE_BUNNY, EPISODE_INTERPIC, EPISODE_ENDPIC = 2, 3, 4, 4


def live_refs(code):
    """states named anywhere + mobj types spawned (P_Spawn*(..., MT_x)) or assigned (type = MT_x, drops)."""
    return (set(re.findall(r"\bS_\w+\b", code)) | set(re.findall(r"P_Spawn\w*\s*\([^;]*?\b(MT_\w+)", code)) |
            set(re.findall(r"(?<![=!<>])=\s*(MT_\w+)", code)))


def sprite_closure(src, ednums, mode, maps):
    """sprite names (4 chars) every reachable state of every reachable mobj type / weapon uses."""
    info = open(f"{src}/info.c").read()
    states = {s: (spr, act, nxt) for spr, act, nxt, s in STATE_RE.findall(info)}
    mobjs = {}
    for mt, body in MOBJ_RE.findall(info):
        f = dict((k, v) for v, k in re.findall(r"^\s*([^,\n]+?),?\s*//\s*(\w+)\s*$", body, re.M))
        mobjs[mt] = f
    funcs = {}
    for fn in ("p_enemy.c", "p_pspr.c"):
        for name, body in FUNC_RE.findall(open(f"{src}/{fn}").read()):
            funcs[name] = body

    def func_refs(name, seen):
        if name in seen or name not in funcs:
            return set()
        seen.add(name)
        body = funcs[name]
        refs = live_refs(body)
        for call in re.findall(r"\b(\w+)\s*\(", body):
            refs |= func_refs(call, seen)
        return refs

    live = set()
    for fn in ALWAYS_FILES:
        live |= live_refs(open(f"{src}/{fn}").read())
    if mode == "commercial" and f"MAP{CAST_MAP:02d}" in maps:
        live |= set(re.findall(r"\bMT_\w+\b", open(f"{src}/{CAST_FILE}").read()))
    live |= {mt for mt, f in mobjs.items() if f.get("doomednum", "-1").strip() in ednums}
    # Weapons: always ones + those whose pickup sprite (p_inter.c) a live type shows; then their psprite states.
    weap_states = re.findall(r"\{\s*//\s*(\w+)\s*\n\s*\w+,\s*(S_\w+),\s*(S_\w+),\s*(S_\w+),\s*(S_\w+),\s*(S_\w+)",
                             open(f"{src}/d_items.c").read())
    wenum = re.search(r"typedef\s+enum\s*\{([^}]*wp_fist[^}]*)\}", open(f"{src}/doomdef.h").read()).group(1)
    wnames = [w for w in re.findall(r"\b(wp_\w+)\b", wenum) if w != "wp_nochange"]
    pickup = dict((spr, wp) for spr, wp in re.findall(r"case SPR_(\w+):\s*if \(!P_GiveWeapon \(player, (wp_\w+)",
                                                      open(f"{src}/p_inter.c").read()))

    sprites, done_s, todo = set(), set(), list(live)
    weapons = set(ALWAYS_WEAPONS)
    while True:
        while todo:
            x = todo.pop()
            if x in done_s:
                continue
            done_s.add(x)
            if x.startswith("MT_") and x in mobjs:
                todo += [v.strip() for k, v in mobjs[x].items() if k.endswith("state")]
            elif x in states and x != NULL_STATE:
                spr, act, nxt = states[x]
                sprites.add(spr)
                if spr in pickup:
                    weapons.add(pickup[spr])
                todo.append(nxt)
                todo += list(func_refs(act, set()))
        new = [s for w, sts in zip(wnames, weap_states) if w in weapons for s in sts[1:]]
        todo = [s for s in new if s not in done_s]
        if not todo:
            return sprites


def resample_sfx(d, rate):
    """DMX sound down to `rate` (linear interpolation; pads re-made from the edge samples). 0 = unchanged."""
    fmt, src_rate, n = DMX.unpack_from(d)
    if not rate or src_rate <= rate or n <= 2 * DMX_PAD:
        return d
    body = d[DMX.size + DMX_PAD:DMX.size + n - DMX_PAD]
    out_n = max(1, len(body) * rate // src_rate)
    out = bytearray()
    for k in range(out_n):
        x = k * src_rate / rate
        i = int(x)
        j = min(i + 1, len(body) - 1)
        out.append(round(body[i] + (body[j] - body[i]) * (x - i)))
    pad_lo, pad_hi = bytes([out[0]]) * DMX_PAD, bytes([out[-1]]) * DMX_PAD
    return DMX.pack(fmt, rate, out_n + 2 * DMX_PAD) + pad_lo + bytes(out) + pad_hi


def gfx_needed(name, mode, eps, mapnums):
    """fullscreen / intermission graphics only for the kept episodes / maps (wi_stuff.c, f_finale.c, d_main.c)."""
    doom1 = mode != "commercial"
    m = re.fullmatch(r"WIMAP(\d)|WIA(\d)\d{4}|WILV(\d)\d", name)
    if m:
        return doom1 and int(next(g for g in m.groups() if g)) + 1 in eps
    rules = {"INTERPIC": not doom1 or EPISODE_INTERPIC in eps,
             "VICTORY2": doom1 and EPISODE_VICTORY in eps,
             "ENDPIC": doom1 and EPISODE_ENDPIC in eps,
             "BOSSBACK": not doom1 and CAST_MAP in mapnums,
             "HELP2": mode == "shareware"}
    if re.fullmatch(r"PFUB[12]|END\d", name):
        return doom1 and EPISODE_BUNNY in eps
    if re.fullmatch(r"CWILV\d\d", name):
        return not doom1
    return rules.get(name, True)


def map_key(name):
    m = MAP_RE.match(name)
    return (int(m.group(2)), int(m.group(3))) if m.group(2) else (1, int(m.group(4)))


def parse_maps(spec, all_maps):
    if spec == "all":
        return list(all_maps)
    out = []
    for part in spec.upper().split(","):
        a, _, b = part.partition("-")
        if not b:
            out.append(a)
            continue
        ka, kb = map_key(a), map_key(b)
        out += [m for m in all_maps if ka <= map_key(m) <= kb]
    missing = [m for m in out if m not in all_maps]
    if missing:
        sys.exit(f"maps not in the WAD: {missing}")
    return out


def sections(lumps, letter):
    """index ranges of the X_START..X_END (and XX_START..XX_END) sections."""
    out, start = [], None
    for i, (nm, _) in enumerate(lumps):
        if nm in (f"{letter}_START", f"{letter}{letter}_START"):
            start = i
        elif nm in (f"{letter}_END", f"{letter}{letter}_END") and start is not None:
            out.append((start, i))
            start = None
    return out


def in_sections(i, secs):
    return any(a < i < b for a, b in secs)


def read_textures(lumps):
    pnames_raw = next(d for n, d in lumps if n == "PNAMES")
    pnames = [name8(pnames_raw[4 + k * NAME_LEN:4 + (k + 1) * NAME_LEN])
              for k in range(struct.unpack_from("<i", pnames_raw)[0])]
    texes = []                      # (name, header bytes minus patchcount, [(ox, oy, patchname, stepdir, cmap)])
    for tl in ("TEXTURE1", "TEXTURE2"):
        d = next((d for n, d in lumps if n == tl), None)
        if d is None:
            continue
        for k in range(struct.unpack_from("<i", d)[0]):
            ofs = struct.unpack_from("<i", d, 4 + 4 * k)[0]
            nm, masked, w, h, coldir, pc = MAPTEX.unpack_from(d, ofs)
            pats = [MAPPATCH.unpack_from(d, ofs + MAPTEX.size + j * MAPPATCH.size) for j in range(pc)]
            texes.append((name8(nm), (nm, masked, w, h, coldir),
                          [(ox, oy, pnames[p], sd, cm) for ox, oy, p, sd, cm in pats]))
    return texes


def build_textures(texes):
    pn = []
    for _, _, pats in texes:
        for p in pats:
            if p[2] not in pn:
                pn.append(p[2])
    pidx = {p: i for i, p in enumerate(pn)}
    body, offs = bytearray(), []
    base = 4 + 4 * len(texes)
    for _, (nm, masked, w, h, coldir), pats in texes:
        offs.append(base + len(body))
        body += MAPTEX.pack(nm, masked, w, h, coldir, len(pats))
        for ox, oy, p, sd, cm in pats:
            body += MAPPATCH.pack(ox, oy, pidx[p], sd, cm)
    tex1 = struct.pack("<i", len(texes)) + b"".join(struct.pack("<i", o) for o in offs) + bytes(body)
    pnames = struct.pack("<i", len(pn)) + b"".join(raw8(p) for p in pn)
    return tex1, pnames, set(pn)


def closure_range(names, order, keep):
    """animated ranges: if any frame between start and end (WAD order) is kept, keep the whole range."""
    pos = {n: i for i, n in enumerate(order)}
    for end, start in names:
        if start not in pos or end not in pos:
            continue
        rng = order[pos[start]:pos[end] + 1]
        if keep & set(rng):
            keep |= set(rng)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engine", required=True)
    ap.add_argument("--mode", required=True, choices=("shareware", "retail", "commercial"))
    ap.add_argument("--maps", required=True)
    ap.add_argument("--keep-sfx", default="")
    ap.add_argument("--sprites", default="used", choices=("used", "all"))
    ap.add_argument("--sfx-rate", type=int, default=0)
    ap.add_argument("--report", action="store_true")
    ap.add_argument("inp")
    ap.add_argument("out")
    a = ap.parse_args()

    switches, anims = engine_tables(a.engine)
    magic, lumps = read_wad(a.inp)
    names = [n for n, _ in lumps]
    all_maps = [n for n in names if MAP_RE.match(n)]
    maps = parse_maps(a.maps, all_maps)
    if a.mode == "shareware" and any(map_key(m)[0] != SHAREWARE_EPISODE for m in maps):
        sys.exit(f"shareware mode plays episode {SHAREWARE_EPISODE} only: {maps}")
    keep_sfx = {s.upper() for s in a.keep_sfx.split(",") if s}

    # Map lumps: marker + the MAP_LUMPS that follow it.
    map_of = {}
    for i, n in enumerate(names):
        if MAP_RE.match(n):
            j = i + 1
            while j < len(names) and names[j] in MAP_LUMPS:
                map_of[j] = n
                j += 1
            map_of[i] = n

    # Needs: textures + flats of the kept maps.
    tex_need, flat_need, ednums = set(), {SKY_FLAT, BORDER_FLAT.get(a.mode, BORDER_FLAT_DOOM1)}, set()
    for i, n in enumerate(names):
        if map_of.get(i) not in maps:
            continue
        d = lumps[i][1]
        if n == "SIDEDEFS":
            for k in range(len(d) // SIDEDEF.size):
                _, _, t, b, m, _ = SIDEDEF.unpack_from(d, k * SIDEDEF.size)
                tex_need |= {name8(x) for x in (t, b, m)}
        elif n == "THINGS":
            ednums |= {str(THING.unpack_from(d, k * THING.size)[3]) for k in range(len(d) // THING.size)}
        elif n == "SECTORS":
            for k in range(len(d) // SECTOR.size):
                _, _, f, c, _, _, _ = SECTOR.unpack_from(d, k * SECTOR.size)
                flat_need |= {name8(f), name8(c)}
    tex_need.discard(NO_TEXTURE)
    keys = [map_key(m) for m in maps]
    if a.mode == "commercial":
        # g_game.c looks SKY3 up first for every map, then SKY1 / SKY2 by map number.
        tex_need |= {SKY_COMMERCIAL_DEFAULT} | {"SKY1" if m < SKY2_FIRST_MAP else "SKY2" if m < SKY3_FIRST_MAP
                                                else "SKY3" for _, m in keys}
        flat_need |= {FINALE_FLAT_MAP[m] for _, m in keys if m in FINALE_FLAT_MAP}
    else:
        tex_need |= {f"SKY{e}" for e, _ in keys}
        flat_need |= {FINALE_FLAT_EPISODE[e] for e, _ in keys}
    sw_ep = SWITCH_EPISODE[a.mode]
    tex_need |= {n for s1, s2, e in switches if e <= sw_ep for n in (s1, s2)}

    texes = read_textures(lumps)
    tex_order = [t[0] for t in texes]
    missing_tex = sorted(tex_need - set(tex_order))
    if missing_tex:
        sys.exit(f"textures needed but not in TEXTURE1/2: {missing_tex}")
    closure_range([(e, s) for t, e, s in anims if t], tex_order, tex_need)
    # Texture 0 = "no texture" to the renderer (never drawn): the original first entry stays first.
    texes = [t for k, t in enumerate(texes) if k == NO_TEXTURE_INDEX or t[0] in tex_need]
    tex1, pnames, patch_need = build_textures(texes)

    fsecs, psecs, ssecs = sections(lumps, "F"), sections(lumps, "P"), sections(lumps, "S")
    flat_order = [n for i, n in enumerate(names) if in_sections(i, fsecs) and lumps[i][1]]
    missing_flat = sorted(flat_need - set(flat_order))
    if missing_flat:
        sys.exit(f"flats needed but not in F_START..F_END: {missing_flat}")
    closure_range([(e, s) for t, e, s in anims if not t], flat_order, flat_need)

    spr_need = sprite_closure(a.engine, ednums, a.mode, maps) if a.sprites == "used" else None

    # Demos: keep those on kept maps, alias the rest to the first kept one.
    demos = {n: d for n, d in lumps if n.startswith(DEMO_PREFIX)}

    def demo_map(d):
        e, m = d[DEMO_EPISODE_OFS], d[DEMO_MAP_OFS]
        return f"MAP{m:02d}" if a.mode == "commercial" else f"E{e}M{m}"
    good = [n for n, d in demos.items() if demo_map(d) in maps]
    if demos and not good:
        sys.exit(f"no demo on a kept map ({ {n: demo_map(d) for n, d in demos.items()} }): add one of those maps")

    out, stats = [], {}
    for i, (n, d) in enumerate(lumps):
        cat = None
        if i in map_of:
            cat = "map" if map_of[i] in maps else None
        elif in_sections(i, psecs):
            cat = "patch" if (not d or n in patch_need) else None
        elif in_sections(i, fsecs):
            cat = "flat" if (not d or n in flat_need) else None
        elif n == "TEXTURE1":
            d, cat = tex1, "texdefs"
        elif n == "TEXTURE2":
            cat = None
        elif n == "PNAMES":
            d, cat = pnames, "texdefs"
        elif n.startswith(DEMO_PREFIX):
            src = n if n in good else good[0]
            d = demos[src]
            if d and d[0] == DEMO_VERSION_FROM:
                d = bytes([DEMO_VERSION_TO]) + d[1:]
            cat = "demo" if n in good else "demo-alias"
        elif n in keep_sfx or (SFX_ALL in keep_sfx and n.startswith(SFX_PREFIX)):
            d, cat = resample_sfx(d, a.sfx_rate), "sfx"
        elif n in DROP_EXACT or n.startswith(DROP_PREFIXES):
            cat = None
        else:
            if in_sections(i, ssecs):
                cat = "sprite" if (not d or spr_need is None or n[:SPRITE_LEN] in spr_need) else None
            elif gfx_needed(n, a.mode, {e for e, _ in keys}, {m for _, m in keys}):
                cat = "other"
        if cat:
            out.append((n, d, cat))
            stats[cat] = stats.get(cat, 0) + (0 if cat == "demo-alias" else len(d))

    # Write: payloads, demo aliases sharing the kept demo's bytes, then the directory.
    body, dirents, demo_pos = bytearray(), [], {}
    for n, d, cat in out:
        if not d:
            dirents.append((0, 0, n))
            continue
        if cat.startswith("demo") and d in demo_pos:
            dirents.append((demo_pos[d], len(d), n))
            continue
        pos = HDR.size + len(body)
        body += d
        if cat.startswith("demo"):
            demo_pos[d] = pos
        dirents.append((pos, len(d), n))
    with open(a.out, "wb") as f:
        f.write(HDR.pack(magic, len(dirents), HDR.size + len(body)))
        f.write(body)
        for pos, size, n in dirents:
            f.write(DIRENT.pack(pos, size, raw8(n)))
    total = HDR.size + len(body) + DIRENT.size * len(dirents)
    print(f"{a.out}: {len(maps)} maps, {len(texes)} textures, {len(patch_need)} patches, "
          f"{len([1 for n, d, c in out if c == 'flat' and d])} flats, {total:,} B ({total / 2**20:.2f} MB)")
    if a.report:
        for c in sorted(stats, key=lambda c: -stats[c]):
            print(f"  {c:10s} {stats[c] / 2**20:7.3f} MB")
        print(f"  demos kept {good}, aliased {[n for n in demos if n not in good]}")


if __name__ == "__main__":
    main()
