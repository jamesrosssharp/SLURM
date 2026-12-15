	.section vectors

my_vector_table:
RESET_VEC:
	ba start
HSYNC_VEC:
	ba dummy_handler
VSYNC_VEC:
	ba vsync_handler
AUDIO_VEC:
	ba audio_handler
SPI_FLASH:
	ba flash_handler
GPIO_VEC:
	ba dummy_handler
VECTORS:
	.times 20 dw 0x0000

	.section text
start:
	// Zero regs (makes it easier to debug waveforms)
	mov r1, r0
	mov r2, r0
	mov r3, r0
	mov r4, r0
	mov r5, r0
	mov r6, r0
	mov r7, r0
	mov r8, r0
	mov r9, r0
	mov r10, r0
	mov r11, r0
	mov r12, r0

	// Copy vectors
	mov r1, r0
	mov r2, my_vector_table
	mov r3, 32
copy_loop:
	ld r4,[r2, 0]
	st [r1, 0], r4
	add r1, 2
	add r2, 2
	sub r3, 1
	bnz copy_loop

	// Set up stack
	mov r13, 0x17fe		// the top of the resident program's memory (applet.h)
	bl main
	bl exit
die:
	sleep
	ba die

putc:
	out [r0, 0], r4
	nop
	nop
	nop
putc.loop:
	in r4, [r0, 1]
	or r4,r4
	bz putc.loop
	ret

trace_dec:
	out [r0, 0x6000], r4
	ret

trace_char:
	out [r0, 0x6001], r4
	ret

trace_hex:
	out [r0, 0x6002], r4
	ret

exit:
	out [r0, 0x6006], r0 
	ret

__out:
	out [r4, 0], r5
	ret

__in: 
	in r2, [r4, 0]
	ret

__sleep:
	sleep
	ret	

dummy_handler:
	mov r1, 0xffff
	out [r0, 0x7001], r1
	iret

// flash_handler and audio_handler are in music.asm

// The vsync interrupt: sets vsync, and calls vblank_hook (loader.c) if an
// applet has set one, to write the frame's registers in the blank. It can
// come in the middle of the music's interrupts (music.asm lets it), so it
// keeps every register; the hook, as C does, keeps r10 - r12.
vsync_handler:
	sub r13, 20
	st [r13, 0], r1
	mov r1, 2
	out [r0, 0x7001], r1
	mov r1, 1
	st [vsync], r1
	ld r1, [vblank_hook]
	cmp r1, 0
	bz vsync_handler.done
	st [r13, 2], r2
	st [r13, 4], r3
	st [r13, 6], r4
	st [r13, 8], r5
	st [r13, 10], r6
	st [r13, 12], r7
	st [r13, 14], r8
	st [r13, 16], r9
	st [r13, 18], r15
	bl [r1, 0]
	ld r2, [r13, 2]
	ld r3, [r13, 4]
	ld r4, [r13, 6]
	ld r5, [r13, 8]
	ld r6, [r13, 10]
	ld r7, [r13, 12]
	ld r8, [r13, 14]
	ld r9, [r13, 16]
	ld r15, [r13, 18]
vsync_handler.done:
	ld r1, [r13, 0]
	add r13, 20
	iret




__subtract32:
	sub r13, 32
	st [r13, 16], r10
	st [r13, 18], r11

	ld r10, [r4, 0]
	ld r11, [r5, 0]

	sub r11, r6
	bnc __subtract32.done

	sub r10, 1

__subtract32.done:

	st [r4], r10
	st [r5], r11

	ld r10, [r13, 16]
	ld r11, [r13, 18]

	add r13, 32
	ret





	.global my_vector_table
	.global RESET_VEC
	.global HSYNC_VEC
	.global VSYNC_VEC
	.global AUDIO_VEC
	.global SPI_FLASH
	.global GPIO_VEC
	.global VECTORS
	.global start
	.global copy_loop
	.global die
	.global putc
	.global trace_dec
	.global trace_char
	.global trace_hex
	.global exit
	.global __out
	.global __in
	.global __sleep
	.global dummy_handler
	.global vsync_handler
	.global __subtract32
	.end
