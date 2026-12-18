// SPDX-License-Identifier: Apache-2.0
// fastmem.S - word-wide memcpy/memset for RV32E (newlib nano's versions copy byte by byte).
// On DI-OWAS every PSRAM access costs ~45-53 cycles whatever its width, so 4 bytes per access is ~4x faster.
// Each function sits in its own .text.<name> section so the Makefile's SRAM_TEXT can place it in SRAM0.

	.option nopic

// void *memcpy(void *dst, const void *src, size_t n)
	.section .text.memcpy, "ax"
	.global memcpy
	.type	memcpy, @function
	.align	2
memcpy:
	mv	t1, a0			// t1 = dst cursor, a0 = return value
	xor	t0, a0, a1
	andi	t0, t0, 3
	bnez	t0, .Lmc_bytes		// different alignment: byte copy
	li	t0, 8
	bltu	a2, t0, .Lmc_bytes	// short: byte copy
.Lmc_head:				// copy bytes until dst (and src) are word aligned
	andi	t0, t1, 3
	beqz	t0, .Lmc_words
	lbu	t2, 0(a1)
	sb	t2, 0(t1)
	addi	a1, a1, 1
	addi	t1, t1, 1
	addi	a2, a2, -1
	j	.Lmc_head
.Lmc_words:
	li	t0, 16
	bltu	a2, t0, .Lmc_w1
.Lmc_w4:				// 4 words per iteration
	lw	a3, 0(a1)
	lw	a4, 4(a1)
	lw	a5, 8(a1)
	lw	t2, 12(a1)
	sw	a3, 0(t1)
	sw	a4, 4(t1)
	sw	a5, 8(t1)
	sw	t2, 12(t1)
	addi	a1, a1, 16
	addi	t1, t1, 16
	addi	a2, a2, -16
	bgeu	a2, t0, .Lmc_w4
.Lmc_w1:
	li	t0, 4
	bltu	a2, t0, .Lmc_bytes
	lw	a3, 0(a1)
	sw	a3, 0(t1)
	addi	a1, a1, 4
	addi	t1, t1, 4
	addi	a2, a2, -4
	j	.Lmc_w1
.Lmc_bytes:
	beqz	a2, .Lmc_done
.Lmc_b:
	lbu	t2, 0(a1)
	sb	t2, 0(t1)
	addi	a1, a1, 1
	addi	t1, t1, 1
	addi	a2, a2, -1
	bnez	a2, .Lmc_b
.Lmc_done:
	ret
	.size	memcpy, .-memcpy

// void *memset(void *dst, int c, size_t n)
	.section .text.memset, "ax"
	.global memset
	.type	memset, @function
	.align	2
memset:
	mv	t1, a0
	andi	a1, a1, 0xff
	li	t0, 8
	bltu	a2, t0, .Lms_bytes
	slli	t0, a1, 8		// replicate the byte into a word
	or	a1, a1, t0
	slli	t0, a1, 16
	or	a1, a1, t0
.Lms_head:
	andi	t0, t1, 3
	beqz	t0, .Lms_words
	sb	a1, 0(t1)
	addi	t1, t1, 1
	addi	a2, a2, -1
	j	.Lms_head
.Lms_words:
	li	t0, 16
	bltu	a2, t0, .Lms_w1
.Lms_w4:
	sw	a1, 0(t1)
	sw	a1, 4(t1)
	sw	a1, 8(t1)
	sw	a1, 12(t1)
	addi	t1, t1, 16
	addi	a2, a2, -16
	bgeu	a2, t0, .Lms_w4
.Lms_w1:
	li	t0, 4
	bltu	a2, t0, .Lms_bytes
	sw	a1, 0(t1)
	addi	t1, t1, 4
	addi	a2, a2, -4
	j	.Lms_w1
.Lms_bytes:
	beqz	a2, .Lms_done
.Lms_b:
	sb	a1, 0(t1)
	addi	t1, t1, 1
	addi	a2, a2, -1
	bnez	a2, .Lms_b
.Lms_done:
	ret
	.size	memset, .-memset
