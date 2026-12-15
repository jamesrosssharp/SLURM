/*
 * The Kakadu level (an applet, applet.h): John walks around level 1; the view follows him. Left and right
 * walk, up and down climb ladders, B jumps (higher the longer it's held),
 * A fires his 10% GST ray (again and again, held), and off a ledge he falls. The enemies and power ups are in actors.c.
 *
 * The tile set has 512 tiles but a background layer can only name 256 (one
 * byte a tile), so the level is split over both background layers
 * (assets/tmx2bg.py): layer 0 shows the cells that use tiles 0-255 and
 * layer 1 the cells that use tiles 256-511, each empty (0xff) where the
 * other has the tile. To keep the picture together the two layers always
 * get the same scroll position, written to both in the same vertical blank.
 *
 * The maps (LEVEL_W x LEVEL_H tiles, a byte each) stay in flash with the
 * rest of the asset bundle. Only a window of 32 x 24 tiles of each is in
 * memory, twice: in video memory, where the layers show it from, and in
 * the applet's, where the collision tests read it. As the view moves the
 * window is copied again by DMA, further along or up or down (see "The map
 * window" below). Enemies and power ups off the
 * screen sleep, and those outside the window are taken away until it comes
 * back to them (actors.c), so nothing needs the map outside the window.
 *
 * The level is 16384 pixels across, too far for a position in 1/16 pixels
 * in a short: positions are longs (fx_t, jpta.h), the rest shorts.
 *
 * When John gets to the map's clear_x column (STAGE_CLEAR_X, level.h) on
 * the ground, the stage is cleared: the keys do nothing, the view stops,
 * and he runs off the screen to the right while STAGE CLEARED flashes;
 * then the level ends (APPLET_CLEARED). Out of hearts, it ends
 * (APPLET_DIED): first the death music starts (SONG_DEATH, on through the
 * game over screen), and he hops up and falls down off the screen through
 * whatever is under him, hurt, the view and the enemies stopped. Either
 * way it leaves its score in last_score. It fades in from black each
 * time. Its music is the surface's (SONG_SURFACE, from the
 * intro screen), or the underground's (SONG_UNDERGROUND) while John's feet
 * are in the map's underground_y row or below (UNDERGROUND_Y, level.h);
 * each starts from the beginning when he goes there. All the level's
 * flash reads go through flash_copy() (music.h), between the music's.
 *
 * Video memory (word addresses): tiles 0-255 at 0x8000 and tiles 256 on
 * at 0xc000, copied there from the asset bundle by the boot loader (and
 * again here). Tiles 448-511 are John's (SPRITE_RAM): his frames stay in
 * flash and the one on show is copied there by DMA. The enemy and power up
 * frames (kakadu.h) are copied by DMA at the start to KAKADU_RAM, in the
 * top half of the program's memory, which it doesn't use, and any that
 * don't fit there to KAKADU_VRAM, between the last tile and John's. The
 * map window the layers show is beside John's frames in SPRITE_RAM.
 */

#include <game_io.h>
#include "applet.h"
#include "jpta.h"
#include SPRITES_HEADER
#include "music.h"

#define BG_LEFT		24	/* screen (0, 0) in background raster coordinates */
#define BG_TOP		16

#define SHOT_GAP	12	/* frames between shots, A held */
#define FADE_IN		32	/* frames to fade the level in from black */

/* John's speed, in 1/16 pixel (per frame, and per frame per frame) */
#define MAX_SPEED	32
#define DUCK_SPEED	16	/* waddling along, ducked */
#define ACCEL		4
#define STEP_PX		5	/* pixels walked per frame of the walk cycle */
#define DUCK_STEP_PX	4	/* and waddled, ducked, per frame of that */
#define ANIM_TICK	3	/* frames per tick of the player's animations (its ticks) */
#define HURT_SHOW	30	/* frames of the hurt animation (and its last frame), from being hurt */
#define CLIMB_STEP_PX	6	/* pixels climbed per frame of climbing */
#define CLEAR_AFTER	120	/* pixels he runs on, off the screen, before the stage ends */

#define WORD_ADDR(p)	((unsigned short)(p) >> 1)

