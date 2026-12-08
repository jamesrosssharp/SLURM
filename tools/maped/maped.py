#!/usr/bin/env python3
"""maped: a level editor. Load a Tiled map, add enemies made with enemyed
(their XML), put them in the level, and try it: a player runs and jumps
about with the enemies, each running its compiled scripts in the virtual
slurm16, as the game will.

	python3 maped.py [level.tmx] [enemy.xml ...]

Needs PySide6 and Pillow. The map, its objects and what's solid are read
and saved by tmxmap.py, which says how they're kept.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "spriter"))
sys.path.insert(0, os.path.join(HERE, "..", "enemyed"))

try:
	from PySide6.QtCore import QFileSystemWatcher, QPoint, QRectF, QSize, Qt, QTimer
	from PySide6.QtGui import (QAction, QActionGroup, QBrush, QColor, QFont, QFontDatabase, QIcon, QImage,
				   QKeySequence, QPainter, QPen, QPixmap)
	from PySide6.QtWidgets import (QAbstractScrollArea, QApplication, QCheckBox, QComboBox, QDockWidget,
				       QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
				       QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
				       QScrollArea, QSizePolicy, QSpinBox, QToolBar, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)
except ImportError:
	sys.exit("maped needs PySide6: pip install PySide6")

from PIL import Image, ImageDraw

import enemyhost
import enemyxml
import scriptc
import sprfile as sf
import tmxmap

FRAME_S = 1 / 60
CHUNK = 16			# tiles a side of the map's drawing cache
CACHE_CHUNKS = 300

# The player in the simulation is John, as JPTA's game moves him (kakadu.c's
# update_john(), jpta.h): 1/16 pixels a frame, his sprite's top left
JOHN_W, JOHN_H = 33, 43		# his sprite
HB_L, HB_R, HB_T, HB_B = 8, 24, 12, JOHN_H	# his box in it (right and bottom exclusive)
MAX_SPEED, DUCK_SPEED, ACCEL = 32, 16, 4
STEP_UP = 4			# the highest bump he walks over
JOHN_GRAVITY, MAX_FALL = 5, 80
CLIMB_SPEED = 16
JUMP_SPEED, JUMP_CUT = 116, 32	# letting go of B early: rise no faster than JUMP_CUT
STOMP_BOUNCE, KNOCK, HURT_TIME = 80, 48, 90
SHOT_SPEED, SHOT_LIFE, MAX_SHOTS, SHOT_GAP = 64, 45, 3, 12	# his 10% GST ray
NEAR = 48			# pixels off the view that enemies still move, if they sleep off screen
# The keys, as slurmemu-ng has them for the game's pad: A fires, B (or S) jumps
KEYS = {Qt.Key_Left: "left", Qt.Key_Right: "right", Qt.Key_Up: "up", Qt.Key_Down: "down",
	Qt.Key_A: "a", Qt.Key_B: "b", Qt.Key_S: "b"}

TOOLS = [("select", "Select", "S", "Click something to choose it, drag to move it; Delete or right click takes it away."),
	 ("put", "Put", "E", "Click to put what's chosen on the left (an enemy's feet where you click); right click takes one away."),
	 ("player", "Player start", "P", "Click where the player starts."),
	 ("solid", "Solid tiles", "T", "Click (or drag) to make a 4x4 block of a tile, and of every tile like it, solid or open; "
	  "Shift+click picks the tile, to edit in Solid tiles (saved in the tile set).")]

LOG_COLOURS = {"error": "#b3261e", "warning": "#9a6700", "ok": "#2e7d32", "trace": "#1f4e9e", "dim": "#8a8a84"}


def qimage(im):
	"""A PIL image as a QImage (its own copy of the pixels)"""
	im = im.convert("RGBA")
	return QImage(im.tobytes("raw", "RGBA"), im.width, im.height, 4 * im.width, QImage.Format_RGBA8888).copy()


def placeholder(w, h, colour):
	im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
	d = ImageDraw.Draw(im)
	d.rectangle((0, 0, w - 1, h - 1), outline=colour)
	d.text((w // 2 - 3, h // 2 - 6), "?", fill=colour)
	return im


def frame_image(f, palette):
	"""A sprite frame as a QImage, colour 0 see-through"""
	im = Image.frombytes("P", (f.w, f.h), bytes(f.data))
	im.putpalette(sf.flat_palette(palette))
	im = im.convert("RGBA")
	im.putalpha(Image.frombytes("L", (f.w, f.h), bytes(255 if v else 0 for v in f.data)))
	return qimage(im)


def kind_colour(kind):
	"""A colour for a kind of item, the same each time"""
	h = sum(ord(c) * 31 ** i for i, c in enumerate(kind)) % 360
	return QColor.fromHsv(h, 170, 255)


def swatch(colour, text=""):
	pm = QPixmap(30, 30)
	pm.fill(Qt.transparent)
	p = QPainter(pm)
	p.setPen(QPen(colour.darker(150), 2))
	c = QColor(colour)
	c.setAlpha(140)
	p.setBrush(c)
	p.drawRect(5, 5, 20, 20)
	if text:
		p.setPen(Qt.black)
		p.drawText(QRectF(5, 5, 20, 20), Qt.AlignCenter, text[:1].upper())
	p.end()
	return QIcon(pm)


class EnemyType:
	"""An enemyed XML: its program (compiled now if the XML hasn't one), its
	sprite, and how it looks when it starts."""

	def __init__(self, path):
		self.path = os.path.abspath(path)
		self.enemy = enemyxml.load(self.path)
		self.name = self.enemy.name
		self.error = None
		self.sprite = None
		self.palette = sf.default_palette()
		e = self.enemy
		if e.sprite_file:
			if os.path.exists(e.sprite_file):
				try:
					self.sprite = sf.load_sprite(e.sprite_file)
					self.palette = sf.sprite_palette(self.sprite, e.sprite_file)
				except Exception as ex:
					self.error = "its sprite: %s" % ex
			else:
				self.error = "its sprite %s isn't there" % e.sprite_file
		self.program = e.program
		if self.program is None or getattr(e, "stale", False):
			try:
				self.program = scriptc.compile_script(e.shared, e.setup, e.loop, e.stack)
			except scriptc.CompileError as ex:
				self.program = None
				self.error = "it doesn't compile (%s): open it in enemyed" % ex
		self.start = (0, 0)		# its anim and frame after setup
		if self.program:
			a = enemyhost.Actor(self.program, self.sprite)
			if not a.setup(0, 0):
				self.start = (a.anim, a.frame_i)
		self._images = {}
		self._icon = None

	def frame(self, anim, i):
		if not self.sprite or not 0 <= anim < sf.NUM_ANIMS:
			return None
		a = self.sprite.anims[anim]
		f = a.frames[i % max(1, a.num_frames)]
		return None if f.is_empty() else f

	def size(self, anim=None, i=None):
		f = self.frame(*(self.start if anim is None else (anim, i)))
		return (f.w, f.h) if f else (16, 16)

	def image(self, anim=None, i=None):
		key = self.start if anim is None else (anim, i)
		if key not in self._images:
			f = self.frame(*key)
			self._images[key] = frame_image(f, self.palette) if f else qimage(placeholder(16, 16, (255, 79, 216, 255)))
		return self._images[key]

	def icon(self):
		if self._icon is None:
			pm = QPixmap(30, 30)
			pm.fill(Qt.transparent)
			im = self.image().scaled(28, 28, Qt.KeepAspectRatio, Qt.FastTransformation)
			p = QPainter(pm)
			p.drawImage((30 - im.width()) // 2, (30 - im.height()) // 2, im)
			p.end()
			self._icon = QIcon(pm)
		return self._icon


def PX(v):
	return v >> 4


def FX(p):
	return p * 16


class John:
	"""The player, moved as JPTA's game moves John: walking (and up small
	steps), ducking, jumping (higher the longer B is held), climbing
	ladders. x, y: 1/16 pixels, the top left of his sprite."""

	def __init__(self, m, left, feet):
		self.m = m
		self.x, self.y = FX(left), FX(feet - JOHN_H)
		self.vx = self.vy = 0
		self.on_ground = self.climbing = self.ducking = False
		self.facing = 1
		self.hurt = 0			# frames it can't be hurt again
		self.t = 0

	# the level, as he meets it
	def box_hits(self, x, y, body):
		"""Would his box hit anything with his sprite at pixel x, y? Only the
		part above his feet's STEP_UP rows if body"""
		return self.m.solid_px(x + HB_L, y + HB_T, x + HB_R - 1, y + HB_B - 1 - (STEP_UP if body else 0))

	def ground_under(self, x, y):
		return self.m.solid_px(x + HB_L, y + HB_B, x + HB_R - 1, y + HB_B)

	def ladder_at(self, px, py):
		return self.m.ladder_at(px, py) is not None

	def ladder_middle(self, px, py):
		tw = self.m.tw
		left = px - px % tw - (tw if self.m.ladder_at(px, py) & 1 else 0)
		return left + tw

	def box(self):
		"""His box, pixels, inclusive: (l, t, r, b)"""
		x, y = PX(self.x), PX(self.y)
		return (x + HB_L, y + HB_T, x + HB_R - 1, y + HB_B - 1)

	def centre16(self):
		return (self.x + FX(JOHN_W // 2), self.y + FX((HB_T + HB_B) // 2))

	def move_x(self):
		"""Left and right, a pixel at a time, stepping up small bumps"""
		x, y = PX(self.x), PX(self.y)
		to = PX(self.x + self.vx)
		d = 1 if to > x else -1
		while x != to:
			if self.box_hits(x + d, y, True):
				break
			s = 0
			while s <= STEP_UP and self.box_hits(x + d, y - s, False):
				s += 1
			if s > STEP_UP or (s and not self.on_ground):
				break
			x += d
			y -= s
		if x == to:
			self.x += self.vx
		else:
			self.x = FX(x)
			self.vx = 0
		if y != PX(self.y):
			self.y = FX(y)

	def move_y(self):
		"""Up and down, a pixel at a time: landing, or bumping his head"""
		x, y = PX(self.x), PX(self.y)
		to = PX(self.y + self.vy)
		d = 1 if to > y else -1
		while y != to:
			if self.ground_under(x, y) if d > 0 else self.box_hits(x, y - 1, False):
				break
			y += d
		if y == to:
			self.y += self.vy
		else:
			self.y = FX(y)
			self.vy = 0

	def update(self, dx, dy, jump, held):
		"""A frame: dx, dy the arrows (-1, 0, 1); jump: B was just pressed;
		held: B is down"""
		if self.hurt:
			self.hurt -= 1
		self.t += 1
		if dx:
			self.facing = dx
		x, y = PX(self.x), PX(self.y)
		cx, feet = x + JOHN_W // 2, y + HB_B
		was_climbing = self.climbing

		# onto a ladder: up from in front of one, or down from the top of one
		if not self.climbing and not dx and ((dy < 0 and self.ladder_at(cx, feet - 1)) or
						    (dy > 0 and self.ladder_at(cx, feet))):
			mid = self.ladder_middle(cx, feet - 1 if dy < 0 else feet)
			if abs(cx - mid) < 8:
				self.climbing = True
				self.x = FX(mid - JOHN_W // 2)
				self.vx = 0
		# and off it by walking away, or jumping
		if self.climbing and (dx or jump):
			self.climbing = False

		# down on the ground, not at a ladder: he ducks, and waddles along slower
		self.ducking = (not self.climbing and self.on_ground and dy > 0 and not jump and
				not self.ladder_at(cx, feet - 1) and not self.ladder_at(cx, feet))

		if self.climbing:
			x = PX(self.x)
			cx = x + JOHN_W // 2
			self.vx = 0
			self.vy = dy * CLIMB_SPEED
			if dy < 0 and not self.ladder_at(cx, feet - 2):
				self.vy = 0		# no higher than the top of the ladder
			self.move_y()
			y = PX(self.y)
			feet = y + HB_B
			if dy > 0 and not self.ladder_at(cx, feet) and self.ground_under(x, y):
				self.climbing = False	# at the bottom: standing on the floor
			self.on_ground = False
			return

		# just off a ladder at the bottom, his feet can be in its floor
		s = 0
		while s <= 8 and self.box_hits(x, y - s, False):
			s += 1
		if s and s <= 8:
			self.y = FX(y - s)

		if jump and (self.on_ground or was_climbing):
			self.vy = -JUMP_SPEED
			self.on_ground = False
		elif not held and self.vy < -JUMP_CUT:
			self.vy = -JUMP_CUT

		target = dx * (DUCK_SPEED if self.ducking else MAX_SPEED)
		if self.vx < target:
			self.vx = min(self.vx + ACCEL, target)
		elif self.vx > target:
			self.vx = max(self.vx - ACCEL, target)
		if self.vx:
			self.move_x()

		# with a ladder at his middle he holds on: he can walk off it
		# sideways (or across the top of one) without falling through
		x, y = PX(self.x), PX(self.y)
		if self.vy >= 0 and self.ladder_at(x + JOHN_W // 2, y + HB_B - 1):
			self.vy = 0
			self.on_ground = True
			return

		self.vy = min(self.vy + JOHN_GRAVITY, MAX_FALL)
		if self.on_ground and self.vy > 0:
			# walking down a slope or a step: keep his feet on the ground
			s = 0
			while s <= STEP_UP and not self.ground_under(x, y + s):
				s += 1
			if s and s <= STEP_UP:
				self.y = FX(y + s)
				self.vy = 0
		self.move_y()
		self.on_ground = self.ground_under(PX(self.x), PX(self.y))
		if self.on_ground and self.vy > 0:
			self.vy = 0


class Sim:
	"""The level running: the enemies, the player, the frame count."""

	def __init__(self, ed):
		self.ed = ed
		m = ed.map
		self.frame = 0
		self.hurts = self.stomps = 0
		self.insns = self.most = 0
		start = m.player()
		if start and start.box():
			self.start = (int(start.x), int(start.y + start.h))	# as gen-assets.py: its left, and its bottom
		elif start:
			fx, fy = start.feet()
			self.start = (fx - JOHN_W // 2, fy)
		else:
			x0, y0, x1, y1 = ed.view.view_px()
			self.start = ((x0 + x1) // 2 - JOHN_W // 2, (y0 + y1) // 2)
		self.player = John(m, *self.start)
		self.prev = set()		# the keys down last frame
		self.shots = []			# [x, y (1/16 pixels), vx, frames]
		self.reload = 0
		self.enemies = []		# [object (None for a bullet), type, actor, hit next frame, label]
		self.warned_bullets = False
		in_solid = []
		for n, o in enumerate(o for o in m.objects if m.role(o) == "enemy"):
			fx, fy = o.feet()
			xml = m.enemy_xml(o)
			t = ed.types.get(xml)
			if not t or not t.program:
				ed.log("%s at %d, %d: %s" % (o.name or o.kind or "an enemy", fx, fy,
							     t.error if t else "its XML isn't loaded"), "warning")
				continue
			label = "%s #%d" % (t.name, n + 1)
			a = enemyhost.Actor(t.program, t.sprite, out=lambda p, v, label=label: self._port(label, p, v))
			if a.setup(fx * 16, fy * 16, self.player.centre16()):
				ed.log("%s: %s" % (label, a.fault_message()), "error")
			elif enemyhost._overlap(m, a.box16()):
				in_solid.append("%s at %d, %d" % (label, fx, fy))
			self.enemies.append([o, t, a, False, label])
		if in_solid:
			ed.log("%d start in something solid (they can walk out, but put them in the open): %s%s" % (
				len(in_solid), ", ".join(in_solid[:5]), ", ..." if len(in_solid) > 5 else ""), "warning")

	def _port(self, label, port, v):
		if port == scriptc.TRACE_PORT:
			self.ed.log("frame %d: %s: trace %d" % (self.frame, label, enemyhost.s16(v)), "trace")
		elif port == scriptc.SOUND_PORT:
			self.ed.log("frame %d: %s: sound %d" % (self.frame, label, enemyhost.s16(v)), "trace")

	def _fire(self, e, centre):
		"""e fires its bullet: a new enemy, as enemyed.h says."""
		_, t, a, _, label = e
		bt = self.ed.types.get(t.enemy.bullet_file)
		if not bt or not bt.program:
			return
		if sum(1 for x in self.enemies if x[0] is None) >= enemyhost.MAX_BULLETS:
			if not self.warned_bullets:
				self.ed.log("frame %d: %d bullets: no more are fired till some go (does a state stay at "
					    "ENEMYED_SHOOT?)" % (self.frame, enemyhost.MAX_BULLETS), "warning")
				self.warned_bullets = True
			return
		blabel = "%s's %s" % (label, bt.name)
		b = a.fire(bt.program, bt.sprite, centre, out=lambda p, v, blabel=blabel: self._port(blabel, p, v))
		if b.fault:
			self.ed.log("frame %d: %s: %s" % (self.frame, blabel, b.fault_message()), "error")
			return
		self.enemies.append([None, bt, b, False, blabel])

	def live(self):
		return [e for e in self.enemies if not e[2].ended]

	def step(self, keys):
		ed, m, p = self.ed, self.ed.map, self.player
		g = m.gravity
		dx = ("right" in keys) - ("left" in keys)
		dy = ("down" in keys) - ("up" in keys)
		p.update(dx, dy, "b" in keys and "b" not in self.prev, "b" in keys)
		if self.reload:
			self.reload -= 1
		if "a" in keys and "a" not in self.prev and not self.reload:
			self._shoot()
		self.prev = set(keys)
		centre = p.centre16()
		view = ed.view.view_px()
		sleep = ed.sleep_box.isChecked()
		self.insns = 0
		for e in self.live():
			o, t, a, hit, label = e
			if sleep:
				l, tp, r, b = a.box()
				if r < view[0] - NEAR or l > view[2] + NEAR or b < view[1] - NEAR or tp > view[3] + NEAR:
					continue
			e[3] = False
			a.step(m, centre, g, hit=hit, fall_out=m.px_h + 64)
			self.insns += a.loop_insns
			self.most = max(self.most, a.loop_insns)
			if a.shot and t.enemy.bullet_file:
				self._fire(e, centre)
			if a.ended == "fault":
				ed.log("frame %d: %s: %s" % (self.frame, label, a.fault_message()), "error")
			elif o is None:
				pass			# bullets come and go quietly
			elif a.ended == "gone":
				ed.log("frame %d: %s is gone" % (self.frame, label), "ok")
			elif a.ended == "fell":
				ed.log("frame %d: %s fell out of the level" % (self.frame, label), "dim")
		self.enemies = [e for e in self.enemies if e[0] is not None or not e[2].ended]
		self._move_shots()
		# John meets them, as in the game: landing on one hits it; else it hurts
		jl, jt, jr, jb = p.box()
		for e in self.live():
			a = e[2]
			l, t, r, b = a.box()
			if not (jr >= l and jl <= r - 1 and jb >= t and jt <= b - 1):
				continue
			if p.vy > 0 and jb <= t + 10:
				e[3] = True
				p.vy = -STOMP_BOUNCE
				self.stomps += 1
			elif not p.hurt:
				p.hurt = HURT_TIME
				p.climbing = False
				p.vy = -KNOCK
				p.vx = -KNOCK if PX(p.x) + JOHN_W // 2 < PX(a.get("x")) else KNOCK
				self.hurts += 1
		self.frame += 1

	def _shoot(self):
		"""The 10% GST ray: from his gun, a little below the middle of him"""
		if len(self.shots) >= MAX_SHOTS:
			return
		p = self.player
		left = p.facing < 0
		gx = PX(p.x) + (2 if left else JOHN_W - 2)
		gy = PX(p.y) + (31 if p.ducking else 25)
		self.shots.append([FX(gx), FX(gy), -SHOT_SPEED if left else SHOT_SPEED, 0])
		self.reload = SHOT_GAP

	def _move_shots(self):
		m = self.ed.map
		keep = []
		for s in self.shots:
			s[3] += 1
			s[0] += s[2]
			x, y = PX(s[0]), PX(s[1])
			if s[3] > SHOT_LIFE or m.solid_px(x - 2, y - 2, x + 2, y + 2):
				continue
			hit = False
			for e in self.live():
				l, t, r, b = e[2].box()
				if x + 4 >= l and x - 4 <= r - 1 and y + 4 >= t and y - 4 <= b - 1:
					e[3] = hit = True
					break
			if not hit:
				keep.append(s)
		self.shots = keep

	def hit_at(self, x, y):
		for e in self.live():
			l, t, r, b = e[2].box()
			if l - 2 <= x <= r + 2 and t - 2 <= y <= b + 2:
				e[3] = True
				return e[4]
		return None


class MapView(QAbstractScrollArea):
	"""The map, drawn a chunk of tiles at a time where it's in view, with
	the objects (or the simulation) over it."""

	def __init__(self, ed):
		super().__init__()
		self.ed = ed
		self.zoom = 2
		self.chunks = {}		# (cx, cy) -> QPixmap of the tiles
		self.solid_chunks = {}		# the same, of the solid blocks
		self.tiles = {}			# gid -> QImage
		self.pan = None
		self.setFocusPolicy(Qt.StrongFocus)
		self.viewport().setMouseTracking(True)
		self.label_font = QFont()
		self.label_font.setPointSize(8)

	# ------------------------------------------------------------ geometry

	def map_changed(self):
		self.chunks.clear()
		self.solid_chunks.clear()
		self.tiles.clear()
		self.update_scrollbars()
		self.viewport().update()

	def solids_changed(self):
		self.solid_chunks.clear()
		self.viewport().update()

	def update_scrollbars(self):
		m, z = self.ed.map, self.zoom
		vw, vh = self.viewport().width(), self.viewport().height()
		w, h = (m.px_w * z, m.px_h * z) if m else (0, 0)
		for bar, size, page in ((self.horizontalScrollBar(), w, vw), (self.verticalScrollBar(), h, vh)):
			bar.setRange(0, max(0, size - page))
			bar.setPageStep(page)
			bar.setSingleStep(16 * z)

	def resizeEvent(self, e):
		super().resizeEvent(e)
		self.update_scrollbars()

	def scrollContentsBy(self, dx, dy):
		self.viewport().update()

	def origin(self):
		return self.horizontalScrollBar().value(), self.verticalScrollBar().value()

	def view_px(self):
		"""What's in view, in map pixels: (l, t, r, b)"""
		ox, oy, z = *self.origin(), self.zoom
		return (ox // z, oy // z, (ox + self.viewport().width()) // z, (oy + self.viewport().height()) // z)

	def map_pos(self, pos):
		ox, oy = self.origin()
		return int((pos.x() + ox) // self.zoom), int((pos.y() + oy) // self.zoom)

	def set_zoom(self, z, about=None):
		"""Zoom, keeping the map pixel under about (a viewport point; the middle if None) where it is"""
		z = max(1, min(8, z))
		if not self.ed.map:
			self.zoom = z
			return
		if about is None:
			about = QPoint(self.viewport().width() // 2, self.viewport().height() // 2)
		ox, oy = self.origin()
		mx, my = (about.x() + ox) / self.zoom, (about.y() + oy) / self.zoom
		self.zoom = z
		self.update_scrollbars()
		self.horizontalScrollBar().setValue(int(mx * z - about.x()))
		self.verticalScrollBar().setValue(int(my * z - about.y()))
		self.viewport().update()

	def centre_on(self, x, y):
		z = self.zoom
		self.horizontalScrollBar().setValue(int(x * z - self.viewport().width() / 2))
		self.verticalScrollBar().setValue(int(y * z - self.viewport().height() / 2))

	def show_point(self, x, y, margin=0.0):
		"""Scroll so x, y is in view, margin (a fraction of the view) in from its edges"""
		l, t, r, b = self.view_px()
		mx, my = (r - l) * margin, (b - t) * margin
		if not (l + mx <= x <= r - mx and t + my <= y <= b - my):
			self.centre_on(x, y)

	# ------------------------------------------------------------ drawing

	def tile_image(self, gid):
		if gid not in self.tiles:
			ts, local = self.ed.map.tileset_of(gid)
			im = None
			if ts:
				t = ts.tile(local)
				if gid & tmxmap.FLIP_D:
					t = t.transpose(Image.TRANSPOSE)
				if gid & tmxmap.FLIP_H:
					t = t.transpose(Image.FLIP_LEFT_RIGHT)
				if gid & tmxmap.FLIP_V:
					t = t.transpose(Image.FLIP_TOP_BOTTOM)
				im = qimage(t)
			self.tiles[gid] = im
		return self.tiles[gid]

	def _bg(self):
		bg = self.ed.map.root.get("backgroundcolor")
		return QColor("#" + bg.lstrip("#")[-6:]) if bg else QColor(0, 0, 0)

	def chunk(self, cx, cy):
		key = (cx, cy)
		pm = self.chunks.pop(key, None)
		if pm is None:
			m = self.ed.map
			im = QImage(CHUNK * m.tw, CHUNK * m.th, QImage.Format_ARGB32_Premultiplied)
			im.fill(self._bg())
			p = QPainter(im)
			for _, gids, visible in m.layers:
				if not visible:
					continue
				for ty in range(cy * CHUNK, min(m.h, (cy + 1) * CHUNK)):
					row = ty * m.w
					for tx in range(cx * CHUNK, min(m.w, (cx + 1) * CHUNK)):
						g = gids[row + tx]
						if g & tmxmap.GID_MASK:
							t = self.tile_image(g)
							if t is not None:
								p.drawImage((tx - cx * CHUNK) * m.tw, (ty - cy * CHUNK + 1) * m.th - t.height(), t)
			p.end()
			pm = QPixmap.fromImage(im)
			if len(self.chunks) >= CACHE_CHUNKS:
				self.chunks.pop(next(iter(self.chunks)))
		self.chunks[key] = pm		# the most recently used last
		return pm

	def solid_chunk(self, cx, cy):
		key = (cx, cy)
		if key not in self.solid_chunks:
			m = self.ed.map
			im = QImage(CHUNK * m.tw, CHUNK * m.th, QImage.Format_ARGB32_Premultiplied)
			im.fill(Qt.transparent)
			p = QPainter(im)
			fill = QColor(255, 40, 40, 100)
			bw, bh = m.tw / 4, m.th / 4
			for ty in range(cy * CHUNK, min(m.h, (cy + 1) * CHUNK)):
				for tx in range(cx * CHUNK, min(m.w, (cx + 1) * CHUNK)):
					mask = m.mask(tx, ty)
					if not mask:
						continue
					x0, y0 = (tx - cx * CHUNK) * m.tw, (ty - cy * CHUNK) * m.th
					if mask == tmxmap.FULL:
						p.fillRect(QRectF(x0, y0, m.tw, m.th), fill)
						continue
					for by in range(4):
						for bx in range(4):
							if mask >> (by * 4 + bx) & 1:
								p.fillRect(QRectF(x0 + bx * bw, y0 + by * bh, bw, bh), fill)
			p.end()
			if len(self.solid_chunks) >= CACHE_CHUNKS:
				self.solid_chunks.pop(next(iter(self.solid_chunks)))
			self.solid_chunks[key] = QPixmap.fromImage(im)
		return self.solid_chunks[key]

	def paintEvent(self, e):
		p = QPainter(self.viewport())
		p.fillRect(self.viewport().rect(), QColor("#101318"))
		ed, m = self.ed, self.ed.map
		if not m:
			p.setPen(QColor("#8a8a84"))
			p.drawText(self.viewport().rect(), Qt.AlignCenter, "Open a Tiled map (Ctrl+O)")
			return
		ox, oy = self.origin()
		z = self.zoom
		p.translate(-ox, -oy)
		p.scale(z, z)
		l, t, r, b = self.view_px()
		cw, ch = CHUNK * m.tw, CHUNK * m.th
		cx0, cy0 = max(0, l // cw), max(0, t // ch)
		cx1, cy1 = min((m.w - 1) // CHUNK, r // cw), min((m.h - 1) // CHUNK, b // ch)
		for cy in range(cy0, cy1 + 1):
			for cx in range(cx0, cx1 + 1):
				p.drawPixmap(cx * cw, cy * ch, self.chunk(cx, cy))
		if ed.show_solid.isChecked():
			for cy in range(cy0, cy1 + 1):
				for cx in range(cx0, cx1 + 1):
					p.drawPixmap(cx * cw, cy * ch, self.solid_chunk(cx, cy))
		ed.draw_objects(p, (l, t, r, b))
		p.end()

	def label(self, p, x, y, text, colour="#ffe8a0", centre=True):
		"""Text at map pixel x, y, its size not zoomed"""
		p.save()
		pt = p.transform().map(QPoint(int(x), int(y)))
		p.resetTransform()
		p.setFont(self.label_font)
		fm = p.fontMetrics()
		w = fm.horizontalAdvance(text)
		tx = pt.x() - w // 2 if centre else pt.x()
		p.setPen(QColor(0, 0, 0, 200))
		p.drawText(tx + 1, pt.y() + 1, text)
		p.setPen(QColor(colour))
		p.drawText(tx, pt.y(), text)
		p.restore()

	# ------------------------------------------------------------ input

	def mousePressEvent(self, e):
		self.setFocus()
		if e.button() == Qt.MiddleButton:
			self.pan = (e.position().toPoint(), *self.origin())
			self.viewport().setCursor(Qt.ClosedHandCursor)
			return
		if self.ed.map:
			self.ed.press(*self.map_pos(e.position()), e.button(), e.modifiers())

	def mouseMoveEvent(self, e):
		if self.pan:
			p0, ox, oy = self.pan
			d = e.position().toPoint() - p0
			self.horizontalScrollBar().setValue(ox - d.x())
			self.verticalScrollBar().setValue(oy - d.y())
			return
		if self.ed.map:
			self.ed.motion(*self.map_pos(e.position()), bool(e.buttons() & Qt.LeftButton))

	def mouseReleaseEvent(self, e):
		if self.pan and e.button() == Qt.MiddleButton:
			self.pan = None
			self.viewport().unsetCursor()
			return
		if self.ed.map and e.button() == Qt.LeftButton:
			self.ed.release()

	def wheelEvent(self, e):
		d = e.angleDelta()
		if e.modifiers() & Qt.ControlModifier:
			if d.y():
				self.set_zoom(self.zoom + (1 if d.y() > 0 else -1), e.position().toPoint())
				self.ed.zoom_changed()
			return
		if e.modifiers() & Qt.ShiftModifier and d.y():
			bar = self.horizontalScrollBar()
			bar.setValue(bar.value() - d.y())
			return
		super().wheelEvent(e)

	def keyPressEvent(self, e):
		if not self.ed.key_down(e):
			super().keyPressEvent(e)

	def keyReleaseEvent(self, e):
		if not self.ed.key_up(e):
			super().keyReleaseEvent(e)


class TilePalette(QWidget):
	"""A tile set, each tile's solid blocks over it: click to pick one"""

	def __init__(self, ed):
		super().__init__()
		self.ed = ed
		self.ts = None
		self.SCALE = 1
		self.width_for = 0

	def set_tileset(self, ts):
		self.ts = ts
		self.fit(self.width_for)

	def fit(self, width):
		"""As large as fits across width, a whole number of times"""
		self.width_for = width
		ts = self.ts
		if ts:
			self.SCALE = max(1, width // (ts.columns * ts.tw))
		self.setFixedSize(self.sizeHint())
		self.update()

	def sizeHint(self):
		ts = self.ts
		if not ts:
			return QSize(16, 16)
		rows = (ts.count + ts.columns - 1) // ts.columns
		return QSize(ts.columns * ts.tw * self.SCALE, rows * ts.th * self.SCALE)

	def tile_rect(self, local):
		ts, k = self.ts, self.SCALE
		return QRectF((local % ts.columns) * ts.tw * k, (local // ts.columns) * ts.th * k, ts.tw * k, ts.th * k)

	def paintEvent(self, e):
		p = QPainter(self)
		p.fillRect(self.rect(), QColor("#101318"))
		ts = self.ts
		if not ts:
			return
		k = self.SCALE
		for local in range(ts.count):
			r = self.tile_rect(local)
			if not r.intersects(QRectF(e.rect())):
				continue
			p.drawImage(r, self._tile(local))
			mask = ts.mask(local)
			if mask:
				MaskEditor.draw_mask(p, r, mask, QColor(255, 40, 40, 110))
			if local in ts.masks:
				p.setPen(QPen(QColor("#ffd34f"), 1))
				p.drawLine(r.topLeft(), r.topLeft() + QPoint(5, 0))
				p.drawLine(r.topLeft(), r.topLeft() + QPoint(0, 5))
		sel = self.ed.mask_tile
		if self.ed.mask_ts is ts and sel is not None:
			p.setPen(QPen(QColor("#ffd34f"), 2))
			p.setBrush(Qt.NoBrush)
			p.drawRect(self.tile_rect(sel).adjusted(1, 1, -1, -1))

	def _tile(self, local):
		cache = self.__dict__.setdefault("_tiles", {})
		key = (id(self.ts), local)
		if key not in cache:
			cache[key] = qimage(self.ts.tile(local))
		return cache[key]

	def mousePressEvent(self, e):
		ts = self.ts
		if not ts or e.button() != Qt.LeftButton:
			return
		k = self.SCALE
		col, row = int(e.position().x()) // (ts.tw * k), int(e.position().y()) // (ts.th * k)
		local = row * ts.columns + col
		if col < ts.columns and local < ts.count:
			self.ed.pick_tile(ts, local)


class FitScrollArea(QScrollArea):
	"""Scrolls a TilePalette up and down, fitted to its width"""

	def __init__(self, palette):
		super().__init__()
		self.palette = palette
		self.setWidget(palette)
		self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
		self.setMinimumWidth(272)

	def resizeEvent(self, e):
		super().resizeEvent(e)
		self.palette.fit(self.viewport().width())


class MaskEditor(QWidget):
	"""One tile, large, its 4x4 blocks to click (or drag over) solid or open"""

	SIZE = 256

	def __init__(self, ed):
		super().__init__()
		self.ed = ed
		self.paint = None		# the value a drag paints
		self.setFixedSize(self.SIZE, self.SIZE)
		self.setMouseTracking(True)

	@staticmethod
	def draw_mask(p, r, mask, fill):
		bw, bh = r.width() / 4, r.height() / 4
		for by in range(4):
			for bx in range(4):
				if mask >> (by * 4 + bx) & 1:
					p.fillRect(QRectF(r.x() + bx * bw, r.y() + by * bh, bw, bh), fill)

	def paintEvent(self, e):
		p = QPainter(self)
		p.fillRect(self.rect(), QColor("#101318"))
		ts, local = self.ed.mask_ts, self.ed.mask_tile
		if ts is None or local is None:
			p.setPen(QColor("#8a8a84"))
			p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, "Pick a tile above,\nor Shift+click one in the map")
			return
		r = QRectF(self.rect())
		p.drawImage(r, qimage(ts.tile(local)))
		self.draw_mask(p, r, ts.mask(local), QColor(255, 40, 40, 120))
		p.setPen(QPen(QColor(255, 255, 255, 90), 1))
		for i in range(1, 4):
			p.drawLine(QPoint(int(r.width() * i / 4), 0), QPoint(int(r.width() * i / 4), int(r.height())))
			p.drawLine(QPoint(0, int(r.height() * i / 4)), QPoint(int(r.width()), int(r.height() * i / 4)))

	def _block(self, pos):
		bx, by = int(pos.x() * 4 // self.width()), int(pos.y() * 4 // self.height())
		return (bx, by) if 0 <= bx < 4 and 0 <= by < 4 else None

	def mousePressEvent(self, e):
		ts, local = self.ed.mask_ts, self.ed.mask_tile
		b = self._block(e.position())
		if ts is None or local is None or b is None or e.button() != Qt.LeftButton:
			return
		bit = 1 << (b[1] * 4 + b[0])
		self.paint = not ts.mask(local) & bit
		self.ed.set_tile_block(ts, local, bit, self.paint)

	def mouseMoveEvent(self, e):
		b = self._block(e.position())
		if self.paint is None or b is None or not e.buttons() & Qt.LeftButton:
			return
		self.ed.set_tile_block(self.ed.mask_ts, self.ed.mask_tile, 1 << (b[1] * 4 + b[0]), self.paint)

	def mouseReleaseEvent(self, e):
		self.paint = None


class MapEd(QMainWindow):
	def __init__(self, args):
		super().__init__()
		self.map = None
		self.types = {}			# XML path: EnemyType
		self.selected = None		# a MapObject
		self.drag = None
		self.sim = None
		self.running = False
		self.keys = set()
		self.player_sprite = None
		self.player_palette = None
		self.player_images = {}
		self.geo = []			# the objects: (object, role, (l, t, r, b) to click)
		self.mask_ts = None		# the tile in the Solid tiles editor: its tile set
		self.mask_tile = None		# and its number there
		self.map_paint = None		# the Solid tiles tool: what a drag over the map paints
		self.resize(1500, 900)

		self.view = MapView(self)
		self.setCentralWidget(self.view)
		self._build_actions()
		self._build_docks()
		self.status = QLabel()
		self.statusBar().addWidget(self.status, 1)

		# the map's files, to reload it when they change (in Tiled, or
		# gen-assets' genmap.py...): a moment after the last change
		self.watcher = QFileSystemWatcher(self)
		self.watcher.fileChanged.connect(self._file_changed)
		self.disk = None		# the files' (path, mtime, size) as last read or written
		self.reload_timer = QTimer(self)
		self.reload_timer.setSingleShot(True)
		self.reload_timer.setInterval(300)
		self.reload_timer.timeout.connect(self._check_disk)
		self.asking = False

		self.timer = QTimer(self)
		self.timer.setTimerType(Qt.PreciseTimer)
		self.timer.timeout.connect(self._tick)
		self.timer.start(5)
		self._due = time.perf_counter()

		maps = [a for a in args if a.lower().endswith(".tmx")]
		xmls = [a for a in args if a.lower().endswith(".xml")]
		if maps:
			self.open_map(maps[0])
		for x in xmls:
			self.add_type(x)
		if not maps:
			self.log("Open a Tiled map (File > Open map, Ctrl+O), add enemies made with enemyed (Add…), "
				 "put them in the level, then Simulate (F8).", "dim")
		self._update_title()
		self._tool_changed()

	# ------------------------------------------------------------ UI

	def _action(self, menu, text, slot, key=None, checkable=False):
		a = QAction(text, self)
		if key:
			a.setShortcut(QKeySequence(key))
		a.setCheckable(checkable)
		a.triggered.connect(slot)
		menu.addAction(a)
		self.addAction(a)
		return a

	def _build_actions(self):
		mb = self.menuBar()
		f = mb.addMenu("&File")
		self._action(f, "Open map…", self.open, QKeySequence.Open)
		self._action(f, "Save", self.save, QKeySequence.Save)
		self._action(f, "Save as…", self.save_as, QKeySequence("Ctrl+Shift+S"))
		f.addSeparator()
		self._action(f, "Add enemies…", self.add_types)
		self._action(f, "Reload enemies", self.reload_types, "F5")
		f.addSeparator()
		self._action(f, "Export C header…", self.export_header)
		f.addSeparator()
		self._action(f, "Quit", self.close, QKeySequence.Quit)

		v = self.view_menu = mb.addMenu("&View")
		self.show_solid = self._action(v, "Show solid", lambda: self.view.viewport().update(), "Ctrl+L", checkable=True)
		self.show_labels = self._action(v, "Show names", lambda: self.view.viewport().update(), "Ctrl+N", checkable=True)
		self.show_labels.setChecked(True)
		self.show_boxes = self._action(v, "Show enemies' boxes", lambda: self.view.viewport().update(), "Ctrl+B", checkable=True)
		v.addSeparator()
		self._action(v, "Zoom in", lambda: self._zoom_by(1), QKeySequence.ZoomIn)
		self._action(v, "Zoom out", lambda: self._zoom_by(-1), QKeySequence.ZoomOut)
		self._action(v, "Go to the player start", self._go_to_player, "Home")

		t = mb.addMenu("&Tiles")
		self.guess_act = self._action(t, "Guess the solid tiles", self.guess_solid)
		self.clear_act = self._action(t, "Clear the solid tiles", self.clear_solid)

		s = mb.addMenu("&Simulate")
		self._action(s, "Simulate / stop", self.toggle_sim, "F8")
		self._action(s, "Pause", self.pause, "F7")
		self._action(s, "Start again", self.restart_sim, "F9")
		s.addSeparator()
		self._action(s, "Player sprite…", self.choose_player_sprite)

		tb = QToolBar("Tools")
		tb.setObjectName("tools")
		tb.setMovable(False)
		self.addToolBar(tb)
		self.tool_group = QActionGroup(self)
		self.tool_actions = {}
		for key, label, letter, tip in TOOLS:
			a = QAction("%s (%s)" % (label, letter), self)
			a.setCheckable(True)
			a.setShortcut(QKeySequence(letter))
			a.setStatusTip(tip)
			a.setData(key)
			a.triggered.connect(self._tool_changed)
			self.tool_group.addAction(a)
			tb.addAction(a)
			self.tool_actions[key] = a
		self.tool_actions["select"].setChecked(True)
		tb.addSeparator()
		self.snap_box = QCheckBox("Snap")
		self.snap_box.setChecked(True)
		tb.addWidget(self.snap_box)
		sb = QCheckBox("Show solid")
		sb.toggled.connect(self.show_solid.setChecked)
		self.show_solid.toggled.connect(sb.setChecked)
		tb.addWidget(sb)
		tb.addSeparator()
		tb.addWidget(QLabel(" Zoom "))
		self.zoom_box = QComboBox()
		self.zoom_box.addItems([str(z) for z in range(1, 9)])
		self.zoom_box.setCurrentText(str(self.view.zoom))
		self.zoom_box.currentTextChanged.connect(lambda s: self.view.set_zoom(int(s)))
		tb.addWidget(self.zoom_box)
		tb.addWidget(QLabel("  Gravity "))
		self.gravity_box = QSpinBox()
		self.gravity_box.setRange(0, 64)
		self.gravity_box.setValue(tmxmap.DEFAULT_GRAVITY)
		self.gravity_box.valueChanged.connect(self._gravity_changed)
		tb.addWidget(self.gravity_box)
		spacer = QWidget()
		spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
		tb.addWidget(spacer)
		self.sleep_box = QCheckBox("Enemies sleep off screen ")
		self.sleep_box.setChecked(True)
		tb.addWidget(self.sleep_box)
		self.sim_btn = QPushButton("▶ Simulate")
		self.sim_btn.clicked.connect(self.toggle_sim)
		tb.addWidget(self.sim_btn)

	def _build_docks(self):
		left = QWidget()
		lv = QVBoxLayout(left)
		lv.setContentsMargins(4, 4, 4, 4)
		title = QLabel("<b>Put</b>")
		lv.addWidget(title)
		self.put_list = QListWidget()
		self.put_list.setIconSize(QSize(30, 30))
		self.put_list.setMaximumHeight(260)
		self.put_list.itemSelectionChanged.connect(self._put_chosen)
		lv.addWidget(self.put_list)
		row = QHBoxLayout()
		for text, slot in (("Add…", self.add_types), ("Reload", self.reload_types), ("Remove", self.remove_type)):
			b = QPushButton(text)
			b.clicked.connect(slot)
			row.addWidget(b)
		lv.addLayout(row)
		lv.addWidget(QLabel("<b>In the level</b>"))
		self.filter_box = QLineEdit()
		self.filter_box.setPlaceholderText("Filter")
		self.filter_box.setClearButtonEnabled(True)
		self.filter_box.textChanged.connect(self._refresh_objects)
		lv.addWidget(self.filter_box)
		self.obj_tree = QTreeWidget()
		self.obj_tree.setHeaderLabels(["", "x", "y"])
		self.obj_tree.setRootIsDecorated(False)
		self.obj_tree.setUniformRowHeights(True)
		self.obj_tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
		self.obj_tree.header().setStretchLastSection(False)
		self.obj_tree.itemSelectionChanged.connect(self._object_list_select)
		lv.addWidget(self.obj_tree, 1)
		b = QPushButton("Delete")
		b.clicked.connect(self.delete_selected)
		lv.addWidget(b)
		dock = QDockWidget("Level", self)
		dock.setObjectName("level")
		dock.setWidget(left)
		dock.setFeatures(QDockWidget.DockWidgetMovable)
		self.addDockWidget(Qt.LeftDockWidgetArea, dock)

		self.console = QPlainTextEdit()
		self.console.setReadOnly(True)
		self.console.setMaximumBlockCount(3000)
		self.console.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
		dock = QDockWidget("Log", self)
		dock.setObjectName("log")
		dock.setWidget(self.console)
		dock.setFeatures(QDockWidget.DockWidgetMovable)
		self.addDockWidget(Qt.BottomDockWidgetArea, dock)
		self.resizeDocks([dock], [150], Qt.Vertical)

		solid = QWidget()
		sv = QVBoxLayout(solid)
		sv.setContentsMargins(4, 4, 4, 4)
		self.ts_box = QComboBox()
		self.ts_box.currentIndexChanged.connect(self._tileset_chosen)
		sv.addWidget(self.ts_box)
		self.palette = TilePalette(self)
		scroll = FitScrollArea(self.palette)
		scroll.setAlignment(Qt.AlignHCenter)
		sv.addWidget(scroll, 1)
		self.mask_info = QLabel()
		self.mask_info.setWordWrap(True)
		sv.addWidget(self.mask_info)
		self.mask_edit = MaskEditor(self)
		sv.addWidget(self.mask_edit, 0, Qt.AlignHCenter)
		row = QHBoxLayout()
		self.mask_buttons = []
		for text, tip, slot in (("Open", "no block solid", lambda: self._set_whole(0)),
					("Solid", "every block solid", lambda: self._set_whole(tmxmap.FULL)),
					("Reset", "back to what tileclass.py (or its solid property) says", self._reset_tile)):
			b = QPushButton(text)
			b.setToolTip(tip)
			b.clicked.connect(slot)
			row.addWidget(b)
			self.mask_buttons.append(b)
		sv.addLayout(row)
		self.solid_dock = QDockWidget("Solid tiles", self)
		self.solid_dock.setObjectName("solid")
		self.solid_dock.setWidget(solid)
		self.addDockWidget(Qt.RightDockWidgetArea, self.solid_dock)
		self.solid_dock.hide()
		self.view_menu.addSeparator()
		self.view_menu.addAction(self.solid_dock.toggleViewAction())
		self._mask_changed_ui()

	def log(self, msg, tag=None):
		from html import escape
		colour = LOG_COLOURS.get(tag)
		text = escape(msg)
		self.console.appendHtml('<span style="color:%s">%s</span>' % (colour, text) if colour else text)

	def _update_title(self):
		name = os.path.basename(self.map.path) if self.map else "no map"
		self.setWindowTitle("maped — %s%s" % (name, " *" if self.map and self.map.dirty() else ""))

	def tool(self):
		return self.tool_group.checkedAction().data()

	def _tool_changed(self, *_):
		tip = next(t[3] for t in TOOLS if t[0] == self.tool())
		self.status.setText(tip)
		if self.tool() == "solid":
			if self.map and not self.map.solid_editable():
				self.status.setText("What's solid comes from %s: change it there" % self.map.collision_source())
			self.show_solid.setChecked(True)
			self.solid_dock.show()
			self.view.viewport().update()

	def _zoom_by(self, d):
		self.view.set_zoom(self.view.zoom + d)
		self.zoom_changed()

	def zoom_changed(self):
		self.zoom_box.blockSignals(True)
		self.zoom_box.setCurrentText(str(self.view.zoom))
		self.zoom_box.blockSignals(False)

	def _gravity_changed(self, v):
		if self.map and v != self.map.gravity:
			self.map.gravity = v
			self._update_title()

	def changed(self):
		"""The objects changed: what to click, the list, the title, the picture"""
		self._rebuild_geo()
		self._refresh_objects()
		self._update_title()
		self.view.viewport().update()

	# ------------------------------------------------------------ files

	def open(self):
		if not self._confirm_discard():
			return
		p, _ = QFileDialog.getOpenFileName(self, "Open a Tiled map", os.path.dirname(self.map.path) if self.map else "",
						   "Tiled maps (*.tmx);;All files (*)")
		if p:
			self.open_map(p)

	def open_map(self, p, reload=False):
		"""Open a map; or reload it (it changed on disk), keeping the view,
		what's chosen, and the simulation running if it was"""
		was = None
		if reload and self.map:
			sel = self.selected.oid if self.selected else None
			ts_i = self.map.tilesets.index(self.mask_ts) if self.mask_ts in self.map.tilesets else None
			was = (self.view.zoom, self.view.origin(), sel, ts_i, self.mask_tile, self.sim is not None)
		self.stop_sim()
		try:
			m = tmxmap.TmxMap(p)
		except tmxmap.MapError as ex:
			if reload:
				self.log("Couldn't reload %s: %s (it'll be tried again when it next changes)" % (p, ex), "error")
			else:
				QMessageBox.critical(self, "maped", "Couldn't open %s:\n%s" % (p, ex))
			return
		self.map = m
		self.selected = None
		self.gravity_box.blockSignals(True)
		self.gravity_box.setValue(m.gravity)
		self.gravity_box.blockSignals(False)
		roles = [m.role(o) for o in m.objects]
		self.log("%s %s: %dx%d tiles of %dx%d, %d layers, %d enemies, %d other objects; solid: %s" % (
			"Reloaded (it changed)" if reload else "Opened", p, m.w, m.h, m.tw, m.th, len(m.layers),
			roles.count("enemy"), roles.count("item"), m.collision_source()), "ok" if reload else "dim")
		self._watch()
		if not reload and m.guessable() and not any(t.solid or t.masks for t in m.tilesets):
			self.log("No tiles are solid yet: Tiles > Guess the solid tiles, or click them with the Solid tiles tool (T).",
				 "warning")
		self.guess_act.setEnabled(m.guessable())
		self.clear_act.setEnabled(m.guessable())
		self.mask_ts = self.mask_tile = None
		self.ts_box.blockSignals(True)
		self.ts_box.clear()
		for ts in m.tilesets:
			self.ts_box.addItem("%s (%d tiles)" % (ts.name or os.path.basename(ts.image_path), ts.count))
		self.ts_box.blockSignals(False)
		self.ts_box.setVisible(len(m.tilesets) > 1)
		self._tileset_chosen(0)
		for xml in sorted({m.enemy_xml(o) for o in m.objects if m.role(o) == "enemy"} - {None}):
			if xml not in self.types:
				if os.path.exists(xml):
					self.add_type(xml, quiet=True)
				else:
					self.log("The map's enemy %s isn't there" % xml, "warning")
		for o in m.objects:
			if m.role(o) == "enemy" and not m.enemy_xml(o):
				self.log("Object %s (%s) is an enemy with no XML" % (o.oid, o.name or o.kind), "warning")
		self.view.map_changed()
		if was:
			zoom, (ox, oy), sel, ts_i, tile, simulating = was
			self.selected = next((o for o in m.objects if o.oid == sel), None) if sel else None
			if ts_i is not None and ts_i < len(m.tilesets):
				self.ts_box.setCurrentIndex(ts_i)
				self._tileset_chosen(ts_i)
				if tile is not None and tile < m.tilesets[ts_i].count:
					self.mask_tile = tile
					self._mask_changed_ui()
		self._refresh_put()
		self.changed()
		if was:
			self.view.zoom = zoom
			self.zoom_changed()
			self.view.update_scrollbars()
			self.view.horizontalScrollBar().setValue(ox)
			self.view.verticalScrollBar().setValue(oy)
			if simulating:
				self.start_sim()
		else:
			self._go_to_player()

	# ------------------------------------------------------------ watching the files

	def _map_files(self):
		m = self.map
		files = [m.path]
		for ts in m.tilesets:
			files += [f for f in (ts.path, ts.image_path) if f]
			if ts.tileclass is not None:
				files.append(os.path.join(os.path.dirname(ts.image_path), "tileclass.py"))
		return list(dict.fromkeys(files))

	def _disk(self):
		out = []
		for f in self._map_files():
			try:
				st = os.stat(f)
				out.append((f, st.st_mtime_ns, st.st_size))
			except OSError:
				out.append((f, None, None))
		return out

	def _watch(self):
		"""Watch the map's files, as they are now"""
		old = self.watcher.files()
		if old:
			self.watcher.removePaths(old)
		files = [f for f in self._map_files() if os.path.exists(f)]
		if files:
			self.watcher.addPaths(files)
		self.disk = self._disk()

	def _file_changed(self, path):
		# saved by writing another file and renaming it over this one: the
		# watch went with the old file
		if path not in self.watcher.files() and os.path.exists(path):
			self.watcher.addPath(path)
		self.reload_timer.start()

	def _check_disk(self):
		if not self.map or self.asking:
			return
		for f in self._map_files():
			if f not in self.watcher.files() and os.path.exists(f):
				self.watcher.addPath(f)
		now = self._disk()
		if now == self.disk:
			return			# as maped read or wrote them
		if any(mt is None for _, mt, _ in now):
			self.reload_timer.start()	# one is being replaced: wait for it
			return
		changed = [os.path.basename(f) for (f, a, b), (_, c, d) in zip(now, self.disk) if (a, b) != (c, d)]
		self.disk = now
		if self.map.dirty():
			self.asking = True
			r = QMessageBox.question(self, "maped", "%s changed on disk. Reload it, losing the changes made here?\n\n"
						 "(No keeps them: saving will write over the other changes.)" % ", ".join(changed))
			self.asking = False
			if r != QMessageBox.Yes:
				self.log("%s changed on disk: kept the changes made here" % ", ".join(changed), "warning")
				return
		self.open_map(self.map.path, reload=True)

	def _go_to_player(self):
		if self.map:
			pl = self.map.player()
			if pl:
				self.view.centre_on(*pl.feet())
			else:
				self.view.centre_on(0, 0)

	def save(self):
		if not self.map:
			return False
		self.stop_sim()
		try:
			files = self.map.save()
		except OSError as ex:
			QMessageBox.critical(self, "maped", "Couldn't save:\n%s" % ex)
			return False
		self._watch()
		self._update_title()
		self.log("Saved %s" % ", ".join(files), "ok")
		return True

	def save_as(self):
		if not self.map:
			return False
		p, _ = QFileDialog.getSaveFileName(self, "Save the map", self.map.path, "Tiled maps (*.tmx)")
		if not p:
			return False
		if os.path.dirname(os.path.abspath(p)) != os.path.dirname(self.map.path):
			QMessageBox.warning(self, "maped", "The map's tile sets and enemies are found from where it is: keep it "
					    "in the same folder, or fix their paths in Tiled.")
		self.stop_sim()
		try:
			files = self.map.save(p)
		except OSError as ex:
			QMessageBox.critical(self, "maped", "Couldn't save:\n%s" % ex)
			return False
		self._watch()
		self._update_title()
		self.log("Saved %s" % ", ".join(files), "ok")
		return True

	def _confirm_discard(self):
		if not self.map or not self.map.dirty():
			return True
		r = QMessageBox.question(self, "maped", "Save the changes to %s first?" % os.path.basename(self.map.path),
					 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
		if r == QMessageBox.Cancel:
			return False
		return self.save() if r == QMessageBox.Save else True

	def closeEvent(self, e):
		if self._confirm_discard():
			e.accept()
		else:
			e.ignore()

	def export_header(self):
		"""The level's enemies as C, for enemyvm: their programs and where they start."""
		if not self.map:
			return
		m = self.map
		enemies_in = [(o, self.types.get(m.enemy_xml(o))) for o in m.objects if m.role(o) == "enemy"]
		used = []
		for _, t in enemies_in:
			if t and t.program and t not in used:
				used.append(t)
		if not used:
			QMessageBox.information(self, "maped", "There are no enemies (that compile) in the level.")
			return
		base = os.path.splitext(os.path.basename(m.path))[0]
		p, _ = QFileDialog.getSaveFileName(self, "Export the level's enemies as C",
						   os.path.join(os.path.dirname(m.path), "%s_enemies.h" % base), "C headers (*.h)")
		if not p:
			return
		enemies, names = [], {}
		for t in used:
			e = enemyxml.Enemy()
			e.__dict__.update(t.enemy.__dict__)
			e.program = t.program
			n, k = e.c_name, 2
			while e.c_name in names.values():
				e.name = "%s_%d" % (n, k)
				k += 1
			names[t] = e.c_name
			enemies.append(e)
		text = enemyxml.c_header(enemies, p)
		rows = ["\t{ &enemy_%s, %d, %d }," % (names[t], o.feet()[0] * 16, o.feet()[1] * 16)
			for o, t in enemies_in if t in names]
		pl = m.player()
		table = ["/* The level's enemies, where they start: 1/16 pixels, x the middle and y the feet */",
			 "#ifndef LEVEL_ENEMY_DEFINED", "#define LEVEL_ENEMY_DEFINED",
			 "struct level_enemy {", "\tconst struct enemyvm_prog* prog;", "\tint32_t x, y;", "};", "#endif",
			 "static const struct level_enemy level_enemies[%d] = {" % len(rows)] + rows + ["};",
			 "#define LEVEL_N_ENEMIES\t%d" % len(rows), "#define LEVEL_GRAVITY\t%d" % m.gravity]
		if pl:
			table += ["#define LEVEL_PLAYER_X\t%dL" % (pl.feet()[0] * 16), "#define LEVEL_PLAYER_Y\t%dL" % (pl.feet()[1] * 16)]
		i = text.rindex("#endif")
		text = text[:i] + "\n".join(table) + "\n\n" + text[i:]
		with open(p, "w") as f:
			f.write(text)
		self.log("Wrote %s: %d kinds of enemy, %d in the level" % (p, len(enemies), len(rows)), "ok")

	# ------------------------------------------------------------ what to put

	def add_types(self):
		start = os.path.join(self.map.base, tmxmap.ENEMY_DIR) if self.map else ""
		ps, _ = QFileDialog.getOpenFileNames(self, "Enemies (made with enemyed)", start, "Enemies (*.xml);;All files (*)")
		for p in ps:
			self.add_type(p)

	def add_type(self, p, quiet=False):
		p = os.path.abspath(p)
		try:
			t = EnemyType(p)
		except Exception as ex:
			self.log("Couldn't load %s: %s" % (p, ex), "error")
			return None
		self.types[p] = t
		if t.error:
			self.log("%s: %s" % (t.name, t.error), "warning")
		elif not quiet:
			self.log("Enemy %s (%s): %d bytes of program, %d of RAM each%s" % (
				t.name, os.path.basename(p), len(t.program.image), t.program.ram_size,
				", fires %s" % os.path.basename(t.enemy.bullet_file) if t.enemy.bullet_file else ""), "dim")
		b = t.enemy.bullet_file
		if b and b not in self.types:
			if os.path.exists(b):
				self.add_type(b, quiet=True)
			else:
				self.log("%s fires %s, which isn't there" % (t.name, b), "warning")
		self._refresh_put()
		self.changed()
		return t

	def reload_types(self):
		for p in list(self.types):
			if os.path.exists(p):
				self.add_type(p, quiet=True)
		self.log("Reloaded %d enemies" % len(self.types), "dim")
		if self.sim:
			self.restart_sim()

	def remove_type(self):
		what = self._chosen_put()
		if not what or what[0] != "enemy":
			return
		p = what[1]
		m = self.map
		gone = [o for o in m.objects if m.enemy_xml(o) == p] if m else []
		if gone:
			if QMessageBox.question(self, "maped", "Take the %d %s enemies out of the level too?" % (
					len(gone), self.types[p].name)) != QMessageBox.Yes:
				return
			for o in gone:
				m.remove_object(o)
		del self.types[p]
		self._refresh_put()
		self.changed()

	def _refresh_put(self):
		chosen = self._chosen_put()
		self.put_list.blockSignals(True)
		self.put_list.clear()
		for p, t in sorted(self.types.items(), key=lambda kv: kv[1].name):
			it = QListWidgetItem(t.icon(), t.name + (" ⚠" if t.error else ""))
			it.setData(Qt.UserRole, ("enemy", p))
			it.setToolTip(t.error or p)
			self.put_list.addItem(it)
		if self.map:
			kinds = sorted({o.kind for o in self.map.objects if self.map.role(o) == "item" and o.kind})
			for k in kinds:
				it = QListWidgetItem(swatch(kind_colour(k), k), k)
				it.setData(Qt.UserRole, ("item", k))
				it.setToolTip("another %s, like those in the map" % k)
				self.put_list.addItem(it)
		for i in range(self.put_list.count()):
			if self.put_list.item(i).data(Qt.UserRole) == chosen:
				self.put_list.setCurrentRow(i)
		self.put_list.blockSignals(False)

	def _chosen_put(self):
		it = self.put_list.currentItem()
		return it.data(Qt.UserRole) if it and it.isSelected() else None

	def _put_chosen(self):
		if self._chosen_put():
			self.tool_actions["put"].setChecked(True)
			self._tool_changed()

	# ------------------------------------------------------------ the objects

	def _geo_of(self, o, role):
		"""Where to click an object: its sprite, its box, or round its point"""
		m = self.map
		fx, fy = o.feet()
		if role == "enemy":
			t = self.types.get(m.enemy_xml(o))
			w, h = t.size() if t else (16, 16)
			return (fx - w // 2, fy - h, fx - w // 2 + w, fy)
		if role == "player":
			b = o.box()
			return b if b else (fx - JOHN_W // 2, fy - JOHN_H, fx - JOHN_W // 2 + JOHN_W, fy)
		b = o.box()
		return b if b else (fx - 4, fy - 4, fx + 4, fy + 4)

	def _rebuild_geo(self):
		m = self.map
		self.geo = []
		if m:
			for o in m.objects:
				role = m.role(o)
				self.geo.append((o, role, self._geo_of(o, role)))

	def _update_geo(self, o):
		for i, (q, role, _) in enumerate(self.geo):
			if q is o:
				self.geo[i] = (o, role, self._geo_of(o, role))

	def _describe(self, o, role):
		if role == "player":
			return "player start"
		if role == "enemy":
			t = self.types.get(self.map.enemy_xml(o))
			return t.name if t else (o.name or o.kind or "?") + " (not loaded)"
		return o.kind or o.name or "object %s" % o.oid

	def _refresh_objects(self):
		tree = self.obj_tree
		tree.blockSignals(True)
		tree.setUpdatesEnabled(False)
		tree.clear()
		want = self.filter_box.text().strip().lower()
		chosen = None
		items = []
		for o, role, _ in self.geo:
			name = self._describe(o, role)
			if want and want not in name.lower():
				continue
			x, y = o.feet()
			it = QTreeWidgetItem([name, str(x), str(y)])
			it.setTextAlignment(1, Qt.AlignRight)
			it.setTextAlignment(2, Qt.AlignRight)
			it.setData(0, Qt.UserRole, o)
			items.append(it)
			if o is self.selected:
				chosen = it
		tree.addTopLevelItems(items)
		if chosen:
			chosen.setSelected(True)
			tree.scrollToItem(chosen)
		tree.setUpdatesEnabled(True)
		tree.blockSignals(False)

	def _object_list_select(self):
		sel = self.obj_tree.selectedItems()
		if not sel or not self.map:
			return
		o = sel[0].data(0, Qt.UserRole)
		if o is not self.selected:
			self.selected = o
			self.view.show_point(*o.feet())
			self.view.viewport().update()

	def _select(self, o):
		self.selected = o
		self.obj_tree.blockSignals(True)
		self.obj_tree.clearSelection()
		for i in range(self.obj_tree.topLevelItemCount()):
			it = self.obj_tree.topLevelItem(i)
			if it.data(0, Qt.UserRole) is o:
				it.setSelected(True)
				self.obj_tree.scrollToItem(it)
				break
		self.obj_tree.blockSignals(False)
		self.view.viewport().update()

	def _object_at(self, x, y):
		hit = None
		for o, role, (l, t, r, b) in self.geo:
			if l - 2 <= x <= r + 2 and t - 2 <= y <= b + 2:
				# the smallest under the mouse: an enemy over a wide box
				if hit is None or (r - l) * (b - t) < hit[1]:
					hit = (o, (r - l) * (b - t))
		return hit[0] if hit else None

	def delete_selected(self):
		if self.selected and self.map and self.selected in self.map.objects:
			self.map.remove_object(self.selected)
			self.selected = None
			self.changed()

	# ------------------------------------------------------------ drawing

	def draw_objects(self, p, view):
		l, t, r, b = view
		z = self.view.zoom
		m = self.map
		labels = self.show_labels.isChecked() and z >= 2
		sel_pen = QPen(QColor("#ffd34f"), 2 / z)
		box_pen = QPen(QColor(255, 232, 160, 130), 1 / z, Qt.DashLine)
		sim = self.sim
		for o, role, (gl, gt, gr, gb) in self.geo:
			if gr < l - 64 or gl > r + 64 or gb < t - 64 or gt > b + 64:
				continue
			if sim and role in ("enemy", "player"):
				continue
			fx, fy = o.feet()
			if role == "enemy":
				ty = self.types.get(m.enemy_xml(o))
				if ty:
					p.drawImage(int(gl), int(gt), ty.image())
				else:
					p.setPen(QPen(QColor("#ff4fd8"), 1 / z, Qt.DashLine))
					p.setBrush(Qt.NoBrush)
					p.drawRect(QRectF(gl, gt, gr - gl, gb - gt))
				box = o.box()
				if box and self.show_boxes.isChecked():
					p.setPen(box_pen)
					p.setBrush(Qt.NoBrush)
					p.drawRect(QRectF(box[0], box[1], box[2] - box[0], box[3] - box[1]))
				if labels:
					self.view.label(p, (gl + gr) / 2, gt - 3, self._describe(o, role))
			elif role == "player":
				self._draw_player(p, gl, gt, gr, gb)
				if labels:
					self.view.label(p, (gl + gr) / 2, gt - 3, "player", "#cfe2ff")
			else:
				c = kind_colour(o.kind)
				p.setPen(QPen(c, 1 / z))
				fill = QColor(c)
				fill.setAlpha(70)
				p.setBrush(fill)
				if o.box():
					p.drawRect(QRectF(gl, gt, gr - gl, gb - gt))
				else:
					p.drawEllipse(QRectF(gl, gt, gr - gl, gb - gt))
				if labels and z >= 3:
					self.view.label(p, (gl + gr) / 2, gb - 3, o.kind, c.lighter(130).name())
			if o is self.selected:
				p.setPen(sel_pen)
				p.setBrush(Qt.NoBrush)
				p.drawRect(QRectF(gl - 2, gt - 2, gr - gl + 4, gb - gt + 4))
			if role != "item":
				p.setPen(Qt.NoPen)
				p.setBrush(QColor("#ffd34f"))
				p.drawEllipse(QRectF(fx - 1.5, fy - 1.5, 3, 3))
		if sim:
			for _, ty, a, _, _ in sim.live():
				al, at, _, _ = a.box()
				p.drawImage(al, at, ty.image(a.anim, a.frame_i))
			for s in sim.shots:
				p.setPen(Qt.NoPen)
				p.setBrush(QColor("#fff27a"))
				p.drawEllipse(QRectF(PX(s[0]) - 2.5, PX(s[1]) - 2.5, 5, 5))
			pl = sim.player
			if not (pl.hurt and (pl.hurt // 4) % 2):
				x, y = PX(pl.x), PX(pl.y)
				self._draw_player(p, x, y, x + JOHN_W, y + JOHN_H, sim_player=pl)

	def _draw_player(self, p, l, t, r, b, sim_player=None):
		"""l, t, r, b: his sprite (or the start's box)"""
		if self.player_sprite and sim_player is not None:
			img = self._player_image(sim_player)
			if img is not None:
				x = (l + r) // 2
				p.drawImage(int(x - img.width() // 2), int(b - img.height()), img)
				return
		z = self.view.zoom
		p.setPen(QPen(QColor(127, 179, 255, 120), 1 / z, Qt.DashLine))
		p.setBrush(Qt.NoBrush)
		p.drawRect(QRectF(l, t, r - l, b - t))
		if sim_player is not None:
			# his box in it, and which way he faces
			bl, bt, br, bb = sim_player.box()
			p.setPen(QPen(QColor("#7fb3ff"), 2 / z))
			p.setBrush(QColor(32, 48, 74, 160 if not sim_player.ducking else 220))
			p.drawRect(QRectF(bl, bt, br - bl + 1, bb - bt + 1))
			ex = br - 3 if sim_player.facing > 0 else bl + 1
			p.fillRect(QRectF(ex, bt + 4, 3, 3), QColor("#cfe2ff"))
			if sim_player.climbing:
				p.setPen(QPen(QColor("#ffd34f"), 1 / z))
				p.drawLine(QPoint(bl, bt + 8), QPoint(br, bt + 8))

	def _player_image(self, pl):
		spr = self.player_sprite
		right = pl.facing > 0
		if pl.climbing:
			anim = sf.ANIM_NAMES.index("turn right")
		elif not pl.on_ground:
			anim = sf.ANIM_NAMES.index("jump right")
		elif pl.ducking:
			anim = sf.ANIM_NAMES.index("duck right")
		elif pl.vx:
			anim = 0
		else:
			anim = sf.ANIM_NAMES.index("still right")
		anim += 0 if right else 10
		a = spr.anims[anim]
		if not a.has_content():
			anim = 0 if right else 10
			a = spr.anims[anim]
		i = (pl.t // 6) % max(1, a.num_frames) if anim % 10 == 0 else 0
		f = a.frames[i]
		if f.is_empty():
			return None
		key = (anim, i)
		if key not in self.player_images:
			self.player_images[key] = frame_image(f, self.player_palette)
		return self.player_images[key]

	# ------------------------------------------------------------ the mouse and keys

	def _snap_feet(self, x, y):
		if not self.snap_box.isChecked():
			return x, y
		hw, th = max(1, self.map.tw // 2), self.map.th
		return (x + hw // 2) // hw * hw, (y + th // 2) // th * th

	def _snap_cell(self, x, y):
		if not self.snap_box.isChecked():
			return x, y
		return x // self.map.tw * self.map.tw, y // self.map.th * self.map.th

	def press(self, x, y, button, mods=Qt.NoModifier):
		m = self.map
		if self.sim:
			if button == Qt.LeftButton:
				who = self.sim.hit_at(x, y)
				if who:
					self.log("frame %d: hit %s" % (self.sim.frame, who), "dim")
			return
		if button == Qt.RightButton:
			o = self._object_at(x, y)
			if o:
				self.selected = o
				self.delete_selected()
			return
		if button != Qt.LeftButton:
			return
		tool = self.tool()
		if tool == "select":
			o = self._object_at(x, y)
			self._select(o)
			if o:
				self.drag = [o, x, y, False]
		elif tool == "put":
			what = self._chosen_put()
			if not what:
				self.status.setText("Choose what to put on the left first (or Add… an enemy)")
				return
			if what[0] == "enemy":
				t = self.types[what[1]]
				fx, fy = self._snap_feet(x, y)
				w, h = t.size()
				o = m.add_enemy(t.path, t.name, fx, fy, w, h)
				if m.enemy_xml(o) is None and m.named_enemies():
					self.log("%s isn't in the map's enemies folder, so it's put with its file (class enemy): "
						 "gen-assets.py won't know it" % t.name, "warning")
			else:
				model = next(q for q in m.objects if q.kind == what[1] and m.role(q) == "item")
				cx, cy = self._snap_cell(x, y)
				o = m.add_like(model, cx, cy)
			self.changed()
			self._select(o)
			self.drag = [o, x, y, True]
		elif tool == "player":
			fx, fy = self._snap_feet(x, y)
			o = m.set_player(fx, fy)
			self.changed()
			self._select(o)
		elif tool == "solid":
			self._solid_press(x, y, bool(mods & Qt.ShiftModifier))

	def motion(self, x, y, held):
		m = self.map
		if self.map_paint is not None and held and not self.sim:
			self._solid_paint(x, y)
			return
		if self.drag and held and not self.sim:
			o, x0, y0, moved = self.drag
			role = m.role(o)
			fx, fy = o.feet()
			if role == "item":
				b = o.box()
				ox, oy = (b[0], b[1]) if b else (fx, fy)
				nx, ny = self._snap_cell(int(ox + x - x0), int(oy + y - y0))
				dx, dy = nx - ox, ny - oy
			else:
				nx, ny = self._snap_feet(fx + x - x0, fy + y - y0)
				dx, dy = nx - fx, ny - fy
			if dx or dy:
				o.move_by(dx, dy)
				self.drag = [o, x0 + dx, y0 + dy, True]
				self._update_geo(o)
				self._update_title()
				self.view.viewport().update()
			return
		if self.sim or not (0 <= x < m.px_w and 0 <= y < m.px_h):
			return
		tx, ty = x // m.tw, y // m.th
		ts, local = m.top_tile(tx, ty)
		mask = m.mask(tx, ty)
		what = ("tile %d%s" % (local, "" if not mask else " (solid)" if mask == tmxmap.FULL else
					 " (solid in part: 0x%04x)" % mask)) if ts else "no tile"
		o = self._object_at(x, y)
		self.status.setText("%d, %d  ·  cell %d, %d: %s%s" % (
			x, y, tx, ty, what, "  ·  %s (object %s)" % (self._describe(o, m.role(o)), o.oid) if o else ""))

	def release(self):
		self.map_paint = None
		if self.drag:
			moved = self.drag[3]
			self.drag = None
			if moved:
				self.changed()

	def key_down(self, e):
		if self.sim:
			k = KEYS.get(e.key())
			if k:
				if not e.isAutoRepeat():
					self.keys.add(k)
				return True
			if e.key() == Qt.Key_Escape:
				self.stop_sim()
				return True
			return False
		if e.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.selected:
			self.delete_selected()
			return True
		return False

	def key_up(self, e):
		k = KEYS.get(e.key())
		if k and not e.isAutoRepeat():
			self.keys.discard(k)
			return True
		return False

	# ------------------------------------------------------------ solid tiles

	def _tile_under(self, x, y):
		"""The tile at map pixel x, y (the top layer's), and the 4x4 block of it there"""
		m = self.map
		if not (0 <= x < m.px_w and 0 <= y < m.px_h):
			return None, 0, 0
		ts, local = m.top_tile(x // m.tw, y // m.th)
		return ts, local, 1 << ((y % m.th) * 4 // m.th * 4 + (x % m.tw) * 4 // m.tw)

	def _solid_press(self, x, y, pick_only):
		m = self.map
		ts, local, bit = self._tile_under(x, y)
		if not ts:
			return
		self.pick_tile(ts, local)
		if pick_only:
			return
		if not m.solid_editable():
			self.status.setText("What's solid comes from %s: change it there" % m.collision_source())
			return
		self.map_paint = not ts.mask(local) & bit
		self.set_tile_block(ts, local, bit, self.map_paint)

	def _solid_paint(self, x, y):
		ts, local, bit = self._tile_under(x, y)
		if ts:
			if (ts, local) != (self.mask_ts, self.mask_tile):
				self.pick_tile(ts, local)
			self.set_tile_block(ts, local, bit, self.map_paint)

	def pick_tile(self, ts, local):
		"""The tile to edit in Solid tiles"""
		if ts is not self.mask_ts:
			i = self.map.tilesets.index(ts)
			if self.ts_box.currentIndex() != i:
				self.ts_box.setCurrentIndex(i)
		self.mask_ts, self.mask_tile = ts, local
		self.solid_dock.show()
		self._mask_changed_ui()

	def _tileset_chosen(self, i):
		m = self.map
		ts = m.tilesets[i] if m and 0 <= i < len(m.tilesets) else None
		self.palette.set_tileset(ts)
		if ts is not self.mask_ts:
			self.mask_ts, self.mask_tile = ts, None
		self._mask_changed_ui()

	def set_tile_block(self, ts, local, bit, on):
		m = ts.mask(local)
		self.set_tile_mask(ts, local, m | bit if on else m & ~bit)

	def set_tile_mask(self, ts, local, mask):
		if not self.map or not self.map.solid_editable():
			self.status.setText("What's solid comes from %s: change it there" % self.map.collision_source())
			return
		if mask == ts.mask(local) and (mask == ts.base_mask(local)) == (local not in ts.masks):
			return
		ts.set_mask(local, mask)
		self._solids_changed()

	def _set_whole(self, mask):
		if self.mask_ts is not None and self.mask_tile is not None:
			self.set_tile_mask(self.mask_ts, self.mask_tile, mask)

	def _reset_tile(self):
		ts, local = self.mask_ts, self.mask_tile
		if ts is not None and local is not None and self.map.solid_editable():
			ts.reset_mask(local)
			self._solids_changed()

	def _solids_changed(self):
		self.map.solids_changed()
		self.view.solids_changed()
		self._mask_changed_ui()
		self._update_title()

	def _mask_changed_ui(self):
		ts, local = self.mask_ts, self.mask_tile
		self.palette.update()
		self.mask_edit.update()
		ok = ts is not None and local is not None and bool(self.map) and self.map.solid_editable()
		for b in self.mask_buttons:
			b.setEnabled(ok)
		if ts is None or local is None:
			self.mask_info.setText("Click a tile's 4x4 blocks below to make them solid or open: for every "
					       "tile like it, in the whole map. Saved in the tile set (solid_mask).")
			return
		mask = ts.mask(local)
		n = sum(mask >> i & 1 for i in range(16))
		self.mask_info.setText("Tile %d: %d of 16 blocks solid (0x%04x), from %s%s" % (
			local, n, mask, ts.mask_source(local),
			"" if local not in ts.masks else " (tileclass.py says 0x%04x)" % ts.base_mask(local)
			if ts.tileclass is not None else ""))
		if self.mask_buttons:
			self.mask_buttons[2].setEnabled(ok and local in ts.masks)

	def guess_solid(self):
		m = self.map
		if not m or not m.guessable():
			return
		if any(t.solid or t.masks for t in m.tilesets) and QMessageBox.question(
				self, "maped", "Guess again, forgetting which tiles are solid now?") != QMessageBox.Yes:
			return
		for t in m.tilesets:
			t.guess_solid()
		self._solids_changed()
		self.show_solid.setChecked(True)
		self.log("Guessed: %d tiles are solid (where at least half the pixels aren't sky blue, dark or "
			 "see-through). Click tiles with the Solid tiles tool (T) to change them." % sum(
				 len(t.solid) for t in m.tilesets), "dim")

	def clear_solid(self):
		m = self.map
		if not m or not m.guessable():
			return
		for t in m.tilesets:
			if t.solid or t.masks:
				t.solid = set()
				t.masks = {}
				t.dirty = True
		self._solids_changed()

	# ------------------------------------------------------------ simulation

	def toggle_sim(self):
		if self.sim:
			self.stop_sim()
		else:
			self.start_sim()

	def start_sim(self):
		if not self.map:
			return
		self.sim = Sim(self)
		self.running = True
		self.keys.clear()
		self.drag = None
		self.sim_btn.setText("■ Stop")
		self.view.setFocus()
		for a in self.tool_actions.values():
			a.setEnabled(False)	# their letters are the game's keys now
		self.log("Simulating %d enemies, with John as in the game: the arrows walk, climb ladders (Up, Down) and duck "
			 "(Down); B (or S) jumps, higher held; A fires. Land on an enemy, shoot it or click it to hit it. "
			 "Esc stops." % len(self.sim.enemies), "dim")
		self._due = time.perf_counter()
		self.view.viewport().update()

	def stop_sim(self):
		if not self.sim:
			return
		self.sim = None
		self.running = False
		for a in self.tool_actions.values():
			a.setEnabled(True)
		self.sim_btn.setText("▶ Simulate")
		self.status.setText("")
		self.view.viewport().update()

	def pause(self):
		if self.sim:
			self.running = not self.running
			self._due = time.perf_counter()
			self._sim_status()

	def restart_sim(self):
		if self.sim:
			self.stop_sim()
			self.start_sim()

	def choose_player_sprite(self):
		p, _ = QFileDialog.getOpenFileName(self, "The player's sprite", "", "Sprites (*.spr *.SPR *.xml);;All files (*)")
		if not p:
			return
		try:
			self.player_sprite = sf.load_sprite(p)
		except Exception as ex:
			QMessageBox.critical(self, "maped", str(ex))
			return
		self.player_palette = sf.sprite_palette(self.player_sprite, p)
		self.player_images.clear()
		self.log("The player looks like %s (his box stays as John's)" % os.path.basename(p), "dim")

	def _tick(self):
		if not (self.sim and self.running):
			return
		now = time.perf_counter()
		if now - self._due > 0.25:		# too far behind: don't catch up
			self._due = now
		steps = 0
		while self._due <= now and steps < 4:
			self.sim.step(self.keys)
			self._due += FRAME_S
			steps += 1
		if steps:
			p = self.sim.player
			self.view.show_point(PX(p.x) + JOHN_W // 2, PX(p.y) + JOHN_H // 2, 0.25)
			self._sim_status()
			self.view.viewport().update()

	def _sim_status(self):
		sim = self.sim
		self.status.setText("frame %d · %d of %d enemies · %d VM instructions this frame (one loop: most %d) · "
				    "John %s · stomped %d · hurt %d%s" % (
					    sim.frame, len(sim.live()), len(sim.enemies), sim.insns, sim.most,
					    "climbing" if sim.player.climbing else "ducking" if sim.player.ducking else
					    "on the ground" if sim.player.on_ground else "in the air", sim.stomps, sim.hurts,
					    "" if self.running else " · paused (F7)"))


def main():
	app = QApplication(sys.argv)
	app.setApplicationName("maped")
	ed = MapEd(app.arguments()[1:])
	ed.show()
	sys.exit(app.exec())


if __name__ == "__main__":
	main()
