/*
 * video.c: sprites, the scrolling map, the text layer and the story screens
 * for Captor.
 *
 * Video memory (word addresses): the sprite sheet at 0x8000 and the tile set
 * at 0xc000, copied there by the boot loader. The story screens load their
 * pictures over them by DMA from the asset bundle in flash, and the sprite
 * sheet and tile set are loaded back afterwards.
 *
 * The hardware's limits (gfx.v, background_controller2.v,
 * sprite_controller.v) shape what goes where. Each line, in either mode,
 * has about 800 cycles: the background fetches 44 tiles of layer 0 and
 * then layer 1's, about 12 cycles a 16x16 tile (8 pixels for an 8x8 one)
 * and 5 for an empty one (255); the sprites take about 2 cycles a sprite
 * and 2 a pixel. Whatever doesn't fit in a line is not drawn.
 *
 * The game screen (640x480) shows all 40 columns of the map, so the map
 * alone fills the background's line: it is layer 0, 16x16 tiles in a 64
 * tile wide window of 32 rows, streamed from flash into one of two buffers
 * while the other is displayed. A text layer as well (88 8x8 tiles a
 * line, even when empty) would leave the map no time for the right of the
 * screen, so there the text is sprites, one a character, from the font in
 * the tile set, put before the game's own each frame so that they are
 * always drawn.
 *
 * The story screens (320x240) have no map: background layer 0 is the text
 * layer, 8x8 characters from the font rows of the tile set, in a 128x60
 * tile map, and layer 1 under it is the picture, its tiles in the sprite
 * sheet's place (no sprites show) and its map in map_buf1. As sprites the
 * picture was in front of the text. The panorama (640x480) is a
 * picture each side: Ace1 sprites, 640 cycles a line, and Ace2 background
 * layer 0, as two pictures of sprites would be twice what a line has.
 *
 * Sprites and layers read only video memory, from word 0x4000 (byte
 * 0x8000) on: the tile maps are in .hidata (assets.asm), and so are the
 * sprites' shadow registers, to save the memory below.
 */

#include <game_io.h>
#include "video.h"
#include "bundle.h"
#include "frames.h"

/* sprite.asm / palette.asm / top.asm */
extern void load_sprite_x(short sprite, short x);
extern void load_sprite_y(short sprite, short y);
extern void load_sprite_h(short sprite, short h);
extern void load_sprite_a(short sprite, short a);

/* assets.asm */
extern short sprites_palette[], silver_palette[], tiles_palette[], text_palette[];
extern short title_palette[], magnus_palette[], ace1_palette[], ace2_palette[];
extern unsigned char map_buf1[], map_buf2[], text_map[];

/* Set by the interrupt handlers in top.asm */
volatile short vsync;
volatile short flash_complete;

#define SPRITE_SHEET	0x8000
#define TILE_SET	0xc000
#define TEXT_STRIDE	128		/* text map row length in tiles */
#define TEXT_ROWS	60
#define MAP_WIN_ROWS	32		/* rows in a map buffer */

/*
 * Screen modes. Sprite coordinates and background rows and columns count
 * from the start of the raster, a little before the top left corner of the
 * screen.
 */
struct mode {
	short sprite_x, sprite_y;	/* screen (0, 0) in sprite coordinates */
	short bg_left, bg_top;		/* screen (0, 0) in background raster coordinates */
	short cols, rows;		/* text layer size */
	short width;
};

static const struct mode modes[2] = {
	{ 48, 38, 48, 33, 80, 60, SCREEN_W },	/* 640x480 */
	{ 24, 16, 24, 16, 40, 30, STORY_W },	/* 320x240 */
};
static const struct mode* mode = &modes[0];

/*
 * Palettes. The banks are kept here, and video_vblank() writes them to the
 * hardware through the fade: each channel moved towards black or white.
 */

#define PAL_BANKS	(PAL_SILVER + 1)

static short palettes[PAL_BANKS * 16] __attribute__((section(".hidata")));
static unsigned char fade_tab[16];	/* a channel's value through the fade */
static short pal_dirty;

__attribute__((noinline)) static void set_palette(const short* p, short bank)
{
	short i;
#pragma clang loop unroll(disable)
	for (i = 0; i < 16; i++)
		palettes[bank * 16 + i] = p[i];
	pal_dirty = 1;
}

