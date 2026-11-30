/*
 * music.h: BloodLust's music, DANCE.S3M (assets), and its sound effects
 * (assets/sfx.py), played by a sample player that streams the samples from
 * flash.
 *
 * assets/s3m2stream.py turns the module into a stream of note ons, volume
 * changes and waits, and lays out its samples in flash after the bundle.
 * The audio interrupt (music.asm) mixes 256 samples of the 9 channels,
 * then music.c follows the stream and reads, by flash DMA, the bytes of
 * each sample the next block will play.
 */

#ifndef MUSIC_H
#define MUSIC_H

/* Load the song and start the audio core and its interrupts: call once,
 * before enabling the interrupts, with no other flash DMA going on */
void music_init(void);

/* The music is played (from the start, over and over) or silent */
void music_play(void);
void music_stop(void);

/* Copy words from flash (a word address) to memory (a word address: the
 * upper bank is 0x8000 - 0xffff) by DMA, in pieces the music leaves time
 * for, about 0.1 s for 16k words. Waits for the copy before, if any;
 * music_loading() says whether this one is still going. */
void music_load(unsigned long flash, unsigned short dest, unsigned short words);
short music_loading(void);

/* Play a sound effect (song.h: SFX_SHOT, SFX_EXPLOSION, ...), from the next
 * block, on a channel of its own: the music plays on */
void sfx_play(short sound);

#endif
