/*
 * synth.c: the FM synthesiser of Captor, in C for the PC (see synth.h).
 *
 * The tables are made as Captor's assets/fmsongs.py makes them, the
 * envelopes run as in its src/sound.c, and syn_block() renders as its
 * src/fm.asm does, with the same 16 bit arithmetic: the tracker sounds as
 * the game.
 *
 * Levels are attenuations in "exp units", 256 to each 6 dB, as on the
 * chip: the total level is in steps of 0.75 dB (32 units), the sustain
 * level 3 dB (128). An envelope keeps its attenuation 8 times finer.
 */

#include <math.h>
#include <string.h>
#include "synth.h"

#include "../games_n_demos/Captor/assets/songs/PATCH.H"	/* inst_bank, general_midi_instrument_names */

#define BLOCK_RATE	(SYN_RATE / SYN_BLOCK)
#define BLOCK_MS	(1000.0 / BLOCK_RATE)
#define OPL_CLOCK	49716.0		/* the OPL2's sample rate */
#define CMAX		6552		/* carrier level at full volume (as the game) */
#define GAIN		2		/* the mix, louder, clamped (as the game) */
#define CLAMP		16383

/* FMPLAY.CPP's pitches: (block << 10) + F-number for each note + 12 x
 * octave of the tracker (0 below 19: silent) */
static const int freqTable[SYN_NOTES] = {
	0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,516,547,580,614,651,
	689,730,774,820,869,920,975,1540,1571,1604,1638,1675,1713,1754,1798,1844,1893,
	1944,1999,2564,2595,2628,2662,2699,2737,2778,2822,2868,2917,2968,3023,3588,
	3619,3652,3686,3723,3761,3802,3846,3892,3941,3992,4047,4612,4643,4676,4710,
	4747,4785,4826,4870,4916,4965,5016,5071,5636,5667,5700,5734,5771,5809,5850,
	5894,5940,5989,6040,6095,6660,6691,6724,6758,6795,6833,6874,6918,6964,7013,
	7064,7119,7684,7715,7748,7782,7819 };

static const int KSL_ROM[16] = { 0, 32, 40, 45, 48, 51, 53, 55, 56, 58, 59, 60, 61, 62, 63, 64 };
static const unsigned char MULT2[16] = { 1, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 20, 24, 24, 30, 30 };
static const unsigned char KSL_SHIFT[4] = { 0, 1, 2, 0 };

/* the tables (fmsongs.py) */
static uint16_t note_inc[SYN_NOTES], note_ksl[SYN_NOTES];
static uint8_t note_kc[SYN_NOTES];
static uint16_t fm_exp[256], fm_attack[64], fm_decay[64];
static uint16_t fm_fb[16][2];
static int16_t fm_waves[4][256];
static uint16_t trem_inc, trem_depth, vib_inc, vib_depth;

enum { FM_OFF, FM_FM, FM_ADD };
enum { EG_OFF, EG_ATTACK, EG_DECAY, EG_SUSTAIN, EG_RELEASE };

#define ATT_MAX		(4095 << 3)
#define OP_AM		0x80
#define OP_VIB		0x40
#define OP_EGT		0x20
#define OP_KSR		0x10

/* a voice as fm.asm has it */
static struct voice {
	uint16_t mph, minc, cph, cinc;
	int16_t mlev, dmlev, clev, dclev;
	int16_t h1, h2, fbf, fbg;
	const int16_t* mwave;
	const int16_t* cwave;
	int16_t mode;
} voices[SYN_VOICES];

static struct op {
	uint16_t att, base, attack, decay, release, sustain, inc;
	uint8_t state, flags;
} ops[SYN_VOICES][2];

static uint16_t trem_phase, vib_phase;

static int iround(double x)
{
	return (int)floor(x + 0.5);
}

