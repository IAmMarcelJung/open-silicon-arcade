// SDL.h — minimal SDL 1.2 subset for Wolf4SDL on greyhound_v1 (no OS, no input, no audio).
// Video: 8-bit surfaces in RAM; a full-surface blit to the screen + SDL_Flip shows it on the
// fabric framebuffer (sdl_shim.cpp). Events: no input (the game runs its demo loop).
#ifndef GH_SDL_H
#define GH_SDL_H

#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdlib.h>
#include <alloca.h>

typedef uint8_t  Uint8;
typedef int8_t   Sint8;
typedef uint16_t Uint16;
typedef int16_t  Sint16;
typedef uint32_t Uint32;
typedef int32_t  Sint32;

#define SDL_INIT_VIDEO       0x00000020u
#define SDL_INIT_AUDIO       0x00000010u
#define SDL_INIT_JOYSTICK    0x00000200u
#define SDL_INIT_NOPARACHUTE 0x00100000u

#define SDL_SWSURFACE  0x00000000u
#define SDL_HWSURFACE  0x00000001u
#define SDL_HWPALETTE  0x20000000u
#define SDL_DOUBLEBUF  0x40000000u
#define SDL_FULLSCREEN 0x80000000u
#define SDL_LOGPAL     0x01
#define SDL_PHYSPAL    0x02
#define SDL_MUSTLOCK(s) 0

#define SDL_DISABLE 0
#define SDL_IGNORE  0
#define SDL_ENABLE  1

typedef struct { Uint8 r, g, b, unused; } SDL_Color;
typedef struct { int ncolors; SDL_Color *colors; } SDL_Palette;
typedef struct {
    SDL_Palette *palette;
    Uint8 BitsPerPixel;
    Uint8 BytesPerPixel;
} SDL_PixelFormat;
typedef struct {
    Uint32 flags;
    SDL_PixelFormat *format;
    int w, h;
    Uint16 pitch;
    void *pixels;
} SDL_Surface;
typedef struct { Sint16 x, y; Uint16 w, h; } SDL_Rect;
typedef struct { SDL_PixelFormat *vfmt; } SDL_VideoInfo;

typedef enum {
    SDLK_UNKNOWN = 0, SDLK_BACKSPACE = 8, SDLK_TAB = 9, SDLK_RETURN = 13, SDLK_PAUSE = 19,
    SDLK_ESCAPE = 27, SDLK_SPACE = 32,
    SDLK_0 = '0', SDLK_1, SDLK_2, SDLK_3, SDLK_4, SDLK_5, SDLK_6, SDLK_7, SDLK_8, SDLK_9,
    SDLK_a = 'a', SDLK_b, SDLK_c, SDLK_d, SDLK_e, SDLK_f, SDLK_g, SDLK_h, SDLK_i, SDLK_j, SDLK_k,
    SDLK_l, SDLK_m, SDLK_n, SDLK_o, SDLK_p, SDLK_q, SDLK_r, SDLK_s, SDLK_t, SDLK_u, SDLK_v,
    SDLK_w, SDLK_x, SDLK_y, SDLK_z,
    SDLK_DELETE = 127,
    SDLK_KP0 = 256, SDLK_KP1, SDLK_KP2, SDLK_KP3, SDLK_KP4, SDLK_KP5, SDLK_KP6, SDLK_KP7,
    SDLK_KP8, SDLK_KP9, SDLK_KP_PERIOD, SDLK_KP_DIVIDE, SDLK_KP_MULTIPLY, SDLK_KP_MINUS,
    SDLK_KP_PLUS, SDLK_KP_ENTER, SDLK_KP_EQUALS,
    SDLK_UP, SDLK_DOWN, SDLK_RIGHT, SDLK_LEFT, SDLK_INSERT, SDLK_HOME, SDLK_END, SDLK_PAGEUP,
    SDLK_PAGEDOWN,
    SDLK_F1, SDLK_F2, SDLK_F3, SDLK_F4, SDLK_F5, SDLK_F6, SDLK_F7, SDLK_F8, SDLK_F9, SDLK_F10,
    SDLK_F11, SDLK_F12, SDLK_F13, SDLK_F14, SDLK_F15,
    SDLK_NUMLOCK = 300, SDLK_CAPSLOCK, SDLK_SCROLLOCK, SDLK_RSHIFT, SDLK_LSHIFT, SDLK_RCTRL,
    SDLK_LCTRL, SDLK_RALT, SDLK_LALT,
    SDLK_PRINT = 316,
    SDLK_LAST = 323
} SDLKey;

typedef enum {
    KMOD_NONE = 0, KMOD_LSHIFT = 0x0001, KMOD_RSHIFT = 0x0002, KMOD_NUM = 0x1000, KMOD_CAPS = 0x2000
} SDLMod;
#define KMOD_SHIFT (KMOD_LSHIFT | KMOD_RSHIFT)

enum { SDL_NOEVENT = 0, SDL_KEYDOWN = 2, SDL_KEYUP, SDL_MOUSEMOTION, SDL_MOUSEBUTTONDOWN,
       SDL_MOUSEBUTTONUP, SDL_JOYAXISMOTION, SDL_JOYBALLMOTION, SDL_JOYHATMOTION,
       SDL_JOYBUTTONDOWN, SDL_JOYBUTTONUP, SDL_QUIT };

