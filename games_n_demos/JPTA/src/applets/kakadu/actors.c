/*
 * actors.c: the enemies and power ups (sprites/kakadu_sheet.xml), the score
 * and John's hearts.
 *
 *   wombats    walk along a floor, turning at walls and edges
 *   radioactive wombats
 *              fly back and forth, and after John when he's near; over
 *              him, they drop poo, which lands as a mushroom cloud
 *   cockatoos  fly back and forth, bobbing
 *   coins      10 points
 *   hearts     a heart back (50 points if he has them all)
 *   stars      ten seconds when enemies can't hurt him and he beats them
 *              by touching them
 *
 * John beats an enemy by landing on it (and bounces off), or with his 10%
 * GST ray; otherwise it costs him a heart. With none left the level ends
 * (kakadu.c), and the loader starts it again.
 *
 * Where they are is in the map (its 'actors' objects), and in flash
 * (gen-assets.py, level.h), in chunks of the map. Only the part of the map
 * around the screen is in memory (kakadu.c): as it moves, those in it are
 * read from flash and come (actors_window()), and those that have gone
 * out of it go, to come back to where they started when it comes back to
 * them. Those beaten or picked up are taken, a bit each, and don't come
 * back. Off the screen they sleep, and those that stand on a floor are
 * put there when they first come near it.
 */

#include "jpta.h"
#include "kakadu.h"
#include "music.h"

struct john john;
unsigned short score;
short health;
short hurt;
short star;

enum { A_NONE, A_FLYER, A_WOMBAT, A_BIRD, A_COIN, A_HEART, A_STAR, A_PUFF, A_SHOT, A_HIT, A_POO, A_BLAST };

#define IS_ENEMY(t)	((t) == A_FLYER || (t) == A_WOMBAT || (t) == A_BIRD)

/*
 * Positions are 1/16 pixels: x is the middle; y is the feet for wombats,
 * the middle for everything else.
 */
struct actor {
	short type;
	fx_t x, y;
	short vx, vy;
	short dir;		/* -1 left, 1 right */
	short t;		/* frames: animation, and waiting */
	fx_t x0, x1, y0;	/* fliers: where they fly */
	short placed;		/* on its floor yet (or a flier) */
	short spawn;		/* the spawn it came from, or -1 */
};

/*
 * Where things start (level.h), in the level's tiles: col, row. Walkers and
 * power ups drop from there to the floor below; fliers fly from col to
 * 'to'.
 */
struct spawn {
	short type;
	short col, row, to;
};

#define MAX_ACTORS	56	/* at once: those from the map, puffs, shots and poo */

#define WORD_ADDR(p)	((unsigned short)(p) >> 1)

static unsigned short taken[(N_SPAWNS + 15) / 16];	/* a bit a spawn */
static struct spawn near[3 * SPAWN_CHUNK_MAX];		/* a row of the window's chunks */
static struct actor actors[MAX_ACTORS];

/* Collision boxes, from the actor's x, y in pixels: left, top, right, bottom */
struct box {
	short l, t, r, b;
};

static const struct box boxes[] = {
	[A_FLYER]  = { -16, -16, 16, 14 },
	[A_WOMBAT] = { -20, -26, 20, 0 },
	[A_BIRD]   = { -12, -9, 12, 9 },
	[A_COIN]   = { -7, -7, 7, 7 },
	[A_HEART]  = { -7, -7, 7, 7 },
	[A_STAR]   = { -9, -9, 9, 9 },
	[A_SHOT]   = { -4, -4, 4, 4 },
	[A_POO]    = { -4, -3, 4, 3 },
	[A_BLAST]  = { -14, -24, 14, 0 },	/* from its feet */
};

#define GRAVITY		4
#define MAX_FALL	64
#define FLY_SPEED	10	/* radioactive wombats, 1/16 pixel a frame */
#define NEAR		128	/* and they come after John from this close */
#define SHOT_SPEED	64
#define SHOT_LIFE	45	/* frames */
#define MAX_SHOTS	3
#define STAR_TIME	600
#define HURT_TIME	90
#define PUFF_TIME	(K_PUFF_FRAMES * 4)	/* frames a puff shows */
#define HIT_TIME	(K_HIT_FRAMES * 2)	/* and a shot hitting something */
#define BLAST_TIME	(K_BLAST_FRAMES * 4)	/* and a mushroom cloud */
#define BLAST_HURTS	(5 * 4)			/* while it rises: its first 5 frames */
#define POO_GAP		63	/* a radioactive wombat drops poo at most every 64 frames */
#define POO_NEAR	24	/* when John is below it, this near across */

