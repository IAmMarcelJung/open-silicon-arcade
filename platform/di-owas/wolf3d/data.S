// SPDX-License-Identifier: Apache-2.0
// data.S - the Wolf3D data pack (shareware *.WL1, tools/mkpak.py) linked into the image
	.section .pak, "a"
	.balign 32
	.global pak_start, pak_end
pak_start:
	.incbin PAK_FILE
pak_end:
	.balign 4
