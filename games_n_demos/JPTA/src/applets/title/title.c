/*
 * The title screen (an applet, applet.h): the GST shield tiled over the background and swaying
 * about on a sine wave in x and y (as the SlurmDemo intro's background
 * does), and a chain turning up each side. The chains fly in, the
 * left one from the left and the right one from the right, then the title
 * art falls slowly in from above and comes gently to rest. Under it the
 * credits fly in from the right a card at a time, stop, and fly out to
 * the left, round and round, under the chains, while "PRESS A" flashes.
 *
 * A (or B) brings John and Pete up from below, in their boxing gear. Left
 * and right choose which of them to be in a one player game: the one
 * chosen is in full colour, bobbing on his toes, the other darker and
 * still, and his name over his head, under "CHOOSE PLAYER". A or B again
 * starts the game as him: the screen and the music fade out, and it ends,
 * with APPLET_PETE if it's Pete. Pressed while something is still on its
 * way (the title falling, the boxers rising), A or B skips to the end of
 * that.
 *
 * The shield is background layer 0: its tiles and map (assets/title.h)
 * go where the level's tiles will (TILESET0). A screen of shields as
 * sprites was more than the hardware's sprite controller can draw in a
 * line (sprite_controller.v): it draws the sprites in order, and those
 * after the shields (the chains, the title art, the words) were lost.
 * The rest are 5 bpp sprites. They use memory the game fills later: the
 * chain and the boxers go where the enemies will (KAKADU_RAM), the title
 * art where John's frames will (SPRITE_RAM). So the sprites and the layer
 * are all put away before the game starts.
 *
 * The music, INTRO.IT, plays throughout (music.c), on from the opening
 * crawl, until the level starts its own.
 */

#include <game_io.h>
#include "applet.h"
#include "jpta.h"
#include "title.h"
#include "music.h"

void load_sprite_x(short sprite, short x);	/* sprite.asm */
void load_sprite_y(short sprite, short y);
void load_sprite_h(short sprite, short h);
void load_sprite_a(short sprite, short a);

#define PART_W		48	/* the widest a 5 bpp sprite can be */

#define CHAIN_X		4	/* the left chain's x; the right one is as far in from the right */
#define CHAIN_SPEED	6	/* frames of the screen to each frame of the chain */

/* The title, in the middle of the screen between the chains */
#define MIDDLE		(SCREEN_W / 2)
#define TITLE_X		(MIDDLE - TITLE_W / 2)
#define TITLE_Y		16	/* where it comes to rest */

/* The order of things, in frames */
#define CHAIN_FROM	(-48)		/* the left chain's x to start with: off the screen */
#define CHAIN_IN	40		/* frames to fly in */
#define TITLE_PAUSE	15		/* then a moment */
#define TITLE_FALL	150		/* then the title falls for this long */
#define TITLE_START	(CHAIN_IN + TITLE_PAUSE)
#define INTRO_END	(TITLE_START + TITLE_FALL)

/* The boxers, side by side under the title, their feet on BOXER_Y + BOXER_H */
#define BOXER_H		JOHN_BOXER_H
#define BOXER_GAP	24		/* between them */
#define JOHN_BOXER_X	(MIDDLE - BOXER_GAP / 2 - JOHN_BOXER_W)
#define PETE_BOXER_X	(MIDDLE + BOXER_GAP / 2)
#define BOXER_Y		(SCREEN_H - 12 - BOXER_H)
#define CHOOSE_ABOVE	44		/* "CHOOSE PLAYER": rows above the boxers' tops */
#define NAME_ABOVE	14		/* the chosen one's name */
#define BOB_STEP	6		/* the chosen one's bob, along the sine table */
#define FADE_OUT	48		/* frames to fade the screen and music out */
#define RISE		60		/* frames for the boxers to rise, once A is pressed */