void syn_init(void)
{
	int n, r, w, i;

	for (n = 0; n < SYN_NOTES; n++)
	{
		int blk = freqTable[n] >> 10, fnum = freqTable[n] & 1023, k;
		double f = fnum * OPL_CLOCK / pow(2, 20 - blk);
		int inc = iround(f * 65536 / SYN_RATE);
		note_inc[n] = inc > 65535 ? 65535 : inc;
		note_kc[n] = blk * 2 + (fnum >> 9);
		k = KSL_ROM[fnum >> 6] * 4 - (8 - blk) * 32;
		note_ksl[n] = (k > 0 ? k : 0) * 8;
	}
	for (i = 0; i < 256; i++)
		fm_exp[i] = iround(32767 * pow(2, -i / 256.0));
	for (r = 0; r < 64; r++)
	{
		int rr = r < 60 ? r : 60;
		double speed, blocks;
		if (r < 4)
		{
			fm_attack[r] = 65535;
			fm_decay[r] = 0;
			continue;
		}
		speed = pow(2, rr / 4 - 1) * (1 + (rr % 4) / 4.0);
		blocks = 2826.24 / speed / BLOCK_MS;
		if (r >= 60 || blocks < 1)
			fm_attack[r] = 0;
		else
			fm_attack[r] = iround(pow(16 / 4095.0, 1 / blocks) * 65536);
		i = iround(4096 * 8 * BLOCK_MS / (39280.0 / speed));
		fm_decay[r] = i > 32767 ? 32767 : i;
	}
	for (i = 0; i < 16; i++)
	{
		int fb = i & 7, g = 1;
		double f;
		if (!fb)
		{
			fm_fb[i][0] = fm_fb[i][1] = 0;
			continue;
		}
		f = pow(2, fb - 5);
		if (i & 8)
			f *= 32768.0 / CMAX;
		while (f / g > 0.25)
			g *= 2;
		fm_fb[i][0] = iround(f / g * 65536);
		fm_fb[i][1] = g;
	}
	for (w = 0; w < 4; w++)
		for (i = 0; i < 256; i++)
		{
			double s = sin(2 * M_PI * i / 256);
			if (w == 1)
				s = s > 0 ? s : 0;
			else if (w == 2)
				s = fabs(s);
			else if (w == 3)
				s = i % 128 < 64 ? fabs(s) : 0;
			fm_waves[w][i] = iround(32767 * s);
		}
	trem_inc = iround(3.7 / BLOCK_RATE * 65536);
	trem_depth = iround(256 / (20 * log10(2)));
	vib_inc = iround(6.07 / BLOCK_RATE * 65536);
	vib_depth = iround((pow(2, 7 / 1200.0) - 1) * 65536);

	syn_silence();
}

/* a * f / 65536 */
static uint16_t scale(uint16_t a, uint16_t f)
{
	return ((uint32_t)a * f) >> 16;
}

static uint8_t rate(uint8_t r, uint8_t rof)
{
	r = r ? (r << 2) + rof : 0;
	return r > 63 ? 63 : r;
}

void syn_key_on(int v, int note, int patch)
{
	const unsigned char* p;
	struct voice* fv;
	uint8_t conn, kc;
	int i;

	if (v < 0 || v >= SYN_VOICES || note < 0 || note >= SYN_NOTES || patch < 0 || patch >= SYN_PATCHES)
		return;
	p = (const unsigned char*)&inst_bank[patch];
	fv = &voices[v];
	conn = p[10] & 1;
	kc = note_kc[note];
	for (i = 0; i < 2; i++)
	{
		struct op* o = &ops[v][i];
		uint8_t ch = p[i], lv = p[2 + i], ad = p[4 + i], sr = p[6 + i];
		uint8_t rof = ch & OP_KSR ? kc : kc >> 2;
		uint8_t sl = sr >> 4;

		o->flags = ch & (OP_AM | OP_VIB | OP_EGT);
		o->base = (lv & 63) << 5;
		if (lv >> 6)
			o->base += note_ksl[note] >> KSL_SHIFT[lv >> 6];
		o->attack = fm_attack[rate(ad >> 4, rof)];
		o->decay = fm_decay[rate(ad & 15, rof)];
		o->release = fm_decay[rate(sr & 15, rof)];
		o->sustain = (sl == 15 ? 31 : sl) << 10;
		o->inc = ((uint32_t)note_inc[note] * MULT2[ch & 15]) >> 1;
		o->state = EG_ATTACK;
	}

	fv->mph = fv->cph = 0;
	fv->minc = ops[v][0].inc;
	fv->cinc = ops[v][1].inc;
	fv->h1 = fv->h2 = 0;
	i = ((p[10] >> 1) & 7) + (conn << 3);
	fv->fbf = fm_fb[i][0];
	fv->fbg = fm_fb[i][1];
	fv->mwave = fm_waves[p[8] & 3];
	fv->cwave = fm_waves[p[9] & 3];
	fv->mode = conn ? FM_ADD : FM_FM;
}

void syn_key_off(int v)
{
	int i;

	if (v < 0 || v >= SYN_VOICES)
		return;
	for (i = 0; i < 2; i++)
		if (ops[v][i].state != EG_OFF)
			ops[v][i].state = EG_RELEASE;
}

void syn_all_off(void)
{
	int v;

	for (v = 0; v < SYN_VOICES; v++)
		syn_key_off(v);
}

void syn_silence(void)
{
	int v;

	for (v = 0; v < SYN_VOICES; v++)
	{
		ops[v][0].state = ops[v][1].state = EG_OFF;
		ops[v][0].att = ops[v][1].att = ATT_MAX;
		voices[v].mode = FM_OFF;
		voices[v].mlev = voices[v].clev = 0;
		voices[v].dmlev = voices[v].dclev = 0;
	}
}

