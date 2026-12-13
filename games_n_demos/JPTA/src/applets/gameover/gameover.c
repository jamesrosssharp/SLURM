/*
 * The game over screen (an applet, applet.h): "GAME OVER", a radioactive
 * wombat getting away, and the score (assets/gameover.png,
 * paint-gameover.py). The level leaves its score in last_score (loader.c)
 * when John is out of hearts, and starts the death music (SONG_DEATH),
 * which plays on here. It fades in; after a while, or when A or B is
 * pressed, it fades out, the music playing on into the explain applet
 * ("Please explain?") the loader runs next.
 *
 * The picture is the two background layers (gen-assets.py, gameover.h;
 * screen.c shows it). The score is five tiles of layer 1's map, so the map
 * is copied here and the digits' tiles put in it.
 */

#include <game_io.h>
#include "applet.h"
#include "jpta.h"
#include "gameover.h"
#include "music.h"

#define FADE		32	/* frames to fade in, and out */
#define SHOW		(6 * 60)	/* frames to show it, unless A or B */

static unsigned char map1[sizeof(gameover_map1)] __attribute__((aligned(2)));

short applet_main(short arg)
{
	unsigned short prev_keys = __in(0x1001);	/* a key held from before doesn't count */
	unsigned short s = last_score;
	short i, t;

	(void)arg;
	picture_colours(gameover_palette0, gameover_palette1, 0);
	flash_copy(GAMEOVER_TILES0_FLASH, TILESET0, GAMEOVER_TILES0_WORDS);
	flash_copy(GAMEOVER_TILES1_FLASH, TILESET1, GAMEOVER_TILES1_WORDS);
	for (i = 0; i < (short)sizeof(map1); i++)
		map1[i] = gameover_map1[i];
	for (i = 4; i >= 0; i--)
	{
		map1[GAMEOVER_SCORE_Y * 32 + GAMEOVER_SCORE_X + i] = GAMEOVER_DIGIT0 + s % 10;
		s /= 10;
	}
	sprites_begin();
	picture_on(gameover_map0, map1);

	for (t = 1; t <= FADE; t++)
	{
		frame_end();
		picture_colours(gameover_palette0, gameover_palette1, FADE_FULL * t / FADE);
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
		picture_colours(gameover_palette0, gameover_palette1, FADE_FULL * t / FADE);
	}
	picture_off();
	return 0;
}
