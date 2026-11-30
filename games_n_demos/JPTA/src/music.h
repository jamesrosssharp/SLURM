/*
 * music.h: the title screen's music, INTRO.IT (assets), played by a sample
 * player that streams the samples, and the song's events, from flash. It
 * is BloodLust's player (games_n_demos/BloodLust), with sample positions
 * of 32 bits, more events and the song itself streamed too.
 *
 * gen-assets.py (with it2stream.py) turns the module into a stream of note
 * ons, volume and pitch changes and waits, and lays out its samples in
 * flash after the rest of the bundle. The audio interrupt (music.asm)
 * mixes 256 samples of the channels, then music.c follows the stream and
 * reads, by flash DMA, the bytes of each sample the next block will play.
 *
 * Its buffers are in section hidata, at the start of KAKADU_RAM, which the
 * game fills with the enemies: so the music is only for the opening crawl
 * and the title screen.
 */

#ifndef MUSIC_H
#define MUSIC_H

/* Start the song from the beginning (over and over), and the audio core
 * and its interrupt; if it is playing already, it plays on. Use no
 * flash_copy() while it plays: the player has the flash. */
void music_start(void);

/* flash_copy(), playing or not: while it plays, a piece at a time between
 * the player's own reads */
void music_copy(unsigned long from, unsigned short to, unsigned short words);

/* Stop it, and the audio core: the flash is free again, and the player's
 * memory too */
void music_stop(void);

#endif
