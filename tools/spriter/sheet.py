"""Sprite sheets: frames of one or more .spr sprites laid out in a sheet as
the slurm16 sprite hardware takes them, with their colours brought down to
4 or 5 bits a pixel.

	4 bpp: 256 or 320 pixels wide; four pixels a word, the leftmost in the
	       low nibble; 15 colours (and see-through)
	5 bpp: 192 pixels wide; three pixels a word in bits 4:0, 9:5, 14:10,
	       the leftmost lowest; 31 colours (and see-through)

Colour 0 is always see-through. Rows follow each other (64 words a row at
256 and 192 pixels, 80 at 320). A frame starts on a word: its x is a
multiple of 4 at 4 bpp, of 3 at 5 bpp. The palette is RGB444, as the
hardware's, one word a colour: r << 8 | g << 4 | b.

A sheet is saved as a formula (XML): which frames of which sprites go
where, the width, bpp, dithering and the final palette:

	<spritesheet name="enemies" bpp="5" width="192" dither="1" palette="auto" grid="16x16">
	  <sprite id="1" file="abo.spr" palette="FRUIT.PCX"/>	(a file; or "own": an
	  						 XML sprite's; or "sheet":
	  						 its 256 colours in here)
	  <frame sprite="1" anim="0" frame="2" x="0" y="0" name="walk right"/>
	  <palette><colour index="0" rgb="#000000"/> ...</palette>
	</spritesheet>

and exported as a PNG (indexed, colour 0 see-through), the raw words
(.bin, little endian), the palette (_pal.bin) and a C header (.h) saying
where each frame is.
"""
import os
import re
import xml.etree.ElementTree as ET

from PIL import Image

import sprfile as sf

MODES = [(4, 256), (4, 320), (5, 192)]
MODE_NAMES = {(4, 256): "4 bpp, 256 wide", (4, 320): "4 bpp, 320 wide", (5, 192): "5 bpp, 192 wide"}
PIXELS_A_WORD = {4: 4, 5: 3}


def rgb444(c):
	"""The nearest colour the hardware has."""
	return tuple(min(255, int(round(v / 17.0)) * 17) for v in c)


def word444(c):
	r, g, b = (int(round(v / 17.0)) for v in c)
	return r << 8 | g << 4 | b


def _dist(a, b):
	dr, dg, db = a[0] - b[0], a[1] - b[1], a[2] - b[2]
	return 3 * dr * dr + 4 * dg * dg + 2 * db * db


def median_cut(hist, n):
	"""n colours for a histogram {rgb: count}, by median cut, then a few
	rounds of k-means."""
	if not hist:
		return []
	boxes = [list(hist.items())]
	while len(boxes) < n:
		best, score = None, 0
		for i, b in enumerate(boxes):
			if len(b) < 2:
				continue
			for ch in range(3):
				vs = [c[ch] for c, _ in b]
				s = (max(vs) - min(vs)) * sum(w for _, w in b) ** 0.5
				if s > score:
					best, score = (i, ch), s
		if best is None:
			break
		i, ch = best
		b = sorted(boxes.pop(i), key=lambda cw: cw[0][ch])
		total, acc, cut = sum(w for _, w in b), 0, 1
		for j, (_, w) in enumerate(b):
			acc += w
			if acc * 2 >= total:
				cut = max(1, min(len(b) - 1, j + 1))
				break
		boxes += [b[:cut], b[cut:]]

	def mean(b):
		t = sum(w for _, w in b)
		return tuple(sum(c[k] * w for c, w in b) / t for k in range(3))

	cents = [mean(b) for b in boxes]
	items = list(hist.items())
	for _ in range(6):
		groups = [[] for _ in cents]
		for c, w in items:
			groups[min(range(len(cents)), key=lambda k: _dist(c, cents[k]))].append((c, w))
		cents = [mean(g) if g else cents[k] for k, g in enumerate(groups)]
	return [tuple(int(round(v)) for v in c) for c in cents]


