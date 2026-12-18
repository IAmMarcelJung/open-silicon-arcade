# config.mk — single source of truth for SoC clock + UART baud.
# Included by firmware.mk, pico.mk and doom/Makefile. Flows to the firmware
# prescaler/tic timer (-DF_CPU/-DBAUDRATE), the boot clock, and the console rate.
# F_CPU: nominal project_clk in Hz. 1000000 for bring-up; 25175000 (VGA pixel
# clock) is the real default. PWM can't hit every freq exactly, so on-wire baud
# drifts a few % — within tolerance.
ifndef CONFIG_MK_INCLUDED
CONFIG_MK_INCLUDED := 1

F_CPU    ?= 25175000
BAUDRATE ?= 115200

endif
