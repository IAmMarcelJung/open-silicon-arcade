#ifndef ILI9341_H
#define ILI9341_H
/* ILI9341 commands and start-up timing (lcd.c of HeiChips ExoTiny and gf180). */

#define CMD_SWRESET 0x01U
#define CMD_SLPOUT  0x11U
#define CMD_DISPON  0x29U
#define CMD_CASET   0x2AU
#define CMD_PASET   0x2BU
#define CMD_RAMWR   0x2CU
#define CMD_MADCTL  0x36U
#define CMD_COLMOD  0x3AU
#define MADCTL_LANDSCAPE_BGR 0x28U   /* MV | BGR */
#define COLMOD_RGB565        0x55U
#define SWRESET_MS  5U
#define SLPOUT_MS   120U
#define MS_PER_S    1000U

#endif