/*
 * The map window: map columns win_col to win_col + WIN_W - 1 and rows
 * win_row to win_row + WIN_H - 1 of both backgrounds.
 *
 * The layers can only read video memory, the upper three banks (word
 * 0x4000 on: slurm16_memory_arbiter.v); a layer reading the applet's memory
 * gets no answer, and shows nothing. So the window the layers show is in
 * video memory, in one of two buffers: the hardware shows the front one;
 * a new window is copied into the other, which it isn't reading, and the
 * layers move over to it at the next vblank (as John's frames do). They
 * are in SPRITE_RAM beside John's frames, which are in words 0 to
 * 2 * SLOT_WORDS - 1 of its rows: a layer's map there is 128 tiles a row
 * (stride code 1: 64 words, a row of SPRITE_RAM), of which the window
 * uses the first WIN_W, layer 0's from word 32 and layer 1's from word 48;
 * buffer 0 in rows 0 to WIN_H - 1, buffer 1 in the WIN_H rows under it.
 * The collision tests read a copy of the window in the applet's memory
 * (win_map), copied with it: only one, as nothing reads the one before.
 *
 * The window is moved only when the screen comes within WIN_EDGE columns
 * or rows of its edge, and then put back around the middle of the screen:
 * copying a window is 48 DMAs (a row of each layer at a time), so it's done
 * every two or three columns or rows rather than every one.
 */
#define WIN_WORDS	(WIN_W / 2 * WIN_H)	/* a window of one background */
#define WIN_EDGE	3			/* columns and rows kept beyond the screen */

#define VWIN_STRIDE	1			/* layer stride code for 128 tiles */
#define VWIN_ROW	64			/* words from a row to the next */
#define VWIN(buf, l)	(SPRITE_RAM + 32 + (l) * (WIN_W / 2) + (buf) * WIN_H * VWIN_ROW)

_Static_assert(WIN_W / 2 * 2 <= VWIN_ROW - 32, "both layers' windows beside John's frames");
_Static_assert(2 * WIN_H <= 64, "both buffers in SPRITE_RAM's 64 rows");

static unsigned short win_map[2][WIN_WORDS];	/* [background]: for the collision tests */
static short win_col = -WIN_W, win_row;		/* none yet */
static short win_front;

static const unsigned long level_flash[2] = { LEVEL_FLASH0, LEVEL_FLASH1 };

/*
 * Background layers. The registers start at 0x5d00 (layer 0) and 0x5d05
 * (layer 1): control, X, Y, tile map address, tile set address.
 */
#define BG_ENABLE	1
#define BG_PAL(p)	((p) << 4)
#define BG_STRIDE(s)	((s) << 8)

static unsigned short layer_reg[2][5];	/* written at the next vblank */

/*
 * The layer reads a row of tiles from the map address plus the row and the
 * column of X, and goes on from there one byte a tile. Only that first
 * column wraps around within the row, so a column past the end of a row
 * would be read from the start of the next row (the emulator wraps each
 * one instead). To keep every column on the screen inside its row on both,
 * the camera's whole 32 pixels (two tiles, a word of the map) move the map
 * address and X keeps only the rest, plus a word's worth so that the start
 * is never left of the map: then X is always small and nothing wraps.
 *
 * Y can't be negative, so the map is started a whole row early (above the
 * top of the screen) and Y moved down by a row to match.
 */
static void set_layer(short layer, unsigned short map, unsigned short tileset,
		      short x, short y)
{
	unsigned short* r = layer_reg[layer];
	short k = (BG_TOP + 15) / 16;		/* rows to start early */

	r[0] = BG_ENABLE | BG_PAL(0) | BG_STRIDE(VWIN_STRIDE);
	r[1] = (x & 31) + 32 + 16 - BG_LEFT;
	r[2] = y + k * 16 - BG_TOP;
	r[3] = map - k * VWIN_ROW + (x >> 5) - 1;	/* map: its word address */
	r[4] = tileset;
}

/* Both layers from the one camera position: they never get out of step.
 * x, y are in the level; the layers count from the window's top left. */
static void set_camera(short x, short y)
{
	x -= win_col * 16;
	y -= win_row * 16;
	set_layer(0, VWIN(win_front, 0), TILESET0, x, y);
	set_layer(1, VWIN(win_front, 1), TILESET1, x, y);
}