void video_fade(short level, short white)
{
	short v;
#pragma clang loop unroll(disable)
	for (v = 0; v < 16; v++)
		fade_tab[v] = white ? v + ((15 - v) * level + 7) / 15 : (v * (15 - level) + 7) / 15;
	pal_dirty = 1;
}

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
	__out(0x5d22, faded(0x000));	/* the background, black */
	pal_dirty = 0;
}

/*
 * Flash DMA
 */

#define SPI_FLASH_ADDR_LO	0x4000
#define SPI_FLASH_ADDR_HI	0x4001
#define SPI_FLASH_CMD		0x4002
#define SPI_FLASH_DMA_ADDR	0x4005
#define SPI_FLASH_DMA_COUNT	0x4006

static short dma_active;

static void flash_wait(void)
{
	while (dma_active && !flash_complete)
		__sleep();
	dma_active = 0;
}

/* Copy words from flash (word address) to memory (word address) */
static void flash_dma(unsigned long from, unsigned short to, unsigned short words)
{
	flash_wait();
	flash_complete = 0;
	dma_active = 1;
	__out(SPI_FLASH_ADDR_LO, (unsigned short)from);
	__out(SPI_FLASH_ADDR_HI, (unsigned short)(from >> 16));
	__out(SPI_FLASH_DMA_ADDR, to);
	__out(SPI_FLASH_DMA_COUNT, words - 1);
	__out(SPI_FLASH_CMD, 1);
}

/* For sound.c: copy words from flash and wait until they are there */
void flash_load(unsigned long from, unsigned short to, unsigned short words)
{
	flash_dma(from, to, words);
	flash_wait();
}

#define WORD_ADDR(p)	((unsigned short)(p) >> 1)

/*
 * Sprites: each frame is built in a shadow copy of the sprite registers and
 * copied to the hardware at the start of the next vertical blank.
 */

#define MAX_SPRITES	256	/* the hardware's: the text takes up to about 100 */

static unsigned short shadow_x[MAX_SPRITES] __attribute__((section(".hidata")));
static unsigned short shadow_y[MAX_SPRITES] __attribute__((section(".hidata")));
static unsigned short shadow_h[MAX_SPRITES] __attribute__((section(".hidata")));
static unsigned short shadow_a[MAX_SPRITES] __attribute__((section(".hidata")));

static short n_sprites;		/* sprites in the frame being built */
static short n_ready;		/* sprites in the finished frame */
static short n_shown;		/* sprites enabled in the hardware */

/* The hardware draws (width + 1) pixels, rows y to h inclusive */
static void sprite_raw(unsigned short addr, short x, short y, short w, short h,
		       short pal, short stride256)
{
	if (n_sprites == MAX_SPRITES)
		return;
	x += mode->sprite_x;
	y += mode->sprite_y;
	shadow_x[n_sprites] = (x & 0x3ff) | (1 << 10) | ((pal & 15) << 11) | (stride256 << 15);
	shadow_y[n_sprites] = (y & 0x3ff) | (((w - 1) & 0x3f) << 10);
	shadow_h[n_sprites] = (y + h - 1) & 0x3ff;
	shadow_a[n_sprites] = addr;
	n_sprites++;
}

static void text_sprites(void);

void sprite_begin(void)
{
	n_sprites = 0;
	text_sprites();
}

void sprite_draw_w(const struct sprite_frame* f, short x, short y, short pal, short max_w)
{
	short i;
	short sh = mode == &modes[0] ? SCREEN_H : STORY_H;

	for (i = 0; i < f->n; i++)
	{
		const struct sprite_part* p = &f->parts[i];
		short px = x + p->dx;
		short py = y + p->dy;
		short w = p->w;
		short h = p->h;
		unsigned short addr = p->addr;

		if (p->dx + w > max_w)
			w = max_w - p->dx;
		if (w <= 0 || px + w <= -mode->sprite_x || px >= mode->width ||
		    py + h <= 0 || py >= sh)
			continue;
		/* Clip the top: the hardware cannot start above raster line 0 */
		if (py < -mode->sprite_y)
		{
			short skip = -mode->sprite_y - py;
			addr += skip * 64;
			h -= skip;
			py += skip;
		}
		if (py + h > sh)
			h = sh - py;
		sprite_raw(addr, px, py, w, h, pal, 1);
	}
}

