/*
 * sound.c: the song player and the envelopes of the FM synthesiser.
 *
 * A voice is a pair of operators in the manner of the OPL2 (Adlib) chip, a
 * modulator and a carrier, and the patches are the chip's register values
 * (OPL_PATCHES in songs.h, from assets/songs/PATCH.H). Each audio interrupt
 * asks for a block of 256 samples (10.5 ms). Before fm.asm renders the
 * block, sound_block() reads the song's key ons that are due (see
 * assets/fmsongs.py: a key on restarts the voice's envelopes from the level
 * they are at, as the tracker's key off and on did), then moves each
 * operator's envelope on
 * by a block: attack, decay to the sustain level, then hold (or, for a
 * percussive envelope, keep falling at the release rate), and release after
 * a key off (only when the music stops). An operator's level is its
 * envelope plus its total level, key scaling and tremolo, as an attenuation (256 units to 6 dB, see
 * FM_EXP); fm.asm ramps the levels smoothly across the block.
 */

#include <game_io.h>
#include "sound.h"
#include "bundle.h"

#define FM_TABLE __attribute__((section(".hidata")))
#include "songs.h"

/* fm.asm uses these: see the offsets there */
struct fm_voice {
	unsigned short mph, minc;	/* modulator phase and increment */
	unsigned short cph, cinc;	/* carrier phase and increment */
	short mlev, dmlev;		/* modulator level, and its change each 4 samples */
	short clev, dclev;		/* carrier level, and its change */
	short h1, h2;			/* the modulator's last two outputs */
	short fbf, fbg;			/* feedback multipliers */
	short* mwave;		/* waveform tables */
	short* cwave;
	short mode, pad;		/* FM_OFF, FM_FM, FM_ADD or FM_NOISE */
};
/* the song's voices, then one for the sound effects */
#define N_VOICES	(FM_VOICES + 1)
#define SFX_VOICE	FM_VOICES
struct fm_voice fm_voices[N_VOICES] FM_TABLE;
const short fm_n_voices = N_VOICES;
static short fm_waves[4 * 256] FM_TABLE = { FM_WAVE_DATA };

enum { FM_OFF, FM_FM, FM_ADD, FM_NOISE };

/* video.c: copy words from flash and wait for it */
void flash_load(unsigned long from, unsigned short to, unsigned short words);

#define AUDIO_LEFT_RAM	0x3000
#define AUDIO_RIGHT_RAM	0x3200
#define AUDIO_CONTROL	0x3400
#define INT_ENABLE	0x7000
#define INT_AUDIO	4

enum { EG_OFF, EG_ATTACK, EG_DECAY, EG_SUSTAIN, EG_RELEASE };

#define ATT_MAX		(4095 << 3)	/* an envelope's attenuation: silent */
#define OP_AM		0x80		/* register 0x20: tremolo ... */
#define OP_VIB		0x40		/* ... vibrato ... */
#define OP_EGT		0x20		/* ... hold at the sustain level */
#define OP_KSR		0x10		/* ... rates scale with the pitch */
#define OP_OUT		0x01		/* (here) the operator is heard: the carrier,
					 * or both when additive */
#define FADE_STEP	37		/* music_fade(): 42 dB in 48 blocks (0.5 s), */
#define FADE_END	(FADE_STEP * 48)	/* then silence */

static struct op {
	unsigned short att;		/* envelope attenuation, exp units << 3 */
	unsigned short base;		/* total level + key scaling */
	unsigned short attack;		/* factor (0.16) a block, 0: at once */
	unsigned short decay, release;	/* steps a block */
	unsigned short sustain;		/* attenuation << 3 */
	unsigned short inc;		/* phase increment, before vibrato */
	unsigned char state, flags;
} ops[N_VOICES][2] FM_TABLE;

static unsigned short trem_phase, vib_phase;
static unsigned short fade_att;		/* music_fade(), exp units */
static volatile unsigned char sfx_left;	/* blocks to the sound effect's key off */
static unsigned char sfx_prio;		/* and its priority */
static volatile short fading;

static unsigned char song_buf[SONG_BUF_SIZE + 2] FM_TABLE;
static const unsigned char* song_pos;
static unsigned char song_wait;
static volatile short song_on;		/* the interrupt follows the song */
static short song_loop;
static short song_n = -1;

/* the frequency multiples, x 2 */
static unsigned char MULT2[16] FM_TABLE = { 1, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 20, 24, 24, 30, 30 };
/* the key scaling of register 0x40's top bits: (none), 3, 1.5, 6 dB an octave */
static unsigned char KSL_SHIFT[4] FM_TABLE = { 0, 1, 2, 0 };

