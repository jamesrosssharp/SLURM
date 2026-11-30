/*
 * synth.h: the FM synthesiser of Captor (games_n_demos/Captor in the SLURM
 * tree: src/sound.c and src/fm.asm), in C for the PC.
 *
 * A voice is two operators in the manner of the OPL2 (Adlib) chip, playing
 * the patches of ../games_n_demos/Captor/assets/songs/PATCH.H. The
 * synthesiser runs in blocks of 256 samples at 24414 Hz (25 MHz / 1024,
 * the SLURM16's audio rate): key ons and key offs between blocks, the
 * envelopes moved on a block at a time, then the samples, with the same
 * arithmetic as the game.
 */

#ifndef SYNTH_H
#define SYNTH_H

#include <stdint.h>

#define SYN_VOICES	9			/* the chip's melodic voices */
#define SYN_RATE	(25000000.0 / 1024)	/* samples a second */
#define SYN_BLOCK	256			/* samples a block */
#define SYN_PATCHES	(128 + 47)		/* GM programs, then drums */
#define SYN_NOTES	108			/* the tracker's notes: 12 x octave + note */

void syn_init(void);

/* Key a voice on at a note (an index of the tracker's freqTable) with a
 * patch (0 - 174): the envelopes restart from the level they are at. */
void syn_key_on(int v, int note, int patch);
void syn_key_off(int v);		/* the release */
void syn_all_off(void);			/* every voice to its release */
void syn_silence(void);			/* every voice quiet at once */

/* Move the envelopes on a block and render it */
void syn_block(int16_t out[SYN_BLOCK]);

/* A patch's name ("Acoustic Grand"), 0 - 175 with 0 "Null": the numbering
 * of a song's instruments */
const char* syn_instrument_name(int instr);

#endif
