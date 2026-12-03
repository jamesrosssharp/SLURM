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
DECOR = gids(1, 2, 17, 18, 109, 110, 125, 126, 134, 135, 150, 151, 205, 206, 221, 222,
	     (385, 392), (401, 406), (417, 448))

# Ladders, two tiles wide (the left one even): open, John climbs them
LADDERS = gids((291, 298), 303, 304, (307, 314), 319, 320, (397, 400), (413, 416))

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
