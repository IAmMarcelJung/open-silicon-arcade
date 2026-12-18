// SPDX-License-Identifier: Apache-2.0
// wad.S - the (stripped) WAD linked into the image
	.section .wad, "a"
	.balign 32
	.global wad_start, wad_end
wad_start:
	.incbin WAD_FILE
wad_end:
	.balign 4
