#!/usr/bin/env bash
# soc_power.sh — switch the SoC IO+CORE supplies via the USB relay that replaces
# the breakout's power jumpers (dcttech "USB-Relay-2", 16c0:05df, Debian `usbrelay`).
#
# Wiring (COM + NO, so relay idle or unpowered = SoC OFF; the SoC powers up only via "on"):
#   CH_IO   -> J4 pins 2-3  (breakout 3V3: SoC IO pads + 1V2 LDO input)
#   CH_CORE -> J5 pins 2-3  (LDO out -> SoC 1V2 core)
#   J4/J5 pin 1 is GND: never wire it.
#
# Usage: soc_power.sh off|on|status|detect
#   SOC_RELAY_ID=<id>  pick the board when several are attached
#   PICO=<cmd>         mpremote command (default mpremote); utils on the Pico (make push-utils)
#   SOC_POWER_NO_PICO=1  switch without quiescing the Pico pins first (no Pico attached)
# off/on first quiesce the Pico's SoC-facing pins (utils.soc_quiesce: reset low, clock
# stopped, the rest high-Z): a pin driven while a rail switches back-powers the SoC, and
# after `make soc-off` the flash bus is parked LOW, which must be released before "on".
# Pico-side checks live in utils.py (soc_power_check); `make soc-off` / `make soc-on`
# (pico.mk) wrap both.
set -euo pipefail

CH_IO=1
CH_CORE=2
RAIL_ON=1          # coil on:  NO closes -> rail on
RAIL_OFF=0         # coil off: NO open   -> rail off (also relay unpowered / USB glitch)
OFF_SETTLE_S=0.5   # rails discharge
ON_SETTLE_S=0.2    # 3V3 + 1V2 LDO come up
MIN_OFF_S=10       # rails stay off at least this long before "on" (bench 2026-11-23: short off = stuck config)
OFF_STAMP=${XDG_RUNTIME_DIR:-/tmp}/soc_power_off_stamp

PICO=${PICO:-mpremote}
QUIESCE="import sys; sys.modules.pop('utils', None); from utils import soc_quiesce; soc_quiesce()"
QUIESCE_OK="SoC quiesced"

die() { echo "soc_power: $*" >&2; exit 1; }

# Fail closed: no relay switch while the Pico pin state is unknown.
pico_quiesce() {
  [ "${SOC_POWER_NO_PICO:-0}" = 1 ] && return 0
  local out
  out=$($PICO exec "$QUIESCE" 2>&1) || die "Pico quiesce failed (SOC_POWER_NO_PICO=1 skips): $out"
  grep -q "$QUIESCE_OK" <<<"$out" || die "Pico quiesce failed: $out"
}

# One "ID_CH=STATE" line per relay; usbrelay's chatter goes to stderr.
states() { usbrelay 2>/dev/null || true; }

relay_id() {
  if [ -n "${SOC_RELAY_ID:-}" ]; then echo "$SOC_RELAY_ID"; return; fi
  command -v usbrelay >/dev/null || die "usbrelay not installed (sudo apt install usbrelay)"
  local ids
  ids=$(states | sed -nE 's/^(.+)_[0-9]+=[01]$/\1/p' | sort -u)
  [ -n "$ids" ] || die "no relay board found (lsusb shows 16c0:05df? user in plugdev group?)"
  [ "$(wc -l <<<"$ids")" -eq 1 ] || die "several relay boards: $(tr '\n' ' ' <<<"$ids")- set SOC_RELAY_ID"
  echo "$ids"
}

get_ch() { states | awk -F= -v key="${ID}_$1" '$1 == key { print $2 }'; }

set_ch() {
  local out
  out=$(usbrelay "${ID}_$1=$2" 2>&1) || die "usbrelay ${ID}_$1=$2 failed: $out"
  [ "$(get_ch "$1")" = "$2" ] || die "relay ${ID}_$1 did not switch to $2"
}

case "${1:-status}" in
  detect)
    relay_id ;;
  off)
    ID=$(relay_id)
    pico_quiesce
    set_ch "$CH_IO" "$RAIL_OFF"    # IO first: 3V3 + LDO input drop together (= USB unplug)
    set_ch "$CH_CORE" "$RAIL_OFF"  # then cut core off from IO-pad back-power
    sleep "$OFF_SETTLE_S"
    date +%s >"$OFF_STAMP"
    echo "SoC supply OFF (relay $ID)" ;;
  on)
    ID=$(relay_id)
    if [ -r "$OFF_STAMP" ]; then      # honour the minimum off time since the last "off"
      wait_s=$(( MIN_OFF_S - ($(date +%s) - $(cat "$OFF_STAMP")) ))
      [ "$wait_s" -gt 0 ] && sleep "$wait_s"
    fi
    pico_quiesce                   # releases the parked (LOW) flash bus: the flash CLK pad has no OE
    set_ch "$CH_CORE" "$RAIL_ON"   # core path first, LDO still unpowered
    set_ch "$CH_IO" "$RAIL_ON"     # then IO + LDO ramp from one source (= USB plug-in)
    sleep "$ON_SETTLE_S"
    echo "SoC supply ON (relay $ID)" ;;
  status)
    ID=$(relay_id)
    io=$(get_ch "$CH_IO"); core=$(get_ch "$CH_CORE")
    case "$io$core" in
      "$RAIL_ON$RAIL_ON")   supply=ON ;;
      "$RAIL_OFF$RAIL_OFF") supply=OFF ;;
      *)                    supply=MIXED ;;
    esac
    echo "relay $ID: IO(ch$CH_IO)=$io CORE(ch$CH_CORE)=$core -> SoC supply $supply" ;;
  *)
    echo "usage: $0 off|on|status|detect" >&2; exit 2 ;;
esac
