// music.asm: the audio and flash interrupts of the title music (music.c),
// BloodLust's.
//
// The audio core plays a 512 sample ring buffer and interrupts each time it
// crosses into the other half. audio_handler makes sure the next block is
// all read and mixed (music_finish(), music.c: it always should be),
// copies it from music_mixbuf into the half just played (music_out), then
// calls music_block() (music.c), which queues the flash reads for the next
// block and starts the first. flash_handler starts each of the others as
// the one before it is done, then mixes the channel that one read into
// music_mixbuf (music_mix_one) while the next is read. A read that isn't
// the music's (flash_copy(), main.c) sets flash_complete.
//
// A channel (struct mix_chan, music.c), all 16 bit:
//
//	 0 ptr		the next sample byte (signed 8 bit)
//	 2 frac		the fraction of the way to the byte after
//	 4 step_frac	bytes a sample, 16.16
//	 6 step_int
//	 8 vol		0 - 63
//	10 active
//
// A read (struct dma, music.c): 0 flash address lo, 2 hi, 4 memory (word)
// address, 6 words - 1, 8 the channel to mix when it's done (0: none)

	.section text

AUDIO_RIGHT_PTR	equ	0x3402
AUDIO_LEFT_RAM	equ	0x3000
AUDIO_RIGHT_RAM	equ	0x3200
INT_ENABLE	equ	0x7000
INT_CLEAR	equ	0x7001
INT_VSYNC	equ	2
INT_AUDIO	equ	4
INT_FLASH	equ	8

// The mixing takes long enough (a block's, 30-40k cycles, more than the
// vertical blank) that the vsync interrupt mustn't wait for it, or the
// frame's registers (vblank_hook, top.asm) would go out after the blank
// and tear the screen. So while they mix, the handlers let it in, and only
// it: they mask the others, which stay pending until the mask is put back,
// and turn the interrupts on. An interrupt overwrites the interrupt link
// register (r14) and the copy of the flags and imm that iret restores, so
// the handlers keep those, and the mask, on the stack (26, 28, 30), and
// put them back with the interrupts off again.

audio_handler:
	sub	r13, 32
	st	[r13, 0], r1
	st	[r13, 2], r2
	st	[r13, 4], r3
	st	[r13, 6], r4
	st	[r13, 8], r5
	st	[r13, 10], r6
	st	[r13, 12], r7
	st	[r13, 14], r8
	st	[r13, 16], r9
	st	[r13, 18], r10
	st	[r13, 20], r11
	st	[r13, 22], r12
	st	[r13, 24], r15

	mov	r1, INT_AUDIO
	out	[r0, INT_CLEAR], r1

	stix	r2			// vsync may come while mixing
	st	[r13, 26], r2
	st	[r13, 28], r14
	in	r2, [r0, INT_ENABLE]
	st	[r13, 30], r2
	mov	r2, INT_VSYNC
	out	[r0, INT_ENABLE], r2
	sti
	bl	music_finish
	bl	music_out
	bl	music_block
	cli				// and no more
	ld	r2, [r13, 30]
	out	[r0, INT_ENABLE], r2
	ld	r14, [r13, 28]
	ld	r2, [r13, 26]
	rsix	r2

	ld	r1, [r13, 0]
	ld	r2, [r13, 2]
	ld	r3, [r13, 4]
	ld	r4, [r13, 6]
	ld	r5, [r13, 8]
	ld	r6, [r13, 10]
	ld	r7, [r13, 12]
	ld	r8, [r13, 14]
	ld	r9, [r13, 16]
	ld	r10, [r13, 18]
	ld	r11, [r13, 20]
	ld	r12, [r13, 22]
	ld	r15, [r13, 24]
	add	r13, 32
	iret

// Mix the channel at r12 into music_mixbuf, moving it on a block. Each
// output sample is between the sample byte it is at (s0) and the next
// (s1), as far as the fraction (frac) says: s0 vol + (s1 - s0) vol frac,
// the second part as (s1 - s0) 2vol (it fits 16 bits) times frac / 2 (so
// that it is positive), the high half of a signed multiply (mulu). The
// reads (music.c) take in the byte after the last.
// Clobbers r1 - r11.
music_mix_one:
	ld	r9, [r12, 10]
	cmp	r9, 0
	bz	music_mix_one.done
	ld	r2, [r12, 0]
	ld	r3, [r12, 2]
	ld	r4, [r12, 4]
	ld	r5, [r12, 6]
	ld	r6, [r12, 8]
	mov	r11, r6
	add	r11, r11		// 2 vol
	mov	r1, music_mixbuf
	mov	r7, 256

music_mix_one.loop:
	ldbsx	r9, [r2]		// s0
	ldbsx	r8, [r2, 1]		// s1
	sub	r8, r9
	mul	r8, r11			// (s1 - s0) 2 vol
	mov	r10, r3
	lsr	r10			// frac / 2
	mulu	r8, r10			// (s1 - s0) vol frac
	mul	r9, r6			// s0 vol
	add	r9, r8
	ld	r10, [r1, 0]
	add	r10, r9
	st	[r1, 0], r10
	add	r3, r4			// on a step
	adc	r2, r5
	add	r1, 2
	sub	r7, 1
	bnz	music_mix_one.loop

	st	[r12, 0], r2
	st	[r12, 2], r3
music_mix_one.done:
	ret

