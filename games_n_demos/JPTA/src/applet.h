/*
 * applet.h: JPTA is a small resident program (src/: the loader, the music
 * player, the interrupt handlers and flash DMA) and applets (src/applets/:
 * the opening crawl, the title screen, the Kakadu level), loaded one at a
 * time into the same memory as they are needed. The music plays on while
 * the next applet is loaded, as only the applet's memory is written.
 *
 * Memory (byte addresses):
 *
 *	0x0000 - 0x01ff	the boot loader, then the vectors
 *	0x0200 - 0x17ff	the resident program, and its stack at the top
 *	0x1800 - 0x72ff	the applet: code, data and bss (APPLET_BASE)
 *	0x7300 - 0x7fff	the music's buffers (the resident program's)
 *	0x8000 - 0xffff	KAKADU_RAM: the enemies' frames (and in video memory
 *			at KAKADU_VRAM, those that don't fit), or the crawl's
 *			or the title's pictures, or a picture's maps (screen.c)
 *
 * The background layers and the sprites read only video memory: byte
 * 0x8000 on (word 0x4000), not the memory below (slurm16_memory_arbiter.v).
 * A layer's map in the applet's memory is never read, and the layer shows
 * nothing, so the maps go up there too (screen.c, kakadu.c).
 *
 * An applet starts with a header (src/applets/header.asm): the address of
 * its applet_main(). The loader calls that with an argument, and it returns
 * flags (APPLET_*) saying how it ended. An applet calls the resident
 * program's routines (src/exports.asm) as if they were linked in with it.
 *
 * In flash, each applet's image (code, data and its bss as zeros) is in a
 * slot of its own, APPLET_SLOT bytes, from APPLET_FLASH_OFFSET into the
 * flash image: the first whole slot after the asset bundle (the Makefile
 * works it out, into build/applet_flash.h). The loader copies the whole
 * of the applet's memory from there, so its bss starts zeroed.
 */

#ifndef APPLET_H
#define APPLET_H

#define APPLET_BASE		0x1800	/* bytes: must match src/resident.ld and src/applets/applet.ld */
#define APPLET_SIZE		0x5b00
#define APPLET_WORDS		(APPLET_SIZE / 2)

#include "applet_flash.h"	/* APPLET_FLASH_OFFSET: bytes into the flash image */

#define APPLET_SLOT		0x8000UL	/* must match the Makefile */
#define FLASH_IMAGE_WORD	0x80000UL	/* the flash word address of the image */
#define APPLET_FLASH(n)		(FLASH_IMAGE_WORD + (APPLET_FLASH_OFFSET + (n) * APPLET_SLOT) / 2)

/* The applets, in their order in flash (APPLETS in the Makefile) */
#define APPLET_CRAWL		0
#define APPLET_TITLE		1
#define APPLET_KAKADU		2
#define APPLET_RANGER		3	/* the Kakadu level's intro screen */
#define APPLET_GAMEOVER		4
#define APPLET_TALLY		5	/* after a stage cleared: what he beat and got */
#define APPLET_MIDDLE		6	/* Middle Australia, level 2: the Kakadu level's code, level 2's map */
#define APPLET_SUBURB		7	/* Middle Australia's intro screen */
#define APPLET_TALLY2		8	/* Middle Australia's tally screen: the tally's code, tally2.png */
#define APPLET_EXPLAIN		9	/* after the game over screen: "Please explain?" */
#define APPLET_WON		10	/* after the last stage: John and Pete's karaoke */

/* What an applet's main returns */
#define APPLET_SKIPPED		0x0001	/* crawl: A or B cut it short */
#define APPLET_PETE		0x0002	/* title: the one player chose Pete (or else John) */
#define APPLET_DIED		0x0004	/* a level: out of hearts (its score in last_score) */
#define APPLET_CLEARED		0x0008	/* a level: the stage was cleared (its score in last_score, and tally[]) */

/* The argument a level is given: who the one player is */
#define PLAYER_JOHN		0
#define PLAYER_PETE		1

#ifndef __ASM__
typedef short (*applet_main_t)(short arg);

/* Every applet's entry point */
short applet_main(short arg);
#endif

#endif