/*
 * The player: John, or Pete (john.h, chosen on the title screen). They
 * move the same, in the same box (jpta.h), and look different: Pete is
 * taller, drawn with his feet where John's are. Pete has no frames of
 * standing still or of climbing (John's back): his first step stands in
 * for the one, his walk for the other. Their hurt animations play when
 * they're hurt, looping as their sprite files say.
 */
struct look {
	unsigned long flash;		/* frames in flash, facing right then left */
	short h, frame_words;
	short walk, walk_n, still, still_n, jump, jump_n;	/* animations: first frame, how many */
	short duck, duck_n, climb, climb_n, hurt, hurt_n, hurt_loop;	/* hurt: loops back to this */
	short left;			/* add to face left */
	const unsigned short* ticks;
	const unsigned short* palette;
	const unsigned short* bright;	/* with a star */
};

static const struct look looks[2] = {
	[PLAYER_JOHN] = {
		JOHN_FLASH, JOHN_H, JOHN_FRAME_WORDS,
		JOHN_WALK, JOHN_WALK_FRAMES, JOHN_STILL, JOHN_STILL_FRAMES, JOHN_JUMP, JOHN_JUMP_FRAMES,
		JOHN_DUCK, JOHN_DUCK_FRAMES, JOHN_CLIMB, JOHN_CLIMB_FRAMES, JOHN_HURT, JOHN_HURT_FRAMES, JOHN_HURT_LOOP,
		JOHN_LEFT, john_ticks, john_palette, john_bright_palette,
	},
	[PLAYER_PETE] = {
		PETE_FLASH, PETE_H, PETE_FRAME_WORDS,
		PETE_WALK, PETE_WALK_FRAMES, PETE_WALK, 1, PETE_JUMP, PETE_JUMP_FRAMES,
		PETE_DUCK, PETE_DUCK_FRAMES, PETE_WALK, PETE_WALK_FRAMES, PETE_HURT, PETE_HURT_FRAMES, PETE_HURT_LOOP,
		PETE_LEFT, pete_ticks, pete_palette, pete_bright_palette,
	},
};

static const struct look* me = &looks[PLAYER_JOHN];

/*
 * The player's sprite. The frame on show is in one of two slots in
 * SPRITE_RAM; a new frame is copied into the other slot, which the
 * hardware isn't reading, and the sprite moves over to it at the next
 * vblank.
 */

#define SLOT_WORDS	16		/* slots side by side in the 64 word rows */

_Static_assert(JOHN_WORDS <= SLOT_WORDS && 2 * SLOT_WORDS <= 32, "John's slots left of the map window (VWIN)");

static short slot_frame[2] = { -1, -1 };	/* frame in each slot */
static short shown;				/* slot the hardware is showing */
static short pending;				/* slot for the next vblank */

static void load_frame(short slot, short frame)
{
	unsigned long from = me->flash + (unsigned long)frame * me->frame_words;
	unsigned short to = SPRITE_RAM + slot * SLOT_WORDS;
	short row;

	for (row = 0; row < me->h; row++)
	{
		flash_copy(from, to, JOHN_WORDS);
		from += JOHN_WORDS;
		to += SPRITE_ROW;
	}
	slot_frame[slot] = frame;
}

static void show_frame(short frame)
{
	if (slot_frame[shown] == frame)
		pending = shown;
	else
	{
		pending = shown ^ 1;
		if (slot_frame[pending] != frame)
			load_frame(pending, frame);
	}
}

#define MAX_PART_W	48	/* pixels: the most a 5 bpp sprite can be */

/* A kakadu.h frame, its animation's anchor at x, y: wider ones are drawn
 * as more than one sprite */
void sprite_frame(short f, short x, short y, short pal)
{
	const struct kframe* k = &kframes[f];
	unsigned short addr = k->addr;
	short w = k->w;

	x += k->x;
	y += k->y;

	while (w > 0)
	{
		sprite_raw(addr, x, y, w > MAX_PART_W ? MAX_PART_W : w, k->h, pal);
		addr += MAX_PART_W / 3;
		x += MAX_PART_W;
		w -= MAX_PART_W;
	}
}

/*
 * Show the frame at the next vertical blank: the layers, the sprites
 * and, while it fades in, the colours, together. The vsync interrupt writes them itself (vblank_hook,
 * loader.c), at the start of the blank: the main program can be held up
 * past the blank by the music's interrupts, and the layers written late
 * tore the screen. show() hands it the frame and waits until it's out.
 */
