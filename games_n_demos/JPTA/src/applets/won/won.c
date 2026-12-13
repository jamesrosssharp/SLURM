/*
 * After the last stage is cleared (an applet, applet.h): John and Pete
 * rocking out (assets/Won1.png), in 30 colours on the two background
 * layers as the explain applet's picture is (won.h; screen.c shows it),
 * and a karaoke under it: "I was made for tax reform baby, you were made
 * for GST, I can't get enough of you baby, can you get enough of me!", a
 * line at a time, the words turning yellow as they are sung and a ball
 * bouncing from syllable to syllable over them. The intro's music plays.
 *
 * The lines and the ball are 4 bpp sprite pictures (gen-assets.py), copied
 * from flash to LYRICS. A line is drawn as sprites of up to 64 pixels, the
 * part sung (to the left of 'done') in the sung colours (PAL_SUNG), the
 * rest in the others (PAL_UNSUNG): the split is on a word of the
 * picture, 4 pixels.
 *
 * It fades in, sings it all SINGS times, and fades out with the music; A
 * or B cuts it short. Then the loader goes back to the title screen.
 */

#include <game_io.h>
#include "applet.h"
#include "jpta.h"
#include "won.h"
#include "music.h"

#define FADE		32	/* frames to fade in, and out */
#define LEAD_IN		60	/* frames before the first syllable */
#define HOLD		120	/* frames after the last */
#define SINGS		2	/* times through */
#define WIPE		16	/* the most frames a syllable takes to turn yellow */
#define BOUNCE		14	/* pixels: the ball's highest, over a syllable */

#define LYRICS		0x4000	/* word address: KAKADU_RAM, free here */
#define TEXT_Y		(WON_BOTTOM + 22)	/* the line's top on the screen */
#define BALL_Y		(TEXT_Y - 9)	/* the ball's top, landed */

#define PAL_UNSUNG	2	/* colours 32-47 (the picture's are 0-31) */
#define PAL_SUNG	3	/* 48-63 */

/* 1: the letters, 2: their shadow, 3-5: the ball (in PAL_UNSUNG) */
static const unsigned short unsung[16] = { 0, 0xfff, 0x000, 0x700, 0xe22, 0xfcc };
static const unsigned short sung[16] = { 0, 0xfd5, 0x000, 0x700, 0xe22, 0xfcc };

static unsigned short prev_keys;

/* A or B pressed since last asked: a key held from before doesn't count */
static short pressed(void)
{
	unsigned short keys = __in(0x1001);
	short p = keys & ~prev_keys & (KEY_A | KEY_B);

	prev_keys = keys;
	return p;
}

static void colours(short level)
{
	picture_colours(won_palette0, won_palette1, level);
	load_palette_dim(unsung, PAL_UNSUNG * 16, 16, level);
	load_palette_dim(sung, PAL_SUNG * 16, 16, level);
}

/* Line n, the screen x of its left */
static short line_x(short n)
{
	return (SCREEN_W - won_line[n].w) / 2;
}

/* The screen x of syllable s's middle, in line n */
static short syllable_x(short n, short s)
{
	return line_x(n) + (won_syllable[s].x0 + won_syllable[s].x1) / 2;
}

/* Line n, yellow to the left of 'done' (pixels into it) */
static void draw_line(short n, short done)
{
	unsigned short addr = LYRICS + n * WON_LYRIC_ROWS * SPRITE_ROW;
	short x = line_x(n), w = won_line[n].w + 1;	/* and the shadow */
	short c;

	done &= ~3;
	for (c = 0; c < w; c += 64)
	{
		short end = c + 64 < w ? c + 64 : w;
		short split = done < c ? c : done > end ? end : done;

		if (split > c)
			sprite_raw4(addr + c / 4, x + c, TEXT_Y, split - c, WON_LYRIC_ROWS, PAL_SUNG);
		if (end > split)
			sprite_raw4(addr + split / 4, x + split, TEXT_Y, end - split, WON_LYRIC_ROWS, PAL_UNSUNG);
	}
}

static void draw_ball(short x, short y)
{
	sprite_raw4(LYRICS + WON_BALL_ROW * SPRITE_ROW, x - 4, y, 8, 8, PAL_UNSUNG);
}

/* Line n with nothing sung, the ball on its first syllable */
static void draw_waiting(short n)
{
	sprites_begin();
	draw_line(n, 0);
	draw_ball(syllable_x(n, won_line[n].first), BALL_Y);
}

/* Up to frames frames of line n waiting to be sung; 1 if A or B */
static short wait(short frames, short n)
{
	while (frames--)
	{
		draw_waiting(n);
		frame_end();
		if (pressed())
			return 1;
	}
	return 0;
}

/* Sing line n: each syllable turns yellow as the ball, landing on it, bounces
 * on to the next (or, the last, the next line's first, or stays); 1 if A or
 * B */
static short sing(short n, short next)
{
	short s, last = won_line[n].first + won_line[n].n - 1;

	for (s = won_line[n].first; s <= last; s++)
	{
		short f = won_syllable[s].frames, t;
		short x0 = syllable_x(n, s);
		short x1 = s < last ? syllable_x(n, s + 1) : next >= 0 ? syllable_x(next, won_line[next].first) : x0;
		short wipe = f < WIPE ? f : WIPE;

		for (t = 0; t < f; t++)
		{
			short from = won_syllable[s].x0, to = won_syllable[s].x1;
			short done = t < wipe ? from + (to - from) * (t + 1) / wipe : to;
			short x = x0 + (short)((long)(x1 - x0) * t / f);
			short y = BALL_Y - (short)(4L * BOUNCE * t * (f - t) / ((long)f * f));

			sprites_begin();
			draw_line(n, done);
			draw_ball(x, y);
			frame_end();
			if (pressed())
				return 1;
		}
	}
	return 0;
}

short applet_main(short arg)
{
	short t, n, k, skip = 0;

	(void)arg;
	prev_keys = __in(0x1001);
	music_start(SONG_INTRO);
	colours(0);
	flash_copy(WON_TILES0_FLASH, TILESET0, WON_TILES0_WORDS);
	flash_copy(WON_TILES1_FLASH, TILESET1, WON_TILES1_WORDS);
	flash_copy(WON_LYRIC_FLASH, LYRICS, WON_LYRIC_WORDS);
	draw_waiting(0);
	picture_on(won_map0, won_map1);

	for (t = 1; t <= FADE; t++)
	{
		draw_waiting(0);
		frame_end();
		colours(FADE_FULL * t / FADE);
	}

	skip = wait(LEAD_IN, 0);
	for (k = 0; k < SINGS && !skip; k++)
		for (n = 0; n < WON_LINES && !skip; n++)
		{
			short next = n + 1 < WON_LINES ? n + 1 : k + 1 < SINGS ? 0 : -1;

			skip = sing(n, next);
		}
	if (!skip)
	{
		/* the last line all yellow, the ball come to rest */
		n = WON_LINES - 1;
		for (t = 0; t < HOLD && !pressed(); t++)
		{
			sprites_begin();
			draw_line(n, won_line[n].w + 4);
			draw_ball(syllable_x(n, won_line[n].first + won_line[n].n - 1), BALL_Y);
			frame_end();
		}
	}

	music_fade(FADE);
	for (t = FADE - 1; t >= 0; t--)
	{
		frame_end();		/* the last frame's sprites again */
		colours(FADE_FULL * t / FADE);
	}
	sprites_off();
	picture_off();
	return 0;
}
