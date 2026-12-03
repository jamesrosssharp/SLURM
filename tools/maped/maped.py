#!/usr/bin/env python3
"""maped: a level editor. Load a Tiled map, add enemies made with enemyed
(their XML), put them in the level, and try it: a player runs and jumps
about with the enemies, each running its compiled scripts in the virtual
slurm16, as the game will.

	python3 maped.py [level.tmx] [enemy.xml ...]

The enemies, where the player starts and the gravity are saved in the map
(an object layer called "enemies", and a map property); which tiles are
solid, in the tile set (a "solid" property on each). See tmxmap.py.
"""
import os
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, filedialog, messagebox

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "spriter"))
sys.path.insert(0, os.path.join(HERE, "..", "enemyed"))

from PIL import Image, ImageTk

import sprfile as sf
import enemyhost
import enemyxml
import scriptc
import slurmvm
import tmxmap

FRAME_MS = 1000 / 60
TOOLS = [("select", "Select", "S"), ("enemy", "Enemy", "E"), ("player", "Player start", "P"), ("solid", "Solid tiles", "T")]

# The player in the simulation: a box, 1/16 pixels a frame
PLAYER_W, PLAYER_H = 14, 28
RUN, ACCEL = 24, 3
JUMP, MAX_FALL = 84, 96
STOMP_BOUNCE, HURT_TIME = 64, 60
JUMP_KEYS = {"Up", "space", "z", "Z", "w", "W"}
NEAR = 48			# pixels off the view that enemies still move, if they sleep off screen


