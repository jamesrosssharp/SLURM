/*
 * jpta.h: what the applets (applet.h) share: the screen (screen.c, in each
 * applet), flash DMA (the resident program's), and in the Kakadu level,
 * what kakadu.c (John, the map) and actors.c (enemies and power ups)
 * share.
 */

#ifndef JPTA_H
#define JPTA_H

/* The level's map, tiles and collision (gen-assets.py): level 1's, or for
 * the same level code built as another level's applet (the Makefile), that
 * level's header. It names the level's sprite and enemy headers
 * (SPRITES_HEADER, ENEMIES_HEADER) */
#ifndef LEVEL_HEADER
#define LEVEL_HEADER "level.h"
#endif
#include LEVEL_HEADER
#include "john.h"

#define SCREEN_W	320	/* 320x240 mode */
#define SCREEN_H	240

/* A map 2048 tiles across is 32768 pixels, one more than a short holds:
 * then the width is a long (the pixels themselves, 0-32767, still fit) */
#if LEVEL_W * 16L > 32767
#define LEVEL_PX_W	(LEVEL_W * 16L)
#else
#define LEVEL_PX_W	(LEVEL_W * 16)
#endif
#define LEVEL_PX_H	(LEVEL_H * 16)

/* Positions are in 1/16 pixels, in a long: the level is more pixels
 * across than a short could count in 1/16ths. Speeds are shorts. */
typedef long fx_t;
#define FX(px)		((fx_t)(px) * 16)	/* pixels to 1/16 pixels */
#define PX(v)		((short)((v) >> 4))	/* and back */

/* The map window (kakadu.c): the part of the map in memory */
#define WIN_W		32	/* columns */
#define WIN_H		24	/* rows: gen-assets.py's WIN_H too */

/* Palette banks, for 5 bpp sprites (32 colours each) */
#define PAL_JOHN	2	/* colours 32-63 */
#define PAL_KAKADU	4	/* colours 64-95 */
#define PAL_JOHN_BRIGHT	6	/* colours 96-127 */
#define PAL_TITLE	2	/* the title screen's, before the game's are loaded */
#define PAL_SHIELD	4
#define PAL_CRAWL	1	/* the opening crawl's, 4 bpp: colours 16-31 */
#define PAL_STARS	3	/* and its stars': colours 48-63 */

/*
 * John. x, y is the top left of his sprite, in 1/16 pixels; he collides
 * with the box HB_L-HB_R, HB_T-HB_B inside it (from below his hair to his
 * feet).
 */
#define HB_L		8
#define HB_R		24	/* exclusive */
#define HB_T		12	/* below his hair: the level has 32 pixel gaps */
#define HB_B		JOHN_H	/* exclusive: the row under his feet */

struct john {
	fx_t x, y;		/* 1/16 pixel */
	short vx, vy;
	short on_ground;
	short climbing;
	short ducking;		/* down held on the ground, away from ladders: he waddles, slower */
};

/* The game, kept by actors.c */
extern struct john john;
extern unsigned short score;
extern short health;		/* hearts left */
extern short hurt;		/* frames left of not being hurt again (he blinks) */
#define HURT_TIME	90		/* from being hurt */
extern short star;		/* frames left of the star: enemies can't hurt him */

#define MAX_HEALTH	3

#define KEY_UP		1	/* __in(0x1001) */
#define KEY_DOWN	2
#define KEY_LEFT	4
#define KEY_RIGHT	8
#define KEY_A		16
#define KEY_B		32

/* The resident program's: and flash_copy(), music_start() (music.h) */
void load_palette(const short* palette, int offset, int len);

/* screen.c: all sprites' rows are SPRITE_ROW words apart */
#define SPRITE_ROW	64
void sprites_begin(void);	/* then draw the frame's sprites, bottom one first */
void sprite_raw(unsigned short addr, short x, short y, short w, short h, short pal);	/* 5 bpp, at screen x, y */
void sprite_raw4(unsigned short addr, short x, short y, short w, short h, short pal);	/* 4 bpp, on the screen */
void frame_end(void);		/* show them at the next vertical blank */
void frame_wait(void);		/* or: wait for the vertical blank, */
void sprites_show(void);	/* then show them */
void sprites_off(void);		/* none, from the next vertical blank */
/* The frame being built: n_sprites, their registers (for an applet that
 * writes them itself, title.c) */
extern unsigned short shadow_x[], shadow_y[], shadow_h[], shadow_a[];
extern short n_sprites;
#define FADE_FULL	16	/* the brightest level of a fade */
void load_palette_dim(const unsigned short* pal, short first, short n, short level);
unsigned short colour_dim(unsigned short rgb, short level);	/* 0xRGB at level/FADE_FULL */
/* screen.c: a picture for the whole screen, on both background layers */
void picture_on(const unsigned char* map0, const unsigned char* map1);	/* from the next vertical blank: the maps copied to video memory */
unsigned char* picture_map(short layer);	/* the copy the layer shows (32 x 16 tiles): picture_on() copies none onto itself */
void picture_off(void);
void picture_colours(const unsigned short* pal0, const unsigned short* pal1, short level);

/* The level's music (SONG_SURFACE, SONG_UNDERGROUND, SONG_DEATH) is in its
 * header (LEVEL_HEADER), from gen-assets.py's LEVEL_SONGS */

/* The resident program's (loader.c): the score at the end of the last game,
 * and what he beat and got in the last stage, for the tally screen */
extern unsigned short last_score;
#define TALLY_LINE1	0	/* the tally screen's first line: its level's first enemy */
#define TALLY_LINE2	1	/* and second */
#define TALLY_WOMBATS	TALLY_LINE1	/* Kakadu's */
#define TALLY_COCKATOOS	TALLY_LINE2
#define TALLY_SHOPPERS	TALLY_LINE1	/* Middle Australia's */
#define TALLY_DRUNKS	TALLY_LINE2
#define TALLY_COINS	2		/* GST revenue */
#define TALLY_N		3
extern unsigned short tally[TALLY_N];

/* kakadu.c */
short solid(short x0, short y0, short x1, short y1);
void sprite_frame(short f, short x, short y, short pal);	/* a kakadu.h frame, its anchor at screen x, y */
void john_start(void);

/* actors.c */
void actors_start(void);
void actors_window(short col, short row);	/* the map window moved: col, row its top left */
short actors_update(short cam_x, short cam_y);	/* move those near the screen, and meet John: 0 if he's out of hearts */
void actors_shoot(short x, short y, short dir);	/* a shot from x, y, going left (-1) or right (1) */
void actors_draw(short cam_x, short cam_y);
void hud_draw(void);

#endif
