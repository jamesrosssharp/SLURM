#!/usr/bin/env python3
#
#	paint-ranger.py: paint ranger.png, the picture for the Kakadu level's
#	intro screen (gen-assets.py writes the words over it, and fits it to
#	the background layers).
#
#	Sunset over Kakadu: the sandstone escarpment of Arnhem Land on the
#	left, the terraced pit of the Ranger uranium mine on the right, its
#	tailings glowing green, and radioactive wombats (sprites/kakadu_sheet)
#	about the rim. Savanna, termite mounds and pandanus in front.
#
#	Any 320x240 picture can take its place: draw over this one, or paint
#	another.
#

import math
import os
import random
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "tools", "spriter"))
import sheet as spritesheet

W, H = 320, 240
HORIZON = 150
rnd = random.Random(1999)
nrnd = np.random.default_rng(1999)

def lerp(a, b, t):
	return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

def gradient(stops, n):
	"""n colours through (position 0-1, rgb) stops"""
	out = []
	for i in range(n):
		t = i / max(n - 1, 1)
		for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
			if p0 <= t <= p1:
				out.append(lerp(c0, c1, (t - p0) / (p1 - p0)))
				break
	return out

img = Image.new("RGB", (W, H))
d = ImageDraw.Draw(img)

# The sky: night blue at the top through red to gold at the horizon
sky = gradient([(0, (20, 30, 80)), (0.45, (110, 60, 110)), (0.75, (220, 100, 50)), (1, (250, 190, 90))], HORIZON)
for y, c in enumerate(sky):
	d.line([(0, y), (W, y)], fill=c)
# the sun going down over the plain, and its glow
glow = Image.new("L", (W, H))
SUN = (262, 128)
ImageDraw.Draw(glow).ellipse([SUN[0] - 60, SUN[1] - 60, SUN[0] + 60, SUN[1] + 60], fill=130)
glow = glow.filter(ImageFilter.GaussianBlur(28))
img = Image.composite(Image.new("RGB", (W, H), (255, 210, 120)), img, glow)
d = ImageDraw.Draw(img)
d.ellipse([SUN[0] - 13, SUN[1] - 13, SUN[0] + 13, SUN[1] + 13], fill=(255, 236, 170))
# a few stars still out at the top
for i in range(40):
	x, y = rnd.randrange(W), rnd.randrange(40)
	d.point((x, y), fill=(200, 200, 240))
# streaks of cloud lit from below
for i in range(7):
	y = rnd.randint(60, 110)
	x = rnd.randint(-40, W)
	ln = rnd.randint(40, 110)
	c = lerp((240, 120, 90), (255, 200, 140), (y - 60) / 50)
	d.line([(x, y), (x + ln, y)], fill=c, width=2)
	d.line([(x + 10, y - 2), (x + ln - 15, y - 2)], fill=lerp(c, (120, 60, 110), 0.5), width=1)

# Far hills, blue in the haze
pts = [(0, HORIZON)]
for x in range(0, W + 8, 8):
	pts.append((x, HORIZON - 6 - 5 * math.sin(x / 37) - 3 * math.sin(x / 11 + 1)))
pts.append((W, HORIZON))
d.polygon(pts, fill=(120, 80, 110))

# The escarpment: a flat topped wall of sandstone, in strata, cracked
top = []
x = 0
y = 88
while x < 205:
	top.append((x, y))
	x += rnd.randint(6, 14)
	y = min(max(y + rnd.randint(-3, 3), 82), 96)
top.append((205, y))
top.append((230, 148))
face = Image.new("L", (W, H))
ImageDraw.Draw(face).polygon(top + [(230, HORIZON + 6), (0, HORIZON + 6)], fill=255)
rock = np.zeros((H, W, 3))
for yy in range(H):
	t = (yy - 82) / 70
	band = (0.5 + 0.5 * math.sin(yy * 0.9)) * 0.25 + (0.5 + 0.5 * math.sin(yy * 0.23)) * 0.2
	base = np.array(lerp((205, 105, 55), (120, 50, 30), min(max(t, 0), 1)))
	rock[yy, :] = base * (0.8 + band)
