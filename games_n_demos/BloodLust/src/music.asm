// music.asm: the audio and flash interrupts of BloodLust's music (music.c).
//
// The audio core plays a 512 sample ring buffer and interrupts each time it
// crosses into the other half. audio_handler mixes 256 samples of each
// channel sounding into music_mixbuf, copies them through a low pass
// filter into the half just played, then calls music_block() (music.c),
// which queues the flash reads for the next block and starts the first.
// flash_handler starts each of the others as the one before it is done.
//
// The mixing and the filter are JPTA's (games_n_demos/JPTA/src/music.asm).
//
// A channel (struct mix_chan, music.c), all 16 bit:
//
//	 0 ptr		the next sample byte (signed 8 bit)
//	 2 frac		the fraction of the way to the byte after
//	 4 step_frac	bytes a sample, 16.16
//	 6 step_int
//	 8 vol		0 - 28
//	10 active

	.section text

AUDIO_RIGHT_PTR	equ	0x3402
AUDIO_LEFT_RAM	equ	0x3000
AUDIO_RIGHT_RAM	equ	0x3200
INT_CLEAR	equ	0x7001
INT_AUDIO	equ	4
INT_FLASH	equ	8
CHAN_SIZE	equ	12
DMA_SIZE	equ	8

audio_handler:
	sub	r13, 26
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

	bl	music_mix
	bl	music_block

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
	add	r13, 26
	iret

// Mix the channels and copy them to the audio core. Clobbers r1 - r12.
//
// Each output sample is between the sample byte a channel is at (s0) and
// the next (s1), as far as the fraction (frac) says: s0 vol + (s1 - s0)
// vol frac, the second part as (s1 - s0) 2vol (it fits 16 bits) times
// frac / 2 (so that it is positive), the high half of a signed multiply
// (mulu). The reads (music.c) take in the byte after the last.
// s3m2stream.py's loudest() mixes the same way.
music_mix:
	mov	r12, mix_chans
	ld	r11, [mix_n_chans]

music_mix.chan:
	ld	r9, [r12, 10]
	cmp	r9, 0
	bz	music_mix.next
	ld	r2, [r12, 0]
	ld	r3, [r12, 2]
	ld	r4, [r12, 4]
	ld	r5, [r12, 6]
	ld	r6, [r12, 8]
	mov	r1, r6
	add	r1, r1			// 2 vol
	mov	x120, r1
	mov	r1, music_mixbuf
	mov	r7, 256

music_mix.loop:
	ldbsx	r9, [r2]		// s0
	ldbsx	r8, [r2, 1]		// s1
	sub	r8, r9
	mul	r8, x120		// (s1 - s0) 2 vol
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
	bnz	music_mix.loop

	st	[r12, 0], r2
	st	[r12, 2], r3

music_mix.next:
	add	r12, CHAN_SIZE
	sub	r11, 1
	bnz	music_mix.chan

// Copy the block mixed to the half of the buffer the audio core is not
// playing (the song is mono), emptying the mix buffer for the next.
//
// On the way it goes through a low pass filter, to take the edge off the
// harmonics the mixing makes: two one pole stages, each y += 3/4 (x - y)
// (-3 dB at 5.4 kHz; the two, about 3.5 kHz, and -12 dB an octave above).
// Each y is kept at half the scale (music_lp, music_lp2), so that x - y
// can't overflow. For one stage, or another cutoff: with one asr in a
// stage it is about 2.7 kHz, with three 8.1 kHz.
	in	r2, [r0, AUDIO_RIGHT_PTR]
	and	r2, 0x100
	xor	r2, 0x100
	mov	r1, music_mixbuf
	ld	r3, [music_lp]
	ld	r4, [music_lp2]
	mov	r11, 256
music_mix.out:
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
	bnz	music_mix.out
	st	[music_lp], r3
	st	[music_lp2], r4
	ret

// A flash read is done: start the next one queued (dma_q, music.c)
flash_handler:
	sub	r13, 4
	st	[r13, 0], r1
	st	[r13, 2], r2

	mov	r1, INT_FLASH
	out	[r0, INT_CLEAR], r1

	ld	r1, [dma_busy]
	cmp	r1, 0
	bz	flash_handler.done
	ld	r1, [dma_i]
	add	r1, 1
	st	[dma_i], r1
	ld	r2, [dma_n]
	cmp	r1, r2
	bz	flash_handler.last

	add	r1, r1			// x DMA_SIZE
	add	r1, r1
	add	r1, r1
	add	r1, dma_q
	ld	r2, [r1, 0]
	out	[r0, 0x4000], r2	// flash address
	ld	r2, [r1, 2]
	out	[r0, 0x4001], r2
	ld	r2, [r1, 4]
	out	[r0, 0x4005], r2	// memory (word) address
	ld	r2, [r1, 6]
	out	[r0, 0x4006], r2	// words - 1
	mov	r2, 1
	out	[r0, 0x4002], r2	// go
	ba	flash_handler.done

flash_handler.last:
	st	[dma_busy], r0

flash_handler.done:
	ld	r1, [r13, 0]
	ld	r2, [r13, 2]
	add	r13, 4
	iret

	.section hidata

music_mixbuf:
	.times 512 db 0
music_lp:				// the filter's stages' last outputs, at half scale
	.times 2 db 0
music_lp2:
	.times 2 db 0

	.global audio_handler
	.global flash_handler
	.global music_mix
	.global music_mixbuf
	.end
