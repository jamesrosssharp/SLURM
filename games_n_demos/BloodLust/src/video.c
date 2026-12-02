/*
 * video.c: sprites, parallax backgrounds and copper effects for BloodLust.
 */

#include <game_io.h>
#include "video.h"

/* sprite.asm / palette.asm / copper.asm */
extern void load_sprite_x(short sprite, short x);
extern void load_sprite_y(short sprite, short y);
extern void load_sprite_h(short sprite, short h);
extern void load_sprite_a(short sprite, short a);
extern void load_bl_copper_list(void);
extern void update_bl_copper_list(void);

extern unsigned short bloodlust_copper_list[];
extern short bloodlust_sprites_palette;
extern short bloodlust_tiles_palette;
extern short bg1_tilemap;
extern short bg2_tilemap;

/* Screen position (0, 0) in sprite coordinates */
#define SPRITE_X_OFS	24
#define SPRITE_Y_OFS	RASTER_Y_OFS

#define MAX_SPRITES	128

#define SPRITE_X(x, en, pal) (((x) & 0x3ff) | (((en) & 1) << 10) | (((pal) & 0xf) << 11) | 0x8000)
#define SPRITE_Y(y, w)	     (((y) & 0x3ff) | (((w) & 0x3f) << 10))

/*
 * The game builds each frame's sprites in a shadow copy of the sprite
 * registers; video_vblank() copies it to the hardware at the start of the
 * next vertical blank, so the display never shows a half updated frame.
 */
static unsigned short shadow_x[MAX_SPRITES];
static unsigned short shadow_y[MAX_SPRITES];
static unsigned short shadow_h[MAX_SPRITES];
static unsigned short shadow_a[MAX_SPRITES];

/*
 * Palettes, kept here so they can be faded: video_vblank() writes them to
 * the hardware when they change, each channel scaled towards black.
 */

#define PAL_BANKS	6

static short palettes[PAL_BANKS * 16];
static unsigned char fade_tab[16];	/* a channel's value through the fade */
static short fade_level;
static short pal_dirty;
static short intro;			/* video_intro() */

/* video_intro_layers(): the background layers' registers while the intro
 * runs, written at the vblank */
#define BG_CONTROL(pal)	(0x1 | ((pal) << 4) | (3 << 8))	/* on, 32 tile rows, 16 x 16 tiles */
#define BG_X_OFS	8	/* a layer's X at screen x 0, less 16: the hardware draws column 0 one tile in */
#define BG_Y_OFS	(RASTER_Y_OFS + 1)	/* a layer's Y at screen row 0: a row on from a sprite's, as the emulator draws them */
#define BG_ROW_PX	(32 * 16)	/* X wraps within a map row */
static short intro_layers;
static unsigned short intro_bg[2][4];	/* control, X, Y, map; then the tile set */
static unsigned short intro_sheet[2];

void video_palette(short bank, const short* colours)
{
	short i;
#pragma clang loop unroll(disable)
	for (i = 0; i < 16; i++)
		palettes[bank * 16 + i] = colours[i];
	pal_dirty = 1;
}

void video_fade(short level)
{
	short v;

	fade_level = level;
#pragma clang loop unroll(disable)
	for (v = 0; v < 16; v++)
		fade_tab[v] = (v * (15 - level) + 7) / 15;
	pal_dirty = 1;
}

/* a 12 bit colour (and its alpha, untouched) through the fade */
static unsigned short faded(unsigned short c)
{
	return (c & 0xf000) | fade_tab[(c >> 8) & 15] << 8 | fade_tab[(c >> 4) & 15] << 4 |
	       fade_tab[c & 15];
}

__attribute__((noinline)) static void write_palettes(void)
{
	short i;
#pragma clang loop unroll(disable)
	for (i = 0; i < PAL_BANKS * 16; i++)
		__out(0x5e00 + i, faded(palettes[i]));
	pal_dirty = 0;
}

static short n_sprites;		/* sprites in the frame being built */
static short n_ready;		/* sprites in the finished frame */
static short n_shown;		/* sprites enabled in the hardware */

void sprite_begin(void)
{
	n_sprites = 0;
}

