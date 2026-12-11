/*
 * actors.c: the enemies, the power ups (sprites/kakadu_sheet.xml), the score
 * and John's hearts.
 *
 * The enemies are the XMLs in assets/enemies, made with tools/enemyed: a sprite
 * and two C functions, setup() and loop(), compiled for slurm16 and run
 * here in a virtual slurm16 (common/enemyvm, include/enemyvm.h), each enemy
 * with its own RAM (struct enemyed, then its statics and stack). Each frame
 * this does for each one what include/enemyed.h says: sets its inputs, runs
 * its loop(), stops it at the level's solids, animates it, takes it away
 * when its state is ENEMYED_GONE and fires its bullet (another enemy) when
 * it's ENEMYED_SHOOT. They are:
 *
 *   wombats    walk along, turning at walls; drop poo when John is below
 *   poo        falls, and lands as a mushroom cloud
 *   cockatoos  fly back and forth, and at John when he's near
 *
 * Their scripts' sounds (enemyed_sound(): a wombat's fart as it drops its
 * poo, the poo's explosion, a cockatoo's squawk as it comes for John) are
 * the sound effects of song.h, played over the music (sfx_play(),
 * music.h); so are a coin's clink and a heart's beat when John gets them,
 * his "Ow!" when he's hurt, the "pew" of his GST ray and the "zhut" of
 * an enemy beaten.
 *
 * Touching one costs John a heart. He hits one (ENEMYED_HIT, in its next
 * loop) by landing on it (and bounces off), with his 10% GST ray, or by
 * touching it while he has a star; what it does then is up to its script.
 * One that goes (ENEMYED_GONE) in the loop it was hit in, or that goes
 * with ENEMYED_BEATEN (after a death it plays), is beaten: 100
 * points, 200 with a star. The wombats and cockatoos beaten, and the coins
 * got, are counted in tally[] (jpta.h), for the tally screen.
 *
 * The power ups:
 *
 *   coins      10 points
 *   hearts     a heart back (50 points if he has them all)
 *   stars      ten seconds when enemies can't hurt him and he beats them
 *              by touching them
 *
 * And the spikes, on the floors of the caves: touching their points costs
 * him a heart (not while he has a star). They stay.
 *
 * With no hearts left the level ends (kakadu.c), and the loader starts it
 * again.
 *
 * Banks (a level whose enemies header defines KBANKS): enemies too big for
 * all their frames to be in memory at once share it, a bank at a time
 * (gen-assets.py's LEVEL_SPRITES says which). The level starts with bank
 * 0's; an enemy of another bank comes only when none of the bank in memory
 * is about, and its bank's frames are copied in first. So in Middle
 * Australia drunks and shoppers don't meet: put them apart in the map.
 *
 * Coins (a level whose enemies header defines ENEMY_COINS): a beaten enemy
 * throws out enemy_coins[its type] coins, which bounce and come to rest
 * where they land, to be picked up.
 *
 * Where they are is in the map (its 'actors' objects), and in flash
 * (gen-assets.py, level.h), in chunks of the map. Only the part of the map
 * around the screen is in memory (kakadu.c): as it moves, those in it are
 * read from flash and come (actors_window()), and those that have gone
 * out of it go, to come back to where they started when it comes back to
 * them. Those beaten or picked up are taken, a bit each, and don't come
 * back. Off the screen they sleep; power ups are put on the floor under
 * them when they first come near it.
 */

#include <game_io.h>
#include "jpta.h"
#include SPRITES_HEADER
#include "music.h"
#include "enemyed.h"
#include "enemyvm.h"
#include ENEMIES_HEADER

struct john john;
unsigned short score;
short health;
short hurt;
short star;

/* The power ups' types are their spawns' (gen-assets.py) */
enum { A_NONE, A_COIN, A_HEART, A_STAR, A_SPIKE, A_PUFF, A_SHOT, A_HIT };

/*
 * The power ups, the spikes, John's shots and the puffs. Positions are 1/16
 * pixels, their middle (a spike's: the middle of its bottom, on the floor).
 */
struct actor {
	short type;
	fx_t x, y;
	short vx;
	short t;		/* frames: animation, and waiting */
	short placed;		/* on its floor yet */
	short spawn;		/* the spawn it came from, or -1 */
#ifdef ENEMY_COINS
	short vy;		/* a coin thrown out of an enemy, flying */
#endif
};

