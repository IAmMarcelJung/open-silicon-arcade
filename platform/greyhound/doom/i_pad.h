/* i_pad.h — SNES pad (PAD_UART) input, PAD=1 builds. */
#ifndef I_PAD_H
#define I_PAD_H

void I_PadInit(void);
void I_PadTic(void);   // poll + post key events; call per tic

#endif
