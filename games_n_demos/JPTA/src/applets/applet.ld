/*
 * applet.ld: an applet (src/applet.h), in the applets' memory between the
 * resident program and the music's buffers. Its header (header.asm) comes
 * first.
 *
 * The Makefile puts build/exports.ld (tools/exports.py) in front of this:
 * the addresses of what the resident program gives the applets.
 */

MEMORY {
	applet (wx) : ORIGIN = 0x1800, LENGTH = 0x5b00
}

SECTIONS
{
	.text : {
		KEEP(*(.vectors))
		*( .text .text.* )
	} > applet

	.data : {
		. = ALIGN(2);
		*( .data )
	} > applet

	.bss (NOLOAD) : {
		. = ALIGN(2);
		_szero = .;
		*( .bss .bss.* )
		. = ALIGN(2);
		_ezero = .;
	} > applet

	_end = .;
}