/*
 * An enemy: its scripts' RAM (struct enemyed first), and what the game
 * keeps of it
 */
struct enemy {
	const struct enemy_type* type;	/* 0: the slot is free */
	short spawn;		/* the spawn it came from, or -1 (a bullet) */
	short anim, fi, tick;	/* the animation showing, its frame, and frames it has shown */
	unsigned short flags;	/* ENEMYED_ON_GROUND ... for its next loop */
	unsigned short ticks;	/* loops since setup */
	short hit;		/* John hit it: ENEMYED_HIT in its next loop */
	uint16_t ram[ENEMY_RAM_WORDS];
};

#define ES(e)		((struct enemyed*)(e)->ram)

/*
 * Where things start (level.h), in pixels: a power up's middle (it drops
 * to the floor), an enemy's feet. Types A_COIN ..., or ENEMY_SPAWN + its
 * number in enemy_types.
 */
struct spawn {
	short type;
	short x, y;
};

#define MAX_ACTORS	48	/* at once: power ups from the map, puffs and shots */

#define WORD_ADDR(p)	((unsigned short)(p) >> 1)

static unsigned short taken[(N_SPAWNS + 15) / 16];	/* a bit a spawn */
static struct spawn near[3 * SPAWN_CHUNK_MAX];		/* a row of the window's chunks */
static struct actor actors[MAX_ACTORS];
static struct enemy enemies[ENEMY_SLOTS];
#ifdef KBANKS
static short bank;		/* the bank whose frames are in memory */
#endif

/* Collision boxes, from the actor's x, y in pixels: left, top, right, bottom */
struct box {
	short l, t, r, b;
};

/* The middle of a and b, pixels: not (a + b) / 2, which overflows a short
 * past x 16383 (Middle Australia is 32768 pixels across) */
#define MID(a, b)	((a) + (((b) - (a)) >> 1))

static const struct box boxes[] = {
	[A_COIN]   = { -7, -7, 7, 7 },
	[A_HEART]  = { -7, -7, 7, 7 },
	[A_STAR]   = { -9, -9, 9, 9 },
	[A_SPIKE]  = { -13, -14, 13, -1 },	/* its points */
	[A_SHOT]   = { -4, -4, 4, 4 },
};

#define GRAVITY		4	/* the enemies', 1/16 pixel a frame per frame */
#define SHOT_SPEED	64
#define SHOT_LIFE	45	/* frames */
#define MAX_SHOTS	3
#define STAR_TIME	600
#define PUFF_TIME	(K_PUFF_FRAMES * 4)	/* frames a puff shows */
#define HIT_TIME	(K_HIT_FRAMES * 2)	/* and a shot hitting something */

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
			a->vx = 0;
#ifdef ENEMY_COINS
			a->vy = 0;
#endif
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

#ifdef ENEMY_COINS
static short floor_below(short x, short y);

/* n coins thrown up and out from x, y (pixels), fanned out across */
static void throw_coins(short n, short x, short y)
{
	short i;

	for (i = 0; i < n; i++)
	{
		struct actor* a = new_actor(A_COIN, FX(x), FX(y));
		if (!a)
			return;
		a->vx = (2 * i - (n - 1)) * 10;
		a->vy = -72 - (i & 1) * 16;
		a->placed = 2;		/* flying */
	}
}

/* A thrown coin (placed 2: flying), a frame: it falls, bounces off floors
 * (less each time, and slowing) and walls, and comes to rest on a floor.
 * Its box never goes into a solid: it moves a quarter of a frame's way at
 * a time, at most 2 pixels */
static short coin_in_solid(const struct actor* a)
{
	short x = PX(a->x), y = PX(a->y);
	return solid(x - 6, y - 6, x + 6, y + 6);
}

static void fly_coin(struct actor* a)
{
	short i;

	if (a->placed != 2)
		return;
	if (a->vy < 96)
		a->vy += GRAVITY;
	for (i = 0; i < 4; i++)		/* a quarter of the way each */
	{
		a->x += a->vx >> 2;
		if (coin_in_solid(a))
		{
			a->x -= a->vx >> 2;
			a->vx = -(a->vx >> 1);
		}
		a->y += a->vy >> 2;
		if (coin_in_solid(a))
		{
			a->y -= a->vy >> 2;
			if (a->vy < 0)
				a->vy = 0;
			else if ((a->vy = -(a->vy >> 1)) > -24)
			{
				/* at rest, on the floor */
				a->y = FX(floor_below(PX(a->x), PX(a->y)) - 7);
				a->placed = 1;
				return;
			}
			else
				a->vx >>= 1;
		}
	}
	if (PX(a->y) >= LEVEL_PX_H)
		a->type = A_NONE;
}
#endif

