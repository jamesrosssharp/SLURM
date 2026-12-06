#!/usr/bin/env python3
#
#	genmap.py: make level1.tmx, a level 1024x256 tiles, for JPTA.
#
#	    python3 genmap.py [--seed N] [--example example.tmx] [-o level1.tmx]
#	    python3 genmap.py --add-spikes level1.tmx [--seed N]
#
#	The second puts spikes in an existing level's caves, as the first does
#	(those it has are taken away first), keeping the rest of it.
#
#	The level is laid out first as terrain, a cell at a time: sky, cave or
#	dirt (tileclass.py), with ladders, trees and floating islands on top.
#	Then each cell is given a tile the way the example level (the old
#	128x32 level1.tmx, kept as example.tmx) does it: a tile the example
#	has in a cell whose 3x3 neighbourhood of terrain is the same, and that
#	the example puts next to the tiles already chosen to its left and
#	above. So the edges of the caves, the grass and the rocks join up as
#	the example's do, and the same seed makes the same level.
#
#	The layout:
#
#	  the surface   hills of grass over the dirt, with trees on the flat
#	                stretches and floating islands in the sky over them
#	  the caves     BANDS bands of them under it, ROOM_W columns a room:
#	                rooms joined to the rooms beside them by tunnels, and
#	                to those above and below by ladders, so that every room
#	                can be got to from the start; ledges in the tall rooms
#	                and ladders down from the surface
#
#	The enemies and power ups, and where John starts, are objects in an
#	object layer, 'actors' (gen-assets.py): their type is what they are
#	(john, coin, heart, star, spike, or an enemy: the name of one of
#	enemies/*.xml, which the game runs, here wombat or cockatoo). An enemy's
#	feet are at the bottom of its object; a spike's object is the two cells
#	over the floor it stands on.
#
#	Open the result in Tiled to change it.
#

import argparse
import os
import random
import sys
from xml.sax.saxutils import quoteattr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmx2bg
import tileclass
from tileclass import SKY, CAVE, DIRT

W, H = 1024, 256

SURFACE_TOP, SURFACE_BOTTOM = 14, 22	# the surface's first row of dirt, up to down
BAND_TOP = 28				# the first band of caves
BAND_H = 16				# rows a band
BANDS = 14
ROOM_W = 32				# columns a room's cell
FLOOR_IN_BAND = 14			# a room's floor (its dirt row): this far into its band

# Gids of the pieces of a ladder (left, right), from the example
LADDER_TOP_SURFACE = [(213, 214), (225, 226)]	# coming up through the grass
LADDER_MIDDLE = [(207, 208), (219, 220)]	# alternately
LADDER_BOTTOM = [(211, 212), (223, 224)]	# the last over the floor

#
#	Learning the example's tiling
#

class Example:
	def __init__(self, path, img):
		w, h, firstgid, tsx, layers = tmx2bg.load_map(path)
		g = layers[0][1]
		self.w, self.h = w, h
		tile = [[g[y * w + x] - firstgid for x in range(w)] for y in range(h)]
		kinds = {}
		def kind(t):
			if t not in kinds:
				kinds[t] = tileclass.terrain(img, t)
			return kinds[t]
		ter = [[kind(t) for t in row] for row in tile]
		# a ladder stands on what is beside it
		for y in range(h):
			for x in range(w):
				if ter[y][x] is None:
					side = [ter[y][(x + d) % w] for d in (-2, -1, 1, 2)]
					side = [k for k in side if k] or [DIRT]
					ter[y][x] = max(set(side), key=side.count)
		self.tile, self.ter = tile, ter

		def at(x, y):
			return ter[min(max(y, 0), h - 1)][x % w]
		self.by9, self.by5, self.by1 = {}, {}, {}
		self.right, self.below = set(), set()
		for y in range(h):
			for x in range(w):
				t = tile[y][x]
				if t in tileclass.LADDERS or t in tileclass.DECOR:
					continue
				self.by9.setdefault(sig9(at, x, y), []).append(t)
				self.by5.setdefault(sig5(at, x, y), []).append(t)
				if sig9(at, x, y) == ter[y][x] * 9:
					self.by1.setdefault(ter[y][x], []).append(t)
		for y in range(h):
			for x in range(w):
				self.right.add((tile[y][x], tile[y][(x + 1) % w]))
				if y + 1 < h:
					self.below.add((tile[y][x], tile[y + 1][x]))

