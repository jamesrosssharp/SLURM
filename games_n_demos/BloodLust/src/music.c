/*
 * music.c: the song and the sample reads of BloodLust's music (music.h).
 *
 * Each audio interrupt, music.asm mixes the block from a buffer per
 * channel, then calls music_block(), which moves each channel's place in
 * its sample on (round its loop, or to its end), follows the song's events
 * that are due, and queues a flash read per channel sounding: the bytes the
 * next block will play, into the channel's buffer. The reads go one after
 * another, each started by the flash interrupt of the one before
 * (flash_handler, music.asm); they take a few ms, well inside the block.
 *
 * The sound effects (sfx_play()) are samples too, in flash after the
 * song's, played on SFX_CHANNELS channels of their own after the song's.
 * The game asks for one by setting a flag; the next block starts it on a
 * free channel, or takes the channel of the least important (then the
 * oldest) effect playing, if that is no more important than it.
 */

#include <game_io.h>
#include "music.h"
#include "song.h"

#define HIDATA		__attribute__((section(".hidata")))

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
#define CHANNELS	(MUSIC_CHANNELS + SFX_CHANNELS)

/* music.asm mixes these: see the offsets there */
struct mix_chan {
	unsigned char* ptr;		/* the next sample byte */
	unsigned short frac;		/* and the fraction of the way to the one after */
	unsigned short step_frac, step_int;	/* bytes a sample, 16.16 */
	short vol;			/* 0 - 28 */
	short active;
};
struct mix_chan mix_chans[CHANNELS];
const short mix_n_chans = CHANNELS;

/* the flash reads for the next block: flash_handler (music.asm) starts
 * each after the one before */
struct dma {
	unsigned short lo, hi, dest, count;
};
struct dma dma_q[CHANNELS + 1];	/* the channels, then a load */
volatile short dma_n, dma_i;		/* reads queued, and the one going */
volatile short dma_busy;
unsigned short music_overruns;		/* reads not done in time */

static struct chan {
	const struct music_sample* s;
	unsigned short pos;		/* sample byte for the next block */
	unsigned short fetched;		/* sample byte at the start of the buffer */
} chans[CHANNELS];

static unsigned char bufs[CHANNELS][BUF_BYTES] HIDATA __attribute__((aligned(2)));
static unsigned char events[MUSIC_STREAM_BYTES] HIDATA __attribute__((aligned(2)));
static const unsigned char* ev_pos;
static unsigned char ev_wait;
static volatile short playing;
static short song = -1;			/* playing, or its events loading */
static volatile short song_loading;	/* to start once they're in */

/* The sound effects: those asked for, and what each channel is playing */
static volatile unsigned char sfx_wanted[SFX_COUNT];
static unsigned char sfx_priority[SFX_CHANNELS];
static unsigned short sfx_age[SFX_CHANNELS];	/* blocks since it started */

/* music_load(): a copy from flash, a piece each block after the channels'
 * reads, as many words as leave the reads time to finish in the block */
#define DMA_WORDS_A_BLOCK	1600	/* of the ~2000 the flash can do */
static unsigned long load_flash;
static unsigned short load_dest;	/* word address */
static volatile unsigned short load_left;	/* words */

/* start the next queued read */
static void dma_start(const struct dma* d)
{
	__out(SPI_FLASH_ADDR_LO, d->lo);
	__out(SPI_FLASH_ADDR_HI, d->hi);
	__out(SPI_FLASH_DMA_ADDR, d->dest);
	__out(SPI_FLASH_DMA_COUNT, d->count);
	__out(SPI_FLASH_CMD, 1);
}

/* a read with the flash interrupt off, or taken over from it: wait until
 * the read is done, and leave no flash interrupt pending */
static void dma_wait(void)
{
	while (!(__in(INT_PENDING) & INT_FLASH))
		;
	__out(INT_CLEAR, INT_FLASH);
}

