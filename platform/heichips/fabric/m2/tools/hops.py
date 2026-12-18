#!/usr/bin/env python3
"""Per-net routing hops from a nextpnr-fabulous routed json: switch-matrix mux stages and tiles."""
import json, re, sys

WIRE_PIP = re.compile(r'(BEG\w*\.\w*(END|MID)\w*)$|top2bot|bot2top')

def main(path):
    mod = list(json.load(open(path))['modules'].values())[0]
    print(f"{'net':12s} {'muxes':>5s} {'SM tiles':>8s}  path")
    for name, v in sorted(mod['netnames'].items()):
        r = v.get('attributes', {}).get('ROUTING')
        if not r or name.startswith('$'):
            continue
        parts = r.split(';')
        pips = [p for p in parts[1::3] if p]
        mux = [p for p in pips if not WIRE_PIP.search(p.split('/', 1)[1])]
        tiles = []
        for p in mux:
            t = p.split('/')[0]
            if not tiles or tiles[-1] != t:
                tiles.append(t)
        print(f"{name:12s} {len(mux):5d} {len(tiles):8d}  {' > '.join(tiles)}")

if __name__ == '__main__':
    main(sys.argv[1])