typedef struct { SDLKey sym; SDLMod mod; Uint16 unicode; } SDL_keysym;
typedef struct { Uint8 type; Uint8 state; SDL_keysym keysym; } SDL_KeyboardEvent;
typedef struct { Uint8 type; Uint8 which; Uint8 button; Uint8 state; } SDL_JoyButtonEvent;
typedef union {
    Uint8 type;
    SDL_KeyboardEvent key;
    SDL_JoyButtonEvent jbutton;
} SDL_Event;

#define SDL_BUTTON(x)     (1u << ((x) - 1))
#define SDL_BUTTON_LEFT   1
#define SDL_BUTTON_MIDDLE 2
#define SDL_BUTTON_RIGHT  3
#define SDL_HAT_UP    0x01
#define SDL_HAT_RIGHT 0x02
#define SDL_HAT_DOWN  0x04
#define SDL_HAT_LEFT  0x08

typedef enum { SDL_GRAB_QUERY = -1, SDL_GRAB_OFF = 0, SDL_GRAB_ON = 1 } SDL_GrabMode;
typedef struct SDL_Joystick SDL_Joystick;
typedef struct SDL_RWops SDL_RWops;

#define SDL_arraysize(a)        (sizeof(a) / sizeof((a)[0]))
#define SDL_stack_alloc(t, n)   ((t *)alloca(sizeof(t) * (n)))
#define SDL_stack_free(p)
#define SDL_strlen  strlen
#define SDL_strrchr strrchr
size_t SDL_strlcpy(char *dst, const char *src, size_t n);
size_t SDL_strlcat(char *dst, const char *src, size_t n);

#define main SDL_main
int SDL_main(int argc, char *argv[]);

int  SDL_Init(Uint32 flags);
void SDL_Quit(void);
char *SDL_GetError(void);
Uint32 SDL_GetTicks(void);
void SDL_Delay(Uint32 ms);

const SDL_VideoInfo *SDL_GetVideoInfo(void);
SDL_Surface *SDL_SetVideoMode(int w, int h, int bpp, Uint32 flags);
SDL_Surface *SDL_CreateRGBSurface(Uint32 flags, int w, int h, int bpp, Uint32 rm, Uint32 gm, Uint32 bm,
                                  Uint32 am);
void SDL_FreeSurface(SDL_Surface *s);
int  SDL_SetColors(SDL_Surface *s, SDL_Color *colors, int first, int n);
int  SDL_SetPalette(SDL_Surface *s, int flags, SDL_Color *colors, int first, int n);
int  SDL_BlitSurface(SDL_Surface *src, SDL_Rect *srcrect, SDL_Surface *dst, SDL_Rect *dstrect);
int  SDL_Flip(SDL_Surface *s);
int  SDL_FillRect(SDL_Surface *s, SDL_Rect *r, Uint32 colour);
static inline int  SDL_LockSurface(SDL_Surface *s) { (void)s; return 0; }
static inline void SDL_UnlockSurface(SDL_Surface *s) { (void)s; }
Uint32 SDL_MapRGB(const SDL_PixelFormat *f, Uint8 r, Uint8 g, Uint8 b);
static inline int  SDL_SaveBMP(SDL_Surface *s, const char *f) { (void)s; (void)f; return -1; }
static inline int  SDL_ShowCursor(int t) { (void)t; return 0; }
static inline void SDL_WM_SetCaption(const char *t, const char *i) { (void)t; (void)i; }
static inline SDL_GrabMode SDL_WM_GrabInput(SDL_GrabMode m) { (void)m; return SDL_GRAB_OFF; }

// No keyboard: a blocking wait (SDL_WaitEvent, only IN_Ack uses it) gets a space press at once,
// the release follows on the next poll. Timed waits and the demos see no input.
int SDL_PollEvent(SDL_Event *e);
int SDL_WaitEvent(SDL_Event *e);
static inline Uint8 SDL_EventState(Uint8 t, int s) { (void)t; (void)s; return 0; }
static inline Uint8 SDL_GetMouseState(int *x, int *y) { if (x) *x = 0; if (y) *y = 0; return 0; }
static inline void SDL_WarpMouse(Uint16 x, Uint16 y) { (void)x; (void)y; }
static inline SDLMod SDL_GetModState(void) { return KMOD_NONE; }
static inline int  SDL_NumJoysticks(void) { return 0; }
static inline SDL_Joystick *SDL_JoystickOpen(int i) { (void)i; return NULL; }
static inline void SDL_JoystickClose(SDL_Joystick *j) { (void)j; }
static inline void SDL_JoystickUpdate(void) {}
static inline int  SDL_JoystickNumButtons(SDL_Joystick *j) { (void)j; return 0; }
static inline int  SDL_JoystickNumHats(SDL_Joystick *j) { (void)j; return 0; }
static inline Sint16 SDL_JoystickGetAxis(SDL_Joystick *j, int a) { (void)j; (void)a; return 0; }
static inline Uint8 SDL_JoystickGetButton(SDL_Joystick *j, int b) { (void)j; (void)b; return 0; }
static inline Uint8 SDL_JoystickGetHat(SDL_Joystick *j, int h) { (void)j; (void)h; return 0; }

#endif
