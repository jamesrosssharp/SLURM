/*
 * The title screen: the GST shield tiled over the background and swaying
 * about on a sine wave in x and y (as the SlurmDemo intro's background
 * does), and the chain turning up the left hand side. The chain flies in
 * from the left, then the title art falls slowly in from above and comes
 * gently to rest. A or B starts the game (pressed before the title is
 * down, it skips to the end of that).
 *
 * All are 5 bpp sprites (assets/title.h). They use memory the game fills
 * later: the shield and the chain go where the enemies will (KAKADU_RAM),
 * the title art where John's frames will (SPRITE_RAM). So the sprites are
 * all put away before the game starts.
 *
 * The music, INTRO.IT, plays throughout (music.c), on from the opening
 * crawl, and stops for the game.
 */

#include <game_io.h>
#include "jpta.h"
#include "title.h"
#include "music.h"

extern void load_palette(const short* palette, int offset, int len);

#define PART_W		48	/* the widest a 5 bpp sprite can be */

#define CHAIN_X		4
#define CHAIN_SPEED	6	/* frames of the screen to each frame of the chain */

/* The title, in the middle of the screen right of the chain */
#define MIDDLE		((CHAIN_X + CHAIN_W + SCREEN_W) / 2)
#define TITLE_X		(MIDDLE - TITLE_W / 2)
#define TITLE_Y		16	/* where it comes to rest */

/* The order of things, in frames */
#define CHAIN_FROM	(-48)		/* the chain's x to start with: off the screen */
#define CHAIN_IN	40		/* frames to fly in */
#define TITLE_PAUSE	15		/* then a moment */
#define TITLE_FALL	150		/* then the title falls for this long */
#define TITLE_START	(CHAIN_IN + TITLE_PAUSE)
#define INTRO_END	(TITLE_START + TITLE_FALL)

/* sin(i * 2 pi / 256) * 64, the SlurmDemo intro's */
static const signed char sine[256] = {
	  0,  2,  3,  5,  6,  8,  9, 11, 12, 14, 16, 17, 19, 20, 22, 23,
	 24, 26, 27, 29, 30, 32, 33, 34, 36, 37, 38, 39, 41, 42, 43, 44,
	 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 56, 57, 58, 59,
	 59, 60, 60, 61, 61, 62, 62, 62, 63, 63, 63, 64, 64, 64, 64, 64,
	 64, 64, 64, 64, 64, 64, 63, 63, 63, 62, 62, 62, 61, 61, 60, 60,
	 59, 59, 58, 57, 56, 56, 55, 54, 53, 52, 51, 50, 49, 48, 47, 46,
	 45, 44, 43, 42, 41, 39, 38, 37, 36, 34, 33, 32, 30, 29, 27, 26,
	 24, 23, 22, 20, 19, 17, 16, 14, 12, 11,  9,  8,  6,  5,  3,  2,
	  0, -2, -3, -5, -6, -8, -9,-11,-12,-14,-16,-17,-19,-20,-22,-23,
	-24,-26,-27,-29,-30,-32,-33,-34,-36,-37,-38,-39,-41,-42,-43,-44,
	-45,-46,-47,-48,-49,-50,-51,-52,-53,-54,-55,-56,-56,-57,-58,-59,
	-59,-60,-60,-61,-61,-62,-62,-62,-63,-63,-63,-64,-64,-64,-64,-64,
	-64,-64,-64,-64,-64,-64,-63,-63,-63,-62,-62,-62,-61,-61,-60,-60,
	-59,-59,-58,-57,-56,-56,-55,-54,-53,-52,-51,-50,-49,-48,-47,-46,
	-45,-44,-43,-42,-41,-39,-38,-37,-36,-34,-33,-32,-30,-29,-27,-26,
	-24,-23,-22,-20,-19,-17,-16,-14,-12,-11, -9, -8, -6, -5, -3, -2,
};

#define SWAY_X_STEP	2	/* each frame, along the sine table */
#define SWAY_Y_STEP	3

