/*
 * The Kakadu level's intro screen (an applet, applet.h): "LEVEL 1: RANGER
 * URANIUM MINE", over Kakadu at sunset and the Ranger pit, radioactive
 * wombats about it (assets/ranger.png, paint-ranger.py). It fades in, and
 * after a while, or when A or B is pressed, fades out to the level.
 *
 * The picture is the two background layers, each with its own tiles and
 * 16 colours (gen-assets.py, ranger.h; screen.c shows it). Its tiles go where the level's
 * are, so the level copies its own back when it starts (kakadu.c).
 *
 * The level's music starts here, the surface's (John starts there), and
 * plays on into it.
 */

#include <game_io.h>
#include "applet.h"
#include "jpta.h"
#include "ranger.h"
#include "music.h"

#define FADE		32	/* frames to fade in, and out */
#define SHOW		(8 * 60)	/* frames to show it, unless A or B */

short applet_main(short player)
{
	unsigned short prev_keys = __in(0x1001);	/* a key held from before doesn't count */
	short t;

	(void)player;
	music_start(SONG_SURFACE);
	picture_colours(ranger_palette0, ranger_palette1, 0);
	flash_copy(RANGER_TILES0_FLASH, TILESET0, RANGER_TILES0_WORDS);
	flash_copy(RANGER_TILES1_FLASH, TILESET1, RANGER_TILES1_WORDS);
	sprites_begin();
	picture_on(ranger_map0, ranger_map1);

	for (t = 1; t <= FADE; t++)
	{
		frame_end();
		picture_colours(ranger_palette0, ranger_palette1, FADE_FULL * t / FADE);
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
		picture_colours(ranger_palette0, ranger_palette1, FADE_FULL * t / FADE);
	}

	/* off, before the level copies its tiles back over these */
	picture_off();
	return 0;
}
