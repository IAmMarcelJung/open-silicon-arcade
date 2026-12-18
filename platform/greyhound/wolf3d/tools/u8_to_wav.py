#!/usr/bin/env python3
"""u8_to_wav.py IN.u8 OUT.wav [RATE]: rvsim -F audio.u8 (unsigned 8-bit mono) -> WAV.

RATE default = F_CPU / 2048 (audio_i2s at 25.175 MHz). Prints length, active share and peak.
"""
import sys
import wave

F_CPU_DEFAULT = 25175000
AUD_TICK_CLKS = 2048
SMP_MID = 128


def main():
    src, dst = sys.argv[1], sys.argv[2]
    rate = int(sys.argv[3]) if len(sys.argv) > 3 else F_CPU_DEFAULT // AUD_TICK_CLKS
    data = open(src, "rb").read()
    with wave.open(dst, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(rate)
        w.writeframes(data)
    active = sum(1 for b in data if b != SMP_MID)
    peak = max((abs(b - SMP_MID) for b in data), default=0)
    clipped = sum(1 for b in data if b in (0, 255))
    print(f"{dst}: {len(data)} samples = {len(data) / rate:.1f} s at {rate} Hz, "
          f"non-silent {100 * active / max(len(data), 1):.1f}%, peak {peak}/{SMP_MID}, clipped {clipped}")


if __name__ == "__main__":
    main()
