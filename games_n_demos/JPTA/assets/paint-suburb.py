#!/usr/bin/env python3
#
#	paint-suburb.py: paint suburb.png, the picture for Middle Australia's
#	(level 2's) intro screen (gen-assets.py writes the words over it, and
#	fits it to the background layers).
#
#	Sundown in the suburbs: a street of brick veneer houses with
#	terracotta roofs, the lights coming on, a Hills Hoist out the back, a
#	gum tree, the power lines, and on the footpath the red post box and
#	phone box of the level (tiles2.png).
#
#	Patterns repeat every 16 pixels where they can (the bricks, the roof
#	tiles, the fence), so the screen's tiles stay few. Any 320x240 picture
#	can take its place: draw over this one, or paint another.
#

import math
import os
import random

from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 320, 240
HORIZON = 150			# the houses stand on it
FOOTPATH = 176			# the footpath's top, then the kerb and the road
ROAD = 190
rnd = random.Random(2002)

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

# The sky: deep blue at the top (under the words) to orange at the roofs
sky = gradient([(0, (25, 35, 95)), (0.5, (90, 90, 160)), (0.8, (235, 140, 95)), (1, (255, 200, 120))], HORIZON)
for y, c in enumerate(sky):
	d.line([(0, y), (W, y)], fill=c)
# the sun going down behind the houses, and its glow
glow = Image.new("L", (W, H))
SUN = (172, 80)
ImageDraw.Draw(glow).ellipse([SUN[0] - 55, SUN[1] - 55, SUN[0] + 55, SUN[1] + 55], fill=120)
glow = glow.filter(ImageFilter.GaussianBlur(24))
img = Image.composite(Image.new("RGB", (W, H), (255, 215, 130)), img, glow)
d = ImageDraw.Draw(img)
d.ellipse([SUN[0] - 12, SUN[1] - 12, SUN[0] + 12, SUN[1] + 12], fill=(255, 238, 180))
# streaks of cloud, lit from below
for y, x, ln in ((70, 150, 90), (84, 20, 70), (96, 210, 80), (62, 250, 50)):
	c = lerp((235, 140, 120), (255, 205, 150), (y - 60) / 40)
	d.line([(x, y), (x + ln, y)], fill=c, width=2)
	d.line([(x + 8, y - 2), (x + ln - 12, y - 2)], fill=lerp(c, (110, 80, 140), 0.5), width=1)

# Gum trees far off, behind the houses
for x in range(-10, W + 10, 22):
	h = rnd.randint(10, 22)
	d.ellipse([x, HORIZON - 40 - h, x + 30, HORIZON - 30], fill=(70, 80, 75))

# The back fence: grey palings, a post every 16 pixels
d.rectangle([0, HORIZON - 30, W, HORIZON], fill=(120, 120, 115))
for x in range(0, W, 16):
	d.line([(x, HORIZON - 30), (x, HORIZON)], fill=(85, 85, 85))
	d.line([(x + 8, HORIZON - 30), (x + 8, HORIZON)], fill=(105, 105, 100))

# A Hills Hoist out the back, over the fence, the washing on it
HX, HY = 292, HORIZON - 80
d.line([(HX, HY), (HX, HORIZON - 40)], fill=(200, 200, 200), width=2)
for k in (-1, 1):
	d.line([(HX, HY), (HX + 26 * k, HY + 6)], fill=(200, 200, 200))
	d.line([(HX, HY), (HX + 14 * k, HY + 9)], fill=(200, 200, 200))
d.line([(HX - 26, HY + 6), (HX + 26, HY + 6)], fill=(170, 170, 170))
for x, c in ((HX - 22, (230, 60, 50)), (HX - 12, (250, 250, 240)), (HX + 6, (60, 120, 210)), (HX + 16, (250, 220, 60))):
	d.rectangle([x, HY + 6, x + 6, HY + 14], fill=c)

