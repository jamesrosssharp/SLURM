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

The newer XML sprite (save_xml, load_xml) holds the same, and its palette
and the editor's settings too:

    <sprite version="1" name="koori">
      <palette colours="256" source="FRUIT.PCX">000000 0000aa ...</palette>
      <editor zoom="6" grid="1" onion="0" gun="1" fg="1" bg="0" tool="pencil"
              anim="0" frame="0" move="0"/>
      <animation index="0" name="walk right" frames="6" loop="1" loop-start="0" loop-end="5">
        <frame index="0" width="49" height="54" x-inc="2" y-inc="0" gun-x="40"
               gun-y="20" ticks="3" mask="ones">
          0000a1a1...      a row of pixels a line, two hex digits a pixel
        </frame>
      </animation>
    </sprite>

load_sprite reads either; a sprite read from XML has .palette (256 (r, g,
b)), .palette_source and .editor (a dict); one read from a .spr has
.palette None.
"""
import os
import struct
import xml.etree.ElementTree as ET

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
		self.palette = None		# its own, from an XML sprite
		self.palette_source = None
		self.editor = {}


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


# ---------------------------------------------------------------- XML sprites

XML_VERSION = 1


def is_xml(path):
	"""An XML sprite, not a .spr: by its first bytes."""
	try:
		with open(path, "rb") as f:
			head = f.read(64).lstrip()
	except OSError:
		return path.lower().endswith(".xml")
	return head.startswith(b"<")


def xml_kind(path):
	"""An XML file's top element ("sprite", "enemy", ...), or None."""
	try:
		for _, el in ET.iterparse(path, events=("start",)):
			return el.tag
	except (OSError, ET.ParseError):
		return None
	return None


def sprite_palette(s, path):
	"""The palette to show a sprite in: its own (an XML sprite's), else
	FRUIT.PCX beside or above it, else the built-in one."""
	if s.palette:
		return s.palette
	pal = find_default_palette(os.path.dirname(os.path.abspath(path)))
	if pal:
		try:
			return load_palette(pal)
		except (OSError, ValueError):
			pass
	return default_palette()


def load_sprite(path):
	"""A .spr or an XML sprite."""
	return load_xml(path) if is_xml(path) else load_spr(path)


def save_sprite(s, path, palette=None, palette_source=None, editor=None):
	"""As the path's extension says: .xml (with the palette and editor
	settings), else .spr."""
	if path.lower().endswith(".xml"):
		save_xml(s, path, palette, palette_source, editor)
	else:
		save_spr(s, path)


def save_xml(s, path, palette=None, palette_source=None, editor=None):
	palette = palette or s.palette or default_palette()
	root = ET.Element("sprite", {"version": str(XML_VERSION), "name": s.name})
	attrs = {"colours": "256"}
	if palette_source:
		src = os.path.relpath(palette_source, os.path.dirname(os.path.abspath(path)))
		attrs["source"] = palette_source if src.startswith(os.path.join("..", "..", "..")) else src.replace(os.sep, "/")
	pal = ET.SubElement(root, "palette", attrs)
	pal.text = "\n" + "".join("    " + " ".join("%02x%02x%02x" % c for c in palette[i:i + 16]) + "\n"
				  for i in range(0, 256, 16)) + "  "
	if editor:
		ET.SubElement(root, "editor", {k: str(int(v) if isinstance(v, bool) else v) for k, v in editor.items()})
	for ai, a in enumerate(s.anims):
		ae = ET.SubElement(root, "animation", {
			"index": str(ai), "name": ANIM_NAMES[ai], "frames": str(a.num_frames),
			"loop": str(a.loop_on), "loop-start": str(a.loop_start), "loop-end": str(a.loop_end)})
		for fi, f in enumerate(a.frames[:a.num_frames]):
			fe = ET.SubElement(ae, "frame", {
				"index": str(fi), "width": str(f.w), "height": str(f.h),
				"x-inc": str(f.x_inc), "y-inc": str(f.y_inc), "gun-x": str(f.gun_x), "gun-y": str(f.gun_y),
				"ticks": str(f.ticks), "mask": "copy" if f.mask_copy else "ones"})
			if f.w and f.h:
				fe.text = "\n" + "".join("        " + f.data[y * f.w:(y + 1) * f.w].hex() + "\n"
							  for y in range(f.h)) + "      "
	tree = ET.ElementTree(root)
	ET.indent(tree, space="  ")
	# indent() leaves texts alone: the palette and the rows keep their lines
	tree.write(path, encoding="UTF-8", xml_declaration=True)
	with open(path, "a") as fh:
		fh.write("\n")


def load_xml(path):
	try:
		root = ET.parse(path).getroot()
	except ET.ParseError as e:
		raise ValueError("%s: %s" % (path, e))
	if root.tag != "sprite":
		raise ValueError("%s isn't a sprite (its top element is <%s>)" % (path, root.tag))
	if int(root.get("version", 1)) > XML_VERSION:
		raise ValueError("%s is a newer sprite (version %s) than this spriter reads" % (path, root.get("version")))
	s = Sprite()
	s.name = root.get("name", s.name)
	pal = root.find("palette")
	if pal is not None and (pal.text or "").split():
		cols = [tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) for h in pal.text.split()]
		s.palette = (cols + [(0, 0, 0)] * 256)[:256]
		src = pal.get("source")
		s.palette_source = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(path)), src)) if src else None
	ed = root.find("editor")
	if ed is not None:
		s.editor = dict(ed.attrib)
	for ae in root.findall("animation"):
		ai = int(ae.get("index"))
		if not 0 <= ai < NUM_ANIMS:
			raise ValueError("%s: animation %d (there are %d)" % (path, ai, NUM_ANIMS))
		a = s.anims[ai]
		a.num_frames = max(1, min(MAX_FRAMES, int(ae.get("frames", 1))))
		a.loop_on = int(ae.get("loop", 0))
		a.loop_start = int(ae.get("loop-start", 0))
		a.loop_end = int(ae.get("loop-end", 0))
		for fe in ae.findall("frame"):
			fi = int(fe.get("index"))
			if not 0 <= fi < MAX_FRAMES:
				continue
			f = a.frames[fi]
			f.w, f.h = int(fe.get("width", 0)), int(fe.get("height", 0))
			if not (0 <= f.w <= 4096 and 0 <= f.h <= 4096):	# a .spr may be bigger than the editor's MAX_SIZE
				raise ValueError("%s: %s frame %d is %dx%d" % (path, ANIM_NAMES[ai], fi, f.w, f.h))
			f.x_inc, f.y_inc = int(fe.get("x-inc", 0)), int(fe.get("y-inc", 0))
			f.gun_x, f.gun_y = int(fe.get("gun-x", 0)), int(fe.get("gun-y", 0))
			f.ticks = int(fe.get("ticks", 0))
			f.mask_copy = fe.get("mask") == "copy"
			rows = (fe.text or "").split()
			data = bytearray()
			for r in rows:
				data += bytes.fromhex(r)
			if len(data) != f.w * f.h or any(len(r) != 2 * f.w for r in rows):
				raise ValueError("%s: %s frame %d: its pixels aren't %d rows of %d" % (path, ANIM_NAMES[ai], fi, f.h, f.w))
			f.data = data
	return s
