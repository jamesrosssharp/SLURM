/*
 * sound.h: music for Captor, played by a software FM synthesiser.
 *
 * The songs are the G-tracker songs in assets/songs, SNG1.SNG to SNG13.SNG,
 * turned into event streams by assets/fmsongs.py and kept in flash, and
 * the instruments are the OPL2 General MIDI bank in assets/songs/PATCH.H.
 * The audio interrupt (fm.asm) follows the song, runs the envelopes
 * (sound.c) and renders the voices; the game only starts and stops songs.
 */

#ifndef SOUND_H
#define SOUND_H

void sound_init(void);	/* after video_init(): starts the audio core */

/* Play SNGn.SNG (from the beginning), over and over if loop is set. Loads
 * the song from flash, so call it from the game, not an interrupt. Does
 * nothing if the song is already playing, or if there is no such song. */
void music_play(short n, short loop);
void music_stop(void);		/* the notes playing fade out */
short music_playing(void);	/* the song number, or -1 */
/* Fade the music out over half a second, then stop it */
void music_fade(void);

#endif
