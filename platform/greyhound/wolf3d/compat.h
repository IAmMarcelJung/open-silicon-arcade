// compat.h — forced include (C++): newlib declares itoa/ltoa, wl_def.h defines its own static ones.
#define itoa newlib_itoa
#define ltoa newlib_ltoa
#include <stdlib.h>
#undef itoa
#undef ltoa
#include "fb_view.h"

// Error screens: console colours when the fb byte is a hardware palette index (FB_PALETTE pal_en / tag).
#if FB_PAL_EN || FB_PAL_TAG
#define CONSOLE_COLOURS() fb_palette_console()
#else
#define CONSOLE_COLOURS() ((void)0)
#endif