# lit from the sun on the left, the right hand side in shadow
xs = np.linspace(1.15, 0.7, W)
rock *= xs[None, :, None]
rock += nrnd.normal(0, 7, (H, W, 1))
rock_img = Image.fromarray(np.clip(rock, 0, 255).astype("uint8"))
img.paste(rock_img, (0, 0), face)
d = ImageDraw.Draw(img)
# cracks down the face, and the grass along its top
for i in range(16):
	x = rnd.randint(4, 200)
	y0 = next(py for px, py in reversed(top) if px <= x) + 4
	ln = rnd.randint(15, 50)
	d.line([(x, y0), (x + rnd.randint(-3, 3), y0 + ln)], fill=(90, 35, 20), width=1)
for (x0, y0), (x1, y1) in zip(top, top[1:]):
	if x0 < 205:
		d.line([(x0, y0), (x1, y1)], fill=(90, 110, 40), width=3)
for i in range(18):
	x = rnd.randint(2, 200)
	y0 = next(py for px, py in reversed(top) if px <= x)
	d.ellipse([x - 4, y0 - 6, x + 4, y0 + 1], fill=(55, 80, 30))

# The savanna: gold grass to the bottom, darker nearer
ground = gradient([(0, (200, 160, 70)), (0.5, (160, 115, 45)), (1, (80, 55, 25))], H - HORIZON)
for i, c in enumerate(ground):
	d.line([(0, HORIZON + i), (W, HORIZON + i)], fill=c)
for i in range(900):
	x = rnd.randrange(W)
	y = rnd.randint(HORIZON + 2, H)
	t = (y - HORIZON) / (H - HORIZON)
	c = lerp((225, 190, 100), (120, 90, 40), t) if rnd.random() < 0.5 else lerp((150, 110, 40), (60, 40, 20), t)
	d.line([(x, y), (x + rnd.randint(-1, 1), y - 2 - int(4 * t))], fill=c)

# The Ranger pit: benches stepping down, ochre and grey, the water at the
# bottom glowing green
cx, cy = 248, 178
steps = 7
for i in range(steps):
	t = i / (steps - 1)
	rx, ry = 74 - 52 * t, 26 - 18 * t
	c = (170, 110, 65) if i % 2 == 0 else (125, 100, 90)
	c = lerp(c, (70, 60, 60), t * 0.6)
	d.ellipse([cx - rx, cy - ry + 3 * t, cx + rx, cy + ry + 3 * t], fill=c)
	d.arc([cx - rx, cy - ry + 3 * t, cx + rx, cy + ry + 3 * t], 200, 340, fill=lerp(c, (230, 190, 130), 0.4))
