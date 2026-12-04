#
#	tileclass.py: what the tiles of tiles1.png are, for gen-assets.py
#	(collision) and genmap.py (making a level).
#
#	Tile numbers here are from 0 (a Tiled gid less one).
#

def gids(*ranges):
	"""Tiled gids (from 1), single or (first, last), as tile numbers"""
	out = set()
	for r in ranges:
		out |= set(range(r[0], r[1] + 1)) if isinstance(r, tuple) else {r}
	return {g - 1 for g in out}

# Trees and bushes: only decoration, open
DECOR = gids(1, 2, 14, 15, 86, 87, 98, 99, 107, 108, 118, 119, 150, 151, 160, 161,
	     (263, 269), (278, 281), (289, 318))

# Ladders, two tiles wide (the left one even): open, John climbs them
LADDERS = gids((207, 216), (219, 226), (274, 277), (286, 288))

# Open to walk through: the floor at the foot of a ladder is the tile below it
OPEN = DECOR | LADDERS

SKY, CAVE, DIRT = "S", "C", "D"

def pixel_kind(rgb):
	"""A pixel's colour: sky (blue), cave (dark) or dirt (the rest)"""
	r, g, b = rgb
	if b > r + 60 and b > g + 60:
		return SKY
	if r + g + b < 100:
		return CAVE
	return DIRT

def is_open(rgb):
	return pixel_kind(rgb) != DIRT

def terrain(img, t):
	"""What most of tile t is: SKY, CAVE or DIRT (trees: SKY; ladders:
	None, they stand on what is around them)"""
	if t in LADDERS:
		return None
	if t in DECOR:
		return SKY
	pal = img.getpalette()
	px = img.load()
	n = {SKY: 0, CAVE: 0, DIRT: 0}
	for y in range(16):
		for x in range(16):
			i = px[(t % 16) * 16 + x, (t // 16) * 16 + y]
			n[pixel_kind(pal[3 * i:3 * i + 3])] += 1
	return max(n, key=n.get)

def solid_mask(img, t):
	"""Collision: tile t as a 4x4 grid of 4x4 pixel blocks, bit (by * 4 + bx)
	set where at least half the block's pixels are solid (unless the tile
	set says otherwise: mask_overrides()). Sky and the cave
	background are open, and so are the trees and bushes, which are only
	decoration, and the ladders (the floor at the foot of a ladder is the
	tile below it). Tiles past the end of the image are open."""
	if t in OPEN or (t // 16) * 16 >= img.height:
		return 0
	pal = img.getpalette()
	px = img.load()
	mask = 0
	for by in range(4):
		for bx in range(4):
			n = 0
			for y in range(4):
				for x in range(4):
					i = px[(t % 16) * 16 + bx * 4 + x, (t // 16) * 16 + by * 4 + y]
					n += not is_open(pal[3 * i:3 * i + 3])
			if n >= 8:
				mask |= 1 << (by * 4 + bx)
	return mask

def mask_overrides(tsx):
	"""Tiles whose solid blocks are set by hand (in tools/maped): each one's
	int property "solid_mask" in the tile set (the .tsx), which is used in
	place of solid_mask()'s. tile -> mask"""
	import xml.etree.ElementTree as ET
	out = {}
	for t in ET.parse(tsx).getroot().findall("tile"):
		for p in t.iter("property"):
			if p.get("name") == "solid_mask":
				out[int(t.get("id"))] = int(p.get("value", p.text or "0"), 0) & 0xffff
	return out
