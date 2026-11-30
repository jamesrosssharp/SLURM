// intro.asm: the intro's fire, drawn into the upper bank (intro.c).

	.section text

FIRE_W		equ	160		// cells a row: a byte (2 pixels) each
FIRE_H		equ	32
FIRE_SKIP	equ	2		// the cold cells between rows of heat
TILES_UPPER	equ	0x8000		// the tile set (word 0xc000): byte 0x18000,
					// 0x8000 into the upper bank
ROW_BYTES	equ	160		// 320 pixels

// fire_blit(heat (r4), table (r5)): each cell of heat (0 - 63, FIRE_W a
// row, FIRE_SKIP between rows) through the table to a byte of two pixels,
// written to two rows of pixels. Uses r1 - r9 (r10 - r12 are the caller's).
fire_blit:
	mov	r6, TILES_UPPER		// the even row of pixels
	mov	r8, FIRE_H
fire_blit.row:
	mov	r7, r6			// and the odd one
	add	r7, ROW_BYTES
	mov	r3, FIRE_W
fire_blit.cell:
	ldb	r9, [r4]
	add	r9, r5
	ldb	r9, [r9]
	stb.ex	[r6], r9
	stb.ex	[r7], r9
	add	r4, 1
	add	r6, 1
	add	r7, 1
	sub	r3, 1
	bnz	fire_blit.cell
	add	r4, FIRE_SKIP
	add	r6, ROW_BYTES		// over the odd row
	sub	r8, 1
	bnz	fire_blit.row
	ret

	.global fire_blit
	.end
