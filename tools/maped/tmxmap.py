"""Tiled maps for maped: loading, drawing, what's solid, and where the
enemies are.

What maped adds to a map is kept in Tiled's own terms, so Tiled still
opens it (and tmx2bg.py, which reads only the tile layers, doesn't see it):

  - an object layer called "enemies": a point object for each enemy, its
    class "enemy" and a file property "enemy", the enemyed XML; and one
    of class "player", where the player starts. A point is the enemy's x
    and y: the middle of its feet.
  - a map property "gravity" (int, 1/16 pixels a frame per frame).
  - a bool property "solid" on the solid tiles of the tile set (in the
    .tsx, or the map for an embedded tile set). A tile layer called
    "collision" (or "solid"), if there is one, is used instead: a cell is
    solid where it has a tile.
"""
import base64
import gzip
import os
import struct
import xml.etree.ElementTree as ET
import zlib

from PIL import Image

GID_MASK = 0x0fffffff
FLIP_H, FLIP_V, FLIP_D = 0x80000000, 0x40000000, 0x20000000
ENEMY_LAYER = "enemies"
COLLISION_LAYERS = ("collision", "solid")
DEFAULT_GRAVITY = 4


class MapError(Exception):
	pass


def _version(s):
	try:
		return tuple(int(v) for v in (s or "0").split("."))
	except ValueError:
		return (0,)


def _props(el):
	out = {}
	p = el.find("properties")
	if p is not None:
		for q in p.findall("property"):
			out[q.get("name")] = q.get("value", q.text or "")
	return out


def _set_prop(el, name, typ, value, first=True):
	p = el.find("properties")
	if p is None:
		p = ET.Element("properties")
		if first:
			el.insert(0, p)
		else:
			el.append(p)
	for q in p.findall("property"):
		if q.get("name") == name:
			q.set("value", str(value))
			if typ:
				q.set("type", typ)
			return
	attrs = {"name": name}
	if typ:
		attrs["type"] = typ
	attrs["value"] = str(value)
	ET.SubElement(p, "property", attrs)


def _write(tree, path):
	tree.write(path, encoding="UTF-8", xml_declaration=True)
	with open(path, "a") as f:
		f.write("\n")


