#!/usr/bin/env python3
#
#	gen-assets.py: build the assets for JPTA.
#
#	Outputs
#	  bundle.bin  placed in flash after the program, at byte 65024
#	              (games_n_demos/game.mk):
#	                tiles 0-255 at 4 bpp (32K bytes)    copied by the boot
#	                tiles 256-511 at 4 bpp (32K bytes)  loader to memory words
#	                                                    0x8000 and 0xc000
#	                John's frames at 5 bpp              left in flash, loaded
#	                                                    by DMA when needed
#	                the enemies, power ups and digits   loaded by DMA at the
#	                from KakaduEnemies.png at 5 bpp     start to KAKADU_RAM
#	                the two background maps (see        loaded by DMA, 32
#	                tmx2bg.py), one byte a tile         columns at a time,
#	                                                    as the view moves
#	                the title screen's sprites          loaded by DMA for the title
#	                the title music's events and        left in flash, streamed
#	                samples (INTRO.IT)                  by the music player
#	  level.h     where the maps are in flash, the tile palette and the
#	              collision tables
#	  john.h      John's frames: flash address, size and palette
#	  kakadu.h    the enemy and power up frames: where they are and their size
#	  title.h     the title screen's sprites (from Title.png): where they are
#	              and their palettes
#	  song.h      the title music (INTRO.IT, by it2stream.py): where its
#	              events and samples are in flash
#
#	The bottom 64 rows of the second tile set (tiles 448-511) are left free
#	for John: the program copies the frame on show there by DMA. The
#	KakaduEnemies.png frames go in the top half of the program's memory
#	(words 0x4000-0x7fff), which the program doesn't use.
#

import os
import sys
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmx2bg
import it2stream

FLASH_IMAGE_WORD = 0x80000		# flash word address of the image
BUNDLE_OFFSET = 65024			# bytes, see game.mk
TILESET0 = 0x8000
TILESET1 = 0xc000
FIRST_SPRITE_TILE = 448			# tiles from here on are John's
SPRITE_RAM = TILESET1 + (FIRST_SPRITE_TILE - 256) // 16 * 16 * 64
WINDOW_W = 32				# tiles: the program shows the map through a window this wide

def c_array(name, values, per_line=16, ctype="unsigned short"):
	s = "static const %s %s[%d] = {\n" % (ctype, name, len(values))
	for i in range(0, len(values), per_line):
		s += "\t" + ", ".join("0x%04x" % v for v in values[i:i + per_line]) + ",\n"
	return s + "};\n"

def rgb444(img, n):
	pal = img.getpalette()[:3 * n]
	pal += [0] * (3 * n - len(pal))
	return [(pal[i] >> 4) << 8 | (pal[i + 1] >> 4) << 4 | (pal[i + 2] >> 4) for i in range(0, 3 * n, 3)]

#
#	The level
#

w, h, firstgid, tsx, layers = tmx2bg.load_map("level1.tmx")
if w < WINDOW_W or w % 2:
	tmx2bg.fail("the map must be an even number of tiles wide, and at least %d, not %d" % (WINDOW_W, w))
