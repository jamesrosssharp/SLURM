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
 * There are two pictures, there too (written with st.ex): one is shown
 * while the other is drawn, and the vsync interrupt swaps them
 * (vblank_hook, loader.c). Drawing the crawl takes more than half a frame
 * (and more again with the music's interrupts in the middle of it), so
 * the beam would catch up with the drawing of a single picture, and on the
 * hardware the rows it caught flashed. A frame that takes too long shows
 * the last one for another frame instead.
 *
 * The stars are background layer 0 (behind the sprites), tiles with a
 * star or two in them, in video memory after the second picture
 * (CRAWL_STARS). They twinkle. They were sprites once, but with the
 * crawl's on the same lines they came close to the time the sprite
 * hardware has for a line; now the crawl's four sprites are all there is.
 *
 * The rest is at the top of KAKADU_RAM. The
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
void crawl_span(unsigned short last, const struct crawl_row* row, const unsigned char* exp);	/* last: EX() */
void crawl_copy_ex(unsigned short* dst, unsigned short src, short words);	/* src: in the upper bank */
void crawl_or_ex(unsigned short* dst, unsigned short src, short words);
void crawl_clear(unsigned short* dst, short words);
void crawl_clear_ex(unsigned short dst, short words);	/* dst: EX() */
void load_sprite_a(short sprite, short a);	/* sprite.asm */

#define PTR(w)		((void*)((unsigned short)(w) * 2u))	/* word address to pointer */
#define EX(w)		((unsigned short)((w) - 0x8000u) * 2u)	/* word address to st.ex's in the upper bank */
#define FB_STRIDE	64		/* words a row of the picture */
#define FB_LEFT		((SCREEN_W - 256) / 2)	/* the picture on the screen */
#define FB_WORDS	(CRAWL_ROWS * FB_STRIDE)
#define EXP_PAD		8		/* zero bytes each side of the row */
#define BG_LEFT		24		/* screen (0, 0) in background raster coordinates (screen.c) */
#define BG_TOP		16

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

static const unsigned short* const zt = PTR(CRAWL_ZT);
static const struct crawl_row* const rows = PTR(CRAWL_TAB);
static const unsigned short* const nib = PTR(CRAWL_NIB);
static const unsigned short* const text_index = PTR(CRAWL_INDEX);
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

/* The pictures' word addresses */
static const unsigned short pictures[2] = { CRAWL_FB, CRAWL_FB2 };

/* A picture of the crawl, the rows first to last of it */
static void draw_picture(unsigned short pic, short first, short last)
{
	short k;

	for (k = 0; k < 4; k++)
		sprite_raw4(pic + first * FB_STRIDE + k * 16, FB_LEFT + k * 64, CRAWL_TOP + first,
			    64, last - first + 1, PAL_CRAWL);
}

/* The stars' colours, twinkling, at level/15 of their brightness */
static unsigned short star_rgb[4];	/* for the next frame, vblank_show() */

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
		star_rgb[k] = g << 8 | g << 4 | g;
	}
}

/*
 * The crawl at 'scroll' (1/32 rows of the text past the bottom of the
 * screen), into picture p: screen row i shows the text's rows from where
 * it starts to where the row under it starts. dirty[i] has bit p set while
 * row i of picture p has text in it.
 */
static void draw_crawl(short scroll, short p)
{
	const struct crawl_row* row = rows;
	unsigned short line = pictures[p];
	unsigned char bit = 1 << p;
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
			crawl_span(EX(line + FB_STRIDE / 2 + row->n / 2 - 1), row, EXP);
			dirty[i] |= bit;
		}
		else if (dirty[i] & bit)
		{
			crawl_clear_ex(EX(line + FB_STRIDE / 2 - row->n / 2), row->n);
			dirty[i] &= ~bit;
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
			crawl_span(EX(CRAWL_FB + (INTRO_ROW + line * INTRO_PITCH + r + 1) * FB_STRIDE - 1), &flat, EXP);
		}
}

/* Show the intro's rows of the picture for a frame */
static void intro_frame(void)
{
	sprites_begin();
	draw_picture(CRAWL_FB, INTRO_ROW, INTRO_ROW + (INTRO_LINES - 1) * INTRO_PITCH + 7);
	frame_end();
}

/*
 * Each frame of the crawl (which picture, and the stars' colours) goes out
 * from the vsync interrupt (vblank_hook, loader.c), at the start of the
 * blank: the main program can be held up past the blank by the music's
 * interrupts. The crawl's four sprites are set up once (their places
 * never change), and each frame the interrupt writes only their picture
 * addresses, worked out from shown: as little as it can, since a whole
 * sprite went black now and then, with the music playing, when it wrote
 * all of each sprite's registers from screen.c's tables. frame_post()
 * hands it the frame and waits until it's out.
 */