void sprite_draw(const struct sprite_frame* f, short x, short y, short pal)
{
	sprite_draw_w(f, x, y, pal, 1024);
}

void sprite_end(void)
{
	n_ready = n_sprites;
}

/*
 * Text layer
 */

static const unsigned char* const font = FONT_MAP;

static short text_as_sprites;			/* the game screen's */
static unsigned char text_row_used[TEXT_ROWS];	/* a row may have characters */

void text_clear(void)
{
	unsigned short* p = (unsigned short*)text_map;
	short i;
	for (i = 0; i < TEXT_STRIDE * TEXT_ROWS / 2; i++)
		p[i] = 0xffff;
	for (i = 0; i < TEXT_ROWS; i++)
		text_row_used[i] = 0;
}

void text_clear_row(short row)
{
	unsigned short* p = (unsigned short*)&text_map[row * TEXT_STRIDE];
	short i;
	for (i = 0; i < TEXT_STRIDE / 2; i++)
		p[i] = 0xffff;
	text_row_used[row] = 0;
}

void text_print(short col, short row, const char* s)
{
	unsigned char* p = &text_map[row * TEXT_STRIDE + col];
	text_row_used[row] = 1;
	while (*s && col < mode->cols)
	{
		unsigned char c = *s++;
		if (c >= 'a' && c <= 'z')
			c -= 32;
		*p++ = (c >= 32 && c < 128) ? font[c - 32] : 255;
		col++;
	}
}

/* The game screen's text, as sprites: each character an 8x8 sprite from
 * the font (8x8 glyphs, 32 a row of the tile set, 64 words a row of pixels) */
static void text_sprites(void)
{
	short row, col;

	if (!text_as_sprites)
		return;
	for (row = 0; row < TEXT_ROWS; row++)
	{
		const unsigned char* p = &text_map[row * TEXT_STRIDE];

		if (!text_row_used[row])
			continue;
		for (col = 0; col < mode->cols; col++)
		{
			unsigned char t = p[col];

			if (t != 255)
				sprite_raw(FONT_TILESET + (t >> 5) * 8 * 64 + (t & 31) * 2,
					   col * 8, row * 8, 8, 8, PAL_TEXT, 1);
		}
	}
}

void text_center(short row, const char* s)
{
	short n = 0;
	while (s[n])
		n++;
	text_print((mode->cols - n) / 2, row, s);
}

void text_number(short col, short row, unsigned long v, short digits)
{
	char buf[12];
	short i;
	buf[digits] = 0;
	for (i = digits - 1; i >= 0; i--)
	{
		buf[i] = '0' + (char)(v % 10);
		v /= 10;
	}
	text_print(col, row, buf);
}

/*
 * Background layers. The layer registers start at 0x5d00 (layer 0) and
 * 0x5d05 (layer 1): control, X, Y, tile map address, tile set address.
 *
 * A layer's Y position cannot be negative, so to show a tile map from the
 * top of the screen (bg_top raster rows down), the tile map address is moved
 * back by whole rows instead.
 */

#define BG_ENABLE	1
#define BG_PAL(p)	((p) << 4)
#define BG_STRIDE(s)	((s) << 8)	/* 0: 256 tiles, 1: 128, 2: 64, 3: 32 */
#define BG_TILES_8x8	0x8000

static unsigned short layer_reg[2][5];	/* shadow of the layer registers */

static void bg_layer(short layer, unsigned short ctrl, short x, short y, short tile_px,
		     short row_bytes, unsigned char* map, unsigned short tileset)
{
	short top = mode->bg_top;
	short k = (top + tile_px - 1) / tile_px;	/* rows to move back */
	unsigned short* r = layer_reg[layer];

	r[0] = ctrl;
	r[1] = (x + 16 - mode->bg_left) & 0x3ff;
	r[2] = y + k * tile_px - top;
	r[3] = WORD_ADDR(map - k * row_bytes);
	r[4] = tileset;
}