static void take(short spawn)
{
	if (spawn >= 0)
		taken[spawn >> 4] |= 1 << (spawn & 15);	/* for good */
}

/* The floor under pixel x, y: the first solid row at or below y */
static short floor_below(short x, short y)
{
	while (y < LEVEL_PX_H - 1 && !solid(x - 4, y, x + 4, y))
		y++;
	return y;
}

/* An enemy's port writes: enemyed_sound(n) plays sound effect n */
static void enemy_out(uint16_t port, uint16_t v)
{
	if (port == ENEMYED_SOUND_PORT && v < SFX_COUNT)
		sfx_play(v);
}

void actors_start(void)
{
	short i;

	enemyvm_out = enemy_out;
	for (i = 0; i < MAX_ACTORS; i++)
		actors[i].type = A_NONE;
	for (i = 0; i < ENEMY_SLOTS; i++)
		enemies[i].type = 0;
	score = 0;
	for (i = 0; i < TALLY_N; i++)
		tally[i] = 0;
	health = MAX_HEALTH;
	hurt = star = 0;
#ifdef KBANKS
	bank = 0;		/* kakadu.c copied bank 0's frames */
#endif
}

/*
 * The enemies
 */

/* The kakadu.h frame an enemy is showing, and its eframe */
static short enemy_kframe(const struct enemy* e)
{
	return e->type->anims[e->anim].first + e->fi;
}

#define EFRAME(k)	(&eframes[(k) - K_ENEMY])

/* Its box, pixels, inclusive, for its frame of w x h */
static void enemy_box(const struct enemyed* s, short w, short h, struct box* b)
{
	b->l = PX(s->x - (fx_t)w * 8);
	b->r = b->l + w - 1;
	b->b = PX(s->y) - 1;
	b->t = b->b - h + 1;
}

/* Its script chose an animation: start it, if it's another */
static void take_anim(struct enemy* e)
{
	short a = ES(e)->anim;

	if (a >= 0 && a < 20 && a != e->anim)
	{
		e->anim = a;
		e->fi = e->tick = 0;
	}
}

static struct enemy* new_enemy(const struct enemy_type* t, short spawn)
{
	short i;

	for (i = 0; i < ENEMY_SLOTS; i++)
		if (!enemies[i].type)
		{
			struct enemy* e = &enemies[i];
			e->type = t;
			e->spawn = spawn;
			e->anim = e->fi = e->tick = 0;
			e->flags = e->ticks = 0;
			e->hit = 0;
			enemyvm_init(t->prog, e->ram);
			return e;
		}
	return 0;
}

/* Run its setup, at x, y (1/16 pixels, its feet). 0 if it faulted (and
 * it's gone) */
static short enemy_setup(struct enemy* e, fx_t x, fx_t y)
{
	struct enemyed* s = ES(e);
	const struct eframe* f = EFRAME(e->type->anims[0].first);

	s->x = x;
	s->y = y;
	s->w = f->w;
	s->h = f->h;
	s->player_x = john.x + FX(JOHN_W / 2);
	s->player_y = john.y + FX(JOHN_H / 2);
	if (enemyvm_setup(e->type->prog, e->ram) != ENEMYVM_OK)
	{
		e->type = 0;
		return 0;
	}
	take_anim(e);
	return 1;
}

/* Is spawn n out now? */
static short out(short n)
{
	short i;

	for (i = 0; i < MAX_ACTORS; i++)
		if (actors[i].type != A_NONE && actors[i].spawn == n)
			return 1;
	for (i = 0; i < ENEMY_SLOTS; i++)
		if (enemies[i].type && enemies[i].spawn == n)
			return 1;
	return 0;
}

#ifdef KBANKS
/* Can enemy type t come? Its bank's frames are copied in if they aren't
 * there and none of the bank that is there is about (else not now) */