/*
 * The shields, moved left by sx and up by sy: a column of them to each
 * sprite, read from the strip of them. Moved up, a column needs more rows
 * than the strip has, so its bottom is a second sprite from the top of the
 * strip again (which is a whole number of shields long, so it joins on).
 */
static void draw_shields(short sx, short sy)
{
	short skip = sy & (SHIELD_H - 1);	/* rows of the strip above the screen */
	short top = SHIELD_STRIP_H - skip;	/* rows the first sprite shows */
	short x;

	for (x = -(sx & (SHIELD_W - 1)); x < SCREEN_W; x += SHIELD_W)
	{
		sprite_raw(SHIELD_ADDR + skip * 64, x, 0, SHIELD_W, top, PAL_SHIELD);
		if (top < SCREEN_H)
			sprite_raw(SHIELD_ADDR, x, top, SHIELD_W, SCREEN_H - top, PAL_SHIELD);
	}
}

/* From 'from' at frame 0 to 'to' at frame n, fast then slowing to a stop */
static short ease_out(short from, short to, short i, short n)
{
	long d = n - i;

	if (i >= n)
		return to;
	return to - (short)((long)(to - from) * d * d / ((long)n * n));
}

/* A picture wider than a sprite, as sprites side by side */
static void draw_wide(unsigned short addr, short x, short y, short w, short h, short pal)
{
	while (w > 0)
	{
		sprite_raw(addr, x, y, w > PART_W ? PART_W : w, h, pal);
		addr += PART_W / 3;
		x += PART_W;
		w -= PART_W;
	}
}

void title_screen(void)
{
	unsigned short prev_keys = __in(0x1001);	/* a key held from before doesn't count */
	short clock = 0;	/* frames since the start, up to INTRO_END */
	short t = 0;
	unsigned char sway_x = 0, sway_y = 0;

	__out(0x5d22, title_palette[0]);	/* the screen's background */
	load_palette((const short*)title_palette, PAL_TITLE * 16, 32);
	load_palette((const short*)shield_palette, PAL_SHIELD * 16, 32);
	/* the music plays on from the crawl (if it wasn't skipped) */
	music_copy(TITLE_BG_FLASH, TITLE_BG_RAM, TITLE_BG_WORDS);
	music_copy(TITLE_ART_FLASH, TITLE_ART_RAM, TITLE_ART_WORDS);
	music_start();

	while (1)
	{
		unsigned short keys = __in(0x1001);
		unsigned short pressed = keys & ~prev_keys;
		short y0, frame, chain_x, title_y;

		prev_keys = keys;
		if (pressed & (KEY_A | KEY_B))
		{
			if (clock == INTRO_END)
				break;
			clock = INTRO_END;
		}

		chain_x = ease_out(CHAIN_FROM, CHAIN_X, clock, CHAIN_IN);
		title_y = clock < TITLE_START ? -TITLE_H - SCREEN_H :	/* not yet */
			  ease_out(-TITLE_H, TITLE_Y, clock - TITLE_START, TITLE_FALL);
		if (clock < INTRO_END)
			clock++;

		frame = (t / CHAIN_SPEED) % CHAIN_FRAMES;
		t = t == CHAIN_SPEED * CHAIN_FRAMES - 1 ? 0 : t + 1;

		sprites_begin();
		draw_shields(sine[sway_x], sine[sway_y]);
		sway_x += SWAY_X_STEP;
		sway_y += SWAY_Y_STEP;
		for (y0 = 0; y0 < SCREEN_H; y0 += CHAIN_H)
			sprite_raw(CHAIN_ADDR + frame * CHAIN_FRAME_WORDS, chain_x, y0, CHAIN_W, CHAIN_H, PAL_TITLE);
		draw_wide(TITLE_ART_RAM, TITLE_X, title_y, TITLE_W, TITLE_H, PAL_TITLE);
		frame_end();
	}

	music_stop();

	/* off the screen before the game copies its own over them */
	sprites_begin();
	frame_end();
}
