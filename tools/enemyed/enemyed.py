#!/usr/bin/env python3
"""enemyed: an enemy editor. An enemy is a sprite (a .spr, as tools/spriter
makes) and two C functions that move it,

	void setup(struct enemyed* s);
	void loop(struct enemyed* s, uint16_t gravity);

compiled with clang for slurm16 and run in the game by a virtual slurm16
(include/enemyed.h, include/enemyvm.h, common/enemyvm/enemyvm.c). The
editor compiles them, runs them on a little test level, and saves the
enemy as XML: the sprite's name, the scripts, and the machine code.

	python3 enemyed.py [enemy.xml | sprite.spr]
"""
import os
import re
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, filedialog, messagebox, simpledialog

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "spriter"))

from PIL import Image, ImageTk

import sprfile as sf
import enemyhost
import enemyxml
import scriptc
import slurmvm

FRAME_MS = 1000 / 60		# the preview runs at the game's 60 frames a second
PLAY_W, PLAY_H = 320, 192	# the test level, pixels
ZOOM = 2
FALL_OUT = PLAY_H + 64		# below this an enemy has fallen out of the level

# The test level: solid boxes, pixels (left, top, right, bottom), exclusive
LEVEL = [
	(0, 176, 200, 192), (232, 176, 320, 192),	# the floor, with a pit
	(0, 0, 8, 176), (312, 0, 320, 176),		# the walls
	(56, 124, 136, 132),				# ledges
	(184, 84, 264, 92),
	(264, 160, 312, 176),				# a step
]
SPAWN = (96, 100)		# where the enemy starts (it drops onto the ledge)
PLAYER = (220, 176)		# where the player stands, until the mouse moves it

FLAG_NAMES = enemyhost.FLAG_NAMES

UNIT_TITLES = {"setup": "setup()", "loop": "loop()", "shared": "shared"}
UNIT_ORDER = ("setup", "loop", "shared")

# Syntax colours
C_KEYWORDS = ("if else while for do switch case default break continue return goto sizeof "
	      "static const volatile struct union enum typedef extern register inline").split()
C_TYPES = ("void char short int long signed unsigned int8_t uint8_t int16_t uint16_t int32_t "
	   "uint32_t int64_t uint64_t size_t").split()
STYLE = {
	"comment": {"foreground": "#6a8759"},
	"string": {"foreground": "#a0522d"},
	"keyword": {"foreground": "#1f4e9e"},
	"type": {"foreground": "#00787a"},
	"number": {"foreground": "#7a3e9d"},
	"macro": {"foreground": "#b05c00"},
	"preproc": {"foreground": "#9c2a7a"},
}
TOKENS = re.compile(r"(?P<comment>/\*.*?(?:\*/|$)|//[^\n]*)|(?P<string>\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*')"
		    r"|(?P<preproc>^[ \t]*#[^\n]*)|(?P<number>\b(?:0x[0-9a-fA-F]+|\d+)[uUlL]*\b)"
		    r"|(?P<word>\b[A-Za-z_]\w*\b)", re.S | re.M)


def s16(v):
	return v - 0x10000 if v & 0x8000 else v


def frame_image(sprite, palette, cache, anim, i):
	"""A frame of a sprite, zoomed for the preview (None if it's empty)."""
	key = (anim, i)
	if key not in cache:
		f = None
		if sprite and 0 <= anim < sf.NUM_ANIMS:
			a = sprite.anims[anim]
			f = a.frames[i % max(1, a.num_frames)]
			f = None if f.is_empty() else f
		if not f:
			return None
		im = Image.frombytes("P", (f.w, f.h), bytes(f.data))
		im.putpalette(sf.flat_palette(palette))
		im = im.convert("RGBA")
		im.putalpha(Image.frombytes("L", (f.w, f.h), bytes(255 if v else 0 for v in f.data)))
		cache[key] = ImageTk.PhotoImage(im.resize((f.w * ZOOM, f.h * ZOOM), Image.NEAREST))
	return cache[key]


class Bullet:
	"""What an enemy fires: another enemy's XML, compiled, and its sprite."""

	def __init__(self, path):
		e = enemyxml.load(path)
		self.name = e.name
		self.program = e.compiled()
		self.sprite = None
		self.palette = sf.default_palette()
		self.images = {}
		self.warning = None
		if e.sprite_file and os.path.exists(e.sprite_file):
			self.sprite = sf.load_sprite(e.sprite_file)
			self.palette = sf.sprite_palette(self.sprite, e.sprite_file)
		elif e.sprite_file:
			self.warning = "its sprite %s isn't there" % e.sprite_file
		if e.bullet_file:
			self.warning = "it fires %s, which the preview doesn't (maped does)" % os.path.basename(e.bullet_file)


# ================================================================ code editor

