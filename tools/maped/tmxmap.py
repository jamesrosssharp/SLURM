"""Tiled maps for maped: loading, what's solid, the objects, saving.

What maped reads and changes is kept in Tiled's own terms, so Tiled still
opens the map:

  - The objects: every object layer's. An object is
      the player start  its type (or class) "player" or "john"
      an enemy          its type the name of an enemy XML in the map's
                        enemies folder (JPTA's way: enemies/wombat.xml is
                        type "wombat"), or class "enemy" with a file
                        property "enemy", the XML (maped's own way)
      anything else     kept as it is, and shown with its type (JPTA's
                        coins, hearts, stars and spikes)
    An enemy's feet (its x, y) are a point object's point, or the middle of
    a box object's bottom.
  - a map property "gravity" (int, 1/16 pixels a frame per frame).
  - What's solid, the first of:
      a tile layer called "collision" (or "solid"): a cell is solid where
        it has a tile
      for each tile, the first of:
        an int property "solid_mask" on the tile, in the tile set (the
          .tsx, or the map for an embedded one): its solid 4x4 blocks, bit
          (by * 4 + bx) for the block bx across, by down
        a tileclass.py beside the tile set's image with solid_mask(image,
          t) (JPTA's): the tile's 4x4 blocks, from its pixels, as the game
          has them (gen-assets.py takes "solid_mask" first, too)
        a bool property "solid" on the tile: all solid
  - Ladders: the tiles tileclass.py's LADDERS has, and those with a bool
    property "ladder". A ladder is two tiles wide, as JPTA's are: its left
    tile's number even, its right one's odd.

Saving rewrites only what changed: the object layers that were edited, the
map's properties when the gravity changed, and a .tsx whose solid tiles
changed. The rest of the file is left as it was, byte for byte.
"""
import base64
import gzip
import importlib.util
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from array import array
from xml.sax.saxutils import escape, quoteattr

from PIL import Image

GID_MASK = 0x0fffffff
FLIP_H, FLIP_V, FLIP_D = 0x80000000, 0x40000000, 0x20000000
ENEMY_LAYER = "enemies"
ENEMY_DIR = "enemies"
PLAYER_KINDS = ("player", "john")
COLLISION_LAYERS = ("collision", "solid")
DEFAULT_GRAVITY = 4
FULL = 0xffff			# a mask: every 4x4 block of the tile solid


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


def _num(v):
	"""A coordinate as Tiled writes it: no ".0" on whole numbers."""
	v = round(float(v), 3)
	return str(int(v)) if v == int(v) else repr(v)


def xml_text(el, depth):
	"""An element as Tiled writes it: a space of indent a level, attributes
	in their order, empty elements closed with "/>"."""
	pad = " " * depth
	attrs = "".join(" %s=%s" % (k, quoteattr(v)) for k, v in el.attrib.items())
	kids = list(el)
	text = (el.text or "").strip()
	if not kids and not text:
		return "%s<%s%s/>\n" % (pad, el.tag, attrs)
	if not kids:
		return "%s<%s%s>%s</%s>\n" % (pad, el.tag, attrs, escape(el.text), el.tag)
	return "%s<%s%s>\n%s%s</%s>\n" % (pad, el.tag, attrs, "".join(xml_text(k, depth + 1) for k in kids), pad, el.tag)


def _mirror(mask, flip):
	"""A 4x4 block mask flipped as a tile is (Tiled's flip bits)."""
	def bit(x, y):
		return mask >> (y * 4 + x) & 1
	out = 0
	for y in range(4):
		for x in range(4):
			sx, sy = (y, x) if flip & FLIP_D else (x, y)
			if flip & FLIP_H:
				sx = 3 - sx
			if flip & FLIP_V:
				sy = 3 - sy
			out |= bit(sx, sy) << (y * 4 + x)
	return out