tiles = tmx2bg.tileset_image(tsx)
for name, gids in layers:
	for i, gid in enumerate(gids):
		if gid and gid - firstgid >= FIRST_SPRITE_TILE:
			tmx2bg.fail("layer '%s' x=%d y=%d: tiles %d and up are kept for John's sprite"
				    % (name, i % w, i // w, FIRST_SPRITE_TILE))
bg = tmx2bg.split(w, h, firstgid, layers, tiles)

#
#	Collision: each tile is a 4x4 grid of 4x4 pixel blocks, solid where
#	at least half the pixels are. Sky and the cave background are open; so
#	are the trees and bushes, which are only decoration, and the ladders
#	(the floor at the foot of a ladder is the tile below it).
#

def gids(*ranges):
	out = set()
	for r in ranges:
		out |= set(range(r[0], r[1] + 1)) if isinstance(r, tuple) else {r}
	return {g - 1 for g in out}

OPEN = gids(1, 2, 17, 18, 109, 110, 125, 126, 134, 135, 150, 151, 205, 206, 221, 222,
	       (385, 392), (401, 406), (417, 448))
LADDERS = gids((291, 298), 303, 304, (307, 314), 319, 320, (397, 400), (413, 416))
OPEN |= LADDERS

pal = tiles.getpalette()
def colour(i):
	return pal[3 * i], pal[3 * i + 1], pal[3 * i + 2]
def is_open(i):
	r, g, b = colour(i)
	return (b > r + 60 and b > g + 60) or r + g + b < 100	# sky, or dark: the cave

tpx = tiles.load()
tile_mask = []
for t in range(512):
	mask = 0
	if t not in OPEN and (t // 16) * 16 < tiles.height:
		for by in range(4):
			for bx in range(4):
				n = sum(1 for y in range(4) for x in range(4)
					if not is_open(tpx[(t % 16) * 16 + bx * 4 + x, (t // 16) * 16 + by * 4 + y]))
				if n >= 8:
					mask |= 1 << (by * 4 + bx)
	tile_mask.append(mask)
ladder_bits = [0] * 32
for t in LADDERS:
	ladder_bits[t // 16] |= 1 << (t % 16)

#
#	John: the frames are cut from JohnSprites.png, which has them in rows
#	about 43 pixels apart and 30-33 pixels across, close enough that a
#	rectangle around one catches bits of its neighbours. So each frame is
#	the connected shapes nearest the middle of its cell.
#

JOHN_W = 33			# pixels; 11 words at 5 bpp (3 pixels a word)
JOHN_H = 43
JOHN_WORDS = JOHN_W // 3

john = Image.open("JohnSprites.png")
assert john.mode == "P"
jpx = john.load()

def shapes(y0, y1):
	"""Connected (8-way) groups of non-zero pixels in rows y0-y1: [set of (x, y)]"""
	seen = set()
	out = []
	for y in range(y0, y1):
		for x in range(john.width):
			if jpx[x, y] == 0 or (x, y) in seen:
				continue
			group, todo = set(), [(x, y)]
			seen.add((x, y))
			while todo:
				px, py = todo.pop()
				group.add((px, py))
				for dx in (-1, 0, 1):
					for dy in (-1, 0, 1):
						q = (px + dx, py + dy)
						if (0 <= q[0] < john.width and y0 <= q[1] < y1 and q not in seen
						    and jpx[q] != 0):
							seen.add(q)
							todo.append(q)
			out.append(group)
	return out

def cut_row(y0, y1):
	"""The frames in one row of the sheet, left to right, each JOHN_W x JOHN_H
	with the figure at the left and its feet on the bottom row."""
	groups = shapes(y0, y1)
	bodies = sorted((g for g in groups if len(g) > 100), key=lambda g: min(x for x, _ in g))
	centre = [sum(x for x, _ in g) / len(g) for g in bodies]
	members = [set(g) for g in bodies]
	for g in groups:
		if len(g) <= 100:
			cx = sum(x for x, _ in g) / len(g)
			members[min(range(len(bodies)), key=lambda k: abs(centre[k] - cx))] |= g
	frames = []
	for g in members:
		x0 = min(x for x, _ in g)
		x1 = max(x for x, _ in g)
		if x1 - x0 + 1 > JOHN_W:
			tmx2bg.fail("a frame in rows %d-%d is %d pixels wide, more than %d"
				    % (y0, y1, x1 - x0 + 1, JOHN_W))
		dy = JOHN_H - (y1 - y0)
		f = [[0] * JOHN_W for _ in range(JOHN_H)]
		for x, y in g:
			f[y - y0 + dy][x - x0] = jpx[x, y]
		frames.append(f)
	return frames

rows = [cut_row(0, 43), cut_row(43, 86), cut_row(86, 128)]
walk = rows[0][0:6] + rows[1][0:2]		# the walk cycle
stand = rows[2][2]
right = walk + [stand]
left = [[r[::-1] for r in f] for f in right]	# the hardware can't flip: mirror here
john_frames = right + left

def pack5(f):
	"""5 bpp, three pixels a word in bits 4:0, 9:5, 14:10, leftmost first."""
	out = []
	for row in f:
		for x in range(0, JOHN_W, 3):
			out.append(row[x] | row[x + 1] << 5 | row[x + 2] << 10)
	return out

john_data = []
for f in john_frames:
	john_data += pack5(f)

#
#	Enemies and power ups: frames cut from KakaduEnemies.png, which has
#	them packed close together, some touching. Most frames are the biggest
#	shape in a rectangle (plus shapes wholly inside it); where neighbours
#	touch, the whole rectangle. They are packed again, three pixels to a
#	word, into a sheet 64 words (192 pixels) wide like the original, the
#	sprites' 256 nibble stride.
#

KAKADU_RAM = 0x4000		# word address
KAKADU_ROWS = 256		# the most that fits, to 0x7fff

kak = Image.open("KakaduEnemies.png")
assert kak.mode == "P"
kpx = kak.load()

def kshapes(x0, y0, w, h):
	seen, out = set(), []
	for y in range(y0, y0 + h):
		for x in range(x0, x0 + w):
			if kpx[x, y] == 0 or (x, y) in seen:
				continue
			g, todo = set(), [(x, y)]
			seen.add((x, y))
			while todo:
				a, b = todo.pop()
				g.add((a, b))
				for dx in (-1, 0, 1):
					for dy in (-1, 0, 1):
						q = (a + dx, b + dy)
						if (x0 <= q[0] < x0 + w and y0 <= q[1] < y0 + h and q not in seen
						    and kpx[q] != 0):
							seen.add(q)
							todo.append(q)
			out.append(g)
	return out

def kcut(x0, y0, w, h, plain):
	if plain:
		keep = {(x, y) for y in range(y0, y0 + h) for x in range(x0, x0 + w) if kpx[x, y]}
	else:
		gs = kshapes(x0, y0, w, h)
		big = max(gs, key=len)
		keep = set(big)
		for g in gs:
			if g is not big and all(x0 < x < x0 + w - 1 and y0 < y < y0 + h - 1 for x, y in g):
				keep |= g
	bx = min(x for x, _ in keep)
	by = min(y for _, y in keep)
	f = [[0] * (max(x for x, _ in keep) - bx + 1) for _ in range(max(y for _, y in keep) - by + 1)]
	for x, y in keep:
		f[y - by][x - bx] = kpx[x, y]
	return f

DIGIT_X = [0, 12, 21, 32, 44, 59, 71, 83, 95, 108]
COIN_X = [0, 17, 29, 33, 46, 63, 75]
HEART_X = [0, 16, 34, 50, 64, 76]
KFRAMES = [
	# name, rectangle (x, y, w, h), whole rectangle (for frames touching their neighbours)
	("FLYER_R0", (0, 0, 57, 51), 0), ("FLYER_R1", (57, 2, 56, 48), 0),	# radioactive wombats
	("FLYER_L0", (1, 146, 56, 47), 0), ("FLYER_L1", (57, 143, 57, 50), 0),
	("WOMBAT_R", (113, 0, 55, 34), 0), ("WOMBAT_L", (113, 142, 53, 36), 0),
	("BIRD_R_GLIDE", (0, 103, 36, 31), 0), ("BIRD_R_UP", (36, 103, 33, 41), 0),
	("BIRD_R_CURL", (69, 103, 31, 40), 0), ("BIRD_L_CURL", (102, 103, 31, 40), 0),
	("BIRD_L_UP", (132, 103, 34, 41), 0), ("BIRD_L_GLIDE", (144, 63, 37, 31), 0),
] + [("COIN%d" % i, (COIN_X[i], 208, COIN_X[i + 1] - COIN_X[i], 16), 1) for i in range(6)] \
  + [("HEART%d" % i, (HEART_X[i], 193, HEART_X[i + 1] - HEART_X[i], 15), 1) for i in range(5)] + [
	("STAR0", (166, 99, 25, 19), 0), ("STAR1", (166, 119, 15, 21), 0),
	("STAR2", (180, 119, 10, 20), 0), ("STAR3", (166, 139, 15, 21), 0),
	("PUFF0", (93, 207, 20, 21), 0), ("PUFF1", (113, 208, 19, 22), 0),
	("PUFF2", (132, 209, 19, 16), 0), ("PUFF3", (151, 209, 19, 12), 0),
	("SHOT0", (108, 229, 9, 9), 1), ("SHOT1", (117, 229, 11, 11), 1), ("SHOT2", (128, 228, 12, 11), 1),
] + [("DIGIT%d" % i, (DIGIT_X[i], 225, DIGIT_X[i + 1] - DIGIT_X[i], 14), 1) for i in range(9)] \
  + [("DIGIT9", (0, 240, 11, 14), 1)]

kframes = [(name, kcut(*r, plain)) for name, r, plain in KFRAMES]

# Shelf packing, tallest first, each frame starting on a word (3 pixels)
SHEET_W = 192
kplace = {}
shelf_y, shelf_h, cur_x = 0, 0, 0
for name, f in sorted(kframes, key=lambda nf: -len(nf[1])):
	fw, fh = len(f[0]), len(f)
	ww = (fw + 2) // 3 * 3
	if cur_x + ww > SHEET_W:
		shelf_y += shelf_h
		shelf_h, cur_x = 0, 0
	kplace[name] = (cur_x, shelf_y)
	cur_x += ww
	shelf_h = max(shelf_h, fh)
krows = shelf_y + shelf_h
if krows > KAKADU_ROWS:
	tmx2bg.fail("the enemy frames need %d rows, more than %d" % (krows, KAKADU_ROWS))
ksheet = [[0] * SHEET_W for _ in range(krows)]
for name, f in kframes:
	x0, y0 = kplace[name]
	for y, row in enumerate(f):
		ksheet[y0 + y][x0:x0 + len(row)] = row
kak_data = []
for row in ksheet:
	for x in range(0, SHEET_W, 3):
		kak_data.append(row[x] | row[x + 1] << 5 | row[x + 2] << 10)

#
#	The title screen, from Title.png: the chain (rows 0-17, seven frames of
#	it turning, 14 pixels apart, each joining onto itself top to bottom),
#	the GST shield (the 32x32 square at SHIELD_SQ: a disc on a flat square)
#	and the title art (what's in TITLE_BOX). All are 5 bpp sprites.
#
#	The shield is the background, tiled across the screen: a copy of the
#	title's palette, darkened so the title reads over it. It and the chain
#	frames go in a sheet at the top of KAKADU_RAM (free until the game
#	starts, when the enemies are copied over them), below it the title
#	music's buffers (src/music.c, section hidata: the linker puts that at
#	the start of KAKADU_RAM), and the title art in SPRITE_RAM (free until
#	John's first frame is copied there).
#

title = Image.open("Title.png")
assert title.mode == "P"
tpx2 = title.load()

SHEET_WORDS = 64		# words a row: the sprites' 256 nibble stride
CHAIN_H = 18			# rows: the chain repeats every 18
CHAIN_W = 15			# pixels, 5 words: each frame centred in it
CHAIN_FRAMES = 7
SHIELD_SQ = (0, 76, 32)		# the shield's square: x, y, size
TITLE_BOX = (0, 19, 171, 56)	# the title art: x, y, w, h
SHIELD_REPEAT = 5		# 160 rows: see draw_shields() (title.c)
SHIELD_DIM = 0.7		# the shield's colours, times this

def pack_rows(rows, words):
	"""Rows of 5 bpp pixels, three a word, each row padded to 'words' words"""
	out = []
	for row in rows:
		row = row + [0] * (words * 3 - len(row))
		for x in range(0, words * 3, 3):
			out.append(row[x] | row[x + 1] << 5 | row[x + 2] << 10)
	return out

# The chain: frame k is centred at x = 6 + 14 k
chain = []
for k in range(CHAIN_FRAMES):
	c = 6 + 14 * k
	f = [[tpx2[x, y] if 0 <= x < title.width else 0 for x in range(c - CHAIN_W // 2, c + CHAIN_W // 2 + 1)]
	     for y in range(CHAIN_H)]
	chain.append(f)
if any((tpx2[x, CHAIN_H] != 0) != (tpx2[x, 0] != 0) for x in range(title.width)):
	tmx2bg.fail("Title.png: the chain should repeat every %d rows" % CHAIN_H)

# The shield: the whole square, repeated down a strip SHIELD_REPEAT times.
# A column of the screen is that strip from some row, then from its top
# again: two sprites, if the strip is at least as long as the rest of the
# screen after the most it can start down it (a shield less a row).
sx, sy, ss = SHIELD_SQ
SHIELD_W = SHIELD_H = ss
shield_tile = [[tpx2[sx + x, sy + y] for x in range(ss)] for y in range(ss)]
if any(v == 0 for row in shield_tile for v in row):
	tmx2bg.fail("Title.png: the shield's square has see-through pixels")
shield = shield_tile * SHIELD_REPEAT
if 240 - (len(shield) - (ss - 1)) > len(shield):
	tmx2bg.fail("a strip of %d shields is too short for two sprites to fill the screen" % SHIELD_REPEAT)
shield_rgb = [tuple(int(v * SHIELD_DIM) for v in title.getpalette()[3 * i:3 * i + 3]) for i in range(32)]

# The title art: what's in its box
bx, by, bw, bh = TITLE_BOX
art = [(x, y) for y in range(by, by + bh) for x in range(bx, bx + bw) if tpx2[x, y]]
ax0, ax1 = min(x for x, _ in art), max(x for x, _ in art)
ay0, ay1 = min(y for _, y in art), max(y for _, y in art)
TITLE_W, TITLE_H = ax1 - ax0 + 1, ay1 - ay0 + 1
art = set(art)
title_rows = [[tpx2[x, y] if (x, y) in art else 0 for x in range(ax0, ax1 + 1)] for y in range(ay0, ay1 + 1)]
if TITLE_W > SHEET_WORDS * 3 or TITLE_H > 64:
	tmx2bg.fail("the title art is %dx%d, more than %dx64" % (TITLE_W, TITLE_H, SHEET_WORDS * 3))

# The sheet at the top of KAKADU_RAM: the shield's strip down the left, and
# the chain frames side by side to the right of its top
SHIELD_WORDS = (SHIELD_W + 2) // 3
chain_rows = [sum((f[y] for f in chain), []) for y in range(CHAIN_H)]
sheet = [r + [0] * (SHIELD_WORDS * 3 - len(r)) for r in shield]
for y in range(CHAIN_H):
	sheet[y] = sheet[y] + chain_rows[y]
title_bg_data = pack_rows(sheet, SHEET_WORDS)
TITLE_BG_RAM = KAKADU_RAM + KAKADU_ROWS * SHEET_WORDS - len(title_bg_data)
MUSIC_RAM_BYTES = (TITLE_BG_RAM - KAKADU_RAM) * 2	# below it, for the music
title_art_data = pack_rows(title_rows, SHEET_WORDS)

def rgb444_list(rgb):
	return [(r >> 4) << 8 | (g >> 4) << 4 | (b >> 4) for r, g, b in rgb]

#
#	Bundle and headers
#

bundle = tmx2bg.pack4(tiles, 0) + tmx2bg.pack4(tiles, 256)
john_offset = len(bundle)
for v in john_data:
	bundle += bytes((v & 0xff, v >> 8))
kak_offset = len(bundle)
for v in kak_data:
	bundle += bytes((v & 0xff, v >> 8))
map_offset = len(bundle)
bundle += bg[0] + bg[1]
title_bg_offset = len(bundle)
for v in title_bg_data:
	bundle += bytes((v & 0xff, v >> 8))
title_art_offset = len(bundle)
for v in title_art_data:
	bundle += bytes((v & 0xff, v >> 8))

# The title music, INTRO.IT (it2stream.py): the events, then the samples,
# each followed by its padding. All of it stays in flash.
music = it2stream.convert("INTRO.IT")
if len(music["stream"]) >= 65536:
	tmx2bg.fail("INTRO.IT: %d bytes of events, more than the player can count" % len(music["stream"]))
music_offset = len(bundle)
bundle += music["stream"]
music_table = []
for s in music["samples"]:
	music_table.append((len(bundle), len(s["data"]), s["lbeg"], s["lend"]))
	bundle += it2stream.padded(s)
if music["ignored"]:
	print("INTRO.IT: not played: %s" % ", ".join("%s (%s)" % kv for kv in sorted(music["ignored"].items())))

with open("bundle.bin", "wb") as f:
	f.write(bundle)

def flash_word(offset):
	return FLASH_IMAGE_WORD + (BUNDLE_OFFSET + offset) // 2

with open("level.h", "w") as f:
	f.write("/* level.h: generated from level1.tmx by gen-assets.py, do not edit */\n\n")
	f.write("#define LEVEL_W\t\t%d\t/* tiles */\n" % w)
	f.write("#define LEVEL_H\t\t%d\n" % h)
	f.write("#define TILESET0\t0x%04x\t/* word address of tiles 0-255 */\n" % TILESET0)
	f.write("#define TILESET1\t0x%04x\t/* word address of tiles 256-511 */\n\n" % TILESET1)
	f.write("/* The two background maps, one byte per tile, row by row, 0xff where the\n")
	f.write(" * other background has the tile: LEVEL_MAP_WORDS words each in flash at\n")
	f.write(" * LEVEL_FLASH0 and LEVEL_FLASH1 (word addresses), for the program to\n")
	f.write(" * copy the part it needs to memory by DMA */\n")
	f.write("#define LEVEL_FLASH0\t0x%xUL\n" % flash_word(map_offset))
	f.write("#define LEVEL_FLASH1\t0x%xUL\n" % flash_word(map_offset + w * h))
	f.write("#define LEVEL_MAP_WORDS\t%d\n\n" % (w * h // 2))
	f.write("/* 0xRGB, 4 bits a channel */\n")
	f.write(c_array("tiles_palette", rgb444(tiles, 16)))
	f.write("\n/* Collision, for tiles 0-511: bit (y * 4 + x) is set where the 4x4 pixel\n")
	f.write(" * block x, y of the tile is solid */\n")
	f.write(c_array("tile_solid", tile_mask))
	f.write("\n/* Ladders: bit (t %% 16) of word t / 16 is set for a ladder tile t; the\n")
	f.write(" * left hand tile of each ladder is the even one */\n")
	f.write(c_array("tile_ladder", ladder_bits))

with open("john.h", "w") as f:
	f.write("/* john.h: generated from JohnSprites.png by gen-assets.py, do not edit */\n\n")
	f.write("/* Frames of JOHN_W x JOHN_H pixels at 5 bpp, JOHN_WORDS words a row,\n")
	f.write(" * one after another in flash from JOHN_FLASH (a word address) */\n")
	f.write("#define JOHN_FLASH\t0x%xUL\n" % flash_word(john_offset))
	f.write("#define JOHN_W\t\t%d\n" % JOHN_W)
	f.write("#define JOHN_H\t\t%d\n" % JOHN_H)
	f.write("#define JOHN_WORDS\t%d\n" % JOHN_WORDS)
	f.write("#define JOHN_FRAME_WORDS\t%d\n\n" % (JOHN_WORDS * JOHN_H))
	f.write("/* Frames: the walk cycle then standing, facing right, then the same facing left */\n")
	f.write("#define JOHN_WALK\t0\n#define JOHN_WALK_FRAMES\t%d\n" % len(walk))
	f.write("#define JOHN_STAND\t%d\n" % len(walk))
	f.write("#define JOHN_LEFT\t%d\t/* add to face left */\n" % len(right))
	f.write("#define JOHN_FRAMES\t%d\n\n" % len(john_frames))
	f.write("/* Video memory for frames on show (tiles 448-511 of the tile set): rows\n")
	f.write(" * 64 words apart, the sprite's 256 nibble stride */\n")
	f.write("#define SPRITE_RAM\t0x%04x\n\n" % SPRITE_RAM)
	f.write("/* 0xRGB, 4 bits a channel; colour 0 is see-through */\n")
	f.write(c_array("john_palette", rgb444(john, 32)))
	f.write("\n/* The same, half way to white: for flashing while he has a star */\n")
	bright = []
	for c in rgb444(john, 32):
		ch = [(c >> k) & 15 for k in (8, 4, 0)]
		ch = [v + (15 - v + 1) // 2 for v in ch]
		bright.append(ch[0] << 8 | ch[1] << 4 | ch[2])
	f.write(c_array("john_bright_palette", bright))

with open("kakadu.h", "w") as f:
	f.write("/* kakadu.h: generated from KakaduEnemies.png by gen-assets.py, do not edit */\n\n")
	f.write("/* The frames, at 5 bpp in rows 64 words apart: copy KAKADU_WORDS words\n")
	f.write(" * from flash at KAKADU_FLASH to KAKADU_RAM (word addresses) */\n")
	f.write("#define KAKADU_FLASH\t0x%xUL\n" % flash_word(kak_offset))
	f.write("#define KAKADU_RAM\t0x%04x\n" % KAKADU_RAM)
	f.write("#define KAKADU_WORDS\t%d\n\n" % len(kak_data))
	f.write("struct kframe {\n\tunsigned short addr;\t/* word address of the top left corner */\n")
	f.write("\tshort w, h;\t\t/* pixels */\n};\n\n")
	f.write("enum {\n")
	for name, _ in kframes:
		f.write("\tK_%s,\n" % name)
	f.write("\tK_FRAMES\n};\n\n")
	f.write("static const struct kframe kframes[K_FRAMES] = {\n")
	for name, fr in kframes:
		x0, y0 = kplace[name]
		f.write("\t{ 0x%04x, %2d, %2d },\t/* %s */\n" % (KAKADU_RAM + y0 * 64 + x0 // 3, len(fr[0]), len(fr), name))
	f.write("};\n\n")
	f.write("/* 0xRGB, 4 bits a channel; colour 0 is see-through */\n")
	f.write(c_array("kakadu_palette", rgb444(kak, 32)))

with open("title.h", "w") as f:
	f.write("/* title.h: generated from Title.png by gen-assets.py, do not edit */\n\n")
	f.write("/* All 5 bpp, in rows 64 words apart. Copy TITLE_BG_WORDS words from flash\n")
	f.write(" * at TITLE_BG_FLASH to TITLE_BG_RAM (the shield and the chain), and\n")
	f.write(" * TITLE_ART_WORDS from TITLE_ART_FLASH to TITLE_ART_RAM (word addresses) */\n")
	f.write("#define TITLE_BG_FLASH\t0x%xUL\n" % flash_word(title_bg_offset))
	f.write("#define TITLE_BG_RAM\t0x%04x\n" % TITLE_BG_RAM)
	f.write("#define TITLE_BG_WORDS\t%d\n" % len(title_bg_data))
	f.write("#define TITLE_ART_FLASH\t0x%xUL\n" % flash_word(title_art_offset))
	f.write("#define TITLE_ART_RAM\t0x%04x\n" % SPRITE_RAM)
	f.write("#define TITLE_ART_WORDS\t%d\n\n" % len(title_art_data))
	f.write("/* The GST shield, SHIELD_W x SHIELD_H, the background: SHIELD_STRIP_H\n")
	f.write(" * rows of them one under another */\n")
	f.write("#define SHIELD_ADDR\t0x%04x\n" % TITLE_BG_RAM)
	f.write("#define SHIELD_W\t%d\n#define SHIELD_H\t%d\n" % (SHIELD_W, SHIELD_H))
	f.write("#define SHIELD_STRIP_H\t%d\n\n" % len(shield))
	f.write("/* The chain: CHAIN_FRAMES frames of it turning, side by side, each\n")
	f.write(" * CHAIN_W x CHAIN_H and joining onto itself top to bottom */\n")
	f.write("#define CHAIN_ADDR\t0x%04x\n" % (TITLE_BG_RAM + SHIELD_WORDS))
	f.write("#define CHAIN_W\t\t%d\n#define CHAIN_H\t\t%d\n" % (CHAIN_W, CHAIN_H))
	f.write("#define CHAIN_FRAME_WORDS\t%d\t/* from one frame to the next */\n" % (CHAIN_W // 3))
	f.write("#define CHAIN_FRAMES\t%d\n\n" % CHAIN_FRAMES)
	f.write("/* The title art */\n")
	f.write("#define TITLE_W\t\t%d\n#define TITLE_H\t\t%d\n\n" % (TITLE_W, TITLE_H))
	f.write("/* 0xRGB, 4 bits a channel; colour 0 is see-through (and title_palette[0]\n")
	f.write(" * is the screen's background). The chain and the title art use\n")
	f.write(" * title_palette, the shield shield_palette */\n")
	f.write(c_array("title_palette", rgb444(title, 32)))
	f.write("\n")
	f.write(c_array("shield_palette", rgb444_list(shield_rgb)))

with open("song.h", "w") as f:
	f.write("/* song.h: generated from INTRO.IT by gen-assets.py (it2stream.py), do not edit */\n\n")
	f.write("#ifndef SONG_H\n#define SONG_H\n\n")
	f.write("#define MUSIC_FLASH\t0x%xUL\t/* flash word address of the events */\n" % flash_word(music_offset))
	f.write("#define MUSIC_STREAM_BYTES\t%d\n" % len(music["stream"]))
	f.write("#define MUSIC_CHANNELS\t%d\n" % music["channels"])
	f.write("#define MUSIC_SAMPLES\t%d\n" % len(music["samples"]))
	f.write("#define MUSIC_PAD\t%d\t/* bytes after each sample in flash */\n" % it2stream.PAD)
	f.write("#define MUSIC_RAM_BYTES\t%d\t/* the most the player's buffers (hidata) can take */\n\n" % MUSIC_RAM_BYTES)
	f.write("/* The samples: flash word address, length, loop (end == length: none) */\n")
	f.write("static const struct music_sample {\n")
	f.write("\tunsigned long flash;\n\tunsigned long length, loop_start, loop_end;\n")
	f.write("} MUSIC_SAMPLE[MUSIC_SAMPLES] = {\n")
	for (off, n, lb, le) in music_table:
		f.write("\t{ 0x%xUL, %dUL, %dUL, %dUL },\n" % (flash_word(off), n, lb, le))
	f.write("};\n\n#endif\n")
