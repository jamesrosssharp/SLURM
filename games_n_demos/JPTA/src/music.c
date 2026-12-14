/*
 * music.c: the songs and the sample reads of the music (music.h).
 *
 * Each audio interrupt, music.asm plays the block mixed (music_out()),
 * then calls music_block(), which moves each channel's place in its sample
 * on (round its loop, or to its end), follows the song's events that are
 * due, and queues a flash read per channel sounding: the bytes the next
 * block will play. The reads go one after another, each started by the
 * flash interrupt of the one before (flash_handler, music.asm), which then
 * mixes the channel just read into the next block (music_mix_one) while
 * the next read goes on. So the channels share two buffers, read into
 * by turns, rather than one each: a channel costs no memory. The reads and
 * mixing take a few ms, well inside the block.
 *
 * The song's events (18K or so) don't fit in memory either: they are read
 * through a buffer of two halves. Moving on into one half, the player
 * queues a read of the next part of the song into the other, which it has
 * finished with; that is done long before the player gets to it. At the
 * end of the song's events, it goes on from its loop point.
 *
 * Going round tunes (music_cycle()), the end of a tune's last time
 * through starts a fade (or, in a tune that marks its last pattern, that
 * pattern's start, fading out over its first rows), and when it is
 * silent, the next tune starts:
 * the same as starting the song again, but from another one's events
 * (and, if it is another module's, its sample table read first).
 *
 * While it plays, the player has the flash: flash_copy() fits other reads
 * in between its own.
 *
 * The sound effects (sfx_play()) are on a channel of their own after the
 * song's, SFX_CHAN, mixed and read like theirs, but at a fixed step of half
 * a byte a sample (sfx.py makes them at half the rate) and SFX_VOL, so its
 * reads are half the size. sfx_play() asks for one; the next block starts
 * it, after it has worked out where the last one left the channels.
 */

#include <game_io.h>
#include "music.h"
#include "song.h"

#define MUSICBUF	__attribute__((section(".musicbuf")))	/* src/resident.ld */

#define SPI_FLASH_ADDR_LO	0x4000
#define SPI_FLASH_ADDR_HI	0x4001
#define SPI_FLASH_CMD		0x4002
#define SPI_FLASH_DMA_ADDR	0x4005
#define SPI_FLASH_DMA_COUNT	0x4006

#define AUDIO_LEFT_RAM	0x3000
#define AUDIO_RIGHT_RAM	0x3200
#define AUDIO_CONTROL	0x3400
#define INT_ENABLE	0x7000
#define INT_CLEAR	0x7001		/* write 1s: pending interrupts taken */
#define INT_PENDING	0x7002
#define INT_AUDIO	4
#define INT_FLASH	8

#define BUF_BYTES	MUSIC_PAD	/* more than a block reads */
#define SFX_CHAN	MUSIC_CHANNELS	/* the sound effects' channel */
#define N_CHANS		(MUSIC_CHANNELS + 1)
#define SFX_STEP	0x8000		/* half a byte a sample: step_frac */
#define SFX_VOL		63
#define EV_HALF		256		/* bytes in each half of the events' buffer */
#define COPY_CHUNK	1024		/* words flash_copy() reads at once: 0.7 ms */

#define WORD_ADDR(p)	((unsigned short)(p) >> 1)

void flash_dma(unsigned long from, unsigned short to, unsigned short words);	/* loader.c */
struct mix_chan;
void music_mix_chan(struct mix_chan* m);	/* music.asm: mix it into the next block */

/* music.asm mixes these: see the offsets there */
struct mix_chan {
	unsigned char* ptr;		/* the next sample byte */
	unsigned short frac;		/* and the fraction of the way to the one after */
	unsigned short step_frac, step_int;	/* bytes a sample, 16.16 */
	short vol;			/* 0 - 63 */
	short active;
};
struct mix_chan mix_chans[N_CHANS];

/* the flash reads for the next block: flash_handler (music.asm) starts
 * each after the one before, then mixes the channel it read (mix: 0 for
 * the events') */
struct dma {
	unsigned short lo, hi, dest, count;
	struct mix_chan* mix;
};
struct dma dma_q[N_CHANS + 2];		/* the channels, and the events' */
volatile short dma_n, dma_i;		/* reads queued, and the one going */
volatile short dma_busy;
unsigned short music_overruns;		/* reads not done in time */

static struct chan {
	const struct music_sample* s;
	unsigned long pos;		/* sample byte for the next block */
	unsigned long fetched;		/* sample byte at the start of its buffer */
	unsigned char* buf;		/* the buffer it was read into */
} chans[N_CHANS];

