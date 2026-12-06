#!/usr/bin/env python3
#
#	genmap1_2.py: make level1_2.tmx, a level 512x128 tiles, for JPTA.
#
#	    python3 genmap1_2.py [--seed N] [--example example.tmx] [-o level1_2.tmx]
#
#	It is laid out by hand, more or less, and tiled the way genmap.py tiles
#	level1.tmx (from the example level), with its trees, islands, ladders
#	and spikes:
#
#	  the surface    John starts on the left and runs along hills, under
#	                 cockatoos and among wombats, until a wall of
#	                 radioactive barrels (WALL_X0 - WALL_X1) blocks the way:
#	                 too high to jump, and nothing to jump from near it
#	  the cavern     a ladder down (ENTRANCE_X) to a massive cavern under
#	                 the wall, full of wombats and spikes, with ledges
#	  the side caves ladders down from the cavern's floor to small caves
#	                 with power ups, which lead nowhere
#	  the way out    a ladder up at the cavern's far end (EXIT_X), to the
#	                 surface past the barrels, then wombats until column
#	                 CLEAR_X, where the stage is cleared (the map's
#	                 clear_x property: John runs off the screen and
#	                 STAGE CLEARED flashes)
#

import argparse
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import genmap
import tmx2bg
import tileclass
from tileclass import SKY, CAVE, DIRT

W, H = 512, 128
genmap.W, genmap.H = W, H

GROUND = 18			# the surface's dirt row where it's flat: the start, the wall, the ladders, the end
WALL_X0, WALL_X1 = 250, 257	# the barrels: four of them across
WALL_BARRELS = 4		# and high (3 rows each)
ENTRANCE_X = 216		# the ladder down to the cavern
CAVE_X0, CAVE_X1 = 198, 342	# the cavern's columns
CAVE_FLOOR = 46			# its floor's dirt row (it steps up and down a row from here)
EXIT_X = 334			# the ladder up out of it
CLEAR_X = 500			# the stage is cleared here (tiles)
SIDE_TOP, SIDE_FLOOR = 55, 62	# the side caves' first open row and their floor
SIDE_CAVES = [			# first column, width, what's in them
	(230, 13, ["heart", "coin", "coin", "coin"]),
	(268, 12, ["star", "coin", "coin"]),
	(302, 14, ["heart", "coin", "coin", "coin", "coin"]),
]

# Barrel tiles (gids, left and right), three rows a barrel, top down
BARREL_BOTTOM = [(323, 324), (325, 326), (321, 322)]	# on the grass
BARRELS = [
	[(323, 324), (332, 331), (334, 333)],
	[(327, 328), (329, 330), (334, 333)],		# with the hazard stripes
]

CRACK, PLAIN_DIRT = 166 - 1, 5 - 1	# tiles (gids less one)
SKY_TILE, GRASS_EDGE = 104 - 1, (141 - 1, 142 - 1)