def bricks(x0, y0, x1, y1):
	"""brick veneer: courses of 4 pixels, bricks 16 wide, every other course
	half a brick along (so the wall repeats every 16 pixels)"""
	d.rectangle([x0, y0, x1, y1], fill=(170, 90, 55))
	for y in range(y0 - y0 % 4, y1 + 1, 4):
		if y >= y0:
			d.line([(x0, y), (x1, y)], fill=(205, 180, 150))
		off = 8 if (y // 4) % 2 else 0
		for x in range(x0 - x0 % 16 + off, x1 + 1, 16):
			if x >= x0:
				d.line([(x, max(y, y0)), (x, min(y + 3, y1))], fill=(205, 180, 150))
	for y in range(y0 + 2 - y0 % 2, y1, 8):
		d.line([(x0, y), (x1, y)], fill=(150, 75, 45))

def roof(x0, x1, eave, ridge):
	"""a hipped roof of terracotta tiles from eave up to ridge"""
	inset = (eave - ridge) * 1.2
	d.polygon([(x0 - 6, eave), (x0 + inset, ridge), (x1 - inset, ridge), (x1 + 6, eave)], fill=(185, 75, 40))
	for y in range(int(ridge) + 4, eave, 4):
		t = (y - ridge) / (eave - ridge)
		xa, xb = x0 + inset * (1 - t) - 6 * t, x1 - inset * (1 - t) + 6 * t
		d.line([(xa, y), (xb, y)], fill=(140, 55, 30))
	d.line([(x0 + inset, ridge), (x1 - inset, ridge)], fill=(220, 110, 70), width=2)
	d.line([(x0 - 6, eave), (x1 + 6, eave)], fill=(240, 235, 220), width=2)	# the gutter

def window(x, y, w, h, lit):
	d.rectangle([x - 2, y - 2, x + w + 2, y + h + 2], fill=(240, 240, 230))
	d.rectangle([x, y, x + w, y + h], fill=(255, 210, 110) if lit else (60, 70, 100))
	d.line([(x + w // 2, y), (x + w // 2, y + h)], fill=(240, 240, 230), width=2)
	if lit:
		d.rectangle([x + 2, y + 2, x + w // 2 - 3, y + h - 2], fill=(255, 235, 170))

# The houses: brick veneer, a roof each, windows, a door, a garage
HOUSES = [(-4, 104, 116), (120, 214, 112), (228, 330, 118)]
for i, (x0, x1, eave) in enumerate(HOUSES):
	bricks(x0, eave, x1, HORIZON - 1)
	roof(x0, x1, eave, eave - 22)
	window(x0 + 14, eave + 8, 22, 14, i != 1)
	if i == 1:
		# a roller door garage, and the family car
		d.rectangle([x0 + 44, eave + 6, x1 - 6, HORIZON - 1], fill=(225, 225, 215))
		for y in range(eave + 9, HORIZON, 3):
			d.line([(x0 + 46, y), (x1 - 8, y)], fill=(190, 190, 180))
	else:
		d.rectangle([x0 + 50, eave + 10, x0 + 62, HORIZON - 1], fill=(120, 70, 40))	# the front door
		d.point((x0 + 59, eave + 24), fill=(240, 210, 80))
		window(x0 + 72, eave + 8, 18, 14, i == 0)
# The front lawns, the drive across them, and the letterboxes
d.rectangle([0, HORIZON, W, FOOTPATH], fill=(70, 150, 40))
for x in range(0, W, 4):
	for y in range(HORIZON + 2, FOOTPATH, 4):
		d.point((x + (y // 4) % 2 * 2, y), fill=(95, 175, 55))
d.polygon([(132, HORIZON), (198, HORIZON), (204, FOOTPATH), (126, FOOTPATH)], fill=(170, 165, 155))
for x in (66, 252):
	d.rectangle([x, FOOTPATH - 16, x + 2, FOOTPATH], fill=(90, 70, 50))
	d.rectangle([x - 4, FOOTPATH - 22, x + 6, FOOTPATH - 14], fill=(60, 80, 110))

# the ute in the drive
UX, UY = 142, HORIZON + 16
d.rectangle([UX, UY - 10, UX + 44, UY], fill=(240, 240, 235))
d.polygon([(UX + 26, UY - 10), (UX + 30, UY - 18), (UX + 44, UY - 18), (UX + 44, UY - 10)], fill=(240, 240, 235))
d.polygon([(UX + 31, UY - 16), (UX + 34, UY - 11), (UX + 42, UY - 11), (UX + 42, UY - 16)], fill=(90, 110, 140))
for wx in (UX + 9, UX + 36):
	d.ellipse([wx - 5, UY - 5, wx + 5, UY + 5], fill=(30, 30, 30))
	d.ellipse([wx - 2, UY - 2, wx + 2, UY + 2], fill=(160, 160, 160))


# A gum tree on the nature strip, its pale trunk and grey-green leaves
GX = 224
d.polygon([(GX - 4, FOOTPATH + 2), (GX - 2, 120), (GX + 2, 120), (GX + 5, FOOTPATH + 2)], fill=(225, 215, 195))
d.line([(GX, 130), (GX - 16, 104)], fill=(225, 215, 195), width=3)
d.line([(GX, 126), (GX + 18, 100)], fill=(225, 215, 195), width=3)
for cx, cy, r in ((GX - 20, 98, 16), (GX + 20, 94, 17), (GX, 84, 18), (GX - 6, 104, 12), (GX + 10, 106, 12)):
	d.ellipse([cx - r, cy - r * 0.7, cx + r, cy + r * 0.7], fill=(85, 120, 80))
	d.ellipse([cx - r * 0.6, cy - r * 0.6, cx + r * 0.4, cy], fill=(120, 155, 100))

# The footpath, the kerb and the road, its middle line
d.rectangle([0, FOOTPATH, W, ROAD - 4], fill=(200, 195, 185))
for x in range(0, W, 16):
	d.line([(x, FOOTPATH), (x, ROAD - 4)], fill=(170, 165, 155))
d.rectangle([0, ROAD - 4, W, ROAD], fill=(235, 230, 220))
road = gradient([(0, (85, 85, 90)), (1, (45, 45, 50))], H - ROAD)
for i, c in enumerate(road):
	d.line([(0, ROAD + 1 + i), (W, ROAD + 1 + i)], fill=c)
for x in range(0, W, 32):
	d.rectangle([x + 4, 214, x + 20, 216], fill=(240, 240, 230))

# A power pole and the lines along the street
PX = 104
d.rectangle([PX - 2, 52, PX + 2, FOOTPATH + 4], fill=(110, 80, 55))
d.rectangle([PX - 18, 58, PX + 18, 61], fill=(110, 80, 55))
for k in (-16, -6, 6, 16):
	d.point((PX + k, 57), fill=(230, 230, 230))
	for x0, x1, sag in ((0, PX + k, 10), (PX + k, W, 12)):
		pts = [(x, 57 + sag * math.sin(math.pi * (x - x0) / (x1 - x0))) for x in range(x0, x1 + 1, 4)]
		d.line(pts, fill=(30, 30, 40))

# The post box and the phone box of the level, on the footpath
def post_box(x, y):
	d.rectangle([x, y - 30, x + 14, y], fill=(205, 30, 30))
	d.rectangle([x - 1, y - 33, x + 15, y - 30], fill=(160, 20, 20))
	d.rectangle([x + 3, y - 24, x + 11, y - 22], fill=(30, 20, 20))	# the slot
	d.rectangle([x + 3, y - 18, x + 11, y - 12], fill=(240, 220, 80))
	d.line([(x + 2, y - 29), (x + 2, y - 1)], fill=(240, 90, 80))

def phone_box(x, y):
	d.rectangle([x, y - 46, x + 22, y], fill=(205, 30, 30))
	d.rectangle([x + 3, y - 36, x + 19, y - 4], fill=(210, 230, 245))
	d.rectangle([x + 7, y - 30, x + 13, y - 20], fill=(30, 30, 30))	# the phone
	d.rectangle([x + 2, y - 44, x + 20, y - 39], fill=(250, 250, 250))
	d.text((x + 3, y - 46), "TEL", fill=(205, 30, 30))

post_box(20, ROAD - 6)
phone_box(272, ROAD - 6)

# A darker strip along the bottom
shade = Image.new("L", (W, H))
sd = ImageDraw.Draw(shade)
for y in range(222, H):
	sd.line([(0, y), (W, y)], fill=int(min(1, (y - 222) / 10) * 120))
img = Image.composite(Image.new("RGB", (W, H), (15, 15, 20)), img, shade)

img.save(os.path.join(HERE, "suburb.png"))
print("suburb.png: %dx%d" % img.size)
