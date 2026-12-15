/*
 * screen.c: sprites, and waiting for the vertical blank, linked into each
 * applet (jpta.h).
 *
 * Each frame's sprites are listed in a copy of the sprite registers,
 * written to the hardware at the next vblank. Later ones are drawn on top.
 */

#include <game_io.h>
#include "jpta.h"

extern void load_sprite_x(short sprite, short x);
extern void load_sprite_y(short sprite, short y);
extern void load_sprite_h(short sprite, short h);
extern void load_sprite_a(short sprite, short a);

extern volatile short vsync;	/* set by the vsync interrupt (top.asm) */

#define SPRITE_LEFT	24	/* screen (0, 0) in sprite coordinates */
#define SPRITE_TOP	16

#define MAX_SPRITES	64

static unsigned short shadow_x[MAX_SPRITES], shadow_y[MAX_SPRITES];
static unsigned short shadow_h[MAX_SPRITES], shadow_a[MAX_SPRITES];
static short n_sprites;		/* in the frame being built */
static short n_shown;		/* enabled in the hardware */

/* The width field counts 4 per 3 pixels at 5 bpp (the last pixel's count) */
#define WIDTH_5BPP(px)	(((px) - 1) / 3 * 4 + ((px) - 1) % 3)

/* A w x h picture at word address addr, at screen x, y, clipped */
void sprite_raw(unsigned short addr, short x, short y, short w, short h, short pal)
{
	if (n_sprites == MAX_SPRITES || x >= SCREEN_W || y >= SCREEN_H)
		return;
	/* off the left of the raster: drop whole words (3 pixels) */
	if (x < -SPRITE_LEFT)
	{
		short words = (-SPRITE_LEFT - x + 2) / 3;
		addr += words;
		x += words * 3;
		w -= words * 3;
	}
	/* and off the top, whole rows */
	if (y < -SPRITE_TOP)
	{
		short rows = -SPRITE_TOP - y;
		addr += rows * SPRITE_ROW;
		y += rows;
		h -= rows;
	}
	if (y + h > SCREEN_H)
		h = SCREEN_H - y;
	if (w <= 0 || h <= 0)
		return;
	x += SPRITE_LEFT;
	y += SPRITE_TOP;
	shadow_x[n_sprites] = (x & 0x3ff) | (1 << 10) | (pal << 11) | (1 << 15);
	shadow_y[n_sprites] = (y & 0x3ff) | (WIDTH_5BPP(w) << 10);
	shadow_h[n_sprites] = ((y + h - 1) & 0x3ff) | (1 << 15);
	shadow_a[n_sprites] = addr;
	n_sprites++;
}

/* A 4 bpp w x h picture (w up to 64) at word address addr, at screen x, y:
 * not clipped, so all on the screen */
void sprite_raw4(unsigned short addr, short x, short y, short w, short h, short pal)
{
	if (n_sprites == MAX_SPRITES)
		return;
	x += SPRITE_LEFT;
	y += SPRITE_TOP;
	shadow_x[n_sprites] = (x & 0x3ff) | (1 << 10) | (pal << 11) | (1 << 15);
	shadow_y[n_sprites] = (y & 0x3ff) | ((w - 1) << 10);
	shadow_h[n_sprites] = (y + h - 1) & 0x3ff;
	shadow_a[n_sprites] = addr;
	n_sprites++;
}

/* The sprites for the next frame are drawn after this */
void sprites_begin(void)
{
	n_sprites = 0;
}

/* The start of the next vertical blank, not one already past: a frame
 * that took too long waits for the next blank rather than going out in
 * the middle of the screen */
void frame_wait(void)
{
	vsync = 0;
	while (!vsync)
		__sleep();
	vsync = 0;
}

