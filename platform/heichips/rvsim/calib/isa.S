.section .text
.global isa_kernel
isa_kernel:
  li t0, 0x10001000
  la t1, romdat
  li a1, 0x8765abcd
  slli a2, a1, 0
  slli a2, a1, 1
  slli a2, a1, 2
  slli a2, a1, 3
  slli a2, a1, 4
  slli a2, a1, 5
  slli a2, a1, 6
  slli a2, a1, 7
  slli a2, a1, 8
  slli a2, a1, 9
  slli a2, a1, 10
  slli a2, a1, 11
  slli a2, a1, 12
  slli a2, a1, 13
  slli a2, a1, 14
  slli a2, a1, 15
  slli a2, a1, 16
  slli a2, a1, 17
  slli a2, a1, 18
  slli a2, a1, 19
  slli a2, a1, 20
  slli a2, a1, 21
  slli a2, a1, 22
  slli a2, a1, 23
  slli a2, a1, 24
  slli a2, a1, 25
  slli a2, a1, 26
  slli a2, a1, 27
  slli a2, a1, 28
  slli a2, a1, 29
  slli a2, a1, 30
  slli a2, a1, 31
  srli a2, a1, 0
  srli a2, a1, 1
  srli a2, a1, 2
  srli a2, a1, 3
  srli a2, a1, 4
  srli a2, a1, 5
  srli a2, a1, 6
  srli a2, a1, 7
  srli a2, a1, 8
  srli a2, a1, 9
  srli a2, a1, 10
  srli a2, a1, 11
  srli a2, a1, 12
  srli a2, a1, 13
  srli a2, a1, 14
  srli a2, a1, 15
  srli a2, a1, 16
  srli a2, a1, 17
  srli a2, a1, 18
  srli a2, a1, 19
  srli a2, a1, 20
  srli a2, a1, 21
  srli a2, a1, 22
  srli a2, a1, 23
  srli a2, a1, 24
  srli a2, a1, 25
  srli a2, a1, 26
  srli a2, a1, 27
  srli a2, a1, 28
  srli a2, a1, 29
  srli a2, a1, 30
  srli a2, a1, 31
  srai a2, a1, 0
  srai a2, a1, 1
  srai a2, a1, 2
  srai a2, a1, 3
  srai a2, a1, 4
  srai a2, a1, 5
  srai a2, a1, 6
  srai a2, a1, 7
  srai a2, a1, 8
  srai a2, a1, 9
  srai a2, a1, 10
  srai a2, a1, 11
  srai a2, a1, 12
  srai a2, a1, 13
  srai a2, a1, 14
  srai a2, a1, 15
  srai a2, a1, 16
  srai a2, a1, 17
  srai a2, a1, 18
  srai a2, a1, 19
  srai a2, a1, 20
  srai a2, a1, 21
  srai a2, a1, 22
  srai a2, a1, 23
  srai a2, a1, 24
  srai a2, a1, 25
  srai a2, a1, 26
  srai a2, a1, 27
  srai a2, a1, 28
  srai a2, a1, 29
  srai a2, a1, 30
  srai a2, a1, 31
  li a3, 0
  sll a2, a1, a3
  li a3, 1
  sll a2, a1, a3
  li a3, 2
  sll a2, a1, a3
  li a3, 3
  sll a2, a1, a3
  li a3, 4
  sll a2, a1, a3
  li a3, 5
  sll a2, a1, a3
  li a3, 6
  sll a2, a1, a3
  li a3, 7
  sll a2, a1, a3
  li a3, 8
  sll a2, a1, a3
  li a3, 9
  sll a2, a1, a3
  li a3, 10
  sll a2, a1, a3
  li a3, 11
  sll a2, a1, a3
  li a3, 12
  sll a2, a1, a3
  li a3, 13
  sll a2, a1, a3
  li a3, 14
  sll a2, a1, a3
  li a3, 15
  sll a2, a1, a3
  li a3, 16
  sll a2, a1, a3
  li a3, 17
  sll a2, a1, a3
  li a3, 18
  sll a2, a1, a3
  li a3, 19
  sll a2, a1, a3
  li a3, 20
  sll a2, a1, a3
  li a3, 21
  sll a2, a1, a3
  li a3, 22
  sll a2, a1, a3
  li a3, 23
  sll a2, a1, a3
  li a3, 24
  sll a2, a1, a3
  li a3, 25
  sll a2, a1, a3
  li a3, 26
  sll a2, a1, a3
  li a3, 27
  sll a2, a1, a3
  li a3, 28
  sll a2, a1, a3
  li a3, 29
  sll a2, a1, a3
  li a3, 30
  sll a2, a1, a3
  li a3, 31
  sll a2, a1, a3
  li a3, 0
  srl a2, a1, a3
  li a3, 1
  srl a2, a1, a3
  li a3, 2
  srl a2, a1, a3
  li a3, 3
  srl a2, a1, a3
  li a3, 4
  srl a2, a1, a3
  li a3, 5
  srl a2, a1, a3
  li a3, 6
  srl a2, a1, a3
  li a3, 7
  srl a2, a1, a3
  li a3, 8
  srl a2, a1, a3
  li a3, 9
  srl a2, a1, a3
  li a3, 10
  srl a2, a1, a3
  li a3, 11
  srl a2, a1, a3
  li a3, 12
  srl a2, a1, a3
  li a3, 13
  srl a2, a1, a3
  li a3, 14
  srl a2, a1, a3
  li a3, 15
  srl a2, a1, a3
  li a3, 16
  srl a2, a1, a3
  li a3, 17
  srl a2, a1, a3
  li a3, 18
  srl a2, a1, a3
  li a3, 19
  srl a2, a1, a3
  li a3, 20
  srl a2, a1, a3
  li a3, 21
  srl a2, a1, a3
  li a3, 22
  srl a2, a1, a3
  li a3, 23
  srl a2, a1, a3
  li a3, 24
  srl a2, a1, a3
  li a3, 25
  srl a2, a1, a3
  li a3, 26
  srl a2, a1, a3
  li a3, 27
  srl a2, a1, a3
  li a3, 28
  srl a2, a1, a3
  li a3, 29
  srl a2, a1, a3
  li a3, 30
  srl a2, a1, a3
  li a3, 31
  srl a2, a1, a3
  li a3, 0
  sra a2, a1, a3
  li a3, 1
  sra a2, a1, a3
  li a3, 2
  sra a2, a1, a3
  li a3, 3
  sra a2, a1, a3
  li a3, 4
  sra a2, a1, a3
  li a3, 5
  sra a2, a1, a3
  li a3, 6
  sra a2, a1, a3
  li a3, 7
  sra a2, a1, a3
  li a3, 8
  sra a2, a1, a3
  li a3, 9
  sra a2, a1, a3
  li a3, 10
  sra a2, a1, a3
  li a3, 11
  sra a2, a1, a3
  li a3, 12
  sra a2, a1, a3
  li a3, 13
  sra a2, a1, a3
  li a3, 14
  sra a2, a1, a3
  li a3, 15
  sra a2, a1, a3
  li a3, 16
  sra a2, a1, a3
  li a3, 17
  sra a2, a1, a3
  li a3, 18
  sra a2, a1, a3
  li a3, 19
  sra a2, a1, a3
  li a3, 20
  sra a2, a1, a3
  li a3, 21
  sra a2, a1, a3
  li a3, 22
  sra a2, a1, a3
  li a3, 23
  sra a2, a1, a3
  li a3, 24
  sra a2, a1, a3
  li a3, 25
  sra a2, a1, a3
  li a3, 26
  sra a2, a1, a3
  li a3, 27
  sra a2, a1, a3
  li a3, 28
  sra a2, a1, a3
  li a3, 29
  sra a2, a1, a3
  li a3, 30
  sra a2, a1, a3
  li a3, 31
  sra a2, a1, a3
  slt a2, a1, a3
  sltu a2, a1, a3
  xor a2, a1, a3
  and a2, a1, a3
  or a2, a1, a3
  add a2, a1, a3
  sub a2, a1, a3
  slti a2, a1, 5
  sltiu a2, a1, 5
  xori a2, a1, 5
  ori a2, a1, 5
  andi a2, a1, 5
  lb a2, 0(t0)
  lbu a2, 0(t0)
  lb a2, 1(t0)
  lbu a2, 1(t0)
  lb a2, 2(t0)
  lbu a2, 2(t0)
  lb a2, 3(t0)
  lbu a2, 3(t0)
  lh a2, 0(t0)
  lhu a2, 0(t0)
  lh a2, 2(t0)
  lhu a2, 2(t0)
  lw a2, 0(t0)
  lb a2, 0(t1)
  lbu a2, 0(t1)
  lb a2, 1(t1)
  lbu a2, 1(t1)
  lb a2, 2(t1)
  lbu a2, 2(t1)
  lb a2, 3(t1)
  lbu a2, 3(t1)
  lh a2, 0(t1)
  lhu a2, 0(t1)
  lh a2, 2(t1)
  lhu a2, 2(t1)
  lw a2, 0(t1)
  sb a1, 0(t0)
  sb a1, 1(t0)
  sb a1, 2(t0)
  sb a1, 3(t0)
  sh a1, 0(t0)
  sh a1, 2(t0)
  sw a1, 0(t0)
  beq a1, a1, 1f
1:
  bne a1, a1, 2f
2:
  blt a1, a1, 3f
3:
  bltu a1, a2, 4f
4:
  bgeu a1,a2,5f
5:
  ret
.section .rodata
.balign 4
romdat: .word 0x89abcdef
