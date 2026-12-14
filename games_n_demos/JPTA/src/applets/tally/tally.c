/*
 * The tally screen (an applet, applet.h), after the stage is cleared:
 * "STAGE 1 COMPLETE: TALLY", then the wombats and cockatoos John beat and
 * the coins he got (GST revenue), which the level counted in tally[]
 * (loader.c), and the stage's score (last_score). Middle Australia's
 * (applet tally2) is the same, built with TALLY_HEADER "tally2.h": "STAGE 2",
 * and the shoppers and drunks. Each number counts up to
 * its own in turn, with a bang (SFX_EXPLOSION) at each step; A or B shows
 * them all at once. The level's music plays on.
 *
 * The picture is tally.png (paint-tally.py; tally2.png, paint-tally2.py) with the words over it, as the
 * two background layers (gen-assets.py, tally.h; screen.c shows it). The
 * numbers are tiles of layer 1's map, so the map is copied here and the
 * digits' tiles put in it.
 *
 * It fades in; once the numbers are all up, after a while, or when A or B
 * is pressed, it fades out with the music, and the loader goes back to the
 * title screen.
 */

#include <game_io.h>
#include "applet.h"
#include "jpta.h"
#ifdef TALLY_HEADER
#include TALLY_HEADER		/* another level's: the same names */
#else
#include "tally.h"
#endif
#include "music.h"

#define FADE		32	/* frames to fade in, and out */
#define PAUSE		30	/* frames before each number counts */
#define STEPS		15	/* the most steps a number counts up in */
#define STEP_FRAMES	8	/* frames a step */
#define SHOW		(5 * 60)	/* frames to show them all, unless A or B */

#define N_NUMBERS	4

static unsigned char* map1;	/* layer 1's map, as the hardware shows it (picture_map()) */

/* Each number's first tile (column, row) and digits, in the order they count */
static const unsigned char where[N_NUMBERS][3] = {
	{ TALLY_LINE1_X, TALLY_LINE1_Y, TALLY_LINE1_DIGITS },
	{ TALLY_LINE2_X, TALLY_LINE2_Y, TALLY_LINE2_DIGITS },
	{ TALLY_GST_X, TALLY_GST_Y, TALLY_GST_DIGITS },
	{ TALLY_SCORE_X, TALLY_SCORE_Y, TALLY_SCORE_DIGITS },
};

static unsigned short prev_keys;

/* A or B pressed since last asked: a key held from before doesn't count */
static short pressed(void)
{
	unsigned short keys = __in(0x1001);
	short p = keys & ~prev_keys & (KEY_A | KEY_B);

	prev_keys = keys;
	return p;
}

/* Number i shows v, to the right of its tiles; or nothing, blank */
static void put(short i, unsigned short v, short blank)
{
	unsigned char* m = &map1[where[i][1] * 32 + where[i][0]];
	short d = where[i][2];

	if (!blank)
		do
		{
			m[--d] = TALLY_DIGIT0 + v % 10;
			v /= 10;
		}
		while (v && d);
	while (d)
		m[--d] = TALLY_BLANK;
}

/* Up to frames frames; 1 if A or B is pressed in them */
static short wait(short frames)
{
	while (frames--)
	{
		frame_end();
		if (pressed())
			return 1;
	}
	return 0;
}

short applet_main(short arg)
{
	unsigned short target[N_NUMBERS];
	short i, t, skip = 0;

	(void)arg;
	prev_keys = __in(0x1001);
	target[0] = tally[TALLY_LINE1];
	target[1] = tally[TALLY_LINE2];
	target[2] = tally[TALLY_COINS];
	target[3] = last_score;

	picture_colours(tally_palette0, tally_palette1, 0);
	flash_copy(TALLY_TILES0_FLASH, TILESET0, TALLY_TILES0_WORDS);
	flash_copy(TALLY_TILES1_FLASH, TILESET1, TALLY_TILES1_WORDS);
	map1 = picture_map(1);
	for (i = 0; i < (short)sizeof(tally_map1); i++)
		map1[i] = tally_map1[i];
	for (i = 0; i < N_NUMBERS; i++)
		put(i, 0, 1);
	sprites_begin();
	picture_on(tally_map0, map1);

	for (t = 1; t <= FADE; t++)
	{
		frame_end();
		picture_colours(tally_palette0, tally_palette1, FADE_FULL * t / FADE);
	}

	/* each number in turn counts up to its own, a bang a step, in at
	 * most STEPS steps */
	for (i = 0; i < N_NUMBERS; i++)
	{
		unsigned short v = 0, to = target[i];
		unsigned short step = (unsigned short)(((unsigned long)to + STEPS - 1) / STEPS);

		if (!skip)
			skip = wait(PAUSE);
		if (skip)
		{
			put(i, to, 0);
			continue;
		}
		for (;;)
		{
			put(i, v, 0);
			sfx_play(SFX_EXPLOSION);
			if (v == to)
				break;
			if (wait(STEP_FRAMES))
			{
				skip = 1;
				put(i, to, 0);
				break;
			}
			v = to - v > step ? v + step : to;
		}
	}
	if (skip)
		sfx_play(SFX_EXPLOSION);	/* all of them at once */

	wait(SHOW);
	music_fade(FADE);
	for (t = FADE - 1; t >= 0; t--)
	{
		frame_end();
		picture_colours(tally_palette0, tally_palette1, FADE_FULL * t / FADE);
	}
	picture_off();
	return 0;
}