def sig9(at, x, y):
	return "".join(at(x + dx, y + dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1))

def sig5(at, x, y):
	return at(x, y - 1) + at(x - 1, y) + at(x, y) + at(x + 1, y) + at(x, y + 1)

#
#	The layout
#

class Level:
	def __init__(self, rnd):
		self.rnd = rnd
		self.ter = [[DIRT] * W for _ in range(H)]
		self.fixed = {}		# (x, y) -> tile: ladders, trees, islands
		self.objects = []	# (type, x, y, width, height) in pixels
		self.surface = [0] * W	# each column's first row of dirt

	def fill(self, x0, y0, x1, y1, k):
		"""columns x0 - x1, rows y0 - y1 (inclusive)"""
		for y in range(max(y0, 0), min(y1, H - 1) + 1):
			for x in range(max(x0, 0), min(x1, W - 1) + 1):
				self.ter[y][x] = k

	def obj(self, kind, col, row, width_cols=1):
		self.objects.append((kind, col * 16, row * 16, width_cols * 16, 16))

def make_surface(lv):
	rnd = lv.rnd
	x, s = 0, 18
	while x < W:
		run = rnd.randint(8, 22)
		for i in range(x, min(x + run, W)):
			lv.surface[i] = s
		x += run
		s = min(max(s + rnd.choice((-2, -1, -1, 1, 1, 2)), SURFACE_TOP), SURFACE_BOTTOM)
	for x in range(W):
		lv.fill(x, 0, x, lv.surface[x] - 1, SKY)

def flat_runs(lv, min_len):
	"""(first column, length, row) of each stretch of flat surface"""
	runs, x = [], 0
	while x < W:
		e = x
		while e + 1 < W and lv.surface[e + 1] == lv.surface[x]:
			e += 1
		if e - x + 1 >= min_len:
			runs.append((x, e - x + 1, lv.surface[x]))
		x = e + 1
	return runs

def stamp(lv, ex, ex_x, ex_y, w, h, x, y):
	for dy in range(h):
		for dx in range(w):
			lv.fixed[(x + dx, y + dy)] = ex.tile[ex_y + dy][ex_x + dx]

# Where they are in the example: (column, row, width, height)
TREE = (13, 1, 8, 6)		# over the grass; its trunk goes into the grass row under it
TREE_TRUNK = (16, 7, 2, 1)
ISLAND = (4, 4, 5, 3)		# a grassy top over sky, then two rows of dirt

