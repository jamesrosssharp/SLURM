/*
 * intro.c: BloodLust's intro (intro.h).
 *
 * The pictures (INTRO_PICTURE, assets/pictures.h: VGA-002, the logo with
 * the fire below it, VGA-003) are 320 x 200, up to 30 colours, as two
 * background layers of 16 x 16 tiles with 15 colours each (gen-assets.py):
 * each picture's tiles and maps are copied from flash over the sprite
 * sheet and the tile set (and sprites2 after it, the upper bank from word
 * 0x8000) while the screen is black. The fire is
 * worked out in a grid of heat (0 - 63) of 160 x 32 cells, each 2 x 2
 * pixels, and drawn by fire_blit() (intro.asm) over the tile set (word
 * 0xc000: a picture with the fire has no layer B), 320 x 64 pixels at the
 * bottom of the screen, as sprites over the picture. Neither the sprite
 * sheet nor the tile set is used meanwhile; the intro copies them back from
 * flash before the title. The copies go by music_load(), between the
 * music's own reads of its samples.
 */

#include <game_io.h>
#include "intro.h"
#include "music.h"
#include "video.h"
#include "pictures.h"

#define SHEET_WORD	0x8000		/* the sprite sheet */
#define TILES_WORD	0xc000		/* the tile set: the fire */
#define PICTURE_Y	20		/* the pictures' top, but the fire's */

#define FIRE_W		160		/* cells, each 2 x 2 pixels */
#define FIRE_H		32
#define FIRE_STRIDE	(FIRE_W + 2)	/* a cold cell each side */
#define FIRE_Y		(240 - FIRE_H * 2)
#define FADE_FRAMES	32

/* intro.asm: draw the heat as pixels, through a table of heat to a byte of
 * two pixels, into the upper bank at TILES_WORD */
extern void fire_blit(const unsigned char* heat, const unsigned char* table);

static unsigned char heat[(FIRE_H + 2) * FIRE_STRIDE];	/* 2 rows of embers below */
static unsigned char heat_byte[64];
static unsigned char cooling[256];	/* random 0 - 3 */
static unsigned short rnd_state = 0x9e37;

/* black (see through), then dark red to yellow and white */
static const short FIRE_PALETTE[16] = {
	0x0000, 0xf300, 0xf500, 0xf800, 0xfb00, 0xfe10, 0xff30, 0xff50,
	0xff70, 0xff90, 0xffb0, 0xffd1, 0xfff3, 0xfff6, 0xfffa, 0xffff };

/* each picture: copied in (black), faded in, held, faded out */
enum { LOAD, FADE_IN, HOLD, FADE_OUT };

#define FADE_IN_FRAMES	32		/* 0.5 s */
#define HOLD_FRAMES	1200		/* 20 s */
#define FADE_OUT_FRAMES	120		/* 2 s */

static short picture = -1;		/* INTRO_PICTURES: the title's graphics */
static short step, step_t;
static short fire;			/* the fire is burning */

static unsigned short rnd(void)
{
	rnd_state ^= rnd_state << 7;
	rnd_state ^= rnd_state >> 9;
	rnd_state ^= rnd_state << 8;
	return rnd_state;
}

static void fire_init(void)
{
	short i;

#pragma clang loop unroll(disable)
	for (i = 0; i < 64; i++)
	{
		unsigned char c = i >> 2;
		heat_byte[i] = c | c << 4;
	}
#pragma clang loop unroll(disable)
	for (i = 0; i < 256; i++)
		cooling[i] = rnd() & 3;
#pragma clang loop unroll(disable)
	for (i = 0; i < (FIRE_H + 2) * FIRE_STRIDE; i++)
		heat[i] = 0;
}