extern void (*volatile vblank_hook)(void);
static volatile short posted;
static short fade_level = -1;	/* the colours' for the frame; -1: as they are */

static void level_palettes(short level);

static void vblank_show(void)
{
	short l, i;

	if (!posted)
		return;
	if (fade_level >= 0)
	{
		level_palettes(fade_level);
		fade_level = -1;
	}
	for (l = 0; l < 2; l++)
		for (i = 0; i < 5; i++)
			__out(0x5d00 + l * 5 + i, layer_reg[l][i]);
	sprites_show();
	posted = 0;
}

static void show(void)
{
	vblank_hook = vblank_show;
	posted = 1;
	while (posted)
		__sleep();
	shown = pending;
}

/* Nothing on the screen from the next vertical blank: before the level
 * ends, as the next applet loads over the maps the layers show */
static void blank(void)
{
	short l;

	for (l = 0; l < 2; l++)
		layer_reg[l][0] = 0;
	sprites_begin();
	show();
}

/*
 * Movement helpers
 */

static short clamp(short v, short lo, short hi)
{
	return v < lo ? lo : v > hi ? hi : v;
}

static short abs16(short v)
{
	return v < 0 ? -v : v;
}

static short approach(short v, short target)
{
	if (v < target)
		return v + ACCEL < target ? v + ACCEL : target;
	if (v > target)
		return v - ACCEL > target ? v - ACCEL : target;
	return v;
}

/*
 * The level's collision map (level.h): what's solid at a pixel, and where
 * the ladders are.
 */

/* The front window, as bytes: what the collision tests read */
static const unsigned char* map0;
static const unsigned char* map1;

/* Copy the window from map column col (even) and row 'row' into the back
 * buffer, and make it the front, and into win_map; then the enemies and
 * power ups in it */
static void load_window(short col, short row)
{
	short back = win_front ^ 1;
	short l, r;

	for (l = 0; l < 2; l++)
	{
		unsigned long from = level_flash[l] + (unsigned long)row * (LEVEL_W / 2) + col / 2;
		unsigned short to = WORD_ADDR(win_map[l]);
		unsigned short vto = VWIN(back, l);
		for (r = 0; r < WIN_H; r++)
		{
			flash_copy(from, vto, WIN_W / 2);
			flash_copy(from, to, WIN_W / 2);
			from += LEVEL_W / 2;
			to += WIN_W / 2;
			vto += VWIN_ROW;
		}
	}
	win_front = back;
	win_col = col;
	win_row = row;
	map0 = (const unsigned char*)win_map[0];
	map1 = (const unsigned char*)win_map[1];
	actors_window(col, row);
}

/* Keep the window around the screen, for the camera at level pixel
 * cam_x, cam_y */
static void follow_camera(short cam_x, short cam_y)
{
	short first = cam_x >> 4;			/* columns on the screen */
	short last = (cam_x + SCREEN_W - 1) >> 4;
	short top = cam_y >> 4;				/* and rows */
	short bottom = (cam_y + SCREEN_H - 1) >> 4;
	short col = win_col, row = win_row;

	/* the screen in the middle, across on a word (two columns) */
	if (first - win_col < WIN_EDGE || win_col + WIN_W - 1 - last < WIN_EDGE)
		col = clamp(((first + last + 1 - WIN_W) / 2) & ~1, 0, LEVEL_W - WIN_W);
	if (top - win_row < WIN_EDGE || win_row + WIN_H - 1 - bottom < WIN_EDGE)
		row = clamp((top + bottom + 1 - WIN_H) / 2, 0, LEVEL_H - WIN_H);
	if (col != win_col || row != win_row)
		load_window(col, row);
}

#define OUTSIDE		-1	/* tile_at: not in the window */

/* The tile (0-511) in a map cell, or OUTSIDE */
static short tile_at(short px, short py)
{
	short c = (px >> 4) - win_col;
	short r = (py >> 4) - win_row;
	short cell;
	unsigned char t;

	if (c < 0 || c >= WIN_W || r < 0 || r >= WIN_H)
		return OUTSIDE;
	cell = r * WIN_W + c;
	t = map0[cell];
	return t != 0xff ? t : 256 + map1[cell];
}