static short abs16(short v)
{
	return v < 0 ? -v : v;
}

static struct actor* new_actor(short type, fx_t x, fx_t y)
{
	short i;
	for (i = 0; i < MAX_ACTORS; i++)
		if (actors[i].type == A_NONE)
		{
			struct actor* a = &actors[i];
			a->type = type;
			a->x = x;
			a->y = y;
			a->placed = 1;
			a->vx = a->vy = 0;
			a->dir = 1;
			a->t = 0;
			a->spawn = -1;
			return a;
		}
	return 0;
}

static void puff(fx_t x, fx_t y)
{
	new_actor(A_PUFF, x, y);
}

/* The floor under pixel x, y: the first solid row at or below y */
static short floor_below(short x, short y)
{
	while (y < LEVEL_PX_H - 1 && !solid(x - 4, y, x + 4, y))
		y++;
	return y;
}

void actors_start(void)
{
	short i;

	for (i = 0; i < MAX_ACTORS; i++)
		actors[i].type = A_NONE;
	score = 0;
	health = MAX_HEALTH;
	hurt = star = 0;
}

/* Is spawn n out now? */
static short out(short n)
{
	short i;

	for (i = 0; i < MAX_ACTORS; i++)
		if (actors[i].type != A_NONE && actors[i].spawn == n)
			return 1;
	return 0;
}

static void bring(const struct spawn* s, short n)
{
	struct actor* a = new_actor(s->type, FX(s->col * 16 + 8), FX(s->row * 16 + 8));

	if (!a)
		return;			/* no room: when the window next moves */
	a->spawn = n;
	if (s->type != A_BIRD && s->type != A_FLYER)
		a->placed = 0;		/* dropped to its floor later */
	else
	{
		a->x0 = FX(s->col * 16);
		a->x1 = FX(s->to * 16);
		a->y0 = a->y;
		a->vx = s->type == A_BIRD ? 16 : FLY_SPEED;
	}
	a->t = n * 7;		/* so they don't all move together */
}

void actors_window(short col, short row)
{
	short x0 = col * 16, y0 = row * 16;
	short x1 = x0 + WIN_W * 16, y1 = y0 + WIN_H * 16;
	short c0 = col / SPAWN_CHUNK, c1 = (col + WIN_W - 1) / SPAWN_CHUNK;
	short i, cr;

	/* those gone out of it go */
	for (i = 0; i < MAX_ACTORS; i++)
	{
		struct actor* a = &actors[i];
		short x = PX(a->x), y = PX(a->y);

		if (x < x0 || x >= x1 || y < y0 || y >= y1)
			a->type = A_NONE;
	}
	/* and those in it come, a row of its chunks at a time */
	for (cr = row / SPAWN_CHUNK; cr <= (row + WIN_H - 1) / SPAWN_CHUNK; cr++)
	{
		unsigned short idx[4];	/* the first in each chunk, and after them */
		short n;

		flash_copy(SPAWN_INDEX_FLASH + cr * SPAWN_CHUNKS_W + c0, WORD_ADDR(idx), c1 - c0 + 2);
		n = idx[c1 - c0 + 1] - idx[0];
		if (!n)
			continue;
		flash_copy(SPAWN_FLASH + (unsigned long)idx[0] * SPAWN_WORDS, WORD_ADDR(near), n * SPAWN_WORDS);
		for (i = 0; i < n; i++)
		{
			const struct spawn* s = &near[i];
			short k = idx[0] + i;

			if (s->col < col || s->col >= col + WIN_W || s->row < row || s->row >= row + WIN_H)
				continue;
			if (((taken[k >> 4] >> (k & 15)) & 1) || out(k))
				continue;
			bring(s, k);
		}
	}
}

/*
 * Movement
 */