class CodeEditor(ttk.Frame):
	"""A C editor: line numbers, colours, auto-indent, error marks."""

	def __init__(self, master, font, on_change):
		super().__init__(master)
		self.font, self.on_change = font, on_change
		self.marks = {}			# line: ("error" | "warning", message)
		self._loading = False
		self._hl_job = None
		tab = font.measure("0" * 8)
		self.gutter = tk.Canvas(self, width=44, highlightthickness=0, bg="#f0f0ec")
		self.text = tk.Text(self, wrap="none", undo=True, maxundo=-1, font=font, tabs=(tab,),
				    bg="#fdfdfb", fg="#1c1c1c", insertbackground="#000", selectbackground="#c6d8f0",
				    padx=6, pady=4, borderwidth=0, highlightthickness=0)
		ys = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
		xs = ttk.Scrollbar(self, orient="horizontal", command=self.text.xview)
		self.text.configure(yscrollcommand=lambda a, b: (ys.set(a, b), self._redraw_gutter()),
				    xscrollcommand=xs.set)
		self.gutter.grid(row=0, column=0, sticky="ns")
		self.text.grid(row=0, column=1, sticky="nsew")
		ys.grid(row=0, column=2, sticky="ns")
		xs.grid(row=1, column=1, sticky="ew")
		self.rowconfigure(0, weight=1)
		self.columnconfigure(1, weight=1)
		for tag, opts in STYLE.items():
			self.text.tag_configure(tag, **opts)
		self.text.tag_configure("error", background="#fbdada")
		self.text.tag_configure("warning", background="#fbf0c8")
		self.text.tag_raise("sel")
		self.text.bind("<<Modified>>", self._modified)
		self.text.bind("<Configure>", lambda e: self._redraw_gutter())
		self.text.bind("<Return>", self._return)
		self.text.bind("<KeyPress-braceright>", self._close_brace)
		self.text.bind("<Control-z>", lambda e: self._undo(False))
		self.text.bind("<Control-y>", lambda e: self._undo(True))
		self.text.bind("<Control-Z>", lambda e: self._undo(True))
		self.text.bind("<Control-a>", lambda e: (self.text.tag_add("sel", "1.0", "end"), "break")[1])

	def get(self):
		return self.text.get("1.0", "end-1c")

	def set(self, s):
		self._loading = True
		self.text.delete("1.0", "end")
		self.text.insert("1.0", s)
		self.text.edit_reset()
		self.text.edit_modified(False)
		self._loading = False
		self.set_marks({})
		self.highlight()

	def _modified(self, _):
		if not self.text.edit_modified():
			return
		self.text.edit_modified(False)
		if self._loading:
			return
		if self.marks:
			self.set_marks({})	# out of date now
		self.on_change()
		if self._hl_job:
			self.after_cancel(self._hl_job)
		self._hl_job = self.after(150, self.highlight)
		self._redraw_gutter()

	def _undo(self, redo):
		try:
			self.text.edit_redo() if redo else self.text.edit_undo()
		except tk.TclError:
			pass
		return "break"

	def _return(self, _):
		line = self.text.get("insert linestart", "insert")
		indent = re.match(r"[ \t]*", line).group(0)
		if line.rstrip().endswith("{"):
			indent += "\t"
		self.text.delete("sel.first", "sel.last") if self.text.tag_ranges("sel") else None
		self.text.insert("insert", "\n" + indent)
		self.text.see("insert")
		return "break"

	def _close_brace(self, _):
		before = self.text.get("insert linestart", "insert")
		if before and before.strip() == "" and before.endswith("\t"):
			self.text.delete("insert-1c")
		self.text.insert("insert", "}")
		return "break"

	def highlight(self):
		self._hl_job = None
		t = self.text
		for tag in STYLE:
			t.tag_remove(tag, "1.0", "end")
		s = self.get()
		for m in TOKENS.finditer(s):
			kind = m.lastgroup
			if kind == "word":
				w = m.group()
				kind = ("keyword" if w in C_KEYWORDS else "type" if w in C_TYPES else
					"macro" if w.startswith("ENEMYED_") or w in ("NULL", "true", "false") else None)
				if not kind:
					continue
			t.tag_add(kind, "1.0+%dc" % m.start(), "1.0+%dc" % m.end())

	def set_marks(self, marks):
		"""marks: {line: (severity, message)}"""
		self.marks = dict(marks)
		self.text.tag_remove("error", "1.0", "end")
		self.text.tag_remove("warning", "1.0", "end")
		for line, (sev, _) in self.marks.items():
			self.text.tag_add("error" if sev == "error" else "warning", "%d.0" % line, "%d.0+1line" % line)
		self._redraw_gutter()

	def goto(self, line, col=1):
		idx = "%d.%d" % (line, max(0, col - 1))
		self.text.mark_set("insert", idx)
		self.text.see(idx)
		self.text.focus_set()

	def _redraw_gutter(self):
		c = self.gutter
		c.delete("all")
		i = self.text.index("@0,0")
		while True:
			d = self.text.dlineinfo(i)
			if d is None:
				break
			n = int(i.split(".")[0])
			y = d[1]
			if n in self.marks:
				col = "#d23c3c" if self.marks[n][0] == "error" else "#d89a00"
				c.create_oval(4, y + d[3] / 2 - 4, 12, y + d[3] / 2 + 4, fill=col, outline="")
			c.create_text(40, y, anchor="ne", text=str(n), fill="#9a9a94", font=self.font)
			nxt = self.text.index("%s+1line" % i)
			if nxt == i:
				break
			i = nxt


# ================================================================ the editor

