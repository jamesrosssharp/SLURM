#!/usr/bin/env python3
#
#	paint-tally.py: paint tally.png, the picture for the tally screen after
#	a stage (gen-assets.py writes "STAGE 1 COMPLETE:", "TALLY", the lines'
#	words over it, and fits it to the background layers; the program
#	writes the numbers).
#
#	Dusk over the escarpment, its stars coming out, and under it black,
#	for the tally's lines: they start at row 6 of tiles (y 96).
#
#	Any 320x240 picture can take its place, black where the numbers go.
#

import os
import random

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))

W, H = 320, 240
HORIZON = 76			# the escarpment's top, about
BLACK_FROM = 88			# and black from here down
rnd = random.Random(1999)

def lerp(a, b, t):
	return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

img = Image.new("RGB", (W, H))
d = ImageDraw.Draw(img)

# The sky: dusky orange at the horizon, up through purple to night
for y in range(HORIZON + 8):
	t = y / (HORIZON + 8)
	c = lerp((10, 6, 30), (70, 30, 80), t) if t < 0.6 else lerp((70, 30, 80), (200, 90, 50), (t - 0.6) / 0.4)
	d.line([(0, y), (W, y)], fill=c)
for i in range(50):
	x, y = rnd.randrange(W), rnd.randrange(HORIZON - 30)
	v = rnd.randint(90, 220)
	d.point((x, y), fill=(v, v, min(255, v + 20)))

# The escarpment against it, flat topped, its edge catching the light
top = []
x, y = 0, HORIZON
while x < W:
	top.append((x, y))
	x += rnd.randint(8, 16)
	y = min(max(y + rnd.randint(-3, 3), HORIZON - 6), HORIZON + 4)
top.append((W, y))
d.polygon(top + [(W, H), (0, H)], fill=(40, 14, 10))
for (x0, y0), (x1, y1) in zip(top, top[1:]):
	d.line([(x0, y0), (x1, y1)], fill=(150, 60, 30))

# Black under it, for the tally
d.rectangle([0, BLACK_FROM, W, H], fill=(0, 0, 0))

img.save(os.path.join(HERE, "tally.png"))
print("tally.png: %dx%d" % img.size)