def cut(f, crop=True):
	"""A frame's picture: (ox, oy, w, h, data), cropped to the smallest box
	around what's drawn (ox, oy: where that is in the frame), or all of it.
	Nothing drawn: w and h are 0."""
	if not crop:
		return (0, 0, f.w, f.h, bytes(f.data))
	rows = [y for y in range(f.h) if any(f.data[y * f.w:(y + 1) * f.w])]
	if not rows:
		return (0, 0, 0, 0, b"")
	cols = [x for x in range(f.w) if any(f.data[y * f.w + x] for y in rows)]
	x0, x1, y0, y1 = cols[0], cols[-1] + 1, rows[0], rows[-1] + 1
	data = b"".join(bytes(f.data[y * f.w + x0:y * f.w + x1]) for y in range(y0, y1))
	return (x0, y0, x1 - x0, y1 - y0, data)


class Source:
	"""A sprite the sheet takes frames from."""

	def __init__(self, sid, path, palette_path=None, fallback=None, colours=None):
		"""palette_path: a palette file for it; fallback: (palette, its file
		or None), the one to use when it has none of its own and there's no
		FRUIT.PCX near it (spriter's); colours: its palette, kept in the
		sheet."""
		self.id = sid
		self.path = os.path.abspath(path)
		self.sprite = sf.load_sprite(self.path)
		self.palette_path = None
		self.palette_from = None	# "own", "file", "sheet" (kept in it), "built-in"
		self._use_palette(palette_path, fallback, colours)
		self._cuts = {}

	@property
	def name(self):
		return self.sprite.name or os.path.splitext(os.path.basename(self.path))[0]

	def _use_palette(self, palette_path=None, fallback=None, colours=None):
		"""Its own palette (an XML sprite); else the file given (or the one it
		had); else colours kept in the sheet; else FRUIT.PCX beside or above
		it; else the fallback (spriter's); else, and only then, the built-in
		one."""
		if self.sprite.palette:
			self.palette_path, self.palette_from = None, "own"
			self.palette = self.sprite.palette
			return
		for p in (palette_path, self.palette_path):
			if p and os.path.isfile(p):
				try:
					self.palette = sf.load_palette(p)
					self.palette_path, self.palette_from = os.path.abspath(p), "file"
					return
				except (OSError, ValueError):
					pass
		if colours:
			self.palette, self.palette_path, self.palette_from = list(colours), None, "sheet"
			return
		if self.palette_from == "sheet":
			return		# keep what it has
		p = sf.find_default_palette(os.path.dirname(self.path))
		if p:
			self.palette, self.palette_path, self.palette_from = sf.load_palette(p), p, "file"
			return
		if fallback and (fallback[1] or list(fallback[0]) != sf.default_palette()):
			pal, p = fallback
			if p and os.path.isfile(p):
				self.palette, self.palette_path, self.palette_from = sf.load_palette(p), os.path.abspath(p), "file"
			else:
				self.palette, self.palette_path, self.palette_from = list(pal), None, "sheet"
			return
		self.palette, self.palette_path, self.palette_from = sf.default_palette(), None, "built-in"

	def set_palette(self, path):
		"""Use a palette file (an XML sprite keeps its own)."""
		pal = sf.load_palette(path)
		self.palette, self.palette_path, self.palette_from = pal, os.path.abspath(path), "file"

	@property
	def palette_note(self):
		return {"own": "its own palette", "sheet": "a palette kept in the sheet",
			"built-in": "the built-in palette: choose its palette!"}.get(
			self.palette_from, os.path.basename(self.palette_path or ""))

	def cut(self, anim, i, crop=True):
		key = (anim, i, crop)
		if key not in self._cuts:
			f = self.frame(anim, i)
			self._cuts[key] = cut(f, crop) if f else (0, 0, 0, 0, b"")
		return self._cuts[key]

	def frame(self, anim, i):
		a = self.sprite.anims[anim]
		if i >= a.num_frames:
			return None
		f = a.frames[i]
		return None if f.is_empty() else f


