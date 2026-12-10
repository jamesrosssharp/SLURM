/*
 * enemyed.h: an enemy, as its scripts (tools/enemyed) and the game see it.
 *
 * An enemy is a sprite (a .spr from tools/spriter) and two C functions:
 *
 *	void setup(struct enemyed* s);			once, when it appears
 *	void loop(struct enemyed* s, uint16_t gravity);	every frame
 *
 * They are compiled for slurm16 and run by the game in a virtual slurm16
 * (common/enemyvm/enemyvm.c, include/enemyvm.h), each enemy with its own
 * registers and its own RAM: the struct, at ENEMYED_VADDR, then the script's
 * zeroed statics, then its stack. The script's code and initialised data
 * (const tables, string constants) are at address 0, shared by all the
 * enemies that run it, and read only.
 *
 * So, in a script:
 *   - keep what an enemy needs to remember in s->state, s->vars[] or
 *     statics that start at zero (each enemy has its own);
 *   - a static with an initial value can be read, not written (write it in
 *     setup and it faults: make it start at zero and set it in setup);
 *   - there's no library: no printf, malloc or floats. Division, modulo,
 *     32 bit (long) and 64 bit maths work. enemyed_trace(v) prints a number
 *     in the editor's output;
 *   - enemyed_sound(n) asks the game to play its sound effect n (the game
 *     says which are which: JPTA's are SFX_* in its assets/song.h).
 *
 * Each frame the game:
 *   1. sets the inputs: flags, player_x/y, w, h, frame, ticks
 *   2. calls loop(s, gravity): the script moves the enemy (x += vx ...),
 *      chooses its animation and does what it does
 *   3. stops it at the level's walls, floors and ceilings: from where it
 *      was, across then down, as far as the first solid it runs into
 *      (solids it was already in don't stop it); zeroes the velocity that
 *      took it into one, and sets the flags for the next loop
 *   4. animates it: a frame of s->anim shows for its ticks + 1 frames, as
 *      the sprite says (changing s->anim starts it at its first frame)
 *   5. removes it if s->state is ENEMYED_GONE or ENEMYED_BEATEN
 *   6. fires its bullet if s->state is ENEMYED_SHOOT (below)
 *
 * Bullets: an enemy may have a bullet, another enemy (its XML is chosen in
 * enemyed; the game has it as struct enemyvm_prog's bullet). Each frame
 * that loop leaves s->state at ENEMYED_SHOOT fires one: the game sets up a
 * new enemy running the bullet's scripts, from the shooter's gun: the middle
 * of the bullet's first frame of ENEMYED_WALK on the middle of the gun of
 * the frame the shooter is showing (the spriter's 4 x 1 bar at gun_x, gun_y
 * from the frame's top left: the pixel gun_x + 2, gun_y), or on the middle
 * of that frame if it has no gun (0, 0). The shooter's vx, vy and vars[]
 * are already in the bullet's struct, and in the bullet's setup flags is
 * ENEMYED_FACING_LEFT if the shooter faced left (its anim was one of the
 * ENEMYED_LEFT ones), else 0, so its setup can see which way to go:
 *
 *	s->vx = (s->flags & ENEMYED_FACING_LEFT) ? -SPEED : SPEED;
 *
 * A shooter that should fire
 * once sets the state for one frame. After that the bullet is an enemy like
 * any other (it can fire bullets of its own).
 *
 * Units: positions in 1/16 pixels, velocities in 1/16 pixels a frame,
 * gravity in 1/16 pixels a frame per frame (JPTA's is 4).
 */

#ifndef ENEMYED_H
#define ENEMYED_H

#include <stdint.h>

/* The animations of a .spr sprite: one of these, plus ENEMYED_LEFT for the
 * left facing one */
#define ENEMYED_WALK	0
#define ENEMYED_JUMP	1
#define ENEMYED_DUCK	2
#define ENEMYED_SHOOT	3
#define ENEMYED_HURT	4
#define ENEMYED_DIE	5
#define ENEMYED_WAKE	6
#define ENEMYED_TURN	7
#define ENEMYED_STILL	8
#define ENEMYED_SPEC1	9
#define ENEMYED_RIGHT	0
#define ENEMYED_LEFT	10

