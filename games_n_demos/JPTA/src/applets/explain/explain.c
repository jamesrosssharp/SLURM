/*
 * After the game over screen (an applet, applet.h): Pauline's "Please
 * explain?" (assets/PleaseExplain.png), in 30 colours on the two background
 * layers, BloodLust's way: each colour on one layer, see-through on the
 * other (gen-assets.py's PICTURES30, explain.h; screen.c shows it). The
 * death music the level started plays on from the game over screen. It
 * fades in; after a while, or when A or B is pressed, it fades out with
 * the music, and the loader goes back to the title screen.
 */

#include <game_io.h>
#include "applet.h"
#include "jpta.h"
#include "explain.h"
#include "music.h"

#define FADE		32	/* frames to fade in, and out */
#define SHOW		(6 * 60)	/* frames to show it, unless A or B */

short applet_main(short arg)
{
	unsigned short prev_keys = __in(0x1001);	/* a key held from before doesn't count */
	short t;

	(void)arg;
	picture_colours(explain_palette0, explain_palette1, 0);
	flash_copy(EXPLAIN_TILES0_FLASH, TILESET0, EXPLAIN_TILES0_WORDS);
	flash_copy(EXPLAIN_TILES1_FLASH, TILESET1, EXPLAIN_TILES1_WORDS);
	sprites_begin();
	picture_on(explain_map0, explain_map1);

	for (t = 1; t <= FADE; t++)
	{
		frame_end();
		picture_colours(explain_palette0, explain_palette1, FADE_FULL * t / FADE);
	}
	for (t = 0; t < SHOW; t++)
	{
		unsigned short keys = __in(0x1001);

		frame_end();
		if (keys & ~prev_keys & (KEY_A | KEY_B))
			break;
		prev_keys = keys;
	}
	music_fade(FADE);
	for (t = FADE - 1; t >= 0; t--)
	{
		frame_end();
		picture_colours(explain_palette0, explain_palette1, FADE_FULL * t / FADE);
	}
	picture_off();
	return 0;
}
