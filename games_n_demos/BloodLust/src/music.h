/*
 * music.h: BloodLust's music, DANCE.S3M for the title screens and BL_MOD.S3M
 * for the game (assets), and its sound effects (assets/sfx.py), played by a
 * sample player that streams the samples from flash.
 *
 * assets/s3m2stream.py turns the modules into streams of note ons, volume
 * and pitch changes and waits, and lays out their samples in flash after
 * the bundle. The audio interrupt (music.asm) mixes 256 samples of the
 * channels, then music.c follows the song's stream and reads, by flash
 * DMA, the bytes of each sample the next block will play.
 *
 * The songs' and the effects' names are in assets/sounds.h.
 */

#ifndef MUSIC_H
#define MUSIC_H

/* Start the audio core and its interrupts: call once, before enabling the
 * interrupts, with no other flash DMA going on */
void music_init(void);

/* Play a song (SONG_DANCE, SONG_BL_MOD) from the start, over and over, or
 * go on with it if it's the one playing already. Its events are copied
 * from flash first, by music_load() (after any copy going), so it starts
 * a few blocks later. */
void music_play(short song);
void music_stop(void);

/* Copy words from flash (a word address) to memory (a word address: the
 * upper bank is 0x8000 - 0xffff) by DMA, in pieces the music leaves time
 * for, about 0.1 s for 16k words. Waits for the copy before, if any;
 * music_loading() says whether this one is still going. */
void music_load(unsigned long flash, unsigned short dest, unsigned short words);
short music_loading(void);

/* Play a sound effect (SFX_SHOT, SFX_EXPLOSION, ...), from the next
 * block, on a channel of its own: the music plays on */
void sfx_play(short sound);

#endif
