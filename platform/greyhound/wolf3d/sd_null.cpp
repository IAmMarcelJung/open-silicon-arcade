// sd_null.cpp — silent id_sd backend (replaces id_sd.cpp: no SDL_mixer, no OPL emulation).
#include "wl_def.h"
#include <SDL_mixer.h>

#define SD_NO_CHANNEL   (-1)

globalsoundpos channelSoundPos[MIX_CHANNELS];
boolean AdLibPresent, SoundBlasterPresent, SoundPositioned;
SDMode  SoundMode;
SDSMode DigiMode;
SMMode  MusicMode;
int DigiMap[LASTSOUND];
int DigiChannel[STARTMUSIC - STARTDIGISOUNDS];

void SD_Startup(void) {}
extern "C" int sd_sfx_vol_step(int delta) { (void)delta; return 0; }
void SD_Shutdown(void) {}
int  SD_GetChannelForDigi(int which) { (void)which; return SD_NO_CHANNEL; }
void SD_PositionSound(int leftvol, int rightvol) { (void)leftvol; (void)rightvol; }
boolean SD_PlaySound(soundnames sound) { (void)sound; return false; }
void SD_SetPosition(int channel, int leftvol, int rightvol) { (void)channel; (void)leftvol; (void)rightvol; }
void SD_StopSound(void) {}
void SD_WaitSoundDone(void) {}
void SD_StartMusic(int chunk) { (void)chunk; }
void SD_ContinueMusic(int chunk, int startoffs) { (void)chunk; (void)startoffs; }
void SD_MusicOn(void) {}
void SD_FadeOutMusic(void) {}
int  SD_MusicOff(void) { return 0; }
boolean SD_MusicPlaying(void) { return false; }
boolean SD_SetSoundMode(SDMode mode) { SoundMode = mode; return true; }
boolean SD_SetMusicMode(SMMode mode) { MusicMode = mode; return true; }
word SD_SoundPlaying(void) { return 0; }
void SD_SetDigiDevice(SDSMode mode) { DigiMode = mode; }
void SD_PrepareSound(int which) { (void)which; }
int  SD_PlayDigitized(word which, int leftpos, int rightpos) { (void)which; (void)leftpos; (void)rightpos; return 0; }
void SD_StopDigitized(void) {}