class Tileset:
	def __init__(self, firstgid, el, base):
		self.firstgid = firstgid
		self.path = None		# the .tsx, or None when it's in the map
		self.tree = None
		if el.get("source"):
			self.path = os.path.normpath(os.path.join(base, el.get("source")))
			try:
				self.tree = ET.parse(self.path)
			except (OSError, ET.ParseError) as ex:
				raise MapError("the tile set %s: %s" % (self.path, ex))
			self.el = self.tree.getroot()
			base = os.path.dirname(self.path)
		else:
			self.el = el
		ts = self.el
		self.name = ts.get("name", "")
		self.tw, self.th = int(ts.get("tilewidth")), int(ts.get("tileheight"))
		self.spacing, self.margin = int(ts.get("spacing", 0)), int(ts.get("margin", 0))
		img = ts.find("image")
		if img is None:
			raise MapError("the tile set %s is a collection of images: maped needs one image" % self.name)
		self.image_path = os.path.normpath(os.path.join(base, img.get("source")))
		try:
			im = Image.open(self.image_path)
		except OSError as ex:
			raise MapError("the tile set's image %s: %s" % (self.image_path, ex))
		trans = img.get("trans")
		im = im.convert("RGBA")
		if trans:
			key = tuple(int(trans.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
			px = [(r, g, b, 0) if (r, g, b) == key else (r, g, b, a) for r, g, b, a in im.getdata()]
			im.putdata(px)
		self.image = im
		self.columns = int(ts.get("columns") or max(1, (im.width - 2 * self.margin + self.spacing) // (self.tw + self.spacing)))
		self.count = int(ts.get("tilecount") or self.columns * ((im.height - 2 * self.margin + self.spacing) // (self.th + self.spacing)))
		self.solid = set()
		for t in ts.findall("tile"):
			if _props(t).get("solid", "").lower() == "true":
				self.solid.add(int(t.get("id")))
		self.dirty = False
		self._tiles = {}

	def tile(self, local):
		if local not in self._tiles:
			x = self.margin + (local % self.columns) * (self.tw + self.spacing)
			y = self.margin + (local // self.columns) * (self.th + self.spacing)
			self._tiles[local] = self.image.crop((x, y, x + self.tw, y + self.th))
		return self._tiles[local]

	def set_solid(self, local, on):
		if (local in self.solid) != on:
			(self.solid.add if on else self.solid.discard)(local)
			self.dirty = True

	def guess_solid(self):
		"""Solid where at least half the pixels aren't sky blue, dark or
		see-through (as JPTA's gen-assets.py tells sky and caves)."""
		self.solid = set()
		for t in range(self.count):
			im = self.tile(t)
			n = 0
			for r, g, b, a in im.getdata():
				if a >= 128 and not ((b > r + 60 and b > g + 60) or r + g + b < 100):
					n += 1
			if n * 2 >= self.tw * self.th:
				self.solid.add(t)
		self.dirty = True

	def write_solid(self):
		"""Into the tile set's element: a "solid" property on each solid tile."""
		ts = self.el
		have = {int(t.get("id")): t for t in ts.findall("tile")}
		for tid, t in have.items():
			p = t.find("properties")
			if p is not None:
				for q in p.findall("property"):
					if q.get("name") == "solid":
						p.remove(q)
				if not len(p):
					t.remove(p)
			if tid not in self.solid and not len(t) and set(t.attrib) <= {"id"}:
				ts.remove(t)
		for tid in sorted(self.solid):
			t = have.get(tid)
			if t is None or t not in list(ts):
				t = ET.Element("tile", {"id": str(tid)})
				# after the image, and in id order among the tiles
				later = [x for x in ts.findall("tile") if int(x.get("id")) > tid]
				idx = list(ts).index(later[0]) if later else len(ts)
				ts.insert(idx, t)
			_set_prop(t, "solid", "bool", "true")


class Spawn:
	def __init__(self, kind, x, y, xml=None, name="", oid=None):
		self.kind = kind		# "enemy" or "player"
		self.x, self.y = x, y		# pixels: the middle of its feet
		self.xml = xml			# the enemy's XML, absolute
		self.name = name
		self.oid = oid			# the Tiled object's id


class TmxMap:
	def __init__(self, path):
		self.path = os.path.abspath(path)
		try:
			self.tree = ET.parse(self.path)
		except (OSError, ET.ParseError) as ex:
			raise MapError(str(ex))
		root = self.root = self.tree.getroot()
		if root.tag != "map":
			raise MapError("%s isn't a Tiled map" % path)
		if root.get("orientation", "orthogonal") != "orthogonal":
			raise MapError("only orthogonal maps")
		if root.get("infinite") == "1":
			raise MapError("infinite maps aren't supported: turn it off in Tiled (Map > Map Properties)")
		self.w, self.h = int(root.get("width")), int(root.get("height"))
		self.tw, self.th = int(root.get("tilewidth")), int(root.get("tileheight"))
		base = os.path.dirname(self.path)
		self.tilesets = [Tileset(int(t.get("firstgid")), t, base) for t in root.findall("tileset")]
		self.tilesets.sort(key=lambda t: t.firstgid)
		self.layers = []		# (name, gids, visible)
		self.collision = None		# gids of a collision layer
		for el in root.iter("layer"):
			gids = self._read_layer(el)
			name = el.get("name", "")
			if name.lower() in COLLISION_LAYERS:
				self.collision = gids
			else:
				self.layers.append((name, gids, el.get("visible", "1") != "0"))
		self.gravity = int(_props(root).get("gravity", DEFAULT_GRAVITY))
		self.spawns = []
		for og in root.iter("objectgroup"):
			if og.get("name") != ENEMY_LAYER:
				continue
			for o in og.findall("object"):
				kind = o.get("class") or o.get("type") or "enemy"
				xml = _props(o).get("enemy")
				x, y = float(o.get("x", 0)), float(o.get("y", 0))
				if o.find("point") is None:		# a box: its bottom middle
					x += float(o.get("width", 0)) / 2
					y += float(o.get("height", 0))
				self.spawns.append(Spawn(kind, int(round(x)), int(round(y)),
							 os.path.normpath(os.path.join(base, xml)) if xml else None,
							 o.get("name", ""), int(o.get("id")) if o.get("id") else None))
		self._solid_grid = None

	@property
	def px_w(self):
		return self.w * self.tw

	@property
	def px_h(self):
		return self.h * self.th

	def _read_layer(self, el):
		name = el.get("name", "")
		data = el.find("data")
		if data is None:
			raise MapError("layer '%s' has no data" % name)
		if data.find("chunk") is not None:
			raise MapError("layer '%s' is in chunks (an infinite map)" % name)
		enc, comp = data.get("encoding"), data.get("compression")
		if enc == "csv":
			gids = [int(v) for v in (data.text or "").replace("\n", "").split(",") if v.strip()]
		elif enc == "base64":
			raw = base64.b64decode((data.text or "").strip())
			if comp == "zlib":
				raw = zlib.decompress(raw)
			elif comp == "gzip":
				raw = gzip.decompress(raw)
			elif comp:
				raise MapError("layer '%s': %s compression isn't supported: save it as CSV" % (name, comp))
			gids = list(struct.unpack("<%dI" % (len(raw) // 4), raw))
		elif enc is None:
			gids = [int(t.get("gid", 0)) for t in data.findall("tile")]
		else:
			raise MapError("layer '%s': unknown encoding %s" % (name, enc))
		if len(gids) != self.w * self.h:
			raise MapError("layer '%s' has %d tiles, not %d" % (name, len(gids), self.w * self.h))
		return gids

	def tileset_of(self, gid):
		gid &= GID_MASK
		if not gid:
			return None, 0
		ts = None
		for t in self.tilesets:
			if t.firstgid <= gid:
				ts = t
		return (ts, gid - ts.firstgid) if ts else (None, 0)

	def top_tile(self, tx, ty):
		"""The topmost tile at a cell: (tileset, local id), or (None, 0)."""
		for _, gids, _ in reversed(self.layers):
			g = gids[ty * self.w + tx]
			if g & GID_MASK:
				return self.tileset_of(g)
		return None, 0

	# ------------------------------------------------------------ solid

	def solid_grid(self):
		if self._solid_grid is None:
			grid = bytearray(self.w * self.h)
			if self.collision is not None:
				for i, g in enumerate(self.collision):
					grid[i] = 1 if g & GID_MASK else 0
			else:
				for _, gids, _ in self.layers:
					for i, g in enumerate(gids):
						if g and not grid[i]:
							ts, local = self.tileset_of(g)
							if ts and local in ts.solid:
								grid[i] = 1
			self._solid_grid = grid
		return self._solid_grid

	def solids_changed(self):
		self._solid_grid = None

	def solid(self, tx, ty):
		if tx < 0 or tx >= self.w:
			return True		# the sides of the map are walls
		if ty < 0 or ty >= self.h:
			return False		# open above and below
		return bool(self.solid_grid()[ty * self.w + tx])

	def rects(self, l, t, r, b):
		"""The solid tiles overlapping a box (pixels, right and bottom
		exclusive): enemyhost's world."""
		out = []
		for ty in range(t // self.th, (b - 1) // self.th + 1):
			for tx in range(l // self.tw, (r - 1) // self.tw + 1):
				if self.solid(tx, ty):
					out.append((tx * self.tw, ty * self.th, (tx + 1) * self.tw, (ty + 1) * self.th))
		return out

	# ------------------------------------------------------------ drawing

	def render(self):
		"""The visible tile layers, as an RGBA image."""
		im = Image.new("RGBA", (self.px_w, self.px_h), (0, 0, 0, 255))
		bg = self.root.get("backgroundcolor")
		if bg:
			c = bg.lstrip("#")
			c = c[-6:]
			im.paste(tuple(int(c[i:i + 2], 16) for i in (0, 2, 4)) + (255,), (0, 0, self.px_w, self.px_h))
		cache = {}
		for _, gids, visible in self.layers:
			if not visible:
				continue
			for i, g in enumerate(gids):
				if not g & GID_MASK:
					continue
				if g not in cache:
					ts, local = self.tileset_of(g)
					if not ts:
						cache[g] = None
						continue
					t = ts.tile(local)
					if g & FLIP_D:
						t = t.transpose(Image.TRANSPOSE)
					if g & FLIP_H:
						t = t.transpose(Image.FLIP_LEFT_RIGHT)
					if g & FLIP_V:
						t = t.transpose(Image.FLIP_TOP_BOTTOM)
					cache[g] = t
				t = cache[g]
				if t is None:
					continue
				x, y = (i % self.w) * self.tw, (i // self.w) * self.th + self.th - t.height
				im.alpha_composite(t, (x, y))
		return im

	def solid_overlay(self, colour=(255, 40, 40, 90)):
		im = Image.new("RGBA", (self.px_w, self.px_h), (0, 0, 0, 0))
		grid = self.solid_grid()
		block = Image.new("RGBA", (self.tw, self.th), colour)
		for i, s in enumerate(grid):
			if s:
				im.paste(block, ((i % self.w) * self.tw, (i // self.w) * self.th))
		return im

	# ------------------------------------------------------------ saving

	def save(self, path=None):
		"""Write the map (with the enemies and gravity) and any tile set
		whose solid tiles changed. Returns the files written."""
		path = os.path.abspath(path or self.path)
		base = os.path.dirname(path)
		root = self.root
		_set_prop(root, "gravity", "int", self.gravity)
		# Tiled wants the map's properties before its tile sets
		p = root.find("properties")
		root.remove(p)
		root.insert(0, p)

		og = next((o for o in root.findall("objectgroup") if o.get("name") == ENEMY_LAYER), None)
		next_layer = int(root.get("nextlayerid", 1))
		if og is None:
			og = ET.SubElement(root, "objectgroup", {"id": str(next_layer), "name": ENEMY_LAYER})
			root.set("nextlayerid", str(next_layer + 1))
		for o in og.findall("object"):
			og.remove(o)
		next_obj = int(root.get("nextobjectid", 1))
		used = {s.oid for s in self.spawns if s.oid}
		next_obj = max([next_obj] + [i + 1 for i in used])
		cls = "class" if _version(root.get("version")) >= (1, 9) else "type"
		for s in self.spawns:
			if not s.oid:
				s.oid = next_obj
				next_obj += 1
			attrs = {"id": str(s.oid)}
			if s.name:
				attrs["name"] = s.name
			attrs[cls] = s.kind
			attrs["x"], attrs["y"] = str(s.x), str(s.y)
			o = ET.SubElement(og, "object", attrs)
			if s.xml:
				rel = os.path.relpath(s.xml, base)
				if rel.startswith(os.path.join("..", "..", "..")):
					rel = s.xml		# far away: where it is
				_set_prop(o, "enemy", "file", rel.replace(os.sep, "/"), first=False)
			ET.SubElement(o, "point")
		root.set("nextobjectid", str(next_obj))

		written = []
		for ts in self.tilesets:
			if ts.dirty:
				ts.write_solid()
				if ts.tree is not None:
					ET.indent(ts.tree, space=" ")
					_write(ts.tree, ts.path)
					written.append(ts.path)
				ts.dirty = False
		ET.indent(self.tree, space=" ")
		_write(self.tree, path)
		written.insert(0, path)
		self.path = path
		return written
