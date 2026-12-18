#!/usr/bin/env python3
"""Regenerate the HeiChips 2025 fabric tile RTL (not in the tapeout repo) with the pinned FABulous 2.0.0.

Works on a copy: <out>/fabrics/classic_fabric_heichips25 + <out>/ip/fabulous-tiles/tiles/classic.
Validation: the regenerated fabric top and bitstream spec must equal the taped-out ones in user_designs.
Usage: gen_tiles.py <tapeout clone> <out dir>
"""
import os, sys, shutil, pickle, pathlib, filecmp

from fabulous.fabulous_settings import init_context
from fabulous.fabric_generator.parser import parse_csv
from fabulous.fabric_generator.gen_fabric.gen_switchmatrix import genTileSwitchMatrix
from fabulous.fabric_generator.gen_fabric.gen_configmem import generateConfigMem
from fabulous.fabric_generator.gen_fabric.gen_tile import generateTile, generateSuperTile
from fabulous.fabric_generator.gen_fabric.gen_fabric import generateFabric
from fabulous.fabric_generator.code_generator.code_generator_Verilog import VerilogCodeGenerator
from fabulous.fabric_cad.gen_bitstream_spec import generateBitstreamSpec

FABRIC = "classic_fabric_heichips25"

def main(tapeout, out):
    tapeout, out = pathlib.Path(tapeout).resolve(), pathlib.Path(out).resolve()
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(tapeout / "fabrics" / FABRIC, out / "fabrics" / FABRIC)
    shutil.copytree(tapeout / "ip/fabulous-tiles/tiles/classic", out / "ip/fabulous-tiles/tiles/classic")
    shutil.copytree(tapeout / "ip/fabulous-tiles/primitives", out / "ip/fabulous-tiles/primitives")
    os.chdir(out / "fabrics" / FABRIC)
    os.environ["FAB_PROJ_DIR"] = "."
    init_context(api_mode=True)
    w = VerilogCodeGenerator()
    fabric = parse_csv.parseFabricCSV(pathlib.Path(f"{FABRIC}.csv"))
    files = []
    for name, tile in fabric.tileDic.items():
        d = pathlib.Path(tile.tileDir).parent
        w.outFileName = d / f"{name}_switch_matrix.v"; genTileSwitchMatrix(w, fabric, tile, False); files.append(w.outFileName)
        w.outFileName = d / f"{name}_ConfigMem.v"; generateConfigMem(w, fabric, tile, d / f"{name}_ConfigMem.csv")
        if (d / f"{name}_ConfigMem.csv").exists():
            files.append(w.outFileName)
        w.outFileName = d / f"{name}.v"; generateTile(w, fabric, tile); files.append(w.outFileName)
    for name, st in fabric.superTileDic.items():
        d = pathlib.Path(st.tileDir).parent
        w.outFileName = d / f"{name}.v"; generateSuperTile(w, fabric, st); files.append(w.outFileName)
    fabric.name = FABRIC
    w.outFileName = out / f"{FABRIC}.v"; generateFabric(w, fabric)
    spec = generateBitstreamSpec(fabric)
    ref = tapeout / f"user_designs/fabrics/{FABRIC}/macro/ihp-sg13g2/fabulous"
    same_v = filecmp.cmp(out / f"{FABRIC}.v", ref / f"{FABRIC}.v", shallow=False)
    same_spec = spec == pickle.load(open(ref / "bitStreamSpec.bin", "rb"))
    (out / "tiles.f").write_text("\n".join(str(pathlib.Path(f).resolve().relative_to(out)) for f in files) + "\n")
    print(f"tiles: {len(fabric.tileDic)} + supertiles {len(fabric.superTileDic)}, files {len(files)}")
    print(f"fabric top equal to taped-out: {same_v}; bitstream spec equal: {same_spec}")
    return 0 if same_spec and same_v else 1

if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