static void set_step(short c, const unsigned char* p)
{
	unsigned short step = p[0] | p[1] << 8;	/* 2.14 */
	mix_chans[c].step_int = step >> 14;
	mix_chans[c].step_frac = step << 2;
}

/* a note on channel c: sample, step, volume at p, from sample byte 'from' */
static void note_on(short c, const unsigned char* p, unsigned short from)
{
	chans[c].s = &MUSIC_SAMPLE[p[0]];
	chans[c].pos = from;
	mix_chans[c].frac = 0;
	set_step(c, p + 1);
	mix_chans[c].vol = p[3];
	mix_chans[c].active = 1;
}

static void follow_song(void)
{
	if (ev_wait && --ev_wait)
		return;
	while (!ev_wait)
	{
		unsigned char e = *ev_pos++;
		unsigned char c = e & 15;

		if (e == 0)
			ev_pos = events;	/* round again */
		else if (e < 0x80)
			ev_wait = e;
		else if (e < 0x90)
		{
			note_on(c, ev_pos, 0);
			ev_pos += 4;
		}
		else if (e < 0xa0)
			mix_chans[c].vol = *ev_pos++;
		else if (e < 0xb0)
			mix_chans[c].active = 0;
		else if (e < 0xc0)
		{
			set_step(c, ev_pos);
			ev_pos += 2;
		}
		else
		{
			note_on(c, ev_pos + 1, ev_pos[0] << 8);	/* from an offset */
			ev_pos += 5;
		}
	}
}

static void play_block(void);
static void queue_load(void);

/* Called by the audio interrupt (music.asm) after it has mixed a block */
void music_block(void)
{
	if (dma_busy)
	{
		/* the last block's reads are not done (they always should be):
		 * finish them here rather than read over them */
		music_overruns++;
		while (dma_busy)
		{
			dma_wait();
			if (++dma_i < dma_n)
				dma_start(&dma_q[dma_i]);
			else
				dma_busy = 0;
		}
	}
	dma_n = 0;
	/* a song's events all in (the last of them read in a block before):
	 * start it */
	if (song_loading && !load_left)
	{
		song_loading = 0;
		ev_pos = events;
		ev_wait = 0;
		playing = 1;
	}
	play_block();
	queue_load();
	if (dma_n)
	{
		dma_i = 0;
		dma_busy = 1;
		dma_start(&dma_q[0]);
	}
}

/* a piece of the load, in the time the channels leave */
static void queue_load(void)
{
	unsigned short words = DMA_WORDS_A_BLOCK, n;
	short i;
	struct dma* d;

	if (!load_left)
		return;
	for (i = 0; i < dma_n; i++)
		words -= dma_q[i].count + 1;
	if ((short)words < 64)
		return;
	n = load_left < words ? load_left : words;
	d = &dma_q[dma_n++];
	d->lo = (unsigned short)load_flash;
	d->hi = load_flash >> 16;
	d->dest = load_dest;
	d->count = n - 1;
	load_flash += n;
	load_dest += n;
	load_left -= n;
}

/* the effects asked for since the last block: onto channels */
static void start_sfx(void)
{
	short k, c;

	for (c = 0; c < SFX_CHANNELS; c++)
		if (sfx_age[c] != 0xffff)
			sfx_age[c]++;
	for (k = 0; k < SFX_COUNT; k++)
	{
		const struct sfx_sound* snd = &SFX_SOUND[k];
		short best = -1;
		struct mix_chan* m;

		if (!sfx_wanted[k])
			continue;
		sfx_wanted[k] = 0;
		/* a free channel, or the least important and oldest */
		for (c = 0; c < SFX_CHANNELS; c++)
		{
			if (!mix_chans[MUSIC_CHANNELS + c].active)
			{
				best = c;
				break;
			}
			if (sfx_priority[c] <= snd->priority &&
			    (best < 0 || sfx_priority[c] < sfx_priority[best] ||
			     (sfx_priority[c] == sfx_priority[best] && sfx_age[c] > sfx_age[best])))
				best = c;
		}
		if (best < 0)
			continue;
		sfx_priority[best] = snd->priority;
		sfx_age[best] = 0;
		c = MUSIC_CHANNELS + best;
		chans[c].s = &MUSIC_SAMPLE[snd->sample];
		chans[c].pos = 0;
		m = &mix_chans[c];
		m->frac = 0;
		m->step_int = snd->step >> 14;
		m->step_frac = snd->step << 2;
		m->vol = snd->vol;
		m->active = 1;
	}
}

