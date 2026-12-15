// crawl.asm: drawing the opening crawl's rows (crawl.c), a row of the text
// at a time: its bits spread out to a byte a pixel (crawl_expand), then
// read back at the row's size into the 4 bpp picture (crawl_span). The
// pictures are in the upper bank: written with st.ex, at their byte
// addresses there.

	.section text

// void crawl_expand(const unsigned short* src, unsigned char* dst,
//		     short words, const unsigned short* nib);
//
// 'words' words of 1 bpp text (the left pixel in the top bit) to a byte a
// pixel at dst, 15 where set: each nibble, through the table 'nib' of 16
// entries of 4 bytes.
crawl_expand:
crawl_expand.word:
	ld	r8, [r4, 0]
	add	r4, 2
	mov	r9, 4
crawl_expand.nib:
	rln	r8, r8			// the next nibble to the bottom
	mov	r2, r8
	and	r2, 15
	add	r2, r2
	add	r2, r2
	add	r2, r7
	ld	r3, [r2, 0]
	st	[r5, 0], r3
	ld	r3, [r2, 2]
	st	[r5, 2], r3
	add	r5, 4
	sub	r9, 1
	bnz	crawl_expand.nib
	sub	r6, 1
	bnz	crawl_expand.word
	ret

// void crawl_span(unsigned short last, const struct crawl_row* row,
//		   const unsigned char* exp);
//
// A row of the picture, from the right: 'last' is its last word's byte
// address in the upper bank. The row
// (struct crawl_row, crawl.c) gives
//
//	 0 step_lo	a pixel to the left, in the text, 16.16 (negative)
//	 2 step_hi
//	 4 u0		where the rightmost pixel is in the text, 8.8
//	 6 n		words
//	 8 col		the colour, in each nibble
//
// and the text is at exp, a byte a pixel (crawl_expand). A word's pixels go
// in from the right, its leftmost in the bottom nibble.
crawl_span:
	sub	r13, 2
	st	[r13, 0], r10

	ld	r10, [r5, 6]		// words
	cmp	r10, 0
	bz	crawl_span.done
	ld	r7, [r5, 8]		// the colour
	ld	r3, [r5, 4]		// u0: the pixel and the fraction
	bswap	r3, r3
	mov	r2, r3
	and	r2, 0xff
	add	r2, r6			// the text's byte
	and	r3, 0xff00		// the fraction, 16 bits
	ld	r6, [r5, 2]
	ld	r5, [r5, 0]

crawl_span.word:
	ldbsx	r8, [r2]		// the rightmost: the top nibble, in the end
	add	r3, r5
	adc	r2, r6
	rln	r8, r8
	ldbsx	r9, [r2]
	or	r8, r9
	add	r3, r5
	adc	r2, r6
	rln	r8, r8
	ldbsx	r9, [r2]
	or	r8, r9
	add	r3, r5
	adc	r2, r6
	rln	r8, r8
	ldbsx	r9, [r2]
	or	r8, r9
	add	r3, r5
	adc	r2, r6
	and	r8, r7
	st.ex	[r4], r8
	sub	r4, 2
	sub	r10, 1
	bnz	crawl_span.word

crawl_span.done:
	ld	r10, [r13, 0]
	add	r13, 2
	ret

// void crawl_copy_ex(unsigned short* dst, unsigned short src, short words);
// void crawl_or_ex(unsigned short* dst, unsigned short src, short words);
//
// A row of the text, copied or ORed in, from the upper bank: src is its
// byte address there.
crawl_copy_ex:
	ld.ex	r7, [r5]
	st	[r4, 0], r7
	add	r4, 2
	add	r5, 2
	sub	r6, 1
	bnz	crawl_copy_ex
	ret

crawl_or_ex:
	ld.ex	r8, [r5]
	ld	r7, [r4, 0]
	or	r7, r8
	st	[r4, 0], r7
	add	r4, 2
	add	r5, 2
	sub	r6, 1
	bnz	crawl_or_ex
	ret

// void crawl_clear(unsigned short* dst, short words);	(words > 0)
crawl_clear:
	st	[r4, 0], r0
	add	r4, 2
	sub	r5, 1
	bnz	crawl_clear
	ret

// void crawl_clear_ex(unsigned short dst, short words);	(words > 0)
//
// dst: a byte address in the upper bank
crawl_clear_ex:
	st.ex	[r4], r0
	add	r4, 2
	sub	r5, 1
	bnz	crawl_clear_ex
	ret

	.global crawl_expand
	.global crawl_span
	.global crawl_copy_ex
	.global crawl_or_ex
	.global crawl_clear
	.global crawl_clear_ex
	.end
