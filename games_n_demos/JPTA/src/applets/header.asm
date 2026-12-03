// header.asm: an applet's header, at the start of the applets' memory
// (src/applet.h): where the loader calls it.

	.section vectors

	.extern applet_main
applet_header:
	dw applet_main

	.end
