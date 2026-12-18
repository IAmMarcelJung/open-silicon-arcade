# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# nextpnr --pre-route script (bitstreams/gf180/build.sh, recipe loopsw-*): bind the loop nets of loopsw_top to the
# blank fabric's default-mux paths (loop_paths.json next to this file, tools/loopsw_lock.py), locked, so the router
# leaves them and routes nothing else through their wires.
# ctx and STRENGTH_LOCKED are given by nextpnr.
import json
import os

paths = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "loop_paths.json")))
hops = {(a, b) for sinks in paths.values() for s in sinks for a, b in zip(s["wires"], s["wires"][1:])}
pips = {}
for p in ctx.getPips():  # noqa: F821  (getPipsDownhill's iterator is not iterable from Python)
    k = (str(ctx.getPipSrcWire(p)), str(ctx.getPipDstWire(p)))  # noqa: F821
    if k in hops:
        pips.setdefault(k, []).append(p)
for name, sinks in paths.items():
    net = ctx.nets[name]  # noqa: F821
    for s in sinks:
        w = s["wires"]
        if ctx.getBoundWireNet(w[0]) is None:  # noqa: F821
            ctx.bindWire(w[0], net, STRENGTH_LOCKED)  # noqa: F821
        for a, b in zip(w, w[1:]):
            pip = pips.get((a, b), [])
            if len(pip) != 1:
                raise RuntimeError(f"lock_route: {len(pip)} pips {a} -> {b}")
            if ctx.getBoundPipNet(pip[0]) is None:  # noqa: F821
                ctx.bindPip(pip[0], net, STRENGTH_LOCKED)  # noqa: F821
    print(f"lock_route: {name}: {len(sinks)} sinks locked")
