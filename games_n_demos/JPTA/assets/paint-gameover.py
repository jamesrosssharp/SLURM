#!/usr/bin/env python3
#
#	paint-gameover.py: paint gameover.png, the picture for the game over
#	screen (gen-assets.py writes "GAME OVER" and the score over it, and
#	fits it to the background layers).
#
#	Night over the escarpment, and a radioactive wombat (twice its size in
#	the game, sprites/kakadu_sheet), glowing, having got away. The bottom
#	is black, for the score.
#
#	Any 320x240 picture can take its place, black where the score goes.
#

import math
import os
import random
import sys

from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "tools", "spriter"))
import sheet as spritesheet

W, H = 320, 240
GROUND = 176			# the escarpment's foot, and below it black
rnd = random.Random(2000)

def lerp(a, b, t):
	return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

img = Image.new("RGB", (W, H))
d = ImageDraw.Draw(img)

# The sky: dark red at the horizon up to black
for y in range(GROUND):
	d.line([(0, y), (W, y)], fill=lerp((0, 0, 0), (70, 20, 40), (y / GROUND) ** 2))
for i in range(70):
	x, y = rnd.randrange(W), rnd.randrange(GROUND - 30)
	v = rnd.randint(90, 220)
	d.point((x, y), fill=(v, v, v + 20 if v < 236 else 255))

# The escarpment against it, black, flat topped
top = []
x, y = 0, 132
while x < W:
	top.append((x, y))
	x += rnd.randint(8, 16)
	y = min(max(y + rnd.randint(-4, 4), 124), 140)
top.append((W, y))
d.polygon(top + [(W, H), (0, H)], fill=(12, 6, 8))
for (x0, y0), (x1, y1) in zip(top, top[1:]):
	d.line([(x0, y0), (x1, y1)], fill=(60, 30, 30))

# The wombat, twice as big, glowing green
ksh = spritesheet.Sheet.load(os.path.join(HERE, "sprites", "kakadu_sheet.xml"))
ps = sorted((p for p in ksh.frames if os.path.basename(p.src.path) == "wombat.xml" and p.anim == 0),
	    key=lambda p: p.frame)
p = ps[0]				# flying
idx = ksh.indexed(p)
pic = Image.new("RGBA", (p.w, p.h))
for yy in range(p.h):
	for xx in range(p.w):
		i = idx[yy * p.w + xx]
		if i:
			pic.putpixel((xx, yy), tuple(ksh.palette[i]) + (255,))
pic = pic.resize((p.w * 2, p.h * 2), Image.NEAREST)
wx, wy = (W - pic.width) // 2, 74
halo = Image.new("L", (W, H))
halo.paste(pic.split()[3], (wx, wy))
halo = halo.filter(ImageFilter.GaussianBlur(7)).point(lambda v: min(255, v * 2))
img = Image.composite(Image.new("RGB", (W, H), (136, 255, 85)), img, halo)
img.paste(pic, (wx, wy), pic)

# Black under the escarpment's foot, for the score
d = ImageDraw.Draw(img)
d.rectangle([0, GROUND + 8, W, H], fill=(0, 0, 0))

img.save(os.path.join(HERE, "gameover.png"))
print("gameover.png: %dx%d" % img.size)