static void walk_wombat(struct actor* a)
{
	short x = PX(a->x), y = PX(a->y);
	short front = x + a->dir * 22;

	/* falling, if there's nothing under it: a pixel at a time, to land */
	if (!solid(x - 10, y, x + 10, y))
	{
		short to;
		a->vy += GRAVITY;
		if (a->vy > MAX_FALL)
			a->vy = MAX_FALL;
		to = PX(a->y + a->vy);
		while (y < to && !solid(x - 10, y, x + 10, y))
			y++;
		if (solid(x - 10, y, x + 10, y))
		{
			a->y = FX(y);
			a->vy = 0;
		}
		else
			a->y += a->vy;
		if (PX(a->y) >= LEVEL_PX_H)
			a->type = A_NONE;
		return;
	}
	/* turn at a wall, or at the edge of the floor */
	if (solid(front, y - 24, front, y - 6) || !solid(front, y, front, y + 3))
		a->dir = -a->dir;
	else if (a->t & 1)
		a->x += FX(a->dir);
}

/* Up and down, about 10 pixels: a sine, a sixteenth of a turn a step */
static const signed char bob[16] = { 0, 4, 7, 9, 10, 9, 7, 4, 0, -4, -7, -9, -10, -9, -7, -4 };

/* Radioactive wombats: back and forth, bobbing, until John comes near;
 * then after him, but not through walls */
static void fly_flyer(struct actor* a)
{
	short x = PX(a->x), y = PX(a->y);
	short jx = PX(john.x) + JOHN_W / 2, jy = PX(john.y) + JOHN_H / 2;
	const struct box* b = &boxes[A_FLYER];
	short dx = 0, dy = 0;

	if (abs16(jx - x) < NEAR && abs16(jy - y) < NEAR)
	{
		dx = jx < x - 4 ? -FLY_SPEED : jx > x + 4 ? FLY_SPEED : 0;
		dy = jy < y - 4 ? -FLY_SPEED : jy > y + 4 ? FLY_SPEED : 0;
		a->y0 = a->y;		/* bob from here when it gives up */
		if (dx)
			a->dir = dx > 0 ? 1 : -1;
	}
	else
	{
		if (a->x <= a->x0)
			a->vx = FLY_SPEED;
		if (a->x >= a->x1)
			a->vx = -FLY_SPEED;
		dx = a->vx;
		dy = (short)(a->y0 + FX(bob[(a->t >> 3) & 15]) / 2 - a->y);
		a->dir = dx > 0 ? 1 : -1;
	}
	/* each way only if it doesn't fly into the level */
	if (dx && !solid(PX(a->x + dx) + b->l, y + b->t, PX(a->x + dx) + b->r, y + b->b))
		a->x += dx;
	else if (dx && !(abs16(jx - x) < NEAR))
		a->vx = -a->vx;
	x = PX(a->x);
	if (dy && !solid(x + b->l, PX(a->y + dy) + b->t, x + b->r, PX(a->y + dy) + b->b))
		a->y += dy;

	/* over John: poo, from its back end */
	if (!(a->t & POO_GAP) && abs16(jx - x) < POO_NEAR && jy > y)
		new_actor(A_POO, a->x - FX(a->dir * 16), a->y + FX(8));
}

/* Poo falls, and lands as a mushroom cloud, standing on the floor */
static void fall_poo(struct actor* a)
{
	short x = PX(a->x), y;

	a->vy += GRAVITY;
	if (a->vy > MAX_FALL)
		a->vy = MAX_FALL;
	a->y += a->vy;
	y = PX(a->y);
	if (y >= LEVEL_PX_H)
		a->type = A_NONE;
	else if (solid(x - 2, y + 3, x + 2, y + 3))
	{
		a->type = A_BLAST;
		a->y = FX(floor_below(x, y - 3));
		a->t = 0;
	}
}

static void fly_bird(struct actor* a)
{
	a->x += a->vx;
	if (a->x <= a->x0)
		a->vx = 16;
	if (a->x >= a->x1)
		a->vx = -16;
	a->dir = a->vx > 0 ? 1 : -1;
	a->y = a->y0 + FX(bob[(a->t >> 2) & 15]);
}

/*
 * Meeting John
 */

static void john_box(struct box* b)
{
	short x = PX(john.x), y = PX(john.y);
	b->l = x + HB_L;
	b->r = x + HB_R - 1;
	b->t = y + HB_T;
	b->b = y + HB_B - 1;
}

