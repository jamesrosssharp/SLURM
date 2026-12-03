/*
 * The opening crawl (an applet, applet.h). "A long time ago in a galaxy far, far away...." in
 * blue on black fades in and out; then, over the stars, with the music
 * starting, the story crawls up the screen and away towards the horizon,
 * fading as it goes. A or B skips to the title screen (APPLET_SKIPPED).
 *
 * The text lies on a plane tilted away from the viewer: a screen row shows
 * it smaller the higher up it is, and further along it. There is nothing
 * in the hardware to scale a picture, so each frame the program draws it,
 * a row at a time, into a 4 bpp picture 256 pixels wide (four sprites side
 * by side) over the bottom of the screen. gen-assets.py works out for each
 * screen row how big the text is there and how far along it (crawl.h); a
 * row is drawn by spreading the row of the text it shows out to a byte a
 * pixel, then stepping through that at the row's size (crawl.asm). Where a
 * screen row spans more than one row of the text (far away), those rows
 * are ORed together first, so that thin strokes don't flicker in and out.
 * The text's rows are in video memory (the upper bank, read with ld.ex),
 * where the title art goes afterwards: there isn't room for them here.
 *
 * The rows are drawn from the top down straight after the vertical blank:
 * the top ones are narrow and quick, so the drawing stays ahead of the
 * picture going out to the screen, and one picture is enough.
 *
 * The stars are in the top corners of the picture, which the text never
 * reaches, and each column of a word of them there is a sprite 4 pixels
 * wide, put about the screen behind the picture. They twinkle. The sprites
 * have a palette of their own: in the picture's the stars' colours are
 * black, or the corners, with every star of every sprite, would be
 * crowded with them.
 *
 * All of it is in KAKADU_RAM, with the music's buffers at its bottom. The
 * music (INTRO.IT) starts with the crawl and plays on, while the title
 * screen loads, into it.
 */

#include <game_io.h>
#include "applet.h"
#include "jpta.h"
#include "crawl.h"
#include "music.h"

struct crawl_row {
	unsigned short step_lo, step_hi;	/* a pixel to the left, in the text, 16.16 */
	unsigned short u0;			/* the rightmost pixel's place in the text, 8.8 */
	short n;				/* words, around the middle of the picture */
	unsigned short col;			/* the colour in each nibble; 0: not drawn */
};

void crawl_expand(const unsigned short* src, unsigned char* dst, short words, const unsigned short* nib);
void crawl_span(unsigned short* last, const struct crawl_row* row, const unsigned char* exp);
void crawl_copy_ex(unsigned short* dst, unsigned short src, short words);	/* src: in the upper bank */
void crawl_or_ex(unsigned short* dst, unsigned short src, short words);
void crawl_clear(unsigned short* dst, short words);

#define PTR(w)		((void*)((unsigned short)(w) * 2u))	/* word address to pointer */
#define FB_STRIDE	64		/* words a row of the picture */
#define FB_LEFT		((SCREEN_W - 256) / 2)	/* the picture on the screen */
#define FB_WORDS	(CRAWL_ROWS * FB_STRIDE)
#define EXP_PAD		8		/* zero bytes each side of the row */

#define PALETTE		0x5e00		/* the colours, from 0 */
#define COL(c)		(PAL_CRAWL * 16 + (c))

/* "A long time ago...": the picture's rows its lines go on */
#define INTRO_ROW	34
#define INTRO_PITCH	12
#define INTRO_COLOUR	1
#define INTRO_BLUE	0x04de		/* at its brightest */
#define INTRO_FADE	32		/* frames to fade in, and out */
#define INTRO_HOLD	180		/* frames shown */
#define INTRO_DARK	60		/* frames of black after */

#define TEXT_RGB	0x0eb3		/* the crawl's yellow, at its brightest */
#define SPEED		8		/* 1/32 rows of the text a frame */
#define STARS_AFTER	90		/* frames of stars after the text has gone */
#define FADE_OUT	32		/* then they fade, over this many */

#define STAR_SPRITES	56

static const unsigned short* const zt = PTR(CRAWL_ZT);
static const struct crawl_row* const rows = PTR(CRAWL_TAB);
static const unsigned short* const nib = PTR(CRAWL_NIB);
static const unsigned short* const text_index = PTR(CRAWL_INDEX);
static unsigned short* const fb = PTR(CRAWL_FB);
static unsigned char* const exp_buf = PTR(CRAWL_EXP);
static unsigned short* const tmp = PTR(CRAWL_TMP);
static unsigned char* const dirty = PTR(CRAWL_DIRTY);

