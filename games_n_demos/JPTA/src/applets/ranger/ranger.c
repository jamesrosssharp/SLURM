/*
 * The Kakadu level's intro screen (an applet, applet.h): "LEVEL 1: RANGER
 * URANIUM MINE", over Kakadu at sunset and the Ranger pit, radioactive
 * wombats about it (assets/ranger.png, paint-ranger.py). It fades in, and
 * after a while, or when A or B is pressed, fades out to the level.
 *
 * The picture is the two background layers, each with its own tiles and
 * 16 colours (gen-assets.py, ranger.h). Its tiles go where the level's
 * are, so the level copies its own back when it starts (kakadu.c).
 *
 * The level's music starts here, and plays on into it.
 */

#include <game_io.h>
#include "applet.h"
#include "jpta.h"
#include "ranger.h"
#include "music.h"

#define BG_LEFT		24	/* screen (0, 0) in background raster coordinates */
#define BG_TOP		16
#define BG_ENABLE	1
#define BG_PAL(p)	((p) << 4)
#define BG_STRIDE(s)	((s) << 8)
#define MAP_STRIDE	3	/* 32 tiles a row */

#define FADE		32	/* frames to fade in, and out */
#define SHOW		(8 * 60)	/* frames to show it, unless A or B */

#define WORD_ADDR(p)	((unsigned short)(p) >> 1)

/* The layers at the top left of their maps, as kakadu.c's set_layer()
 * does it: the map started a row and a word early, X and Y to match */
static void layers_on(void)
{
	static const unsigned char* const map[2] = { ranger_map0, ranger_map1 };
	static const unsigned short tileset[2] = { TILESET0, TILESET1 };
	short l;

	frame_wait();
	for (l = 0; l < 2; l++)
	{
		unsigned short r = 0x5d00 + l * 5;

		__out(r, BG_ENABLE | BG_PAL(l) | BG_STRIDE(MAP_STRIDE));
		__out(r + 1, 32 + 16 - BG_LEFT);
		__out(r + 2, 16 - BG_TOP);
		__out(r + 3, WORD_ADDR(map[l]) - 16 - 1);
		__out(r + 4, tileset[l]);
	}
	sprites_show();
}

static void colours(short level)
{
	__out(0x5d22, 0);	/* behind: black (no tile leaves it showing) */
	load_palette_dim(ranger_palette0, 0, 16, level);
	load_palette_dim(ranger_palette1, 16, 16, level);
}

short applet_main(short player)
{
	unsigned short prev_keys = __in(0x1001);	/* a key held from before doesn't count */
	short t;

	(void)player;
	music_cycle(SONG_KAKADU, SONG_KAKADU_TUNES, 2);
	colours(0);
	flash_copy(RANGER_TILES0_FLASH, TILESET0, RANGER_TILES0_WORDS);
	flash_copy(RANGER_TILES1_FLASH, TILESET1, RANGER_TILES1_WORDS);
	sprites_begin();
	layers_on();

	for (t = 1; t <= FADE; t++)
	{
		frame_end();
		colours(FADE_FULL * t / FADE);
	}
	for (t = 0; t < SHOW; t++)
	{
		unsigned short keys = __in(0x1001);

		frame_end();
		if (keys & ~prev_keys & (KEY_A | KEY_B))
			break;
		prev_keys = keys;
	}
	for (t = FADE - 1; t >= 0; t--)
	{
		frame_end();
		colours(FADE_FULL * t / FADE);
	}

	/* off, before the level copies its tiles back over these */
	frame_wait();
	__out(0x5d00, 0);
	__out(0x5d05, 0);
	return 0;
}