def _load_tileclass(folder):
	"""JPTA's tileclass.py beside a tile set's image, if it's there."""
	path = os.path.join(folder, "tileclass.py")
	if not os.path.exists(path):
		return None
	spec = importlib.util.spec_from_file_location("maped_tileclass_%d" % abs(hash(path)), path)
	mod = importlib.util.module_from_spec(spec)
	try:
		spec.loader.exec_module(mod)
	except Exception as ex:
		raise MapError("%s: %s" % (path, ex))
	return mod if hasattr(mod, "solid_mask") else None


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
			self.raw = Image.open(self.image_path)
			self.raw.load()
		except OSError as ex:
			raise MapError("the tile set's image %s: %s" % (self.image_path, ex))
		im = self.raw.convert("RGBA")
		trans = img.get("trans")
		if trans:
			key = tuple(int(trans.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
			im.putdata([(r, g, b, 0) if (r, g, b) == key else (r, g, b, a) for r, g, b, a in im.getdata()])
		self.image = im
		self.columns = int(ts.get("columns") or max(1, (im.width - 2 * self.margin + self.spacing) // (self.tw + self.spacing)))
		self.count = int(ts.get("tilecount") or self.columns * ((im.height - 2 * self.margin + self.spacing) // (self.th + self.spacing)))
		self.solid = set()		# tiles with "solid" true
		self.masks = {}			# tile -> its "solid_mask"
		for t in ts.findall("tile"):
			props = _props(t)
			if props.get("solid", "").lower() == "true":
				self.solid.add(int(t.get("id")))
			if props.get("solid_mask", "").strip():
				try:
					self.masks[int(t.get("id"))] = int(props["solid_mask"], 0) & FULL
				except ValueError:
					raise MapError("the tile set %s: tile %s's solid_mask %r isn't a number"
						       % (self.name, t.get("id"), props["solid_mask"]))
		self.tileclass = _load_tileclass(os.path.dirname(self.image_path))
		self.ladders = {int(t.get("id")) for t in ts.findall("tile") if _props(t).get("ladder", "").lower() == "true"}
		if self.tileclass is not None:
			self.ladders |= set(getattr(self.tileclass, "LADDERS", ()))
		self._masks = {}
		self.dirty = False
		self._tiles = {}

	@property
	def editable(self):
		"""Whether which tiles are solid is its own (the "solid" properties):
		to guess, or clear"""
		return self.tileclass is None

	def tile(self, local):
		"""A tile's pixels (PIL, RGBA)"""
		if local not in self._tiles:
			x = self.margin + (local % self.columns) * (self.tw + self.spacing)
			y = self.margin + (local // self.columns) * (self.th + self.spacing)
			self._tiles[local] = self.image.crop((x, y, x + self.tw, y + self.th))
		return self._tiles[local]

	def base_mask(self, local):
		"""A tile's solid 4x4 blocks, but for its "solid_mask": from
		tileclass.py, or its "solid" property"""
		if self.tileclass is not None:
			if local not in self._masks:
				self._masks[local] = self.tileclass.solid_mask(self.raw, local) & FULL
			return self._masks[local]
		return FULL if local in self.solid else 0

	def mask(self, local):
		"""A tile's solid 4x4 blocks: bit (by * 4 + bx)"""
		m = self.masks.get(local)
		return self.base_mask(local) if m is None else m

	def mask_source(self, local):
		if local in self.masks:
			return "its solid_mask"
		if self.tileclass is not None:
			return "tileclass.py"
		return "its solid property" if local in self.solid else "open"

	def set_mask(self, local, m):
		"""A tile's solid blocks, kept as little as says it: no solid_mask
		where tileclass.py (or the solid property, all or none) says the same"""
		m &= FULL
		before = (local in self.solid, self.masks.get(local))
		self.masks.pop(local, None)
		if self.tileclass is None:
			(self.solid.add if m == FULL else self.solid.discard)(local)
		if m != self.base_mask(local):
			self.masks[local] = m
		if (local in self.solid, self.masks.get(local)) != before:
			self.dirty = True

	def reset_mask(self, local):
		"""Back to what tileclass.py (or its solid property) says"""
		if self.masks.pop(local, None) is not None:
			self.dirty = True

	def set_solid(self, local, on):
		if (local in self.solid) != on:
			(self.solid.add if on else self.solid.discard)(local)
			self.dirty = True

	def guess_solid(self):
		"""Solid where at least half the pixels aren't sky blue, dark or
		see-through (JPTA's rule for sky and caves). Any solid_masks go."""
		self.solid = set()
		self.masks = {}
		for t in range(self.count):
			n = 0
			for r, g, b, a in self.tile(t).getdata():
				if a >= 128 and not ((b > r + 60 and b > g + 60) or r + g + b < 100):
					n += 1
			if n * 2 >= self.tw * self.th:
				self.solid.add(t)
		self.dirty = True

	def write_solid(self):
		"""Into the tile set's element: a "solid" property on each solid
		tile, and a "solid_mask" on each that has its own."""
		ts = self.el
		have = {int(t.get("id")): t for t in ts.findall("tile")}
		for tid, t in have.items():
			p = t.find("properties")
			if p is not None:
				for q in p.findall("property"):
					if q.get("name") in ("solid", "solid_mask"):
						p.remove(q)
				if not len(p):
					t.remove(p)
			if tid not in self.solid and tid not in self.masks and not len(t) and set(t.attrib) <= {"id"}:
				ts.remove(t)
		for tid in sorted(self.solid | set(self.masks)):
			t = have.get(tid)
			if t is None or t not in list(ts):
				t = ET.Element("tile", {"id": str(tid)})
				# after the image, and in id order among the tiles
				later = [x for x in ts.findall("tile") if int(x.get("id")) > tid]
				idx = list(ts).index(later[0]) if later else len(ts)
				ts.insert(idx, t)
			if tid in self.solid:
				_set_prop(t, "solid", "bool", "true")
			if tid in self.masks:
				_set_prop(t, "solid_mask", "int", self.masks[tid])


class MapObject:
	"""A Tiled object, and the element it's saved as."""

	def __init__(self, layer, el):
		self.layer = layer
		self.el = el

	@property
	def kind(self):
		return self.el.get("class") or self.el.get("type") or ""

	@property
	def name(self):
		return self.el.get("name", "")

	@property
	def oid(self):
		return int(self.el.get("id")) if self.el.get("id") else None

	@property
	def point(self):
		return self.el.find("point") is not None

	@property
	def x(self):
		return float(self.el.get("x", 0))

	@property
	def y(self):
		return float(self.el.get("y", 0))

	@property
	def w(self):
		return float(self.el.get("width", 0))

	@property
	def h(self):
		return float(self.el.get("height", 0))

	def props(self):
		return _props(self.el)

	def feet(self):
		"""Pixels: a point object's point, or the middle of a box's bottom"""
		if self.point or (not self.w and not self.h):
			return int(round(self.x)), int(round(self.y))
		return int(round(self.x + self.w / 2)), int(round(self.y + self.h))

	def box(self):
		"""Pixels: (l, t, r, b), r and b exclusive; None for a point"""
		if self.point or (not self.w and not self.h):
			return None
		return (self.x, self.y, self.x + self.w, self.y + self.h)

	def move_by(self, dx, dy):
		if dx:
			self.el.set("x", _num(self.x + dx))
		if dy:
			self.el.set("y", _num(self.y + dy))
		self.layer.dirty = True


class ObjectLayer:
	def __init__(self, el, index):
		self.el = el
		self.index = index		# which objectgroup of the map's text it is (None: new)
		self.dirty = False
		self.objects = [MapObject(self, o) for o in el.findall("object")]

	@property
	def name(self):
		return self.el.get("name", "")


class TmxMap:
	def __init__(self, path):
		self.path = os.path.abspath(path)
		try:
			with open(self.path, encoding="utf-8") as f:
				self.text = f.read()
			root = self.root = ET.fromstring(self.text)
		except (OSError, ET.ParseError) as ex:
			raise MapError(str(ex))
		if root.tag != "map":
			raise MapError("%s isn't a Tiled map" % path)
		if root.get("orientation", "orthogonal") != "orthogonal":
			raise MapError("only orthogonal maps")
		if root.get("infinite") == "1":
			raise MapError("infinite maps aren't supported: turn it off in Tiled (Map > Map Properties)")
		self.w, self.h = int(root.get("width")), int(root.get("height"))
		self.tw, self.th = int(root.get("tilewidth")), int(root.get("tileheight"))
		base = self.base = os.path.dirname(self.path)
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
		self.gravity_saved = self.gravity
		# every objectgroup in the text, in order (some may be a tile's,
		# in an embedded tile set): the map's layers are among them
		groups = list(root.iter("objectgroup"))
		tile_groups = {id(g) for ts in root.findall("tileset") for t in ts.findall("tile") for g in t.findall("objectgroup")}
		self.object_layers = [ObjectLayer(g, i) for i, g in enumerate(groups) if id(g) not in tile_groups]
		self._masks = None
		self.dirty_props = False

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

	# ------------------------------------------------------------ objects

	@property
	def objects(self):
		return [o for l in self.object_layers for o in l.objects]

	def enemy_xml(self, o):
		"""The XML of the enemy an object is, or None"""
		f = o.props().get("enemy")
		if f:
			return os.path.normpath(os.path.join(self.base, f))
		if o.kind and o.kind not in PLAYER_KINDS:
			p = os.path.join(self.base, ENEMY_DIR, o.kind + ".xml")
			if os.path.exists(p):
				return os.path.normpath(p)
		return None

	def role(self, o):
		"""'player', 'enemy' or 'item'"""
		if o.kind.lower() in PLAYER_KINDS:
			return "player"
		if o.kind == "enemy" or self.enemy_xml(o):
			return "enemy"
		return "item"

	def player(self):
		return next((o for o in self.objects if self.role(o) == "player"), None)

	def named_enemies(self):
		"""Whether enemies are objects typed with their names (JPTA's way)"""
		return os.path.isdir(os.path.join(self.base, ENEMY_DIR))

	def _attr(self, layer):
		"""'type' or 'class', as the layer's objects (or the map's version) have it"""
		for o in layer.objects if layer else ():
			if o.el.get("class") is not None:
				return "class"
			if o.el.get("type") is not None:
				return "type"
		return "class" if _version(self.root.get("version")) >= (1, 9) else "type"

	def _layer(self, name=None, like=None):
		"""The layer to put an object in: where most objects like it are, or
		the one called name, made if it isn't there."""
		if like is not None:
			best = max(self.object_layers, key=lambda l: sum(1 for o in l.objects if like(o)), default=None)
			if best is not None and any(like(o) for o in best.objects):
				return best
		for l in self.object_layers:
			if l.name == (name or ENEMY_LAYER):
				return l
		nid = int(self.root.get("nextlayerid", 1))
		el = ET.SubElement(self.root, "objectgroup", {"id": str(nid), "name": name or ENEMY_LAYER})
		self.root.set("nextlayerid", str(nid + 1))
		self.dirty_props = True
		layer = ObjectLayer(el, None)
		self.object_layers.append(layer)
		return layer

	def _new_id(self):
		n = int(self.root.get("nextobjectid", 1))
		n = max([n] + [o.oid + 1 for o in self.objects if o.oid])
		self.root.set("nextobjectid", str(n + 1))
		self.dirty_props = True
		return n

	def add_object(self, layer, attrs, kind, point=False, props=None):
		el = ET.Element("object", {"id": str(self._new_id())})
		el.set(self._attr(layer), kind)
		for k, v in attrs.items():
			el.set(k, _num(v) if k in ("x", "y", "width", "height") else v)
		for k, (typ, v) in (props or {}).items():
			_set_prop(el, k, typ, v, first=False)
		if point:
			ET.SubElement(el, "point")
		layer.el.append(el)
		o = MapObject(layer, el)
		layer.objects.append(o)
		layer.dirty = True
		return o

	def add_enemy(self, xml, name, fx, fy, w, h):
		"""An enemy with its feet at fx, fy: typed with its name if its XML
		is in the map's enemies folder as name.xml, a box its sprite's size;
		else class "enemy", a point, with the XML in a file property."""
		xml = os.path.abspath(xml)
		if os.path.normpath(os.path.join(self.base, ENEMY_DIR, name + ".xml")) == os.path.normpath(xml):
			layer = self._layer(like=lambda o: self.role(o) == "enemy")
			return self.add_object(layer, {"x": fx - w // 2, "y": fy - h, "width": w, "height": h}, name)
		rel = os.path.relpath(xml, self.base)
		if rel.startswith(os.path.join("..", "..", "..")):
			rel = xml		# far away: where it is
		layer = self._layer(ENEMY_LAYER)
		return self.add_object(layer, {"name": name, "x": fx, "y": fy}, "enemy", point=True,
				       props={"enemy": ("file", rel.replace(os.sep, "/"))})

	def add_like(self, model, x, y):
		"""Another object like model (its type, size and layer), its top left at x, y"""
		attrs = {"x": x, "y": y}
		if not model.point:
			attrs["width"], attrs["height"] = model.w, model.h
		return self.add_object(model.layer, attrs, model.kind, point=model.point)

	def set_player(self, fx, fy):
		"""Where the player starts: its object moved, or a new one"""
		p = self.player()
		if p is not None:
			px, py = p.feet()
			p.move_by(fx - px, fy - py)
			return p
		layer = self._layer(like=lambda o: self.role(o) == "enemy")
		return self.add_object(layer, {"x": fx, "y": fy}, "player", point=True)

	def remove_object(self, o):
		o.layer.el.remove(o.el)
		o.layer.objects.remove(o)
		o.layer.dirty = True

	# ------------------------------------------------------------ solid

	def masks(self):
		"""Each cell's solid 4x4 blocks"""
		if self._masks is None:
			grid = array("H", bytes(2 * self.w * self.h))
			if self.collision is not None:
				for i, g in enumerate(self.collision):
					if g & GID_MASK:
						grid[i] = FULL
			else:
				cache = {}
				for _, gids, _ in self.layers:
					for i, g in enumerate(gids):
						if not g & GID_MASK:
							continue
						m = cache.get(g)
						if m is None:
							ts, local = self.tileset_of(g)
							m = ts.mask(local) if ts else 0
							if g & (FLIP_H | FLIP_V | FLIP_D):
								m = _mirror(m, g)
							cache[g] = m
						grid[i] |= m
			self._masks = grid
		return self._masks

	def solids_changed(self):
		self._masks = None

	def mask(self, tx, ty):
		if tx < 0 or tx >= self.w:
			return FULL		# the sides of the map are walls
		if ty < 0 or ty >= self.h:
			return 0		# open above and below
		return self.masks()[ty * self.w + tx]

	def solid(self, tx, ty):
		return bool(self.mask(tx, ty))

	def solid_px(self, x0, y0, x1, y1):
		"""Is any of the box x0-x1, y0-y1 (pixels, inclusive) solid? One test
		a 4x4 block, at each block's top left corner, as JPTA's solid():
		outside the map is solid, but for above it."""
		if x0 < 0 or x1 >= self.px_w or y1 >= self.px_h:
			return True
		y0 = max(y0, 0)
		if y1 < y0:
			return False
		bw, bh = max(1, self.tw // 4), max(1, self.th // 4)
		y = y0 - y0 % bh
		while y <= y1:
			ty = y // self.th
			x = x0 - x0 % bw
			while x <= x1:
				tx = x // self.tw
				m = self.masks()[ty * self.w + tx]
				if m and m >> ((y % self.th) * 4 // self.th * 4 + (x % self.tw) * 4 // self.tw) & 1:
					return True
				x += bw
			y += bh
		return False

	def ladder_at(self, px, py):
		"""The ladder tile at pixel px, py: its number in its tile set (the
		left one even), or None"""
		if px < 0 or py < 0 or px >= self.px_w or py >= self.px_h:
			return None
		i = (py // self.th) * self.w + px // self.tw
		for _, gids, _ in reversed(self.layers):
			g = gids[i]
			if g & GID_MASK:
				ts, local = self.tileset_of(g)
				if ts and local in ts.ladders:
					return local
		return None

	def rects(self, l, t, r, b):
		"""The solid 4x4 blocks overlapping a box (pixels, right and bottom
		exclusive): enemyhost's world."""
		out = []
		bw, bh = self.tw / 4, self.th / 4
		for ty in range(int(t) // self.th, (int(b) - 1) // self.th + 1):
			for tx in range(int(l) // self.tw, (int(r) - 1) // self.tw + 1):
				m = self.mask(tx, ty)
				if not m:
					continue
				x0, y0 = tx * self.tw, ty * self.th
				if m == FULL:
					out.append((x0, y0, x0 + self.tw, y0 + self.th))
					continue
				for by in range(4):
					for bx in range(4):
						if m >> (by * 4 + bx) & 1:
							rl, rt = int(x0 + bx * bw), int(y0 + by * bh)
							rr, rb = int(x0 + (bx + 1) * bw), int(y0 + (by + 1) * bh)
							if rl < r and rr > l and rt < b and rb > t:
								out.append((rl, rt, rr, rb))
		return out

	def collision_source(self):
		if self.collision is not None:
			return "the collision layer"
		tc = [t for t in self.tilesets if t.tileclass is not None]
		if tc:
			return "tileclass.py (%s)" % os.path.dirname(tc[0].image_path)
		return "the tile set's solid tiles"

	def solid_editable(self):
		"""Whether the tiles' solid blocks can be changed: not with a
		collision layer"""
		return self.collision is None

	def guessable(self):
		"""Whether which tiles are solid is the tile sets' own, to guess"""
		return self.collision is None and all(t.editable for t in self.tilesets)

	# ------------------------------------------------------------ saving

	def dirty(self):
		return (self.dirty_props or self.gravity != self.gravity_saved or
			any(l.dirty for l in self.object_layers) or any(t.dirty for t in self.tilesets))

	def save(self, path=None):
		"""Write the map and any tile set whose solid tiles changed. Only
		what changed is rewritten. Returns the files written."""
		path = os.path.abspath(path or self.path)
		text = self.text
		root = self.root

		# the object layers that changed, each where it was in the text
		spans = [m.span() for m in re.finditer(r"<objectgroup\b[^>]*?/>|<objectgroup\b.*?</objectgroup>", text, re.S)]
		edits = []
		for layer in self.object_layers:
			if layer.dirty and layer.index is not None:
				s, e = spans[layer.index]
				ls = text.rfind("\n", 0, s) + 1
				depth = s - ls
				edits.append((ls, e + (1 if text[e:e + 1] == "\n" else 0), xml_text(layer.el, depth)))
		new = [l for l in self.object_layers if l.index is None]
		if new:
			end = text.rindex("</map>")
			edits.append((end, end, "".join(xml_text(l.el, 1) for l in new)))

		# the map's start tag (nextobjectid, nextlayerid) and properties
		if self.dirty_props or self.gravity != self.gravity_saved:
			if self.gravity != self.gravity_saved or "gravity" in _props(root):
				_set_prop(root, "gravity", "int", self.gravity)
			m = re.search(r"<map\b[^>]*>", text)
			tag = m.group(0)
			for k in ("nextobjectid", "nextlayerid"):
				if root.get(k) is not None:
					if re.search(r'\b%s="\d+"' % k, tag):
						tag = re.sub(r'\b%s="\d+"' % k, '%s="%s"' % (k, root.get(k)), tag)
					else:
						tag = tag[:-1] + ' %s="%s">' % (k, root.get(k))
			edits.append((m.start(), m.end(), tag))
			p = root.find("properties")
			if p is not None:
				after = m.end()
				pm = re.compile(r"\s*<properties>.*?</properties>\n?", re.S).match(text, after)
				block = xml_text(p, 1)
				if pm:
					edits.append((after, pm.end() - (1 if pm.group(0).endswith("\n") else 0), "\n" + block.rstrip("\n")))
				else:
					edits.append((after, after, "\n" + block.rstrip("\n")))

		# tile sets in the map whose solid tiles changed
		ts_spans = [m.span() for m in re.finditer(r"<tileset\b[^>]*?/>|<tileset\b.*?</tileset>", text, re.S)]
		for el, (s, e) in zip(root.findall("tileset"), ts_spans):
			ts = next((t for t in self.tilesets if t.el is el and t.tree is None and t.dirty), None)
			if ts:
				ts.write_solid()
				ls = text.rfind("\n", 0, s) + 1
				edits.append((ls, e + (1 if text[e:e + 1] == "\n" else 0), xml_text(el, s - ls)))

		for s, e, t in sorted(edits, key=lambda x: x[0], reverse=True):
			text = text[:s] + t + text[e:]
		written = []
		for ts in self.tilesets:
			if ts.dirty:
				if ts.tree is not None:
					ts.write_solid()
					with open(ts.path, "w", encoding="utf-8") as f:
						f.write('<?xml version="1.0" encoding="UTF-8"?>\n' + xml_text(ts.el, 0))
					written.append(ts.path)
				ts.dirty = False
		with open(path, "w", encoding="utf-8") as f:
			f.write(text)
		written.insert(0, path)
		# what's saved is now what's in the text: the object layers are
		# where they are in it
		self.text = text
		self.path, self.base = path, os.path.dirname(path)
		groups = list(root.iter("objectgroup"))
		for layer in self.object_layers:
			layer.index = next(i for i, g in enumerate(groups) if g is layer.el)
			layer.dirty = False
		self.dirty_props = False
		self.gravity_saved = self.gravity
		return written