#define EXP	(exp_buf + EXP_PAD)	/* the row's pixel 0 */

static unsigned short prev_keys;

/* Has A or B been pressed (since last time)? */
static short skip_pressed(void)
{
	unsigned short keys = __in(0x1001);
	unsigned short pressed = keys & ~prev_keys;

	prev_keys = keys;
	return (pressed & (KEY_A | KEY_B)) != 0;
}

/* A colour 0xRGB at level/15 of its brightness */
static unsigned short dim(unsigned short rgb, short level)
{
	short r = (rgb >> 8) & 15, g = (rgb >> 4) & 15, b = rgb & 15;

	return (r * level / 15) << 8 | (g * level / 15) << 4 | (b * level / 15);
}

/* The crawl's picture, the rows first to last of it */
static void draw_picture(short first, short last)
{
	short k;

	for (k = 0; k < 4; k++)
		sprite_raw4(CRAWL_FB + first * FB_STRIDE + k * 16, FB_LEFT + k * 64, CRAWL_TOP + first,
			    64, last - first + 1, PAL_CRAWL);
}

/* 0 to n - 1, from a random 16 bits */
#define RANGE(r, n)	((short)(((unsigned long)(r) * (n)) >> 16))

/* The star sprites: from a seed, so they are in the same places each frame */
static void draw_stars(void)
{
	unsigned short seed = 1977;
	short i;

	for (i = 0; i < STAR_SPRITES; i++)
	{
		short x, y, c;

		seed = seed * 25173 + 13849;
		x = RANGE(seed, SCREEN_W - 4);
		seed = seed * 25173 + 13849;
		y = RANGE(seed, SCREEN_H - STAR_ROWS);
		seed = seed * 25173 + 13849;
		c = RANGE(seed, STAR_COLS);
		c = c < STAR_COLS / 2 ? c : STAR_COL2 + c - STAR_COLS / 2;
		sprite_raw4(CRAWL_FB + c, x, y, 4, STAR_ROWS, PAL_STARS);
	}
}

/* The stars' colours, twinkling, at level/15 of their brightness */
static void twinkle(short t, short level)
{
	short k;

	for (k = 0; k < 4; k++)
	{
		short v = (t + k * 23) & 63;
		short g = 5 + 3 * k + ((v < 32 ? v : 63 - v) >> 3);	/* 5 - 17 */

		if (g > 15)
			g = 15;
		g = g * level / 15;
		__out(PALETTE + PAL_STARS * 16 + STAR_COLOUR0 + k, g << 8 | g << 4 | g);
	}
}

/*
 * The crawl at 'scroll' (1/32 rows of the text past the bottom of the
 * screen): screen row i shows the text's rows from where it starts to
 * where the row under it starts.
 */
static void draw_crawl(short scroll)
{
	const struct crawl_row* row = rows;
	unsigned short* line = fb;
	short next = (scroll - (short)zt[0]) >> CRAWL_Z_SHIFT;
	short i;

	for (i = 0; i < CRAWL_ROWS; i++, row++, line += FB_STRIDE)
	{
		short b = next, end;
		const unsigned short* src = 0;

		next = (scroll - (short)zt[i + 1]) >> CRAWL_Z_SHIFT;
		end = next > b ? next : b + 1;
		if (b < 0)
			b = 0;
		if (end > CRAWL_TEXT_ROWS)
			end = CRAWL_TEXT_ROWS;
		if (row->col)
		{
			for (; b < end; b++)
			{
				unsigned short r = text_index[b];

				if (!r)
					continue;		/* blank */
				if (src)
					crawl_or_ex(tmp, r, CRAWL_ROW_WORDS);
				else
				{
					crawl_copy_ex(tmp, r, CRAWL_ROW_WORDS);
					src = tmp;
				}
			}
		}
		if (src)
		{
			crawl_expand(src, EXP, CRAWL_ROW_WORDS, nib);
			crawl_span(line + FB_STRIDE / 2 + row->n / 2 - 1, row, EXP);
			dirty[i] = 1;
		}
		else if (dirty[i])
		{
			crawl_clear(line + FB_STRIDE / 2 - row->n / 2, row->n);
			dirty[i] = 0;
		}
	}
}