class EnemyEd:
	def __init__(self, root, path=None):
		self.root = root
		self.enemy = enemyxml.Enemy()
		self.path = None
		self.dirty = False
		self.program = None		# what the preview runs
		self.compiled_key = None	# the source it was compiled from
		self.sprite = None
		self.palette = sf.default_palette()
		self.images = {}		# (anim, frame): PhotoImage
		self.actor = None		# the enemy in the preview (enemyhost.Actor)
		self.bullet = None		# what it fires: a Bullet, or None
		self.bullets = []		# the bullets in the preview: Actors
		self.ended = None
		self.world = enemyhost.RectWorld(LEVEL)
		self.running = False
		self.spawn = (SPAWN[0] * 16, SPAWN[1] * 16)
		self.player = (PLAYER[0] * 16, PLAYER[1] * 16)
		self.hit_next = False
		self.listing_lines = {}		# address: line in the machine code tab
		self.font = tkfont.Font(family="DejaVu Sans Mono", size=10)
		if "DejaVu Sans Mono" not in tkfont.families():
			self.font = tkfont.nametofont("TkFixedFont")

		self._build_menu()
		self._build_ui()
		self._bind_keys()
		root.protocol("WM_DELETE_WINDOW", self.quit)

		if path and path.lower().endswith(".spr"):
			self.load_enemy(enemyxml.Enemy())
			self.set_sprite(path)
		elif path:
			self.open_path(path)
		else:
			self.load_enemy(enemyxml.Enemy())
		self.root.after(16, self._tick)

	# ------------------------------------------------------------ UI

	def _build_menu(self):
		m = tk.Menu(self.root)
		f = tk.Menu(m, tearoff=False)
		f.add_command(label="New", accelerator="Ctrl+N", command=self.new)
		f.add_command(label="Open…", accelerator="Ctrl+O", command=self.open)
		f.add_command(label="Save", accelerator="Ctrl+S", command=self.save)
		f.add_command(label="Save as…", accelerator="Ctrl+Shift+S", command=self.save_as)
		f.add_separator()
		f.add_command(label="Sprite…", command=self.choose_sprite)
		f.add_command(label="Bullet…", command=self.choose_bullet)
		f.add_command(label="No bullet", command=self.clear_bullet)
		f.add_command(label="Palette…", command=self.choose_palette)
		f.add_separator()
		f.add_command(label="Export C header…", command=self.export_header)
		f.add_separator()
		f.add_command(label="Quit", accelerator="Ctrl+Q", command=self.quit)
		m.add_cascade(label="File", menu=f)
		b = tk.Menu(m, tearoff=False)
		b.add_command(label="Compile", accelerator="F5", command=self.compile)
		b.add_command(label="Compile → XML", accelerator="F6", command=self.compile_to_xml)
		m.add_cascade(label="Build", menu=b)
		r = tk.Menu(m, tearoff=False)
		r.add_command(label="Run / stop", accelerator="F8", command=self.toggle_run)
		r.add_command(label="Step a frame", accelerator="F10", command=self.step_once)
		r.add_command(label="Start again", accelerator="F9", command=self.restart)
		m.add_cascade(label="Run", menu=r)
		h = tk.Menu(m, tearoff=False)
		h.add_command(label="struct enemyed…", command=self.show_header)
		m.add_cascade(label="Help", menu=h)
		self.root.configure(menu=m)

	def _build_ui(self):
		root = self.root
		top = ttk.Frame(root, padding=(8, 6))
		top.pack(side="top", fill="x")
		ttk.Label(top, text="Enemy").pack(side="left")
		self.name_var = tk.StringVar()
		self.name_var.trace_add("write", self._name_changed)
		ttk.Entry(top, textvariable=self.name_var, width=16).pack(side="left", padx=(4, 14))
		ttk.Label(top, text="Sprite").pack(side="left")
		self.sprite_label = ttk.Label(top, text="(none)", width=30, foreground="#444")
		self.sprite_label.pack(side="left", padx=4)
		ttk.Button(top, text="Sprite…", command=self.choose_sprite).pack(side="left")
		ttk.Label(top, text="Bullet").pack(side="left", padx=(14, 4))
		self.bullet_label = ttk.Label(top, text="(none)", width=18, foreground="#444")
		self.bullet_label.pack(side="left")
		ttk.Button(top, text="Bullet…", command=self.choose_bullet).pack(side="left", padx=(4, 0))
		ttk.Button(top, text="✕", width=2, command=self.clear_bullet).pack(side="left", padx=(2, 0))
		ttk.Label(top, text="Stack").pack(side="left", padx=(14, 4))
		self.stack_var = tk.StringVar(value=str(scriptc.DEFAULT_STACK))
		self.stack_var.trace_add("write", self._stack_changed)
		ttk.Spinbox(top, from_=16, to=4096, increment=16, textvariable=self.stack_var, width=6).pack(side="left")
		ttk.Label(top, text="bytes").pack(side="left", padx=(4, 0))
		ttk.Button(top, text="Compile → XML", command=self.compile_to_xml).pack(side="right")
		ttk.Button(top, text="Compile", command=self.compile).pack(side="right", padx=6)

		self.status = ttk.Label(root, text="", anchor="w", padding=(8, 2))
		self.status.pack(side="bottom", fill="x")

		main = ttk.PanedWindow(root, orient="horizontal")
		main.pack(fill="both", expand=True, padx=6, pady=(0, 4))

		# left: the code, and below it the output and the machine code
		left = ttk.PanedWindow(main, orient="vertical")
		main.add(left, weight=3)
		self.tabs = ttk.Notebook(left)
		left.add(self.tabs, weight=3)
		self.editors = {}
		for u in UNIT_ORDER:
			ed = CodeEditor(self.tabs, self.font, self._source_changed)
			self.tabs.add(ed, text=UNIT_TITLES[u])
			self.editors[u] = ed
		bottom = ttk.Notebook(left)
		left.add(bottom, weight=1)
		self.console = self._text_pane(bottom, "Output")
		self.listing = self._text_pane(bottom, "Machine code")
		self.bottom_tabs = bottom
		for t in (self.console, self.listing):
			t.tag_configure("error", foreground="#b3261e")
			t.tag_configure("warning", foreground="#9a6700")
			t.tag_configure("ok", foreground="#2e7d32")
			t.tag_configure("trace", foreground="#1f4e9e")
			t.tag_configure("dim", foreground="#8a8a84")
			t.tag_configure("label", foreground="#1f4e9e")
			t.tag_configure("here", background="#fbdada")
		self.console.tag_configure("link", underline=True)
		self.console.tag_bind("link", "<Button-1>", self._console_click)
		self.console.tag_bind("link", "<Enter>", lambda e: self.console.configure(cursor="hand2"))
		self.console.tag_bind("link", "<Leave>", lambda e: self.console.configure(cursor=""))

		# right: the preview, and the struct
		right = ttk.Frame(main, padding=(6, 0, 0, 0))
		main.add(right, weight=2)
		self.canvas = tk.Canvas(right, width=PLAY_W * ZOOM, height=PLAY_H * ZOOM, bg="#1b1f2a",
					highlightthickness=0, cursor="crosshair")
		self.canvas.pack(side="top", anchor="w")
		self.canvas.bind("<Motion>", self._canvas_motion)
		self.canvas.bind("<Button-1>", self._canvas_click)
		self.canvas.bind("<Button-3>", self._canvas_place)
		ctl = ttk.Frame(right, padding=(0, 6))
		ctl.pack(side="top", fill="x")
		self.run_btn = ttk.Button(ctl, text="▶ Run", width=8, command=self.toggle_run)
		self.run_btn.pack(side="left")
		ttk.Button(ctl, text="Step", command=self.step_once).pack(side="left", padx=4)
		ttk.Button(ctl, text="Start again", command=self.restart).pack(side="left")
		ttk.Label(ctl, text="Gravity").pack(side="left", padx=(14, 4))
		self.gravity_var = tk.StringVar(value="4")
		ttk.Spinbox(ctl, from_=0, to=64, textvariable=self.gravity_var, width=4).pack(side="left")
		self.follow_var = tk.BooleanVar(value=True)
		ttk.Checkbutton(ctl, text="The mouse is the player", variable=self.follow_var).pack(side="left", padx=(14, 0))
		self.boxes_var = tk.BooleanVar(value=False)
		ttk.Checkbutton(ctl, text="Boxes", variable=self.boxes_var, command=self.draw).pack(side="left", padx=(8, 0))
		ttk.Label(right, text="Click the enemy to hit it; right click to start it somewhere else.",
			  foreground="#666").pack(side="top", anchor="w")
		self.stats = ttk.Label(right, text="", foreground="#444", padding=(0, 4))
		self.stats.pack(side="top", anchor="w")

		cols = ("value", "about")
		tv = ttk.Treeview(right, columns=cols, show="tree headings", height=len(scriptc.FIELDS))
		tv.heading("#0", text="struct enemyed")
		tv.heading("value", text="value")
		tv.heading("about", text="")
		tv.column("#0", width=130, stretch=False)
		tv.column("value", width=70, anchor="e", stretch=False)
		tv.column("about", width=260)
		for name, *_ in scriptc.FIELDS:
			tv.insert("", "end", iid=name, text=name, values=("", ""))
		tv.pack(side="top", fill="both", expand=True)
		tv.bind("<Double-1>", self._poke_field)
		self.fields_view = tv

	def _text_pane(self, nb, title):
		f = ttk.Frame(nb)
		t = tk.Text(f, height=8, wrap="none", font=self.font, bg="#fbfbf8", fg="#1c1c1c", borderwidth=0,
			    highlightthickness=0, padx=6, pady=4, state="disabled")
		ys = ttk.Scrollbar(f, orient="vertical", command=t.yview)
		t.configure(yscrollcommand=ys.set)
		t.pack(side="left", fill="both", expand=True)
		ys.pack(side="right", fill="y")
		nb.add(f, text=title)
		return t

	def _bind_keys(self):
		r = self.root
		r.bind("<Control-n>", lambda e: self.new())
		r.bind("<Control-o>", lambda e: self.open())
		r.bind("<Control-s>", lambda e: self.save())
		r.bind("<Control-S>", lambda e: self.save_as())
		r.bind("<Control-q>", lambda e: self.quit())
		r.bind("<F5>", lambda e: self.compile())
		r.bind("<F6>", lambda e: self.compile_to_xml())
		r.bind("<F8>", lambda e: self.toggle_run())
		r.bind("<F9>", lambda e: self.restart())
		r.bind("<F10>", lambda e: self.step_once())

	# ------------------------------------------------------------ the enemy

	def _source_key(self):
		e = self.enemy
		return (e.shared, e.setup, e.loop, e.stack)

	def _sync(self):
		"""The editors into self.enemy."""
		for u, ed in self.editors.items():
			setattr(self.enemy, u, ed.get())
		try:
			self.enemy.stack = int(self.stack_var.get())
		except ValueError:
			pass

	def _source_changed(self):
		self._mark_dirty()

	def _name_changed(self, *_):
		if self.enemy.name != self.name_var.get():
			self.enemy.name = self.name_var.get()
			self._mark_dirty()

	def _stack_changed(self, *_):
		try:
			v = int(self.stack_var.get())
		except ValueError:
			return
		if v != self.enemy.stack:
			self.enemy.stack = v
			self._mark_dirty()

	def _mark_dirty(self):
		if not self.dirty:
			self.dirty = True
			self._update_title()

	def _update_title(self):
		name = os.path.basename(self.path) if self.path else "untitled"
		self.root.title("enemyed — %s%s" % (name, " *" if self.dirty else ""))

	def load_enemy(self, e):
		self.stop()
		self.enemy = e
		self.name_var.set(e.name)
		self.stack_var.set(str(e.stack))
		for u, ed in self.editors.items():
			ed.set(getattr(e, u))
		self.sprite = None
		self.images.clear()
		if e.sprite_file:
			if os.path.exists(e.sprite_file):
				self.set_sprite(e.sprite_file, mark=False)
			else:
				self.log("The sprite %s isn't there: choose it again (File > Sprite)" % e.sprite_file, "warning")
		self._update_sprite_label()
		self.bullet = None
		if e.bullet_file:
			self.bullet = self._load_bullet(e.bullet_file)
		self._update_bullet_label()
		self.program = e.program
		self.compiled_key = self._source_key() if e.program else None
		self._show_listing()
		self.dirty = False
		self._update_title()
		self.restart()

	def new(self):
		if self._confirm_discard():
			self.path = None
			self.load_enemy(enemyxml.Enemy())
			self.log("A new enemy. Choose its sprite (Sprite…), write its setup() and loop(), "
				 "and Compile (F5); Run (F8) tries it.", "dim")

	def open(self):
		if not self._confirm_discard():
			return
		p = filedialog.askopenfilename(title="Open an enemy, or start one from a sprite",
					       filetypes=[("Enemies", "*.xml"), ("Sprites", "*.spr *.SPR *.xml"), ("All files", "*")],
					       initialdir=os.path.dirname(self.path) if self.path else None)
		if p:
			if p.lower().endswith(".spr") or sf.xml_kind(p) == "sprite":
				self.path = None
				self.load_enemy(enemyxml.Enemy())
				self.set_sprite(p)
			else:
				self.open_path(p)

	def open_path(self, p):
		try:
			e = enemyxml.load(p)
		except Exception as ex:
			messagebox.showerror("enemyed", "Couldn't open %s:\n%s" % (p, ex))
			return
		self.path = p
		self.load_enemy(e)
		self.log("Opened %s%s" % (p, "" if e.program else " (not compiled)"), "dim")

	def save(self):
		if not self.path:
			return self.save_as()
		self._sync()
		if self.compiled_key != self._source_key() and not self.compile(quiet=True):
			if not messagebox.askyesno("enemyed", "It doesn't compile (see the output). Save the scripts "
						   "anyway, without the machine code?"):
				return False
			self.enemy.program = None
		else:
			self.enemy.program = self.program
		try:
			enemyxml.save(self.enemy, self.path)
		except OSError as ex:
			messagebox.showerror("enemyed", "Couldn't save %s:\n%s" % (self.path, ex))
			return False
		self.dirty = False
		self._update_title()
		p = self.enemy.program
		self.log("Saved %s%s" % (self.path, " (%d bytes of program, sprite %s)" % (
			len(p.image), self.enemy.sprite_name or "none") if p else " (scripts only)"), "ok")
		return True

	def save_as(self):
		p = filedialog.asksaveasfilename(title="Save the enemy", defaultextension=".xml",
						 filetypes=[("Enemies", "*.xml")],
						 initialfile=(self.enemy.c_name + ".xml"),
						 initialdir=os.path.dirname(self.path or self.enemy.sprite_file or "") or None)
		if not p:
			return False
		self.path = p
		return self.save()

	def compile_to_xml(self):
		if self.compile():
			self.save()

	def export_header(self):
		self._sync()
		if self.compiled_key != self._source_key() and not self.compile():
			return
		self.enemy.program = self.program
		p = filedialog.asksaveasfilename(title="Export a C header for enemyvm", defaultextension=".h",
						 filetypes=[("C headers", "*.h")], initialfile=self.enemy.c_name + ".h")
		if p:
			with open(p, "w") as f:
				f.write(enemyxml.c_header([self.enemy], p))
			self.log("Wrote %s: enemy_%s, for enemyvm_setup() and enemyvm_loop()" % (p, self.enemy.c_name), "ok")

	def _confirm_discard(self):
		if not self.dirty:
			return True
		r = messagebox.askyesnocancel("enemyed", "Save the changes to %s first?" % (
			os.path.basename(self.path) if self.path else "this enemy"))
		if r is None:
			return False
		return self.save() if r else True

	def quit(self):
		if self._confirm_discard():
			self.root.destroy()

	# ------------------------------------------------------------ sprite

	def choose_sprite(self):
		p = filedialog.askopenfilename(title="The enemy's sprite", filetypes=[("Sprites", "*.spr *.SPR *.xml"), ("All files", "*")],
					       initialdir=os.path.dirname(self.enemy.sprite_file or self.path or "") or None)
		if p:
			self.set_sprite(p)

	def set_sprite(self, p, mark=True):
		try:
			spr = sf.load_sprite(p)
		except Exception as ex:
			messagebox.showerror("enemyed", "Couldn't load the sprite %s:\n%s" % (p, ex))
			return
		self.sprite = spr
		self.enemy.sprite_file = os.path.abspath(p)
		self.enemy.sprite_name = spr.name
		self.palette = sf.sprite_palette(spr, p)
		self.images.clear()
		if self.actor:
			self.actor.sprite = spr
		self._update_sprite_label()
		if mark:
			self._mark_dirty()
			self.log("Sprite: %s (%s), with %s animations" % (spr.name, p, sum(a.has_content() for a in spr.anims)), "dim")
		self.draw()

	def choose_palette(self):
		p = filedialog.askopenfilename(title="Palette", filetypes=[("Palettes", "*.pcx *.PCX *.pal *.png *.gif *.bmp"),
									  ("All files", "*")])
		if p:
			try:
				self.palette = sf.load_palette(p)
			except Exception as ex:
				messagebox.showerror("enemyed", str(ex))
				return
			self.images.clear()
			self.draw()

	def _update_sprite_label(self):
		e = self.enemy
		self.sprite_label.configure(text="%s  (%s)" % (e.sprite_name, os.path.basename(e.sprite_file))
					    if e.sprite_file else "(none: choose one)")

	def _frame(self, anim, i):
		if not self.sprite or not 0 <= anim < sf.NUM_ANIMS:
			return None
		a = self.sprite.anims[anim]
		f = a.frames[i % max(1, a.num_frames)]
		return None if f.is_empty() else f

	def _frame_size(self, anim, i):
		f = self._frame(anim, i)
		return (f.w, f.h) if f else (16, 16)

	def _frame_image(self, anim, i):
		return frame_image(self.sprite, self.palette, self.images, anim, i)

	# ------------------------------------------------------------ bullet

	def choose_bullet(self):
		p = filedialog.askopenfilename(title="The enemy it fires (in ENEMYED_SHOOT)",
					       filetypes=[("Enemies", "*.xml"), ("All files", "*")],
					       initialdir=os.path.dirname(self.enemy.bullet_file or self.path or "") or None)
		if not p:
			return
		if self.path and os.path.abspath(p) == os.path.abspath(self.path):
			self.log("An enemy that fires itself: the preview runs the saved copy as the bullet", "warning")
		b = self._load_bullet(p)
		if not b:
			return
		self.enemy.bullet_file = os.path.abspath(p)
		self.bullet = b
		self._update_bullet_label()
		self._mark_dirty()
		self.log("Bullet: %s (%s). It's fired each frame loop() leaves s->state at ENEMYED_SHOOT." % (b.name, p), "dim")
		self.restart()

	def clear_bullet(self):
		if self.enemy.bullet_file:
			self.enemy.bullet_file = ""
			self.bullet = None
			self._update_bullet_label()
			self._mark_dirty()
			self.restart()

	def _load_bullet(self, p):
		"""A bullet for the preview, or None (and why, in the output)."""
		try:
			b = Bullet(p)
		except scriptc.CompileError as ex:
			self.log("The bullet %s doesn't compile (%s): open it in enemyed" % (p, ex), "error")
			return None
		except Exception as ex:
			self.log("Couldn't load the bullet %s: %s" % (p, ex), "error")
			return None
		if b.warning:
			self.log("The bullet %s: %s" % (b.name, b.warning), "warning")
		return b

	def _update_bullet_label(self):
		f = self.enemy.bullet_file
		self.bullet_label.configure(text=(self.bullet.name if self.bullet else os.path.basename(f) + " (?)")
					    if f else "(none)")

	# ------------------------------------------------------------ compiling

	def compile(self, quiet=False):
		self._sync()
		self.root.configure(cursor="watch")
		self.root.update_idletasks()
		for ed in self.editors.values():
			ed.set_marks({})
		try:
			prog = scriptc.compile_script(self.enemy.shared, self.enemy.setup, self.enemy.loop, self.enemy.stack)
		except scriptc.CompileError as ex:
			self.root.configure(cursor="")
			self.log("✗ %s" % ex, "error")
			self._show_diagnostics(ex.diagnostics, ex.log)
			first = next((m for u, l, c, sev, m in ex.diagnostics if "error" in sev), None)
			self.status.configure(text="It didn't compile%s" % (": " + first if first else " (see the output)") if str(ex) == "It didn't compile" else str(ex))
			return None
		self.root.configure(cursor="")
		diags = scriptc.parse_diagnostics(prog.log)
		self._show_diagnostics(diags, "")
		self.program = prog
		self.compiled_key = self._source_key()
		self.enemy.program = prog
		code, data = prog.code_end - 4, len(prog.image) - prog.code_end
		self.log("✓ Compiled: %d bytes of program (%d code, %d data); each enemy has %d bytes of RAM "
			 "(%d struct, %d statics, %d stack)%s" % (
				 len(prog.image), code, data, prog.ram_size, scriptc.STRUCT_SIZE, prog.bss_size,
				 prog.stack_size, ", %d warnings" % len(diags) if diags else ""), "ok")
		self.status.configure(text="Compiled")
		self._show_listing()
		self.restart()
		return prog

	def _show_diagnostics(self, diags, log):
		marks = {u: {} for u in self.editors}
		shown = False
		for unit, line, col, sev, msg in diags:
			if unit in marks and sev != "note":
				marks[unit].setdefault(line, ("error" if "error" in sev else "warning", msg))
			self.log_diag(unit, line, col, sev, msg)
			shown = True
		if not shown and log.strip():
			self.log(log.strip(), "error")
		for u, m in marks.items():
			self.editors[u].set_marks(m)
		first = next(((u, l, c) for u, l, c, s, _ in diags if "error" in s and u in self.editors), None)
		if first:
			self.goto(*first)

	def goto(self, unit, line, col=1):
		self.tabs.select(self.editors[unit])
		self.editors[unit].goto(line, col)

	def _show_listing(self):
		t = self.listing
		t.configure(state="normal")
		t.delete("1.0", "end")
		self.listing_lines = {}
		p = self.program
		if not p:
			t.insert("end", "Not compiled yet: Build > Compile (F5)\n", "dim")
			t.configure(state="disabled")
			return
		t.insert("end", "; %d bytes at 0x0000: the header (setup, loop), code, then data (read only)\n"
			 "; RAM at 0x%04x, %d bytes: struct enemyed (%d), statics (%d), stack (%d)\n" % (
				 len(p.image), scriptc.STRUCT_VADDR, p.ram_size, scriptc.STRUCT_SIZE, p.bss_size, p.stack_size), "dim")
		bss = sorted((a, n) for n, a in p.symbols.items() if a >= scriptc.STRUCT_VADDR and not n.startswith("."))
		for a, n in bss:
			t.insert("end", ";   0x%04x %s\n" % (a, n), "dim")
		names = p.addr_names()
		line = int(t.index("end-1c").split(".")[0])
		for a, w, text in slurmvm.disassemble(p.image, p.code_end, names):
			if a in names and a != 0:
				t.insert("end", "%s:\n" % names[a], "label")
				line += 1
			if a == p.code_end:
				t.insert("end", "; data\n", "dim")
				line += 1
			t.insert("end", "  %04x  %04x   %s\n" % (a, w, text))
			self.listing_lines[a] = line
			line += 1
		t.configure(state="disabled")

	# ------------------------------------------------------------ output

	def log(self, msg, tag=None):
		t = self.console
		t.configure(state="normal")
		t.insert("end", msg + "\n", tag or ())
		n = int(t.index("end-1c").split(".")[0])
		if n > 3000:
			t.delete("1.0", "%d.0" % (n - 2500))
		t.see("end")
		t.configure(state="disabled")

	def log_diag(self, unit, line, col, sev, msg):
		t = self.console
		t.configure(state="normal")
		tag = "error" if "error" in sev else "warning" if sev == "warning" else "dim"
		where = "%s:%d:%d" % (UNIT_TITLES.get(unit, unit), line, col)
		if unit in self.editors:
			t.insert("end", where, ("link", tag, "at:%s:%d:%d" % (unit, line, col)))
		else:
			t.insert("end", where, tag)
		t.insert("end", ": %s: %s\n" % (sev, msg), tag)
		t.see("end")
		t.configure(state="disabled")

	def _console_click(self, e):
		for tag in self.console.tag_names("@%d,%d" % (e.x, e.y)):
			if tag.startswith("at:"):
				_, unit, line, col = tag.split(":")
				self.goto(unit, int(line), int(col))
				return

	# ------------------------------------------------------------ the preview

	def _gravity(self):
		try:
			return max(0, min(255, int(self.gravity_var.get())))
		except ValueError:
			return 4

	@property
	def vm(self):
		return self.actor.vm if self.actor else None

	def _get(self, name):
		return self.actor.get(name)

	def _put(self, name, v):
		self.actor.put(name, v)

	def restart(self):
		"""A new enemy at the spawn point: setup()."""
		self.stop()
		self.actor = None
		self.bullets = []
		self.ended = None
		p = self.program
		if p and self.compiled_key != self._source_key():
			self.status.configure(text="The scripts have changed since they were compiled: Run compiles them again")
		if not p:
			self.draw()
			return
		self.actor = enemyhost.Actor(p, self.sprite, out=self._port)
		if self.actor.setup(self.spawn[0], self.spawn[1], self.player):
			self._fault()
		self.draw()

	def toggle_run(self):
		if self.running:
			self.stop()
			return
		if not self._ready():
			return
		if self.ended:
			self.restart()
		self.running = True
		self.run_btn.configure(text="■ Stop")

	def stop(self):
		self.running = False
		if hasattr(self, "run_btn"):
			self.run_btn.configure(text="▶ Run")

	def step_once(self):
		self.stop()
		if not self._ready():
			return
		if self.ended:
			self.restart()
		self.step()

	def _ready(self):
		"""Compiled, and up to date: compile if not."""
		self._sync()
		if not self.program or self.compiled_key != self._source_key():
			if not self.compile():
				return False
		return self.actor is not None and not (self.actor.fault and self.actor.fault[0] == "setup")

	def _port(self, port, v):
		ticks = self.actor.ticks if self.actor else 0
		if port == scriptc.TRACE_PORT:
			self.log("frame %d: trace %d" % (ticks, s16(v)), "trace")
		elif port == scriptc.SOUND_PORT:
			self.log("frame %d: sound %d" % (ticks, s16(v)), "trace")
		else:
			self.log("frame %d: out 0x%04x, 0x%04x" % (ticks, port, v), "trace")

	def _tick(self):
		"""60 frames a second, as near as Tk can: against a deadline, so the
		time a frame takes doesn't slow it."""
		now = time.perf_counter()
		if not hasattr(self, "_due") or now - self._due > 0.25:
			self._due = now
		if self.running:
			self.step()
		self._due += FRAME_MS / 1000
		self.root.after(max(1, int((self._due - time.perf_counter()) * 1000)), self._tick)

	def step(self):
		"""A frame, as the game does it (enemyed.h, enemyhost.py)."""
		a = self.actor
		if not a or self.ended:
			return
		hit, self.hit_next = self.hit_next, False
		self._step_bullets()
		a.step(self.world, self.player, self._gravity(), hit=hit, fall_out=FALL_OUT)
		if a.shot and self.bullet:
			self._fire(a)
		if a.ended == "fault":
			self._fault()
		elif a.ended == "gone":
			self._end("gone (state = ENEMYED_%s) after %d frames" % ("BEATEN" if a.beaten else "GONE", a.ticks), "ok")
		elif a.ended == "fell":
			self._end("fell out of the level after %d frames" % a.ticks, "warning")
		self.draw()

	def _fire(self, a):
		if len(self.bullets) >= enemyhost.MAX_BULLETS:
			if len(self.bullets) == enemyhost.MAX_BULLETS:
				self.log("frame %d: %d bullets: no more are fired till some go (does the state stay at "
					 "ENEMYED_SHOOT?)" % (a.ticks, enemyhost.MAX_BULLETS), "warning")
				self.bullets.append(None)	# so that's said once
			return
		b = a.fire(self.bullet.program, self.bullet.sprite, self.player, out=self._bullet_port)
		if b.fault:
			self.log("frame %d: the bullet's %s" % (a.ticks, b.fault_message()), "error")
		else:
			b.hit_next = False
			self.bullets.append(b)

	def _step_bullets(self):
		"""The bullets, a frame: they go when they're gone, fall out or fault."""
		live = []
		for b in self.bullets:
			if b is None:
				continue
			hit, b.hit_next = b.hit_next, False
			b.step(self.world, self.player, self._gravity(), hit=hit, fall_out=FALL_OUT)
			if b.ended == "fault":
				self.log("frame %d: a bullet's %s" % (self.actor.ticks, b.fault_message()), "error")
			elif not b.ended:
				live.append(b)
		self.bullets = live

	def _bullet_port(self, port, v):
		ticks = self.actor.ticks if self.actor else 0
		if port == scriptc.TRACE_PORT:
			self.log("frame %d: bullet: trace %d" % (ticks, s16(v)), "trace")
		elif port == scriptc.SOUND_PORT:
			self.log("frame %d: bullet: sound %d" % (ticks, s16(v)), "trace")

	def _end(self, why, tag):
		self.ended = why
		self.stop()
		self.log("The enemy %s. Run starts it again." % why, tag)

	def _fault(self):
		msg = self.actor.fault_message()
		self.ended = "fault in %s" % self.actor.fault[0]
		self.stop()
		self.log(msg, "error")
		self.status.configure(text=msg)
		self._highlight_listing(self.actor.vm.pc)

	def _highlight_listing(self, pc):
		t = self.listing
		t.tag_remove("here", "1.0", "end")
		line = self.listing_lines.get(pc & 0xfffe)
		if line:
			t.tag_add("here", "%d.0" % line, "%d.0+1line" % line)
			t.see("%d.0" % line)
			self.bottom_tabs.select(1)

	# ------------------------------------------------------------ mouse

	def _canvas_pos(self, e):
		return (max(0, min(PLAY_W - 1, e.x // ZOOM)), max(0, min(PLAY_H - 1, e.y // ZOOM)))

	def _canvas_motion(self, e):
		if self.follow_var.get():
			x, y = self._canvas_pos(e)
			self.player = (x * 16, y * 16)
			if not self.running:
				self.draw()

	def _canvas_click(self, e):
		x, y = self._canvas_pos(e)
		if self.vm and not self.ended:
			l, t, r, b = self.actor.box()
			if l - 2 <= x <= r + 2 and t - 2 <= y <= b + 2:
				self.hit_next = True
				self.log("frame %d: hit" % self.actor.ticks, "dim")
				return
			for bu in self.bullets:
				l, t, r, b = bu.box()
				if l - 2 <= x <= r + 2 and t - 2 <= y <= b + 2:
					bu.hit_next = True
					self.log("frame %d: hit a bullet" % self.actor.ticks, "dim")
					return
		if not self.follow_var.get():
			self.player = (x * 16, y * 16)
			self.draw()

	def _canvas_place(self, e):
		x, y = self._canvas_pos(e)
		self.spawn = (x * 16, y * 16)
		running = self.running
		self.restart()
		if running and self._ready():
			self.toggle_run()

	def _poke_field(self, e):
		name = self.fields_view.identify_row(e.y)
		if not name or not self.vm:
			return
		v = simpledialog.askinteger("enemyed", "s->%s =" % name, initialvalue=self._get(name), parent=self.root)
		if v is not None:
			self._put(name, v)
			if name == "anim":
				self.actor._take_anim()
			self.draw()

	# ------------------------------------------------------------ drawing

	def draw(self):
		c = self.canvas
		Z = ZOOM
		c.delete("all")
		for x in range(0, PLAY_W, 16):
			c.create_line(x * Z, 0, x * Z, PLAY_H * Z, fill="#222838")
		for y in range(0, PLAY_H, 16):
			c.create_line(0, y * Z, PLAY_W * Z, y * Z, fill="#222838")
		for l, t, r, b in LEVEL:
			c.create_rectangle(l * Z, t * Z, r * Z, b * Z, fill="#5b4a3a", outline="#8a7055")

		# the player
		px, py = self.player[0] >> 4, self.player[1] >> 4
		c.create_rectangle((px - 6) * Z, (py - 24) * Z, (px + 6) * Z, py * Z, outline="#7fb3ff", width=2, dash=(3, 2))
		c.create_text(px * Z, (py - 24) * Z - 8, text="player", fill="#7fb3ff", font=("TkDefaultFont", 8))
		c.create_line((px - 3) * Z, (py - 12) * Z, (px + 3) * Z, (py - 12) * Z, fill="#7fb3ff")
		c.create_line(px * Z, (py - 15) * Z, px * Z, (py - 9) * Z, fill="#7fb3ff")

		# the spawn point
		sx, sy = self.spawn[0] >> 4, self.spawn[1] >> 4
		c.create_line((sx - 4) * Z, sy * Z, (sx + 4) * Z, sy * Z, fill="#5f6b52")
		c.create_line(sx * Z, (sy - 4) * Z, sx * Z, (sy + 4) * Z, fill="#5f6b52")

		if not self.program:
			c.create_text(PLAY_W * Z // 2, 40, text="Compile (F5), then Run (F8)", fill="#c8c8c8")
		elif self.vm:
			x, y = self._get("x") >> 4, self._get("y") >> 4
			w, h = self.actor.frame_size()
			l, t = x - w // 2, y - h
			img = self._frame_image(self.actor.anim, self.actor.frame_i)
			if img:
				c.create_image(l * Z, t * Z, anchor="nw", image=img)
			else:
				c.create_rectangle(l * Z, t * Z, (l + w) * Z, (t + h) * Z, outline="#ff4fd8", dash=(2, 2))
				c.create_text((l + w / 2) * Z, (t + h / 2) * Z, text="?", fill="#ff4fd8")
			if self.boxes_var.get():
				c.create_rectangle(l * Z, t * Z, (l + w) * Z, (t + h) * Z, outline="#ffd34f")
				c.create_oval(x * Z - 3, y * Z - 3, x * Z + 3, y * Z + 3, outline="#ffd34f")
			for bu in self.bullets:
				l, t, r, b = bu.box()
				img = frame_image(bu.sprite, self.bullet.palette, self.bullet.images, bu.anim, bu.frame_i)
				if img:
					c.create_image(l * Z, t * Z, anchor="nw", image=img)
				else:
					c.create_rectangle(l * Z, t * Z, r * Z, b * Z, outline="#ff9f4f", dash=(2, 2))
				if self.boxes_var.get():
					c.create_rectangle(l * Z, t * Z, r * Z, b * Z, outline="#ffd34f")
			if self.ended:
				c.create_text(PLAY_W * Z // 2, 24, text=self.ended, fill="#ffb4a8")
		self._update_fields()

	def _update_fields(self):
		tv = self.fields_view
		if not self.vm:
			for name, *_ in scriptc.FIELDS:
				tv.item(name, values=("", ""))
			self.stats.configure(text="")
			return
		for name, *_ in scriptc.FIELDS:
			v = self._get(name)
			tv.item(name, values=(v, self._about(name, v)))
		p = self.program
		used = scriptc.STRUCT_VADDR + p.ram_size - self.vm.min_sp
		a = self.actor
		self.stats.configure(text="frame %d · setup %d instructions · loop %d (most %d, of %d) · stack %d of %d bytes" % (
			a.ticks, a.setup_insns, a.loop_insns, a.loop_most, slurmvm.MAX_INSNS, used, p.stack_size))

	def _about(self, name, v):
		if name in ("x", "y", "player_x", "player_y"):
			return "%.2f px" % (v / 16)
		if name in ("vx", "vy"):
			return "%.2f px a frame" % (v / 16)
		if name == "anim":
			if 0 <= v < sf.NUM_ANIMS:
				a = self.sprite.anims[v] if self.sprite else None
				return sf.ANIM_NAMES[v] + ("" if not a or a.has_content() else " (the sprite has none)")
			return "not an animation (0 - 19)"
		if name == "flags":
			return " ".join(n for b, n in FLAG_NAMES if v & b)
		if name == "state" and v in (-1, -2):
			return "ENEMYED_GONE" if v == -1 else "ENEMYED_BEATEN"
		if name == "frame" and self.sprite and 0 <= self.actor.anim < sf.NUM_ANIMS:
			return "of %d" % self.sprite.anims[self.actor.anim].num_frames
		if name in ("w", "h"):
			return "px"
		return ""

	def show_header(self):
		w = tk.Toplevel(self.root)
		w.title("include/enemyed.h")
		t = tk.Text(w, width=90, height=40, font=self.font, wrap="none", bg="#fdfdfb", fg="#1c1c1c", padx=6, pady=4)
		t.insert("1.0", open(scriptc.HEADER).read())
		t.configure(state="disabled")
		t.pack(fill="both", expand=True)


def main():
	root = tk.Tk()
	root.geometry("1500x900")
	try:
		ttk.Style().theme_use("clam")
	except tk.TclError:
		pass
	EnemyEd(root, sys.argv[1] if len(sys.argv) > 1 else None)
	root.mainloop()


if __name__ == "__main__":
	main()
