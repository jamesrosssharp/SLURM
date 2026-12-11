#!/usr/bin/env python3
#
#	paint-tally2.py: paint tally2.png, the picture for Middle Australia's
#	(level 2's) tally screen (gen-assets.py writes "STAGE 2 COMPLETE:",
#	"TALLY", the lines' words over it, and fits it to the background
#	layers; the program writes the numbers).
#
#	Dusk over the suburbs, as tally.png is over the escarpment: the
#	roofs against the sky, a power pole and its lines, a Hills Hoist and
#	a gum tree, the first lights on, and under them black, for the tally's
#	lines: they start at row 6 of tiles (y 96).
#
#	Any 320x240 picture can take its place, black where the numbers go.
#

import os
import random

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))

W, H = 320, 240
HORIZON = 76			# the roofs' eaves, about
BLACK_FROM = 88			# and black from here down
SHADE = (24, 10, 16)		# the suburb against the sky
rnd = random.Random(2002)

def lerp(a, b, t):
	return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

img = Image.new("RGB", (W, H))
d = ImageDraw.Draw(img)

# The sky, as tally.png's: night, through purple, to orange at the horizon
for y in range(BLACK_FROM):
	t = y / (HORIZON + 8)
	c = lerp((10, 6, 30), (70, 30, 80), t) if t < 0.6 else lerp((70, 30, 80), (200, 90, 50), min(1, (t - 0.6) / 0.4))
	d.line([(0, y), (W, y)], fill=c)
for i in range(40):
	x, y = rnd.randrange(W), rnd.randrange(HORIZON - 36)
	v = rnd.randint(90, 220)
	d.point((x, y), fill=(v, v, min(255, v + 20)))

# The gum tree, behind the houses: a trunk and clumps of leaves
d.line([(292, BLACK_FROM), (296, 58), (288, 44)], fill=SHADE, width=3)
d.line([(296, 58), (306, 48)], fill=SHADE, width=2)
for cx, cy, r in ((282, 40, 9), (294, 34, 10), (308, 40, 9), (302, 50, 7), (286, 50, 6)):
	d.ellipse([cx - r, cy - r * 3 // 4, cx + r, cy + r * 3 // 4], fill=SHADE)

# The houses, low under "TALLY": hipped roofs, eaves, a chimney or two,
# windows lit; a gap in the middle for the Hills Hoist
for x, w in ((-12, 62), (64, 60), (190, 62), (266, 64)):
	ridge = HORIZON - rnd.randint(8, 10)
	d.polygon([(x, HORIZON), (x + 14, ridge), (x + w - 14, ridge), (x + w, HORIZON)], fill=SHADE)
	d.rectangle([x + 4, HORIZON, x + w - 4, BLACK_FROM], fill=SHADE)
	if rnd.random() < 0.5:
		cx = x + rnd.randint(18, w - 24)
		d.rectangle([cx, ridge - 6, cx + 4, ridge + 2], fill=SHADE)
	for wx in (x + 10, x + w - 22):
		if rnd.random() < 0.7 and 0 <= wx < W - 12:
			d.rectangle([wx, HORIZON + 3, wx + 11, HORIZON + 9], fill=(255, 200, 110))
# a fence along the back between them
d.rectangle([0, BLACK_FROM - 6, W, BLACK_FROM], fill=SHADE)

# The Hills Hoist, out the back between two houses
hx = 158
d.line([(hx, BLACK_FROM), (hx, HORIZON - 4)], fill=SHADE, width=2)
d.line([(hx - 20, HORIZON), (hx, HORIZON - 5), (hx + 20, HORIZON)], fill=SHADE)
d.line([(hx - 14, HORIZON + 2), (hx + 14, HORIZON + 2)], fill=SHADE)
d.line([(hx - 8, HORIZON - 1), (hx + 8, HORIZON - 1)], fill=SHADE)

# The power pole, its cross arm, and the lines sagging off both ways
px = 40
d.line([(px, BLACK_FROM), (px, 30)], fill=SHADE, width=3)
d.line([(px - 10, 34), (px + 10, 34)], fill=SHADE, width=2)
for dy, end in ((0, 0), (6, 4)):
	for ax in (px - 10, px + 10):
		far = 0 if ax < px else W
		pts = []
		for i in range(33):
			t = i / 32
			xx = ax + (far - ax) * t
			pts.append((xx, 34 + dy + (12 if far else 36) * t + 10 * 4 * t * (1 - t) + end * t))
		d.line(pts, fill=SHADE)

# Black under it, for the tally
d.rectangle([0, BLACK_FROM, W, H], fill=(0, 0, 0))

img.save(os.path.join(HERE, "tally2.png"))
print("tally2.png: %dx%d" % img.size)