/* each cell: the average of three below and one two below, cooled */
static void fire_step(void)
{
	short x, y;
	unsigned char k = rnd();
	unsigned char* p;

	/* embers: hot or not, at random */
	p = &heat[FIRE_H * FIRE_STRIDE + 1];
#pragma clang loop unroll(disable)
	for (x = 0; x < FIRE_W; x++)
	{
		unsigned char e = (rnd() & 15) < 10 ? 63 : 0;
		p[x] = e;
		p[x + FIRE_STRIDE] = e;
	}

#pragma clang loop unroll(disable)
	for (y = 0; y < FIRE_H; y++)
	{
		unsigned char* r = &heat[y * FIRE_STRIDE + 1];
		const unsigned char* a = r + FIRE_STRIDE;
		const unsigned char* b = a + FIRE_STRIDE;

#pragma clang loop unroll(disable)
		for (x = 0; x < FIRE_W; x++)
		{
			short v = ((a[x - 1] + a[x] + a[x + 1] + b[x]) >> 2) - cooling[k++];
			r[x] = v > 0 ? v : 0;
		}
		k += 37;
	}
}

static void show(void)
{
	/* the picture is the background layers; sprites are in front of them */
	sprite_begin();
	if (picture < INTRO_PICTURES && step != LOAD && fire)
		sprite_picture(TILES_WORD, FIRE_Y, FIRE_H * 2, PAL_FIRE);
	sprite_end();
}

/* load the next picture, or the title's graphics after the last */
static void load_next(void)
{
	picture++;
	step = LOAD;
	step_t = 0;
	fire = 0;
	video_intro_layers(0, 0, 0, 0, 0, 0, 0);	/* while their tiles are copied over */
	if (picture < INTRO_PICTURES)
	{
		const struct intro_picture* p = &INTRO_PICTURE[picture];
		unsigned long from = p->flash;

		/* each waits for the one before */
		music_load(from, INTRO_SHEET_A, p->words_a);
		from += p->words_a;
		if (p->words_b)
			music_load(from, INTRO_SHEET_B, p->words_b);
		from += p->words_b;
		music_load(from, INTRO_MAPS, 2 * INTRO_MAP_WORDS);
	}
	else
	{
		music_load(FLASH_SPRITES, SHEET_WORD, SPRITES_WORDS);
		music_load(FLASH_TILES, TILES_WORD, TILES_SPRITES2_WORDS);	/* waits for the first */
	}
}

short intro_frame(short skip)
{
	if (picture < 0)
	{
		video_intro(1);
		video_fade(15);
		video_palette(PAL_FIRE, FIRE_PALETTE);
		fire_init();
		load_next();
	}
	if (picture > INTRO_PICTURES)
		return 1;
	step_t++;

	if (fire)
	{
		fire_step();
		fire_blit(&heat[1], heat_byte);
	}

	switch (step)
	{
	case LOAD:
		if (!music_loading())
		{
			if (picture == INTRO_PICTURES)
			{
				video_intro(0);
				picture++;
				return 1;
			}
			video_palette(PAL_PICTURE, INTRO_PICTURE[picture].palette_a);
			video_palette(PAL_PICTURE_B, INTRO_PICTURE[picture].palette_b);
			fire = INTRO_PICTURE[picture].fire;
			video_intro_layers(1, INTRO_MAPS, INTRO_SHEET_A, INTRO_MAPS + INTRO_MAP_WORDS,
					   INTRO_SHEET_B, INTRO_MAP_PAD, fire ? 0 : PICTURE_Y);
			step = FADE_IN;
			step_t = 0;
		}
		break;
	case FADE_IN:
		video_fade(15 - step_t * 15 / FADE_IN_FRAMES);
		if (step_t >= FADE_IN_FRAMES)
		{
			step = HOLD;
			step_t = 0;
		}
		break;
	case HOLD:
		if (skip || step_t >= HOLD_FRAMES)
		{
			step = FADE_OUT;
			step_t = 0;
		}
		break;
	case FADE_OUT:
		video_fade(step_t * 15 / FADE_OUT_FRAMES);
		if (step_t >= FADE_OUT_FRAMES || skip)
		{
			video_fade(15);
			load_next();
		}
		break;
	}

	show();
	return 0;
}