// music_mix_chan(struct mix_chan* m), from C (music_finish()): r4
music_mix_chan:
	sub	r13, 8
	st	[r13, 0], r10
	st	[r13, 2], r12
	st	[r13, 4], r15
	st	[r13, 6], r11
	mov	r12, r4
	bl	music_mix_one
	ld	r10, [r13, 0]
	ld	r12, [r13, 2]
	ld	r15, [r13, 4]
	ld	r11, [r13, 6]
	add	r13, 8
	ret

// Copy the block mixed to the half of the buffer the audio core is not
// playing (the song is mono), emptying the mix buffer for the next.
//
// On the way it goes through a low pass filter, to take the edge off the
// harmonics the mixing makes (it steps through the samples, unsmoothed):
// two one pole stages, each y += 3/4 (x - y) (-3 dB at 5.4 kHz; the two,
// about 3.5 kHz, and -12 dB an octave above). Each y is kept at half the
// scale (music_lp, music_lp2), so that x - y can't overflow. For one
// stage, or another cutoff: with one asr in a stage it is about 2.7 kHz,
// with three 8.1 kHz.
// Clobbers r1 - r4, r9 - r11.
music_out:
	in	r2, [r0, AUDIO_RIGHT_PTR]
	and	r2, 0x100
	xor	r2, 0x100
	mov	r1, music_mixbuf
	ld	r3, [music_lp]
	ld	r4, [music_lp2]
	mov	r11, 256
music_out.loop:
	ld	r9, [r1, 0]
	st	[r1, 0], r0
	asr	r9			// x / 2
	sub	r9, r3			// d = x / 2 - y
	mov	r10, r9
	asr	r10			// d / 4
	asr	r10
	sub	r9, r10			// y += 3/4 d
	add	r3, r9
	mov	r9, r3			// the second stage, from the first's y
	sub	r9, r4
	mov	r10, r9
	asr	r10
	asr	r10
	sub	r9, r10
	add	r4, r9
	mov	r9, r4
	add	r9, r9			// back to the full scale
	out	[r2, AUDIO_LEFT_RAM], r9
	out	[r2, AUDIO_RIGHT_RAM], r9
	add	r1, 2
	add	r2, 1
	sub	r11, 1
	bnz	music_out.loop
	st	[music_lp], r3
	st	[music_lp2], r4
	ret

// A flash read is done: start the next one queued (dma_q, music.c), then
// mix the channel this one read
flash_handler:
	sub	r13, 32
	st	[r13, 0], r1
	st	[r13, 2], r2
	st	[r13, 4], r3

	mov	r1, INT_FLASH
	out	[r0, INT_CLEAR], r1

	ld	r1, [dma_busy]
	cmp	r1, 0
	bz	flash_handler.other
	ld	r1, [dma_i]
	mov	r2, r1			// x 10, the size of a read
	add	r2, r2
	add	r2, r2
	add	r2, r1
	add	r2, r2
	add	r2, dma_q
	ld	r3, [r2, 8]		// its channel
	add	r1, 1
	st	[dma_i], r1
	ld	r2, [dma_n]
	cmp	r1, r2
	bz	flash_handler.last

	mov	r2, r1			// x 10
	add	r2, r2
	add	r2, r2
	add	r2, r1
	add	r2, r2
	add	r2, dma_q
	ld	r1, [r2, 0]
	out	[r0, 0x4000], r1	// flash address
	ld	r1, [r2, 2]
	out	[r0, 0x4001], r1
	ld	r1, [r2, 4]
	out	[r0, 0x4005], r1	// memory (word) address
	ld	r1, [r2, 6]
	out	[r0, 0x4006], r1	// words - 1
	mov	r1, 1
	out	[r0, 0x4002], r1	// go
	ba	flash_handler.mix

flash_handler.last:
	st	[dma_busy], r0

flash_handler.mix:
	cmp	r3, 0
	bz	flash_handler.done
	st	[r13, 6], r4
	st	[r13, 8], r5
	st	[r13, 10], r6
	st	[r13, 12], r7
	st	[r13, 14], r8
	st	[r13, 16], r9
	st	[r13, 18], r10
	st	[r13, 20], r12
	st	[r13, 22], r15
	st	[r13, 24], r11
	mov	r12, r3
	stix	r2			// vsync may come while mixing
	st	[r13, 26], r2
	st	[r13, 28], r14
	in	r2, [r0, INT_ENABLE]
	st	[r13, 30], r2
	mov	r2, INT_VSYNC
	out	[r0, INT_ENABLE], r2
	sti
	bl	music_mix_one
	cli				// and no more
	ld	r2, [r13, 30]
	out	[r0, INT_ENABLE], r2
	ld	r14, [r13, 28]
	ld	r2, [r13, 26]
	rsix	r2
	ld	r4, [r13, 6]
	ld	r5, [r13, 8]
	ld	r6, [r13, 10]
	ld	r7, [r13, 12]
	ld	r8, [r13, 14]
	ld	r9, [r13, 16]
	ld	r10, [r13, 18]
	ld	r12, [r13, 20]
	ld	r15, [r13, 22]
	ld	r11, [r13, 24]
	ba	flash_handler.done

flash_handler.other:
	mov	r1, 1
	st	[flash_complete], r1

flash_handler.done:
	ld	r1, [r13, 0]
	ld	r2, [r13, 2]
	ld	r3, [r13, 4]
	add	r13, 32
	iret

	.section musicbuf

music_mixbuf:
	.times 512 db 0
music_lp:				// the filter's stages' last outputs, at half scale
	.times 2 db 0
music_lp2:
	.times 2 db 0

	.global audio_handler
	.global flash_handler
	.global music_mix_chan
	.global music_mixbuf
	.end