class Placement:
	def __init__(self, src, anim, frame, x=0, y=0, crop=True):
		self.src, self.anim, self.frame, self.x, self.y = src, anim, frame, x, y
		self.crop = crop		# just the box around what's drawn

	@property
	def f(self):
		return self.src.frame(self.anim, self.frame)

	@property
	def ox(self):
		"""Where the picture is in the frame: what was cropped off the left."""
		return self.src.cut(self.anim, self.frame, self.crop)[0]

	@property
	def oy(self):
		return self.src.cut(self.anim, self.frame, self.crop)[1]

	@property
	def w(self):
		return self.src.cut(self.anim, self.frame, self.crop)[2]

	@property
	def h(self):
		return self.src.cut(self.anim, self.frame, self.crop)[3]

	@property
	def data(self):
		return self.src.cut(self.anim, self.frame, self.crop)[4]

	def rect(self):
		return (self.x, self.y, self.x + self.w, self.y + self.h)

	@property
	def label(self):
		return "%s %s %d" % (self.src.name, sf.ANIM_NAMES[self.anim], self.frame)


class Sheet:
	def __init__(self):
		self.name = "sheet"
		self.bpp, self.width = 5, 192
		self.dither = False
		self.palette_mode = "auto"		# "auto": made from the frames; "fixed": as it is
		self.palette = [(0, 0, 0)] * self.colours
		self.grid = (16, 16)
		self.crop = True		# frames cropped to what's drawn
		self.sources = []
		self.frames = []
		self.path = None
		self._cache = {}

	# ------------------------------------------------------------ shape

	@property
	def colours(self):
		return 1 << self.bpp

	@property
	def ppw(self):
		return PIXELS_A_WORD[self.bpp]

	@property
	def stride(self):
		"""Words a row."""
		return self.width // self.ppw

	@property
	def height(self):
		return max([p.y + p.h for p in self.frames] + [0])

	def set_mode(self, bpp, width):
		if (bpp, width) not in MODES:
			raise ValueError("%d bpp, %d wide isn't a mode" % (bpp, width))
		changed = bpp != self.bpp
		self.bpp, self.width = bpp, width
		for p in self.frames:
			p.x = self.align(p.x)
		if changed:
			if self.palette_mode == "fixed":
				self.palette = (self.palette + [(0, 0, 0)] * 32)[:self.colours]
			self.make_palette()

	def set_crop(self, crop):
		self.crop = crop
		for p in self.frames:
			p.crop = crop
		self._cache.clear()

	def placement(self, src, anim, i):
		return Placement(src, anim, i, crop=self.crop)

	def align(self, x):
		return max(0, x - x % self.ppw)

	def snap(self, x, y):
		gw, gh = self.grid
		if gw > 1:
			x = int(round(x / gw)) * gw
		if gh > 1:
			y = int(round(y / gh)) * gh
		return self.align(max(0, x)), max(0, y)

	# ------------------------------------------------------------ frames

	def source(self, path, palette_path=None, fallback=None):
		path = os.path.abspath(path)
		for s in self.sources:
			if s.path == path:
				return s
		s = Source(max([s.id for s in self.sources] + [0]) + 1, path, palette_path, fallback)
		self.sources.append(s)
		return s

	def reload(self, path):
		"""Read a sprite again (it was saved): True if the sheet has it."""
		path = os.path.abspath(path)
		for src in self.sources:
			if src.path == path:
				src.sprite = sf.load_sprite(path)
				src._use_palette()
				src._cuts.clear()
				self.frames = [p for p in self.frames if p.f and p.w]
				self._cache.clear()
				self.make_palette()
				return True
		return False

	def set_source_palette(self, src, path):
		src.set_palette(path)
		self._cache.clear()
		self.make_palette()

	def remove_source(self, src):
		self.frames = [p for p in self.frames if p.src is not src]
		self.sources.remove(src)
		self.make_palette()

	def add(self, src, frames):
		"""Put frames [(anim, frame)] of a source on the sheet, each in the
		first free place."""
		added = []
		for anim, i in frames:
			if not src.frame(anim, i):
				continue
			p = self.placement(src, anim, i)
			if not p.w:
				continue		# nothing drawn
			p.x, p.y = self.free_spot(p.w, p.h)
			self.frames.append(p)
			added.append(p)
		self.make_palette()
		return added

	def _next_x(self, x):
		"""The first grid line, then word, at or after x."""
		gw = self.grid[0]
		if gw > 1:
			x = -(-x // gw) * gw
		return x + (-x) % self.ppw

	def layout_group(self, sizes, x, y):
		"""Where frames of sizes [(w, h)] dropped with the first's top left
		at x, y go: left to right on the grid, and a row down at the
		sheet's edge."""
		x0, y = self.snap(x, y)
		gh = max(1, self.grid[1])
		x, row_h, out = x0, 0, []
		for w, h in sizes:
			if x + w > self.width and out:
				x = x0 if x0 + w <= self.width else 0
				y = -(-(y + row_h) // gh) * gh
				row_h = 0
			out.append((x, y))
			row_h = max(row_h, h)
			x = self._next_x(x + w)
		return out

	def drop(self, frames, x, y):
		"""Put frames [(source, anim, frame)] down at x, y (layout_group);
		those already on the sheet move there. The placements."""
		have = {(p.src, p.anim, p.frame): p for p in self.frames}
		items = [(src, a, i) for src, a, i in dict.fromkeys(frames) if src.frame(a, i) and src.cut(a, i, self.crop)[2]]
		spots = self.layout_group([src.cut(a, i, self.crop)[2:4] for src, a, i in items], x, y)
		out, new = [], False
		for (src, a, i), (px, py) in zip(items, spots):
			p = have.get((src, a, i))
			if p is None:
				p = self.placement(src, a, i)
				self.frames.append(p)
				new = True
			p.x, p.y = px, py
			out.append(p)
		if new:
			self.make_palette()
		return out

	def remove(self, p):
		self.frames.remove(p)
		self.make_palette()

	def free_spot(self, w, h, others=None):
		"""The first place (top to bottom, left to right, on the grid and
		on a word) where a w x h frame fits."""
		others = self.frames if others is None else others
		gw, gh = self.grid
		ystep = max(1, gh)
		xstep = max(1, gw)
		y = 0
		while True:
			x = 0
			while x + w <= self.width:
				ax = self.align(x)
				r = (ax, y, ax + w, y + h)
				if not any(_overlap(r, o.rect()) for o in others):
					return ax, y
				x += xstep
			y += ystep
			if w > self.width:
				return 0, y

	def pack(self):
		"""Lay all the frames out again: tallest first, each in the first
		free place."""
		order = sorted(self.frames, key=lambda p: (-p.h, -p.w))
		placed = []
		for p in order:
			p.x, p.y = self.free_spot(p.w, p.h, placed)
			placed.append(p)

	def problems(self):
		"""[(placement, what's wrong)]"""
		out = []
		for i, p in enumerate(self.frames):
			if p.x + p.w > self.width:
				out.append((p, "goes past the sheet's edge"))
			if p.x % self.ppw:
				out.append((p, "doesn't start on a word"))
			for q in self.frames[i + 1:]:
				if _overlap(p.rect(), q.rect()):
					out.append((p, "overlaps %s" % q.label))
		return out

	# ------------------------------------------------------------ colours

	def histogram(self):
		hist = {}
		for p in self.frames:
			pal = p.src.palette
			for v in p.data:
				if v:
					c = pal[v]
					hist[c] = hist.get(c, 0) + 1
		return hist

	def make_palette(self, force=False):
		"""In auto mode (or forced), make the palette from the frames'
		colours: colour 0 see-through, then the rest, as RGB444."""
		if self.palette_mode != "auto" and not force:
			return
		n = self.colours - 1
		hist = {}
		for c, w in self.histogram().items():
			c4 = rgb444(c)
			hist[c4] = hist.get(c4, 0) + w
		if len(hist) <= n:
			cols = sorted(hist, key=lambda c: -hist[c])
		else:
			cols = []
			for c in median_cut(hist, n):
				c = rgb444(c)
				if c not in cols:
					cols.append(c)
		cols.sort(key=lambda c: (0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]))
		self.palette = [(0, 0, 0)] + cols + [(0, 0, 0)] * (n - len(cols))
		self._cache.clear()

	def _nearest(self, c, memo):
		k = (int(c[0]), int(c[1]), int(c[2]))
		if k not in memo:
			pal = self.palette
			memo[k] = min(range(1, len(pal)), key=lambda i: _dist(k, pal[i]))
		return memo[k]

	def indexed(self, p):
		"""A frame in the sheet's palette: bytes of w * h indices."""
		key = (p.src.path, p.anim, p.frame, p.crop, tuple(self.palette), self.dither)
		if key in self._cache:
			return self._cache[key]
		data, pal = p.data, p.src.palette
		w, h = p.w, p.h
		out = bytearray(w * h)
		memo = {}
		if not self.dither:
			for i, v in enumerate(data):
				if v:
					out[i] = self._nearest(pal[v], memo)
		else:
			# Floyd-Steinberg, the error spread only over the frame's opaque pixels
			err = [[0.0, 0.0, 0.0] for _ in range(w * h)]
			for y in range(h):
				for x in range(w):
					i = y * w + x
					v = data[i]
					if not v:
						continue
					c = [min(255.0, max(0.0, pal[v][k] + err[i][k])) for k in range(3)]
					q = self._nearest(c, memo)
					out[i] = q
					e = [c[k] - self.palette[q][k] for k in range(3)]
					for dx, dy, wgt in ((1, 0, 7), (-1, 1, 3), (0, 1, 5), (1, 1, 1)):
						xx, yy = x + dx, y + dy
						if 0 <= xx < w and yy < h and data[yy * w + xx]:
							t = err[yy * w + xx]
							for k in range(3):
								t[k] += e[k] * wgt / 16.0
		self._cache[key] = bytes(out)
		return self._cache[key]

	def frame_image(self, p):
		"""A frame as it will look: RGBA."""
		idx = self.indexed(p)
		im = Image.frombytes("P", (p.w, p.h), idx)
		im.putpalette([v for c in self.palette for v in c] + [0] * (768 - 3 * len(self.palette)))
		im = im.convert("RGBA")
		im.putalpha(Image.frombytes("L", (p.w, p.h), bytes(255 if v else 0 for v in idx)))
		return im

	def pixels(self):
		"""The whole sheet: width x height indices (frames drawn in order)."""
		w, h = self.width, self.height
		out = bytearray(w * h)
		for p in self.frames:
			idx = self.indexed(p)
			for y in range(p.h):
				row = idx[y * p.w:(y + 1) * p.w]
				for x, v in enumerate(row):
					if v and 0 <= p.x + x < w:
						out[(p.y + y) * w + p.x + x] = v
		return out

	def image(self):
		im = Image.frombytes("P", (self.width, max(1, self.height)), bytes(self.pixels()) or bytes(self.width))
		im.putpalette([v for c in self.palette for v in c])	# just the sheet's 16 or 32
		im.info["transparency"] = 0
		return im

	def words(self):
		"""The sheet as the hardware takes it: stride words a row."""
		px, w, ppw, bits = self.pixels(), self.width, self.ppw, self.bpp
		out = []
		for y in range(self.height):
			row = px[y * w:(y + 1) * w]
			for x in range(0, w, ppw):
				v = 0
				for k in range(ppw):
					v |= row[x + k] << (bits * k)
				out.append(v)
		return out

	# ------------------------------------------------------------ files

	def save(self, path):
		path = os.path.abspath(path)
		base = os.path.dirname(path)

		def rel(p):
			if not p:
				return ""
			r = os.path.relpath(p, base)
			return p if r.startswith(os.path.join("..", "..", "..")) else r.replace(os.sep, "/")

		root = ET.Element("spritesheet", {
			"name": self.name, "bpp": str(self.bpp), "width": str(self.width),
			"dither": "1" if self.dither else "0", "crop": "1" if self.crop else "0", "palette": self.palette_mode,
			"grid": "%dx%d" % self.grid})
		for s in self.sources:
			e = ET.SubElement(root, "sprite", {"id": str(s.id), "file": rel(s.path), "name": s.name,
							   "palette": rel(s.palette_path) if s.palette_from == "file" else s.palette_from})
			if s.palette_from == "sheet":		# not from a file: its colours, here
				e.text = " ".join("%02x%02x%02x" % c for c in s.palette)
		for p in self.frames:
			ET.SubElement(root, "frame", {"sprite": str(p.src.id), "anim": str(p.anim), "frame": str(p.frame),
						      "x": str(p.x), "y": str(p.y), "w": str(p.w), "h": str(p.h),
						      "ox": str(p.ox), "oy": str(p.oy),
						      "name": sf.ANIM_NAMES[p.anim]})
		pal = ET.SubElement(root, "palette", {"colours": str(self.colours)})
		for i, c in enumerate(self.palette):
			ET.SubElement(pal, "colour", {"index": str(i), "rgb": "#%02x%02x%02x" % c,
						      "word": "0x%03x" % word444(c)})
		tree = ET.ElementTree(root)
		ET.indent(tree, space=" ")
		tree.write(path, encoding="UTF-8", xml_declaration=True)
		with open(path, "a") as f:
			f.write("\n")
		self.path = path

	@classmethod
	def load(cls, path, fallback=None):
		"""fallback: (palette, its file or None) for a sprite with no palette
		of its own, in the sheet or near it (spriter's)."""
		path = os.path.abspath(path)
		base = os.path.dirname(path)
		root = ET.parse(path).getroot()
		if root.tag != "spritesheet":
			raise ValueError("%s isn't a sprite sheet" % path)
		s = cls()
		s.path = path
		s.name = root.get("name", "sheet")
		s.bpp, s.width = int(root.get("bpp", 5)), int(root.get("width", 192))
		if (s.bpp, s.width) not in MODES:
			raise ValueError("%d bpp, %d wide isn't a mode" % (s.bpp, s.width))
		s.dither = root.get("dither", "0") == "1"
		s.crop = root.get("crop", "0") == "1"
		s.palette_mode = root.get("palette", "auto")
		m = re.match(r"(\d+)x(\d+)", root.get("grid", "16x16"))
		s.grid = (int(m.group(1)), int(m.group(2))) if m else (16, 16)
		ids, missing = {}, []
		for e in root.findall("sprite"):
			f = os.path.normpath(os.path.join(base, e.get("file")))
			pp = e.get("palette")
			kept = [tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) for h in (e.text or "").split()]
			try:
				src = Source(int(e.get("id")), f, os.path.normpath(os.path.join(base, pp))
					     if pp and pp not in ("own", "sheet", "built-in") else None,
					     fallback, colours=(kept + [(0, 0, 0)] * 256)[:256] if kept else None)
			except (OSError, ValueError) as ex:
				missing.append("%s: %s" % (f, ex))
				continue
			s.sources.append(src)
			ids[src.id] = src
		for e in root.findall("frame"):
			src = ids.get(int(e.get("sprite")))
			if not src:
				continue
			p = Placement(src, int(e.get("anim")), int(e.get("frame")), int(e.get("x")), int(e.get("y")), s.crop)
			if not p.f or not p.w:
				missing.append("%s: %s frame %d is gone" % (src.name, sf.ANIM_NAMES[p.anim], p.frame))
				continue
			s.frames.append(p)
		cols = sorted(root.find("palette").findall("colour"), key=lambda c: int(c.get("index"))) \
			if root.find("palette") is not None else []
		s.palette = [tuple(int(c.get("rgb").lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) for c in cols]
		s.palette = (s.palette + [(0, 0, 0)] * 32)[:s.colours]
		s.missing = missing
		return s

	def export(self, png_path):
		"""png_path, and beside it .bin, _pal.bin and .h: the files written."""
		base = os.path.splitext(png_path)[0]
		self.image().save(png_path)
		words = self.words()
		with open(base + ".bin", "wb") as f:
			f.write(b"".join(bytes((w & 0xff, w >> 8)) for w in words))
		pal = [word444(c) for c in self.palette]
		with open(base + "_pal.bin", "wb") as f:
			f.write(b"".join(bytes((w & 0xff, w >> 8)) for w in pal))
		with open(base + ".h", "w") as f:
			f.write(self.c_header(os.path.basename(base)))
		return [png_path, base + ".bin", base + "_pal.bin", base + ".h"]

	def c_header(self, base):
		n = re.sub(r"\W", "_", self.name).upper() or "SHEET"
		guard = "SPRITESHEET_%s_H" % re.sub(r"\W", "_", base).upper()
		lines = ["/* %s.h: sprite sheet %s, made by tools/spriter; don't edit */" % (base, self.name), "",
			 "#ifndef %s" % guard, "#define %s" % guard, "",
			 "/* %s.bin: %d rows of %d words (%d pixels at %d bpp), %d words in all;" % (
				 base, self.height, self.stride, self.width, self.bpp, self.height * self.stride),
			 " * %s_pal.bin: %d colours, RGB444 (colour 0 is see-through) */" % (base, self.colours),
			 "#define %s_BPP\t%d" % (n, self.bpp),
			 "#define %s_WIDTH\t%d" % (n, self.width),
			 "#define %s_HEIGHT\t%d" % (n, self.height),
			 "#define %s_STRIDE\t%d\t/* words a row */" % (n, self.stride),
			 "#define %s_WORDS\t%d" % (n, self.height * self.stride), "",
			 "static const unsigned short %s_palette[%d] = {" % (n.lower(), self.colours),
			 "\t" + ", ".join("0x%03x" % word444(c) for c in self.palette), "};", "",
			 "/* The frames: where they are in the sheet (pixels); ox, oy: where that",
			 " * picture goes in the sprite's frame (what cropping took off the left",
			 " * and top: draw it at the frame's x + ox, y + oy); the word it starts",
			 " * at, and the words a row of it takes */",
			 "struct %s_frame { short x, y, w, h, ox, oy; unsigned long word; unsigned short words; };" % n.lower(),
			 "static const struct %s_frame %s_frames[%d] = {" % (n.lower(), n.lower(), len(self.frames))]
		names = []
		for i, p in enumerate(self.frames):
			nm = "%s_%s_%s_%d" % (n, re.sub(r"\W", "_", p.src.name).upper(),
					      sf.ANIM_NAMES[p.anim].upper().replace(" ", "_"), p.frame)
			while nm in names:
				nm += "_"
			names.append(nm)
			lines.append("\t{ %d, %d, %d, %d, %d, %d, %d, %d },\t/* %d: %s */" % (
				p.x, p.y, p.w, p.h, p.ox, p.oy, p.y * self.stride + p.x // self.ppw, -(-p.w // self.ppw), i, p.label))
		lines.append("};")
		lines.append("")
		for i, nm in enumerate(names):
			lines.append("#define %s\t%d" % (nm, i))
		lines += ["", "#endif", ""]
		return "\n".join(lines)


def _overlap(a, b):
	return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]