/* a * f / 65536 */
static unsigned short scale(unsigned short a, unsigned short f)
{
	return ((unsigned long)a * f) >> 16;
}

/* the effective rate for a 4 bit rate of the registers */
static unsigned char rate(unsigned char r, unsigned char rof)
{
	r = r ? (r << 2) + rof : 0;
	return r > 63 ? 63 : r;
}

static void key_on(short v, unsigned char note, unsigned char patch)
{
	const unsigned char* p;
	struct fm_voice* fv = &fm_voices[v];
	unsigned char conn, kc, i;

	if (note >= FM_NOTES || patch >= FM_PATCHES)
		return;
	p = OPL_PATCHES[patch];
	conn = p[10] & 1;
	kc = NOTE_KC[note];
#pragma clang loop unroll(disable)
	for (i = 0; i < 2; i++)
	{
		struct op* o = &ops[v][i];
		unsigned char ch = p[i], lv = p[2 + i], ad = p[4 + i], sr = p[6 + i];
		unsigned char rof = ch & OP_KSR ? kc : kc >> 2;
		unsigned char sl = sr >> 4;

		o->flags = ch & (OP_AM | OP_VIB | OP_EGT);
		if (i == 1 || conn)
			o->flags |= OP_OUT;
		o->base = (lv & 63) << 5;
		if (lv >> 6)
			o->base += NOTE_KSL[note] >> KSL_SHIFT[lv >> 6];
		o->attack = FM_ATTACK[rate(ad >> 4, rof)];
		o->decay = FM_DECAY[rate(ad & 15, rof)];
		o->release = FM_DECAY[rate(sr & 15, rof)];
		o->sustain = (sl == 15 ? 31 : sl) << 10;	/* 3 dB steps; 15 is 93 dB */
		o->inc = ((unsigned long)NOTE_INC[note] * MULT2[ch & 15]) >> 1;
		o->state = EG_ATTACK;			/* from the level it has now */
	}

	fv->mph = fv->cph = 0;
	fv->minc = ops[v][0].inc;
	fv->cinc = ops[v][1].inc;
	fv->h1 = fv->h2 = 0;
	i = ((p[10] >> 1) & 7) + (conn << 3);
	fv->fbf = FM_FB[i][0];
	fv->fbg = FM_FB[i][1];
	fv->mwave = &fm_waves[(p[8] & 3) << 8];
	fv->cwave = &fm_waves[(p[9] & 3) << 8];
	fv->mode = conn ? FM_ADD : FM_FM;
}

static void key_off(short v)
{
	short i;

	for (i = 0; i < 2; i++)
		if (ops[v][i].state != EG_OFF)
			ops[v][i].state = EG_RELEASE;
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
		else
		{
			key_on(c & 15, song_pos[0], song_pos[1]);
			song_pos += 2;
		}
	}
}

/* a triangle from 0 to 32767 and back for an LFO's phase */
static unsigned short triangle(unsigned short ph)
{
	return ph & 0x8000 ? ~ph : ph;
}

/* move an operator's envelope on a block -> its amplitude, 0 - 32767 */
static unsigned short op_block(struct op* o, unsigned short trem, unsigned short fade)
{
	unsigned short a;

	switch (o->state)
	{
	case EG_ATTACK:
		o->att = scale(o->att, o->attack);
		if (o->att < (16 << 3))
		{
			o->att = 0;
			o->state = EG_DECAY;
		}
		break;
	case EG_DECAY:
		if (o->sustain - o->att <= o->decay)
		{
			o->att = o->sustain;
			o->state = o->flags & OP_EGT ? EG_SUSTAIN : EG_RELEASE;
		}
		else
			o->att += o->decay;
		break;
	case EG_RELEASE:
		if (ATT_MAX - o->att <= o->release)
		{
			o->att = ATT_MAX;
			o->state = EG_OFF;
		}
		else
			o->att += o->release;
		break;
	case EG_OFF:
		o->att = ATT_MAX;
		return 0;
	}

	a = (o->att >> 3) + o->base;
	if (o->flags & OP_AM)
		a += trem;
	if (o->flags & OP_OUT)
		a += fade;
	if (a >= 4096)
		return 0;
	return FM_EXP[a & 255] >> (a >> 8);
}