static uint16_t triangle(uint16_t ph)
{
	return ph & 0x8000 ? (uint16_t)~ph : ph;
}

static uint16_t op_block(struct op* o, uint16_t trem)
{
	uint16_t a;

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
		if ((uint16_t)(o->sustain - o->att) <= o->decay)
		{
			o->att = o->sustain;
			o->state = o->flags & OP_EGT ? EG_SUSTAIN : EG_RELEASE;
		}
		else
			o->att += o->decay;
		break;
	case EG_RELEASE:
		if ((uint16_t)(ATT_MAX - o->att) <= o->release)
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
	if (a >= 4096)
		return 0;
	return fm_exp[a & 255] >> (a >> 8);
}

static void run_envelopes(void)
{
	int v;
	uint16_t trem, vib;

	trem_phase += trem_inc;
	vib_phase += vib_inc;
	trem = scale(triangle(trem_phase), trem_depth << 1);
	vib = scale(triangle(vib_phase + 0x4000), vib_depth << 2);

	for (v = 0; v < SYN_VOICES; v++)
	{
		struct voice* fv = &voices[v];
		struct op* m = &ops[v][0];
		struct op* c = &ops[v][1];
		uint16_t ml, cl;

		if (fv->mode == FM_OFF)
			continue;
		ml = op_block(m, trem);
		cl = op_block(c, trem);
		if (c->state == EG_OFF && (fv->mode == FM_FM || m->state == EG_OFF))
		{
			fv->mode = FM_OFF;
			fv->mlev = fv->clev = 0;
			continue;
		}
		if (m->flags & OP_VIB)
			fv->minc = m->inc + scale(m->inc, vib) - scale(m->inc, vib_depth);
		if (c->flags & OP_VIB)
			fv->cinc = c->inc + scale(c->inc, vib) - scale(c->inc, vib_depth);
		if (fv->mode == FM_ADD)
			ml = scale(ml, CMAX << 1);
		cl = scale(cl, CMAX << 1);
		fv->dmlev = ((int16_t)ml - fv->mlev) / (SYN_BLOCK / 4);
		fv->dclev = ((int16_t)cl - fv->clev) / (SYN_BLOCK / 4);
	}
}

/* fm.asm's instructions: mulu (signed, high word), mul (low word) */
static inline int16_t mulhi(int16_t a, int16_t b)
{
	return (int16_t)(((int32_t)a * b) >> 16);
}

/* a waveform's step for a phase */
#define STEP(w, ph)	((w)[(uint16_t)(ph) >> 8])

static void render(struct voice* fv, int16_t* mix)
{
	uint16_t mph = fv->mph, cph = fv->cph;
	int16_t mlev = fv->mlev, clev = fv->clev, h1 = fv->h1, h2 = fv->h2;
	int i;

	for (i = 0; i < SYN_BLOCK; i++)
	{
		int16_t t, h, out;

		mph += fv->minc;
		t = mulhi((int16_t)(h1 + h2), fv->fbf);
		t = (int16_t)(t * fv->fbg);
		h = mulhi(STEP(fv->mwave, mph + t), mlev);
		h2 = h1;
		h1 = h;
		cph += fv->cinc;
		if (fv->mode == FM_FM)
			out = mulhi(STEP(fv->cwave, cph + (int16_t)(h * 16)), clev);
		else
			out = (int16_t)(h + mulhi(STEP(fv->cwave, cph), clev));
		mix[i] = (int16_t)(mix[i] + out);
		if ((i & 3) == 3)
		{
			mlev += fv->dmlev;
			clev += fv->dclev;
		}
	}
	fv->mph = mph;
	fv->cph = cph;
	fv->mlev = mlev;
	fv->clev = clev;
	fv->h1 = h1;
	fv->h2 = h2;
}

void syn_block(int16_t out[SYN_BLOCK])
{
	int16_t mix[SYN_BLOCK];
	int v, i;

	run_envelopes();
	memset(mix, 0, sizeof(mix));
	for (v = 0; v < SYN_VOICES; v++)
		if (voices[v].mode != FM_OFF)
			render(&voices[v], mix);
	for (i = 0; i < SYN_BLOCK; i++)
	{
		int s = mix[i];
		s = s > CLAMP ? CLAMP : s < -CLAMP ? -CLAMP : s;
		out[i] = s * GAIN;
	}
}

const char* syn_instrument_name(int instr)
{
	if (instr < 0 || instr > SYN_PATCHES)
		return "";
	return general_midi_instrument_names[instr];
}
