/* Title.h: sprite sheet sheet, made by tools/spriter; don't edit */

#ifndef SPRITESHEET_TITLE_H
#define SPRITESHEET_TITLE_H

/* Title.bin: 88 rows of 64 words (192 pixels at 5 bpp), 5632 words in all;
 * Title_pal.bin: 32 colours, RGB444 (colour 0 is see-through) */
#define SHEET_BPP	5
#define SHEET_WIDTH	192
#define SHEET_HEIGHT	88
#define SHEET_STRIDE	64	/* words a row */
#define SHEET_WORDS	5632

static const unsigned short sheet_palette[32] = {
	0x000, 0x000, 0x005, 0x007, 0x008, 0x00b, 0x00d, 0x500, 0x00f, 0x700, 0xa00, 0x343, 0xc00, 0xe00, 0x33f, 0xf00, 0x555, 0x666, 0x66f, 0x777, 0xf44, 0x888, 0x78f, 0xf66, 0x99f, 0xaaa, 0xf88, 0xbbb, 0xbbf, 0xddf, 0xedd, 0xfff
};

/* The frames: where they are in the sheet (pixels); ox, oy: where that
 * picture goes in the sprite's frame (what cropping took off the left
 * and top: draw it at the frame's x + ox, y + oy); the word it starts
 * at, and the words a row of it takes */
struct sheet_frame { short x, y, w, h, ox, oy; unsigned long word; unsigned short words; };
static const struct sheet_frame sheet_frames[10] = {
	{ 30, 0, 11, 19, 1, 0, 10, 4 },	/* 0: chain walk right 0 */
	{ 96, 0, 9, 19, 2, 0, 32, 3 },	/* 1: chain walk right 1 */
	{ 48, 0, 11, 19, 1, 0, 16, 4 },	/* 2: chain walk right 2 */
	{ 0, 0, 13, 19, 0, 0, 0, 5 },	/* 3: chain walk right 3 */
	{ 63, 0, 11, 19, 1, 0, 21, 4 },	/* 4: chain walk right 4 */
	{ 111, 0, 9, 19, 2, 0, 37, 3 },	/* 5: chain walk right 5 */
	{ 78, 0, 11, 19, 1, 0, 26, 4 },	/* 6: chain walk right 6 */
	{ 15, 0, 13, 19, 0, 0, 5, 5 },	/* 7: chain walk right 7 */
	{ 0, 32, 171, 56, 0, 0, 2048, 57 },	/* 8: gimmeaname12345 walk right 0 */
	{ 126, 0, 32, 32, 0, 0, 42, 11 },	/* 9: gimmeaname12345 walk left 0 */
};

#define SHEET_CHAIN_WALK_RIGHT_0	0
#define SHEET_CHAIN_WALK_RIGHT_1	1
#define SHEET_CHAIN_WALK_RIGHT_2	2
#define SHEET_CHAIN_WALK_RIGHT_3	3
#define SHEET_CHAIN_WALK_RIGHT_4	4
#define SHEET_CHAIN_WALK_RIGHT_5	5
#define SHEET_CHAIN_WALK_RIGHT_6	6
#define SHEET_CHAIN_WALK_RIGHT_7	7
#define SHEET_GIMMEANAME12345_WALK_RIGHT_0	8
#define SHEET_GIMMEANAME12345_WALK_LEFT_0	9

#endif
