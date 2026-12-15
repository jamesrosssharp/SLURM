/*
 * loader.c: the resident program's main (applet.h). It sets the screen
 * up, then loads and runs the applets in turn: the opening crawl, then the
 * title screen, then the Kakadu level's intro screen and the level as the
 * player chose; when he is out of hearts, the game over screen and
 * "Please explain?" (the explain applet), and back to the title screen;
 * after each stage he clears, its tally screen, and after the last, the
 * won applet's karaoke.
 *
 * Loading reads flash with flash_copy() (music.c), which shares it with
 * the music player, so the music carries on through it: the crawl starts
 * the intro's, which the title plays on with, and the level its own, which
 * plays on when it starts again.
 *
 * The flash DMA itself is here (flash_dma()), and the variables the
 * interrupt handlers (top.asm, music.asm) set, as the applets come and go
 * under them.
 */

#include <game_io.h>
#include "applet.h"
#include "music.h"
#include "jpta.h"

extern void load_sprite_x(short sprite, short x);

/* Set by the interrupt handlers */
volatile short vsync;
volatile short flash_complete;

/* An applet's, called by the vsync interrupt (top.asm) at the start of each
 * vertical blank, to write the frame's registers there itself: the main
 * program can be held up past the blank by the music's interrupts, but the
 * vsync interrupt comes in the middle of those (music.asm). 0: none. Run
 * with the interrupts off; it must keep r10-r12 (as C does). */
void (*volatile vblank_hook)(void);

/* The score at the end of the last game: the level leaves it for the game
 * over screen */
unsigned short last_score;

/* What he beat and got in the last stage (TALLY_*, jpta.h): the level
 * counts them for the tally screen */
unsigned short tally[TALLY_N];

#define SPI_FLASH_ADDR_LO	0x4000
#define SPI_FLASH_ADDR_HI	0x4001
#define SPI_FLASH_CMD		0x4002
#define SPI_FLASH_DMA_ADDR	0x4005
#define SPI_FLASH_DMA_COUNT	0x4006

/* Copy words from flash (word address) to memory (word address), and wait:
 * only while the music isn't playing (flash_copy() knows) */
void flash_dma(unsigned long from, unsigned short to, unsigned short words)
{
	flash_complete = 0;
	__out(SPI_FLASH_ADDR_LO, (unsigned short)from);
	__out(SPI_FLASH_ADDR_HI, (unsigned short)(from >> 16));
	__out(SPI_FLASH_DMA_ADDR, to);
	__out(SPI_FLASH_DMA_COUNT, words - 1);
	__out(SPI_FLASH_CMD, 1);
	while (!flash_complete)
		__sleep();
}

/* Load applet n over the last one and run it, with arg; its flags back */
static __attribute__((noinline)) short run(short n, short arg)
{
	vblank_hook = 0;	/* not into the last applet's code, as it's loaded over */
	flash_copy(APPLET_FLASH(n), APPLET_BASE / 2, APPLET_WORDS);
	return (*(const applet_main_t*)APPLET_BASE)(arg);
}

/* The levels in order: each one's intro screen, the level, and its tally
 * screen.
 * TEMPORARY: Middle Australia is left out (put its line back, and
 * N_LEVELS to 2) */
#define N_LEVELS	1
static const unsigned char levels[N_LEVELS][3] = {
	{ APPLET_RANGER, APPLET_KAKADU, APPLET_TALLY },
	/* { APPLET_SUBURB, APPLET_MIDDLE, APPLET_TALLY2 }, */
};

int main(void)
{
	short i, flags, player;

	__out(0x5f02, 1);		/* 320x240 */
	__out(0x5d20, 0);		/* no copper */
	__out(0x5d21, 0);		/* no mirror */
	__out(0x5d24, 0x800f);		/* opaque, whatever the palettes' alpha (copper.v) */

	for (i = 0; i < 256; i++)
		load_sprite_x(i, 0);

	/* vsync and flash DMA interrupts */
	__out(0x7000, 0x2 | 0x8);
	global_interrupt_enable();

#ifdef JPTA_DEMO
	/* make DEMO=1: only the screens after the game */
	for (;;)
	{
		run(APPLET_EXPLAIN, 0);
		run(APPLET_WON, 0);
	}
#endif
	run(APPLET_CRAWL, 0);
	for (;;)
	{
		flags = run(APPLET_TITLE, 0);
		player = flags & APPLET_PETE ? PLAYER_PETE : PLAYER_JOHN;
		/* each level, after its intro, until he's out of hearts
		 * (game over, and back to the title) or clears the stage
		 * (the tally, and on to the next) */
		for (i = 0; i < N_LEVELS; i++)
		{
			run(levels[i][0], player);
			if (!(run(levels[i][1], player) & APPLET_CLEARED))
			{
				run(APPLET_GAMEOVER, 0);
				run(APPLET_EXPLAIN, 0);
				break;
			}
			run(levels[i][2], 0);
			if (i == N_LEVELS - 1)
				run(APPLET_WON, 0);
		}
	}
	return 0;
}