def decorate_surface(lv, ex, used):
	rnd = lv.rnd
	for x0, n, s in flat_runs(lv, 10):
		x = x0 + 1
		while x + 9 <= x0 + n:
			if rnd.random() < 0.45 and not any(c in used for c in range(x - 1, x + 9)):
				stamp(lv, ex, TREE[0], TREE[1], TREE[2], TREE[3], x, s - TREE[3])
				stamp(lv, ex, TREE_TRUNK[0], TREE_TRUNK[1], 2, 1, x + 3, s)
				used.update(range(x, x + 8))
				x += 12
			else:
				x += 4
	# islands: their dirt 3 - 4 rows over the ground under them, coins on
	# them, and sometimes another higher still beside them
	x = 6
	while x < W - 8:
		g = min(lv.surface[x:x + 5])
		if rnd.random() < 0.3 and not any(c in used for c in range(x - 1, x + 6)) and g - 6 > 2:
			top = g - rnd.randint(5, 6)		# the island's grass row
			stamp(lv, ex, ISLAND[0], ISLAND[1], ISLAND[2], ISLAND[3], x, top)
			lv.fill(x, top + 1, x + 4, top + 2, DIRT)
			for c in range(x + 1, x + 4):
				lv.obj("coin", c, top - 1)
			used.update(range(x - 1, x + 6))
			if rnd.random() < 0.4 and x + 12 < W and top - 5 > 2 and not any(c in used for c in range(x + 6, x + 12)):
				top2 = top - 4
				stamp(lv, ex, ISLAND[0], ISLAND[1], ISLAND[2], ISLAND[3], x + 6, top2)
				lv.fill(x + 6, top2 + 1, x + 10, top2 + 2, DIRT)
				lv.obj("star" if rnd.random() < 0.3 else "heart" if rnd.random() < 0.3 else "coin", x + 8, top2 - 1)
				used.update(range(x + 5, x + 12))
			x += 14
		else:
			x += 5

class Room:
	def __init__(self, band, cell, x0, x1, top, floor):
		self.band, self.cell = band, cell
		self.x0, self.x1 = x0, x1	# open columns
		self.top, self.floor = top, floor	# first open row; the floor's dirt row
		self.ledge = None

