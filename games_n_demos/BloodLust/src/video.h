/*
 * video.h: sprites, parallax backgrounds and copper effects for BloodLust.
 */

#ifndef VIDEO_H
#define VIDEO_H

#include "sprite_frame.h"

#define SCREEN_W	320
#define SCREEN_H	240
#define WATER_LINE	160	/* the screen is mirrored below this line: the top
				 * two thirds are the playfield */
#define RASTER_Y_OFS	16	/* screen line 0 is raster line 16 (sprite Y,
				 * copper and mirror registers use raster lines) */

/* Palette banks */
#define PAL_SPRITES	0
#define PAL_TILES	1
#define PAL_FLASH	2	/* every colour white: hit flash */

void video_init(void);

/* Sprites: call sprite_begin(), draw, then sprite_end() once per frame. */
void sprite_begin(void);
void sprite_draw(const struct sprite_frame* f, short x, short y, short pal);
void sprite_end(void);

/* Parallax: scroll the two tile layers (call once per frame). */
void parallax_update(short speed);

/* Copper: sky colours for the stage, and a white flash (frames). */
void sky_set_stage(short stage);
void sky_flash(short frames);
void sky_update(void);

/* Copy the finished frame to the hardware: call at the start of vblank */
void video_vblank(void);

/* Palettes: a bank of 16 colours (0xARGB), and the fade of every colour
 * on screen (palettes, sky and water) towards black, 0 (none) to 15 (all
 * black). Both are shown from the next vblank. */
#define PAL_FIRE	3	/* the intro's fire */
#define PAL_PICTURE	4	/* the intro's pictures: layer A */
#define PAL_PICTURE_B	5	/* and layer B */
void video_palette(short bank, const short* colours);
void video_fade(short level);

/* The intro: pictures and fire on black, with no tile layers, sky or water */
void video_intro(short on);
/* The intro's pictures, as the two background layers (16 x 16 tiles, 4
 * bits a pixel, in palettes PAL_PICTURE and PAL_PICTURE_B): each layer's
 * map (32 tiles a row, a byte a tile, at word address map_a / map_b, the
 * picture's top from row pad) and tiles (sheet_a / sheet_b, 256 pixels
 * wide). Shown from the next vblank, the picture's top left corner at
 * screen 0, y; or none (on = 0). */
void video_intro_layers(short on, unsigned short map_a, unsigned short sheet_a,
			unsigned short map_b, unsigned short sheet_b, short pad, short y);
/* A 320 pixel wide picture (4 bits a pixel, 320 pixel rows) at word
 * address addr, as five 64 pixel sprites, at screen row y */
void sprite_picture(unsigned short addr, short y, short rows, short pal);

#endif