static short touching(const struct box* j, const struct actor* a)
{
	const struct box* r = &boxes[a->type];
	short x = PX(a->x), y = PX(a->y);
	return j->r >= x + r->l && j->l <= x + r->r && j->b >= y + r->t && j->t <= y + r->b;
}

static void beaten(struct actor* a, short points)
{
	const struct box* r = &boxes[a->type];
	puff(a->x, a->y + FX((r->t + r->b) / 2));
	if (a->spawn >= 0)
		taken[a->spawn >> 4] |= 1 << (a->spawn & 15);	/* for good */
	a->type = A_NONE;
	score += points;
}

static void hurt_john(const struct actor* a)
{
	short jx = PX(john.x) + JOHN_W / 2;

	health--;
	hurt = HURT_TIME;
	john.climbing = 0;
	john.vy = -48;
	john.vx = jx < PX(a->x) ? -48 : 48;	/* knocked away */
}

static void meet_john(struct actor* a)
{
	struct box j;

	john_box(&j);
	if (!touching(&j, a))
		return;
	switch (a->type)
	{
	case A_FLYER:
	case A_WOMBAT:
	case A_BIRD:
		if (star)
			beaten(a, 200);
		else if (john.vy > 0 && j.b <= PX(a->y) + boxes[a->type].t + 10)
		{
			/* landed on it */
			beaten(a, 100);
			john.vy = -80;
		}
		else if (!hurt)
			hurt_john(a);
		break;
	case A_COIN:
		beaten(a, 10);
		break;
	case A_HEART:
		if (health < MAX_HEALTH)
		{
			health++;
			beaten(a, 0);
		}
		else
			beaten(a, 50);
		break;
	case A_STAR:
		star = STAR_TIME;
		beaten(a, 50);
		break;
	case A_POO:
		if (star)
			a->type = A_NONE;
		else if (!hurt)
			hurt_john(a);
		break;
	case A_BLAST:
		if (!star && !hurt && a->t < BLAST_HURTS)
			hurt_john(a);
		break;
	}
}

/*
 * John's 10% GST ray
 */

void actors_shoot(short x, short y, short dir)
{
	short i, n = 0;
	struct actor* a;

	for (i = 0; i < MAX_ACTORS; i++)
		if (actors[i].type == A_SHOT)
			n++;
	if (n >= MAX_SHOTS)
		return;
	a = new_actor(A_SHOT, FX(x), FX(y));
	if (a)
	{
		a->vx = dir * SHOT_SPEED;
		a->dir = dir;
	}
}

static void move_shot(struct actor* s)
{
	short i, x, y;

	s->x += s->vx;
	x = PX(s->x);
	y = PX(s->y);
	if (s->t > SHOT_LIFE || solid(x - 2, y - 2, x + 2, y + 2))
	{
		s->type = A_HIT;
		s->t = 0;
		return;
	}
	for (i = 0; i < MAX_ACTORS; i++)
	{
		struct actor* e = &actors[i];
		const struct box* b = &boxes[e->type];
		short ex = PX(e->x), ey = PX(e->y);
		if (!IS_ENEMY(e->type))
			continue;
		if (x + 4 >= ex + b->l && x - 4 <= ex + b->r && y + 4 >= ey + b->t && y - 4 <= ey + b->b)
		{
			beaten(e, 100);
			s->type = A_HIT;
			s->t = 0;
			return;
		}
	}
}

/* Near enough the screen to move: on it, give or take half a sprite */
#define AWAKE_MARGIN	32

static short awake(const struct actor* a, short cam_x, short cam_y)
{
	short x = PX(a->x) - cam_x, y = PX(a->y) - cam_y;
	return x >= -AWAKE_MARGIN && x < SCREEN_W + AWAKE_MARGIN &&
	       y >= -AWAKE_MARGIN - 16 && y < SCREEN_H + AWAKE_MARGIN + 16;
}

/* Down from its spawn point to the floor under it, now that the map there
 * is in memory */
static void place(struct actor* a)
{
	short x = PX(a->x);
	short y = floor_below(x, PX(a->y));

	if (a->type >= A_COIN)
		y -= 14;		/* power ups float over the floor */
	a->y = FX(y);
	a->placed = 1;
}

