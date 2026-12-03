/*
 * loader.c: the resident program's main (applet.h). It sets the screen
 * up, then loads and runs the applets in turn: the opening crawl, then the
 * title screen, then the Kakadu level as the player chose, started again
 * each time John is out of hearts.
 *
 * Loading reads flash with music_copy(), so the music, which the crawl
 * starts and the title plays on with, carries on through it. The level
 * has no music, and needs the flash and the music's memory for itself: the
 * music stops before it is loaded.
 *
 * flash_copy() is here too, and the variables the interrupt handlers
 * (top.asm, music.asm) set, as the applets come and go under them.
 */

#include <game_io.h>
#include "applet.h"
#include "music.h"

extern void load_sprite_x(short sprite, short x);

/* Set by the interrupt handlers */
volatile short vsync;
volatile short flash_complete;

#define SPI_FLASH_ADDR_LO	0x4000
#define SPI_FLASH_ADDR_HI	0x4001
#define SPI_FLASH_CMD		0x4002
#define SPI_FLASH_DMA_ADDR	0x4005
#define SPI_FLASH_DMA_COUNT	0x4006

/* Copy words from flash (word address) to memory (word address), and wait */
void flash_copy(unsigned long from, unsigned short to, unsigned short words)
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
static short run(short n, short arg)
{
	music_copy(APPLET_FLASH(n), APPLET_BASE / 2, APPLET_WORDS);
	return (*(const applet_main_t*)APPLET_BASE)(arg);
}

int main(void)
{
	short i, flags, player;

	__out(0x5f02, 1);		/* 320x240 */
	__out(0x5d20, 0);		/* no copper */
	__out(0x5d21, 0);		/* no mirror */

	for (i = 0; i < 256; i++)
		load_sprite_x(i, 0);

	/* vsync and flash DMA interrupts */
	__out(0x7000, 0x2 | 0x8);
	global_interrupt_enable();

	run(APPLET_CRAWL, 0);
	for (;;)
	{
		flags = run(APPLET_TITLE, 0);
		player = flags & APPLET_PETE ? PLAYER_PETE : PLAYER_JOHN;
		music_stop();
		while (run(APPLET_KAKADU, player) & APPLET_DIED)
			;
	}
	return 0;
}
