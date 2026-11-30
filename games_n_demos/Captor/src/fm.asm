// fm.asm: the audio interrupt and the voices of the FM synthesiser.
//
// The audio core plays a 512 sample ring buffer and interrupts each time it
// crosses into the other half. audio_handler runs sound_block() (sound.c:
// the song and the envelopes) then fm_mix, which renders 256 samples of
// every voice into fm_mixbuf and copies them into the half just played.
//
// A voice is two operators as on the OPL2: a modulator, with feedback, and
// a carrier, each with a waveform of 256 steps (a phase's top byte picks
// the step). struct fm_voice (sound.c), all 16 bit:
//
//	 0 mph	modulator phase
//	 2 minc	modulator phase increment
//	 4 cph	carrier phase
//	 6 cinc	carrier phase increment
//	 8 mlev	modulator level ...
//	10 dmlev ... moved by this each 4 samples
//	12 clev	carrier level ...
//	14 dclev ... and its change
//	16 h1	the modulator's last output ...
//	18 h2	... and the one before
//	20 fbf	feedback: (h1 + h2) * fbf / 65536 * fbg is added to the
//	22 fbg	modulator's phase
//	24 mwave modulator waveform (address)
//	26 cwave carrier waveform
//	28 mode	0 off, 1 FM, 2 additive, 3 noise (the sound effects)
//
// FM:		h = wave_m(mph + feedback) * mlev / 65536
//		out = wave_c(cph + 16 h) * clev / 65536
// additive:	out = h + wave_c(cph) * clev / 65536
//
// In fm_mix r13 - r15 are free for the voices: the stack pointer and the
// link registers wait in x120 - x122 (the C compiler does not use the
// extended registers).

	.section text

AUDIO_RIGHT_PTR	equ	0x3402
AUDIO_LEFT_RAM	equ	0x3000
AUDIO_RIGHT_RAM	equ	0x3200
VOICE_SIZE	equ	32
FM_GAIN		equ	2
LCG_MUL		equ	25173
LCG_ADD		equ	13849
FM_CLAMP	equ	16383		// 32767 / FM_GAIN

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

// Render all the voices and copy them to the audio core. Clobbers r1 - r12
// and x120 - x127.
fm_mix:
	mov	x120, r13
	mov	x121, r14
	mov	x122, r15
	mov	r12, 512		// umulu by 512: a phase's top byte, x 2
	mov	r10, fm_voices
	mov	x123, r10		// the voice
	ld	r10, [fm_n_voices]
	mov	x124, r10		// voices left

fm_mix.voice:
	mov	r10, x123
	ld	r9, [r10, 28]
	cmp	r9, 0
	bz	fm_mix.next

	ld	r2, [r10, 0]
	ld	r3, [r10, 2]
	ld	r4, [r10, 4]
	ld	r5, [r10, 6]
	ld	r6, [r10, 8]
	ld	r7, [r10, 12]
	ld	r8, [r10, 16]
	ld	r11, [r10, 18]
	ld	r13, [r10, 20]
	ld	r14, [r10, 24]
	ld	r15, [r10, 26]
	ld	r1, [r10, 22]
	mov	x125, r1		// fbg
	ld	r1, [r10, 10]
	mov	x126, r1		// dmlev
	ld	r1, [r10, 14]
	mov	x127, r1		// dclev
	mov	r1, fm_mixbuf
	cmp	r9, 1
	bz	fm_mix.fm
	cmp	r9, 2
	bz	fm_mix.add
	ba	fm_mix.noise