static short bank_in(short t)
{
	short b = enemy_bank[t], i;

	if (b < 0 || b == bank)
		return 1;
	for (i = 0; i < ENEMY_SLOTS; i++)
		if (enemies[i].type && enemy_bank[enemies[i].type - enemy_types] == bank)
			return 0;
	flash_copy(kbank_flash[b], KBANK_RAM, KBANK_WORDS);
#if KBANK_VWORDS
	flash_copy(kbank_flash[b] + KBANK_WORDS, KBANK_VRAM, KBANK_VWORDS);
#endif
	bank = b;
	return 1;
}
#endif

static void bring(const struct spawn* s, short n)
{
	if (s->type >= ENEMY_SPAWN)
	{
		struct enemy* e;
#ifdef KBANKS
		if (!bank_in(s->type - ENEMY_SPAWN))
			return;
#endif
		e = new_enemy(&enemy_types[s->type - ENEMY_SPAWN], n);
		if (e)			/* or no room: when the window next moves */
			enemy_setup(e, FX(s->x), FX(s->y));
	}
	else
	{
		struct actor* a = new_actor(s->type, FX(s->x), FX(s->y));
		if (a)
		{
			a->spawn = n;
			a->placed = 0;		/* dropped to its floor later */
			a->t = n * 7;		/* so they don't all move together */
		}
	}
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
	for (i = 0; i < ENEMY_SLOTS; i++)
	{
		struct enemy* e = &enemies[i];
		short x = PX(ES(e)->x), y = PX(ES(e)->y) - 1;

		if (x < x0 || x >= x1 || y < y0 || y >= y1)
			e->type = 0;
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
			short x = s->x, y = s->type >= ENEMY_SPAWN ? s->y - 1 : s->y;

			if (x < x0 || x >= x1 || y < y0 || y >= y1)
				continue;
			if (((taken[k >> 4] >> (k & 15)) & 1) || out(k))
				continue;
			bring(s, k);
		}
	}
}

/*
 * Stopping an enemy at the level's solids, as enemyed.h says: it moved
 * from ox, oy to where it is now: across, then down, a pixel at a time,
 * as far as the first solid in the way; the speed that took it into one is
 * zeroed. Solids it is in already don't stop it: a pixel of the edge
 * it moves into only stops it if the one behind it, in its box, isn't
 * solid (by the collision map's 4 x 4 blocks). w x h is its frame's size.
 */

/* Does a new solid start on column c (rows a to b), or with 'across' 0
 * on row c (columns a to b), with 'back' the column or row behind it? */
static short new_solid(short c, short back, short a, short b, short across)
{
	short i;

	for (i = a & ~3; i <= b; i += 4)
	{
		short j = i < a ? a : i;
		if (across ? solid(c, j, c, j) && !solid(back, j, back, j)
			   : solid(j, c, j, c) && !solid(j, back, j, back))
			return 1;
	}
	return 0;
}

static void push_out(struct enemyed* s, fx_t ox, fx_t oy, short w, short h)
{
	fx_t nx = s->x, ny = s->y;
	struct box b;
	short d, i, step, c;

	/* across, from where it was */
	s->x = ox;
	s->y = oy;
	enemy_box(s, w, h, &b);
	d = PX(nx - (fx_t)w * 8) - b.l;
	s->x = nx;
	if (d)
	{
		step = d > 0 ? 1 : -1;
		for (i = 0; i != d; i += step)
		{
			c = (step > 0 ? b.r : b.l) + i + step;
			if (new_solid(c, c - step, b.t, b.b, 1))
				break;
		}
		if (i != d)
		{
			s->x = ox + FX(i);
			if (step > 0 ? s->vx > 0 : s->vx < 0)
				s->vx = 0;
		}
	}

	/* then down, from there */
	enemy_box(s, w, h, &b);
	d = PX(ny) - PX(oy);
	s->y = ny;
	if (d)
	{
		step = d > 0 ? 1 : -1;
		for (i = 0; i != d; i += step)
		{
			c = (step > 0 ? b.b : b.t) + i + step;
			if (new_solid(c, c - step, b.l, b.r, 0))
				break;
		}
		if (i != d)
		{
			s->y = oy + FX(i);
			if (step > 0 ? s->vy > 0 : s->vy < 0)
				s->vy = 0;
		}
	}
}

