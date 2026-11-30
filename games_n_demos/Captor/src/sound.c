/*
 * sound.c: the song player and the envelopes of the FM synthesiser.
 *
 * Each audio interrupt asks for a block of 256 samples (10.5 ms). Before
 * fm.asm renders the block, sound_block() reads the song's events that are
 * due (key ons and key offs for the voices, see assets/fmsongs.py), then
 * moves each voice's envelopes on by a block: the carrier level (attack,
 * decay to the sustain level, release after the key off), the modulator
 * level (the brightness of the sound) and, for drums, the pitch. fm.asm
 * ramps the carrier level smoothly across the block.
 */

#include <game_io.h>
#include "sound.h"
#include "bundle.h"

#define FM_TABLE __attribute__((section(".hidata")))
#include "songs.h"

/* fm.asm uses these */
struct fm_voice {
	unsigned short mph, minc;	/* modulator phase and increment (noise: random value) */
	unsigned short cph, cinc;	/* carrier phase and increment */
	short mlev;			/* modulator level: 32767 is an index of 2 pi */
	short env, denv;		/* carrier level, and its change each sample */
	short mode;			/* FM_OFF, FM_FM or FM_NOISE */
};
struct fm_voice fm_voices[FM_VOICES];
const short fm_n_voices = FM_VOICES;
short fm_sine[256] FM_TABLE = { FM_SINE_DATA };

/* video.c: copy words from flash and wait for it */
void flash_load(unsigned long from, unsigned short to, unsigned short words);

#define AUDIO_LEFT_RAM	0x3000
#define AUDIO_RIGHT_RAM	0x3200
#define AUDIO_CONTROL	0x3400
#define INT_ENABLE	0x7000
#define INT_AUDIO	4

enum { ENV_OFF, ENV_ATTACK, ENV_DECAY, ENV_RELEASE };

static struct envelope {
	const struct fm_patch* patch;
	unsigned short level;		/* carrier level */
	unsigned short peak, sustain, step;
	short mod;			/* modulator level */
	unsigned char state;
	unsigned char sweep;		/* blocks of pitch fall left */
} envs[FM_VOICES];

static unsigned char song_buf[SONG_BUF_SIZE + 2] FM_TABLE;
static const unsigned char* song_pos;
static unsigned char song_wait;
static volatile short song_on;		/* the interrupt follows the song */
static short song_loop;
static short song_n = -1;

/* a * f / 65536 */
static unsigned short scale(unsigned short a, unsigned short f)
{
	return ((unsigned long)a * f) >> 16;
}

static void key_on(short v, short note, short patch, short vel)
{
	struct fm_voice* fv = &fm_voices[v];
	struct envelope* e = &envs[v];
	const struct fm_patch* p = &PATCHES[patch];
	unsigned short inc = NOTE_INC[note & 127];

	e->patch = p;
	e->peak = scale(p->level, (unsigned short)vel << 9);
	e->sustain = scale(e->peak, p->sustain);
	e->step = p->attack > 1 ? e->peak / p->attack : e->peak;
	if (e->step == 0)
		e->step = 1;
	e->mod = p->mod_peak;
	e->sweep = p->sweep_blocks;
	e->state = ENV_ATTACK;

	fv->cinc = inc;
	fv->minc = (unsigned short)(((unsigned long)inc * p->ratio) >> 8) + p->detune;
	fv->cph = 0;
	if (p->mode == FM_FM)
		fv->mph = 0;
	fv->mlev = e->mod;
	fv->mode = p->mode;
}

static void key_off(short v)
{
	if (envs[v].state != ENV_OFF)
		envs[v].state = ENV_RELEASE;
}

static void follow_song(void)
{
	if (!song_on)
		return;
	if (song_wait && --song_wait)
		return;
	while (!song_wait)
	{
		unsigned char c = *song_pos++;

		if (c == 0)
		{
			if (!song_loop)
			{
				short v;
				for (v = 0; v < FM_VOICES; v++)
					key_off(v);
				song_on = 0;
				song_n = -1;
				return;
			}
			song_pos = song_buf;
		}
		else if (c < 0x80)
			song_wait = c;
		else if (c < 0x90)
		{
			key_on(c & 15, song_pos[0], song_pos[1], song_pos[2]);
			song_pos += 3;
		}
		else
			key_off(c & 15);
	}
}

static void run_envelopes(void)
{
	short v;

	for (v = 0; v < FM_VOICES; v++)
	{
		struct fm_voice* fv = &fm_voices[v];
		struct envelope* e = &envs[v];
		const struct fm_patch* p = e->patch;
		unsigned short old = e->level;

		switch (e->state)
		{
		case ENV_OFF:
			fv->mode = FM_OFF;
			continue;
		case ENV_ATTACK:
			if (e->level >= e->peak || e->peak - e->level <= e->step)
			{
				e->level = e->peak;
				e->state = ENV_DECAY;
			}
			else
				e->level += e->step;
			break;
		case ENV_DECAY:
			if (e->level > e->sustain)
				e->level = e->sustain + scale(e->level - e->sustain, p->decay);
			break;
		case ENV_RELEASE:
			e->level = scale(e->level, p->release);
			if (e->level < 8)
			{
				e->level = 0;
				e->state = ENV_OFF;
			}
			break;
		}

		if (p->mod_fall)
			e->mod = p->mod_sus + (short)(((long)(e->mod - (short)p->mod_sus) * p->mod_fall) >> 16);
		if (e->sweep)
		{
			e->sweep--;
			fv->cinc = scale(fv->cinc, p->sweep);
			fv->minc = scale(fv->minc, p->sweep);
		}

		fv->mlev = e->mod;
		fv->env = old;
		fv->denv = ((short)e->level - (short)old) / FM_BLOCK;
	}
}

/* Called by the audio interrupt (fm.asm) before each block is rendered */
void sound_block(void)
{
	follow_song();
	run_envelopes();
}

void sound_init(void)
{
	short i;

	for (i = 0; i < FM_VOICES; i++)
	{
		envs[i].state = ENV_OFF;
		envs[i].level = 0;
		envs[i].patch = &PATCHES[0];
		fm_voices[i].mode = FM_OFF;
		fm_voices[i].env = fm_voices[i].denv = 0;
	}
	for (i = 0; i < 512; i++)
	{
		__out(AUDIO_LEFT_RAM + i, 0);
		__out(AUDIO_RIGHT_RAM + i, 0);
	}
	__out(AUDIO_CONTROL, 1);
	__out(INT_ENABLE, __in(INT_ENABLE) | INT_AUDIO);
}

void music_stop(void)
{
	short v;

	global_interrupt_disable();
	song_on = 0;
	song_n = -1;
	for (v = 0; v < FM_VOICES; v++)
		key_off(v);
	global_interrupt_enable();
}

void music_play(short n, short loop)
{
	if (n < 0 || n >= N_SONGS || SONGS[n].bytes == 0 || n == song_n)
		return;
	music_stop();
	flash_load(FLASH_SONGS + SONGS[n].offset, (unsigned short)song_buf >> 1,
		   (SONGS[n].bytes + 1) >> 1);
	global_interrupt_disable();
	song_pos = song_buf;
	song_wait = 0;
	song_loop = loop;
	song_n = n;
	song_on = 1;
	global_interrupt_enable();
}

short music_playing(void)
{
	return song_n;
}

short music_next(short n, short dir)
{
	short i;

	for (i = 0; i < N_SONGS; i++)
	{
		n += dir;
		if (n < 0)
			n = N_SONGS - 1;
		if (n >= N_SONGS)
			n = 0;
		if (SONGS[n].bytes)
			return n;
	}
	return n;
}