static void run_envelopes(void)
{
	short v;
	unsigned short trem, vib;

	trem_phase += FM_TREM_INC;
	vib_phase += FM_VIB_INC;
	trem = scale(triangle(trem_phase), FM_TREM_DEPTH << 1);
	vib = scale(triangle(vib_phase + 0x4000), FM_VIB_DEPTH << 2);	/* -depth to +depth ... */

	for (v = 0; v < N_VOICES; v++)
	{
		struct fm_voice* fv = &fm_voices[v];
		struct op* m = &ops[v][0];
		struct op* c = &ops[v][1];
		unsigned short fade = v == SFX_VOICE ? 0 : fade_att;
		unsigned short ml, cl;

		if (fv->mode == FM_OFF)
			continue;
		ml = op_block(m, trem, fade);
		cl = op_block(c, trem, fade);
		if (c->state == EG_OFF && (fv->mode != FM_ADD || m->state == EG_OFF))
		{
			fv->mode = FM_OFF;
			fv->mlev = fv->clev = 0;
			continue;
		}

		/* ... so the increment moves by -depth to +depth */
		if (m->flags & OP_VIB)
			fv->minc = m->inc + scale(m->inc, vib) - scale(m->inc, FM_VIB_DEPTH);
		if (c->flags & OP_VIB)
			fv->cinc = c->inc + scale(c->inc, vib) - scale(c->inc, FM_VIB_DEPTH);

		/* an FM modulator's 32767 is 4 cycles of the carrier's phase */
		if (fv->mode == FM_ADD)
			ml = scale(ml, FM_CMAX << 1);
		cl = scale(cl, FM_CMAX << 1);
		fv->dmlev = ((short)ml - fv->mlev) / (FM_BLOCK / 4);
		fv->dclev = ((short)cl - fv->clev) / (FM_BLOCK / 4);
	}
}

/* every voice silent at once: the end of music_fade() */
static void silence(void)
{
	short v;

	song_on = 0;
	song_n = -1;
	fading = 0;
#pragma clang loop unroll(disable)
	for (v = 0; v < FM_VOICES; v++)
	{
		ops[v][0].state = ops[v][1].state = EG_OFF;
		ops[v][0].att = ops[v][1].att = ATT_MAX;
		fm_voices[v].mode = FM_OFF;
		fm_voices[v].mlev = fm_voices[v].clev = 0;
	}
}

/* Called by the audio interrupt (fm.asm) before each block is rendered */
void sound_block(void)
{
	if (fading)
	{
		fade_att += FADE_STEP;
		if (fade_att >= FADE_END)
			silence();
	}
	follow_song();
	if (sfx_left && --sfx_left == 0)
		key_off(SFX_VOICE);
	run_envelopes();
}

void sound_init(void)
{
	short i;

#pragma clang loop unroll(disable)
	for (i = 0; i < N_VOICES; i++)
	{
		ops[i][0].state = ops[i][1].state = EG_OFF;
		ops[i][0].att = ops[i][1].att = ATT_MAX;
		fm_voices[i].mode = FM_OFF;
		fm_voices[i].mlev = fm_voices[i].clev = 0;
		fm_voices[i].dmlev = fm_voices[i].dclev = 0;
	}
#pragma clang loop unroll(disable)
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
	if (fading)
		silence();		/* not back up to full volume */
	song_on = 0;
	song_n = -1;
	fade_att = 0;
#pragma clang loop unroll(disable)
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

void music_fade(void)
{
	fading = 1;
	song_n = -1;		/* so music_play() can start it again */
}

#define SFX_BOOST	256		/* effects 6 dB above their patches */

/* start an effect on its voice, unless a more important one is playing:
 * call with the interrupts off */
__attribute__((noinline)) static short sfx_start(short patch, short note, short blocks, short priority)
{
	short i;

	if (sfx_left && priority < sfx_prio)
		return 0;
	sfx_prio = priority;
	key_on(SFX_VOICE, note, patch);
	for (i = 0; i < 2; i++)
	{
		struct op* o = &ops[SFX_VOICE][i];
		if (o->flags & OP_OUT)
			o->base = o->base > SFX_BOOST ? o->base - SFX_BOOST : 0;
	}
	sfx_left = blocks;
	return 1;
}

void sfx_play(short patch, short note, short blocks, short priority)
{
	global_interrupt_disable();
	sfx_start(patch, note, blocks, priority);
	global_interrupt_enable();
}

void sfx_noise(short patch, unsigned short rate, short lowpass, short blocks, short priority)
{
	static unsigned short seed = 1;
	struct fm_voice* fv = &fm_voices[SFX_VOICE];

	global_interrupt_disable();
	if (sfx_start(patch, 0, blocks, priority))
	{
		fv->mode = FM_NOISE;
		fv->cinc = ops[SFX_VOICE][1].inc = rate;
		fv->fbf = lowpass;
		fv->mph = seed += 0x3b71;	/* a different noise each time */
	}
	global_interrupt_enable();
}
