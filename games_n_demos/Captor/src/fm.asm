// fm.asm: the audio interrupt and the voices of the FM synthesiser.
//
// The audio core plays a 512 sample ring buffer and interrupts each time it
// crosses into the other half. audio_handler runs sound_block() (sound.c:
// the song and the envelopes) then fm_mix, which renders 256 samples of
// every voice into fm_mixbuf and copies them into the half just played.
//
// A voice (struct fm_voice, sound.h), all 16 bit:
//
//	 0 mph	modulator phase (noise: the random value)
//	 2 minc	modulator phase increment
//	 4 cph	carrier phase (noise: a new random value each time it wraps)
//	 6 cinc	carrier phase increment
//	 8 mlev	modulator level: 32767 is an index of 2 pi
//	10 env	carrier level, moved by denv each sample
//	12 denv
//	14 mode	0 off, 1 FM, 2 noise
//
// FM sample:	m = sin(mph) * mlev / 65536 * 4
//		out = sin(cph + m) * env / 65536
//
// The sine table has 256 steps; a phase's top byte picks the step.

	.section text

AUDIO_RIGHT_PTR	equ	0x3402
AUDIO_LEFT_RAM	equ	0x3000
AUDIO_RIGHT_RAM	equ	0x3200
VOICE_SIZE	equ	16
LCG_MUL		equ	25173
LCG_ADD		equ	13849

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

	mov	r1, 4
	out	[r0, 0x7001], r1

	bl	sound_block
	bl	fm_mix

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

// Render all the voices and copy them to the audio core. Clobbers r1 - r12.
fm_mix:
	mov	r12, 256		// umulu by 256: the top byte of a phase
	mov	r10, fm_voices
	st	[fm_vp], r10
	ld	r10, [fm_n_voices]
	st	[fm_vleft], r10

fm_mix.voice:
	ld	r10, [fm_vp]
	ld	r9, [r10, 14]
	cmp	r9, 1
	bz	fm_mix.fm
	cmp	r9, 2
	bz	fm_mix.noise
	ba	fm_mix.next

fm_mix.fm:
	ld	r2, [r10, 0]
	ld	r3, [r10, 2]
	ld	r4, [r10, 4]
	ld	r5, [r10, 6]
	ld	r6, [r10, 8]
	ld	r7, [r10, 10]
	ld	r8, [r10, 12]
	mov	r1, fm_mixbuf
	mov	r11, 256

fm_mix.fm_loop:
	add	r2, r3			// modulator
	mov	r9, r2
	umulu	r9, r12
	add	r9, r9
	ld	r9, [r9, fm_sine]
	mulu	r9, r6
	add	r9, r9
	add	r9, r9
	add	r4, r5			// carrier
	add	r9, r4
	umulu	r9, r12
	add	r9, r9
	ld	r9, [r9, fm_sine]
	mulu	r9, r7
	add	r7, r8
	ld	r10, [r1, 0]		// mix
	add	r10, r9
	st	[r1, 0], r10
	add	r1, 2
	sub	r11, 1
	bnz	fm_mix.fm_loop

	ld	r10, [fm_vp]
	st	[r10, 0], r2
	st	[r10, 4], r4
	st	[r10, 10], r7
	ba	fm_mix.next

fm_mix.noise:
	ld	r2, [r10, 0]
	ld	r4, [r10, 4]
	ld	r5, [r10, 6]
	ld	r7, [r10, 10]
	ld	r8, [r10, 12]
	mov	r3, LCG_MUL
	mov	r6, LCG_ADD
	mov	r1, fm_mixbuf
	mov	r11, 256

fm_mix.noise_loop:
	add	r4, r5
	bnc	fm_mix.noise_hold
	mul	r2, r3			// a new random value
	add	r2, r6
fm_mix.noise_hold:
	mov	r9, r2
	mulu	r9, r7
	add	r7, r8
	ld	r10, [r1, 0]
	add	r10, r9
	st	[r1, 0], r10
	add	r1, 2
	sub	r11, 1
	bnz	fm_mix.noise_loop

	ld	r10, [fm_vp]
	st	[r10, 0], r2
	st	[r10, 4], r4
	st	[r10, 10], r7

fm_mix.next:
	ld	r10, [fm_vp]
	add	r10, VOICE_SIZE
	st	[fm_vp], r10
	ld	r10, [fm_vleft]
	sub	r10, 1
	st	[fm_vleft], r10
	bnz	fm_mix.voice

	// Copy to the half of the buffer the audio core is not playing,
	// emptying the mix buffer for next time
	in	r2, [r0, AUDIO_RIGHT_PTR]
	and	r2, 0x100
	xor	r2, 0x100
	mov	r1, fm_mixbuf
	mov	r11, 256
fm_mix.out:
	ld	r9, [r1, 0]
	st	[r1, 0], r0
	out	[r2, AUDIO_LEFT_RAM], r9
	out	[r2, AUDIO_RIGHT_RAM], r9
	add	r1, 2
	add	r2, 1
	sub	r11, 1
	bnz	fm_mix.out
	ret

fm_vp:
	dw	0
fm_vleft:
	dw	0

	.section hidata

fm_mixbuf:
	.times 512 db 0

	.global audio_handler
	.global fm_mix
	.global fm_mixbuf
	.end