short actors_update(short cam_x, short cam_y)
{
	short i;

	if (hurt)
		hurt--;
	if (star)
		star--;
	for (i = 0; i < MAX_ACTORS; i++)
	{
		struct actor* a = &actors[i];
		if (a->type == A_NONE)
			continue;
		/* John's shots and the puffs play out wherever they are */
		if (a->type < A_PUFF)
		{
			/* across, it's in the screen's columns; down, it may be
			 * above or below them, and the whole height is in memory */
			if (!a->placed && PX(a->x) - cam_x >= -AWAKE_MARGIN &&
			    PX(a->x) - cam_x < SCREEN_W + AWAKE_MARGIN)
				place(a);
			if (!a->placed || !awake(a, cam_x, cam_y))
				continue;
		}
		a->t++;
		switch (a->type)
		{
		case A_FLYER:
			fly_flyer(a);
			break;
		case A_WOMBAT:
			walk_wombat(a);
			break;
		case A_BIRD:
			fly_bird(a);
			break;
		case A_PUFF:
			if (a->t >= PUFF_TIME)
				a->type = A_NONE;
			continue;
		case A_SHOT:
			move_shot(a);
			continue;
		case A_HIT:
			if (a->t >= HIT_TIME)
				a->type = A_NONE;
			continue;
		case A_POO:
			fall_poo(a);
			break;
		case A_BLAST:
			if (a->t >= BLAST_TIME)
			{
				a->type = A_NONE;
				continue;
			}
			break;
		}
		if (a->type != A_NONE)
			meet_john(a);
	}
	return health > 0;
}

/*
 * Drawing
 */

static short frame_of(const struct actor* a)
{
	short right = a->dir > 0;

	switch (a->type)
	{
	case A_FLYER:
		return (right ? K_FLYER_R : K_FLYER_L) + (a->t >> 3) % K_FLYER_R_FRAMES;
	case A_SHOT:
		return K_SHOT + (a->t >> 1) % K_SHOT_FRAMES;
	case A_HIT:
		return K_HIT + (a->t >> 1);
	case A_WOMBAT:
		return (right ? K_WOMBAT_R : K_WOMBAT_L) + (a->t >> 4) % K_WOMBAT_R_FRAMES;
	case A_BIRD:
		return (right ? K_BIRD_R : K_BIRD_L) + (a->t / 6) % K_BIRD_R_FRAMES;
	case A_COIN:
		return K_COIN + (a->t / 4) % K_COIN_FRAMES;
	case A_HEART:
		return K_HEART + (a->t / 6) % K_HEART_FRAMES;
	case A_STAR:
		return K_STAR + (a->t / 6) % K_STAR_FRAMES;
	case A_POO:
		return K_POO + (a->t >> 2) % K_POO_FRAMES;
	case A_BLAST:
		return K_BLAST + (a->t >> 2);
	default:
		return K_PUFF + (a->t >> 2);
	}
}

void actors_draw(short cam_x, short cam_y)
{
	short i;

	for (i = 0; i < MAX_ACTORS; i++)
	{
		const struct actor* a = &actors[i];
		short f, x, y;
		const struct kframe* k;

		if (a->type == A_NONE || !a->placed)
			continue;
		f = frame_of(a);
		k = &kframes[f];
		x = PX(a->x) - cam_x;		/* the anchor: wombats' and clouds' feet */
		y = PX(a->y) - cam_y;
		if (x + k->x + k->w <= -24 || x + k->x >= SCREEN_W || y + k->y + k->h <= 0 || y + k->y >= SCREEN_H)
			continue;
		sprite_frame(f, x, y, PAL_KAKADU);
	}
}

/* Hearts at the top left, the score at the top right */
void hud_draw(void)
{
	short i, x;
	unsigned short s = score;

	for (i = 0; i < health; i++)
		sprite_frame(K_HUD_HEART, 6 + i * (K_HUD_HEART_W + 1), 6, PAL_KAKADU);
	x = SCREEN_W - 6 - K_DIGIT_W;
	for (i = 0; i < 5; i++)
	{
		sprite_frame(K_DIGIT + s % 10, x, 6, PAL_KAKADU);
		s /= 10;
		x -= K_DIGIT_W;
	}
}