extern void (*volatile vblank_hook)(void);
static volatile short posted;
static volatile unsigned short shown;	/* the picture's word address */

static void vblank_show(void)
{
	unsigned short a;
	short k;

	if (!posted)
		return;
	for (k = 0; k < 4; k++)
		__out(PALETTE + PAL_STARS * 16 + STAR_COLOUR0 + k, star_rgb[k]);
	a = shown;
	load_sprite_a(0, a);
	load_sprite_a(1, a + 16);
	load_sprite_a(2, a + 32);
	load_sprite_a(3, a + 48);
	posted = 0;
}

static void frame_post(unsigned short pic)
{
	shown = pic;
	vblank_hook = vblank_show;
	posted = 1;
	while (posted)
		__sleep();
}

short applet_main(short arg)
{
	short i, t, flags = 0, p;
	short scroll, end;

	__out(0x5d22, 0);			/* black */
	for (i = 0; i < 16; i++)
	{
		__out(PALETTE + COL(i), 0);
		__out(PALETTE + PAL_STARS * 16 + i, 0);
	}
	prev_keys = __in(0x1001);		/* a key held from before doesn't count */

	/* The tables, the text and the stars, and the picture empty */
	flash_copy(CRAWL_DATA_FLASH, CRAWL_DATA, CRAWL_DATA_WORDS);
	flash_copy(CRAWL_TEXT_FLASH, CRAWL_TEXT_RAM, CRAWL_TEXT_WORDS);
	flash_copy(CRAWL_STARS_FLASH, CRAWL_STARS, CRAWL_STARS_WORDS);
	crawl_clear_ex(EX(CRAWL_FB), FB_WORDS);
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

	/* The crawl: both pictures empty, and the row buffer (the intro's
	 * rows were wider than the crawl's) */
	sprites_begin();
	frame_end();
	crawl_clear_ex(EX(CRAWL_FB), FB_WORDS);
	crawl_clear_ex(EX(CRAWL_FB2), FB_WORDS);
	crawl_clear((unsigned short*)exp_buf, (EXP_PAD * 2 + 256) / 2);
	for (i = 0; i < CRAWL_ROWS; i++)
		dirty[i] = 0;
	for (i = 1; i <= TEXT_COLOURS; i++)
		__out(PALETTE + COL(i), dim(TEXT_RGB, i * 15 / TEXT_COLOURS));
	music_start(SONG_INTRO);

	/* The crawl's sprites: their places, for good (draw_picture()'s
	 * order: sprite k shows the picture's words 16 k on) */
	sprites_begin();
	draw_picture(pictures[0], 0, CRAWL_ROWS - 1);
	frame_end();

	/* The stars' layer on (their colours black until the first frame),
	 * set up as picture_on() sets up a layer; the other layer off */
	__out(0x5d00, 1 | (PAL_STARS << 4) | (3 << 8));	/* on, colours 16 * PAL_STARS, 32 tiles a row */
	__out(0x5d01, 32 + 16 - BG_LEFT);
	__out(0x5d02, 16 - BG_TOP);
	__out(0x5d03, CRAWL_STARS_MAP - 16 - 1);
	__out(0x5d04, CRAWL_STARS);
	__out(0x5d05, 0);

	/* until the last row of the text has gone past the top */
	end = (CRAWL_TEXT_ROWS << CRAWL_Z_SHIFT) + zt[0];
	scroll = -(1 << CRAWL_Z_SHIFT);
	p = 0;				/* the picture drawn, then shown */
	for (t = 0; scroll < end + (STARS_AFTER + FADE_OUT) * SPEED; t++, scroll += SPEED)
	{
		short after = (scroll - end) / SPEED;	/* frames since the text went */

		if (scroll < end)
		{
			p ^= 1;			/* not the one on the screen */
			draw_crawl(scroll, p);
		}
		twinkle(t, after < STARS_AFTER ? 15 : (STARS_AFTER + FADE_OUT - after) * 15 / FADE_OUT);
		frame_post(pictures[p]);
		if (skip_pressed())
		{
			flags = APPLET_SKIPPED;
			break;
		}
	}

done:
	/* off the screen: the title loads its own pictures over this */
	vblank_hook = 0;
	sprites_off();
	__out(0x5d00, 0);
	__out(0x5d05, 0);
	return flags;
}