static short is_ladder(short tile)
{
	return tile != OUTSIDE && ((tile_ladder[tile >> 4] >> (tile & 15)) & 1);
}

static short ladder_at(short px, short py)
{
	if (px < 0 || py < 0 || px >= LEVEL_PX_W || py >= LEVEL_PX_H)
		return 0;
	return is_ladder(tile_at(px, py));
}

/* Is any of the rectangle x0-x1, y0-y1 (inclusive) solid? Outside the
 * level is solid, except above it, and so is anywhere outside the window
 * (only something just off the screen looks there). */
short solid(short x0, short y0, short x1, short y1)
{
	short x, y;

	if (x0 < 0 || x1 >= LEVEL_PX_W || y1 >= LEVEL_PX_H)
		return 1;
	if (y0 < 0)
		y0 = 0;
	if (y1 < y0)
		return 0;
	/* one test per 4x4 block, each block's top left corner */
	for (y = y0 & ~3; y <= y1; y += 4)
		for (x = x0 & ~3; x <= x1; x += 4)
		{
			short t = tile_at(x, y);
			if (t == OUTSIDE)
				return 1;
			if ((tile_masks[tile_solid[t]] >> (((y & 15) >> 2) * 4 + ((x & 15) >> 2))) & 1)
				return 1;
		}
	return 0;
}

/*
 * John (jpta.h)
 */

#define STEP_UP		4	/* the highest bump he walks over */
#define CENTRE		(JOHN_W / 2)

#define GRAVITY		5	/* 1/16 pixel per frame per frame */
#define MAX_FALL	80
#define CLIMB_SPEED	16
#define JUMP_SPEED	124	/* up to about 96 pixels high (v * v / 2g / 16): onto the islands and the ledges */
#define JUMP_CUT	32	/* letting go of A early: rise no faster than this */

/* Would John's box hit anything with his sprite at pixel x, y? Only the
 * part above his feet's STEP_UP rows if 'body' */
static short box_hits(struct john* j, short x, short y, short body)
{
	return solid(x + HB_L, y + HB_T, x + HB_R - 1, y + HB_B - 1 - (body ? STEP_UP : 0));
}

static short ground_under(struct john* j, short x, short y)
{
	return solid(x + HB_L, y + HB_B, x + HB_R - 1, y + HB_B);
}

/* Left and right, a pixel at a time, stepping up small bumps */
static void move_x(struct john* j)
{
	short x = PX(j->x), y = PX(j->y);
	short to = PX(j->x + j->vx);
	short dir = to > x ? 1 : -1;

	while (x != to)
	{
		short s;
		if (box_hits(j, x + dir, y, 1))
			break;
		/* his feet are in something low: up onto it, if there's room */
		for (s = 0; s <= STEP_UP && box_hits(j, x + dir, y - s, 0); s++)
			;
		if (s > STEP_UP || (s && !j->on_ground))
			break;
		x += dir;
		y -= s;
	}
	if (x == to)
		j->x += j->vx;
	else
	{
		j->x = FX(x);
		j->vx = 0;
	}
	if (y != PX(j->y))
		j->y = FX(y);
}

/* Up and down, a pixel at a time: landing, or bumping his head */
static void move_y(struct john* j)
{
	short x = PX(j->x), y = PX(j->y);
	short to = PX(j->y + j->vy);
	short dir = to > y ? 1 : -1;

	while (y != to)
	{
		if (dir > 0 ? ground_under(j, x, y) : box_hits(j, x, y - 1, 0))
			break;
		y += dir;
	}
	if (y == to)
		j->y += j->vy;
	else
	{
		j->y = FX(y);
		j->vy = 0;
	}
}

/* The middle of the ladder at pixel px, py */
static short ladder_middle(short px, short py)
{
	short left = (px & ~15) - ((tile_at(px, py) & 1) ? 16 : 0);
	return left + 16;
}