/* The credits, a card of a line or two at a time, around CREDIT_Y */
#define CREDIT_Y	120
#define LINE_GAP	12		/* from one line to the next */
#define CREDIT_OFF	260		/* how far right they fly in from, and left out to */
#define CREDIT_FLY	40		/* frames to fly in, and out */
#define CREDIT_HOLD	150		/* frames to stay */
#define CREDIT_TIME	(CREDIT_FLY + CREDIT_HOLD + CREDIT_FLY)
#define PRESS_Y		200		/* "PRESS A" */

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
 * Each frame goes out from the vsync interrupt (vblank_hook, loader.c),
 * at the start of the blank: the main program can be held up past the
 * blank by the music's interrupts, and the shield written late tore.
 * frame_post() hands it the frame and waits until it's out.
 *
 * The interrupt does as little as it can (as the crawl's does, crawl.c):
 * on hardware, with the music playing, sprites flashed now and then while
 * it wrote every register of every sprite from screen.c's tables, and
 * "PRESS A" still did while it moved from slot to slot (as the credits'
 * parts before it came and went) and was turned on and off. So each
 * sprite has a slot of its own (*_SLOT; a part off the screen leaves its
 * slot turned off, and the rest stay where they are), "PRESS A" blinks by
 * its address alone (BLANK_RAM when it's off), and the main loop works
 * out which of their
 * registers have changed since the last frame (hw_*: what the hardware
 * has) and lists just those, with the shield's X and Y and, while it fades,
 * the colours (worked out here, with no division in the interrupt). Most
 * frames that is a handful of writes.
 */
/* The slots, bottom first: the credits' lines, CREDIT_PARTS each, and
 * "PRESS A"; or (choosing) the boxers, "CHOOSE PLAYER" and the name; then
 * the chains, a pair a row; then the title */
#define CREDIT_PARTS	4		/* credit_w[] up to 4 * PART_W */
#define PRESS_SLOT	(2 * CREDIT_PARTS)	/* two lines on a card at most */
#define JOHN_SLOT	0
#define PETE_SLOT	1
#define CHOOSE_SLOT	2		/* 3 parts */
#define NAME_SLOT	5
#define VAR_SLOTS	(PRESS_SLOT + 2)
#define CHAIN_SLOTS	(2 * ((SCREEN_H + CHAIN_H - 1) / CHAIN_H))
#define TITLE_SLOTS	((TITLE_W + PART_W - 1) / PART_W)
#define SLOTS		(VAR_SLOTS + CHAIN_SLOTS + TITLE_SLOTS)
#define SPRITE_EN	(1 << 10)	/* in X */

/* "PRESS A" off: WORD_H empty rows (of SPRITE_ROW words), in KAKADU_RAM
 * below the title's pictures (TITLE_BG_RAM) */
#define BLANK_RAM	0x4000
#define BLANK_WORDS	(WORD_H * SPRITE_ROW)
#if BLANK_RAM + BLANK_WORDS > TITLE_BG_RAM
#error "the blank picture overlaps the title's"
#endif

#define MAX_WRITES	(SLOTS * 4 + 2 + 1 + 32 + 32 + 16)

extern void (*volatile vblank_hook)(void);
static volatile short posted;
static unsigned short w_port[MAX_WRITES], w_val[MAX_WRITES];
static short n_writes;
static unsigned short hw_x[SLOTS], hw_y[SLOTS], hw_h[SLOTS], hw_a[SLOTS];

static void vblank_show(void)
{
	short i, n;

	if (!posted)
		return;
	n = n_writes;
	for (i = 0; i < n; i++)
		__out(w_port[i], w_val[i]);
	posted = 0;
}

static void put(unsigned short port, unsigned short val)
{
	w_port[n_writes] = port;
	w_val[n_writes] = val;
	n_writes++;
}

/* The sprites drawn so far fill out to 'slot' with sprites turned off */
static void pad_to(short slot)
{
	while (n_sprites < slot)
		shadow_x[n_sprites++] = 0;
}

/* The registers of the frame's sprites that the hardware doesn't have */
static void sprites_changed(void)
{
	short i;

	for (i = 0; i < SLOTS; i++)
	{
		if (shadow_x[i] != hw_x[i])
			put(0x5000 + i, hw_x[i] = shadow_x[i]);
		if (!(shadow_x[i] & SPRITE_EN))
			continue;	/* off: the rest can stay as they are */
		if (shadow_y[i] != hw_y[i])
			put(0x5100 + i, hw_y[i] = shadow_y[i]);
		if (shadow_h[i] != hw_h[i])
			put(0x5200 + i, hw_h[i] = shadow_h[i]);
		if (shadow_a[i] != hw_a[i])
			put(0x5300 + i, hw_a[i] = shadow_a[i]);
	}
}

/* n colours to the list, from colour 'first', at 'level' */
static void put_colours(const unsigned short* pal, short first, short n, short level)
{
	short i;

	for (i = 0; i < n; i++)
		put(0x5e00 + first + i, colour_dim(pal[i], level));
}

static void frame_post(void)
{
	vblank_hook = vblank_show;
	posted = 1;
	while (posted)
		__sleep();
	n_writes = 0;
}

/*
 * The shields, moved left by sx and up by sy: background layer 0, in
 * colours 0-15 (shield_bg_palette), 32 tiles a row, set up once: each
 * frame, only X and Y go out in the vertical blank. The map is the
 * shield's tiles over and over, so moving it by a whole shield changes
 * nothing: X and Y move it by less than one. As
 * kakadu.c's set_layer() places a layer, the map starts a row and a word
 * early, and X and Y are moved on to match, so that every column on the
 * screen is read from inside its row.
 */
#define BG_LEFT		24	/* screen (0, 0) in background raster coordinates */
#define BG_TOP		16
#define SHIELD_LAYER	(1 | (0 << 4) | (3 << 8))	/* on, colours 0-15, 32 tiles a row */

static void shield_layer(short sx, short sy)
{
	put(0x5d01, (sx & (SHIELD_W - 1)) + 32 + 16 - BG_LEFT);
	put(0x5d02, (sy & (SHIELD_H - 1)) + 16 - BG_TOP);
}

/* From 'from' at frame 0 to 'to' at frame n, fast then slowing to a stop */
static short ease_out(short from, short to, short i, short n)
{
	long d = n - i;

	if (i >= n)
		return to;
	return to - (short)((long)(to - from) * d * d / ((long)n * n));
}

/* From 'from' at frame 0 to 'to' at frame n, slow then faster */
static short ease_in(short from, short to, short i, short n)
{
	return from + (short)((long)(to - from) * i * i / ((long)n * n));
}

/* A picture wider than a sprite, as sprites side by side, from 'slot' on:
 * each part has its own slot, whether the parts before it are on the
 * screen or not */
static void draw_wide(short slot, unsigned short addr, short x, short y, short w, short h, short pal)
{
	while (w > 0)
	{
		pad_to(slot++);
		sprite_raw(addr, x, y, w > PART_W ? PART_W : w, h, pal);
		addr += PART_W / 3;
		x += PART_W;
		w -= PART_W;
	}
}

short applet_main(short arg)
{
	short player = PLAYER_JOHN;
	unsigned short prev_keys = __in(0x1001);	/* a key held from before doesn't count */
	short clock = 0;	/* frames since the start, up to INTRO_END */
	short t = 0;
	unsigned char sway_x = 0, sway_y = 0;
	unsigned char bob = 0;
	short fade = 0;		/* frames into the fade out; 0: not yet */
	short choosing = 0;	/* A pressed: choosing a player */
	short rise = 0;		/* frames since, up to RISE */
	short card = 0, card_t = 0;	/* the credits' card, and frames into it */
	short i;

	__out(0x5d22, title_palette[0]);	/* the screen's background */
	load_palette((const short*)title_palette, PAL_TITLE * 16, 32);
	load_palette((const short*)shield_palette, PAL_SHIELD * 16, 32);
	load_palette((const short*)shield_bg_palette, 0, 16);
	/* the music plays on from the crawl (if it wasn't skipped) */
	flash_copy(TITLE_BG_FLASH, TITLE_BG_RAM, TITLE_BG_WORDS);
	flash_copy(TITLE_ART_FLASH, TITLE_ART_RAM, TITLE_ART_WORDS);
	flash_copy(TITLE_SHIELD_FLASH, TITLE_SHIELD_RAM, TITLE_SHIELD_WORDS);
	__out(0x5d05, 0);	/* no layer 1 */
	music_start(SONG_INTRO);

	for (i = 0; i < BLANK_WORDS; i++)
		((unsigned short*)(BLANK_RAM * 2u))[i] = 0;

	/* The sprites' slots all off, and the shield's layer, but for X and
	 * Y (each frame's), set up: hw_* has what the hardware has */
	frame_wait();
	for (i = 0; i < SLOTS; i++)
	{
		load_sprite_x(i, 0);
		load_sprite_y(i, 0);
		load_sprite_h(i, 0);
		load_sprite_a(i, 0);
	}
	__out(0x5d01, 32 + 16 - BG_LEFT);
	__out(0x5d02, 16 - BG_TOP);
	__out(0x5d03, TITLE_SHIELD_MAP - 16 - 1);
	__out(0x5d04, TITLE_SHIELD_RAM);
	__out(0x5d00, SHIELD_LAYER);

	while (1)
	{
		unsigned short keys = __in(0x1001);
		unsigned short pressed = keys & ~prev_keys;
		short y0, frame, chain_x, title_y, boxer_y, bob_y;
		short sx = sine[sway_x], sy = sine[sway_y];

		prev_keys = keys;
		if (fade)
			pressed = 0;	/* chosen */
		if (choosing && (pressed & KEY_LEFT))
			player = PLAYER_JOHN;
		if (choosing && (pressed & KEY_RIGHT))
			player = PLAYER_PETE;
		if (pressed & (KEY_A | KEY_B))
		{
			if (clock < INTRO_END)
				clock = INTRO_END;	/* the title down */
			else if (!choosing)
				choosing = 1;		/* up come the boxers */
			else if (rise < RISE)
				rise = RISE;		/* up already */
			else
			{
				fade = 1;
				music_fade(FADE_OUT);
			}
		}

		chain_x = ease_out(CHAIN_FROM, CHAIN_X, clock, CHAIN_IN);
		title_y = clock < TITLE_START ? -TITLE_H - SCREEN_H :	/* not yet */
			  ease_out(-TITLE_H, TITLE_Y, clock - TITLE_START, TITLE_FALL);
		/* the boxers rise once A is pressed */
		boxer_y = ease_out(SCREEN_H, BOXER_Y, rise, RISE);
		if (choosing && rise < RISE)
			rise++;
		if (clock < INTRO_END)
			clock++;

		frame = (t / CHAIN_SPEED) % CHAIN_FRAMES;
		t = t == CHAIN_SPEED * CHAIN_FRAMES - 1 ? 0 : t + 1;

		sprites_begin();
		sway_x += SWAY_X_STEP;
		sway_y += SWAY_Y_STEP;
		/* the chosen one bobs up from where he stands, 0-4 pixels */
		bob_y = boxer_y - ((sine[bob] + 64) >> 5);
		bob += BOB_STEP;
		if (choosing)
		{
			pad_to(JOHN_SLOT);
			sprite_raw(JOHN_BOXER_ADDR, JOHN_BOXER_X, player == PLAYER_JOHN ? bob_y : boxer_y,
				   JOHN_BOXER_W, JOHN_BOXER_H, player == PLAYER_JOHN ? PAL_TITLE : PAL_SHIELD);
			pad_to(PETE_SLOT);
			sprite_raw(PETE_BOXER_ADDR, PETE_BOXER_X, player == PLAYER_PETE ? bob_y : boxer_y,
				   PETE_BOXER_W, PETE_BOXER_H, player == PLAYER_PETE ? PAL_TITLE : PAL_SHIELD);
			draw_wide(CHOOSE_SLOT, WORD_CHOOSE_ADDR, MIDDLE - WORD_CHOOSE_W / 2, boxer_y - CHOOSE_ABOVE,
				  WORD_CHOOSE_W, WORD_H, PAL_TITLE);
			pad_to(NAME_SLOT);
			if (player == PLAYER_JOHN)
				sprite_raw(WORD_JOHN_ADDR, JOHN_BOXER_X + (JOHN_BOXER_W - WORD_JOHN_W) / 2,
					   boxer_y - NAME_ABOVE, WORD_JOHN_W, WORD_H, PAL_TITLE);
			else
				sprite_raw(WORD_PETE_ADDR, PETE_BOXER_X + (PETE_BOXER_W - WORD_PETE_W) / 2,
					   boxer_y - NAME_ABOVE, WORD_PETE_W, WORD_H, PAL_TITLE);
		}
		else if (clock == INTRO_END)
		{
			/* the credits' card: in from the right, a while, out to the
			 * left (under the chains, drawn after) */
			short first = credit_first[card], n = credit_first[card + 1] - first, i, dx;

			if (card_t < CREDIT_FLY)
				dx = ease_out(CREDIT_OFF, 0, card_t, CREDIT_FLY);
			else if (card_t < CREDIT_FLY + CREDIT_HOLD)
				dx = 0;
			else
				dx = ease_in(0, -CREDIT_OFF, card_t - CREDIT_FLY - CREDIT_HOLD, CREDIT_FLY);
			for (i = 0; i < n; i++)
				draw_wide(i * CREDIT_PARTS, credit_addr[first + i], MIDDLE - credit_w[first + i] / 2 + dx,
					  CREDIT_Y - n * LINE_GAP / 2 + i * LINE_GAP, credit_w[first + i], WORD_H, PAL_TITLE);
			if (++card_t == CREDIT_TIME)
			{
				card_t = 0;
				if (++card == CREDIT_CARDS)
					card = 0;
			}
			/* and "PRESS A", flashing: blank when it's off */
			draw_wide(PRESS_SLOT, t < CHAIN_SPEED * CHAIN_FRAMES * 2 / 3 ? WORD_PRESS_ADDR : BLANK_RAM,
				  MIDDLE - WORD_PRESS_W / 2, PRESS_Y, WORD_PRESS_W, WORD_H, PAL_TITLE);
		}
		for (y0 = 0; y0 < SCREEN_H; y0 += CHAIN_H)
		{
			pad_to(VAR_SLOTS + y0 / CHAIN_H * 2);
			sprite_raw(CHAIN_ADDR + frame * CHAIN_FRAME_WORDS, chain_x, y0, CHAIN_W, CHAIN_H, PAL_TITLE);
			pad_to(VAR_SLOTS + y0 / CHAIN_H * 2 + 1);
			sprite_raw(CHAIN_ADDR + frame * CHAIN_FRAME_WORDS, SCREEN_W - CHAIN_W - chain_x, y0,
				   CHAIN_W, CHAIN_H, PAL_TITLE);
		}
		draw_wide(VAR_SLOTS + CHAIN_SLOTS, TITLE_ART_RAM, TITLE_X, title_y, TITLE_W, TITLE_H, PAL_TITLE);
		pad_to(SLOTS);
		sprites_changed();
		shield_layer(sx, sy);
		if (fade)
		{
			short level = FADE_FULL - FADE_FULL * fade / FADE_OUT;

			put(0x5d22, colour_dim(title_palette[0], level));
			put_colours(title_palette, PAL_TITLE * 16, 32, level);
			put_colours(shield_palette, PAL_SHIELD * 16, 32, level);
			put_colours(shield_bg_palette, 0, 16, level);
		}
		frame_post();
		if (fade && fade++ == FADE_OUT)
			break;
	}

	/* off the screen before the game copies its own over them */
	vblank_hook = 0;
	frame_wait();
	__out(0x5d00, 0);
	for (i = 0; i < SLOTS; i++)
		load_sprite_x(i, 0);
	return player == PLAYER_PETE ? APPLET_PETE : 0;
}