void sprite_draw(const struct sprite_frame* f, short x, short y, short pal)
{
	short i;

	for (i = 0; i < f->n; i++)
	{
		const struct sprite_part* p = &f->parts[i];
		short px = x + p->dx;
		short py = y + p->dy;
		short h = p->h;

		/* Off screen (or above the top, which the hardware cannot clip) */
		if (px + (short)p->w <= -SPRITE_X_OFS || px >= SCREEN_W ||
		    py + h <= 0 || py >= WATER_LINE || n_sprites == MAX_SPRITES)
			continue;

		/* Clip the top: start further down in the sprite data */
		unsigned short addr = p->addr;
		if (py < 0)
		{
			addr += (unsigned short)(-py) * 64;
			h += py;
			py = 0;
		}
		/* Nothing below the water line is drawn: it shows the mirror */
		if (py + h > WATER_LINE)
			h = WATER_LINE - py;

		px += SPRITE_X_OFS;
		py += SPRITE_Y_OFS;

		shadow_x[n_sprites] = SPRITE_X(px, 1, pal);
		shadow_y[n_sprites] = SPRITE_Y(py, p->w - 1);	/* the last pixel drawn */
		shadow_h[n_sprites] = py + h - 1;	/* the last row drawn */
		shadow_a[n_sprites] = addr;
		n_sprites++;
	}
}

void sprite_end(void)
{
	n_ready = n_sprites;
}

void sprite_picture(unsigned short addr, short y, short rows, short pal)
{
	short i;

	for (i = 0; i < 5 && n_sprites < MAX_SPRITES; i++)
	{
		short x = i * 64 + SPRITE_X_OFS;
		short py = y + SPRITE_Y_OFS;
		/* 320 pixel stride (bit 15 clear), 64 wide */
		shadow_x[n_sprites] = (x & 0x3ff) | (1 << 10) | ((pal & 15) << 11);
		shadow_y[n_sprites] = (py & 0x3ff) | (63 << 10);
		shadow_h[n_sprites] = (py + rows - 1) & 0x3ff;
		shadow_a[n_sprites] = addr + i * 16;
		n_sprites++;
	}
}

/*
 * Parallax. Two tile layers: the far mountains move at half the speed of
 * the near ones. Positions are in 1/16 pixel; the hardware wraps the X
 * position within the 256 tile (4096 pixel) wide maps.
 */

static unsigned long far_x;
static unsigned long near_x;
static short near_px, far_px;	/* positions for the next frame */

/*
 * Vertical positions of the tile maps. The art meets a water line at raster
 * line 150 when the maps are at Y 10 (near) and 0 (far); gen-assets.py adds
 * MAP_PAD_ROWS empty rows above the maps so they can be moved down to the
 * water line.
 */
#define MAP_PAD_ROWS	2
#define MAP_SHIFT	(WATER_LINE + RASTER_Y_OFS - 150)
#define NEAR_Y		(10 + MAP_PAD_ROWS * 16 - MAP_SHIFT)
#define FAR_Y		(0 + MAP_PAD_ROWS * 16 - MAP_SHIFT)

static void bg_layer(short base, short x, short y, short* tilemap)
{
	/* enable, tile palette, 16x16 tiles */
	__out(base + 0, 0x1 | (PAL_TILES << 4));
	__out(base + 1, x);
	__out(base + 2, y);
	__out(base + 3, (unsigned short)tilemap >> 1);
	__out(base + 4, 0xc000);	/* tile set address */
}

void parallax_update(short speed)
{
	/* speed: near layer speed in 1/16 pixel per frame. The camera travels
	 * west, so the X positions decrease. */
	near_x -= speed;
	far_x -= speed >> 1;

	near_px = (short)(near_x >> 4) & 0xfff;
	far_px = (short)(far_x >> 4) & 0xfff;
}

/*
 * Copper sky: 16 bands of colour, set by the first 16 "set background colour
 * and wait" instructions of the copper list (found by video_init).
 */

#define SKY_BANDS	16
#define COPPER_BG_WAIT	0x6000

static const unsigned short sky_tint[] = {
	0x100,	/* stage 1: blood red */
	0x101,	/* stage 2: violet */
	0x010,	/* stage 3: poison green */
	0x001,	/* stage 4: midnight blue */
	0x110,	/* stage 5: amber */
};

static unsigned short sky_colour[SKY_BANDS];
static short sky_entry[SKY_BANDS];	/* copper list index of each band */

/* the water's colours: the copper list's "set background colour" (0xc)
 * instructions, as they are in copper.asm */
#define COPPER_LIST_WORDS	73
#define WATER_COLOURS		12
static short water_entry[WATER_COLOURS];
static unsigned short water_colour[WATER_COLOURS];
static short n_water;
static short flash_frames;

void sky_set_stage(short stage)
{
	short i;
	unsigned short tint = sky_tint[stage % (short)(sizeof(sky_tint) / sizeof(sky_tint[0]))];

	for (i = 0; i < SKY_BANDS; i++)
		sky_colour[i] = tint * i;	/* 0 .. 15 in each tinted channel */
}

void sky_flash(short frames)
{
	flash_frames = frames;
}