/* dx, dy: the arrow keys (-1, 0, 1); jump: A was just pressed; held: A is down */
static void update_john(struct john* j, short dx, short dy, short jump, short held)
{
	short x = PX(j->x), y = PX(j->y);
	short cx = x + CENTRE;
	short feet = y + HB_B;
	short was_climbing = j->climbing;

	/* Onto a ladder: up from in front of one, or down from the top of one */
	if (!j->climbing && !dx &&
	    ((dy < 0 && ladder_at(cx, feet - 1)) || (dy > 0 && ladder_at(cx, feet))))
	{
		short mid = ladder_middle(cx, dy < 0 ? feet - 1 : feet);
		if (cx - mid < 8 && mid - cx < 8)
		{
			j->climbing = 1;
			j->x = FX(mid - CENTRE);
			j->vx = 0;
		}
	}
	/* and off it by walking away, or jumping */
	if (j->climbing && (dx || jump))
		j->climbing = 0;

	/* Down on the ground, not at a ladder: he ducks, and waddles along
	 * slower */
	j->ducking = !j->climbing && j->on_ground && dy > 0 && !jump &&
		     !ladder_at(cx, feet - 1) && !ladder_at(cx, feet);

	if (j->climbing)
	{
		x = PX(j->x);
		cx = x + CENTRE;
		j->vx = 0;
		j->vy = dy * CLIMB_SPEED;
		/* no higher than the top of the ladder */
		if (dy < 0 && !ladder_at(cx, feet - 2))
			j->vy = 0;
		move_y(j);
		y = PX(j->y);
		feet = y + HB_B;
		/* at the bottom: standing on the floor */
		if (dy > 0 && !ladder_at(cx, feet) && ground_under(j, x, y))
			j->climbing = 0;
		j->on_ground = 0;
		return;
	}

	/* just off a ladder at the bottom, his feet can be in its floor */
	{
		short s;
		for (s = 0; s <= 8 && box_hits(j, x, y - s, 0); s++)
			;
		if (s && s <= 8)
			j->y = FX(y - s);
	}

	if (jump && (j->on_ground || was_climbing))
	{
		j->vy = -JUMP_SPEED;
		j->on_ground = 0;
	}
	else if (!held && j->vy < -JUMP_CUT)
		j->vy = -JUMP_CUT;

	j->vx = approach(j->vx, dx * (j->ducking ? DUCK_SPEED : MAX_SPEED));
	if (j->vx)
		move_x(j);

	/* With a ladder at his middle he holds on: he can walk off it sideways
	 * (or across the top of one) without falling through. Jumping up past
	 * one, he doesn't. */
	x = PX(j->x);
	y = PX(j->y);
	if (j->vy >= 0 && ladder_at(x + CENTRE, y + HB_B - 1))
	{
		j->vy = 0;
		j->on_ground = 1;
		return;
	}

	j->vy += GRAVITY;
	if (j->vy > MAX_FALL)
		j->vy = MAX_FALL;
	if (j->on_ground && j->vy > 0)
	{
		/* walking down a slope or a step: keep his feet on the ground */
		short s;
		x = PX(j->x);
		y = PX(j->y);
		for (s = 0; s <= STEP_UP && !ground_under(j, x, y + s); s++)
			;
		if (s && s <= STEP_UP)
		{
			j->y = FX(y + s);
			j->vy = 0;
		}
	}
	move_y(j);
	j->on_ground = ground_under(j, PX(j->x), PX(j->y));
	if (j->on_ground && j->vy > 0)
		j->vy = 0;
}

/* John starts where the map's 'john' object is (level.h) */
void john_start(void)
{
	john.x = FX(JOHN_START_X);
	john.y = FX(JOHN_START_FEET - JOHN_H);
	john.vx = john.vy = 0;
	john.on_ground = john.climbing = john.ducking = 0;
}

/*
 * John's animations played by time: each frame for its john_ticks. anim is
 * the one playing (its first frame), -1 for none: a new one starts from
 * its first frame. Past the last frame it goes on from frame 'loop'.
 */
static short anim = -1, anim_k, anim_time;

static short animate(short first, short n, short loop)
{
	if (anim != first)
	{
		anim = first;
		anim_k = anim_time = 0;
	}
	else if (++anim_time >= me->ticks[first + anim_k] * ANIM_TICK)
	{
		anim_time = 0;
		if (++anim_k >= n)
			anim_k = loop;
	}
	return first + anim_k;
}

/* The view's left edge and top: John in the middle, up to the edges of the
 * level */
static short camera_x(void)
{
	return clamp(PX(john.x) + JOHN_W / 2 - SCREEN_W / 2, 0, LEVEL_PX_W - SCREEN_W);
}

