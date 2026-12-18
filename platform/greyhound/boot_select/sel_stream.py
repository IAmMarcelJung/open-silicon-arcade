#!/usr/bin/env python3
"""sel_stream.py OUT MASK COUNT: COUNT PAD_UART packets of MASK (rvsim -u stream for the selector test)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tools"))
from pad_stream import pkt  # noqa: E402

out, mask, count = sys.argv[1], int(sys.argv[2], 0), int(sys.argv[3])
open(out, "wb").write(pkt(mask) * count)