void sprites_show(void)
{
	short i;

	for (i = 0; i < n_sprites; i++)
	{
		load_sprite_x(i, shadow_x[i]);
		load_sprite_y(i, shadow_y[i]);
		load_sprite_h(i, shadow_h[i]);
		load_sprite_a(i, shadow_a[i]);
	}
	for (; i < n_shown; i++)
		load_sprite_x(i, 0);
	n_shown = n_sprites;
}

void frame_end(void)
{
	frame_wait();
	sprites_show();
}

/* No sprites shown, from the next vblank: before an applet ends, so that
 * none show what the next one loads over */
void sprites_off(void)
{
	sprites_begin();
	frame_end();
}

/* n colours (0xRGB) to the palette from colour 'first', at level/FADE_FULL
 * of their brightness: for fading the screen in and out */
void load_palette_dim(const unsigned short* pal, short first, short n, short level)
{
	short i;

	for (i = 0; i < n; i++)
		__out(0x5e00 + first + i, colour_dim(pal[i], level));
}

unsigned short colour_dim(unsigned short rgb, short level)
{
	unsigned short r = (rgb >> 8) & 15, g = (rgb >> 4) & 15, b = rgb & 15;

	return (r * level / FADE_FULL) << 8 | (g * level / FADE_FULL) << 4 | (b * level / FADE_FULL);
}

/*
 * A picture for the whole screen (gen-assets.py's SCREENS): both
 * background layers, each its own tiles (at TILESET0, TILESET1), map
 * (32 tiles a row, on a word) and colours (0-15, 16-31). The layers at the
 * top left of their maps, as kakadu.c's set_layer() does it: the map
 * started a row and a word early, X and Y to match.
 *
 * The hardware's layers read only video memory, the upper three banks
 * (word 0x4000 on: slurm16_memory_arbiter.v), not the applet's memory, where
 * the pictures' maps are: a layer reading there gets no answer, and shows
 * nothing. So picture_on() copies the maps to PICTURE_MAPS, in KAKADU_RAM
 * (free while a picture shows: a level copies its frames there when it
 * starts, and won.c's lyrics are below it), which the program can write
 * too, and the layers show them from there. picture_map() is where a
 * layer's map is, for a picture that changes it as it shows.
 */

#define BG_LEFT		24	/* screen (0, 0) in background raster coordinates */
#define BG_TOP		16

#define PICTURE_MAPS		0x7c00	/* word address: layer 0's map, then layer 1's */
#define PICTURE_MAP_WORDS	256	/* 32 tiles a row, 16 rows */

unsigned char* picture_map(short l)
{
	return (unsigned char*)((PICTURE_MAPS + l * PICTURE_MAP_WORDS) * 2u);
}

void picture_on(const unsigned char* map0, const unsigned char* map1)
{
	const unsigned char* map[2] = { map0, map1 };
	short l, i;

	for (l = 0; l < 2; l++)
	{
		unsigned short* to = (unsigned short*)picture_map(l);
		const unsigned short* from = (const unsigned short*)map[l];

		if (from != to)
			for (i = 0; i < PICTURE_MAP_WORDS; i++)
				to[i] = from[i];
	}
	frame_wait();
	for (l = 0; l < 2; l++)
	{
		unsigned short r = 0x5d00 + l * 5;

		__out(r, 1 | (l << 4) | (3 << 8));	/* on, colours 16 * l, 32 tiles a row */
		__out(r + 1, 32 + 16 - BG_LEFT);
		__out(r + 2, 16 - BG_TOP);
		__out(r + 3, PICTURE_MAPS + l * PICTURE_MAP_WORDS - 16 - 1);
		__out(r + 4, l ? 0xc000 : 0x8000);
	}
	sprites_show();
}

void picture_off(void)
{
	frame_wait();
	__out(0x5d00, 0);
	__out(0x5d05, 0);
}

void picture_colours(const unsigned short* pal0, const unsigned short* pal1, short level)
{
	__out(0x5d22, 0);	/* behind: black (no tile leaves it showing) */
	load_palette_dim(pal0, 0, 16, level);
	load_palette_dim(pal1, 16, 16, level);
}