/* flags: set by the game before each loop */
#define ENEMYED_ON_GROUND	0x0001	/* standing on something */
#define ENEMYED_WALL_LEFT	0x0002	/* against a wall on the left */
#define ENEMYED_WALL_RIGHT	0x0004	/* and on the right */
#define ENEMYED_CEILING		0x0008	/* bumped its head */
#define ENEMYED_HIT		0x0010	/* the player hit it, this frame */
#define ENEMYED_ANIM_END	0x0020	/* the animation is on its last frame */
#define ENEMYED_FACING_LEFT	0x0040	/* a bullet's setup only: its shooter faced left */

/* state: the script's own, but these have the game take the enemy away.
 * GONE counts as beaten (points, and what the game gives for it) only in
 * the loop the player hit it in; BEATEN always does: an enemy that plays a
 * death after it's hit sets it when that's over */
#define ENEMYED_GONE		(-1)
#define ENEMYED_BEATEN		(-2)

#define ENEMYED_FX(px)		((int32_t)((px) * 16))	/* pixels to 1/16 pixels */
#define ENEMYED_PX(v)		((int32_t)(v) >> 4)

struct enemyed {
	/* where it is and how it's going: the script moves it */
	int32_t x;		/* the middle of the sprite, 1/16 pixels */
	int32_t y;		/* the bottom of the sprite (its feet) */
	int16_t vx, vy;		/* 1/16 pixels a frame */

	/* the script's */
	int16_t state;		/* what it's up to; ENEMYED_GONE: take it away */
	int16_t anim;		/* animation: ENEMYED_WALK + ENEMYED_LEFT, ... */
	int16_t health;

	/* set by the game before each loop */
	int16_t frame;		/* the frame of anim that's showing */
	uint16_t flags;		/* ENEMYED_ON_GROUND, ... */
	uint16_t ticks;		/* loops since setup (0 in the first) */
	int32_t player_x;	/* the player's middle, 1/16 pixels */
	int32_t player_y;
	int16_t w, h;		/* the size of the frame, pixels */

	/* the script's, as it likes */
	int16_t vars[8];
};

#define ENEMYED_SIZE		52		/* sizeof(struct enemyed) */
#define ENEMYED_VADDR		0x8000		/* where it is in the virtual slurm16 */
#define ENEMYED_TRACE_PORT	0x6000		/* enemyed_trace() writes here */
#define ENEMYED_SOUND_PORT	0x6010		/* and enemyed_sound() here */

_Static_assert(sizeof(struct enemyed) == ENEMYED_SIZE, "struct enemyed changed: fix ENEMYED_SIZE");

/* The scripts (enemyed compiles them with ENEMYED_SCRIPT defined) */
#ifdef ENEMYED_SCRIPT
#include <stddef.h>
void setup(struct enemyed* s);
void loop(struct enemyed* s, uint16_t gravity);
void* memcpy(void* to, const void* from, size_t n);	/* the only library there is */
void* memset(void* to, int c, size_t n);
#endif

/* Print a number in the editor's output (the game ignores it) */
#if defined(__slurm16__)
static inline void enemyed_trace(int16_t v)
{
	__asm__ volatile("out [%0, 0], %1" : : "r"((uint16_t)ENEMYED_TRACE_PORT), "r"(v) : "memory");
}
#else
void enemyed_trace(int16_t v);		/* a script built for the host: the host's */
#endif

/* Play the game's sound effect n (the editor shows it in its output) */
#if defined(__slurm16__)
static inline void enemyed_sound(int16_t n)
{
	__asm__ volatile("out [%0, 0], %1" : : "r"((uint16_t)ENEMYED_SOUND_PORT), "r"(n) : "memory");
}
#else
void enemyed_sound(int16_t n);		/* a script built for the host: the host's */
#endif

#endif