// Each pass does 4 samples. h1 and h2 swap places from one sample to the
// next: the newest output goes over the older one.
fm_mix.fm:
	add	r2, r3			// modulator phase, plus the feedback
	mov	r9, r8
	add	r9, r11
	mulu	r9, r13
	mul	r9, x125
	add	r9, r2
	umulu	r9, r12			// the step's byte offset
	add	r9, r14
	ld	r9, [r9, 0]
	mulu	r9, r6			// h: the modulator's output
	mov	r11, r9
	mul	r9, 16			// 4 cycles of phase at full level
	add	r4, r5			// carrier
	add	r9, r4
	umulu	r9, r12
	add	r9, r15
	ld	r9, [r9, 0]
	mulu	r9, r7
	ld	r10, [r1, 0]		// mix
	add	r10, r9
	st	[r1, 0], r10
	add	r2, r3			// modulator phase, plus the feedback
	mov	r9, r8
	add	r9, r11
	mulu	r9, r13
	mul	r9, x125
	add	r9, r2
	umulu	r9, r12			// the step's byte offset
	add	r9, r14
	ld	r9, [r9, 0]
	mulu	r9, r6			// h: the modulator's output
	mov	r8, r9
	mul	r9, 16			// 4 cycles of phase at full level
	add	r4, r5			// carrier
	add	r9, r4
	umulu	r9, r12
	add	r9, r15
	ld	r9, [r9, 0]
	mulu	r9, r7
	ld	r10, [r1, 2]		// mix
	add	r10, r9
	st	[r1, 2], r10
	add	r2, r3			// modulator phase, plus the feedback
	mov	r9, r8
	add	r9, r11
	mulu	r9, r13
	mul	r9, x125
	add	r9, r2
	umulu	r9, r12			// the step's byte offset
	add	r9, r14
	ld	r9, [r9, 0]
	mulu	r9, r6			// h: the modulator's output
	mov	r11, r9
	mul	r9, 16			// 4 cycles of phase at full level
	add	r4, r5			// carrier
	add	r9, r4
	umulu	r9, r12
	add	r9, r15
	ld	r9, [r9, 0]
	mulu	r9, r7
	ld	r10, [r1, 4]		// mix
	add	r10, r9
	st	[r1, 4], r10
	add	r2, r3			// modulator phase, plus the feedback
	mov	r9, r8
	add	r9, r11
	mulu	r9, r13
	mul	r9, x125
	add	r9, r2
	umulu	r9, r12			// the step's byte offset
	add	r9, r14
	ld	r9, [r9, 0]
	mulu	r9, r6			// h: the modulator's output
	mov	r8, r9
	mul	r9, 16			// 4 cycles of phase at full level
	add	r4, r5			// carrier
	add	r9, r4
	umulu	r9, r12
	add	r9, r15
	ld	r9, [r9, 0]
	mulu	r9, r7
	ld	r10, [r1, 6]		// mix
	add	r10, r9
	st	[r1, 6], r10
	add	r6, x126
	add	r7, x127
	add	r1, 8
	cmp	r1, fm_mixbuf + 512
	bnz	fm_mix.fm
	ba	fm_mix.store

fm_mix.add:
	add	r2, r3			// modulator, as for FM
	mov	r9, r8
	add	r9, r11
	mulu	r9, r13
	mul	r9, x125
	add	r9, r2
	umulu	r9, r12
	add	r9, r14
	ld	r9, [r9, 0]
	mulu	r9, r6
	mov	r11, r9
	add	r4, r5			// carrier, on its own
	mov	r10, r4
	umulu	r10, r12
	add	r10, r15
	ld	r10, [r10, 0]
	mulu	r10, r7
	add	r9, r10			// both are heard
	ld	r10, [r1, 0]
	add	r10, r9
	st	[r1, 0], r10
	add	r2, r3			// modulator, as for FM
	mov	r9, r8
	add	r9, r11
	mulu	r9, r13
	mul	r9, x125
	add	r9, r2
	umulu	r9, r12
	add	r9, r14
	ld	r9, [r9, 0]
	mulu	r9, r6
	mov	r8, r9
	add	r4, r5			// carrier, on its own
	mov	r10, r4
	umulu	r10, r12
	add	r10, r15
	ld	r10, [r10, 0]
	mulu	r10, r7
	add	r9, r10			// both are heard
	ld	r10, [r1, 2]
	add	r10, r9
	st	[r1, 2], r10
	add	r2, r3			// modulator, as for FM
	mov	r9, r8
	add	r9, r11
	mulu	r9, r13
	mul	r9, x125
	add	r9, r2
	umulu	r9, r12
	add	r9, r14
	ld	r9, [r9, 0]
	mulu	r9, r6
	mov	r11, r9
	add	r4, r5			// carrier, on its own
	mov	r10, r4
	umulu	r10, r12
	add	r10, r15
	ld	r10, [r10, 0]
	mulu	r10, r7
	add	r9, r10			// both are heard
	ld	r10, [r1, 4]
	add	r10, r9
	st	[r1, 4], r10
	add	r2, r3			// modulator, as for FM
	mov	r9, r8
	add	r9, r11
	mulu	r9, r13
	mul	r9, x125
	add	r9, r2
	umulu	r9, r12
	add	r9, r14
	ld	r9, [r9, 0]
	mulu	r9, r6
	mov	r8, r9
	add	r4, r5			// carrier, on its own
	mov	r10, r4
	umulu	r10, r12
	add	r10, r15
	ld	r10, [r10, 0]
	mulu	r10, r7
	add	r9, r10			// both are heard
	ld	r10, [r1, 6]
	add	r10, r9
	st	[r1, 6], r10
	add	r6, x126
	add	r7, x127
	add	r1, 8
	cmp	r1, fm_mixbuf + 512
	bnz	fm_mix.add
	ba	fm_mix.store

