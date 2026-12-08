/*
 * music.h: the music (song.h: INTRO.IT for the crawl and the title screen,
 * JPTE_1.IT for the Kakadu level), played by a sample player that streams
 * the samples, and the song's events, from flash. It is BloodLust's player
 * (games_n_demos/BloodLust), with sample positions of 32 bits, more events
 * and the song itself streamed too.
 *
 * gen-assets.py (with it2stream.py) turns each module into a stream of
 * note ons, volume and pitch changes and waits, and lays out its samples
 * in flash after the rest of the bundle. The audio interrupt (music.asm)
 * mixes 256 samples of the channels, then music.c follows the stream and
 * reads, by flash DMA, the bytes of each sample the next block will play.
 *
 * It is part of the resident program, and its buffers (section musicbuf)
 * are at the top of its memory, above the applets' (src/resident.ld): so
 * it plays on while applets are loaded, and through the game.
 */

#ifndef MUSIC_H
#define MUSIC_H

#include "song.h"

/* Start song n (SONG_*, song.h) from the beginning, looping, and the audio
 * core and its interrupt. If it is playing already, it plays on; another
 * one stops first. */
void music_start(short n);

/* Go round songs first to first + n - 1 (the tunes of a module, song.h),
 * each played through 'times' times, then faded out. If they are going
 * round already, they go on. */
void music_cycle(short first, short n, short times);

/* Copy words from flash (word address) to memory (word address), and wait:
 * while the music plays, a piece at a time between the player's own
 * reads. Use this, not the flash DMA, for every read. */
void flash_copy(unsigned long from, unsigned short to, unsigned short words);

/* Fade it out to silence over about this many video frames (and stop
 * going round songs). It plays on, silent, until music_stop() or
 * music_start() (which starts at full volume). */
void music_fade(short frames);

/* Stop it, and the audio core */
void music_stop(void);

/* Play sound effect n (SFX_*, song.h) over the music, from the next audio
 * block, unless a later one is playing: one at a time, so it cuts off one
 * before it. Only while the music plays (a fade's silence too). */
void sfx_play(short n);

#endif