def placeholder(w, h, colour):
	im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
	from PIL import ImageDraw
	d = ImageDraw.Draw(im)
	d.rectangle((0, 0, w - 1, h - 1), outline=colour)
	d.text((w // 2 - 3, h // 2 - 6), "?", fill=colour)
	return im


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

	def frame(self, anim, i):
		if not self.sprite or not 0 <= anim < sf.NUM_ANIMS:
			return None
		a = self.sprite.anims[anim]
		f = a.frames[i % max(1, a.num_frames)]
		return None if f.is_empty() else f

	def size(self, anim=None, i=None):
		f = self.frame(*(self.start if anim is None else (anim, i)))
		return (f.w, f.h) if f else (16, 16)

	def image(self, anim, i, zoom):
		key = (anim, i, zoom)
		if key not in self._images:
			f = self.frame(anim, i)
			if f:
				im = Image.frombytes("P", (f.w, f.h), bytes(f.data))
				im.putpalette(sf.flat_palette(self.palette))
				im = im.convert("RGBA")
				im.putalpha(Image.frombytes("L", (f.w, f.h), bytes(255 if v else 0 for v in f.data)))
			else:
				im = placeholder(16, 16, (255, 79, 216, 255))
			self._images[key] = ImageTk.PhotoImage(im.resize((im.width * zoom, im.height * zoom), Image.NEAREST))
		return self._images[key]

	def thumb(self):
		if "thumb" not in self._images:
			f = self.frame(*self.start)
			if f:
				im = Image.frombytes("P", (f.w, f.h), bytes(f.data))
				im.putpalette(sf.flat_palette(self.palette))
				im = im.convert("RGBA")
				im.putalpha(Image.frombytes("L", (f.w, f.h), bytes(255 if v else 0 for v in f.data)))
			else:
				im = placeholder(16, 16, (255, 79, 216, 255))
			im.thumbnail((28, 28))
			bg = Image.new("RGBA", (30, 30), (0, 0, 0, 0))
			bg.alpha_composite(im, ((30 - im.width) // 2, (30 - im.height) // 2))
			self._images["thumb"] = ImageTk.PhotoImage(bg)
		return self._images["thumb"]


class Player:
	def __init__(self, x, y):
		self.x, self.y = x, y		# 1/16 pixels: the middle of the feet
		self.vx = self.vy = 0
		self.flags = 0
		self.hurt = 0			# frames it can't be hurt again
		self.facing = 1
		self.t = 0

	def box16(self):
		return (self.x - PLAYER_W * 8, self.y - PLAYER_H * 16, self.x + PLAYER_W * 8, self.y)

	def step(self, world, keys, gravity):
		want = (("Right" in keys) - ("Left" in keys)) * RUN
		if self.vx < want:
			self.vx = min(want, self.vx + ACCEL)
		elif self.vx > want:
			self.vx = max(want, self.vx - ACCEL)
		if want:
			self.facing = 1 if want > 0 else -1
		if keys & JUMP_KEYS and self.flags & enemyhost.F_GROUND:
			self.vy = -JUMP
		self.vy = min(self.vy + gravity, MAX_FALL)
		prev = self.box16()
		self.x += self.vx
		self.y += self.vy
		dx, dy, self.vx, self.vy = enemyhost.push_out(world, self.box16(), prev, (self.vx, self.vy))
		self.x += dx
		self.y += dy
		self.flags = enemyhost.touching_flags(world, self.box16())
		if self.hurt:
			self.hurt -= 1
		self.t += 1
		return prev


class Sim:
	"""The level running: the enemies, the player, the frame count."""

	def __init__(self, app):
		self.app = app
		m = app.map
		self.frame = 0
		self.hurts = self.stomps = 0
		self.insns = self.most = 0
		start = next((s for s in m.spawns if s.kind == "player"), None)
		if start:
			self.start = (start.x * 16, start.y * 16)
		else:
			x0, y0, x1, y1 = app.view_px()
			self.start = ((x0 + x1) // 2 * 16, (y0 + y1) // 2 * 16)
		self.player = Player(*self.start)
		self.enemies = []		# [spawn (None for a bullet), type, actor, hit next frame, label]
		self.warned_bullets = False
		for n, sp in enumerate(s for s in m.spawns if s.kind == "enemy"):
			t = app.types.get(sp.xml)
			if not t or not t.program:
				app.log("%s at %d, %d: %s" % (sp.name or "an enemy", sp.x, sp.y,
							     t.error if t else "its XML isn't loaded"), "warning")
				continue
			label = "%s #%d" % (t.name, n + 1)
			a = enemyhost.Actor(t.program, t.sprite, out=lambda p, v, label=label: self._port(label, p, v))
			if a.setup(sp.x * 16, sp.y * 16, (self.player.x, self.player.y - PLAYER_H * 8)):
				app.log("%s: %s" % (label, a.fault_message()), "error")
			elif enemyhost._overlap(m, a.box16()):
				app.log("%s starts in solid tiles (at %d, %d): it can walk out, but put it in the open" % (
					label, sp.x, sp.y), "warning")
			self.enemies.append([sp, t, a, False, label])

	def _port(self, label, port, v):
		if port == scriptc.TRACE_PORT:
			self.app.log("frame %d: %s: trace %d" % (self.frame, label, enemyhost.s16(v)), "trace")

	def _fire(self, e, centre):
		"""e fires its bullet: a new enemy, as enemyed.h says."""
		_, t, a, _, label = e
		bt = self.app.types.get(t.enemy.bullet_file)
		if not bt or not bt.program:
			return
		if sum(1 for x in self.enemies if x[0] is None) >= enemyhost.MAX_BULLETS:
			if not self.warned_bullets:
				self.app.log("frame %d: %d bullets: no more are fired till some go (does a state stay at "
					     "ENEMYED_SHOOT?)" % (self.frame, enemyhost.MAX_BULLETS), "warning")
				self.warned_bullets = True
			return
		blabel = "%s's %s" % (label, bt.name)
		b = a.fire(bt.program, bt.sprite, centre, out=lambda p, v, blabel=blabel: self._port(blabel, p, v))
		if b.fault:
			self.app.log("frame %d: %s: %s" % (self.frame, blabel, b.fault_message()), "error")
			return
		self.enemies.append([None, bt, b, False, blabel])

	def live(self):
		return [e for e in self.enemies if not e[2].ended]

	def step(self, keys):
		app, m, p = self.app, self.app.map, self.player
		g = app.gravity()
		prev = p.step(m, keys, g)
		if p.y >> 4 > m.px_h + 64:
			app.log("frame %d: the player fell out of the level" % self.frame, "warning")
			self.hurts += 1
			p.__init__(*self.start)
		centre = (p.x, p.y - PLAYER_H * 8)
		view = app.view_px()
		self.insns = 0
		for e in self.live():
			sp, t, a, hit, label = e
			if app.sleep_var.get():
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
				app.log("frame %d: %s: %s" % (self.frame, label, a.fault_message()), "error")
			elif sp is None:
				pass			# bullets come and go quietly
			elif a.ended == "gone":
				app.log("frame %d: %s is gone" % (self.frame, label), "ok")
			elif a.ended == "fell":
				app.log("frame %d: %s fell out of the level" % (self.frame, label), "dim")
		self.enemies = [e for e in self.enemies if e[0] is not None or not e[2].ended]
		# the player meets them: landing on one hits it; else it hurts
		pl, pt, pr, pb = p.box16()
		for e in self.live():
			a = e[2]
			l, t, r, b = a.box16()
			if not (pl < r and pr > l and pt < b and pb > t):
				continue
			if p.vy > 0 and prev[3] <= t + 8 * 16:
				e[3] = True
				p.vy = -STOMP_BOUNCE
				self.stomps += 1
			elif not p.hurt:
				p.hurt = HURT_TIME
				p.vx = 40 if p.x > a.get("x") else -40
				p.vy = -40
				self.hurts += 1
		self.frame += 1

	def hit_at(self, x, y):
		for e in self.live():
			l, t, r, b = e[2].box()
			if l - 2 <= x <= r + 2 and t - 2 <= y <= b + 2:
				e[3] = True
				return e[4]
		return None


class MapEd:
	def __init__(self, root, args):
		self.root = root
		self.map = None
		self.map_img = None		# the map, rendered (PIL)
		self.types = {}			# XML path: EnemyType
		self.zoom = 2
		self.dirty = False
		self.selected = None		# a Spawn
		self.drag = None
		self.sim = None
		self.running = False
		self.keys = set()
		self.player_sprite = None
		self.player_images = {}
		self.font = tkfont.nametofont("TkFixedFont")

		self._build_menu()
		self._build_ui()
		self._bind_keys()
		root.protocol("WM_DELETE_WINDOW", self.quit)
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
		self.root.after(16, self._tick)

	# ------------------------------------------------------------ UI

	def _build_menu(self):
		m = tk.Menu(self.root)
		f = tk.Menu(m, tearoff=False)
		f.add_command(label="Open map…", accelerator="Ctrl+O", command=self.open)
		f.add_command(label="Save", accelerator="Ctrl+S", command=self.save)
		f.add_command(label="Save as…", accelerator="Ctrl+Shift+S", command=self.save_as)
		f.add_separator()
		f.add_command(label="Add enemies…", command=self.add_types)
		f.add_command(label="Reload enemies", accelerator="F5", command=self.reload_types)
		f.add_separator()
		f.add_command(label="Export C header…", command=self.export_header)
		f.add_separator()
		f.add_command(label="Quit", accelerator="Ctrl+Q", command=self.quit)
		m.add_cascade(label="File", menu=f)
		t = tk.Menu(m, tearoff=False)
		t.add_command(label="Guess the solid tiles", command=self.guess_solid)
		t.add_command(label="Clear the solid tiles", command=self.clear_solid)
		m.add_cascade(label="Tiles", menu=t)
		s = tk.Menu(m, tearoff=False)
		s.add_command(label="Simulate / stop", accelerator="F8", command=self.toggle_sim)
		s.add_command(label="Pause", accelerator="F7", command=self.pause)
		s.add_command(label="Start again", accelerator="F9", command=self.restart_sim)
		s.add_separator()
		s.add_command(label="Player sprite…", command=self.choose_player_sprite)
		m.add_cascade(label="Simulate", menu=s)
		self.root.configure(menu=m)

	def _build_ui(self):
		root = self.root
		top = ttk.Frame(root, padding=(8, 6))
		top.pack(side="top", fill="x")
		self.tool = tk.StringVar(value="select")
		for key, label, k in TOOLS:
			ttk.Radiobutton(top, text="%s (%s)" % (label, k), value=key, variable=self.tool,
					command=self._tool_changed).pack(side="left", padx=(0, 8))
		self.snap_var = tk.BooleanVar(value=True)
		ttk.Checkbutton(top, text="Snap", variable=self.snap_var).pack(side="left", padx=(8, 0))
		self.show_solid = tk.BooleanVar(value=False)
		ttk.Checkbutton(top, text="Show solid", variable=self.show_solid, command=self._draw_overlay).pack(side="left", padx=(8, 0))
		ttk.Label(top, text="Zoom").pack(side="left", padx=(14, 4))
		self.zoom_var = tk.StringVar(value="2")
		z = ttk.Combobox(top, textvariable=self.zoom_var, values=("1", "2", "3"), width=3, state="readonly")
		z.pack(side="left")
		z.bind("<<ComboboxSelected>>", lambda e: self.set_zoom(int(self.zoom_var.get())))
		ttk.Label(top, text="Gravity").pack(side="left", padx=(14, 4))
		self.gravity_var = tk.StringVar(value=str(tmxmap.DEFAULT_GRAVITY))
		self.gravity_var.trace_add("write", self._gravity_changed)
		ttk.Spinbox(top, from_=0, to=64, textvariable=self.gravity_var, width=4).pack(side="left")
		self.sim_btn = ttk.Button(top, text="▶ Simulate", command=self.toggle_sim)
		self.sim_btn.pack(side="right")
		self.sleep_var = tk.BooleanVar(value=False)
		ttk.Checkbutton(top, text="Enemies sleep off screen", variable=self.sleep_var).pack(side="right", padx=8)

		self.status = ttk.Label(root, text="", anchor="w", padding=(8, 2))
		self.status.pack(side="bottom", fill="x")

		outer = ttk.PanedWindow(root, orient="vertical")
		outer.pack(fill="both", expand=True, padx=6, pady=(0, 4))
		main = ttk.PanedWindow(outer, orient="horizontal")
		outer.add(main, weight=5)

		left = ttk.Frame(main, padding=(0, 0, 6, 0))
		main.add(left, weight=0)
		ttk.Label(left, text="Enemies", font=("TkDefaultFont", 10, "bold")).pack(anchor="w")
		ttk.Style().configure("Types.Treeview", rowheight=32)
		self.types_view = ttk.Treeview(left, columns=("sprite",), show="tree headings", height=7, style="Types.Treeview")
		self.types_view.heading("#0", text="enemy")
		self.types_view.heading("sprite", text="sprite")
		self.types_view.column("#0", width=150)
		self.types_view.column("sprite", width=90)
		self.types_view.pack(fill="x")
		self.types_view.bind("<<TreeviewSelect>>", lambda e: self.tool.set("enemy") if self.types_view.selection() else None)
		row = ttk.Frame(left)
		row.pack(fill="x", pady=4)
		ttk.Button(row, text="Add…", command=self.add_types).pack(side="left")
		ttk.Button(row, text="Reload", command=self.reload_types).pack(side="left", padx=4)
		ttk.Button(row, text="Remove", command=self.remove_type).pack(side="left")
		ttk.Label(left, text="In the level", font=("TkDefaultFont", 10, "bold")).pack(anchor="w", pady=(10, 0))
		self.spawns_view = ttk.Treeview(left, columns=("x", "y"), show="tree headings", height=14)
		self.spawns_view.heading("#0", text="")
		self.spawns_view.heading("x", text="x")
		self.spawns_view.heading("y", text="y")
		self.spawns_view.column("#0", width=150)
		self.spawns_view.column("x", width=45, anchor="e")
		self.spawns_view.column("y", width=45, anchor="e")
		self.spawns_view.pack(fill="both", expand=True)
		self.spawns_view.bind("<<TreeviewSelect>>", self._spawn_list_select)
		ttk.Button(left, text="Delete", command=self.delete_selected).pack(anchor="w", pady=4)

		cf = ttk.Frame(main)
		main.add(cf, weight=1)
		self.canvas = tk.Canvas(cf, bg="#101318", highlightthickness=0, takefocus=1)
		xs = ttk.Scrollbar(cf, orient="horizontal", command=self.canvas.xview)
		ys = ttk.Scrollbar(cf, orient="vertical", command=self.canvas.yview)
		self.canvas.configure(xscrollcommand=xs.set, yscrollcommand=ys.set)
		self.canvas.grid(row=0, column=0, sticky="nsew")
		ys.grid(row=0, column=1, sticky="ns")
		xs.grid(row=1, column=0, sticky="ew")
		cf.rowconfigure(0, weight=1)
		cf.columnconfigure(0, weight=1)
		c = self.canvas
		c.bind("<Button-1>", self._press)
		c.bind("<B1-Motion>", self._motion)
		c.bind("<ButtonRelease-1>", self._release)
		c.bind("<Button-3>", self._right)
		c.bind("<Motion>", self._hover)
		c.bind("<MouseWheel>", lambda e: c.yview_scroll(-1 if e.delta > 0 else 1, "units"))
		c.bind("<Button-4>", lambda e: c.yview_scroll(-3, "units"))
		c.bind("<Button-5>", lambda e: c.yview_scroll(3, "units"))
		c.bind("<Shift-Button-4>", lambda e: c.xview_scroll(-3, "units"))
		c.bind("<Shift-Button-5>", lambda e: c.xview_scroll(3, "units"))

		lf = ttk.Frame(outer)
		outer.add(lf, weight=1)
		self.console = tk.Text(lf, height=7, wrap="word", font=self.font, bg="#fbfbf8", fg="#1c1c1c",
				       borderwidth=0, highlightthickness=0, padx=6, pady=4, state="disabled")
		cs = ttk.Scrollbar(lf, orient="vertical", command=self.console.yview)
		self.console.configure(yscrollcommand=cs.set)
		self.console.pack(side="left", fill="both", expand=True)
		cs.pack(side="right", fill="y")
		for tag, col in (("error", "#b3261e"), ("warning", "#9a6700"), ("ok", "#2e7d32"),
				 ("trace", "#1f4e9e"), ("dim", "#8a8a84")):
			self.console.tag_configure(tag, foreground=col)

	def _bind_keys(self):
		r = self.root
		r.bind("<Control-o>", lambda e: self.open())
		r.bind("<Control-s>", lambda e: self.save())
		r.bind("<Control-S>", lambda e: self.save_as())
		r.bind("<Control-q>", lambda e: self.quit())
		r.bind("<F5>", lambda e: self.reload_types())
		r.bind("<F7>", lambda e: self.pause())
		r.bind("<F8>", lambda e: self.toggle_sim())
		r.bind("<F9>", lambda e: self.restart_sim())
		r.bind("<Escape>", lambda e: self.stop_sim() if self.sim else None)
		r.bind("<KeyPress>", self._key_down)
		r.bind("<KeyRelease>", self._key_up)

	def _key_down(self, e):
		if self.sim:
			self.keys.add(e.keysym)
			if e.keysym in ("Left", "Right", "Up", "Down", "space"):
				return "break"
			return None
		if isinstance(e.widget, (tk.Entry, ttk.Entry, ttk.Spinbox, ttk.Combobox)):
			return None
		k = e.keysym.lower()
		for key, _, letter in TOOLS:
			if k == letter.lower():
				self.tool.set(key)
				self._tool_changed()
		if e.keysym in ("Delete", "BackSpace") and self.selected:
			self.delete_selected()
		return None

	def _key_up(self, e):
		self.keys.discard(e.keysym)

	def log(self, msg, tag=None):
		t = self.console
		t.configure(state="normal")
		t.insert("end", msg + "\n", tag or ())
		n = int(t.index("end-1c").split(".")[0])
		if n > 3000:
			t.delete("1.0", "%d.0" % (n - 2500))
		t.see("end")
		t.configure(state="disabled")

	def _update_title(self):
		name = os.path.basename(self.map.path) if self.map else "no map"
		self.root.title("maped — %s%s" % (name, " *" if self.dirty else ""))

	def _mark_dirty(self):
		if not self.dirty:
			self.dirty = True
			self._update_title()

	def gravity(self):
		try:
			return max(0, min(255, int(self.gravity_var.get())))
		except ValueError:
			return tmxmap.DEFAULT_GRAVITY

	def _gravity_changed(self, *_):
		if self.map and self.gravity() != self.map.gravity:
			self.map.gravity = self.gravity()
			self._mark_dirty()

	def _tool_changed(self):
		tips = {"select": "Click an enemy to choose it, drag to move it; Delete or right click takes it away.",
			"enemy": "Click to put the enemy chosen on the left (its feet where you click); right click takes one away.",
			"player": "Click where the player starts.",
			"solid": "Click a tile to make it, and all the tiles like it, solid or not (saved in the tile set)."}
		self.status.configure(text=tips[self.tool.get()])
		if self.tool.get() == "solid" and not self.show_solid.get():
			self.show_solid.set(True)
			self._draw_overlay()

	# ------------------------------------------------------------ files

	def open(self):
		if not self._confirm_discard():
			return
		p = filedialog.askopenfilename(title="Open a Tiled map", filetypes=[("Tiled maps", "*.tmx"), ("All files", "*")])
		if p:
			self.open_map(p)

	def open_map(self, p):
		self.stop_sim()
		try:
			m = tmxmap.TmxMap(p)
		except tmxmap.MapError as ex:
			messagebox.showerror("maped", "Couldn't open %s:\n%s" % (p, ex))
			return
		self.map = m
		self.selected = None
		self.dirty = False
		self.gravity_var.set(str(m.gravity))
		self.map_img = m.render()
		nsolid = sum(len(t.solid) for t in m.tilesets)
		self.log("Opened %s: %dx%d tiles of %dx%d, %d layers, %d enemies%s" % (
			p, m.w, m.h, m.tw, m.th, len(m.layers), sum(s.kind == "enemy" for s in m.spawns),
			"" if m.collision is not None else ", %d solid tiles" % nsolid), "dim")
		if m.collision is None and not nsolid:
			self.log("No tiles are solid yet: Tiles > Guess the solid tiles, or click them with the Solid tiles tool (T).",
				 "warning")
		for xml in sorted({s.xml for s in m.spawns if s.xml}):
			if xml not in self.types:
				if os.path.exists(xml):
					self.add_type(xml, quiet=True)
				else:
					self.log("The map's enemy %s isn't there" % xml, "warning")
		self.set_zoom(self.zoom, keep_view=False)
		self._refresh_spawn_list()
		self._update_title()

	def save(self):
		if not self.map:
			return False
		self.stop_sim()
		try:
			files = self.map.save()
		except OSError as ex:
			messagebox.showerror("maped", "Couldn't save:\n%s" % ex)
			return False
		self.dirty = False
		self._update_title()
		self.log("Saved %s" % ", ".join(files), "ok")
		return True

	def save_as(self):
		if not self.map:
			return False
		p = filedialog.asksaveasfilename(title="Save the map", defaultextension=".tmx", filetypes=[("Tiled maps", "*.tmx")],
						 initialdir=os.path.dirname(self.map.path), initialfile=os.path.basename(self.map.path))
		if not p:
			return False
		if os.path.dirname(os.path.abspath(p)) != os.path.dirname(self.map.path):
			messagebox.showwarning("maped", "The map's tile sets are found from where it is: keep it in the same folder, "
					       "or fix their paths in Tiled.")
		self.map.path = os.path.abspath(p)
		return self.save()

	def _confirm_discard(self):
		if not self.dirty:
			return True
		r = messagebox.askyesnocancel("maped", "Save the changes to %s first?" % os.path.basename(self.map.path))
		if r is None:
			return False
		return self.save() if r else True

	def quit(self):
		if self._confirm_discard():
			self.root.destroy()

	def export_header(self):
		"""The level's enemies as C, for enemyvm: their programs and where they start."""
		if not self.map:
			return
		used = []
		for s in self.map.spawns:
			t = self.types.get(s.xml) if s.kind == "enemy" else None
			if t and t.program and t not in used:
				used.append(t)
		if not used:
			messagebox.showinfo("maped", "There are no enemies (that compile) in the level.")
			return
		base = os.path.splitext(os.path.basename(self.map.path))[0]
		p = filedialog.asksaveasfilename(title="Export the level's enemies as C", defaultextension=".h",
						 filetypes=[("C headers", "*.h")], initialfile="%s_enemies.h" % base,
						 initialdir=os.path.dirname(self.map.path))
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
		rows = ["\t{ &enemy_%s, %d, %d }," % (names[self.types[s.xml]], s.x * 16, s.y * 16)
			for s in self.map.spawns if s.kind == "enemy" and self.types.get(s.xml) in names]
		pl = next((s for s in self.map.spawns if s.kind == "player"), None)
		table = ["/* The level's enemies, where they start: 1/16 pixels, x the middle and y the feet */",
			 "#ifndef LEVEL_ENEMY_DEFINED", "#define LEVEL_ENEMY_DEFINED",
			 "struct level_enemy {", "\tconst struct enemyvm_prog* prog;", "\tint16_t x, y;", "};", "#endif",
			 "static const struct level_enemy level_enemies[%d] = {" % len(rows)] + rows + ["};",
			 "#define LEVEL_N_ENEMIES\t%d" % len(rows), "#define LEVEL_GRAVITY\t%d" % self.map.gravity]
		if pl:
			table += ["#define LEVEL_PLAYER_X\t%d" % (pl.x * 16), "#define LEVEL_PLAYER_Y\t%d" % (pl.y * 16)]
		i = text.rindex("#endif")
		text = text[:i] + "\n".join(table) + "\n\n" + text[i:]
		with open(p, "w") as f:
			f.write(text)
		self.log("Wrote %s: %d kinds of enemy, %d in the level" % (p, len(enemies), len(rows)), "ok")

	# ------------------------------------------------------------ enemy types

	def add_types(self):
		ps = filedialog.askopenfilenames(title="Enemies (made with enemyed)", filetypes=[("Enemies", "*.xml"), ("All files", "*")])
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
		self._refresh_types()
		self._draw_spawns()
		return t

	def reload_types(self):
		for p in list(self.types):
			if os.path.exists(p):
				self.add_type(p, quiet=True)
		self.log("Reloaded %d enemies" % len(self.types), "dim")
		if self.sim:
			self.restart_sim()

	def remove_type(self):
		sel = self.types_view.selection()
		if not sel:
			return
		p = sel[0]
		if any(s.xml == p for s in self.map.spawns) if self.map else False:
			if not messagebox.askyesno("maped", "Take the %s enemies out of the level too?" % self.types[p].name):
				return
			self.map.spawns = [s for s in self.map.spawns if s.xml != p]
			self._mark_dirty()
			self._refresh_spawn_list()
		del self.types[p]
		self._refresh_types()
		self._draw_spawns()

	def _refresh_types(self):
		tv = self.types_view
		tv.delete(*tv.get_children())
		for p, t in sorted(self.types.items(), key=lambda kv: kv[1].name):
			tv.insert("", "end", iid=p, text=" " + t.name + (" ⚠" if t.error else ""), image=t.thumb(),
				  values=(t.enemy.sprite_name or "-",))

	def _chosen_type(self):
		sel = self.types_view.selection()
		return self.types.get(sel[0]) if sel else None

	# ------------------------------------------------------------ drawing

	def set_zoom(self, z, keep_view=True):
		self.zoom = z
		self.zoom_var.set(str(z))
		for t in self.types.values():
			t._images = {k: v for k, v in t._images.items() if k == "thumb"}
		self.player_images.clear()
		if not self.map:
			return
		fx, fy = self.canvas.xview()[0], self.canvas.yview()[0]
		c = self.canvas
		c.delete("all")
		W, H = self.map.px_w * z, self.map.px_h * z
		self._map_photo = ImageTk.PhotoImage(self.map_img.resize((W, H), Image.NEAREST))
		c.create_image(0, 0, anchor="nw", image=self._map_photo, tags="map")
		c.configure(scrollregion=(0, 0, W, H))
		self._overlay_photo = None
		self._draw_overlay()
		self._draw_spawns()
		if keep_view:
			c.xview_moveto(fx)
			c.yview_moveto(fy)

	def _draw_overlay(self):
		c = self.canvas
		c.delete("solid")
		if not self.map or not self.show_solid.get():
			return
		z = self.zoom
		im = self.map.solid_overlay()
		self._overlay_photo = ImageTk.PhotoImage(im.resize((im.width * z, im.height * z), Image.NEAREST))
		c.create_image(0, 0, anchor="nw", image=self._overlay_photo, tags="solid")
		c.tag_raise("spawn")
		c.tag_raise("dyn")

	def _spawn_box(self, s):
		"""pixels: (l, t, r, b)"""
		if s.kind == "player":
			return (s.x - PLAYER_W // 2, s.y - PLAYER_H, s.x + PLAYER_W // 2, s.y)
		t = self.types.get(s.xml)
		w, h = t.size() if t else (16, 16)
		return (s.x - w // 2, s.y - h, s.x - w // 2 + w, s.y)

	def _draw_spawns(self):
		c = self.canvas
		c.delete("spawn")
		if not self.map or self.sim:
			return
		z = self.zoom
		for s in self.map.spawns:
			l, t, r, b = self._spawn_box(s)
			if s.kind == "player":
				self._draw_player(l, t, r, b, "spawn")
			else:
				ty = self.types.get(s.xml)
				if ty:
					c.create_image(l * z, t * z, anchor="nw", image=ty.image(ty.start[0], ty.start[1], z), tags="spawn")
					label = ty.name
				else:
					c.create_rectangle(l * z, t * z, r * z, b * z, outline="#ff4fd8", dash=(2, 2), tags="spawn")
					label = (s.name or "?") + " (not loaded)"
				c.create_text((l + r) / 2 * z, t * z - 7, text=label, fill="#ffe8a0", font=("TkDefaultFont", 8), tags="spawn")
			if s is self.selected:
				c.create_rectangle(l * z - 3, t * z - 3, r * z + 3, b * z + 3, outline="#ffd34f", width=2, tags="spawn")
			c.create_oval(s.x * z - 2, s.y * z - 2, s.x * z + 2, s.y * z + 2, fill="#ffd34f", outline="", tags="spawn")

	def _draw_player(self, l, t, r, b, tag, blink=False, sim_player=None):
		c, z = self.canvas, self.zoom
		if self.player_sprite and sim_player is not None:
			img = self._player_image(sim_player)
			if img:
				w, h = img.width() // z, img.height() // z
				x = (l + r) // 2
				if not blink:
					c.create_image((x - w // 2) * z, (b - h) * z, anchor="nw", image=img, tags=tag)
				return
		if blink:
			return
		c.create_rectangle(l * z, t * z, r * z, b * z, outline="#7fb3ff", width=2, fill="#20304a", stipple="gray50", tags=tag)
		c.create_text((l + r) / 2 * z, (t + b) / 2 * z, text="P", fill="#cfe2ff", font=("TkDefaultFont", 9, "bold"), tags=tag)

	def _player_image(self, p):
		spr = self.player_sprite
		right = p.facing > 0
		if not p.flags & enemyhost.F_GROUND:
			anim = sf.ANIM_NAMES.index("jump right")
		elif p.vx:
			anim = 0
		else:
			anim = sf.ANIM_NAMES.index("still right")
		anim += 0 if right else 10
		a = spr.anims[anim]
		if not a.has_content():
			anim = 0 if right else 10
			a = spr.anims[anim]
		i = (p.t // 6) % max(1, a.num_frames) if anim % 10 == 0 else 0
		f = a.frames[i]
		if f.is_empty():
			return None
		key = (anim, i, self.zoom)
		if key not in self.player_images:
			im = Image.frombytes("P", (f.w, f.h), bytes(f.data))
			im.putpalette(sf.flat_palette(self.player_palette))
			im = im.convert("RGBA")
			im.putalpha(Image.frombytes("L", (f.w, f.h), bytes(255 if v else 0 for v in f.data)))
			z = self.zoom
			self.player_images[key] = ImageTk.PhotoImage(im.resize((f.w * z, f.h * z), Image.NEAREST))
		return self.player_images[key]

	def view_px(self):
		"""What the canvas shows, in map pixels: (l, t, r, b)."""
		c, z = self.canvas, self.zoom
		l, t = c.canvasx(0) / z, c.canvasy(0) / z
		return (int(l), int(t), int(l + c.winfo_width() / z), int(t + c.winfo_height() / z))

	def _refresh_spawn_list(self):
		tv = self.spawns_view
		tv.delete(*tv.get_children())
		if not self.map:
			return
		for i, s in enumerate(self.map.spawns):
			if s.kind == "player":
				name = "player start"
			else:
				t = self.types.get(s.xml)
				name = t.name if t else (s.name or "?") + " (not loaded)"
			tv.insert("", "end", iid=str(i), text=name, values=(s.x, s.y))
		if self.selected in self.map.spawns:
			iid = str(self.map.spawns.index(self.selected))
			tv.selection_set(iid)
			tv.see(iid)

	def _spawn_list_select(self, _):
		sel = self.spawns_view.selection()
		if not sel or not self.map:
			return
		s = self.map.spawns[int(sel[0])]
		if s is not self.selected:
			self.selected = s
			self._draw_spawns()
			self._scroll_to(s.x, s.y)

	def _scroll_to(self, x, y):
		z = self.zoom
		l, t, r, b = self.view_px()
		if l <= x <= r and t <= y <= b:
			return
		self._centre_on(x, y)

	def _centre_on(self, x, y):
		c, z = self.canvas, self.zoom
		W, H = self.map.px_w * z, self.map.px_h * z
		c.xview_moveto(max(0, x * z - c.winfo_width() / 2) / W)
		c.yview_moveto(max(0, y * z - c.winfo_height() / 2) / H)

	# ------------------------------------------------------------ the mouse

	def _map_pos(self, e):
		z = self.zoom
		return int(self.canvas.canvasx(e.x) // z), int(self.canvas.canvasy(e.y) // z)

	def _snap(self, x, y):
		if not self.snap_var.get() or not self.map:
			return x, y
		hw, th = max(1, self.map.tw // 2), self.map.th
		return (x + hw // 2) // hw * hw, (y + th // 2) // th * th

	def _spawn_at(self, x, y):
		for s in reversed(self.map.spawns):
			l, t, r, b = self._spawn_box(s)
			if l - 2 <= x <= r + 2 and t - 2 <= y <= b + 2:
				return s
		return None

	def _press(self, e):
		self.canvas.focus_set()
		if not self.map:
			return
		x, y = self._map_pos(e)
		if self.sim:
			who = self.sim.hit_at(x, y)
			if who:
				self.log("frame %d: hit %s" % (self.sim.frame, who), "dim")
			return
		tool = self.tool.get()
		if tool == "select":
			s = self._spawn_at(x, y)
			self.selected = s
			if s:
				self.drag = (s, x - s.x, y - s.y, s.x, s.y)
			self._draw_spawns()
			self._refresh_spawn_list()
		elif tool == "enemy":
			t = self._chosen_type()
			if not t:
				self.status.configure(text="Choose an enemy on the left first (or Add… one)")
				return
			sx, sy = self._snap(x, y)
			s = tmxmap.Spawn("enemy", sx, sy, t.path, t.name)
			self.map.spawns.append(s)
			self.selected = s
			self.drag = (s, x - sx, y - sy, sx, sy)
			self._mark_dirty()
			self._draw_spawns()
			self._refresh_spawn_list()
		elif tool == "player":
			sx, sy = self._snap(x, y)
			s = next((q for q in self.map.spawns if q.kind == "player"), None)
			if s:
				s.x, s.y = sx, sy
			else:
				s = tmxmap.Spawn("player", sx, sy)
				self.map.spawns.append(s)
			self.selected = s
			self._mark_dirty()
			self._draw_spawns()
			self._refresh_spawn_list()
		elif tool == "solid":
			self._toggle_solid(x, y)

	def _motion(self, e):
		if not self.drag or self.sim:
			return
		s, ox, oy, _, _ = self.drag
		x, y = self._map_pos(e)
		nx, ny = self._snap(x - ox, y - oy)
		nx = max(0, min(self.map.px_w, nx))
		ny = max(0, min(self.map.px_h, ny))
		if (nx, ny) != (s.x, s.y):
			s.x, s.y = nx, ny
			self._draw_spawns()

	def _release(self, e):
		if self.drag:
			s, _, _, x0, y0 = self.drag
			if (s.x, s.y) != (x0, y0):
				self._mark_dirty()
			self.drag = None
			self._refresh_spawn_list()

	def _right(self, e):
		if not self.map or self.sim:
			return
		x, y = self._map_pos(e)
		s = self._spawn_at(x, y)
		if s:
			self.selected = s
			self.delete_selected()

	def _hover(self, e):
		if not self.map or self.sim:
			return
		x, y = self._map_pos(e)
		if not (0 <= x < self.map.px_w and 0 <= y < self.map.px_h):
			return
		tx, ty = x // self.map.tw, y // self.map.th
		ts, local = self.map.top_tile(tx, ty)
		what = "tile %d%s" % (local, " (solid)" if self.map.solid(tx, ty) else "") if ts else "no tile"
		s = self._spawn_at(x, y)
		self.status.configure(text="%d, %d  ·  cell %d, %d: %s%s" % (
			x, y, tx, ty, what, "  ·  %s" % (self.types[s.xml].name if s and s.xml in self.types else
							s.kind if s else "") if s else ""))

	def delete_selected(self):
		if self.selected and self.map and self.selected in self.map.spawns:
			self.map.spawns.remove(self.selected)
			self.selected = None
			self._mark_dirty()
			self._draw_spawns()
			self._refresh_spawn_list()

	# ------------------------------------------------------------ solid tiles

	def _toggle_solid(self, x, y):
		m = self.map
		if m.collision is not None:
			self.status.configure(text="This map has a collision layer: edit that in Tiled")
			return
		tx, ty = x // m.tw, y // m.th
		ts, local = m.top_tile(tx, ty)
		if not ts:
			return
		on = local not in ts.solid
		ts.set_solid(local, on)
		m.solids_changed()
		self._mark_dirty()
		self._draw_overlay()
		self.status.configure(text="Tile %d of %s is %s" % (local, ts.name or "the tile set", "solid" if on else "open"))

	def guess_solid(self):
		if not self.map:
			return
		if self.map.collision is not None:
			messagebox.showinfo("maped", "This map has a collision layer, which says what's solid.")
			return
		if any(t.solid for t in self.map.tilesets) and not messagebox.askyesno(
				"maped", "Guess again, forgetting which tiles are solid now?"):
			return
		for t in self.map.tilesets:
			t.guess_solid()
		self.map.solids_changed()
		self._mark_dirty()
		self.show_solid.set(True)
		self._draw_overlay()
		self.log("Guessed: %d tiles are solid (where at least half the pixels aren't sky blue, dark or "
			 "see-through). Click tiles with the Solid tiles tool (T) to change them." % sum(
				 len(t.solid) for t in self.map.tilesets), "dim")

	def clear_solid(self):
		if not self.map:
			return
		for t in self.map.tilesets:
			if t.solid:
				t.solid = set()
				t.dirty = True
		self.map.solids_changed()
		self._mark_dirty()
		self._draw_overlay()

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
		self.canvas.delete("spawn")
		self.sim_btn.configure(text="■ Stop")
		self.canvas.focus_set()
		self.log("Simulating %d enemies: the arrows move the player, Up or Space jumps; land on an enemy (or click it) "
			 "to hit it. Esc stops." % len(self.sim.enemies), "dim")
		self._draw_sim()

	def stop_sim(self):
		if not self.sim:
			return
		self.sim = None
		self.running = False
		self.sim_btn.configure(text="▶ Simulate")
		self.canvas.delete("dyn")
		self._draw_spawns()
		self.status.configure(text="")

	def pause(self):
		if self.sim:
			self.running = not self.running
			if not self.running:
				self.status.configure(text="Paused (F7)")

	def restart_sim(self):
		if self.sim:
			self.stop_sim()
			self.start_sim()

	def choose_player_sprite(self):
		p = filedialog.askopenfilename(title="The player's sprite", filetypes=[("Sprites", "*.spr *.SPR *.xml"), ("All files", "*")])
		if not p:
			return
		try:
			self.player_sprite = sf.load_sprite(p)
		except Exception as ex:
			messagebox.showerror("maped", str(ex))
			return
		self.player_palette = sf.sprite_palette(self.player_sprite, p)
		self.player_images.clear()
		self.log("The player looks like %s (its box stays %dx%d)" % (os.path.basename(p), PLAYER_W, PLAYER_H), "dim")

	def _tick(self):
		now = time.perf_counter()
		if not hasattr(self, "_due") or now - self._due > 0.25:
			self._due = now
		if self.sim and self.running:
			self.sim.step(self.keys)
			self._draw_sim()
		self._due += FRAME_MS / 1000
		self.root.after(max(1, int((self._due - time.perf_counter()) * 1000)), self._tick)

	def _draw_sim(self):
		c, z, sim = self.canvas, self.zoom, self.sim
		c.delete("dyn")
		for sp, t, a, _, _ in sim.live():
			l, tp, r, b = a.box()
			c.create_image(l * z, tp * z, anchor="nw", image=t.image(a.anim, a.frame_i, z), tags="dyn")
		p = sim.player
		pl, pt, pr, pb = (v >> 4 for v in p.box16())
		self._draw_player(pl, pt, pr, pb, "dyn", blink=bool(p.hurt and (p.hurt // 4) % 2), sim_player=p)
		# follow the player
		x, y = p.x >> 4, (p.y >> 4) - PLAYER_H // 2
		l, t, r, b = self.view_px()
		mx, my = (r - l) // 4, (b - t) // 4
		if not (l + mx <= x <= r - mx and t + my <= y <= b - my):
			self._centre_on(x, y)
		live = len(sim.live())
		self.status.configure(text="frame %d · %d of %d enemies · %d VM instructions this frame (one loop: most %d) · "
				       "stomped %d · hurt %d%s" % (
					       sim.frame, live, len(sim.enemies), sim.insns, sim.most, sim.stomps, sim.hurts,
					       "" if self.running else " · paused"))


def main():
	root = tk.Tk()
	root.geometry("1500x900")
	try:
		ttk.Style().theme_use("clam")
	except tk.TclError:
		pass
	MapEd(root, sys.argv[1:])
	root.mainloop()


if __name__ == "__main__":
	main()