def make_rooms(lv):
	rnd = lv.rnd
	rooms = {}
	for b in range(BANDS):
		floor = BAND_TOP + b * BAND_H + FLOOR_IN_BAND
		for c in range(W // ROOM_W):
			w = rnd.randint(10, 24)
			x0 = c * ROOM_W + rnd.randint(3, ROOM_W - 3 - w)
			h = rnd.choice((4, 5, 6, 6, 7, 8, 8, 9, 10))
			r = Room(b, c, x0, x0 + w - 1, floor - h, floor)
			lv.fill(r.x0, r.top, r.x1, floor - 1, CAVE)
			# the ceiling higher over part of it
			if rnd.random() < 0.6 and w >= 10:
				bw = rnd.randint(3, w // 2)
				bx = rnd.randint(r.x0 + 1, r.x1 - bw)
				lv.fill(bx, r.top - rnd.randint(1, 3), bx + bw - 1, r.top - 1, CAVE)
			# a bump in the floor, to jump over
			r.bump = None
			if rnd.random() < 0.4 and w >= 14:
				bw = rnd.randint(3, 5)
				bx = rnd.randint(r.x0 + 4, r.x1 - bw - 3)
				r.bump = (bx, bx + bw - 1)
				lv.fill(bx, floor - 1, bx + bw - 1, floor - 1, DIRT)
			# a ledge in a tall, wide room
			if h >= 8 and w >= 14 and rnd.random() < 0.7:
				lw = rnd.randint(5, 7)
				lx = rnd.randint(r.x0 + 3, r.x1 - lw - 2)
				r.ledge = (lx, lx + lw - 1, floor - 5)	# its top dirt row
				lv.fill(lx, floor - 5, lx + lw - 1, floor - 4, DIRT)
			rooms[(b, c)] = r
	return rooms

class Joins:
	"""which rooms can be got to from which: union-find"""
	def __init__(self):
		self.up = {}
	def find(self, k):
		while self.up.get(k, k) != k:
			k = self.up[k]
		return k
	def join(self, a, b):
		self.up[self.find(a)] = self.find(b)

def tunnel(lv, a, b):
	"""a to b, beside it on the right: a tunnel 4 rows high along the floor"""
	lv.fill(a.x1 + 1, a.floor - 4, b.x0 - 1, a.floor - 1, CAVE)

def ladder(lv, x, top, bottom, from_surface):
	"""a ladder in columns x, x + 1, rows top to bottom (over a floor)"""
	pieces = []
	n = bottom - top + 1
	head = LADDER_TOP_SURFACE if from_surface else []
	for i in range(n):
		if i < len(head):
			p = head[i]
		elif i >= n - 2:
			p = LADDER_BOTTOM[i - (n - 2)]
		else:
			p = LADDER_MIDDLE[(i - len(head)) % 2]
		pieces.append(p)
	for i, (l, r) in enumerate(pieces):
		lv.fixed[(x, top + i)] = l - 1
		lv.fixed[(x + 1, top + i)] = r - 1
	lv.ladders.append((x, top, bottom))

def ladder_spot(lv, lo, hi, avoid):
	"""a column for a ladder between lo and hi (inclusive), clear of 'avoid'"""
	cands = [x for x in range(lo, hi) if not any(c in avoid for c in range(x - 2, x + 4))]
	return lv.rnd.choice(cands) if cands else None

def connect(lv, rooms, used):
	rnd = lv.rnd
	joins = Joins()
	lv.ladders = []
	ncell = W // ROOM_W
	busy = {}		# (band) -> columns with a ladder top or bottom, or a ledge

	def mark(b, x):
		busy.setdefault(b, set()).update(range(x - 1, x + 3))

	for r in rooms.values():
		for span in (r.ledge, r.bump):
			if span:
				busy.setdefault(r.band, set()).update(range(span[0] - 2, span[1] + 3))

	def add_tunnel(b, c):
		tunnel(lv, rooms[(b, c)], rooms[(b, c + 1)])
		joins.join((b, c), (b, c + 1))

	def add_ladder(b, c):
		up, down = rooms[(b, c)], rooms[(b + 1, c)]
		lo, hi = max(up.x0, down.x0) + 1, min(up.x1, down.x1) - 2
		x = ladder_spot(lv, lo, hi, busy.get(b, set()) | busy.get(b + 1, set()))
		if x is None:
			return False
		ladder(lv, x, up.floor - 3, down.floor - 1, False)
		mark(b, x)
		mark(b + 1, x)
		joins.join((b, c), (b + 1, c))
		return True

	for b in range(BANDS):
		for c in range(ncell - 1):
			if rnd.random() < 0.7:
				add_tunnel(b, c)
	for b in range(BANDS - 1):
		for c in range(ncell):
			if rnd.random() < 0.35:
				add_ladder(b, c)
	# then whatever can't be got to yet: joined to its neighbours
	changed = True
	while changed:
		changed = False
		keys = sorted(rooms)
		for (b, c) in keys:
			if joins.find((b, c)) == joins.find((0, 0)):
				continue
			for nb in ((b, c - 1), (b, c + 1), (b - 1, c), (b + 1, c)):
				if nb not in rooms or joins.find(nb) == joins.find((b, c)):
					continue
				if nb[0] == b:
					add_tunnel(b, min(c, nb[1]))
					changed = True
					break
				if add_ladder(min(b, nb[0]), c):
					changed = True
					break
	unreached = [k for k in rooms if joins.find(k) != joins.find((0, 0))]
	if unreached:
		sys.exit("genmap: rooms that can't be got to: %s" % unreached[:10])

	# from the surface down to the first band, every few rooms
	for c in range(ncell):
		if c % 3 and c != 0:
			continue
		r = rooms[(0, c)]
		cands = [x for x in range(r.x0 + 1, r.x1 - 1)
			 if lv.surface[x] == lv.surface[x + 1] and not any(u in used for u in range(x - 1, x + 3))
			 and not any(u in busy.get(0, set()) for u in range(x - 1, x + 3))]
		if not cands:
			continue
		x = rnd.choice(cands)
		s = lv.surface[x]
		ladder(lv, x, s, r.floor - 1, True)
		mark(0, x)
		used.update(range(x - 1, x + 3))
		if c == 0:
			lv.start_ladder = x

def populate(lv, rooms):
	rnd = lv.rnd
	for r in rooms.values():
		w = r.x1 - r.x0 + 1
		row = r.floor - 1
		# coins along the floor
		n = rnd.randint(2, 4)
		start = rnd.randint(r.x0 + 1, max(r.x0 + 1, r.x1 - n * 2))
		for i in range(n):
			lv.obj("coin", start + i * 2, row - (1 if r.bump and r.bump[0] <= start + i * 2 <= r.bump[1] else 0))
		if r.ledge:
			for c in range(r.ledge[0] + 1, r.ledge[1], 2):
				lv.obj("coin", c, r.ledge[2] - 1)
		roll = rnd.random()
		if roll < 0.08:
			lv.obj("heart", rnd.randint(r.x0 + 1, r.x1 - 1), row)
		elif roll < 0.12:
			lv.obj("star", rnd.randint(r.x0 + 1, r.x1 - 1), row)
		if w >= 12 and rnd.random() < 0.55:
			rnd.randint(r.x0 + 4, r.x1 - 4)	# was a wombat on the floor: drawn still, so a seed gives the same map
		if r.floor - r.top >= 6 and w >= 12 and rnd.random() < 0.3:
			lv.obj("wombat", r.x0 + 1, r.top + 1, w - 2)
		elif r.floor - r.top >= 5 and w >= 12 and rnd.random() < 0.15:
			lv.obj("cockatoo", r.x0 + 1, r.top + 1, w - 2)
	# the surface: coins, and things flying over it
	for x in range(8, W - 8, 8):
		roll = rnd.random()
		s = lv.surface[x]
		if roll < 0.3:
			lv.obj("coin", x, s - 1)
	for x in range(20, W - 40, 40):
		if rnd.random() < 0.5:
			lv.obj("cockatoo" if rnd.random() < 0.5 else "wombat", x, rnd.randint(4, 8), rnd.randint(10, 24))

#
#	Spikes: on the caves' floors, where there's room to jump over them
#

SPIKES = 120
SPIKE_HEADROOM = 5	# rows of cave over a spike
SPIKE_GAP = (12, 8)	# columns, rows: at least this far from another spike
CHUNK, CHUNK_MAX = 16, 10	# gen-assets.py: the most objects in a 16 tiles square

def place_spikes(ter, tile, img, overrides, objects, rnd):
	"""Spikes for a level of terrain ter[y][x] and tiles tile[y][x], and its
	objects: added to objects (overrides: tileclass.mask_overrides()). A
	spike stands in two cells, on floor that
	is level right across them (in the collision blocks, 4 pixels square),
	from half way down them to the bottom of the cells under them (the
	game drops it from half way down), with 16 pixels clear over it."""
	masks = {}
	def mask(x, y):
		t = tile[y][x]
		if t not in masks:
			masks[t] = overrides.get(t, tileclass.solid_mask(img, t))
		return masks[t]
	def ladder(x, y):
		return 0 <= y < H and 0 <= x < W and tile[y][x] in tileclass.LADDERS
	def block(x, y, r, bx):
		"""block row r (from the top of cell y, 4 a cell), column bx of cell x"""
		return mask(x, y + r // 4) >> ((r % 4) * 4 + bx) & 1
	def level_floor(x, y):
		tops = {next((r for r in range(8) if block(x + d, y, r, bx)), None) for d in (0, 1) for bx in range(4)}
		if len(tops) != 1:
			return False
		f = tops.pop()
		return f is not None and 2 <= f <= 7 and \
		       not any(block(x + d, y, r, bx) for d in (0, 1) for bx in range(4) for r in range(f - 4, f))
	def cave(x, y):
		return 0 <= y < H and 0 <= x < W and ter[y][x] == CAVE and not ladder(x, y)
	near = set()		# cells with an object, and around them
	chunk = {}
	for kind, x, y, w, h in objects:
		c0, r0 = int(x) // 16, int(y) // 16
		c1, r1 = (int(x + w) - 1) // 16, (int(y + max(h, 1)) - 1) // 16
		for r in range(r0 - 2, r1 + 1):
			for c in range(c0 - 2, c1 + 3):
				near.add((c, r))
		if kind in ("coin", "heart", "star", "spike"):
			cc, rr = c0, r0
		else:
			cc, rr = int(x + w / 2) // 16, (int(y + max(h, 1)) - 1) // 16
		chunk[(cc // CHUNK, rr // CHUNK)] = chunk.get((cc // CHUNK, rr // CHUNK), 0) + 1
	spots = []
	for y in range(BAND_TOP, H - 1):
		for x in range(1, W - 2):
			if all(cave(x + d, y - k) for d in (0, 1) for k in range(SPIKE_HEADROOM + 1)) and \
			   all(ter[y + 1][x + d] == DIRT for d in (0, 1)) and level_floor(x, y) and \
			   not any(ladder(x + d, y - k) for d in range(-2, 4) for k in range(-1, 8)) and \
			   not any((x + d, y) in near for d in (0, 1)):
				spots.append((x, y))
	rnd.shuffle(spots)
	placed = []
	for x, y in spots:
		if len(placed) == SPIKES:
			break
		if any(abs(x - px) < SPIKE_GAP[0] and abs(y - py) < SPIKE_GAP[1] for px, py in placed):
			continue
		key = (x // CHUNK, y // CHUNK)
		if chunk.get(key, 0) >= CHUNK_MAX:
			continue
		chunk[key] = chunk.get(key, 0) + 1
		placed.append((x, y))
		objects.append(("spike", x * 16, y * 16, 32, 16))
	return len(placed)

def add_spikes(path, seed):
	"""Spikes in an existing level: its terrain from its tiles"""
	from PIL import Image
	import re
	here = os.path.dirname(os.path.abspath(path))
	w, h, firstgid, tsx, layers = tmx2bg.load_map(path)
	if (w, h) != (W, H):
		sys.exit("genmap: %s is %dx%d, not %dx%d" % (path, w, h, W, H))
	img = Image.open(os.path.join(here, "tiles1.png"))
	g = layers[0][1]
	kinds = {}
	def kind(t):
		if t not in kinds:
			kinds[t] = tileclass.terrain(img, t) or CAVE
		return kinds[t]
	tile = [[g[y * w + x] - firstgid for x in range(w)] for y in range(h)]
	ter = [[kind(t) for t in row] for row in tile]
	objects = [o for o in tmx2bg.load_objects(path) if o[0] != "spike"]
	n = place_spikes(ter, tile, img, tileclass.mask_overrides(tsx), objects, random.Random(seed + 1))
	# the objects as they were, less any spikes, then the new spikes
	text = open(path).read()
	text = re.sub(r' *<object [^>]*type="spike"[^>]*/>\n', "", text)
	nextid = int(re.search(r'nextobjectid="(\d+)"', text).group(1))
	spikes = [o for o in objects if o[0] == "spike"]
	body = "".join('  <object id="%d" type="spike" x="%d" y="%d" width="%d" height="%d"/>\n'
		       % (nextid + i, x, y, ow, oh) for i, (k, x, y, ow, oh) in enumerate(spikes))
	end = text.index(" </objectgroup>")
	text = text[:end] + body + text[end:]
	text = re.sub(r'nextobjectid="\d+"', 'nextobjectid="%d"' % (nextid + len(spikes)), text, count=1)
	open(path, "w").write(text)
	print("%s: %d spikes" % (path, n))

#
#	Tiling
#

def tile_level(lv, ex):
	rnd = lv.rnd
	ter = lv.ter
	def at(x, y):
		return ter[min(max(y, 0), H - 1)][min(max(x, 0), W - 1)]
	out = [[0] * W for _ in range(H)]
	misses = 0
	for y in range(H):
		for x in range(W):
			if (x, y) in lv.fixed:
				out[y][x] = lv.fixed[(x, y)]
				continue
			cands = ex.by9.get(sig9(at, x, y))
			if not cands:
				misses += 1
				cands = ex.by5.get(sig5(at, x, y)) or ex.by1[ter[y][x]]
			left = out[y][x - 1] if x else None
			up = out[y - 1][x] if y else None
			right = lv.fixed.get((x + 1, y))
			down = lv.fixed.get((x, y + 1))
			def score(t):
				return ((left is None or (left, t) in ex.right) * 2 +
					(up is None or (up, t) in ex.below) * 2 +
					(right is None or (t, right) in ex.right) +
					(down is None or (t, down) in ex.below))
			best = max(score(t) for t in set(cands))
			out[y][x] = rnd.choice([t for t in cands if score(t) == best])
	return out, misses

def write_tmx(path, out, objects):
	with open(path, "w") as f:
		f.write('<?xml version="1.0" encoding="UTF-8"?>\n')
		f.write('<map version="1.10" tiledversion="1.11.0" orientation="orthogonal" renderorder="right-down" '
			'width="%d" height="%d" tilewidth="16" tileheight="16" infinite="0" nextlayerid="3" nextobjectid="%d">\n'
			% (W, H, len(objects) + 1))
		f.write(' <tileset firstgid="1" source="tiles1.tsx"/>\n')
		f.write(' <layer id="1" name="Tile Layer 1" width="%d" height="%d">\n  <data encoding="csv">\n' % (W, H))
		rows = [",".join(str(t + 1) for t in row) for row in out]
		f.write(",\n".join(rows))
		f.write("\n</data>\n </layer>\n")
		f.write(' <objectgroup id="2" name="actors">\n')
		for i, (kind, x, y, w, h) in enumerate(objects):
			f.write('  <object id="%d" type=%s x="%d" y="%d" width="%d" height="%d"/>\n' % (i + 1, quoteattr(kind), x, y, w, h))
		f.write(" </objectgroup>\n</map>\n")

def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--seed", type=int, default=1999)
	ap.add_argument("--example", default="example.tmx")
	ap.add_argument("-o", default="level1.tmx")
	ap.add_argument("--add-spikes", metavar="TMX", help="put spikes in an existing level's caves")
	args = ap.parse_args()
	if args.add_spikes:
		add_spikes(args.add_spikes, args.seed)
		return

	here = os.path.dirname(os.path.abspath(__file__))
	from PIL import Image
	img = Image.open(os.path.join(here, "tiles1.png"))
	ex = Example(os.path.join(here, args.example), img)
	lv = Level(random.Random(args.seed))
	used = set()		# surface columns with something on them

	make_surface(lv)
	rooms = make_rooms(lv)
	connect(lv, rooms, used)
	decorate_surface(lv, ex, used)
	populate(lv, rooms)
	# John starts on the surface, by the first ladder down
	x = lv.start_ladder + 4 if hasattr(lv, "start_ladder") else 4
	lv.objects.insert(0, ("john", x * 16, (lv.surface[x] - 3) * 16, 32, 48))	# his feet on the ground

	out, misses = tile_level(lv, ex)
	place_spikes(lv.ter, out, img, tileclass.mask_overrides(os.path.join(here, "tiles1.tsx")),
		     lv.objects, random.Random(args.seed + 1))
	write_tmx(os.path.join(here, args.o), out, lv.objects)
	kinds = {}
	for o in lv.objects:
		kinds[o[0]] = kinds.get(o[0], 0) + 1
	print("%s: %dx%d, %d rooms, %d ladders, %s; %d cells tiled by their 4 neighbours"
	      % (args.o, W, H, len(rooms), len(lv.ladders), ", ".join("%d %ss" % (n, k) for k, n in sorted(kinds.items())), misses))

if __name__ == "__main__":
	main()
