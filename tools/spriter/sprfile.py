"""The .spr sprite format of the old DOS "spriter" (jh2/se/main.c), and palettes.

    "SPRT", 20 ints of filler, name[16]
    20 animations, each:
        numFrames, loopOn, loopStart, loopEnd, 7 ints of filler
        numFrames frames, each:
            xInc, yInc, gunX, gunY, ticks, 17 ints of filler
            width, height
            width*height bytes of pixels (palette indices, 0 = see-through)
            width*height bytes of collision mask: not 0 where the pixel isn't.
            The last version of the editor wrote 1s; older ones wrote a copy
            of the pixels. Each frame keeps the style it was loaded with.

All ints are 32-bit little endian.
"""
import os
import struct

NUM_ANIMS = 20
MAX_FRAMES = 10
MAX_SIZE = 128
NAME_LEN = 16

# As the old editor showed them. (Its enum has left first, but the names it
# displayed, and so the files made with it, have right first.)
ANIM_NAMES = [
	"walk right", "jump right", "duck right", "shoot right", "hurt right",
	"die right", "wake right", "turn right", "still right", "spec1 right",
	"walk left", "jump left", "duck left", "shoot left", "hurt left",
	"die left", "wake left", "turn left", "still left", "spec1 left",
]


class Frame:
	def __init__(self, w=0, h=0):
		self.w, self.h = w, h
		self.data = bytearray(w * h)
		self.x_inc = self.y_inc = 0
		self.gun_x = self.gun_y = 0
		self.ticks = 0
		self.mask_copy = False	# mask holds a copy of the pixels, not 0/1

	def copy(self):
		f = Frame()
		f.__dict__.update(self.__dict__)
		f.data = bytearray(self.data)
		return f

	def get(self, x, y):
		return self.data[x + y * self.w]

	def set(self, x, y, c):
		if 0 <= x < self.w and 0 <= y < self.h:
			self.data[x + y * self.w] = c

	def is_empty(self):
		return self.w == 0 or self.h == 0


class Animation:
	def __init__(self):
		self.frames = [Frame() for _ in range(MAX_FRAMES)]
		self.num_frames = 1
		self.loop_on = 0
		self.loop_start = 0
		self.loop_end = 0

	def has_content(self):
		return any(not f.is_empty() and any(f.data) for f in self.frames[:self.num_frames])


class Sprite:
	def __init__(self):
		self.name = "gimmeaname12345"
		self.anims = [Animation() for _ in range(NUM_ANIMS)]


def _i(d, p, n=1):
	return struct.unpack_from("<%di" % n, d, p)


def load_spr(path):
	d = open(path, "rb").read()
	if d[:4] != b"SPRT":
		raise ValueError("%s: not a sprite file (no SPRT header)" % path)
	p = 4 + 80
	s = Sprite()
	s.name = d[p:p + NAME_LEN].split(b"\0")[0].decode("latin-1"); p += NAME_LEN
	for a in s.anims:
		a.num_frames, a.loop_on, a.loop_start, a.loop_end = _i(d, p, 4); p += 16 + 28
		if not 0 <= a.num_frames <= MAX_FRAMES:
			raise ValueError("%s: an animation with %d frames" % (path, a.num_frames))
		for j in range(a.num_frames):
			f = a.frames[j]
			f.x_inc, f.y_inc, f.gun_x, f.gun_y, f.ticks = _i(d, p, 5); p += 20 + 68
			f.w, f.h = _i(d, p, 2); p += 8
			n = f.w * f.h
			f.data = bytearray(d[p:p + n])
			mask = d[p + n:p + 2 * n]; p += 2 * n
			if len(mask) != n:
				raise ValueError("%s: truncated" % path)
			f.mask_copy = n > 0 and mask == bytes(f.data) and any(v > 1 for v in mask)
		a.num_frames = max(1, a.num_frames)
	return s


def save_spr(s, path):
	out = bytearray(b"SPRT")
	out += bytes(80)
	out += s.name.encode("latin-1")[:NAME_LEN - 1].ljust(NAME_LEN, b"\0")
	for a in s.anims:
		out += struct.pack("<4i", a.num_frames, a.loop_on, a.loop_start, a.loop_end) + bytes(28)
		for f in a.frames[:a.num_frames]:
			out += struct.pack("<5i", f.x_inc, f.y_inc, f.gun_x, f.gun_y, f.ticks) + bytes(68)
			out += struct.pack("<2i", f.w, f.h)
			out += f.data
			out += f.data if f.mask_copy else bytes(1 if v else 0 for v in f.data)
	with open(path, "wb") as fh:
		fh.write(out)


# ---------------------------------------------------------------- palettes

def find_default_palette(start):
	"""FRUIT.PCX, the palette the old editor used: look beside and above."""
	d = os.path.abspath(start)
	for _ in range(4):
		for name in os.listdir(d) if os.path.isdir(d) else []:
			if name.lower() == "fruit.pcx":
				return os.path.join(d, name)
		d = os.path.dirname(d)
	return None


def default_palette():
	"""Something usable until a real palette is loaded: greys, then a colour cube."""
	pal = [(0, 0, 0)]
	pal += [(v * 17, v * 17, v * 17) for v in range(1, 16)]
	for r in range(6):
		for g in range(6):
			for b in range(6):
				pal.append((r * 51, g * 51, b * 51))
	pal += [(0, 0, 0)] * (256 - len(pal))
	return pal[:256]


def load_palette(path):
	"""A palette from a .pcx (its 256-colour table), a .pal (JASC or 768 raw
	bytes), or any indexed image Pillow can read."""
	low = path.lower()
	d = open(path, "rb").read()
	if low.endswith(".pcx") and len(d) >= 769 and d[-769] == 12:
		raw = d[-768:]
		return [tuple(raw[i * 3:i * 3 + 3]) for i in range(256)]
	if low.endswith(".pal"):
		if d.startswith(b"JASC-PAL"):
			lines = d.decode("ascii", "replace").split()
			n = int(lines[2])
			vals = list(map(int, lines[3:3 + 3 * n]))
			pal = [tuple(vals[i * 3:i * 3 + 3]) for i in range(n)]
			return (pal + [(0, 0, 0)] * 256)[:256]
		if len(d) == 768:
			scale = 4 if max(d) < 64 else 1		# 6-bit VGA DAC values
			return [tuple(min(255, v * scale) for v in d[i * 3:i * 3 + 3]) for i in range(256)]
	from PIL import Image
	im = Image.open(path)
	if im.mode != "P":
		raise ValueError("%s is not an indexed image, so it has no palette" % path)
	p = im.getpalette() or []
	p = p + [0] * (768 - len(p))
	return [tuple(p[i * 3:i * 3 + 3]) for i in range(256)]


def save_palette(pal, path):
	with open(path, "w") as fh:
		fh.write("JASC-PAL\r\n0100\r\n256\r\n")
		for r, g, b in pal:
			fh.write("%d %d %d\r\n" % (r, g, b))


def flat_palette(pal):
	return [c for rgb in pal for c in rgb]
