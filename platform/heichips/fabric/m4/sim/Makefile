F    = ../../heichips25-fazyrv-exotiny/FazyRV-ExoTiny
CC   = riscv-none-elf-gcc
ARCH = -march=rv32i -mabi=ilp32
FLASH_WORDS = 32768

m4_test.hex: m4_test.c start.S riscv.ld
	$(CC) $(ARCH) -O2 -ffreestanding -nostdlib -T riscv.ld -Wl,--build-id=none -o m4_test.elf start.S m4_test.c -lgcc
	riscv-none-elf-objcopy -O binary m4_test.elf m4_test.bin
	python3 $(F)/sim/firmware/makehex.py m4_test.bin $(FLASH_WORDS) > $@
