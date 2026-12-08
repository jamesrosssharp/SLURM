/*
 * driver.c: runs an enemy script for FRAMES frames with a made up level,
 * printing the struct after setup and after each loop. run_tests.py builds
 * it three ways and runs the same thing in slurmvm.py (test/driver.py):
 *
 *	-DNATIVE	the script compiled for the host, called directly
 *	(default)	the compiled script in common/enemyvm/enemyvm.c, which
 *			is built for the host or for slurm16 (slurm16-sim)
 *
 * and the outputs must match. PROG_H is the header enemyxml.py made.
 */

#include <stdio.h>
#include "enemyed.h"

#define FRAMES	60

#ifdef NATIVE
#define ENEMYED_SCRIPT
void setup(struct enemyed* s);
void loop(struct enemyed* s, uint16_t gravity);

void enemyed_trace(int16_t v)
{
	printf("trace %d\n", v);
}

void enemyed_sound(int16_t n)
{
	printf("out %04x %04x\n", ENEMYED_SOUND_PORT, (uint16_t)n);	/* as the VM's */
}

static struct enemyed en;
static struct enemyed* s = &en;
#define SETUP()		(setup(s), 0)
#define LOOP(g)		(loop(s, g), 0)
#else
#include "enemyvm.h"
#include PROG_H

static void out(uint16_t port, uint16_t v)
{
	if (port == ENEMYED_TRACE_PORT)
		printf("trace %d\n", (int16_t)v);
	else
		printf("out %04x %04x\n", port, v);
}

static uint16_t ram[PROG_RAM_WORDS];
static struct enemyed* s = (struct enemyed*)ram;
#define SETUP()		enemyvm_setup(&PROG, ram)
#define LOOP(g)		enemyvm_loop(&PROG, ram, g)
#endif

static void dump(const char* what, int n)
{
	const int16_t* w = (const int16_t*)s;
	int i;
	printf("%s %d:", what, n);
	for (i = 0; i < ENEMYED_SIZE / 2; i++)
		printf(" %d", w[i]);
	printf("\n");
}

static int failed(int err)
{
#ifndef NATIVE
	if (err)
	{
		printf("fault %d at %04x addr %04x\n", err, enemyvm_pc, enemyvm_addr);
		return 1;
	}
#endif
	(void)err;
	return 0;
}

int main(void)
{
	int f;
	uint16_t flags = 0;

#ifndef NATIVE
	enemyvm_out = out;
	enemyvm_init(&PROG, ram);
#endif
	s->x = 1000;
	s->y = 800;
	if (failed(SETUP()))
		return 0;
	dump("setup", 0);
	for (f = 0; f < FRAMES; f++)
	{
		s->ticks = f;
		s->frame = f % 3;
		s->w = 16;
		s->h = 24;
		s->player_x = (f * 37) % 4000;
		s->player_y = 800 + (f * 13) % 200;
		s->flags = flags | (f % 17 == 5 ? ENEMYED_HIT : 0);
		if (failed(LOOP(4)))
			return 0;
		/* the level: a floor at 100 pixels, walls at 6 and 187 */
		flags = 0;
		if (s->y > 1600)
		{
			s->y = 1600;
			s->vy = 0;
			flags |= ENEMYED_ON_GROUND;
		}
		if (s->x > 3000)
		{
			s->x = 3000;
			s->vx = 0;
			flags |= ENEMYED_WALL_RIGHT;
		}
		if (s->x < 100)
		{
			s->x = 100;
			s->vx = 0;
			flags |= ENEMYED_WALL_LEFT;
		}
		dump("loop", f);
		if (s->state == ENEMYED_GONE)
			break;
	}
	return 0;
}