/* "A long time ago in a galaxy far, far away....": into the picture, flat */
static void draw_intro(void)
{
	static const struct crawl_row flat = {
		0, 0xffff,			/* a whole pixel a pixel */
		0xff80,				/* pixel 255.5 */
		FB_STRIDE,
		INTRO_COLOUR * 0x1111,
	};
	short line, r;

	for (line = 0; line < INTRO_LINES; line++)
		for (r = 0; r < 8; r++)
		{
			flash_copy(INTRO_FLASH + (line * 8 + r) * INTRO_ROW_WORDS, CRAWL_TMP, INTRO_ROW_WORDS);
			crawl_expand(tmp, EXP, INTRO_ROW_WORDS, nib);
			crawl_span(fb + (INTRO_ROW + line * INTRO_PITCH + r + 1) * FB_STRIDE - 1, &flat, EXP);
		}
}

/* Show the intro's rows of the picture for a frame */
static void intro_frame(void)
{
	sprites_begin();
	draw_picture(INTRO_ROW, INTRO_ROW + (INTRO_LINES - 1) * INTRO_PITCH + 7);
	frame_end();
}

short applet_main(short arg)
{
	short i, t, flags = 0;
	short scroll, end;

	__out(0x5d22, 0);			/* black */
	for (i = 0; i < 16; i++)
	{
		__out(PALETTE + COL(i), 0);
		__out(PALETTE + PAL_STARS * 16 + i, 0);
	}
	prev_keys = __in(0x1001);		/* a key held from before doesn't count */

	/* The tables and the text, and the picture empty but for the stars
	 * (unseen: their colours are black) */
	flash_copy(CRAWL_DATA_FLASH, CRAWL_DATA, CRAWL_DATA_WORDS);
	flash_copy(CRAWL_TEXT_FLASH, CRAWL_TEXT_RAM, CRAWL_TEXT_WORDS);
	flash_copy(CRAWL_FB_FLASH, CRAWL_FB, FB_WORDS);
	crawl_clear(tmp, CRAWL_ROW_WORDS + (EXP_PAD * 2 + 256) / 2);	/* and the row after it */

	/* A long time ago... */
	draw_intro();
	for (t = 0; t < 2 * INTRO_FADE + INTRO_HOLD + INTRO_DARK; t++)
	{
		short level = t < INTRO_FADE ? t * 15 / INTRO_FADE :
			      t < INTRO_FADE + INTRO_HOLD ? 15 :
			      t < 2 * INTRO_FADE + INTRO_HOLD ? (2 * INTRO_FADE + INTRO_HOLD - t) * 15 / INTRO_FADE :
			      0;

		__out(PALETTE + COL(INTRO_COLOUR), dim(INTRO_BLUE, level));
		intro_frame();
		if (skip_pressed())
		{
			flags = APPLET_SKIPPED;
			goto done;
		}
	}

	/* The crawl: the picture empty again, and the row buffer (the
	 * intro's rows were wider than the crawl's) */
	sprites_begin();
	frame_end();
	flash_copy(CRAWL_FB_FLASH, CRAWL_FB, FB_WORDS);
	crawl_clear((unsigned short*)exp_buf, (EXP_PAD * 2 + 256) / 2);
	for (i = 0; i < CRAWL_ROWS; i++)
		dirty[i] = 0;
	for (i = 1; i <= TEXT_COLOURS; i++)
		__out(PALETTE + COL(i), dim(TEXT_RGB, i * 15 / TEXT_COLOURS));
	music_start();

	/* until the last row of the text has gone past the top */
	end = (CRAWL_TEXT_ROWS << CRAWL_Z_SHIFT) + zt[0];
	scroll = -(1 << CRAWL_Z_SHIFT);
	for (t = 0; scroll < end + (STARS_AFTER + FADE_OUT) * SPEED; t++, scroll += SPEED)
	{
		short after = (scroll - end) / SPEED;	/* frames since the text went */

		twinkle(t, after < STARS_AFTER ? 15 : (STARS_AFTER + FADE_OUT - after) * 15 / FADE_OUT);
		sprites_begin();
		draw_stars();
		draw_picture(0, CRAWL_ROWS - 1);
		frame_end();
		if (scroll < end)
			draw_crawl(scroll);
		if (skip_pressed())
		{
			flags = APPLET_SKIPPED;
			break;
		}
	}

done:
	/* off the screen: the title loads its own pictures over this */
	sprites_off();
	return flags;
}