/* the channels' reads go into these by turns: each is mixed (from one)
 * while the next is read (into the other) */
static unsigned char bufs[2][BUF_BYTES] MUSICBUF __attribute__((aligned(2)));
static unsigned char evbuf[2 * EV_HALF] MUSICBUF __attribute__((aligned(2)));
static const struct music_song* song;	/* the one playing, or last played */
/* its module's samples, copied from flash (MUSIC_MODULE[]) as it starts */
static struct music_sample samples[MUSIC_SAMPLES_MAX] MUSICBUF;
static short samples_module = -1;	/* whose they are */
static unsigned short ev_i;		/* the next byte in evbuf */
static unsigned short ev_next;		/* the song's byte to read into the next half */
static unsigned char ev_wait;
static volatile short playing;
static volatile short sfx_next;		/* the sound effect to start, + 1 */
static short sfx_now;			/* the one playing, or last played */

/* The song's volume, all its channels: 0 - FULL_VOL, in 1/256ths of the
 * channels' 0 - 64 (it is under 64, so that the sound effects, at SFX_VOL,
 * stand out over it). A fade takes it down by fade_step each block, to
 * silence. */
#define FULL_VOL	(36 << 8)
static unsigned short master = FULL_VOL;
static volatile unsigned short fade_step;
static unsigned char song_vol[MUSIC_CHANNELS];	/* each channel's, as the song has it */

/* music_cycle(): tunes cycle_first to cycle_first + cycle_n - 1, each
 * played cycle_times then faded; cycle_n 0: just the one song */
#define CYCLE_FADE	180		/* frames to fade a tune out */
static short cycle_first, cycle_n, cycle_times;
static short tune;			/* the one playing: its number */
static short times;			/* how many times it has got to its end */
static short next_tune;			/* faded: the next one, from the next block */

static void fade_out(short frames);
static void fade_blocks(unsigned short blocks);

static void set_vol(short c, unsigned char v)
{
	song_vol[c] = v;
	mix_chans[c].vol = (short)(((unsigned long)v * master) >> 14);
}

/* start a read */
static void dma_start(const struct dma* d)
{
	__out(SPI_FLASH_ADDR_LO, d->lo);
	__out(SPI_FLASH_ADDR_HI, d->hi);
	__out(SPI_FLASH_DMA_ADDR, d->dest);
	__out(SPI_FLASH_DMA_COUNT, d->count);
	__out(SPI_FLASH_CMD, 1);
}

/* a read, taken over from flash_handler while the interrupts are off: wait
 * until it's done, and leave no flash interrupt pending */
static void dma_wait(void)
{
	while (!(__in(INT_PENDING) & INT_FLASH))
		;
	__out(INT_CLEAR, INT_FLASH);
}

static void queue(unsigned long flash, unsigned short dest, unsigned short words, struct mix_chan* mix)
{
	struct dma* d = &dma_q[dma_n++];
	d->lo = (unsigned short)flash;
	d->hi = flash >> 16;
	d->dest = dest;
	d->count = words - 1;
	d->mix = mix;
}

/* a half of the events' buffer, from the song's byte 'from' */
static void queue_events(short half, unsigned short from)
{
	queue(song->flash + (from >> 1), WORD_ADDR(evbuf + half * EV_HALF), EV_HALF / 2, 0);
}

static unsigned char ev_byte(void)
{
	unsigned char b = evbuf[ev_i];

	ev_i = (ev_i + 1) & (2 * EV_HALF - 1);
	if (!(ev_i & (EV_HALF - 1)))
	{
		/* into the other half: the one left gets the next part */
		queue_events(ev_i ? 0 : 1, ev_next);
		ev_next += EV_HALF;
	}
	return b;
}

static void note_on(short c, unsigned long offset)
{
	unsigned char s = ev_byte();
	unsigned short step = ev_byte();	/* 2.14 */

	step |= ev_byte() << 8;
	chans[c].s = &samples[s];
	chans[c].pos = offset;
	mix_chans[c].frac = 0;
	mix_chans[c].step_int = step >> 14;
	mix_chans[c].step_frac = step << 2;
	set_vol(c, ev_byte());
	mix_chans[c].active = 1;
}