void sky_update(void)
{
	short i;

	for (i = 0; i < SKY_BANDS; i++)
	{
		unsigned short c = sky_colour[i];
		if (flash_frames)
			c = (flash_frames & 2) ? 0xfff : 0xccd;
		bloodlust_copper_list[sky_entry[i]] = COPPER_BG_WAIT | (faded(c) & 0xfff);
	}
	for (i = 0; i < n_water; i++)
		bloodlust_copper_list[water_entry[i]] = 0xc000 | (faded(water_colour[i]) & 0xfff);
	if (flash_frames)
		flash_frames--;
}

void video_vblank(void)
{
	short i;

	if (pal_dirty)
		write_palettes();

	for (i = 0; i < n_ready; i++)
	{
		load_sprite_x(i, shadow_x[i]);
		load_sprite_y(i, shadow_y[i]);
		load_sprite_h(i, shadow_h[i]);
		load_sprite_a(i, shadow_a[i]);
	}
	/* Disable the sprites shown last frame but not in this one */
	for (; i < n_shown; i++)
		load_sprite_x(i, 0);
	n_shown = n_ready;

	if (intro)
	{
		/* the copper stops at the end of the frame it was turned off in,
		 * having set the water's colour and see-through alpha: undo them */
		__out(0x5d22, 0);		/* black behind */
		__out(0x5d24, 0x800f);		/* opaque */
		for (i = 0; i < 2; i++)
		{
			short base = 0x5d00 + i * 5;
			__out(base, intro_layers ? intro_bg[i][0] : 0);
			__out(base + 1, intro_bg[i][1]);
			__out(base + 2, intro_bg[i][2]);
			__out(base + 3, intro_bg[i][3]);
			__out(base + 4, intro_sheet[i]);
		}
		return;
	}
	bg_layer(0x5d00, near_px, NEAR_Y, &bg2_tilemap);
	bg_layer(0x5d05, far_px, FAR_Y, &bg1_tilemap);

	/* animate the water and upload the copper list */
	update_bl_copper_list();
}

void video_intro(short on)
{
	intro = on;
	/* the copper (sky, water) and the mirror below the water line */
	__out(0x5d20, on ? 0 : 1);
	__out(0x5d21, on ? 0 : 0x8000 | (WATER_LINE + RASTER_Y_OFS));
	if (on)
	{
		__out(0x5d00, 0);	/* no tile layers */
		__out(0x5d05, 0);
	}
}

void video_intro_layers(short on, unsigned short map_a, unsigned short sheet_a,
			unsigned short map_b, unsigned short sheet_b, short pad, short y)
{
	short i;

	intro_layers = on;
	if (!on)
		return;
	intro_bg[0][3] = map_a;
	intro_bg[1][3] = map_b;
	intro_sheet[0] = sheet_a;
	intro_sheet[1] = sheet_b;
	for (i = 0; i < 2; i++)
	{
		intro_bg[i][0] = BG_CONTROL(i ? PAL_PICTURE_B : PAL_PICTURE);
		intro_bg[i][1] = (unsigned short)(-BG_X_OFS) & (BG_ROW_PX - 1);
		intro_bg[i][2] = pad * 16 - (y + BG_Y_OFS);
	}
}

static short flash_palette[16];

void video_init(void)
{
	short i;

	/* 320x240 mode, black: the intro (game.c) fades in from it, and
	 * video_intro(0) turns on the copper, mirror and tile layers */
	__out(0x5f02, 1);
	video_intro(1);
	__out(0x5d22, 0);
	__out(0x5d24, 0x800f);

	for (i = 0; i < 16; i++)
		flash_palette[i] = i ? (short)0xffff : 0;

	video_palette(PAL_SPRITES, &bloodlust_sprites_palette);
	video_palette(PAL_TILES, &bloodlust_tiles_palette);
	video_palette(PAL_FLASH, flash_palette);
	video_fade(15);

	for (i = 0; i < MAX_SPRITES; i++)
		load_sprite_x(i, 0);

	/* Find the sky colour instructions in the copper list */
	{
		short n = 0;
		for (i = 0; i < 64 && n < SKY_BANDS; i++)
			if ((bloodlust_copper_list[i] & 0xf000) == COPPER_BG_WAIT)
				sky_entry[n++] = i;
		for (i = 0; i < COPPER_LIST_WORDS && n_water < WATER_COLOURS; i++)
			if ((bloodlust_copper_list[i] & 0xf000) == 0xc000)
			{
				water_entry[n_water] = i;
				water_colour[n_water++] = bloodlust_copper_list[i] & 0xfff;
			}
	}

	sky_set_stage(0);
	sky_update();
	load_bl_copper_list();
	parallax_update(0);
	video_vblank();
}