static short camera_y(void)
{
	return clamp(PX(john.y) + JOHN_H / 2 - SCREEN_H / 2, 0, LEVEL_PX_H - SCREEN_H);
}

/* The level's colours at level/FADE_FULL of their brightness */
static void level_palettes(short level)
{
	/* Colour 0 is see-through in both layers, so the screen background
	 * shows there: make it the same colour */
	__out(0x5d22, colour_dim(tiles_palette[0], level));
	load_palette_dim(tiles_palette, 0, 16, level);
	load_palette_dim(me->palette, PAL_JOHN * 16, 32, level);
	load_palette_dim(me->bright, PAL_JOHN_BRIGHT * 16, 32, level);
	load_palette_dim(kakadu_palette, PAL_KAKADU * 16, 32, level);
}

/* Small rather than fast (the applet is nearly full): the work each frame is
 * in the functions it calls */
__attribute__((minsize)) short applet_main(short player)
{
	short facing_left = 0;
	short walk = 0, walked = 0;
	short climbed = 0, climb = 0;		/* the same for climbing */
	unsigned short prev_keys = 0;
	short reload = 0;
	short fade = 0;			/* frames into the fade in */
	short cam_x = 0, cam_y = 0;
	short clearing = 0;		/* frames since the stage was cleared: 0, not yet */
	short dying = 0;		/* out of hearts: he falls off the screen */

	me = &looks[player];

	level_palettes(0);		/* black, to fade in from */
	/* the tiles: the intro screen's are where they go */
	flash_copy(TILES_FLASH0, TILESET0, TILES_WORDS0);
	flash_copy(TILES_FLASH1, TILESET1, TILES_WORDS1);

	flash_copy(KAKADU_FLASH, KAKADU_RAM, KAKADU_WORDS);
#if KAKADU_VWORDS
	/* the frames that don't fit there: after the tiles, copied above */
	flash_copy(KAKADU_VFLASH, KAKADU_VRAM, KAKADU_VWORDS);
#endif
	john_start();
	actors_start();
	follow_camera(camera_x(), camera_y());	/* the first window, before John moves */

	while (1)
	{
		unsigned short keys;
		short dx = 0, dy = 0, x, y, frame;
		short hurting;

		keys = __in(0x1001);
#if STAGE_CLEAR_X
		if (clearing)
			keys = 0;	/* he runs on his own */
#endif
		if (dying)
			keys = 0;
		if (keys & KEY_LEFT)
			dx--;
		if (keys & KEY_RIGHT)
			dx++;
		if (keys & KEY_UP)
			dy--;
		if (keys & KEY_DOWN)
			dy++;
#if STAGE_CLEAR_X
		if (clearing)
		{
			/* off the screen and on, through the edge of the level:
			 * the ground is flat to there */
			clearing++;
			dx = 1;
			john.vx = MAX_SPEED;
			john.x += MAX_SPEED;
		}
		else
#endif
		if (dying)
		{
			/* through the floor, and off the bottom of the screen */
			john.vy += GRAVITY;
			john.y += john.vy;
		}
		else
		update_john(&john, dx, dy, (keys & KEY_B) && !(prev_keys & KEY_B), (keys & KEY_B) != 0);
#if STAGE_CLEAR_X
		/* at the end of the stage, on the ground */
		if (!clearing && john.on_ground && PX(john.x) + CENTRE >= STAGE_CLEAR_X * 16)
		{
			clearing = 1;
			john.ducking = 0;
			hurt = star = 0;
		}
#endif

		/* the surface's music or the underground's, by where his feet are,
		 * or the death music (music_start() lets the one playing play on) */
#if SONG_CYCLE
		/* or the surface's songs, each once in turn, wherever he is */
		if (dying)
			music_start(SONG_DEATH);
		else
			music_cycle(SONG_SURFACE, SONG_CYCLE, 1);
#elif UNDERGROUND_Y
		music_start(dying ? SONG_DEATH : PX(john.y) + JOHN_H > UNDERGROUND_Y * 16 ? SONG_UNDERGROUND : SONG_SURFACE);
#else
		music_start(dying ? SONG_DEATH : SONG_SURFACE);
#endif

		/* the view follows John, up to the edges of the level, and the
		 * map window follows the view, before anything else moves; once
		 * the stage is cleared, or he is dying, it stays */
		x = PX(john.x);
		y = PX(john.y);
		if (!clearing && !dying)
		{
			cam_x = camera_x();
			cam_y = camera_y();
		}
		follow_camera(cam_x, cam_y);

		/* off the screen: the end of the level (the score for the
		 * tally or the game over screen) */
		if ((clearing && x - cam_x >= SCREEN_W + CLEAR_AFTER) || (dying && y - cam_y >= SCREEN_H))
		{
			last_score = score;
			blank();
			return dying ? APPLET_DIED : APPLET_CLEARED;
		}

		if (reload)
			reload--;
		/* A held fires every SHOT_GAP frames, whatever else he's doing
		 * (jumping, climbing, ducking) */
		if ((keys & KEY_A) && !reload)
		{
			/* from his gun, a little below the middle of him */
			short gx = PX(john.x) + (facing_left ? 2 : JOHN_W - 2);
			actors_shoot(gx, PX(john.y) + (john.ducking ? 31 : 25), facing_left ? -1 : 1);
			reload = SHOT_GAP;
		}
		prev_keys = keys;
		/* the enemies stop when the stage is cleared, or he is dying */
		if (!clearing && !dying && !actors_update(cam_x, cam_y))
		{
			/* out of hearts: a hop, then he falls */
			dying = 1;
			john.vy = -64;
		}

		if (dx < 0)
			facing_left = 1;
		if (dx > 0)
			facing_left = 0;

		/* walking and climbing keep pace with how far he goes; the rest
		 * play by time */
		hurting = me->hurt_n && (dying || hurt > HURT_TIME - HURT_SHOW);
		if (hurting)
			frame = animate(me->hurt, me->hurt_n, me->hurt_loop);	/* round, as the sprite file says */
		else if (john.climbing)
		{
			climbed += abs16(john.vy);
			while (climbed >= FX(CLIMB_STEP_PX))
			{
				climbed -= FX(CLIMB_STEP_PX);
				climb = (climb + 1) % me->climb_n;
			}
			frame = me->climb + climb;	/* still while he holds on */
			anim = -1;
		}
		else if (john.ducking && john.vx)
		{
			/* waddling: the last two frames of ducking, by how far */
			walked += abs16(john.vx);
			while (walked >= FX(DUCK_STEP_PX))
			{
				walked -= FX(DUCK_STEP_PX);
				walk ^= 1;
			}
			frame = me->duck + me->duck_n - 2 + (walk & 1);
			anim = -1;
		}
		else if (john.on_ground && john.vx)
		{
			walked += abs16(john.vx);
			while (walked >= FX(STEP_PX))
			{
				walked -= FX(STEP_PX);
				walk = (walk + 1) % me->walk_n;
			}
			frame = me->walk + walk;
			anim = -1;
		}
		else
		{
			walked = 0;
			if (john.ducking)	/* down, and still: the second frame */
				frame = animate(me->duck, me->duck_n - 1, me->duck_n - 2);
			else if (!john.on_ground)	/* jumping or falling */
				frame = animate(me->jump, me->jump_n, me->jump_n - 1);
			else
				frame = animate(me->still, me->still_n, 0);
		}
		if (facing_left)
			frame += me->left;
		show_frame(frame);

		set_camera(cam_x, cam_y);

		sprites_begin();
		actors_draw(cam_x, cam_y);
		/* blinking after he's hurt (but not while it shows); flashing with a
		 * star. A taller player's feet where John's are */
		if ((!(hurt & 4) || hurting) && x - cam_x < SCREEN_W)
			sprite_raw(SPRITE_RAM + pending * SLOT_WORDS, x - cam_x, y - cam_y - (me->h - JOHN_H), JOHN_W, me->h,
				   star && (star > 120 || (star & 8)) && (star & 4) ? PAL_JOHN_BRIGHT : PAL_JOHN);
		hud_draw();
#if STAGE_CLEAR_X
		if (clearing & 16)
		{
			sprite_frame(K_BANNER, SCREEN_W / 2, 92, PAL_KAKADU);
			sprite_frame(K_BANNER + 1, SCREEN_W / 2, 116, PAL_KAKADU);
		}
#endif

		if (fade <= FADE_IN)
		{
			fade_level = FADE_FULL * fade / FADE_IN;
			fade++;
		}
		show();
	}
}
