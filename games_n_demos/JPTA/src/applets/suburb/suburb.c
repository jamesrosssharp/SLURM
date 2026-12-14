/*
 * Middle Australia's (level 2's) intro screen (an applet, applet.h):
 * "LEVEL 2: MIDDLE AUSTRALIA", over a suburban street at sundown
 * (assets/suburb.png, paint-suburb.py). It fades in, and after a while, or
 * when A or B is pressed, fades out to the level. As the Kakadu level's
 * (ranger.c), the same way.
 *
 * The picture is the two background layers, each with its own tiles and
 * 16 colours (gen-assets.py, suburb.h; screen.c shows it). Its tiles go
 * where the level's are, so the level copies its own back when it starts.
 *
 * The level's music starts here, the surface's (SONG_MIDDLE: level2.h's
 * SONG_SURFACE, but this is built with level 1's header), and plays on
 * into it.
 */

#include <game_io.h>
#include "applet.h"
#include "jpta.h"
#include "suburb.h"
#include "music.h"

#define FADE		32	/* frames to fade in, and out */
#define SHOW		(8 * 60)	/* frames to show it, unless A or B */

short applet_main(short player)
{
	unsigned short prev_keys = __in(0x1001);	/* a key held from before doesn't count */
	short t;

	(void)player;
	music_cycle(SONG_MIDDLE, 1, 1);	/* OZZY, faded out and round again, as level2.h's SONG_CYCLE */
	picture_colours(suburb_palette0, suburb_palette1, 0);
	flash_copy(SUBURB_TILES0_FLASH, TILESET0, SUBURB_TILES0_WORDS);
	flash_copy(SUBURB_TILES1_FLASH, TILESET1, SUBURB_TILES1_WORDS);
	sprites_begin();
	picture_on(suburb_map0, suburb_map1);

	for (t = 1; t <= FADE; t++)
	{
		frame_end();
		picture_colours(suburb_palette0, suburb_palette1, FADE_FULL * t / FADE);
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
		picture_colours(suburb_palette0, suburb_palette1, FADE_FULL * t / FADE);
	}

	/* off, before the level copies its tiles back over these */
	picture_off();
	return 0;
}