static void text_layer(short on)
{
	bg_layer(0, on ? (BG_ENABLE | BG_PAL(PAL_TEXT) | BG_STRIDE(1) | BG_TILES_8x8) : 0,
		 0, 0, 8, TEXT_STRIDE, text_map, FONT_TILESET);
}

/*
 * The map. The window of MAP_WIN_ROWS rows starting at map row win_row is
 * displayed from buffer 'front', scrolled down by sub_y pixels; the other
 * buffer is being loaded with the window one row further up.
 */

unsigned short cam_x;
long cam_y;

static short map_on;
static short win_row;
static short sub_y;
static short frac;
static short front;

static unsigned char* map_buffer(short i)
{
	return i ? map_buf2 : map_buf1;
}

static void map_load(short row, short buf)
{
	flash_dma(FLASH_MAP + (unsigned long)row * (MAP_W / 2), WORD_ADDR(map_buffer(buf)),
		  MAP_W / 2 * MAP_WIN_ROWS);
}

/* The map is layer 0, on the game screen only */
static void map_update_regs(void)
{
	cam_y = (long)win_row * 16 + sub_y;
	if (map_on)
		bg_layer(0, BG_ENABLE | BG_PAL(PAL_TILES) | BG_STRIDE(2),
			 cam_x, sub_y, 16, MAP_W, map_buffer(front), TILE_SET);
}

/*
 * The back buffer can't be refilled until the hardware has stopped showing
 * it, which is only after the registers naming the new front buffer go out
 * at the next vblank: the load waits in pending_row until then.
 */
static short pending_row = -1;

/* The window shown after win_row: one row up, or the bottom of the map */
static short next_row(short row)
{
	return row > 0 ? row - 1 : MAP_H - MAP_WIN_ROWS;
}

void map_start(short row)
{
	win_row = row;
	sub_y = 0;
	frac = 0;
	front = 0;
	map_load(row, 0);
	flash_wait();
	pending_row = next_row(row);	/* buffer 1, after the next vblank */
	map_on = 1;
	map_update_regs();
}

void map_set_x(unsigned short x)
{
	cam_x = x;
	map_update_regs();
}

/* Move the camera one pixel up the map */
static void map_step(void)
{
	if (sub_y > 0)
	{
		sub_y--;
		return;
	}
	/* the next window is in the back buffer (at the top of the map, the
	 * bottom, to start again) */
	if (pending_row >= 0)
	{
		/* not started yet (two steps in one frame): load it now */
		map_load(pending_row, front ^ 1);
		pending_row = -1;
	}
	flash_wait();
	front ^= 1;
	win_row = next_row(win_row);
	sub_y = 15;
	pending_row = next_row(win_row);
}

void map_scroll(short speed)
{
	frac += speed;
	while (frac >= 16)
	{
		frac -= 16;
		map_step();
	}
	map_update_regs();
}

/*
 * Frame flip
 */

void video_vblank(void)
{
	short i, l;

	/* the palettes and layers first, while still in the blank */
	if (pal_dirty)
		write_palettes();
	for (l = 0; l < 2; l++)
		for (i = 0; i < 5; i++)
			__out(0x5d00 + l * 5 + i, layer_reg[l][i]);

	/* the old front buffer is out of use now */
	if (pending_row >= 0 && map_on)
	{
		map_load(pending_row, front ^ 1);
		pending_row = -1;
	}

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
}

/*
 * Screens
 */

static void sprites_off(void)
{
	short i;
	for (i = 0; i < 256; i++)
		load_sprite_x(i, 0);
	n_shown = n_ready = n_sprites = 0;
}

/* Sprite sheet and tile set: loaded back after a picture replaced them */
static short sheet_lost, tiles_lost;

static void set_mode(short m)
{
	mode = &modes[m];
	__out(0x5f02, m);
}

/* Both layers off, until a screen turns on its own */
static void layers_off(void)
{
	short l, i;
	for (l = 0; l < 2; l++)
		for (i = 0; i < 5; i++)
			layer_reg[l][i] = 0;
}

void screen_game(void)
{
	flash_wait();
	sprites_off();
	if (sheet_lost)
		flash_dma(FLASH_SPRITES, SPRITE_SHEET, 16384);
	if (tiles_lost)
		flash_dma(FLASH_TILES, TILE_SET, 16384);
	flash_wait();
	sheet_lost = tiles_lost = 0;
	set_mode(0);
	layers_off();
	text_clear();
	text_as_sprites = 1;
	map_on = 1;
	map_update_regs();
}