def side_ladder(cave):
	"""a side cave's ladder: its left column, even (kakadu.c)"""
	return (cave[0] + cave[1] // 2) & ~1

def flat(lv, x0, x1, row):
	for x in range(max(x0, 0), min(x1, W - 1) + 1):
		lv.surface[x] = row

def make_surface(lv):
	"""hills, flat at the start, by the ladders and the wall, and at the end"""
	rnd = lv.rnd
	x, s = 0, GROUND
	while x < W:
		run = rnd.randint(8, 20)
		for i in range(x, min(x + run, W)):
			lv.surface[i] = s
		x += run
		s = min(max(s + rnd.choice((-2, -1, -1, 1, 1, 2)), GROUND - 4), GROUND + 2)
	flat(lv, 0, 14, GROUND)
	flat(lv, ENTRANCE_X - 12, WALL_X1 + 16, GROUND)
	flat(lv, EXIT_X - 10, EXIT_X + 12, GROUND)
	flat(lv, CLEAR_X - 16, W - 1, GROUND)
	for x in range(W):
		lv.fill(x, 0, x, lv.surface[x] - 1, SKY)

def run_off(lv):
	"""the ground John runs off the screen on when the stage is cleared:
	level all the way (he doesn't stop at bumps then), a plain grass edge"""
	for x in range(CLEAR_X - 14, W):
		lv.fixed[(x, GROUND - 1)] = SKY_TILE
		lv.fixed[(x, GROUND)] = GRASS_EDGE[x & 1]

def barrel_wall(lv):
	"""stacked barrels on the grass, too high to jump"""
	rnd = lv.rnd
	for bx in range(WALL_X0, WALL_X1 + 1, 2):
		for k in range(WALL_BARRELS):
			pieces = BARREL_BOTTOM if k == 0 else rnd.choice(BARRELS)
			top = GROUND - 3 * (k + 1)
			for i, (l, r) in enumerate(pieces):
				lv.fixed[(bx, top + i)] = l - 1
				lv.fixed[(bx + 1, top + i)] = r - 1

def make_cavern(lv):
	"""the massive cavern: a rough ceiling, a floor that steps a row up and
	down, and ledges; its floor's dirt row for each column"""
	rnd = lv.rnd
	floor = {}
	x, f = CAVE_X0, CAVE_FLOOR
	while x <= CAVE_X1:
		run = rnd.randint(10, 18)
		for i in range(x, min(x + run, CAVE_X1 + 1)):
			floor[i] = f
		x += run
		f = min(max(f + rnd.choice((-1, 1)), CAVE_FLOOR - 1), CAVE_FLOOR + 1)
	# level under the ladders
	for lx in [ENTRANCE_X, EXIT_X] + [side_ladder(c) for c in SIDE_CAVES]:
		for i in range(lx - 3, lx + 5):
			if i in floor:
				floor[i] = floor[lx]
	top = rnd.randint(25, 28)
	for x in range(CAVE_X0, CAVE_X1 + 1):
		if rnd.random() < 0.35:
			top = min(max(top + rnd.choice((-1, 1)), 24), 28)
		# lower at the ends, like the walls of a cave
		edge = min(x - CAVE_X0, CAVE_X1 - x)
		t = top + max(0, 6 - edge) * 2
		lv.fill(x, t, x, floor[x] - 1, CAVE)
	lv.cave_floor = floor
	return floor

def cave_ledges(lv, floor, avoid):
	"""ledges two rows thick: one 5 rows over the floor, and sometimes
	another 4 over that beside it, and a third; coins on them. Their tops."""
	rnd = lv.rnd
	ledges = []
	x = CAVE_X0 + 10
	while x < CAVE_X1 - 14:
		w = rnd.randint(5, 8)
		if rnd.random() < 0.85 and not any(c in avoid for c in range(x - 3, x + w + 3)):
			f = min(floor[c] for c in range(x - 2, x + w + 2))
			t = f - 5
			lv.fill(x, t, x + w - 1, t + 1, DIRT)
			ledges.append((x, w, t))
			nx, nt = x + w + 1, t
			for tier in range(2):
				if rnd.random() < 0.6 and not any(c in avoid for c in range(nx - 3, nx + 9)) and nx + 8 < CAVE_X1 - 6:
					nt -= 4
					nw = rnd.randint(5, 7)
					lv.fill(nx, nt, nx + nw - 1, nt + 1, DIRT)
					ledges.append((nx, nw, nt))
					nx += nw + 1
				else:
					break
			x = nx + 5
		else:
			x += 4
	for x, w, t in ledges:
		for c in range(x + 1, x + w - 1, 2):
			lv.obj("coin", c, t - 1)
	# a prize on the highest
	if ledges:
		x, w, t = min(ledges, key=lambda l: l[2])
		lv.objects = [o for o in lv.objects if not (o[0] == "coin" and o[2] == (t - 1) * 16 and x * 16 <= o[1] < (x + w) * 16)]
		lv.obj("heart", x + w // 2, t - 1)
		for c in (x + 1, x + w - 2):
			lv.obj("coin", c, t - 1)
	return ledges

def side_caves(lv, floor):
	"""small caves under the cavern, a ladder down to each, power ups in them"""
	for x0, w, things in SIDE_CAVES:
		lv.fill(x0, SIDE_TOP, x0 + w - 1, SIDE_FLOOR - 1, CAVE)
		lv.fill(x0 + 2, SIDE_TOP - 1, x0 + w - 4, SIDE_TOP - 1, CAVE)	# a higher ceiling over part of it
		lx = side_ladder((x0, w, things))
		genmap.ladder(lv, lx, floor[lx] - 3, SIDE_FLOOR - 1, False)
		# the power ups along the floor, either side of the ladder
		cols = [c for c in range(x0 + 1, x0 + w - 1, 2) if not lx - 2 <= c <= lx + 2]
		for c, kind in zip(cols, things):
			lv.obj(kind, c, SIDE_FLOOR - 1)

def populate(lv, floor, ledges, used, cave_used):
	rnd = lv.rnd
	# the surface: coins, and before the wall cockatoos and wombats; past it
	# wombats only, and nothing near the end
	for x in range(8, W - 8, 6):
		if rnd.random() < 0.3 and x not in used and not WALL_X0 - 1 <= x <= WALL_X1 + 1:
			lv.obj("coin", x, lv.surface[x] - 1)
	x = 26
	while x < ENTRANCE_X - 10:
		kind = "cockatoo" if rnd.random() < 0.6 else "wombat"
		if kind == "cockatoo":
			lv.obj(kind, x, rnd.randint(5, 9), rnd.randint(10, 20))
		else:
			lv.obj(kind, x, lv.surface[x] - 2, rnd.randint(8, 14))
		x += rnd.randint(12, 20)
	x = EXIT_X + 14
	while x < CLEAR_X - 24:
		lv.obj("wombat", x, min(lv.surface[x:x + 10]) - 2, rnd.randint(6, 12))
		x += rnd.randint(12, 20)
	# the cavern: wombats along the floor (not by the ladders) and on the
	# wider ledges
	x = CAVE_X0 + 12
	while x < CAVE_X1 - 10:
		if not any(c in cave_used for c in range(x - 2, x + 8)):
			lv.obj("wombat", x, floor[x] - 2, 6)
		x += rnd.randint(9, 13)
	for lx, w, t in ledges:
		if w >= 7 and rnd.random() < 0.5:
			lv.obj("wombat", lx + 1, t - 2, w - 2)

def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--seed", type=int, default=2000)
	ap.add_argument("--example", default="example.tmx")
	ap.add_argument("-o", default="level1_2.tmx")
	args = ap.parse_args()

	here = os.path.dirname(os.path.abspath(__file__))
	from PIL import Image
	img = Image.open(os.path.join(here, "tiles1.png"))
	ex = genmap.Example(os.path.join(here, args.example), img)
	lv = genmap.Level(random.Random(args.seed))
	lv.ladders = []

	make_surface(lv)
	barrel_wall(lv)
	run_off(lv)
	floor = make_cavern(lv)
	genmap.ladder(lv, ENTRANCE_X, GROUND, floor[ENTRANCE_X] - 1, True)
	genmap.ladder(lv, EXIT_X, GROUND, floor[EXIT_X] - 1, True)
	side_caves(lv, floor)

	# nothing on the surface by the ladders, the wall (no island to jump
	# onto it from, either side) or the end; nothing in the cavern by the
	# ladders
	used = set()
	for lx in (ENTRANCE_X, EXIT_X):
		used.update(range(lx - 2, lx + 4))
	used.update(range(WALL_X0 - 22, WALL_X1 + 22))
	used.update(range(CLEAR_X - 12, W))
	cave_used = set()
	for lx, _, _ in lv.ladders:
		cave_used.update(range(lx - 3, lx + 5))
	ledges = cave_ledges(lv, floor, cave_used)
	genmap.decorate_surface(lv, ex, set(used))
	# no coins on islands that were taken away: decorate_surface puts the
	# objects in; the barrels' columns have none
	populate(lv, floor, ledges, used, cave_used)
	lv.objects.insert(0, ("john", 4 * 16, (GROUND - 3) * 16, 32, 48))	# his feet on the ground

	out, misses = genmap.tile_level(lv, ex)
	# the example's dirt with a crack down it goes on down in a long
	# line from where it starts: plain dirt in its place, inside the dirt
	for y in range(1, H - 1):
		for x in range(1, W - 1):
			if out[y][x] == CRACK and (x, y) not in lv.fixed and \
			   all(lv.ter[y + dy][x + dx] == DIRT for dy in (-1, 0, 1) for dx in (-1, 0, 1)):
				out[y][x] = PLAIN_DIRT

	# spikes on the cavern's floor only
	ter = [[DIRT] * W for _ in range(H)]
	for y in range(H):
		for x in range(CAVE_X0, CAVE_X1 + 1):
			if lv.ter[y][x] == CAVE and y < SIDE_TOP:
				ter[y][x] = CAVE
	genmap.SPIKES = 12
	genmap.BAND_TOP = 0
	genmap.place_spikes(ter, out, img, tileclass.mask_overrides(os.path.join(here, "tiles1.tsx")),
			    lv.objects, random.Random(args.seed + 1))

	path = os.path.join(here, args.o)
	genmap.write_tmx(path, out, lv.objects)
	# the map's properties: gravity as level1.tmx has it, and where the
	# stage is cleared (gen-assets.py)
	text = open(path).read()
	end = text.index(">", text.index("<map ")) + 1
	text = text[:end] + ('\n <properties>\n  <property name="gravity" type="int" value="3"/>\n'
			     '  <property name="clear_x" type="int" value="%d"/>\n </properties>' % CLEAR_X) + text[end:]
	open(path, "w").write(text)

	kinds = {}
	for o in lv.objects:
		kinds[o[0]] = kinds.get(o[0], 0) + 1
	print("%s: %dx%d, %d ladders, %d ledges, %s; %d cells tiled by their 4 neighbours"
	      % (args.o, W, H, len(lv.ladders), len(ledges),
		 ", ".join("%d %ss" % (n, k) for k, n in sorted(kinds.items())), misses))

if __name__ == "__main__":
	main()
