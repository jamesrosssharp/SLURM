// exports.asm: what the resident program gives the applets (applet.h).
//
// tools/exports.py reads the names here and writes each one's address in
// the resident program into build/exports.ld, which each applet is linked
// with. The table itself keeps them in the resident program (the linker
// leaves out what nothing refers to): it is in section exports, which
// src/resident.ld keeps.

	.section exports

	.extern __in
	.extern __out
	.extern __sleep
	.extern putc
	.extern exit
	.extern trace_dec
	.extern trace_char
	.extern trace_hex
	.extern global_interrupt_enable
	.extern global_interrupt_disable
	.extern load_palette
	.extern load_sprite_x
	.extern load_sprite_y
	.extern load_sprite_h
	.extern load_sprite_a
	.extern flash_copy
	.extern vsync
	.extern vblank_hook
	.extern last_score
	.extern tally
	.extern music_start
	.extern music_stop
	.extern music_fade
	.extern music_cycle
	.extern sfx_play

exports:
	// top.asm, interrupt.asm (game_io.h)
	dw __in
	dw __out
	dw __sleep
	dw putc
	dw exit
	dw trace_dec
	dw trace_char
	dw trace_hex
	dw global_interrupt_enable
	dw global_interrupt_disable

	// palette.asm, sprite.asm
	dw load_palette
	dw load_sprite_x
	dw load_sprite_y
	dw load_sprite_h
	dw load_sprite_a

	// loader.c: the flag the vsync interrupt sets, the hook it calls, the
	// last game's score and the last stage's tally
	dw vsync
	dw vblank_hook
	dw last_score
	dw tally

	// music.c (music.h): the music, the sound effects, and flash reads
	dw music_start
	dw music_stop
	dw music_fade
	dw music_cycle
	dw flash_copy
	dw sfx_play

	.end