pool = Image.new("L", (W, H))
ImageDraw.Draw(pool).ellipse([cx - 26, cy - 4, cx + 26, cy + 14], fill=180)
pool = pool.filter(ImageFilter.GaussianBlur(9))
img = Image.composite(Image.new("RGB", (W, H), (130, 255, 80)), img, pool)
d = ImageDraw.Draw(img)
d.ellipse([cx - 18, cy + 1, cx + 18, cy + 11], fill=(80, 200, 70))
d.ellipse([cx - 9, cy + 4, cx + 9, cy + 8], fill=(190, 255, 120))
# a haul road down into it, and a truck on it
d.line([(cx + 70, cy - 6), (cx + 40, cy + 4), (cx + 10, cy + 6)], fill=(205, 160, 100), width=3)
d.rectangle([cx + 50, cy - 7, cx + 60, cy - 1], fill=(235, 200, 40))
d.rectangle([cx + 58, cy - 10, cx + 63, cy - 3], fill=(235, 200, 40))
d.point([(cx + 52, cy), (cx + 61, cy)], fill=(30, 30, 30))
# Termite mounds: tall and knobbly, red earth
def mound(x, y, h, w):
	pts = [(x - w, y)]
	for i in range(1, 8):
		t = i / 8
		pts.append((x - w * (1 - t) + rnd.randint(-1, 1), y - h * t))
	pts.append((x + rnd.randint(-1, 1), y - h))
	for i in range(7, 0, -1):
		t = i / 8
		pts.append((x + w * (1 - t) * 0.8 + rnd.randint(-1, 1), y - h * t))
	pts.append((x + w * 0.8, y))
	d.polygon(pts, fill=(185, 95, 50))
	d.line(pts[:8], fill=(225, 140, 80), width=1)
	for i in range(3):
		ky = y - rnd.randint(4, int(h * 0.7))
		d.ellipse([x - 3 + rnd.randint(-2, 2), ky - 3, x + 3, ky + 3], fill=(160, 80, 40))

mound(26, 206, 46, 9)
mound(128, 196, 30, 7)
mound(144, 200, 20, 5)

# Pandanus: a crooked trunk and a spray of fronds
def pandanus(x, y, h):
	tx = x
	for i in range(h // 4):
		nx = tx + rnd.randint(-1, 1)
		d.line([(tx, y - i * 4), (nx, y - i * 4 - 4)], fill=(70, 55, 40), width=3)
		tx = nx
	top_y = y - h
	for a in range(0, 360, 24):
		r = rnd.randint(10, 16)
		ang = math.radians(a)
		ex, ey = tx + r * math.cos(ang), top_y + r * 0.6 * math.sin(ang) + 4
		d.line([(tx, top_y), (ex, ey)], fill=(45, 95, 35), width=2)
		d.line([(tx, top_y - 1), (ex, ey - 1)], fill=(90, 140, 50), width=1)

pandanus(76, 206, 44)
pandanus(104, 186, 26)
pandanus(312, 206, 40)

# Radioactive wombats about the rim, glowing
ksh = spritesheet.Sheet.load(os.path.join(HERE, "sprites", "kakadu_sheet.xml"))
def wombat_frame(n):
	ps = sorted((p for p in ksh.frames if os.path.basename(p.src.path) == "wombat.xml" and p.anim == 0),
		    key=lambda p: p.frame)
	p = ps[n]
	idx = ksh.indexed(p)
	pic = Image.new("RGBA", (p.w, p.h))
	for yy in range(p.h):
		for xx in range(p.w):
			i = idx[yy * p.w + xx]
			if i:
				pic.putpixel((xx, yy), tuple(ksh.palette[i]) + (255,))
	return pic

def wombat(n, x, y, flip=False):
	global img, d
	pic = wombat_frame(n)
	if flip:
		pic = pic.transpose(Image.FLIP_LEFT_RIGHT)
	halo = Image.new("L", (W, H))
	halo.paste(pic.split()[3], (x, y))
	halo = halo.filter(ImageFilter.GaussianBlur(4)).point(lambda v: min(255, v * 2))
	img = Image.composite(Image.new("RGB", (W, H), (150, 255, 90)), img, halo)
	img.paste(pic, (x, y), pic)
	d = ImageDraw.Draw(img)

wombat(2, 164, 150)			# on the rim of the pit
wombat(0, 196, 96, flip=True)		# a flying one, off the end of the escarpment

# A darker strip along the bottom, for the words
shade = Image.new("L", (W, H))
sd = ImageDraw.Draw(shade)
for y in range(206, H):
	sd.line([(0, y), (W, y)], fill=int(min(1, (y - 206) / 10) * 150))
img = Image.composite(Image.new("RGB", (W, H), (20, 12, 8)), img, shade)

img.save(os.path.join(HERE, "ranger.png"))
print("ranger.png: %dx%d" % img.size)