static void follow_song(void)
{
	if (ev_wait && --ev_wait)
		return;
	while (!ev_wait)
	{
		unsigned char e = ev_byte();
		unsigned char c = e & 15;

		if (e == 0)
		{
			/* round again, from the loop point in the next block */
			if (cycle_n && ++times == cycle_times)
			{
				if (fade_step)
					next_tune = 1;	/* faded over its last pattern: next */
				else
					fade_out(CYCLE_FADE);
			}
			ev_i = 0;
			ev_next = song->loop + 2 * EV_HALF;
			queue_events(0, song->loop);
			queue_events(1, song->loop + EV_HALF);
			ev_wait = 1;
		}
		else if (e < 0x80)
			ev_wait = e;
		else if (e < 0x90)
			note_on(c, 0);
		else if (e < 0xa0)
			set_vol(c, ev_byte());
		else if (e < 0xb0)
			mix_chans[c].active = 0;
		else if (e < 0xc0)
		{
			unsigned short step = ev_byte();
			step |= ev_byte() << 8;
			mix_chans[c].step_int = step >> 14;
			mix_chans[c].step_frac = step << 2;
		}
		else if (e == 0xff)
			;		/* nothing: before an odd loop point */
		else if (e == 0xfe)
		{
			/* its last pattern: going round, the last time through,
			 * fade out over its first rows (the next tune starts
			 * when it is silent) */
			unsigned short blocks = ev_byte();
			blocks |= ev_byte() << 8;
			if (cycle_n && times + 1 == cycle_times)
				fade_blocks(blocks);
		}
		else
		{
			/* a note on from an offset */
			unsigned long offset = ev_byte();
			offset |= (unsigned short)ev_byte() << 8;
			offset |= (unsigned long)ev_byte() << 16;
			note_on(c, offset);
		}
	}
}

static void play_block(void)
{
	short c, b;

	/* where the block left each channel */
	for (c = 0; c < N_CHANS; c++)
	{
		struct chan* ch = &chans[c];
		const struct music_sample* s = ch->s;

		if (!mix_chans[c].active)
			continue;
		ch->pos = ch->fetched + (unsigned short)(mix_chans[c].ptr - ch->buf);
		if (s->loop_start < s->loop_end)
		{
			while (ch->pos >= s->loop_end)
				ch->pos -= s->loop_end - s->loop_start;
		}
		else if (ch->pos >= s->length)
			mix_chans[c].active = 0;
	}

	if (fade_step)
	{
		master = master > fade_step ? master - fade_step : 0;
		for (c = 0; c < MUSIC_CHANNELS; c++)
			set_vol(c, song_vol[c]);
		if (!master)
		{
			fade_step = 0;
			next_tune = cycle_n != 0;
		}
	}
	if (next_tune)
	{
		/* the next tune, at full volume, from its start in the next
		 * block (when its first events have been read) */
		next_tune = 0;
		tune = tune + 1 < cycle_first + cycle_n ? tune + 1 : cycle_first;
		song = &MUSIC_SONG[tune];
		times = 0;
		for (c = 0; c < MUSIC_CHANNELS; c++)
			mix_chans[c].active = 0;
		/* another module's tune: its samples first (read before the
		 * next block, whose events start its notes) */
		if (song->module != samples_module)
		{
			const struct music_module* m = &MUSIC_MODULE[song->module];

			queue(m->samples, WORD_ADDR(samples), m->n * (sizeof(struct music_sample) / 2), 0);
			samples_module = song->module;
		}
		master = FULL_VOL;
		ev_i = 0;
		ev_next = 2 * EV_HALF;
		queue_events(0, 0);
		queue_events(1, EV_HALF);
		ev_wait = 1;
	}
	else
		follow_song();

	if (sfx_next)
	{
		struct mix_chan* m = &mix_chans[SFX_CHAN];

		sfx_now = sfx_next - 1;
		sfx_next = 0;
		chans[SFX_CHAN].s = &SFX_SAMPLES[sfx_now];
		chans[SFX_CHAN].pos = 0;
		m->frac = 0;
		m->step_int = 0;
		m->step_frac = SFX_STEP;
		m->vol = SFX_VOL;
		m->active = 1;
	}

	/* the reads for the next block, into the two buffers by turns */
	for (c = 0, b = 0; c < N_CHANS; c++)
	{
		struct chan* ch = &chans[c];
		struct mix_chan* m = &mix_chans[c];
		unsigned long start;
		unsigned short skip, bytes;

		if (!m->active)
			continue;
		start = ch->pos & ~1UL;
		skip = (unsigned short)(ch->pos - start);
		/* the block reads up to (256 steps + the fraction) past pos */
		bytes = skip + (m->step_int << 8) +
			(unsigned short)(((unsigned long)m->step_frac * 256 + m->frac) >> 16) + 2;
		ch->buf = bufs[b];
		b ^= 1;
		queue(ch->s->flash + (start >> 1), WORD_ADDR(ch->buf), (bytes + 1) >> 1, m);
		ch->fetched = start;
		m->ptr = ch->buf + skip;
	}
}

/* Called by the audio interrupt (music.asm) first: the block it is about
 * to play must be all read and mixed */