static void play_block(void)
{
	short c;

	/* where the block left each channel */
	for (c = 0; c < CHANNELS; c++)
	{
		struct chan* ch = &chans[c];
		const struct music_sample* s = ch->s;

		if (!mix_chans[c].active)
			continue;
		ch->pos = ch->fetched + (mix_chans[c].ptr - bufs[c]);
		if (s->loop_start < s->loop_end)
		{
			while (ch->pos >= s->loop_end)
				ch->pos -= s->loop_end - s->loop_start;
		}
		else if (ch->pos >= s->length)
			mix_chans[c].active = 0;
	}

	if (playing)
		follow_song();
	start_sfx();

	/* the reads for the next block */
	for (c = 0; c < CHANNELS; c++)
	{
		struct chan* ch = &chans[c];
		struct mix_chan* m = &mix_chans[c];
		struct dma* d;
		unsigned short start, bytes;
		unsigned long flash;

		if (!m->active)
			continue;
		start = ch->pos & ~1;
		/* the block reads up to (256 steps + the fraction) past pos */
		bytes = (ch->pos - start) + (m->step_int << 8) +
			(unsigned short)(((unsigned long)m->step_frac * 256 + m->frac) >> 16) + 2;
		flash = ch->s->flash + (start >> 1);
		d = &dma_q[dma_n++];
		d->lo = (unsigned short)flash;
		d->hi = flash >> 16;
		d->dest = (unsigned short)bufs[c] >> 1;
		d->count = ((bytes + 1) >> 1) - 1;
		ch->fetched = start;
		m->ptr = bufs[c] + (ch->pos - start);
	}
}

void music_init(void)
{
	short i;

	__out(INT_CLEAR, INT_FLASH);
	for (i = 0; i < CHANNELS; i++)
		mix_chans[i].active = 0;
	for (i = 0; i < 512; i++)
	{
		__out(AUDIO_LEFT_RAM + i, 0);
		__out(AUDIO_RIGHT_RAM + i, 0);
	}
	__out(AUDIO_CONTROL, 1);
	__out(INT_ENABLE, __in(INT_ENABLE) | INT_AUDIO | INT_FLASH);
}

void music_play(short which)
{
	if (which == song)
		return;
	music_stop();
	/* its events, over the last song's: by music_load(), between the
	 * channels' reads; music_block() starts it when they're in */
	music_load(MUSIC_SONG[which].flash, (unsigned short)events >> 1, (MUSIC_SONG[which].bytes + 1) >> 1);
	song = which;
	song_loading = 1;
}

void music_stop(void)
{
	short i;

	global_interrupt_disable();
	playing = 0;
	song_loading = 0;
	song = -1;
	for (i = 0; i < MUSIC_CHANNELS; i++)
		mix_chans[i].active = 0;
	global_interrupt_enable();
}

void music_load(unsigned long flash, unsigned short dest, unsigned short words)
{
	while (load_left)		/* one at a time */
		__sleep();
	global_interrupt_disable();
	load_flash = flash;
	load_dest = dest;
	load_left = words;
	global_interrupt_enable();
}

short music_loading(void)
{
	return load_left || dma_busy;
}

void sfx_play(short sound)
{
	sfx_wanted[sound] = 1;
}