/* Show a 320 pixel wide picture, loaded at 'addr', as five 64 pixel strips
 * with a 320 pixel stride */
static void picture_strips(unsigned short addr, short x, short y, short rows, short pal)
{
	short i;
	for (i = 0; i < 5; i++)
		sprite_raw(addr + i * 16, x + i * 64, y, 64, rows, pal, 0);
}

void screen_picture(short pic)
{
	static const unsigned long tiles[] = { FLASH_TITLE_TILES, FLASH_MAGNUS_TILES };
	static const unsigned short tile_words[] = { TITLE_TILES_WORDS, MAGNUS_TILES_WORDS };
	static const unsigned long maps[] = { FLASH_TITLE_MAP, FLASH_MAGNUS_MAP };
	static const short cols[] = { TITLE_MAP_COL, MAGNUS_MAP_COL };
	static const short rows[] = { TITLE_MAP_ROW, MAGNUS_MAP_ROW };
	static const short* const pal[] = { title_palette, magnus_palette };

	flash_wait();
	sprites_off();
	set_mode(1);
	map_on = 0;
	text_as_sprites = 0;
	layers_off();
	text_clear();
	text_layer(1);
	set_palette(pal[pic], PAL_IMAGE_A);
	flash_dma(tiles[pic], SPRITE_SHEET, tile_words[pic]);
	flash_dma(maps[pic], WORD_ADDR(map_buf1), PIC_MAP_WORDS);
	flash_wait();
	sheet_lost = 1;

	/* the picture's top left at the screen's */
	bg_layer(1, BG_ENABLE | BG_PAL(PAL_IMAGE_A) | BG_STRIDE(2), cols[pic] * 16, rows[pic] * 16,
		 16, MAP_W, map_buf1, SPRITE_SHEET);
	sprite_begin();
	sprite_end();
}

void screen_panorama(void)
{
	flash_wait();
	sprites_off();
	set_mode(0);
	map_on = 0;
	text_as_sprites = 0;	/* the font is in the tile set, which is replaced */
	layers_off();
	set_palette(ace1_palette, PAL_IMAGE_A);
	set_palette(ace2_palette, PAL_IMAGE_B);
	flash_dma(FLASH_ACE1, SPRITE_SHEET, ACE1_ROWS * 80);
	flash_dma(FLASH_ACE2_TILES, TILE_SET, ACE2_TILES_WORDS);
	flash_dma(FLASH_ACE2_MAP, WORD_ADDR(map_buf1), PIC_MAP_WORDS);
	flash_wait();
	sheet_lost = tiles_lost = 1;

	/* Ace2's top left at screen 320, (SCREEN_H - ACE2_ROWS) / 2 */
	bg_layer(0, BG_ENABLE | BG_PAL(PAL_IMAGE_B) | BG_STRIDE(2),
		 ACE2_MAP_COL * 16 - 320, ACE2_MAP_ROW * 16 - (SCREEN_H - ACE2_ROWS) / 2,
		 16, MAP_W, map_buf1, TILE_SET);

	sprite_begin();
	picture_strips(SPRITE_SHEET, 0, (SCREEN_H - ACE1_ROWS) / 2, ACE1_ROWS, PAL_IMAGE_A);
	sprite_end();
}

void video_init(void)
{
	static const short flash_palette[16] = {
		0, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1 };

	__out(0x5d20, 0);		/* no copper */
	__out(0x5d21, 0);		/* no mirror */
	__out(0x5d22, 0);		/* black background */

	set_palette(sprites_palette, PAL_SPRITES);
	set_palette(silver_palette, PAL_SILVER);
	set_palette(tiles_palette, PAL_TILES);
	set_palette(text_palette, PAL_TEXT);
	set_palette(flash_palette, PAL_FLASH);
	video_fade(0, 0);
	write_palettes();

	/* vsync and flash DMA interrupts */
	__out(0x7000, 0x2 | 0x8);
	global_interrupt_enable();

	sprites_off();
	text_clear();
	set_mode(0);
}