void music_finish(void)
{
	if (dma_busy)
	{
		/* the last block's reads are not done (they always should be):
		 * finish them, and mix them, here */
		music_overruns++;
		while (dma_busy)
		{
			struct dma* d;

			dma_wait();
			d = &dma_q[dma_i];
			if (++dma_i < dma_n)
				dma_start(&dma_q[dma_i]);
			else
				dma_busy = 0;
			if (d->mix)
				music_mix_chan(d->mix);
		}
	}
}

/* Called by the audio interrupt (music.asm) after it has played the block
 * mixed: the next one's reads */
void music_block(void)
{
	dma_n = 0;
	if (playing)
		play_block();
	if (dma_n)
	{
		dma_i = 0;
		dma_busy = 1;
		dma_start(&dma_q[0]);
	}
}

static void audio_clear(void)
{
	short i;

	for (i = 0; i < 512; i++)
	{
		__out(AUDIO_LEFT_RAM + i, 0);
		__out(AUDIO_RIGHT_RAM + i, 0);
	}
}

static void start(short n)
{
	short i;

	if (playing)
		music_stop();
	tune = n;
	times = 0;
	next_tune = 0;
	song = &MUSIC_SONG[n];
	/* the start of the song, and its module's samples if they aren't
	 * the last one's, while the flash is still ours */
	if (song->module != samples_module)
	{
		const struct music_module* m = &MUSIC_MODULE[song->module];

		flash_dma(m->samples, WORD_ADDR(samples), m->n * (sizeof(struct music_sample) / 2));
		samples_module = song->module;
	}
	flash_dma(song->flash, WORD_ADDR(evbuf), EV_HALF);
	ev_i = 0;
	ev_next = 2 * EV_HALF;
	ev_wait = 0;
	sfx_next = 0;
	for (i = 0; i < N_CHANS; i++)
		mix_chans[i].active = 0;
	master = FULL_VOL;
	fade_step = 0;
	dma_busy = 0;
	playing = 1;

	audio_clear();
	__out(AUDIO_CONTROL, 1);
	__out(INT_ENABLE, __in(INT_ENABLE) | INT_AUDIO);
}

void flash_copy(unsigned long from, unsigned short to, unsigned short words)
{
	if (!playing)
	{
		flash_dma(from, to, words);
		return;
	}
	while (words)
	{
		struct dma d;
		unsigned short n = words > COPY_CHUNK ? COPY_CHUNK : words;

		/* between the player's reads, with the interrupts off so that
		 * it starts none until this one is done */
		for (;;)
		{
			global_interrupt_disable();
			if (!dma_busy)
				break;
			global_interrupt_enable();
			while (dma_busy)
				;
		}
		d.lo = (unsigned short)from;
		d.hi = from >> 16;
		d.dest = to;
		d.count = n - 1;
		dma_start(&d);
		dma_wait();
		global_interrupt_enable();
		from += n;
		to += n;
		words -= n;
	}
}

/* About 95.4 audio blocks a second (music.asm), 59.5 frames */
#define BLOCKS_PER_FRAME_X8	13

static void fade_out(short frames)
{
	short blocks = frames * BLOCKS_PER_FRAME_X8 / 8;

	fade_step = FULL_VOL / (blocks > 0 ? blocks : 1);
}

/* silent after this many blocks (rounded up: not later) */
static void fade_blocks(unsigned short blocks)
{
	if (!blocks)
		blocks = 1;
	fade_step = (FULL_VOL + blocks - 1) / blocks;
}

void music_start(short n)
{
	if (playing && !cycle_n && tune == n)
		return;
	cycle_n = 0;
	start(n);
}

void music_cycle(short first, short n, short times_each)
{
	if (playing && cycle_n == n && cycle_first == first)
		return;
	start(first);
	cycle_first = first;
	cycle_times = times_each;
	cycle_n = n;		/* last: the interrupt looks at it */
}

void music_fade(short frames)
{
	cycle_n = 0;		/* no next tune after it */
	fade_out(frames);
}

void sfx_play(short n)
{
	/* not over a later one (song.h), still playing or about to */
	if ((sfx_next || mix_chans[SFX_CHAN].active) && n < sfx_now)
		return;
	sfx_now = n;
	sfx_next = n + 1;
}

void music_stop(void)
{
	global_interrupt_disable();
	__out(INT_ENABLE, __in(INT_ENABLE) & ~INT_AUDIO);
	playing = 0;
	global_interrupt_enable();
	while (dma_busy)		/* the last reads (flash_handler) */
		__sleep();
	__out(AUDIO_CONTROL, 0);
	audio_clear();
}
