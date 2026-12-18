# Settings record in the boot flash (Doom + Wolf3D)

One small record keeps player settings (now: sound effects volume) across power cycles. The laptop writes
it, and each game reads it once at boot. The SoC cannot write it: its flash controller (EF_QSPI_XIP_CTRL)
only reads (EBh hard-wired, no write data path), so a game cannot save settings itself.

## Where
`0x3FF000`, the last 4 KB sector of the 4 MB boot flash. Every board image ends below it (Doom 0x3ED82E at
most, Wolf3D ~0x22CBF7), and both Makefiles refuse an image that reaches it. `program_flash` erases only
sectors an image spans, so reflashing a game keeps the record. Other flash sizes: the last sector,
`FLASH_SIZE - 0x1000` (builds pass `-DCFG_FLASH_ADDR`; 8 MB = `0x7FF000`, also Doom's `SND_LAYOUT=big`
and the multi-game `make combo`). Both games share the one record. `make set-volume VOL=n` in a game's directory
writes where that build's firmware reads (`FLASH_SIZE - 0x1000`): pass the same `FLASH_SIZE` as for the image
(combos: `FLASH_SIZE=8388608` / `16777216`), or `CFG_ADDR=`. pico.mk alone (no game build) writes the last sector of
the fitted chip (JEDEC size).

## Format (v1, 16 bytes at the sector start, little-endian)
| offset | type | field |
|---|---|---|
| 0 | u32 | magic `0x46434847` ("GHCF") |
| 4 | u8 | version (1) |
| 5 | u8 | size of the record incl. CRC (16; later versions only grow) |
| 6 | u8 | sfx_vol 0..15, `0xFF` = unset |
| 7 | u8 | music_vol (reserved), `0xFF` = unset |
| 8 | u8[4] | reserved, `0xFF` |
| 12 | u32 | CRC-32 IEEE (zlib.crc32) over bytes 0..size-5 |

The game falls back to its build default when the sector is erased or the magic, version, size or CRC is
wrong. It does the same when a field is unset or out of range. Readers accept version >= 1 with size >= 16
and use only the fields they know.

## Volume scale
0..15, linear amplitude, 8 = the original level (gain = vol / 8), 0 = mute. It is Doom's own Options ->
Sound Volume scale, so the menu, the pad and the record all agree. Build default `SND_VOL` = 4 (-6 dB).

## Use
- Laptop, SoC unpowered as for flashing: `make set-volume VOL=n` (pico.mk). It rewrites only that sector.
- Pad (both games, live, not saved): hold Select, then L = one step quieter, R = one step louder. L/R do
  not reach the game while Select is held. Releasing Select does its own action (Doom: automap,
  Wolf3D: next weapon) only when no L/R came in between. A change applies to newly started sounds.
- Firmware: `cfg_load(&c)` / `cfg_sfx_vol(def)` (`cfg_store.c/.h`); `cfg_record.py gen|show` builds or
  decodes a sector image.
