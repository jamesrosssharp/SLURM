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
#	                John's and Pete's frames, 5 bpp     left in flash, loaded
#	                                                    by DMA when needed
#	                each level's enemies, power ups     loaded by DMA at the
#	                and digits (sprites/kakadu_sheet    start to KAKADU_RAM,
#	                .xml, sprites/level2_sheet.xml),    and any that don't
#	                5 bpp                               fit to KAKADU_VRAM
#	                the two background maps (see        loaded by DMA, 32
#	                tmx2bg.py), one byte a tile         columns at a time,
#	                                                    as the view moves
#	                the title screen's sprites          loaded by DMA for the title
#	                the music's events and samples      left in flash, streamed
#	                (INTRO.IT, JPTE_1.IT's tunes, and   by the music player
#	                ozzy_squeeze.it)
#	                the sound effects (sfx.py)          the same
#	                the opening crawl: its tables and   loaded by DMA for the
#	                text, "A long time ago...", and     crawl
#	                its picture with the stars
#	  level.h     level 1 (and level2.h, level 2, Middle Australia, the
#	              same): where the maps are in flash, the tile palette and the
#	              collision tables, where John starts, where the
#	              enemies and power ups are in flash (the map's 'actors'
#	              objects), where the stage is cleared (its clear_x), and
#	              where underground starts (its underground_y), and its
#	              sprites' headers (SPRITES_HEADER, ENEMIES_HEADER)
#
#	Level 1 is the map named by $LEVEL (the Makefile's LEVEL), or
#	level1_3.tmx; level 2 is level2.tmx. Level 1's tile set is at the
#	start of the bundle (the boot loader copies it); level 2's is with its
#	maps.
#	  john.h      the players' frames: flash address, size and palette
#	              (sprites/john_right_*_sheet.xml, sprites/peter_sheet.xml)
#	  kakadu.h    the enemy and power up frames: where they are and their size
#	              (and kakadu2.h, Middle Australia's, the same)
#	  enemies.h   the enemies (enemies/*.xml, made with tools/enemyed; and
#	              enemies2.h, Middle Australia's, from enemies2/*.xml): their
#	              scripts, compiled, for enemyvm, and their sprites'
#	              animations (which frames of kakadu.h, how long each shows,
#	              their guns)
#	  title.h     the title screen's sprites (sprites/title_sheet.xml): where they are
#	              and their palettes
#	  song.h      the music (SONGS, by it2stream.py): where their
#	              events and samples are in flash; and the sound
#	              effects (SFX_*, sfx.py)
#	  crawl.h     the opening crawl (in the font from Captor, Font.png):
#	              where its tables, text and picture are
#	  ranger.h    the Kakadu level's intro screen (ranger.png, with words
#	              over it): its tiles, maps and palettes
#	  suburb.h    Middle Australia's (level 2's) intro screen (suburb.png),
#	              the same
#	  gameover.h  the game over screen (gameover.png), the same
#	  tally.h     the tally screen after a stage (tally.png), the same
#	  tally2.h    Middle Australia's tally screen (tally2.png), the same,
#	              with tally.h's C names
#	  explain.h   after the game over screen: PleaseExplain.png in 30
#	              colours, the same, but each colour on one layer
#	  won.h       after the last stage: Won1.png in 30 colours, the same,
#	              and the karaoke's lines and the times of their syllables
#
#	The bottom 64 rows of the second tile set (tiles 448-511) are left free
#	for John: the program copies the frame on show there by DMA. The
#	enemy and power up frames go in the top half of the program's memory
#	(words 0x4000-0x7fff), which the program doesn't use, and those that
#	don't fit there in the video memory between the last tile of the
#	level's tile set and John's (KAKADU_VRAM, each level's own).
#

import os
import re
import sys
import struct
import types
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmx2bg
import it2stream
import sfx
import tileclass

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tools", "enemyed"))
import enemyxml

FLASH_IMAGE_WORD = 0x80000		# flash word address of the image
BUNDLE_OFFSET = 65024			# bytes, see game.mk
TILESET0 = 0x8000
TILESET1 = 0xc000
FIRST_SPRITE_TILE = 448			# tiles from here on are John's
SPRITE_RAM = TILESET1 + (FIRST_SPRITE_TILE - 256) // 16 * 16 * 64
WINDOW_W = 32				# tiles: the program shows the map through a window this wide

def c_array(name, values, per_line=16, ctype="unsigned short", fmt="0x%04x"):
	s = "static const %s %s[%d] = {\n" % (ctype, name, len(values))
	for i in range(0, len(values), per_line):
		s += "\t" + ", ".join(fmt % v for v in values[i:i + per_line]) + ",\n"
	return s + "};\n"

def rgb444(img, n):
	pal = img.getpalette()[:3 * n]
	pal += [0] * (3 * n - len(pal))
	return [(pal[i] >> 4) << 8 | (pal[i + 1] >> 4) << 4 | (pal[i + 2] >> 4) for i in range(0, 3 * n, 3)]

#
#	The levels
#

# The levels: (the header the program includes, the map). The first is
# level 1, whose tiles the boot loader copies (at the start of the bundle);
# each level copies its own when it starts anyway.
LEVEL = os.environ.get("LEVEL") or "level1_3.tmx"
# Each level's music (song.h's SONG_*): on the surface, underground (when
# the map has an underground_y), and when John dies. With cycle, the
# surface's is that many songs from it, each played through once in turn
# (music_cycle())
LEVELS = [("level.h", LEVEL), ("level2.h", "level2.tmx")]
LEVEL_SONGS = {
	"level.h": dict(surface="SONG_KAKADU + 0", underground="SONG_KAKADU + 1", death="SONG_KAKADU + 3"),
	"level2.h": dict(surface="SONG_MIDDLE", underground="SONG_MIDDLE", death="SONG_KAKADU + 3", cycle=1),
}

def map_property(path, name):
	"""the map's int property name (0 if it hasn't one)"""
	for prop in tmx2bg.ET.parse(path).getroot().findall("properties/property"):
		if prop.get("name") == name:
			return int(prop.get("value"))
	return 0