/* The flags for what its box touches, a pixel away */
static unsigned short touching_flags(const struct box* b)
{
	unsigned short f = 0;

	if (solid(b->l, b->b + 1, b->r, b->b + 1))
		f |= ENEMYED_ON_GROUND;
	if (solid(b->l, b->t - 1, b->r, b->t - 1))
		f |= ENEMYED_CEILING;
	if (solid(b->l - 1, b->t, b->l - 1, b->b))
		f |= ENEMYED_WALL_LEFT;
	if (solid(b->r + 1, b->t, b->r + 1, b->b))
		f |= ENEMYED_WALL_RIGHT;
	return f;
}

/* A frame of its animation shows for its ticks + 1 frames; changing
 * s->anim starts the new one at its first frame, and the script may choose
 * the frame itself (s->frame) */
static void animate(struct enemy* e)
{
	short f = ES(e)->frame, prev = e->anim;
	const struct eanim* a;
	short n;

	take_anim(e);
	if (e->anim != prev)
		return;
	a = &e->type->anims[e->anim];
	n = a->n;
	if (f != e->fi)
	{
		f %= n;
		e->fi = f < 0 ? f + n : f;
		e->tick = 0;
		return;
	}
	if (++e->tick > EFRAME(a->first + e->fi)->ticks)
	{
		short next = e->fi + 1;
		e->tick = 0;
		if (a->loop_end >= 0 && e->fi == a->loop_end)
			next = a->loop_start;
		e->fi = next % n;
	}
}

/* e fires its bullet: a new enemy, centred on the gun of the frame it's
 * showing (or that frame's middle), with its vx, vy and vars, and in its
 * setup's flags ENEMYED_FACING_LEFT if e faces left */
