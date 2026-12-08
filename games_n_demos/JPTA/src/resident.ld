/*
 * resident.ld: the resident program (applet.h): the loader, the music
 * player and the interrupt handlers.
 *
 * The boot loader copies the flash image to 0x200 and jumps to it. The
 * resident program's code, data and bss, and its stack, must all fit below
 * the applets' memory: the stack is reserved here (.stack) so that the
 * linker counts it, and top.asm starts it at the top of 'ram'. The
 * music's buffers (section musicbuf) are above the applets' memory, so
 * that loading an applet leaves them be.
 */

STACK_SIZE = 0x300;	/* it has been seen to use about 0xf4 (the Kakadu level, 2026-12-08) */

MEMORY {
	bootloader (wx) : ORIGIN = 0x0000, LENGTH = 0x200
	ram (wx) : ORIGIN = 0x200, LENGTH = 0x1600
	applet (wx) : ORIGIN = 0x1800, LENGTH = 0x5b00
	music (w) : ORIGIN = 0x7300, LENGTH = 0x0d00
}

SECTIONS
{
	.text : {
		KEEP(*(.vectors))
		KEEP(*(.exports))
		*( .text .text.* )
	} > ram

	.data : {
		. = ALIGN(2);
		*( .data )
	} > ram

	.bss (NOLOAD) : {
		. = ALIGN(2);
		_szero = .;
		*( .bss .bss.* )
		. = ALIGN(2);
		_ezero = .;
	} > ram

	.stack (NOLOAD) : {
		. = ALIGN(2);
		. = . + STACK_SIZE;
	} > ram

	.musicbuf (NOLOAD) : {
		*( .musicbuf )
	} > music

	_end = .;
}