// Noise for the sound effects: a random value held for a phase cycle,
// smoothed by a one pole low pass (fbf: its coefficient, 0.15) and
// scaled by the carrier level (twice as loud as a carrier). mph is the generator, h1 the output.
fm_mix.noise:
	mov	r12, LCG_MUL
	mov	r3, LCG_ADD
	mov	r11, 4			// samples to the next step of the level
fm_mix.noise_loop:
	add	r4, r5			// a new random value as the phase wraps
	bnc	fm_mix.hold
	mul	r2, r12
	add	r2, r3
fm_mix.hold:
	mov	r9, r2			// then smoothed: y += (r / 2 - y) * k
	asr	r9
	sub	r9, r8
	mulu	r9, r13
	add	r9, r9
	add	r8, r9
	mov	r9, r8
	mulu	r9, r7
	add	r9, r9			// x 4: low noise sounds quiet
	add	r9, r9
	ld	r10, [r1, 0]
	add	r10, r9
	st	[r1, 0], r10
	add	r1, 2
	sub	r11, 1
	bnz	fm_mix.noise_loop
	mov	r11, 4
	add	r7, x127
	cmp	r1, fm_mixbuf + 512
	bnz	fm_mix.noise_loop
	mov	r11, 0			// (h2)
	mov	r12, 512

fm_mix.store:
	mov	r10, x123
	st	[r10, 0], r2
	st	[r10, 4], r4
	st	[r10, 8], r6
	st	[r10, 12], r7
	st	[r10, 16], r8
	st	[r10, 18], r11

fm_mix.next:
	mov	r10, x123
	add	r10, VOICE_SIZE
	mov	x123, r10
	mov	r10, x124
	sub	r10, 1
	mov	x124, r10
	bnz	fm_mix.voice

	// Copy to the half of the buffer the audio core is not playing,
	// emptying the mix buffer for next time. The voices cannot overflow
	// the mix (each is at most FM_CMAX / 2), but the patches leave a lot
	// of room: the copy is FM_GAIN times louder, clamped rather than
	// wrapping round if it gets too loud.
	in	r2, [r0, AUDIO_RIGHT_PTR]
	and	r2, 0x100
	xor	r2, 0x100
	mov	r1, fm_mixbuf
	mov	r11, 256
	mov	r12, FM_CLAMP
	mov	r13, -FM_CLAMP
fm_mix.out:
	ld	r9, [r1, 0]
	st	[r1, 0], r0
	cmp	r9, r12
	ble	fm_mix.not_high
	mov	r9, r12
fm_mix.not_high:
	cmp	r9, r13
	bge	fm_mix.not_low
	mov	r9, r13
fm_mix.not_low:
	mul	r9, FM_GAIN
	out	[r2, AUDIO_LEFT_RAM], r9
	out	[r2, AUDIO_RIGHT_RAM], r9
	add	r1, 2
	add	r2, 1
	sub	r11, 1
	bnz	fm_mix.out

	mov	r13, x120
	mov	r14, x121
	mov	r15, x122
	ret

	.section hidata

fm_mixbuf:
	.times 512 db 0

	.global audio_handler
	.global fm_mix
	.global fm_mixbuf
	.end