static void fire(struct enemy* e)
{
	const struct enemyvm_prog* bp = e->type->prog->bullet;
	const struct enemyed* s = ES(e);
	const struct eframe* f = EFRAME(enemy_kframe(e));
	struct enemy* b;
	struct enemyed* bs;
	fx_t gx, gy;
	short i;

	for (i = 0; i < N_ENEMY_TYPES && enemy_types[i].prog != bp; i++)
		;
	if (i == N_ENEMY_TYPES || !(b = new_enemy(&enemy_types[i], -1)))
		return;
	bs = ES(b);
	gx = s->x - (fx_t)f->w * 8;		/* the frame's top left */
	gy = s->y - FX(f->h);
	if (f->gun_x || f->gun_y)
	{
		gx += FX(f->gun_x + 2);
		gy += FX(f->gun_y) + 8;
	}
	else
	{
		gx = s->x;
		gy += (fx_t)f->h * 8;
	}
	bs->vx = s->vx;
	bs->vy = s->vy;
	for (i = 0; i < 8; i++)
		bs->vars[i] = s->vars[i];
	bs->flags = s->anim >= ENEMYED_LEFT ? ENEMYED_FACING_LEFT : 0;
	enemy_setup(b, gx, gy + (fx_t)EFRAME(b->type->anims[0].first)->h * 8);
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

static short overlap(const struct box* a, const struct box* b)
{
	return a->r >= b->l && a->l <= b->r && a->b >= b->t && a->t <= b->b;
}

/* What of an enemy shows, pixels: its frame as drawn */
static void enemy_shape(const struct enemy* e, struct box* b)
{
	const struct kframe* k = &kframes[enemy_kframe(e)];
	b->l = PX(ES(e)->x) + k->x;
	b->t = PX(ES(e)->y) + k->y;
	b->r = b->l + k->w - 1;
	b->b = b->t + k->h - 1;
}

/* God mode: the emulator's trace port reads GOD_MODE once "I AM A GOD" is
 * typed in its window (slurmemu-ng), and then John loses no hearts. The
 * hardware's reads 0. */
#define TRACE_PORT	0x6000
#define GOD_MODE	0x30dd

static void hurt_john(fx_t x)
{
	short jx = PX(john.x) + JOHN_W / 2;

	sfx_play(SFX_OW);
	if (__in(TRACE_PORT) != GOD_MODE)
		health--;
	hurt = HURT_TIME;
	john.climbing = 0;
	john.vy = -48;
	john.vx = jx < PX(x) ? -48 : 48;	/* knocked away */
}

static void enemy_meets_john(struct enemy* e)
{
	struct box j, b;

	john_box(&j);
	enemy_shape(e, &b);
	if (!overlap(&j, &b))
		return;
	if (star)
		e->hit = 1;
	else if (john.vy > 0 && j.b <= b.t + 10)
	{
		/* landed on it */
		e->hit = 1;
		john.vy = -80;
	}
	else if (!hurt)
		hurt_john(ES(e)->x);
}

static void beaten(struct actor* a, short points)
{
	puff(a->x, a->y);
	take(a->spawn);
	a->type = A_NONE;
	score += points;
}

static void meet_john(struct actor* a)
{
	const struct box* r = &boxes[a->type];
	short x = PX(a->x), y = PX(a->y);
	struct box j, b;

	john_box(&j);
	b.l = x + r->l;
	b.r = x + r->r;
	b.t = y + r->t;
	b.b = y + r->b;
	if (!overlap(&j, &b))
		return;
	switch (a->type)
	{
	case A_COIN:
		sfx_play(SFX_COIN);
		tally[TALLY_COINS]++;
		beaten(a, 10);
		break;
	case A_HEART:
		sfx_play(SFX_HEART);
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
	case A_SPIKE:
		if (!star && !hurt)
			hurt_john(a->x);
		break;
	}
}

/*
 * An enemy's frame
 */

static void enemy_step(struct enemy* e)
{
	struct enemyed* s = ES(e);
	const struct eanim* a = &e->type->anims[e->anim];
	const struct eframe* f = EFRAME(a->first + e->fi);
	short w = f->w, h = f->h, was_hit = e->hit;
	fx_t ox = s->x, oy = s->y;
	struct box b;

	/* its inputs */
	s->frame = e->fi;
	s->flags = e->flags | (e->hit ? ENEMYED_HIT : 0) | (e->fi == a->n - 1 ? ENEMYED_ANIM_END : 0);
	s->ticks = e->ticks;
	s->player_x = john.x + FX(JOHN_W / 2);
	s->player_y = john.y + FX(JOHN_H / 2);
	s->w = w;
	s->h = h;
	e->hit = 0;

	if (enemyvm_loop(e->type->prog, e->ram, GRAVITY) != ENEMYVM_OK)
	{
		e->type = 0;		/* it faulted: it's gone */
		return;
	}

	push_out(s, ox, oy, w, h);
	enemy_box(s, w, h, &b);
	e->flags = touching_flags(&b);
	animate(e);
	e->ticks++;

	if (s->state == ENEMYED_GONE || s->state == ENEMYED_BEATEN)
	{
		if (was_hit || s->state == ENEMYED_BEATEN)
		{
			/* beaten */
			struct box sh;
			enemy_shape(e, &sh);
			puff(FX(MID(sh.l, sh.r)), FX(MID(sh.t, sh.b)));
#ifdef ENEMY_COINS
			throw_coins(enemy_coins[e->type - enemy_types], MID(sh.l, sh.r), MID(sh.t, sh.b));
#endif
			sfx_play(SFX_ZHUT);
			score += star ? 200 : 100;
			/* (a level's enemies header has ENEMY_<NAME>_RAM_WORDS for
			 * each enemy it has) */
#ifdef ENEMY_WOMBAT_RAM_WORDS
			if (e->type->prog == &enemy_wombat)
				tally[TALLY_WOMBATS]++;
#endif
#ifdef ENEMY_COCKATOO_RAM_WORDS
			if (e->type->prog == &enemy_cockatoo)
				tally[TALLY_COCKATOOS]++;
#endif
#ifdef ENEMY_SHOPPER_RAM_WORDS
			if (e->type->prog == &enemy_shopper)
				tally[TALLY_SHOPPERS]++;
#endif
#ifdef ENEMY_DRUNK_RAM_WORDS
			if (e->type->prog == &enemy_drunk)
				tally[TALLY_DRUNKS]++;
#endif
		}
		take(e->spawn);
		e->type = 0;
	}
	else if (b.t >= LEVEL_PX_H)
		e->type = 0;		/* fell out of the level: back where it started, later */
	else
	{
		if (s->state == ENEMYED_SHOOT && e->type->prog->bullet)
			fire(e);
		enemy_meets_john(e);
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
		sfx_play(SFX_LASER);
	}
}

static void move_shot(struct actor* s)
{
	short i, x, y;
	struct box sb;

	s->x += s->vx;
	x = PX(s->x);
	y = PX(s->y);
	if (s->t > SHOT_LIFE || solid(x - 2, y - 2, x + 2, y + 2))
	{
		s->type = A_HIT;
		s->t = 0;
		return;
	}
	sb.l = x - 4;
	sb.r = x + 4;
	sb.t = y - 4;
	sb.b = y + 4;
	for (i = 0; i < ENEMY_SLOTS; i++)
	{
		struct enemy* e = &enemies[i];
		struct box b;

		if (!e->type)
			continue;
		enemy_shape(e, &b);
		if (overlap(&sb, &b))
		{
			e->hit = 1;
			s->type = A_HIT;
			s->t = 0;
			return;
		}
	}
}

/* Near enough the screen to move: on it, give or take half a sprite */
#define AWAKE_MARGIN	32

static short awake(short x, short y, short cam_x, short cam_y)
{
	x -= cam_x;
	y -= cam_y;
	return x >= -AWAKE_MARGIN && x < SCREEN_W + AWAKE_MARGIN &&
	       y >= -AWAKE_MARGIN - 16 && y < SCREEN_H + AWAKE_MARGIN + 16;
}

/* Down from its spawn point to the floor under it, now that the map there
 * is in memory: power ups float over the floor, spikes stand on it */
static void place(struct actor* a)
{
	short x = PX(a->x);
	short y = floor_below(x, PX(a->y));

	a->y = FX(a->type == A_SPIKE ? y : y - 14);
	a->placed = 1;
}

short actors_update(short cam_x, short cam_y)
{
	short i;

	if (hurt)
		hurt--;
	if (star)
		star--;

	/* the enemies near the screen; bullets fired come in free slots, and
	 * may move this frame too */
	for (i = 0; i < ENEMY_SLOTS; i++)
	{
		struct enemy* e = &enemies[i];
		struct box b;

		if (!e->type)
			continue;
		enemy_shape(e, &b);
		if (awake(MID(b.l, b.r), MID(b.t, b.b), cam_x, cam_y))
			enemy_step(e);
	}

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
			if (!a->placed || !awake(PX(a->x), PX(a->y), cam_x, cam_y))
				continue;
		}
		a->t++;
		switch (a->type)
		{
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
#ifdef ENEMY_COINS
		case A_COIN:
			fly_coin(a);
			break;
#endif
		}
		meet_john(a);
	}
	return health > 0;
}