def load_level(header, path):
	lv = dict(header=header, path=path)
	w, h, firstgid, tsx, layers = tmx2bg.load_map(path)
	lv.update(w=w, h=h, tsx=tsx)
	# Where the stage is cleared: the map's int property clear_x, a
	# column (0: never)
	lv["clear_x"] = map_property(path, "clear_x")
	if not 0 <= lv["clear_x"] < w:
		tmx2bg.fail("%s: clear_x is %d, outside the map" % (path, lv["clear_x"]))
	# Where underground starts, for the music: the map's int property
	# underground_y, a row (0: all of it is the surface)
	lv["underground_y"] = map_property(path, "underground_y")
	if not 0 <= lv["underground_y"] < h:
		tmx2bg.fail("%s: underground_y is %d, outside the map" % (path, lv["underground_y"]))
	if w < WINDOW_W or w % 2:
		tmx2bg.fail("%s: the map must be an even number of tiles wide, and at least %d, not %d" % (path, WINDOW_W, w))
	# Pixels are shorts in the program: the last column must end by 32768
	if w * 16 > 32768:
		tmx2bg.fail("%s: the map is %d tiles wide, more than %d" % (path, w, 32768 // 16))
	tiles = tmx2bg.tileset_image(tsx)
	n_tiles = tiles.height // 16 * 16	# the tile set's tiles, a whole row of 16 at a time
	if n_tiles > FIRST_SPRITE_TILE:
		tmx2bg.fail("%s has %d tiles: tiles %d and up are kept for John's sprite"
			    % (tsx, n_tiles, FIRST_SPRITE_TILE))
	for name, gids in layers:
		for i, gid in enumerate(gids):
			if gid and gid - firstgid >= n_tiles:
				tmx2bg.fail("%s: layer '%s' x=%d y=%d: tile %d is past the end of the tile set"
					    % (path, name, i % w, i // w, gid - firstgid))
	lv.update(tiles=tiles, n_tiles=n_tiles, bg=tmx2bg.split(w, h, firstgid, layers, tiles))
	# Collision: each tile is a 4x4 grid of 4x4 pixel blocks, solid where
	# at least half the pixels are (tileclass.solid_mask), or as the tile
	# set says, for tiles with a "solid_mask" (set in tools/maped).
	decor, ladders, open_tiles = tileclass.tileset_classes(tsx)
	overrides = tileclass.mask_overrides(tsx)
	open_rgb = tileclass.tileset_open_rgb(tsx)
	lv["tile_mask"] = [overrides.get(t, tileclass.solid_mask(tiles, t, open_tiles, open_rgb)) for t in range(512)]
	lv["ladder_bits"] = [0] * 32
	for t in ladders:
		lv["ladder_bits"][t // 16] |= 1 << (t % 16)
	return lv

levels = [load_level(header, path) for header, path in LEVELS]
# Video memory from the end of each level's tile set (as TILES_WORDS1
# copies it) to John's: free in that level for the enemy frames that don't
# fit in KAKADU_RAM
for lv in levels:
	lv["kakadu_vram"] = TILESET1 + max(lv["n_tiles"] - 256, 16) * 64

#
#	Sprite sheets (made with tools/spriter): the frames and the palette as
#	the sheet has them.
#

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tools", "spriter"))
import sheet as spritesheet

def load_sheet(path, bpps=(5,)):
	sh = spritesheet.Sheet.load(path)
	for m in sh.missing:
		tmx2bg.fail("%s: %s" % (path, m))
	if sh.bpp not in bpps:
		tmx2bg.fail("%s: the sprites are %d bpp, not %s" % (path, sh.bpp, " or ".join(map(str, bpps))))
	for src in sh.sources:
		if src.palette_from == "built-in":
			tmx2bg.fail("%s: %s has no palette (put FRUIT.PCX beside it)" % (path, os.path.basename(src.path)))
	sh.path = path
	return sh

def sheet_placements(sh, sprite, anim):
	"""The sheet's placements of a sprite (its file's name) and animation, by frame"""
	ai = spritesheet.sf.ANIM_NAMES.index(anim)
	ps = sorted((p for p in sh.frames if os.path.splitext(os.path.basename(p.src.path))[0] == sprite
		     and p.anim == ai), key=lambda p: p.frame)
	if not ps:
		tmx2bg.fail("%s: no frames of %s, %s" % (sh.path, sprite, anim))
	return ps

def whole_frame(sh, p):
	"""A placement as rows of the sheet's colours, the whole frame (what
	cropping took off put back)."""
	f, idx = p.f, sh.indexed(p)
	rows = [[0] * f.w for _ in range(f.h)]
	for y in range(p.h):
		rows[p.oy + y][p.ox:p.ox + p.w] = list(idx[y * p.w:(y + 1) * p.w])
	return rows

#
#	John: from two sprite sheets of the "john" sprite (sprites/john.xml),
#	both drawn here in the first sheet's palette:
#	  sprites/john_right_walk_still_sheet.xml  walk right, still right
#	  sprites/john_right_jump_duck_turn_sheet.xml  jump right, duck right,
#	                                           turn right (climbing: his back)
#	Each frame has its ticks, how long it shows where the program plays an
#	animation by time. The hardware can't flip, so facing left is the same
#	frames mirrored here.
#

JOHN_W = 33			# pixels; 11 words at 5 bpp (3 pixels a word): Pete's too
JOHN_H = 43			# John's frames; Pete's are taller (PLAYERS)
JOHN_WORDS = JOHN_W // 3

def player_frames_of(sh, sprite, anim, h):
	"""The frames of an animation, their ticks, and the frame it loops back
	to after the last, as the sprite file says (or the last: it stays)"""
	ps = sheet_placements(sh, sprite, anim)
	a = ps[0].src.sprite.anims[spritesheet.sf.ANIM_NAMES.index(anim)]
	loop = a.loop_start if a.loop_on else len(ps) - 1
	if a.loop_on and a.loop_end != ps[-1].frame:
		tmx2bg.fail("%s: %s, %s loops to frame %d, but the sheet's frames end at %d"
			    % (sh.path, sprite, anim, a.loop_end, ps[-1].frame))
	loop = min(max(loop - ps[0].frame, 0), len(ps) - 1)	# counting the sheet's frames
	out = []
	for p in ps:
		if p.f.w > JOHN_W or p.f.h != h:
			tmx2bg.fail("%s: %s, %s frame %d is %dx%d: it should be at most %d wide and %d high"
				    % (sh.path, sprite, anim, p.frame, p.f.w, p.f.h, JOHN_W, h))
		out.append([row + [0] * (JOHN_W - len(row)) for row in whole_frame(sh, p)])
	return out, [max(1, p.f.ticks) for p in ps], loop

def pack5(f):
	"""5 bpp, three pixels a word in bits 4:0, 9:5, 14:10, leftmost first."""
	out = []
	for row in f:
		for x in range(0, JOHN_W, 3):
			out.append(row[x] | row[x + 1] << 5 | row[x + 2] << 10)
	return out

# The players. For each: its name in john.h, its sprite's name, its sheets
# (all drawn in the first's palette), its frames' height, and its
# animations (name in john.h, sheet, animation), in this order in flash.
# John climbs with his back to us ("turn right"); Pete has no frames of
# that, nor of standing still, and kakadu.c uses his walk frames for those.
# The hurt animation plays when they're hurt.
PLAYERS = [
	("JOHN", "john", ["sprites/john_right_walk_still_sheet.xml", "sprites/john_right_jump_duck_turn_sheet.xml"], JOHN_H,
	 [("WALK", 0, "walk right"), ("STILL", 0, "still right"), ("JUMP", 1, "jump right"),
	  ("DUCK", 1, "duck right"), ("CLIMB", 1, "turn right"), ("HURT", 0, "hurt right")]),
	("PETE", "peter", ["sprites/peter_sheet.xml"], 52,
	 [("WALK", 0, "walk right"), ("JUMP", 0, "jump right"), ("DUCK", 0, "duck right"), ("HURT", 0, "hurt right")]),
]
players = []			# (name, sheets, height, rgb, anims, frames facing right, all frames, ticks, data)
for name, sprite, paths, ph, anims in PLAYERS:
	if ph > 64:
		tmx2bg.fail("%s's frames are %d high: SPRITE_RAM's slots are 64" % (sprite, ph))
	shs = [load_sheet(path) for path in paths]
	rgb = list(shs[0].palette)
	for sh in shs[1:]:
		sh.palette = list(rgb)
	right, ticks, made = [], [], []
	for aname, si, anim in anims:
		frames, t, loop = player_frames_of(shs[si], sprite, anim, ph)
		made.append((aname, len(right), len(frames), loop))
		right += frames
		ticks += t
	pframes = right + [[r[::-1] for r in f] for f in right]	# facing left: mirrored
	data = []
	for fr in pframes:
		data += pack5(fr)
	players.append((name, paths, ph, rgb, made, right, pframes, ticks, data))

#
#	Enemies and power ups: each level's from its own sprite sheet and
#	enemies (LEVEL_SPRITES): Kakadu's from sprites/kakadu_sheet.xml and
#	enemies, Middle Australia's from sprites/level2_sheet.xml and enemies2
#	(made with tools/spriter, in its colours and 4 or 5 bpp palette). Each
#	frame is cropped to what's drawn, and kept with where that is from its
#	animation's anchor: the middle of its box (the box round all its
#	frames), the middle of the box's bottom (its feet) or its top left
#	corner. So the frames line up.
#	Enemies are mirrored here for facing left, as the hardware can't flip.
#	They are packed, three pixels to a word, into a sheet 64 words (192
#	pixels) wide, the sprites' 256 nibble stride. Each level's go to the
#	same place (KAKADU_RAM and KAKADU_VRAM) when it starts.
#

KAKADU_RAM = 0x4000		# word address
KAKADU_ROWS = 256		# the most that fits, to 0x7fff

# (name in kakadu.h, sprite, animation, which frames (None: all), mirrored too, anchor)
# The enemies' frames come after these (below)
KANIMS = [
	("COIN", "coin", "walk right", None, 0, "mid"),
	("PUFF", "coin", "die right", None, 0, "mid"),		# anything beaten or picked up
	("HEART", "health-up", "walk right", None, 0, "mid"),
	("STAR", "star", "walk right", None, 0, "mid"),
	("SHOT", "bullet2", "walk right", None, 0, "mid"),
	("HIT", "bullet2", "die right", None, 0, "mid"),
	("HUD_HEART", "health-up", "walk right", (0,), 0, "corner"),
	("DIGIT", "numbers", "walk right", None, 0, "corner"),
	("SPIKE", "spike1", "walk right", None, 0, "feet"),
]

BANNER = ["STAGE", "CLEARED"]
_font = Image.open("Font.png").convert("1")
_fpx = _font.load()

ENEMY_SPAWN = 16		# spawn types from here are enemies (enemy_types[type - ENEMY_SPAWN])
ENEMY_SLOTS = 8		# enemies and bullets at once (actors.c): their RAM

def level_sprites(sheet_path, enemy_dir, KAKADU_VRAM, banks=(), coins={}):
	"""A level's enemy and power up frames, from the sprite sheet at
	sheet_path, and its enemies, from the XMLs in enemy_dir (none if it
	isn't there). KAKADU_VRAM: where the level's video memory is free,
	to John's frames. coins: enemy name -> the coins it throws out when
	it's beaten. banks: lists of enemy names whose frames share the same
	memory, one list at a time (see the packing below)"""
	ksh = load_sheet(sheet_path, (4, 5))
	KAKADU_VROWS = (SPRITE_RAM - KAKADU_VRAM) // 64


	def kanim(sprite, anim, which):
		ps = sheet_placements(ksh, sprite, anim)
		if which is not None:
			if max(which) >= len(ps):
				tmx2bg.fail("%s: %s, %s has %d frames, not %d" % (sheet_path, sprite, anim, len(ps), max(which) + 1))
			ps = [ps[i] for i in which]
		l = min(p.ox for p in ps)
		t = min(p.oy for p in ps)
		bw = max(p.ox + p.w for p in ps) - l
		bh = max(p.oy + p.h for p in ps) - t
		out = []
		for p in ps:
			idx = ksh.indexed(p)
			rows = [list(idx[y * p.w:(y + 1) * p.w]) for y in range(p.h)]
			out.append((rows, p.ox - l, p.oy - t))
		return out, bw, bh

	# name -> x, y from the anchor
	kframes, kanims, kxy = [], [], {}
	for name, sprite, anim, which, mirror, anchor in KANIMS:
		frames, bw, bh = kanim(sprite, anim, which)
		ax, ay = {"mid": (bw // 2, bh // 2), "feet": (bw // 2, bh), "corner": (0, 0)}[anchor]
		sides = [("_R", frames)]
		if mirror:
			sides.append(("_L", [([r[::-1] for r in f], bw - x - len(f[0]), y) for f, x, y in frames]))
		for side, fs in sides if mirror else [("", frames)]:
			kanims.append((name + side, len(kframes), len(fs), bw, bh))
			for i, (f, x, y) in enumerate(fs):
				kframes.append(("%s%s%d" % (name, side, i), f))
				kxy[kframes[-1][0]] = (x - ax, y - ay)

	# "STAGE" and "CLEARED", flashed when the stage is cleared: in the font
	# (Font.png, see the title below) at twice its size, in the sheet's
	# nearest colour to gold with a shadow (its nearest to black) two pixels
	# down and right. Each anchored at the middle of its top.
	def knearest(rgb):
		return min(range(1, len(ksh.palette)), key=lambda i: sum((a - b) ** 2 for a, b in zip(ksh.palette[i], rgb)))
	banner_ink, banner_shadow = knearest((255, 190, 100)), knearest((0, 0, 0))
	kanims.append(("BANNER", len(kframes), len(BANNER), 16 * max(map(len, BANNER)) + 2, 18))
	for i, text in enumerate(BANNER):
		bw = 16 * len(text) + 2
		pic = [[0] * bw for _ in range(18)]
		for d, ink in ((2, banner_shadow), (0, banner_ink)):
			for k, ch in enumerate(text):
				c = ord(ch) - 32
				for y in range(16):
					for x in range(16):
						if _fpx[c * 8 + x // 2, y // 2]:
							pic[y + d][k * 16 + x + d] = ink
		kframes.append(("BANNER%d" % i, pic))
		kxy["BANNER%d" % i] = (-(bw // 2), 0)

	# An animation played as its sprite plays it: each of the sprite's frames
	# in turn, round its loop, each for its ticks + 1 frames (as spriter shows
	# it, and enemies are played). The sheet has each different frame once:
	# a frame is shown as the sheet's frame with the same pixels, or if the
	# sheet has none, as the frame before it.
	def anim_steps(sprite, anim):
		ai = spritesheet.sf.ANIM_NAMES.index(anim)
		src = [s_ for s_ in ksh.sources if os.path.splitext(os.path.basename(s_.path))[0] == sprite][0]
		a = src.sprite.anims[ai]
		if not a.loop_on or a.loop_start != 0 or a.loop_end != a.num_frames - 1:
			tmx2bg.fail("%s: %s, %s should loop round all its frames" % (src.path, sprite, anim))
		ps = sheet_placements(ksh, sprite, anim)
		have = [bytes(src.frame(ai, p.frame).data) for p in ps]
		steps = []
		for i in range(a.num_frames):
			f = src.frame(ai, i)
			if bytes(f.data) in have:
				k = have.index(bytes(f.data))
			elif steps:
				k = steps[-1][0]
				print("%s: %s, %s frame %d isn't in %s: showing frame %d, the one before it"
				      % (src.path, sprite, anim, i, sheet_path, ps[k].frame))
			else:
				tmx2bg.fail("%s: %s, %s frame %d isn't in %s" % (src.path, sprite, anim, i, sheet_path))
			steps.append((k, f.ticks + 1))
		return steps

	spike_steps = anim_steps("spike1", "walk right")

	#
	#	The enemies: the XMLs in enemy_dir (and the bullets they fire), made with
	#	tools/enemyed. The game runs their compiled scripts in enemyvm
	#	(include/enemyed.h says how). Their sprites' frames are in the sheet
	#	too, each animation the sprite has there (facing right, the left ones
	#	are the right ones mirrored, or as they are if the sprite's left ones
	#	are the same), anchored at the middle of the bottom of the whole frame
	#	(an enemy's x and its feet). An animation not in the sheet shows its
	#	walk instead.
	#


	names = sorted(os.listdir(enemy_dir)) if os.path.isdir(enemy_dir) else []
	enemies, _ = enemyxml.with_bullets([enemyxml.load(os.path.join(enemy_dir, n))
					    for n in names if n.endswith(".xml")])
	for e in enemies:
		if e.program is None or e.stale:
			tmx2bg.fail("%s: not compiled for this struct enemyed: open it in tools/enemyed and Compile -> XML" % e.path)
		if not e.sprite_file:
			tmx2bg.fail("%s: no sprite" % e.path)
		if [x.c_name for x in enemies].count(e.c_name) > 1:
			tmx2bg.fail("%s: another enemy is called %s" % (e.path, e.name))
	ENEMY_NAMES = [e.name for e in enemies]
	for n in coins:
		if n not in ENEMY_NAMES:
			tmx2bg.fail("%s: coins for %s, which isn't one of its enemies (%s)" % (enemy_dir, n, ", ".join(ENEMY_NAMES)))
	bank_of = {}			# enemy name -> its bank
	for b, names in enumerate(banks):
		for n in names:
			if n not in ENEMY_NAMES:
				tmx2bg.fail("%s: a bank has %s, which isn't one of its enemies (%s)" % (enemy_dir, n, ", ".join(ENEMY_NAMES)))
			bank_of[n] = b
	kbank = {}			# frame name -> its bank (not there: always in memory)
	ENEMY_RAM_WORDS = max(((e.program.ram_size + 1) // 2 for e in enemies), default=1)

	def mirrored(rows):
		return [r[::-1] for r in rows]

	K_ENEMY = len(kframes)		# the first enemy frame
	eframes = []			# for each enemy frame: w, h, gun x, gun y, ticks
	esprites = {}			# sprite path -> its 20 animations: (first frame, frames, loop start, loop end or -1)
	for e in enemies:
		if e.sprite_file in esprites:
			continue
		ebank = [bank_of[x.name] for x in enemies if x.sprite_file == e.sprite_file and x.name in bank_of]
		if ebank and len(ebank) != len([x for x in enemies if x.sprite_file == e.sprite_file]):
			tmx2bg.fail("%s: enemies with its sprite are in a bank and out of one" % e.sprite_file)
		sname = os.path.splitext(os.path.basename(e.sprite_file))[0]
		spr = spritesheet.sf.load_sprite(e.sprite_file)
		anims = [None] * spritesheet.sf.NUM_ANIMS
		for ai in range(spritesheet.sf.NUM_ANIMS):
			an = spritesheet.sf.ANIM_NAMES[ai]
			ps = sorted((p for p in ksh.frames if os.path.splitext(os.path.basename(p.src.path))[0] == sname
				     and p.anim == ai), key=lambda p: p.frame)
			a = spr.anims[ai]
			frames = []		# (rows, x, y from the anchor, frame of the sprite for its size, gun, ticks)
			if ps:
				if [p.frame for p in ps] != list(range(a.num_frames)):
					tmx2bg.fail("%s: %s, %s: the sheet has frames %s, the sprite %d"
						    % (sheet_path, sname, an, [p.frame for p in ps], a.num_frames))
				for p in ps:
					f, idx = p.f, ksh.indexed(p)
					rows = [list(idx[y * p.w:(y + 1) * p.w]) for y in range(p.h)]
					frames.append((rows, p.ox, p.oy, f, (f.gun_x, f.gun_y), f.ticks))
			elif ai >= 10 and anims[ai - 10] is not None and anims[ai - 10][4]:
				# facing left: the right one's frames, mirrored unless the
				# sprite's left frames are the right ones as they are
				right = spr.anims[ai - 10]
				same = a.has_content() and a.num_frames == right.num_frames and all(
					a.frames[i].data == right.frames[i].data for i in range(a.num_frames))
				for i, (rows, x, y, f, (gx, gy), ticks) in enumerate(anims[ai - 10][4]):
					own = a.frames[i] if a.has_content() and i < a.num_frames and not a.frames[i].is_empty() else None
					if same:
						fr = (rows, x, y, f, (gx, gy), ticks)
					else:
						fr = (mirrored(rows), f.w - x - len(rows[0]), y, f,
						      (f.w - gx - 4, gy) if gx or gy else (0, 0), ticks)
					if own is not None:
						fr = fr[:4] + ((own.gun_x, own.gun_y) if own.gun_x or own.gun_y else fr[4], own.ticks)
					frames.append(fr)
			if frames:
				anims[ai] = [None, len(frames), a.loop_start if a.loop_on else 0, a.loop_end if a.loop_on else -1, frames]
		for ai in range(spritesheet.sf.NUM_ANIMS):
			if anims[ai] is None:
				walk = anims[10 if ai >= 10 else 0]
				if walk is None:
					tmx2bg.fail("%s: no frames of %s, %s, for %s"
						    % (sheet_path, sname, spritesheet.sf.ANIM_NAMES[10 if ai >= 10 else 0], e.path))
				anims[ai] = walk
				continue
			anims[ai][0] = len(kframes)
			for i, (rows, x, y, f, (gx, gy), ticks) in enumerate(anims[ai][4]):
				kframes.append(("E_%s_%d_%d" % (sname.upper(), ai, i), rows))
				if ebank:
					kbank[kframes[-1][0]] = ebank[0]
				kxy[kframes[-1][0]] = (x - f.w // 2, y - f.h)
				eframes.append((f.w, f.h, gx, gy, ticks))
		esprites[e.sprite_file] = anims

	# Skyline packing: each frame goes where its top is highest, starting on a
	# word (3 pixels). Of a few orders to place them in, the one that takes
	# fewest rows. Frames the same as one before (an enemy's left frames that
	# are its right ones as they are) share its pixels.
	#
	# The sheet is in two parts: rows 0 to KAKADU_A_ROWS - 1 in KAKADU_RAM
	# (with the frames' table after them), the rest at KAKADU_VRAM. No frame
	# crosses from one to the other.
	#
	# Banks: enemies too big to have all their frames in memory at once. The
	# frames that are always there are packed first; then each bank's on
	# top of them, every bank from the same skyline, so they share rows
	# bank_lo to the end. The level starts with bank 0's sheet; actors.c
	# copies another's rows in (KBANK_*, the enemies' header) when one of its
	# enemies comes, if none of the bank in memory is about.
	SHEET_W = 192
	SHEET_COLS = SHEET_W // 3
	n_banks = max(len(banks), 1)

	kfirst = {}			# (bank, pixels) -> the first frame with them
	def first_of(name, f):
		return kfirst[(kbank.get(name, -1), tuple(map(tuple, f)))]
	for name, f in kframes:
		kfirst.setdefault((kbank.get(name, -1), tuple(map(tuple, f))), name)
	kunique = [(name, f) for name, f in kframes if first_of(name, f) == name]
	KTABLE_WORDS = 5 * len(kframes)		# struct kframe
	KAKADU_A_ROWS = (KAKADU_ROWS * 64 - KTABLE_WORDS) // 64

	def skyline(order, sky0):
		place, sky = {}, list(sky0)	# rows used, down each word column
		def top(c, ww, fh):
			y = max(sky[c:c + ww])
			return KAKADU_A_ROWS if y < KAKADU_A_ROWS < y + fh else y
		for name, f in order:
			ww, fh = (len(f[0]) + 2) // 3, len(f)
			y, c = min((top(c, ww, fh), c) for c in range(SHEET_COLS - ww + 1))
			place[name] = (c * 3, y)
			sky[c:c + ww] = [y + fh] * ww
		return max(sky), place, sky

	def pack(frames, sky0=(0,) * SHEET_COLS):
		return min((skyline(sorted(frames, key=key), sky0) for key in (
			lambda nf: (-len(nf[1]), -len(nf[1][0])),		# tallest
			lambda nf: (-len(nf[1][0]), -len(nf[1])),		# widest
			lambda nf: -len(nf[1]) * len(nf[1][0]),			# biggest
			lambda nf: -max(len(nf[1]), len(nf[1][0])),		# longest side
			)), key=lambda r: r[0])		# (on a tie, the first)

	krows, kplace, base_sky = pack([nf for nf in kunique if nf[0] not in kbank])
	bank_lo = krows
	for bk in range(len(banks)):
		fs = [nf for nf in kunique if kbank.get(nf[0]) == bk]
		rows, place, _ = pack(fs, base_sky)
		kplace.update(place)
		krows = max(krows, rows)
		bank_lo = min([bank_lo] + [place[n][1] for n, _ in fs])
		print("%s: bank %d (%s): %d rows" % (sheet_path, bk, ", ".join(banks[bk]), rows))
	if krows > KAKADU_A_ROWS + KAKADU_VROWS:
		tmx2bg.fail("the enemy frames need %d rows, more than the %d in KAKADU_RAM and the %d at KAKADU_VRAM"
			    % (krows, KAKADU_A_ROWS, KAKADU_VROWS))
	for name, f in kframes:
		kplace[name] = kplace[first_of(name, f)]
	def pack_sheet_rows(rows):
		out = []
		for row in rows:
			for x in range(0, SHEET_W, 3):
				out.append(row[x] | row[x + 1] << 5 | row[x + 2] << 10)
		return out
	bank_sheets = []		# each bank's sheet, packed: (KAKADU_RAM rows, KAKADU_VRAM rows)
	for bk in range(n_banks):
		ksheet = [[0] * SHEET_W for _ in range(krows)]
		for name, f in kunique:
			if kbank.get(name, bk) == bk:
				x0, y0 = kplace[name]
				for y, row in enumerate(f):
					ksheet[y0 + y][x0:x0 + len(row)] = row
		bank_sheets.append((pack_sheet_rows(ksheet[:KAKADU_A_ROWS]), pack_sheet_rows(ksheet[KAKADU_A_ROWS:])))
	kak_data, kakv_data = list(bank_sheets[0][0]), bank_sheets[0][1]
	# what a bank's copy is: rows bank_lo on, of each part
	ram_lo, v_lo = min(bank_lo, KAKADU_A_ROWS) * 64, max(bank_lo - KAKADU_A_ROWS, 0) * 64
	bank_data = [ram[ram_lo:] + v[v_lo:] for ram, v in bank_sheets] if banks else []
	kbank_copy = dict(ram=KAKADU_RAM + ram_lo, ram_words=len(kak_data) - ram_lo,
			  vram=KAKADU_VRAM + v_lo, vram_words=len(kakv_data) - v_lo)

	def kframe_addr(name):
		x0, y0 = kplace[name]
		if y0 < KAKADU_A_ROWS:
			return KAKADU_RAM + y0 * 64 + x0 // 3
		return KAKADU_VRAM + (y0 - KAKADU_A_ROWS) * 64 + x0 // 3

	# The frames' table (struct kframe, kakadu.h) goes after them: copied with
	# them, so it takes none of the program's memory, which is full (its stack
	# grows down into its data)
	ktable = KAKADU_RAM + len(kak_data)
	for name, f in kframes:
		kak_data += [kframe_addr(name), len(f[0]), len(f)] + [v & 0xffff for v in kxy[name]]
	if KAKADU_RAM + len(kak_data) > 0x8000:
		tmx2bg.fail("the enemy frames and their table reach 0x%04x, past 0x7fff" % (KAKADU_RAM + len(kak_data)))

	# Each frame as the sprites will read it, from the two parts, with each
	# bank it's in
	for bk, (ram, v) in enumerate(bank_sheets):
		def kword(a):
			if KAKADU_RAM <= a < ktable:
				return ram[a - KAKADU_RAM]
			return v[a - KAKADU_VRAM]
		for name, f in kframes:
			if kbank.get(name, bk) != bk:
				continue
			a = kframe_addr(name)
			for y, row in enumerate(f):
				for x, p in enumerate(row):
					if (kword(a + y * 64 + x // 3) >> (5 * (x % 3))) & 31 != p:
						tmx2bg.fail("%s: packed wrong at %d, %d (bank %d)" % (name, x, y, bk))

	return types.SimpleNamespace(path=sheet_path, ksh=ksh, kframes=kframes, kanims=kanims, kxy=kxy,
				     spike_steps=spike_steps, enemies=enemies, ENEMY_NAMES=ENEMY_NAMES,
				     ENEMY_RAM_WORDS=ENEMY_RAM_WORDS, K_ENEMY=K_ENEMY, eframes=eframes,
				     esprites=esprites, kak_data=kak_data, kakv_data=kakv_data,
				     kframe_addr=kframe_addr, ktable=ktable, banks=list(banks), bank_of=bank_of,
				     bank_data=bank_data, kbank_copy=kbank_copy, vram=KAKADU_VRAM, vrows=KAKADU_VROWS,
				     coins=coins)

# Each level's sprite sheet and enemies, and the headers they go in
LEVEL_SPRITES = {
	"level.h": dict(sheet="sprites/kakadu_sheet.xml", enemies="enemies", header="kakadu.h", enemies_header="enemies.h"),
	"level2.h": dict(sheet="sprites/level2_sheet.xml", enemies="enemies2", header="kakadu2.h", enemies_header="enemies2.h",
			 banks=[["drunk"], ["shopper"]],	# too big for both at once
			 coins={"drunk": 5, "shopper": 3}),	# thrown out when they're beaten
}
for lv in levels:
	lv["sprites"] = level_sprites(LEVEL_SPRITES[lv["header"]]["sheet"], LEVEL_SPRITES[lv["header"]]["enemies"],
				      lv["kakadu_vram"], LEVEL_SPRITES[lv["header"]].get("banks", ()),
				      LEVEL_SPRITES[lv["header"]].get("coins", {}))

#
#	The title screen, from the sprite sheet sprites/title_sheet.xml (made
#	with tools/spriter: the frames and the palette as the sheet has them):
#	the chain (the frames of the "chain" sprite's first animation, each
#	joining onto itself top to bottom every CHAIN_H rows), the GST shield
#	("title", walk left: a disc on a flat square) and the title art
#	("title", walk right), and the two boxers to choose from for a one
#	player game ("JohnBoxer" and "PeteBoxer", walk right), with words
#	about them in the font (Font.png, see the crawl below): "CHOOSE PLAYER"
#	and their names; and "PRESS A", and the credits (TITLE_CREDITS), which
#	fly across before A is pressed. All are 5 bpp sprites, but the shield.
#
#	The shield is the background, tiled across the screen: background
#	layer 0, its tiles and map in TILESET0 (below), in a copy of the
#	title's palette, darkened so the title reads over it. Its strip (still
#	in the sheet, unused) and the chain
#	frames, and the boxers and the words under them, go in a sheet at the
#	top of KAKADU_RAM (free until the game
#	starts, when the enemies are copied over them), and the title art in
#	SPRITE_RAM (free until John's first frame is copied there).
#

# The font, for the title's words and the crawl: 8x8 glyphs for ASCII 32-95
font = Image.open("Font.png").convert("1")
fpx = font.load()
def glyph(ch):
	c = ord(ch) - 32
	if not 0 <= c < 64:
		tmx2bg.fail("no glyph in Font.png for %r" % ch)
	return [[1 if fpx[c * 8 + i, j] else 0 for i in range(8)] for j in range(8)]

TITLE_SHEET = "sprites/title_sheet.xml"
tsheet = load_sheet(TITLE_SHEET)

def sheet_frames(sprite, anim):
	"""The title sheet's frames of a sprite and animation, whole, by frame"""
	return [whole_frame(tsheet, p) for p in sheet_placements(tsheet, sprite, anim)]

SHEET_WORDS = 64		# words a row: the sprites' 256 nibble stride
CHAIN_H = 18			# rows: the chain repeats every 18
CHAIN_W = 15			# pixels, 5 words: each frame in it
SHIELD_REPEAT = 5		# 160 rows: see draw_shields() (title.c)
SHIELD_DIM = 0.7		# the shield's colours, times this
PART_W = 48			# pixels: the widest a 5 bpp sprite can be

def pack_rows(rows, words):
	"""Rows of 5 bpp pixels, three a word, each row padded to 'words' words"""
	out = []
	for row in rows:
		row = row + [0] * (words * 3 - len(row))
		for x in range(0, words * 3, 3):
			out.append(row[x] | row[x + 1] << 5 | row[x + 2] << 10)
	return out

# The chain: each frame, its rows to CHAIN_H, in a CHAIN_W wide cell
chain = []
for k, f in enumerate(sheet_frames("chain", "walk right")):
	if len(f) < CHAIN_H or len(f[0]) > CHAIN_W:
		tmx2bg.fail("%s: chain frame %d is %dx%d: it should be at most %d wide and %d high" % (
			TITLE_SHEET, k, len(f[0]), len(f), CHAIN_W, CHAIN_H))
	if len(f) > CHAIN_H and f[CHAIN_H] != f[0]:
		tmx2bg.fail("%s: chain frame %d should repeat every %d rows" % (TITLE_SHEET, k, CHAIN_H))
	pad = CHAIN_W - len(f[0])
	chain.append([[0] * (pad // 2) + row + [0] * (pad - pad // 2) for row in f[:CHAIN_H]])
CHAIN_FRAMES = len(chain)

# The shield: the whole square, repeated down a strip SHIELD_REPEAT times.
# A column of the screen is that strip from some row, then from its top
# again: two sprites, if the strip is at least as long as the rest of the
# screen after the most it can start down it (a shield less a row).
shield_tile = sheet_frames("title", "walk left")[0]
SHIELD_W, SHIELD_H = len(shield_tile[0]), len(shield_tile)
ss = SHIELD_W
if SHIELD_W != SHIELD_H or SHIELD_W & (SHIELD_W - 1):
	tmx2bg.fail("%s: the shield is %dx%d: it should be square, a power of two" % (TITLE_SHEET, SHIELD_W, SHIELD_H))
if any(v == 0 for row in shield_tile for v in row):
	tmx2bg.fail("%s: the shield has see-through pixels" % TITLE_SHEET)
shield = shield_tile * SHIELD_REPEAT
if 240 - (len(shield) - (ss - 1)) > len(shield):
	tmx2bg.fail("a strip of %d shields is too short for two sprites to fill the screen" % SHIELD_REPEAT)
title_rgb = list(tsheet.palette)
shield_rgb = [tuple(int(v * SHIELD_DIM) for v in c) for c in title_rgb]

# The title art: the picture, as the sheet has it (cropped to what's drawn)
art = next(p for p in tsheet.frames if os.path.splitext(os.path.basename(p.src.path))[0] == "title"
	   and p.anim == spritesheet.sf.ANIM_NAMES.index("walk right"))
TITLE_W, TITLE_H = art.w, art.h
idx = tsheet.indexed(art)
title_rows = [list(idx[y * art.w:(y + 1) * art.w]) for y in range(art.h)]
if TITLE_W > SHEET_WORDS * 3 or TITLE_H > 64:
	tmx2bg.fail("the title art is %dx%d, more than %dx64" % (TITLE_W, TITLE_H, SHEET_WORDS * 3))
if len(chain) * CHAIN_W + (SHIELD_W + 2) // 3 * 3 > SHEET_WORDS * 3:
	tmx2bg.fail("the shield and %d chain frames are wider than the sheet" % len(chain))

# The boxers, the whole of each frame
boxers = []
for name in ("JohnBoxer", "PeteBoxer"):
	f = sheet_frames(name, "walk right")[0]
	if len(f[0]) > PART_W:
		tmx2bg.fail("%s: %s is %d pixels wide, more than a sprite's %d" % (TITLE_SHEET, name, len(f[0]), PART_W))
	boxers.append((name, f))

# The sheet at the top of KAKADU_RAM: the shield's strip down the left, the
# chain frames side by side to the right of its top, and the boxers side by
# side under them, each starting on a word
SHIELD_WORDS = (SHIELD_W + 2) // 3
chain_rows = [sum((f[y] for f in chain), []) for y in range(CHAIN_H)]
sheet = [r + [0] * (SHIELD_WORDS * 3 - len(r)) for r in shield]
for y in range(CHAIN_H):
	sheet[y] = sheet[y] + chain_rows[y]
boxer_at = {}
bx = SHIELD_WORDS * 3
for name, f in boxers:
	if CHAIN_H + len(f) > len(sheet):
		tmx2bg.fail("%s: %s is %d rows, more than the %d there are under the chain"
			    % (TITLE_SHEET, name, len(f), len(sheet) - CHAIN_H))
	for y, row in enumerate(f):
		r = sheet[CHAIN_H + y]
		sheet[CHAIN_H + y] = r + [0] * (bx - len(r)) + row
	boxer_at[name] = (bx // 3, len(f[0]), len(f))
	bx += (len(f[0]) + 2) // 3 * 3
if bx > SHEET_WORDS * 3:
	tmx2bg.fail("%s: the shield and the boxers are wider than the sheet" % TITLE_SHEET)

# The words, one under another below the boxers, each in the colour of the
# sheet's nearest to white with a shadow (its nearest to black) a pixel
# down and right, so they read over the shields
TITLE_WORDS = [("CHOOSE", "CHOOSE PLAYER"), ("JOHN", "JOHN"), ("PETE", "PETE"), ("PRESS", "PRESS A")]
def nearest(rgb):
	return min(range(1, len(title_rgb)), key=lambda i: sum((a - b) ** 2 for a, b in zip(title_rgb[i], rgb)))
WORD_INK, WORD_SHADOW = nearest((255, 255, 255)), nearest((0, 0, 0))
WORD_H = 9			# rows: 8 of glyph and the shadow's

def word_pic(text):
	"""text in the font, WORD_H rows, its shadow a pixel down and right"""
	ww = 8 * len(text) + 1
	pic = [[0] * ww for _ in range(WORD_H)]
	for shadow, ink in ((1, WORD_SHADOW), (0, WORD_INK)):
		for k, ch in enumerate(text):
			g = glyph(ch)
			for y in range(8):
				for x in range(8):
					if g[y][x]:
						pic[y + shadow][k * 8 + x + shadow] = ink
	return pic

word_at = {}
wy = CHAIN_H + max(len(f) for _, f in boxers)
for name, text in TITLE_WORDS:
	pic = word_pic(text)
	ww = len(pic[0])
	if SHIELD_WORDS * 3 + ww > SHEET_WORDS * 3 or wy + WORD_H > len(sheet):
		tmx2bg.fail("the title's words don't fit in the sheet: %r" % text)
	for y, row in enumerate(pic):
		sheet[wy + y] = sheet[wy + y][:SHIELD_WORDS * 3] + row
	word_at[name] = (wy, ww)
	wy += WORD_H

# The credits, which fly across the title screen a card at a time, each
# card a line or two: under the shield's strip, a line a row of the sheet
# (so a line is at most a row's pixels, less one for the shadow)
TITLE_CREDITS = [
	["JOHN AND PETE'S", "TAXCELLENT ADVENTURE"],
	["A GAME ABOUT TAX REFORM"],
	["CODE BY CLAUDE"],
	["MUSIC BY J. SHARP"],
	["GFX BY R. SHARP"],
]
credit_lines = []			# (row in the sheet, width)
credit_first = [0]			# each card's first line, and after the last
for card in TITLE_CREDITS:
	for text in card:
		pic = word_pic(text)
		if len(pic[0]) > SHEET_WORDS * 3:
			tmx2bg.fail("the credit %r is too long: %d characters at most" % (text, (SHEET_WORDS * 3 - 1) // 8))
		credit_lines.append((len(sheet), len(pic[0])))
		sheet += pic
	credit_first.append(len(credit_lines))
if len(sheet) > KAKADU_ROWS:
	tmx2bg.fail("the title's sheet is %d rows, more than the %d there are" % (len(sheet), KAKADU_ROWS))
title_bg_data = pack_rows(sheet, SHEET_WORDS)
TITLE_BG_RAM = KAKADU_RAM + KAKADU_ROWS * SHEET_WORDS - len(title_bg_data)
title_art_data = pack_rows(title_rows, SHEET_WORDS)

# The shield as background layer 0 (title.c), not sprites: a screen of
# sprites is more than the hardware's sprite controller can draw in a line
# (sprite_controller.v), and the sprites after the shields (the chains, the
# title art, the words) were lost. The shield is cut into 16x16 tiles, 4 bpp
# in its own colours (1 on, in shield_bg_palette; 0 is see-through), in the
# first row of tiles of TILESET0 (free until a level copies its own tiles
# there), and after them a map tiled with it, 32 tiles a row (the hardware's
# shortest), TITLE_SHIELD_ROWS rows: enough for the layer moved down by up
# to a shield, and for the rows the hardware reads in the vertical blank.
SHIELD_TILES = SHIELD_W // 16		# a side
if SHIELD_W < 16 or SHIELD_TILES * SHIELD_TILES > 16:
	tmx2bg.fail("%s: the shield is %dx%d: as tiles it should be 16x16 to 64x64" % (TITLE_SHEET, SHIELD_W, SHIELD_H))
shield_cols = sorted({v for row in shield_tile for v in row})
if len(shield_cols) > 15:
	tmx2bg.fail("%s: the shield has %d colours: a background tile can have 15" % (TITLE_SHEET, len(shield_cols)))
shield_num = {c: k + 1 for k, c in enumerate(shield_cols)}
TITLE_SHIELD_ROWS = 20
TITLE_SHIELD_MAP = TILESET0 + 16 * SHEET_WORDS	# after the first row of tiles
title_shield_data = [0] * (16 * SHEET_WORDS)
for t in range(SHIELD_TILES * SHIELD_TILES):
	tx, ty = t % SHIELD_TILES, t // SHIELD_TILES
	for y in range(16):
		row = shield_tile[ty * 16 + y][tx * 16:tx * 16 + 16]
		for k in range(4):
			title_shield_data[y * SHEET_WORDS + t * 4 + k] = sum(
				shield_num[row[k * 4 + i]] << (4 * i) for i in range(4))
shield_map = [(c % SHIELD_TILES) + (r % SHIELD_TILES) * SHIELD_TILES
	      for r in range(TITLE_SHIELD_ROWS) for c in range(32)]
title_shield_data += [shield_map[k] | shield_map[k + 1] << 8 for k in range(0, len(shield_map), 2)]
shield_bg_rgb = [shield_rgb[c] for c in shield_cols]

def rgb444_list(rgb):
	return [(r >> 4) << 8 | (g >> 4) << 4 | (b >> 4) for r, g, b in rgb]

#
#	The opening crawl (src/crawl.c): "A long time ago..." in blue, then the
#	story crawling away up the screen over the stars, drawn in perspective
#	by the program a row at a time into a 4 bpp sprite picture.
#
#	The text is in the font from Captor (Font.png: its 8x8 glyphs for ASCII
#	32-95, one after another, cut from Captor's tile set with the extra
#	glyphs its gen-assets.py adds), as a picture one bit a pixel: each row of it
#	CRAWL_W pixels (CRAWL_ROW_WORDS words, the left pixel in the top bit of
#	the first word), justified text in the middle with a margin each side.
#
#	The picture of the crawl is CRAWL_ROWS rows of the screen from
#	CRAWL_TOP down, 256 pixels across (four sprites 64 wide). The text
#	lies on a plane going away from the bottom of the screen towards the
#	horizon, at the top: screen row y (counting from the horizon) shows the
#	text at CRAWL_SB * y / 240 times its size, and the rows of the text
#	CRAWL_DEPTH * (1/y - 1/240) from the one at the bottom. These are worked
#	out here for each row, as tables the program reads.
#

INTRO_TEXT = ["A LONG TIME AGO IN A GALAXY FAR,", "FAR AWAY...."]
CRAWL_TEXT = [
	"THE EMPIRE HAS OPPRESSED THE CITIZENS OF THE PLANET OZTRALIAX WITH "
	"UNFAIR SALES TAXES, KEEPING ORDINARY CITIZENS AND SMALL BUSINESSES "
	"LOCKED IN RED TAPE.",
	"FROM THE DEATH DUTIES STAR, THE EVIL EMPEROR WHOLESALE AND HIS DARK "
	"LORD, DARTH KEATING, RULE WITH HIDDEN TAXES, A RECESSION WE HAD TO "
	"HAVE AND A LEGION OF STORM AUDITORS.",
	"OBE-JOHN CAN-DO-BE AND R2-REITH-2 ARE WANDERING IN THE DESERT AND "
	"FIND A MESSAGE FROM PRINCESS LEVIA, THE LEADER OF THE REBEL "
	"BUSINESS ALLIANCE: \"HELP ME, OBE-JOHN CAN-DO-BE. YOU'RE MY ONLY "
	"HOPE FOR TAX REFORM.\"",
	"TO SAVE HER, OBE-JOHN MUST LEARN THE WAYS OF THE SOURCE DEDUCTION, "
	"FIND THE SMUGGLER HAN COSTELLO AND HIS CO-PILOT CHEW-BUDGET-A, AND "
	"BLAST THROUGH THE RED TAPE WITH HIS TEN PERCENT GST RAY BEFORE THE "
	"EMPIRE CAN STRIKE BACK WITH A NEW RECEIPT....",
	"MAY THE TEN PERCENT BE WITH HIM.",
]

TEXT_W = 192			# pixels of text a line: 24 characters
MARGIN = 8			# blank each side
CRAWL_W = TEXT_W + 2 * MARGIN	# 208: the picture's width
CRAWL_ROW_WORDS = CRAWL_W // 16
LINE_PITCH = 12			# rows from one line to the next: 8 of glyph, 4 between

def text_rows(words, width, justify):
	"""A line of text, 8 rows of 'width' bits; spread out to the full width
	when justify, by widening the spaces"""
	used = sum(8 * len(wd) for wd in words)
	gaps = len(words) - 1
	spare = width - used - 8 * gaps if justify and gaps else 0
	rows = [[0] * width for _ in range(8)]
	x = 0
	for k, wd in enumerate(words):
		for ch in wd:
			g = glyph(ch)
			for j in range(8):
				rows[j][x:x + 8] = g[j]
			x += 8
		if k < gaps:
			x += 8 + spare // gaps + (1 if k < spare % gaps else 0)
	return rows

def break_lines(words, width):
	"""Words into lines of at most 'width' characters, with the space left
	at the ends of the lines (but the last) as even as can be: justified,
	no line then has gaps much wider than the others'"""
	n = len(words)
	best = [0] * n + [0]		# the cost of words i on, and where its first line ends
	end = [n] * (n + 1)
	for i in range(n - 1, -1, -1):
		best[i] = None
		length = -1
		for j in range(i + 1, n + 1):
			length += len(words[j - 1]) + 1
			if length > width:
				break
			spare = 0 if j == n else width - length
			cost = spare ** 3 + best[j]
			if best[i] is None or cost < best[i]:
				best[i], end[i] = cost, j
		if best[i] is None:
			tmx2bg.fail("the crawl: %r is too long for a line" % words[i])
	lines, i = [], 0
	while i < n:
		lines.append(words[i:end[i]])
		i = end[i]
	return lines

crawl_bits = []			# rows of CRAWL_W bits
crawl_lines = []
for p, para in enumerate(CRAWL_TEXT):
	if p:
		crawl_bits += [[0] * CRAWL_W for _ in range(LINE_PITCH)]	# a line between
	lines = break_lines(para.split(), TEXT_W // 8)
	for k, line in enumerate(lines):
		crawl_lines.append(" ".join(line))
		rows = text_rows(line, TEXT_W, k < len(lines) - 1)
		for r in rows:
			crawl_bits.append([0] * MARGIN + r + [0] * MARGIN)
		crawl_bits += [[0] * CRAWL_W for _ in range(LINE_PITCH - 8)]
CRAWL_TEXT_ROWS = len(crawl_bits)

def pack_bits(rows):
	"""1 bpp, 16 pixels a word, the left one in bit 15"""
	out = []
	for r in rows:
		for x in range(0, len(r), 16):
			out.append(sum(b << (15 - i) for i, b in enumerate(r[x:x + 16])))
	return out

# "A long time ago...": 32 characters (256 pixels) a line, left aligned
INTRO_W = 256
INTRO_ROW_WORDS = INTRO_W // 16
intro_bits = []
for line in INTRO_TEXT:
	if len(line) * 8 > INTRO_W:
		tmx2bg.fail("the crawl: %r is too long" % line)
	intro_bits += text_rows(line.split(" "), INTRO_W, False)
intro_data = pack_bits(intro_bits)

# Perspective. Rows count from the horizon at the top of the screen.
CRAWL_TOP = 72			# the first row drawn: where the text has faded out
CRAWL_ROWS = 240 - CRAWL_TOP
CRAWL_SB = 256 / CRAWL_W	# size at the bottom of the screen: the width of the picture
CRAWL_Q = 1.0			# glyphs at the bottom are this tall for their width
CRAWL_HORIZON = 40		# rows above the top of the screen
CRAWL_B = 240 + CRAWL_HORIZON	# the bottom of the screen, from the horizon
CRAWL_DEPTH = CRAWL_B * CRAWL_B / (CRAWL_Q * CRAWL_SB)
Z_UNIT = 32			# the program counts rows of the text in 1/32
FADE_FROM, FADE_TO = 0.42, 0.72	# the size (of that at the bottom) the text fades in over
TEXT_COLOURS = 11		# colours 1-11 of the palette: the text, from dim to bright
STAR_COLOURS = (12, 13, 14, 15)	# the stars

FB_STRIDE = 64			# words a row: the sprites' 256 nibble stride

def depth(y):
	return CRAWL_DEPTH * (1 / (y + CRAWL_HORIZON) - 1 / CRAWL_B)

crawl_zt = [int(round(depth(y) * Z_UNIT)) for y in range(CRAWL_TOP, 241)]
crawl_tab = []
for y in range(CRAWL_TOP, 240):
	s = CRAWL_SB * (y + 0.5 + CRAWL_HORIZON) / CRAWL_B	# the middle of the row
	half = int(CRAWL_W / 2 * s) // 4	# words each side of the middle
	n = 2 * half
	du = int(round(256 / s))		# text pixels a screen pixel, 8.8
	# the rightmost pixel's place in the text, so that the leftmost lands
	# where it should after stepping back du at a time
	u_left = (0.5 - 4 * half) / s + CRAWL_W / 2
	u0 = int(round(u_left * 256)) + (4 * n - 1) * du
	f = (s / CRAWL_SB - FADE_FROM) / (FADE_TO - FADE_FROM)
	col = max(0, min(TEXT_COLOURS, int(round(f * TEXT_COLOURS)))) if f > 0 else 0
	if n and not (0 <= u_left * 256 and u0 < (CRAWL_W + 4) * 256):
		tmx2bg.fail("the crawl: row %d steps outside the text" % y)
	step = (-du * 256) & 0xffffffff		# 16.16, going left a pixel
	crawl_tab += [step & 0xffff, step >> 16, u0, n, col * 0x1111]

# The stars: a background layer behind the crawl's sprites (as sprites
# they took more of each line's time than the hardware has, and the
# crawl's sprites flashed). STAR_TILES tiles, each with a star or two, and
# a map of the screen with one of them, or none (0xff), in each place.
import random
rng = random.Random(1977)
STAR_TILES = 16
star_tiles = []
for t in range(STAR_TILES):
	idx = [0] * 256
	for _ in range(1 if t < 12 else 2):
		idx[rng.randrange(256)] = rng.choice(STAR_COLOURS)
	star_tiles.append(tuple(idx))
star_map = [0xff] * (32 * 16)
for cy in range(15):
	for cx in range(20):
		if rng.random() < 0.6:
			star_map[cy * 32 + cx] = rng.randrange(STAR_TILES)
STAR_MAP_PAD = 16 + 1		# the layer is set up a row and a word before the map (picture_on())
star_block = [0xffff] * STAR_MAP_PAD + [star_map[i] | star_map[i + 1] << 8 for i in range(0, len(star_map), 2)]

# A nibble of the text (left pixel in bit 3) to 4 bytes, a pixel each, 15
# where it is set: for drawing a row (crawl.asm)
nib_table = []
for v in range(16):
	b = [15 if v & (8 >> i) else 0 for i in range(4)]
	nib_table += [b[0] | b[1] << 8, b[2] | b[3] << 8]

# The text's rows go in the video memory the title art (and later John)
# use, SPRITE_RAM, free until then: in the upper bank, which the program
# reads with ld.ex. Only the rows with something in them are kept, and
# the index has, for each row of the text, where it is (its byte address
# in the upper bank), or 0 if it is blank.
CRAWL_TEXT_RAM = SPRITE_RAM
CRAWL_TEXT_MAX = 0x10000 - CRAWL_TEXT_RAM	# words
crawl_text = []
crawl_index = []
for r in crawl_bits:
	if any(r):
		crawl_index.append((CRAWL_TEXT_RAM + len(crawl_text)) * 2 - 0x10000)
		crawl_text += pack_bits([r])
	else:
		crawl_index.append(0)
if len(crawl_text) > CRAWL_TEXT_MAX:
	tmx2bg.fail("the crawl's text is %d words, more than the %d there is room for: shorten it"
		    % (len(crawl_text), CRAWL_TEXT_MAX))
if CRAWL_TEXT_ROWS * Z_UNIT + crawl_zt[0] + 2000 > 32767:
	tmx2bg.fail("the crawl is too long for the program to count its rows in a short: shorten it")
crawl_data = crawl_zt + crawl_tab + nib_table + crawl_index
#
#	Pictures for the whole screen: the Kakadu level's intro screen
#	(src/applets/ranger: ranger.png, painted by paint-ranger.py), the
#	game over screen (src/applets/gameover: gameover.png, by
#	paint-gameover.py) and the tally screens after a stage (src/applets/tally:
#	tally.png, by paint-tally.py, and tally2.png, by paint-tally2.py), each with words written over it, drawn as the two
#	background layers. A layer has 16 colours (0 see-through) and 256
#	tiles, so each tile of the picture goes on the layer whose colours
#	suit it best (the top on one, the bottom on the other, mostly), each
#	layer's colours being the best 15 for its tiles, with some it always
#	has; the picture is dithered to them, and tiles the same are kept once.
#

import numpy as np

YELLOW = (255, 221, 85)
GLOW = (136, 255, 85)

# For each: its name, its picture, the words over it (text, y, scale,
# colour: in the middle across, or from x if a fifth), the colours each
# layer keeps, the rows of tiles on layer 0 to start with, and the numbers
# the program writes (name, first tile's column and row, digits)
SCREENS = [
	dict(name="ranger", png="ranger.png", rows0=9,
	     words=[("LEVEL 1:", 8, 2, YELLOW),
		    ("RANGER URANIUM MINE", 28, 2, YELLOW),
		    ("LIBERATE RADIOACTIVE WOMBATS", 212, 1, (255, 255, 255)),
		    ("FROM UNFAIR SALES TAXES", 224, 1, (255, 255, 255))],
	     keep=[[(0, 0, 0), YELLOW, GLOW],
		   [(0, 0, 0), (255, 255, 255), GLOW, (187, 255, 119)]]),
	# Middle Australia's (level 2's) intro screen
	dict(name="suburb", png="suburb.png", rows0=9,
	     words=[("LEVEL 2:", 8, 2, YELLOW),
		    ("MIDDLE AUSTRALIA", 28, 2, YELLOW)],
	     keep=[[(0, 0, 0), YELLOW, GLOW],
		   [(0, 0, 0), (255, 255, 255), GLOW]]),
	# A number goes in tiles on layer 1, on black, a digit a tile: the
	# program puts digit tiles there (GAMEOVER_DIGIT0 is '0', and on to
	# '9', then GAMEOVER_BLANK, black)
	dict(name="gameover", png="gameover.png", rows0=8,
	     words=[("GAME OVER", 24, 4, (255, 85, 51)),
		    ("SCORE", 192, 2, YELLOW, 64)],
	     keep=[[(0, 0, 0), (255, 85, 51), GLOW],
		   [(0, 0, 0), YELLOW, GLOW, (187, 255, 119)]],
	     numbers=[("SCORE", 10, 12, 5)]),
	# The words on the black under the escarpment line up with the
	# numbers' rows of tiles
	dict(name="tally", png="tally.png", rows0=5,
	     words=[("STAGE 1 COMPLETE:", 12, 2, (255, 255, 255)),
		    ("TALLY", 34, 4, YELLOW),
		    ("WOMBATS:", 96, 2, (255, 255, 255), 16),
		    ("COCKATOOS:", 128, 2, (255, 255, 255), 16),
		    ("GST REVENUE:", 160, 2, (255, 255, 255), 16),
		    ("TOTAL SCORE:", 192, 2, YELLOW, 16)],
	     keep=[[(0, 0, 0), YELLOW, (255, 255, 255)],
		   [(0, 0, 0), YELLOW, (255, 255, 255)]],
	     numbers=[("LINE1", 16, 6, 3), ("LINE2", 16, 8, 3),
		      ("GST", 16, 10, 3), ("SCORE", 14, 12, 5)]),
	# Middle Australia's (level 2's) tally screen (tally2.png, by
	# paint-tally2.py): its header, tally2.h, has the same C names as
	# tally.h ("cname"), so src/applets/tally builds for either
	dict(name="tally2", cname="tally", png="tally2.png", rows0=5,
	     words=[("STAGE 2 COMPLETE:", 12, 2, (255, 255, 255)),
		    ("TALLY", 34, 4, YELLOW),
		    ("SHOPPERS:", 96, 2, (255, 255, 255), 16),
		    ("DRUNKS:", 128, 2, (255, 255, 255), 16),
		    ("GST REVENUE:", 160, 2, (255, 255, 255), 16),
		    ("TOTAL SCORE:", 192, 2, YELLOW, 16)],
	     keep=[[(0, 0, 0), YELLOW, (255, 255, 255)],
		   [(0, 0, 0), YELLOW, (255, 255, 255)]],
	     numbers=[("LINE1", 16, 6, 3), ("LINE2", 16, 8, 3),
		      ("GST", 16, 10, 3), ("SCORE", 14, 12, 5)]),
]

def screen_picture(sc):
	pic = Image.open(sc["png"]).convert("RGB")
	if pic.size != (320, 240):
		tmx2bg.fail("%s is %dx%d, not 320x240" % ((sc["png"],) + pic.size))
	px = pic.load()
	for w in sc["words"]:
		text, y0, k, colour = w[:4]
		x0 = w[4] if len(w) > 4 else (320 - len(text) * 8 * k) // 2
		for shadow, c in ((k, (0, 0, 0)), (0, colour)):
			for i, ch in enumerate(text):
				g = glyph(ch)
				for y in range(8 * k):
					for x in range(8 * k):
						if g[y // k][x // k] and x0 + i * 8 * k + x + shadow < 320 and y0 + y + shadow < 240:
							px[x0 + i * 8 * k + x + shadow, y0 + y + shadow] = c
	return np.asarray(pic, dtype=np.int32)

def to444(c):
	return tuple(min(15, (v + 8) // 17) * 17 for v in c)

def best_colours(pixels, n, keep):
	"""n colours for the pixels (an array of rgb), as 4 bit a channel, with
	those in 'keep' among them"""
	im = Image.fromarray(pixels.reshape(1, -1, 3).astype("uint8"))
	q = im.quantize(n - len(keep), method=Image.Quantize.MEDIANCUT)
	pal = q.getpalette()[:3 * (n - len(keep))]
	cols = sorted({to444(pal[i:i + 3]) for i in range(0, len(pal), 3)} | {to444(c) for c in keep})
	return cols + [cols[-1]] * (n - len(cols))

BAYER = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16.0 - 0.5

def screen_tiles(sc):
	"""each layer's tiles (16x16 colour numbers), maps (32x16) and colours"""
	pic = screen_picture(sc)
	cells = [(cx, cy) for cy in range(15) for cx in range(20)]
	tile = {c: pic[c[1] * 16:c[1] * 16 + 16, c[0] * 16:c[0] * 16 + 16].reshape(-1, 3) for c in cells}
	score = [(x + i, y) for _, x, y, n in sc.get("numbers", []) for i in range(n)]
	side = {c: 0 if c[1] < sc["rows0"] else 1 for c in cells}	# to start with
	for it in range(6):
		pals = []
		for l in (0, 1):
			mine = [tile[c] for c in cells if side[c] == l]
			pals.append(np.array(best_colours(np.concatenate(mine), 15, sc["keep"][l])))
		def err(c, l):
			dd = ((tile[c][:, None, :] - pals[l][None, :, :]) ** 2).sum(axis=2)
			return dd.min(axis=1).sum()
		side = {c: 1 if c in score else min((0, 1), key=lambda l: err(c, l)) for c in cells}
	out = [[], []]			# each layer's tiles, 256 indices each
	seen = [{}, {}]
	maps = [[0xff] * (32 * 16) for _ in (0, 1)]
	for (cx, cy) in cells:
		l = side[(cx, cy)]
		block = pic[cy * 16:cy * 16 + 16, cx * 16:cx * 16 + 16].astype(float)
		block += BAYER[np.arange(16)[:, None] % 4, np.arange(16)[None, :] % 4][:, :, None] * 12
		dd = ((block[:, :, None, :] - pals[l][None, None, :, :]) ** 2).sum(axis=3)
		idx = tuple((dd.argmin(axis=2) + 1).reshape(-1))	# colour 0 is see-through
		if idx not in seen[l]:
			seen[l][idx] = len(out[l])
			out[l].append(idx)
		maps[l][cy * 32 + cx] = seen[l][idx]
	digit0 = None
	if score:
		# '0' to '9', twice the font's size, yellow on black, on layer 1,
		# then a blank
		cols = [tuple(c) for c in pals[1]]
		black, ink = cols.index(to444((0, 0, 0))) + 1, cols.index(to444(YELLOW)) + 1
		digit0 = len(out[1])
		for d in "0123456789 ":
			g = glyph(d)
			out[1].append(tuple(ink if g[y // 2][x // 2] else black for y in range(16) for x in range(16)))
		for c in score:
			maps[1][c[1] * 32 + c[0]] = digit0
	for l in (0, 1):
		if len(out[l]) > 255:
			tmx2bg.fail("%s: %d different tiles on layer %d, more than 255" % (sc["png"], len(out[l]), l))
	pal444 = [[0] + [((r >> 4) << 8) | ((g >> 4) << 4) | (b >> 4) for r, g, b in p] for p in pals]
	return out, maps, pal444, digit0

def screen_pack(tiles):
	"""tiles as a tile set: 16 tiles a row of 256 pixels, 4 pixels a word"""
	rows = (len(tiles) + 15) // 16 * 16
	img = Image.new("P", (256, max(rows, 16)))
	ip = img.load()
	for t, idx in enumerate(tiles):
		for i, v in enumerate(idx):
			ip[(t % 16) * 16 + i % 16, (t // 16) * 16 + i // 16] = int(v)
	return tmx2bg.pack4(img, 0)[:rows * 64 * 2]

for sc in SCREENS:
	sc["tiles"], sc["maps"], sc["pals"], sc["digit0"] = screen_tiles(sc)

#
#	Pictures of 30 colours (src/applets/explain, src/applets/won), drawn as
#	BloodLust's intro draws its own: the picture is cut to 30 colours and
#	black (median cut, not dithered, in the hardware's 4 bits a channel),
#	the 15 used most go on layer 0 and the other 15 on layer 1, each pixel
#	on the layer of its colour, and see-through (colour 0) on the other; a
#	black pixel is see-through on both, and the black behind shows. So
#	both layers have tiles in most places, and a tile empty on a layer is
#	0xff in its map. The picture (320x200) is at row 'y' of the screen.
#
#	The won screen sings: its 'lyrics' (sung a line at a time, at the
#	bottom) are syllables and their lengths in beats, BEAT_FRAMES frames a
#	beat. Each line is drawn in the font as a 4 bpp sprite picture 256
#	pixels across: colour 1 its letters, 2 their shadow; after the lines,
#	the bouncing ball (BALL), 8x8, colours 3-5. They go in flash, for the
#	program to copy to KAKADU_RAM.
#

BEAT_FRAMES = 22		# about 163 beats a minute
LYRIC_ROWS = 9			# a line: 8 rows of letters, a row of shadow
BALL = ["..3333..",
	".344443.",
	"34544443",
	"34444443",
	"34444443",
	"34444443",
	".344443.",
	"..3333.."]

# Each line's syllables (text, beats): a syllable's text runs on to the
# next's, a space or not between them as written
WON_LYRICS = [
	[("I ", 1), ("WAS ", 1), ("MADE ", 2), ("FOR ", 1), ("TAX ", 1), ("RE", 1), ("FORM ", 2),
	 ("BA", 1), ("BY,", 3)],
	[("YOU ", 1), ("WERE ", 1), ("MADE ", 2), ("FOR ", 2), ("G", 1), ("S", 1), ("T,", 4)],
	[("I ", 1), ("CAN'T ", 1), ("GET ", 1), ("E", 1), ("NOUGH ", 1), ("OF ", 1), ("YOU ", 1),
	 ("BA", 1), ("BY,", 3)],
	[("CAN ", 1), ("YOU ", 1), ("GET ", 1), ("E", 1), ("NOUGH ", 1), ("OF ", 2), ("ME!", 5)],
]

PICTURES30 = [
	dict(name="explain", png="PleaseExplain.png", y=16),
	dict(name="won", png="Won1.png", y=0, lyrics=WON_LYRICS),
]

def picture30(pc):
	"""each layer's tiles and map, and colours, as screen_tiles() gives them"""
	img = Image.open(pc["png"]).convert("RGB")
	if img.size != (320, 200):
		tmx2bg.fail("%s is %dx%d, not 320x200" % ((pc["png"],) + img.size))
	pic = np.zeros((240, 320, 3), dtype=np.int32)
	pic[pc["y"]:pc["y"] + 200] = (np.asarray(img, dtype=np.int32) * 15 + 127) // 255
	black = (pic == 0).all(axis=2)
	inked = pic[~black]
	q = Image.fromarray((inked * 17).astype("uint8").reshape(1, -1, 3)).quantize(
		30, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
	pal = q.getpalette()
	cols = sorted({tuple((v * 15 + 127) // 255 for v in pal[i:i + 3]) for i in range(0, 90, 3)} - {(0, 0, 0)})
	cols = np.array(cols)
	near = ((pic[:, :, None, :] - cols[None, None, :, :]) ** 2).sum(axis=3).argmin(axis=2)
	near[black] = -1
	count = [(near == i).sum() for i in range(len(cols))]
	order = [i for i in sorted(range(len(cols)), key=lambda i: -count[i]) if count[i]]
	layer_of, number = {}, {}
	for k, i in enumerate(order):
		layer_of[i], number[i] = k // 15, k % 15 + 1
	tiles, maps, pals = [[], []], [[0xff] * (32 * 16) for _ in (0, 1)], []
	for l in (0, 1):
		lut = np.zeros(len(cols) + 1, dtype=np.int32)	# near + 1: black is 0
		for i in order:
			if layer_of[i] == l:
				lut[i + 1] = number[i]
		px = lut[near + 1]
		seen = {}
		for cy in range(15):
			for cx in range(20):
				t = tuple(px[cy * 16:cy * 16 + 16, cx * 16:cx * 16 + 16].reshape(-1))
				if not any(t):
					continue
				if t not in seen:
					seen[t] = len(tiles[l])
					tiles[l].append(t)
				maps[l][cy * 32 + cx] = seen[t]
		if len(tiles[l]) > 255:
			tmx2bg.fail("%s: %d different tiles on layer %d, more than 255" % (pc["png"], len(tiles[l]), l))
		mine = [tuple(cols[i]) for i in order if layer_of[i] == l]
		pals.append([0] + [r << 8 | g << 4 | b for r, g, b in mine] + [0] * (15 - len(mine)))
		print("%s: layer %d, %d colours, %d tiles" % (pc["png"], l, len(mine), len(tiles[l])))
	return tiles, maps, pals

def lyric_sprites(lyrics):
	"""The lines as sprite pictures (64 words a row), then the ball; and each
	line's width, and its syllables' (pixel start, pixel end, frames)"""
	rows, lines = [], []
	for line in lyrics:
		text = "".join(t for t, _ in line)
		if len(text.rstrip()) * 8 > 256:
			tmx2bg.fail("the lyric %r is wider than 256 pixels" % text)
		px = [[0] * 256 for _ in range(LYRIC_ROWS)]
		for i, ch in enumerate(text):
			g = glyph(ch)
			for y in range(8):
				for x in range(8):
					if g[y][x]:
						px[y][i * 8 + x] = 1
						if y + 1 < LYRIC_ROWS and x + 1 + i * 8 < 256 and not px[y + 1][i * 8 + x + 1]:
							px[y + 1][i * 8 + x + 1] = 2
		rows += px
		sy, at = [], 0
		for t, beats in line:
			w = len(t.rstrip()) * 8
			sy.append((at, at + w, beats * BEAT_FRAMES))
			at += len(t) * 8
		lines.append((len(text.rstrip()) * 8, sy))
	for r in BALL:
		rows.append([int(c) if c != "." else 0 for c in r] + [0] * (256 - len(r)))
	words = []
	for r in rows:
		for x in range(0, 256, 4):
			words.append(r[x] | r[x + 1] << 4 | r[x + 2] << 8 | r[x + 3] << 12)
	return words, lines

for pc in PICTURES30:
	pc["tiles"], pc["maps"], pc["pals"] = picture30(pc)
	if "lyrics" in pc:
		pc["lyric_words"], pc["lines"] = lyric_sprites(pc["lyrics"])

#
#	Bundle and headers
#

bundle = tmx2bg.pack4(levels[0]["tiles"], 0) + tmx2bg.pack4(levels[0]["tiles"], 256)
levels[0]["tiles_offset"] = 0
player_offsets = []
for pl in players:
	player_offsets.append(len(bundle))
	for v in pl[8]:
		bundle += bytes((v & 0xff, v >> 8))
# Each level's enemy and power up frames
for lv in levels:
	sp = lv["sprites"]
	sp.kak_offset = len(bundle)
	for v in sp.kak_data:
		bundle += bytes((v & 0xff, v >> 8))
	sp.kakv_offset = len(bundle)
	for v in sp.kakv_data:
		bundle += bytes((v & 0xff, v >> 8))
	sp.bank_offsets = []
	for data in sp.bank_data:
		sp.bank_offsets.append(len(bundle))
		for v in data:
			bundle += bytes((v & 0xff, v >> 8))
# The enemies and power ups: the map's objects, in chunks of the map
# SPAWN_CHUNK tiles square, row by row of chunks, and in each chunk by
# column then row. For each chunk, the number of the first in it (and
# after the last, the number of them all); then them, three words each:
# type, and x, y in pixels. A power up's type is as actors.c's enum
# (A_COIN = 1 ...), and its x, y the middle of its object's top left
# tile (it drops to the floor); a spike's the same, but across the
# middle of its object (two tiles wide); an enemy's is ENEMY_SPAWN + its number in
# enemy_types (the level's enemies.h), its object's type the enemy's name, and its x,
# y the middle of its object's bottom (its feet).
POWER_UPS = ["coin", "heart", "star", "spike"]
SPAWN_CHUNK = 16
SPAWN_CHUNK_MAX = 10		# the most in a chunk: the program reads a row of chunks at a time
WIN_H = 24			# rows of the map the program has in memory (kakadu.c)

def level_spawns(lv):
	"""where John starts, and the enemies and power ups, as above, into lv"""
	path, w, h = lv["path"], lv["w"], lv["h"]
	ENEMY_NAMES = lv["sprites"].ENEMY_NAMES
	if h < WIN_H:
		tmx2bg.fail("%s: the map must be at least %d tiles high, not %d" % (path, WIN_H, h))
	chunks_w, chunks_h = (w + SPAWN_CHUNK - 1) // SPAWN_CHUNK, (h + SPAWN_CHUNK - 1) // SPAWN_CHUNK
	john_start = None
	spawns = []
	for kind, ox, oy, ow, oh in tmx2bg.load_objects(path):
		col, row = int(ox) // 16, int(oy) // 16
		if kind == "john":
			john_start = (int(ox), int(oy + oh))
			continue
		if kind in POWER_UPS:
			x = int(ox + ow / 2) if kind == "spike" else col * 16 + 8
			x, y, kind = x, row * 16 + 8, POWER_UPS.index(kind) + 1
		elif kind in ENEMY_NAMES:
			x, y, kind = int(ox + ow / 2), int(oy + max(oh, 1)), ENEMY_SPAWN + ENEMY_NAMES.index(kind)
			col, row = x // 16, (y - 1) // 16
		else:
			tmx2bg.fail("%s: an object of type %r at %d, %d: not one of john, %s, or an enemy (%s)"
				    % (path, kind, ox, oy, ", ".join(POWER_UPS), ", ".join(ENEMY_NAMES)))
		if not (0 <= col < w and 0 <= row < h):
			tmx2bg.fail("%s: a %s outside the map, at %d, %d" % (path, kind, ox, oy))
		spawns.append(((row // SPAWN_CHUNK) * chunks_w + col // SPAWN_CHUNK, col, row, kind, x, y))
	if john_start is None:
		tmx2bg.fail("%s: no object of type 'john', for where he starts" % path)
	spawns.sort()
	spawn_index = []
	for c in range(chunks_w * chunks_h + 1):
		spawn_index.append(sum(1 for sp in spawns if sp[0] < c) if c < chunks_w * chunks_h else len(spawns))
	for c in range(chunks_w * chunks_h):
		if spawn_index[c + 1] - spawn_index[c] > SPAWN_CHUNK_MAX:
			tmx2bg.fail("%s: %d enemies and power ups in the %d tiles square at column %d, row %d: %d at most"
				    % (path, spawn_index[c + 1] - spawn_index[c], SPAWN_CHUNK, c % chunks_w * SPAWN_CHUNK,
				       c // chunks_w * SPAWN_CHUNK, SPAWN_CHUNK_MAX))
	lv.update(john_start=john_start, spawns=spawns, spawn_index=spawn_index, chunks_w=chunks_w)

# Each level: its tiles (level 1's are at the start), its two maps, and
# its enemies and power ups
for lv in levels:
	if "tiles_offset" not in lv:
		lv["tiles_offset"] = len(bundle)
		bundle += tmx2bg.pack4(lv["tiles"], 0) + tmx2bg.pack4(lv["tiles"], 256)
	lv["map_offset"] = len(bundle)
	bundle += lv["bg"][0] + lv["bg"][1]
	level_spawns(lv)
	lv["spawn_index_offset"] = len(bundle)
	for v in lv["spawn_index"]:
		bundle += bytes((v & 0xff, v >> 8))
	lv["spawn_offset"] = len(bundle)
	for _, col, row, kind, x, y in lv["spawns"]:
		for v in (kind, x, y):
			bundle += bytes((v & 0xff, v >> 8))
title_bg_offset = len(bundle)
for v in title_bg_data:
	bundle += bytes((v & 0xff, v >> 8))
title_art_offset = len(bundle)
for v in title_art_data:
	bundle += bytes((v & 0xff, v >> 8))
title_shield_offset = len(bundle)
for v in title_shield_data:
	bundle += bytes((v & 0xff, v >> 8))
for sc in SCREENS:
	sc["offsets"] = []
	for t in sc["tiles"]:
		sc["offsets"].append((len(bundle), screen_pack(t)))
		bundle += sc["offsets"][-1][1]
for pc in PICTURES30:
	pc["offsets"] = []
	for t in pc["tiles"]:
		pc["offsets"].append((len(bundle), screen_pack(t)))
		bundle += pc["offsets"][-1][1]
	if "lyrics" in pc:
		pc["lyric_offset"] = len(bundle)
		for v in pc["lyric_words"]:
			bundle += bytes((v & 0xff, v >> 8))
crawl_offsets = []
for block in (crawl_data, intro_data, None, crawl_text):
	crawl_offsets.append(len(bundle))
	if block is None:		# the stars: their tiles, then their map
		bundle += screen_pack(star_tiles)
		block = star_block
	for v in block:
		bundle += bytes((v & 0xff, v >> 8))

# The music (it2stream.py): for each module, its tunes' events, then the
# samples they share, each followed by its padding. All of it stays in
# flash.
#
# (name in song.h, module, the orders its tunes start at: None for all of
# them, each ending at the separator (+++) after it, and the row of its last
# pattern music_cycle() has faded it out by, and goes on to the next tune
# (None: it fades out after the tune's end))
SONGS = [
	("INTRO", "INTRO.IT", [0], None),	# the crawl and the title screen
	("KAKADU", "JPTE_1.IT", None, None),	# the Kakadu level: music_cycle() goes round them
	# TEMPORARY: OZZY left out of the bundle, while Middle Australia is out
	# of the game (src/loader.c); SONG_STANDINS keeps SONG_MIDDLE for its
	# applets. Put this line back and SONG_STANDINS to {}.
	#("MIDDLE", "ozzy_squeeze.it", [0], 5),	# Middle Australia: OZZY.IT in 8 channels (squeeze-it.py), straight through, round again (LEVEL_SONGS' cycle)
]
# Songs left out, and the ones song.h gives in their place (SONG_x)
SONG_STANDINS = {"MIDDLE": "SONG_KAKADU"}
modules = []				# (name, path, converted, [(events offset, tune)], sample table)
for name, path, firsts, fade_row in SONGS:
	music = it2stream.convert_tunes(path, firsts or it2stream.tune_starts(path), firsts is None, fade_row)
	tunes = []
	for t in music["tunes"]:
		if len(t["stream"]) >= 65536:
			tmx2bg.fail("%s: %d bytes of events, more than the player can count" % (path, len(t["stream"])))
		tunes.append((len(bundle), t))
		bundle += t["stream"]
	table = []
	for s in music["samples"]:
		table.append((len(bundle), len(s["data"]), s["lbeg"], s["lend"]))
		bundle += it2stream.padded(s)
	if music["ignored"]:
		print("%s: not played: %s" % (path, ", ".join("%s (%s)" % kv for kv in sorted(music["ignored"].items()))))
	modules.append((name, path, music, tunes, table))
MUSIC_CHANNELS = max(m["channels"] for _, _, m, _, _ in modules)

# The sound effects (sfx.py), after the music: each followed by PAD bytes
# of silence, which the player reads past its end
sounds = []				# (name, offset, length)
for name, data in sfx.make():
	if len(bundle) & 1:
		bundle += b"\0"		# on a word
	sounds.append((name, len(bundle), len(data)))
	bundle += data + bytes(it2stream.PAD)

# Each module's sample table (struct music_sample, song.h: four 32 bit
# words, little end first), also in flash: the player copies the playing
# song's into memory when it starts it
module_tables = []			# (offset, samples)
for name, path, music, tunes, table in modules:
	if len(bundle) & 1:
		bundle += b"\0"
	module_tables.append((len(bundle), len(table)))
	for (off, ln, lb, le) in table:
		bundle += struct.pack("<4I", FLASH_IMAGE_WORD + (BUNDLE_OFFSET + off) // 2, ln, lb, le)

with open("bundle.bin", "wb") as f:
	f.write(bundle)

def flash_word(offset):
	return FLASH_IMAGE_WORD + (BUNDLE_OFFSET + offset) // 2

for lv in levels:
	w, h, tiles = lv["w"], lv["h"], lv["tiles"]
	with open(lv["header"], "w") as f:
		f.write("/* %s: generated from %s by gen-assets.py, do not edit */\n\n" % (lv["header"], lv["path"]))
		f.write("#define LEVEL_W\t\t%d\t/* tiles */\n" % w)
		f.write("#define LEVEL_H\t\t%d\n" % h)
		f.write("#define TILESET0\t0x%04x\t/* word address of tiles 0-255 */\n" % TILESET0)
		f.write("#define TILESET1\t0x%04x\t/* word address of tiles 256-511 */\n\n" % TILESET1)
		f.write("/* Its enemy and power up frames, and its enemies (%s, %s) */\n"
			% (LEVEL_SPRITES[lv["header"]]["sheet"], LEVEL_SPRITES[lv["header"]]["enemies"]))
		f.write("#define SPRITES_HEADER\t\"%s\"\n#define ENEMIES_HEADER\t\"%s\"\n\n"
			% (LEVEL_SPRITES[lv["header"]]["header"], LEVEL_SPRITES[lv["header"]]["enemies_header"]))
		f.write("/* The two background maps, one byte per tile, row by row, 0xff where the\n")
		f.write(" * other background has the tile: LEVEL_MAP_WORDS words each in flash at\n")
		f.write(" * LEVEL_FLASH0 and LEVEL_FLASH1 (word addresses), for the program to\n")
		f.write(" * copy the part it needs to memory by DMA */\n")
		f.write("#define LEVEL_FLASH0\t0x%xUL\n" % flash_word(lv["map_offset"]))
		f.write("#define LEVEL_FLASH1\t0x%xUL\n" % flash_word(lv["map_offset"] + w * h))
		f.write("#define LEVEL_MAP_WORDS\t%d\n\n" % (w * h // 2))
		f.write("/* The tile set, for TILESET0 and TILESET1 (level 1's the boot loader copies):\n")
		f.write(" * copy it again from TILES_FLASH0 and TILES_FLASH1, TILES_WORDS0 and\n")
		f.write(" * TILES_WORDS1 words (to the end of the tile set) */\n")
		f.write("#define TILES_FLASH0\t0x%xUL\n#define TILES_WORDS0\t%d\n" % (flash_word(lv["tiles_offset"]), 256 * 64))
		f.write("#define TILES_FLASH1\t0x%xUL\n#define TILES_WORDS1\t%d\n\n" % (flash_word(lv["tiles_offset"] + 256 * 256 // 2), max(lv["n_tiles"] - 256, 16) * 64))
		f.write("/* Where John starts: the left of his sprite, and his feet (pixels) */\n")
		f.write("#define JOHN_START_X\t%d\n#define JOHN_START_FEET\t%d\n\n" % lv["john_start"])
		f.write("/* The stage is cleared when John gets to this column (the map's clear_x):\n")
		f.write(" * 0, never */\n")
		f.write("#define STAGE_CLEAR_X\t%d\n\n" % lv["clear_x"])
		f.write("/* John is underground with his feet in this row or below (the map's\n")
		f.write(" * underground_y), for the music: 0, never */\n")
		f.write("#define UNDERGROUND_Y\t%d\n\n" % lv["underground_y"])
		f.write("/* Its music (song.h): on the surface, underground, and when he dies */\n")
		songs = LEVEL_SONGS[lv["header"]]
		f.write("#define SONG_SURFACE\t(%s)\n#define SONG_UNDERGROUND\t(%s)\n#define SONG_DEATH\t(%s)\n\n"
			% (songs["surface"], songs["underground"], songs["death"]))
		f.write("/* The surface's music is this many songs from SONG_SURFACE, in turn: 0, just the one */\n")
		f.write("#define SONG_CYCLE\t%d\n\n" % songs.get("cycle", 0))
		f.write("/* The enemies and power ups (struct spawn, actors.c), N_SPAWNS of them, in\n")
		f.write(" * flash at SPAWN_FLASH, SPAWN_WORDS words each, in chunks of the map\n")
		f.write(" * SPAWN_CHUNK tiles square, SPAWN_CHUNKS_W of them across, row by row. At\n")
		f.write(" * SPAWN_INDEX_FLASH, a word for each chunk: the number of its first (and\n")
		f.write(" * one more, after the last chunk); at most SPAWN_CHUNK_MAX in a chunk */\n")
		f.write("#define N_SPAWNS\t%d\n#define SPAWN_WORDS\t3\n" % len(lv["spawns"]))
		f.write("#define SPAWN_FLASH\t0x%xUL\n#define SPAWN_INDEX_FLASH\t0x%xUL\n" % (flash_word(lv["spawn_offset"]), flash_word(lv["spawn_index_offset"])))
		f.write("#define SPAWN_CHUNK\t%d\n#define SPAWN_CHUNKS_W\t%d\n#define SPAWN_CHUNK_MAX\t%d\n\n"
			% (SPAWN_CHUNK, lv["chunks_w"], SPAWN_CHUNK_MAX))
		f.write("/* 0xRGB, 4 bits a channel */\n")
		f.write(c_array("tiles_palette", rgb444(tiles, 16)))
		# Few tiles differ in their masks: a byte a tile, the number of its
		# mask in a table of the different ones
		masks = sorted(set(lv["tile_mask"]))
		assert len(masks) <= 256, "%s: %d collision masks, a byte holds 256" % (header, len(masks))
		f.write("\n/* Collision: bit (y * 4 + x) of tile_masks[tile_solid[t]] is set where the\n")
		f.write(" * 4x4 pixel block x, y of tile t (0-511) is solid */\n")
		f.write(c_array("tile_masks", masks))
		f.write(c_array("tile_solid", [masks.index(m) for m in lv["tile_mask"]], ctype="unsigned char", fmt="0x%02x"))
		f.write("\n/* Ladders: bit (t %% 16) of word t / 16 is set for a ladder tile t; the\n")
		f.write(" * left hand tile of each ladder is the even one */\n")
		f.write(c_array("tile_ladder", lv["ladder_bits"]))

def bright_of(pal):
	"""colours half way to white: for flashing while he has a star"""
	out = []
	for c in pal:
		ch = [(c >> k) & 15 for k in (8, 4, 0)]
		ch = [v + (15 - v + 1) // 2 for v in ch]
		out.append(ch[0] << 8 | ch[1] << 4 | ch[2])
	return out

with open("john.h", "w") as f:
	f.write("/* john.h: the players, John and Pete, generated from %s by gen-assets.py,\n * do not edit */\n\n"
		% ", ".join(p for pl in players for p in pl[1]))
	f.write("/* Frames JOHN_W pixels wide at 5 bpp, JOHN_WORDS words a row */\n")
	f.write("#define JOHN_W\t\t%d\n#define JOHN_WORDS\t%d\n\n" % (JOHN_W, JOHN_WORDS))
	f.write("/* Video memory for frames on show (tiles 448-511 of the tile set): rows\n")
	f.write(" * 64 words apart, the sprite's 256 nibble stride */\n")
	f.write("#define SPRITE_RAM\t0x%04x\n\n" % SPRITE_RAM)
	for (name, paths, ph, rgb, made, right, pframes, ticks, data), off in zip(players, player_offsets):
		lo = name.lower()
		f.write("/* %s: frames %s_H high, %s_FRAME_WORDS words each, one after another in\n" % (name.title(), name, name))
		f.write(" * flash from %s_FLASH (a word address). Each animation's frames facing\n" % name)
		f.write(" * right (the first, and how many), then the same mirrored, facing left */\n")
		f.write("#define %s_FLASH\t0x%xUL\n#define %s_H\t\t%d\n#define %s_FRAME_WORDS\t%d\n"
			% (name, flash_word(off), name, ph, name, JOHN_WORDS * ph))
		have = [a[0] for a in made]
		for aname, first, n, loop in made:
			f.write("#define %s_%s\t%d\n#define %s_%s_FRAMES\t%d\n#define %s_%s_LOOP\t%d\t/* after the last: this one */\n"
				% (name, aname, first, name, aname, n, name, aname, loop))
		for aname in ("WALK", "STILL", "JUMP", "DUCK", "CLIMB", "HURT"):
			if aname not in have:
				f.write("#define %s_%s\t0\n#define %s_%s_FRAMES\t0\t/* none */\n#define %s_%s_LOOP\t0\n"
					% (name, aname, name, aname, name, aname))
		f.write("#define %s_LEFT\t%d\t/* add to face left */\n" % (name, len(right)))
		f.write("#define %s_FRAMES\t%d\n\n" % (name, len(pframes)))
		f.write("/* How long each frame facing right shows, in the sprite's ticks */\n")
		f.write(c_array("%s_ticks" % lo, ticks))
		f.write("\n/* 0xRGB, 4 bits a channel; colour 0 is see-through. And the same half\n")
		f.write(" * way to white, for flashing while he has a star */\n")
		f.write(c_array("%s_palette" % lo, rgb444_list(rgb)))
		f.write(c_array("%s_bright_palette" % lo, bright_of(rgb444_list(rgb))))
		f.write("\n")

# Each level's enemy and power up frames, and its enemies
for lv in levels:
	sp, names = lv["sprites"], LEVEL_SPRITES[lv["header"]]
	with open(names["header"], "w") as f:
		f.write("/* %s: generated from %s by gen-assets.py, do not edit */\n\n" % (names["header"], sp.path))
		f.write("/* The frames, at 5 bpp in rows 64 words apart: copy KAKADU_WORDS words\n")
		f.write(" * from flash at KAKADU_FLASH to KAKADU_RAM (word addresses), and those\n")
		f.write(" * that don't fit there, KAKADU_VWORDS words from KAKADU_VFLASH to\n")
		f.write(" * KAKADU_VRAM, in video memory after the tiles (after the level's tiles\n")
		f.write(" * are copied there: TILES_WORDS1 stops at it) */\n")
		f.write("#define KAKADU_FLASH\t0x%xUL\n" % flash_word(sp.kak_offset))
		f.write("#define KAKADU_RAM\t0x%04x\n" % KAKADU_RAM)
		f.write("#define KAKADU_WORDS\t%d\n" % len(sp.kak_data))
		f.write("#define KAKADU_VFLASH\t0x%xUL\n" % flash_word(sp.kakv_offset))
		f.write("#define KAKADU_VRAM\t0x%04x\n" % sp.vram)
		f.write("#define KAKADU_VWORDS\t%d\t/* of %d */\n\n" % (len(sp.kakv_data), sp.vrows * 64))
		f.write("struct kframe {\n\tunsigned short addr;\t/* word address of the top left corner */\n")
		f.write("\tshort w, h;\t\t/* pixels */\n")
		f.write("\tshort x, y;\t\t/* the top left corner from the animation's anchor */\n};\n\n")
		f.write("/* Frames: each animation's first (_R facing right, _L the same mirrored),\n")
		f.write(" * how many, and the size of the box round them. The anchor is the middle\n")
		f.write(" * of the box, but its top left corner for %s, and the middle of the\n"
			" * top of each of BANNER's (STAGE, CLEARED). The enemies' frames\n"
			% " and ".join(a[0] for a in KANIMS if a[5] == "corner"))
		f.write(" * are from K_ENEMY on (%s) */\n" % names["enemies_header"])
		for name, first, n, bw, bh in sp.kanims:
			f.write("#define K_%s\t%d\n#define K_%s_FRAMES\t%d\n" % (name, first, name, n))
			f.write("#define K_%s_W\t%d\n#define K_%s_H\t%d\n" % (name, bw, name, bh))
		f.write("#define K_ENEMY\t%d\n" % sp.K_ENEMY)
		f.write("\n/* The spike's animation, as its sprite plays it: K_SPIKE_STEPS steps, each\n")
		f.write(" * a frame (from K_SPIKE) and the frames it shows for; K_SPIKE_PERIOD frames\n")
		f.write(" * round them all */\n")
		f.write("#define K_SPIKE_STEPS\t%d\n#define K_SPIKE_PERIOD\t%d\n" % (len(sp.spike_steps), sum(n for _, n in sp.spike_steps)))
		f.write("static const unsigned char spike_steps[K_SPIKE_STEPS][2] = {\n\t%s\n};\n\n"
			% ", ".join("{ %d, %d }" % st for st in sp.spike_steps))
		f.write("#define K_FRAMES\t%d\n\n" % len(sp.kframes))
		f.write("/* The frames' table, K_FRAMES of them, comes in KAKADU_RAM with the frames\n")
		f.write(" * (it is in none of the program's memory):\n")
		for name, fr in sp.kframes:
			f.write(" *\t{ 0x%04x, %2d, %2d, %3d, %3d }\t%s\n"
				% ((sp.kframe_addr(name), len(fr[0]), len(fr)) + sp.kxy[name] + (name,)))
		f.write(" */\n")
		f.write("#define KAKADU_TABLE\t0x%04x\t/* word address */\n" % sp.ktable)
		f.write("#define kframes\t((const struct kframe*)(KAKADU_TABLE * 2U))\n\n")
		f.write("/* 0xRGB, 4 bits a channel; colour 0 is see-through (32 of them, the\n")
		f.write(" * last black if the sheet has fewer) */\n")
		f.write(c_array("kakadu_palette", (rgb444_list(sp.ksh.palette) + [0] * 32)[:32]))

	with open(names["enemies_header"], "w") as f:
		text = enemyxml.c_header(sp.enemies, names["enemies_header"])
		text = text[:text.rindex("#endif")]
		f.write(text.replace("don't edit */", "gen-assets.py put it here from the XMLs in %s;\n * don't edit */" % names["enemies"], 1))
		f.write("/* The enemies' sprites (gen-assets.py): for each, its 20 animations\n")
		f.write(" * (ENEMYED_WALK ... + ENEMYED_LEFT): the first of its frames in %s,\n" % names["header"])
		f.write(" * how many, and the frames it loops between (loop_end -1: it doesn't\n")
		f.write(" * loop, it goes round). An animation the sprite has no frames of in\n")
		f.write(" * %s is its walk. A frame is anchored at the middle of the\n" % sp.path)
		f.write(" * bottom of the whole frame, w x h (the enemy's x and its feet) */\n")
		f.write("struct eanim {\n\tshort first;\n\tsigned char n, loop_start, loop_end;\n};\n\n")
		f.write("/* For each enemy frame, from K_ENEMY: its size, its gun (the spriter's\n")
		f.write(" * 4 x 1 bar's left end, from the top left; 0, 0: none) and its ticks */\n")
		f.write("struct eframe {\n\tunsigned char w, h, gun_x, gun_y, ticks;\n};\n\n")
		f.write("struct enemy_type {\n\tconst struct enemyvm_prog* prog;\n\tconst struct eanim* anims;\n};\n\n")
		f.write("#define ENEMY_SPAWN\t%d\t/* a spawn of this type and up is enemy_types[type - ENEMY_SPAWN] */\n" % ENEMY_SPAWN)
		f.write("#define N_ENEMY_TYPES\t%d\n" % len(sp.enemies))
		f.write("#define ENEMY_RAM_WORDS\t%d\t/* the most RAM an enemy needs */\n" % sp.ENEMY_RAM_WORDS)
		f.write("#define ENEMY_SLOTS\t%d\t/* enemies and bullets at once */\n\n" % ENEMY_SLOTS)
		if sp.coins:
			f.write("/* The coins each enemy type throws out when it's beaten */\n")
			f.write("#define ENEMY_COINS\n")
			f.write("static const unsigned char enemy_coins[N_ENEMY_TYPES] = { %s };\n\n"
				% ", ".join(str(sp.coins.get(e.name, 0)) for e in sp.enemies))
		if sp.banks:
			c = sp.kbank_copy
			f.write("/* Banks: enemies whose frames share memory (%s), one bank's at a\n"
				% "; ".join(", ".join(b) for b in sp.banks))
			f.write(" * time. The level starts with bank 0's; to have bank b's, copy\n")
			f.write(" * KBANK_WORDS words from kbank_flash[b] to KBANK_RAM, then KBANK_VWORDS\n")
			f.write(" * from kbank_flash[b] + KBANK_WORDS to KBANK_VRAM. enemy_bank[]: each\n")
			f.write(" * enemy type's, -1 if its frames are always there */\n")
			f.write("#define KBANKS\t\t%d\n" % len(sp.banks))
			f.write("#define KBANK_RAM\t0x%04x\n#define KBANK_WORDS\t%d\n" % (c["ram"], c["ram_words"]))
			f.write("#define KBANK_VRAM\t0x%04x\n#define KBANK_VWORDS\t%d\n" % (c["vram"], c["vram_words"]))
			f.write("static const unsigned long kbank_flash[KBANKS] = { %s };\n"
				% ", ".join("0x%xUL" % flash_word(o) for o in sp.bank_offsets))
			f.write("static const signed char enemy_bank[N_ENEMY_TYPES] = { %s };\n\n"
				% ", ".join(str(sp.bank_of.get(e.name, -1)) for e in sp.enemies))
		f.write("static const struct eframe eframes[%d] = {\n" % max(len(sp.eframes), 1))
		for fr in sp.eframes or [(0, 0, 0, 0, 0)]:	# (none: one, unused)
			f.write("\t{ %d, %d, %d, %d, %d },\n" % fr)
		f.write("};\n\n")
		snames = {}
		for e in sp.enemies:
			if e.sprite_file in snames:
				continue
			n = re.sub(r"\W", "_", os.path.splitext(os.path.basename(e.sprite_file))[0].lower())
			snames[e.sprite_file] = n
			f.write("static const struct eanim eanims_%s[20] = {\n" % n)
			for ai, (first, cnt, ls, le, _) in enumerate(sp.esprites[e.sprite_file]):
				f.write("\t{ %d, %d, %d, %d },\t/* %s */\n" % (first, cnt, ls, le, spritesheet.sf.ANIM_NAMES[ai]))
			f.write("};\n\n")
		f.write("/* What fires a bullet finds it here by its prog */\n")
		f.write("static const struct enemy_type enemy_types[%s] = {\n" % ("N_ENEMY_TYPES" if sp.enemies else "1"))
		for e in sp.enemies:
			f.write("\t{ &enemy_%s, eanims_%s },\n" % (e.c_name, snames[e.sprite_file]))
		if not sp.enemies:
			f.write("\t{ 0, 0 },\t/* none: one, unused */\n")
		f.write("};\n\n#endif\n")

with open("title.h", "w") as f:
	f.write("/* title.h: generated from sprites/title_sheet.xml by gen-assets.py, do not edit */\n\n")
	f.write("/* All 5 bpp, in rows 64 words apart. Copy TITLE_BG_WORDS words from flash\n")
	f.write(" * at TITLE_BG_FLASH to TITLE_BG_RAM (the shield and the chain), and\n")
	f.write(" * TITLE_ART_WORDS from TITLE_ART_FLASH to TITLE_ART_RAM (word addresses) */\n")
	f.write("#define TITLE_BG_FLASH\t0x%xUL\n" % flash_word(title_bg_offset))
	f.write("#define TITLE_BG_RAM\t0x%04x\n" % TITLE_BG_RAM)
	f.write("#define TITLE_BG_WORDS\t%d\n" % len(title_bg_data))
	f.write("#define TITLE_ART_FLASH\t0x%xUL\n" % flash_word(title_art_offset))
	f.write("#define TITLE_ART_RAM\t0x%04x\n" % SPRITE_RAM)
	f.write("#define TITLE_ART_WORDS\t%d\n\n" % len(title_art_data))
	f.write("/* The GST shield, SHIELD_W x SHIELD_H, the background: background layer 0,\n")
	f.write(" * its tiles (4 bpp, shield_bg_palette) and then its map (32 tiles a\n")
	f.write(" * row, TITLE_SHIELD_ROWS rows, at word TITLE_SHIELD_MAP): copy\n")
	f.write(" * TITLE_SHIELD_WORDS words from TITLE_SHIELD_FLASH to TITLE_SHIELD_RAM */\n")
	f.write("#define TITLE_SHIELD_FLASH\t0x%xUL\n" % flash_word(title_shield_offset))
	f.write("#define TITLE_SHIELD_RAM\t0x%04x\n" % TILESET0)
	f.write("#define TITLE_SHIELD_WORDS\t%d\n" % len(title_shield_data))
	f.write("#define TITLE_SHIELD_MAP\t0x%04x\n" % TITLE_SHIELD_MAP)
	f.write("#define TITLE_SHIELD_ROWS\t%d\n" % TITLE_SHIELD_ROWS)
	f.write("#define SHIELD_W\t%d\n#define SHIELD_H\t%d\n\n" % (SHIELD_W, SHIELD_H))
	f.write("/* The chain: CHAIN_FRAMES frames of it turning, side by side, each\n")
	f.write(" * CHAIN_W x CHAIN_H and joining onto itself top to bottom */\n")
	f.write("#define CHAIN_ADDR\t0x%04x\n" % (TITLE_BG_RAM + SHIELD_WORDS))
	f.write("#define CHAIN_W\t\t%d\n#define CHAIN_H\t\t%d\n" % (CHAIN_W, CHAIN_H))
	f.write("#define CHAIN_FRAME_WORDS\t%d\t/* from one frame to the next */\n" % (CHAIN_W // 3))
	f.write("#define CHAIN_FRAMES\t%d\n\n" % CHAIN_FRAMES)
	f.write("/* The boxers to choose from for a one player game, each one sprite\n")
	f.write(" * (in title_palette, or shield_palette, darker, when not chosen) */\n")
	for name, (wd, bw, bh) in boxer_at.items():
		u = name[:-5].upper()
		f.write("#define %s_BOXER_ADDR\t0x%04x\n" % (u, TITLE_BG_RAM + CHAIN_H * SHEET_WORDS + wd))
		f.write("#define %s_BOXER_W\t%d\n#define %s_BOXER_H\t%d\n" % (u, bw, u, bh))
	f.write("\n/* The words, in title_palette, WORD_H rows each */\n")
	f.write("#define WORD_H\t\t%d\n" % WORD_H)
	for name, (y, ww) in word_at.items():
		f.write("#define WORD_%s_ADDR\t0x%04x\n#define WORD_%s_W\t%d\n"
			% (name, TITLE_BG_RAM + y * SHEET_WORDS + SHIELD_WORDS, name, ww))
	f.write("\n/* The credits: CREDIT_CARDS cards, card k lines credit_first[k] to\n")
	f.write(" * credit_first[k + 1] - 1; each line in title_palette, WORD_H rows, at\n")
	f.write(" * credit_addr[] and credit_w[] pixels wide */\n")
	f.write("#define CREDIT_CARDS\t%d\n" % len(TITLE_CREDITS))
	f.write(c_array("credit_first", credit_first, 16, "unsigned char"))
	f.write(c_array("credit_addr", [TITLE_BG_RAM + y * SHEET_WORDS for y, _ in credit_lines], 8))
	f.write(c_array("credit_w", [w for _, w in credit_lines], 16, "unsigned char"))
	f.write("\n/* The title art */\n")
	f.write("#define TITLE_W\t\t%d\n#define TITLE_H\t\t%d\n\n" % (TITLE_W, TITLE_H))
	f.write("/* 0xRGB, 4 bits a channel; colour 0 is see-through (and title_palette[0]\n")
	f.write(" * is the screen's background). The chain and the title art use\n")
	f.write(" * title_palette, the boxer not chosen shield_palette (darker); the\n")
	f.write(" * shield's tiles shield_bg_palette, its colours from shield_palette */\n")
	f.write(c_array("title_palette", rgb444_list(title_rgb)))
	f.write("\n")
	f.write(c_array("shield_palette", rgb444_list(shield_rgb)))
	f.write("\n")
	f.write(c_array("shield_bg_palette", [0] + rgb444_list(shield_bg_rgb) + [0] * (15 - len(shield_bg_rgb))))

with open("song.h", "w") as f:
	f.write("/* song.h: the music, generated by gen-assets.py (it2stream.py), do not edit */\n\n")
	f.write("#ifndef SONG_H\n#define SONG_H\n\n")
	f.write("/* The songs, for music_start(), and the tunes of each module one after\n")
	f.write(" * another, for music_cycle(): SONG_x is its first, SONG_x_TUNES of them */\n")
	n = 0
	for name, path, music, tunes, table in modules:
		f.write("#define SONG_%s\t%d\t/* %s */\n" % (name, n, path))
		f.write("#define SONG_%s_TUNES\t%d\n" % (name, len(tunes)))
		for i, (off, t) in enumerate(tunes):
			f.write("\t\t\t/* %d: %.0f s, looping from %.1f s */\n" % (n + i, t["seconds"], t["loop_seconds"]))
		n += len(tunes)
	for name, standin in SONG_STANDINS.items():
		f.write("#define SONG_%s\t%s\t/* left out of the bundle: a stand-in */\n" % (name, standin))
		f.write("#define SONG_%s_TUNES\t1\n" % name)
	f.write("#define MUSIC_SONGS\t%d\n\n" % n)
	f.write("#define MUSIC_CHANNELS\t%d\t/* the most a song has */\n" % MUSIC_CHANNELS)
	f.write("#define MUSIC_PAD\t%d\t/* bytes after each sample in flash */\n\n" % it2stream.PAD)
	f.write("/* A sample: flash word address, length, loop (end == length: none) */\n")
	f.write("struct music_sample {\n")
	f.write("\tunsigned long flash;\n\tunsigned long length, loop_start, loop_end;\n};\n\n")
	f.write("/* A module: its samples' table (struct music_sample each) in flash, at\n")
	f.write(" * this word address, and how many; the player copies the playing one's\n")
	f.write(" * into memory, which holds MUSIC_SAMPLES_MAX */\n")
	f.write("struct music_module {\n\tunsigned long samples;\n\tunsigned short n;\n};\n\n")
	f.write("#define MUSIC_MODULES\t%d\n" % len(modules))
	f.write("#define MUSIC_SAMPLES_MAX\t%d\n\n" % max(n for _, n in module_tables))
	f.write("static const struct music_module MUSIC_MODULE[MUSIC_MODULES] = {\n")
	for (name, path, _, _, _), (off, n) in zip(modules, module_tables):
		f.write("\t{ 0x%xUL, %d },\t/* %s */\n" % (flash_word(off), n, path))
	f.write("};\n\n")
	f.write("/* A song: its events' flash word address, the byte of them it loops\n")
	f.write(" * back to at their end, and its module (MUSIC_MODULE[]) */\n")
	f.write("struct music_song {\n")
	f.write("\tunsigned long flash;\n\tunsigned short loop;\n\tunsigned short module;\n};\n\n")
	f.write("static const struct music_song MUSIC_SONG[MUSIC_SONGS] = {\n")
	for m, (name, path, music, tunes, table) in enumerate(modules):
		for off, t in tunes:
			f.write("\t{ 0x%xUL, %d, %d },\n" % (flash_word(off), t["loop"], m))
	f.write("};\n\n")
	f.write("/* The sound effects (sfx.py), for sfx_play(): one cuts in on another\n")
	f.write(" * unless that one's number is higher */\n")
	for i, (name, off, ln) in enumerate(sounds):
		f.write("#define SFX_%s\t%d\t/* %.2f s */\n" % (name.upper(), i, ln / sfx.RATE))
	f.write("#define SFX_COUNT\t%d\n\n" % len(sounds))
	f.write("static const struct music_sample SFX_SAMPLES[SFX_COUNT] = {\n")
	for name, off, ln in sounds:
		f.write("\t{ 0x%xUL, %dUL, %dUL, %dUL },\n" % (flash_word(off), ln, ln, ln))
	f.write("};\n\n#endif\n")

# The crawl's memory (word addresses). Its two pictures (one shown while
# the other is drawn) are in video memory under the text, in the upper
# bank, free until the title loads: the one with the stars (CRAWL_FB) in
# TILESET1, the other in TILESET0. The room for drawing, then the tables
# and the text, are at the top of KAKADU_RAM.
CRAWL_FB = TILESET1
CRAWL_FB2 = TILESET0
if CRAWL_FB + CRAWL_ROWS * FB_STRIDE > CRAWL_TEXT_RAM or CRAWL_FB2 + CRAWL_ROWS * FB_STRIDE > CRAWL_FB:
	tmx2bg.fail("the crawl's pictures overlap each other or the text")
# The stars' tiles and map, after the second picture
CRAWL_STARS = 0xb000
CRAWL_STARS_WORDS = STAR_TILES // 16 * 1024 + len(star_block)
if CRAWL_STARS < CRAWL_FB2 + CRAWL_ROWS * FB_STRIDE or CRAWL_STARS + CRAWL_STARS_WORDS > CRAWL_FB:
	tmx2bg.fail("the crawl's stars overlap its pictures")
CRAWL_EXP_BYTES = 8 + INTRO_W + 8		# a row, a byte a pixel, with zeros each side
CRAWL_EXP = 0x8000 - CRAWL_EXP_BYTES // 2
CRAWL_TMP = CRAWL_EXP - CRAWL_ROW_WORDS
CRAWL_DIRTY = CRAWL_TMP - (CRAWL_ROWS + 1) // 2
CRAWL_DATA = CRAWL_DIRTY - len(crawl_data)
if CRAWL_DATA < KAKADU_RAM:
	tmx2bg.fail("the crawl's tables and text reach 0x%04x, below KAKADU_RAM" % CRAWL_DATA)

for sc in SCREENS:
	name = sc.get("cname", sc["name"])	# the C names' prefix
	NAME = name.upper()
	with open(sc["name"] + ".h", "w") as f:
		f.write("/* %s.h: a picture for the whole screen, generated from %s by\n" % (sc["name"], sc["png"]))
		f.write(" * gen-assets.py, do not edit */\n\n#ifndef %s_H\n#define %s_H\n\n" % ((sc["name"].upper(),) * 2))
		f.write("/* Layer l's tiles: copy %s_TILESl_WORDS words from %s_TILESl_FLASH\n" % (NAME, NAME))
		f.write(" * to its tile set (TILESET0, TILESET1) */\n")
		for l in (0, 1):
			off, data = sc["offsets"][l]
			f.write("#define %s_TILES%d_FLASH\t0x%xUL\n#define %s_TILES%d_WORDS\t%d\n"
				% (NAME, l, flash_word(off), NAME, l, len(data) // 2))
		if sc["digit0"] is not None:
			f.write("\n/* The numbers: each _DIGITS tiles of layer 1's map from column _X,\n")
			f.write(" * row _Y; the tiles of the digits from %s_DIGIT0 ('0'), and a black\n" % NAME)
			f.write(" * one, %s_BLANK */\n" % NAME)
			for num, x, y, n in sc["numbers"]:
				f.write("#define %s_%s_X\t%d\n#define %s_%s_Y\t%d\n#define %s_%s_DIGITS\t%d\n"
					% (NAME, num, x, NAME, num, y, NAME, num, n))
			f.write("#define %s_DIGIT0\t%d\n#define %s_BLANK\t%d\n"
				% (NAME, sc["digit0"], NAME, sc["digit0"] + 10))
		f.write("\n/* The colours of each layer: 0xRGB, 0 see-through */\n")
		for l in (0, 1):
			f.write(c_array("%s_palette%d" % (name, l), sc["pals"][l]))
		f.write("\n/* The maps: 32 tiles a row (20 on the screen), 16 rows; 0xff: the other\n")
		f.write(" * layer's. On a word: the layers take word addresses */\n")
		for l in (0, 1):
			f.write(c_array("%s_map%d" % (name, l), sc["maps"][l], 32, "unsigned char")
				.replace("] = {", "] __attribute__((aligned(2))) = {"))
		f.write("\n#endif\n")

for pc in PICTURES30:
	name, NAME = pc["name"], pc["name"].upper()
	with open(name + ".h", "w") as f:
		f.write("/* %s.h: a picture of 30 colours for the whole screen, generated from\n" % name)
		f.write(" * %s by gen-assets.py, do not edit */\n\n#ifndef %s_H\n#define %s_H\n\n" % (pc["png"], NAME, NAME))
		f.write("/* Layer l's tiles: copy %s_TILESl_WORDS words from %s_TILESl_FLASH\n" % (NAME, NAME))
		f.write(" * to its tile set (TILESET0, TILESET1) */\n")
		for l in (0, 1):
			off, data = pc["offsets"][l]
			f.write("#define %s_TILES%d_FLASH\t0x%xUL\n#define %s_TILES%d_WORDS\t%d\n"
				% (NAME, l, flash_word(off), NAME, l, len(data) // 2))
		f.write("\n/* The colours of each layer: 0xRGB, 0 see-through */\n")
		for l in (0, 1):
			f.write(c_array("%s_palette%d" % (name, l), pc["pals"][l]))
		f.write("\n/* The maps: 32 tiles a row (20 on the screen), 16 rows; 0xff: none.\n")
		f.write(" * On a word: the layers take word addresses */\n")
		for l in (0, 1):
			f.write(c_array("%s_map%d" % (name, l), pc["maps"][l], 32, "unsigned char")
				.replace("] = {", "] __attribute__((aligned(2))) = {"))
		f.write("\n/* The picture's rows on the screen */\n#define %s_TOP\t%d\n#define %s_BOTTOM\t%d\n"
			% (NAME, pc["y"], NAME, pc["y"] + 200))
		if "lyrics" in pc:
			lines = pc["lines"]
			f.write("\n/* The karaoke: copy %s_LYRIC_WORDS words from %s_LYRIC_FLASH\n" % (NAME, NAME))
			f.write(" * to KAKADU_RAM: line n's picture (256 pixels, 64 words a row, so\n")
			f.write(" * %s_LYRIC_ROWS rows) n * %s_LYRIC_ROWS rows on, and the ball's\n" % (NAME, NAME))
			f.write(" * (8x8) after them, at row %s_BALL_ROW. Colour 1: the letters, 2:\n" % NAME)
			f.write(" * their shadow, 3-5: the ball */\n")
			f.write("#define %s_LYRIC_FLASH\t0x%xUL\n#define %s_LYRIC_WORDS\t%d\n"
				% (NAME, flash_word(pc["lyric_offset"]), NAME, len(pc["lyric_words"])))
			f.write("#define %s_LYRIC_ROWS\t%d\n#define %s_LINES\t%d\n#define %s_BALL_ROW\t%d\n"
				% (NAME, LYRIC_ROWS, NAME, len(lines), NAME, len(lines) * LYRIC_ROWS))
			f.write("\n/* Each line: its width in pixels, its first syllable in %s_syllable[],\n" % name)
			f.write(" * and how many it has */\n")
			f.write("static const struct { short w, first, n; } %s_line[%s_LINES] = {\n" % (name, NAME))
			k = 0
			for w, sy in lines:
				f.write("\t{ %d, %d, %d },\n" % (w, k, len(sy)))
				k += len(sy)
			f.write("};\n\n/* Each syllable: its pixels in its line (x0 to x1), and its frames */\n")
			f.write("#define %s_SYLLABLES\t%d\n" % (NAME, k))
			f.write("static const struct { short x0, x1, frames; } %s_syllable[%s_SYLLABLES] = {\n" % (name, NAME))
			for (w, sy), line in zip(lines, pc["lyrics"]):
				for (x0, x1, fr), (t, _) in zip(sy, line):
					f.write("\t{ %d, %d, %d },\t/* %s */\n" % (x0, x1, fr, t.strip()))
			f.write("};\n")
		f.write("\n#endif\n")

with open("crawl.h", "w") as f:
	f.write("/* crawl.h: the opening crawl, generated by gen-assets.py, do not edit */\n\n")
	f.write("#ifndef CRAWL_H\n#define CRAWL_H\n\n")
	f.write("/* The crawl, as it is laid out:\n")
	for line in crawl_lines:
		f.write(" *\t%s\n" % line)
	f.write(" */\n\n")
	f.write("/* The picture: CRAWL_ROWS rows of the screen from CRAWL_TOP, 256 pixels\n")
	f.write(" * (64 words) a row at 4 bpp, at word addresses CRAWL_FB and CRAWL_FB2 (in\n")
	f.write(" * the upper bank: written with st.ex) */\n")
	f.write("#define CRAWL_TOP\t%d\n#define CRAWL_ROWS\t%d\n" % (CRAWL_TOP, CRAWL_ROWS))
	f.write("#define CRAWL_FB\t0x%04x\n#define CRAWL_FB2\t0x%04x\n\n" % (CRAWL_FB, CRAWL_FB2))
	f.write("/* The stars, a background layer: copy CRAWL_STARS_WORDS words from\n")
	f.write(" * CRAWL_STARS_FLASH to CRAWL_STARS, the tile set; the map (32 tiles a row,\n")
	f.write(" * 16 rows, 0xff: none) is at CRAWL_STARS_MAP */\n")
	f.write("#define CRAWL_STARS_FLASH\t0x%xUL\n" % flash_word(crawl_offsets[2]))
	f.write("#define CRAWL_STARS\t0x%04x\n#define CRAWL_STARS_WORDS\t%d\n" % (CRAWL_STARS, CRAWL_STARS_WORDS))
	f.write("#define CRAWL_STARS_MAP\t0x%04x\n\n" % (CRAWL_STARS + STAR_TILES // 16 * 1024 + STAR_MAP_PAD))
	f.write("/* Copy CRAWL_DATA_WORDS words from CRAWL_DATA_FLASH to CRAWL_DATA (word\n")
	f.write(" * addresses): the tables and the text, at these places in it */\n")
	f.write("#define CRAWL_DATA_FLASH\t0x%xUL\n" % flash_word(crawl_offsets[0]))
	f.write("#define CRAWL_DATA\t0x%04x\n" % CRAWL_DATA)
	f.write("#define CRAWL_DATA_WORDS\t%d\n" % len(crawl_data))
	at = CRAWL_DATA
	f.write("#define CRAWL_ZT\t0x%04x\t/* CRAWL_ROWS + 1 rows: the text row each\n" % at)
	f.write("\t\t\t\t * screen row starts at, in 1/%d, from the bottom */\n" % Z_UNIT)
	at += len(crawl_zt)
	f.write("#define CRAWL_TAB\t0x%04x\t/* a struct crawl_row (crawl.c) for each screen row */\n" % at)
	at += len(crawl_tab)
	f.write("#define CRAWL_NIB\t0x%04x\t/* a nibble of the text to 4 pixels */\n" % at)
	at += len(nib_table)
	f.write("#define CRAWL_INDEX\t0x%04x\t/* a word a row of the text: where it is, or 0 */\n" % at)
	f.write("\n/* The text's rows, but the blank ones: copy CRAWL_TEXT_WORDS words from\n")
	f.write(" * CRAWL_TEXT_FLASH to CRAWL_TEXT_RAM, in video memory (the upper bank) */\n")
	f.write("#define CRAWL_TEXT_FLASH\t0x%xUL\n" % flash_word(crawl_offsets[3]))
	f.write("#define CRAWL_TEXT_RAM\t0x%04x\n" % CRAWL_TEXT_RAM)
	f.write("#define CRAWL_TEXT_WORDS\t%d\n" % len(crawl_text))
	f.write("#define CRAWL_TEXT_ROWS\t%d\n" % CRAWL_TEXT_ROWS)
	f.write("#define CRAWL_ROW_WORDS\t%d\t/* 1 bpp, the left pixel in the top bit */\n" % CRAWL_ROW_WORDS)
	f.write("#define CRAWL_Z_SHIFT\t%d\t/* CRAWL_ZT >> this: rows */\n\n" % (Z_UNIT.bit_length() - 1))
	f.write("/* Memory for drawing, between them and the picture: a row a byte a\n")
	f.write(" * pixel (with 8 zeros each side), rows of the text ORed together, and a\n")
	f.write(" * byte a screen row, 1 if anything has been drawn there */\n")
	f.write("#define CRAWL_EXP\t0x%04x\n#define CRAWL_TMP\t0x%04x\n#define CRAWL_DIRTY\t0x%04x\n\n"
		% (CRAWL_EXP, CRAWL_TMP, CRAWL_DIRTY))
	f.write("/* \"A long time ago...\": INTRO_LINES lines of 8 rows, INTRO_ROW_WORDS words a row */\n")
	f.write("#define INTRO_FLASH\t0x%xUL\n" % flash_word(crawl_offsets[1]))
	f.write("#define INTRO_LINES\t%d\n#define INTRO_ROW_WORDS\t%d\n\n" % (len(INTRO_TEXT), INTRO_ROW_WORDS))
	f.write("/* Colours: the text's 1 to TEXT_COLOURS, dim to bright, and the stars'\n")
	f.write(" * STAR_COLOUR0 on */\n")
	f.write("#define TEXT_COLOURS\t%d\n#define STAR_COLOUR0\t%d\n\n" % (TEXT_COLOURS, STAR_COLOURS[0]))
	f.write("#endif\n")
