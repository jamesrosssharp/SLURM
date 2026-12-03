/*
 * enemyvm.h: runs enemy scripts (tools/enemyed, include/enemyed.h) in a
 * virtual slurm16. The code is common/enemyvm/enemyvm.c.
 *
 * The virtual slurm16 has its own registers and sees 64k of its own:
 *
 *	0x0000 -		the program: code, then initialised data. Read only.
 *	0x8000 -		the enemy's RAM, ram_size bytes: struct enemyed,
 *				then the script's zeroed statics, then its stack
 *				(sp starts at the top)
 *
 * Anything else faults, as do port reads, sleep, interrupts and the upper
 * bank. Port writes go to enemyvm_out, if it's set.
 *
 * Using it:
 *
 *	#include "enemyed.h"
 *	#include "enemyvm.h"
 *	#include "wombat.h"		// from: enemyxml.py --header wombat.h wombat.xml
 *
 *	static uint16_t ram[ENEMY_WOMBAT_RAM_WORDS];
 *	struct enemyed* s = (struct enemyed*)ram;
 *
 *	enemyvm_init(&enemy_wombat, ram);	// zeroes it
 *	s->x = ...; s->y = ...;			// where it appears
 *	enemyvm_setup(&enemy_wombat, ram);
 *	...
 *	// every frame: set the inputs, then
 *	enemyvm_loop(&enemy_wombat, ram, 4);
 *	// then push it out of the level, set s->flags, animate, as enemyed.h
 */

#ifndef ENEMYVM_H
#define ENEMYVM_H

#include <stdint.h>

struct enemyvm_prog {
	const char* name;		/* the enemy's */
	const char* sprite;		/* its sprite's (the .spr's name) */
	const uint16_t* code;		/* the program, at virtual 0 */
	uint16_t code_size;		/* bytes */
	uint16_t bss_size;		/* bytes of zeroed statics, after the struct */
	uint16_t ram_size;		/* bytes of RAM an enemy needs: struct, statics, stack */
	uint16_t setup, loop;		/* their addresses */
	const struct enemyvm_prog* bullet;	/* what it fires in ENEMYED_SHOOT, or 0 */
};

#define ENEMYVM_RAM		0x8000	/* the virtual address of an enemy's RAM */
#define ENEMYVM_RETURN		0xfffe	/* the link register at the start: returning here ends the call */
#ifndef ENEMYVM_MAX_INSNS
#define ENEMYVM_MAX_INSNS	4000	/* a call that runs longer is stopped */
#endif

/* What a call returned */
#define ENEMYVM_OK		0
#define ENEMYVM_BAD_INSN	1	/* an instruction a script can't use */
#define ENEMYVM_BAD_ADDR	2	/* read, wrote or jumped outside its memory */
#define ENEMYVM_READ_ONLY	3	/* wrote to the program */
#define ENEMYVM_TOO_LONG	4	/* ran ENEMYVM_MAX_INSNS instructions */

/* About the last call */
extern uint16_t enemyvm_pc;		/* where it faulted */
extern uint16_t enemyvm_addr;		/* the address it faulted on */
extern uint16_t enemyvm_insns;		/* instructions it ran */

/* Port writes (enemyed_trace() is one): 0 ignores them */
extern void (*enemyvm_out)(uint16_t port, uint16_t value);

/* Zero an enemy's RAM: ram is ram_size bytes, word aligned */
void enemyvm_init(const struct enemyvm_prog* p, uint16_t* ram);

/* Run its setup, or its loop: an ENEMYVM_ result */
short enemyvm_setup(const struct enemyvm_prog* p, uint16_t* ram);
short enemyvm_loop(const struct enemyvm_prog* p, uint16_t* ram, uint16_t gravity);

/* Run a function at addr, with up to two arguments (r4, r5) */
short enemyvm_call(const struct enemyvm_prog* p, uint16_t* ram, uint16_t addr, uint16_t a0, uint16_t a1);

#endif