/*
 * Drawing
 */

static short frame_of(const struct actor* a)
{
	switch (a->type)
	{
	case A_SHOT:
		return K_SHOT + (a->t >> 1) % K_SHOT_FRAMES;
	case A_HIT:
		return K_HIT + (a->t >> 1);
	case A_COIN:
		return K_COIN + (a->t / 4) % K_COIN_FRAMES;
	case A_HEART:
		return K_HEART + (a->t / 6) % K_HEART_FRAMES;
	case A_STAR:
		return K_STAR + (a->t / 6) % K_STAR_FRAMES;
	case A_SPIKE:
	{
		short t = a->t % K_SPIKE_PERIOD, i = 0;

		while (t >= spike_steps[i][1])
			t -= spike_steps[i++][1];
		return K_SPIKE + spike_steps[i][0];
	}
	default:
		return K_PUFF + (a->t >> 2);
	}
}

/* Frame f with its anchor at level pixel x, y, if it's on the screen */
static void draw(short f, short x, short y, short cam_x, short cam_y)
{
	const struct kframe* k = &kframes[f];

	x -= cam_x;
	y -= cam_y;
	if (x + k->x + k->w <= -24 || x + k->x >= SCREEN_W || y + k->y + k->h <= 0 || y + k->y >= SCREEN_H)
		return;
	sprite_frame(f, x, y, PAL_KAKADU);
}

void actors_draw(short cam_x, short cam_y)
{
	short i;

	for (i = 0; i < ENEMY_SLOTS; i++)
	{
		const struct enemy* e = &enemies[i];
		if (e->type)
			draw(enemy_kframe(e), PX(ES(e)->x), PX(ES(e)->y), cam_x, cam_y);
	}
	for (i = 0; i < MAX_ACTORS; i++)
	{
		const struct actor* a = &actors[i];
		if (a->type != A_NONE && a->placed)
			draw(frame_of(a), PX(a->x), PX(a->y), cam_x, cam_y);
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
