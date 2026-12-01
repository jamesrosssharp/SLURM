#!/usr/bin/env python3
"""spriter: a sprite editor for the "John and Pete's taxcellent adventure"
.spr sprites, after the DOS one in Mouldy/jh2/se, with painting added.

    python3 spriter.py [sprite.spr]

A sprite has 20 animations (walk, jump, duck, shoot, hurt, die, wake, turn,
still, spec1; right and left) of up to 10 frames; a frame is up to 128x128
pixels of palette indices (0 is see-through) with ticks, an x/y increment
and a gun position. See sprfile.py for the file format.
"""
import os
import sys
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog, colorchooser

from PIL import Image, ImageDraw, ImageTk

import sprfile as sf
from sprfile import Frame, Sprite, ANIM_NAMES, NUM_ANIMS, MAX_FRAMES, MAX_SIZE, find_default_palette

TICK_MS = 20		# the old editor's main loop: delay(20) a pass, a tick a pass
THUMB = 60		# frame-strip cell
TOOLS = [("pencil", "P"), ("line", "L"), ("rect", "R"), ("box", "B"),
	 ("fill", "F"), ("picker", "I"), ("gun", "G")]
SPRITE_TYPES = [("Sprites", "*.spr *.SPR *.xml"), ("XML sprites", "*.xml"), (".spr sprites", "*.spr *.SPR"), ("All files", "*")]
IMAGE_TYPES = [("Images", "*.png *.pcx *.PCX *.gif *.bmp"), ("All files", "*")]


def bresenham(x0, y0, x1, y1):
	dx, dy = abs(x1 - x0), -abs(y1 - y0)
	sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
	err = dx + dy
	while True:
		yield x0, y0
		if x0 == x1 and y0 == y1:
			return
		e2 = 2 * err
		if e2 >= dy:
			err += dy; x0 += sx
		if e2 <= dx:
			err += dx; y0 += sy


def rect_points(x0, y0, x1, y1, filled):
	xa, xb = sorted((x0, x1)); ya, yb = sorted((y0, y1))
	for y in range(ya, yb + 1):
		for x in range(xa, xb + 1):
			if filled or x in (xa, xb) or y in (ya, yb):
				yield x, y


class FieldsDialog(simpledialog.Dialog):
	"""Several integer fields at once: fields is [(label, default, lo, hi)]."""

	def __init__(self, parent, title, fields, note=None):
		self.fields, self.note, self.result = fields, note, None
		super().__init__(parent, title)

	def body(self, master):
		if self.note:
			ttk.Label(master, text=self.note, wraplength=260).grid(row=0, columnspan=2, sticky="w", pady=(0, 6))
		self.vars = []
		for i, (label, default, lo, hi) in enumerate(self.fields):
			ttk.Label(master, text=label).grid(row=i + 1, column=0, sticky="w", padx=(0, 8))
			v = tk.StringVar(value=str(default))
			e = ttk.Spinbox(master, from_=lo, to=hi, textvariable=v, width=8)
			e.grid(row=i + 1, column=1, pady=2)
			self.vars.append(v)
			if i == 0:
				first = e
		return first

	def validate(self):
		try:
			vals = [int(v.get()) for v in self.vars]
		except ValueError:
			messagebox.showerror("spriter", "Those need to be whole numbers.", parent=self)
			return False
		for (label, _, lo, hi), v in zip(self.fields, vals):
			if not lo <= v <= hi:
				messagebox.showerror("spriter", "%s should be from %d to %d." % (label, lo, hi), parent=self)
				return False
		self.result = vals
		return True


class Spriter:
	def __init__(self, root, path=None):
		self.root = root
		self.sprite = Sprite()
		self.path = None
		self.dirty = False
		self.palette = sf.default_palette()
		self.palette_path = None
		self.anim_i = 0
		self.frame_i = 0
		self.zoom = 6
		self.tool = tk.StringVar(value="pencil")
		self.fg, self.bg = 1, 0
		self.show_grid = tk.BooleanVar(value=True)
		self.onion = tk.BooleanVar(value=False)
		self.show_gun = tk.BooleanVar(value=True)
		self.playing = False
		self.preview_move = tk.BooleanVar(value=False)
		self.undo_stack, self.redo_stack = [], []
		self.sheet_win = None		# the sprite sheet window, when it's open
		self.palette_embedded = False	# the palette came with the sprite (an XML sprite)
		self.clipboard = None
		self.drag = None		# (button colour, start x, start y, last x, last y)
		self.temp = None		# pixels of a line/rect being dragged
		self.updating = False
		self._checker_cache = {}

		self._build_menu()
		self._build_ui()
		self._bind_keys()

		pal = find_default_palette(os.path.dirname(path) if path else os.getcwd())
		if pal:
			self._set_palette(sf.load_palette(pal), pal)
		self._new_frames_default()
		if path:
			self.open_path(path)
		self.refresh_all()
		self._preview_tick()
		root.protocol("WM_DELETE_WINDOW", self.quit)

	# ------------------------------------------------------------ model helpers

	@property
	def anim(self):
		return self.sprite.anims[self.anim_i]

	@property
	def frame(self):
		return self.anim.frames[self.frame_i]

	def _new_frames_default(self):
		"""A new sprite's first frames get a size, so there's something to paint."""
		for a in self.sprite.anims:
			if a.frames[0].is_empty():
				a.frames[0] = Frame(32, 32)

	def _ensure_size(self, f, like=None):
		if f.is_empty():
			w, h = (like.w, like.h) if like is not None and not like.is_empty() else (32, 32)
			f.w, f.h, f.data = w, h, bytearray(w * h)

	def mark(self):
		self.dirty = True
		self._update_title()

	def push_undo(self):
		self.undo_stack.append((self.anim_i, self.frame_i, self.frame.copy(), self._anim_state()))
		del self.undo_stack[:-200]
		self.redo_stack.clear()

	def _anim_state(self):
		a = self.anim
		return (a.num_frames, a.loop_on, a.loop_start, a.loop_end)

	def push_undo_anim(self):
		"""For changes to a whole animation: keep a copy of every frame."""
		a = self.anim
		self.undo_stack.append((self.anim_i, None, [f.copy() for f in a.frames], self._anim_state()))
		del self.undo_stack[:-200]
		self.redo_stack.clear()

	def _swap_state(self, entry):
		ai, fi, saved, astate = entry
		a = self.sprite.anims[ai]
		if fi is None:
			cur = (ai, None, [f.copy() for f in a.frames], (a.num_frames, a.loop_on, a.loop_start, a.loop_end))
			a.frames = [f.copy() for f in saved]
		else:
			cur = (ai, fi, a.frames[fi].copy(), (a.num_frames, a.loop_on, a.loop_start, a.loop_end))
			a.frames[fi] = saved.copy()
		a.num_frames, a.loop_on, a.loop_start, a.loop_end = astate
		self.anim_i = ai
		if fi is not None:
			self.frame_i = fi
		self.frame_i = min(self.frame_i, a.num_frames - 1)
		return cur

	def undo(self, *_):
		if self.undo_stack:
			self.redo_stack.append(self._swap_state(self.undo_stack.pop()))
			self.mark(); self.refresh_all()

	def redo(self, *_):
		if self.redo_stack:
			self.undo_stack.append(self._swap_state(self.redo_stack.pop()))
			self.mark(); self.refresh_all()

	# ------------------------------------------------------------ UI

	def _build_menu(self):
		m = tk.Menu(self.root)
		fm = tk.Menu(m, tearoff=0)
		fm.add_command(label="New sprite", accelerator="Ctrl+N", command=self.new)
		fm.add_command(label="Open sprite…", accelerator="Ctrl+O", command=self.open)
		fm.add_command(label="Save sprite", accelerator="Ctrl+S", command=self.save)
		fm.add_command(label="Save sprite as…", accelerator="Ctrl+Shift+S", command=self.save_as)
		fm.add_command(label="Save as XML sprite (with its palette and settings)…", command=self.save_as_xml)
		fm.add_separator()
		fm.add_command(label="Load frame from image…", command=self.import_frame)
		fm.add_command(label="Load frames from a sheet…", command=self.import_sheet)
		fm.add_separator()
		fm.add_command(label="Export frame as PNG…", command=self.export_frame)
		fm.add_command(label="Export animation as PNG strip…", command=self.export_anim)
		fm.add_command(label="Export whole sprite as PNG sheet…", command=self.export_sheet)
		fm.add_separator()
		fm.add_command(label="Quit", accelerator="Ctrl+Q", command=self.quit)
		m.add_cascade(label="File", menu=fm)

		em = tk.Menu(m, tearoff=0)
		em.add_command(label="Undo", accelerator="Ctrl+Z", command=self.undo)
		em.add_command(label="Redo", accelerator="Ctrl+Y", command=self.redo)
		em.add_separator()
		em.add_command(label="Copy frame", accelerator="Ctrl+C", command=self.copy_frame)
		em.add_command(label="Paste frame", accelerator="Ctrl+V", command=self.paste_frame)
		em.add_command(label="Clear frame", accelerator="Delete", command=self.clear_frame)
		m.add_cascade(label="Edit", menu=em)

		fr = tk.Menu(m, tearoff=0)
		fr.add_command(label="Resize…", command=self.resize_frame)
		fr.add_command(label="Crop to what's drawn", command=self.crop_frame)
		fr.add_command(label="Move…", accelerator="Shift+arrows", command=self.move_frame_dialog)
		fr.add_command(label="Flip horizontally", accelerator="H", command=self.fliph)
		fr.add_command(label="Flip vertically", accelerator="V", command=self.flipv)
		fr.add_separator()
		fr.add_command(label="Insert frame before", command=self.insert_frame)
		fr.add_command(label="Add frame after", accelerator="Insert", command=self.add_frame)
		fr.add_command(label="Delete frame", command=self.delete_frame)
		fr.add_separator()
		fr.add_command(label="Set all frames' ticks, gun and x-y inc from the 1st", command=self.set_all_from_first)
		m.add_cascade(label="Frame", menu=fr)

		am = tk.Menu(m, tearoff=0)
		am.add_command(label="Mirror into the other direction", command=self.mirror_anim)
		am.add_command(label="Copy animation to…", command=self.copy_anim_to)
		m.add_cascade(label="Animation", menu=am)

		pm = tk.Menu(m, tearoff=0)
		pm.add_command(label="Load palette (PCX, PNG, GIF, PAL)…", command=self.load_palette)
		pm.add_command(label="Save palette as JASC .pal…", command=self.save_palette)
		m.add_cascade(label="Palette", menu=pm)

		sm = tk.Menu(m, tearoff=0)
		sm.add_command(label="Sprite sheet…", command=self.sheet_window)
		sm.add_command(label="Open sprite sheet…", command=self.open_sheet)
		m.add_cascade(label="Sheet", menu=sm)

		vm = tk.Menu(m, tearoff=0)
		vm.add_checkbutton(label="Grid", accelerator="#", variable=self.show_grid, command=self.refresh_editor)
		vm.add_checkbutton(label="Onion skin (previous frame)", accelerator="O", variable=self.onion, command=self.refresh_editor)
		vm.add_checkbutton(label="Gun position", variable=self.show_gun, command=self.refresh_editor)
		vm.add_separator()
		vm.add_command(label="Zoom in", accelerator="+", command=lambda: self.set_zoom(self.zoom + 1))
		vm.add_command(label="Zoom out", accelerator="-", command=lambda: self.set_zoom(self.zoom - 1))
		m.add_cascade(label="View", menu=vm)
		self.root.config(menu=m)

	def _build_ui(self):
		r = self.root
		r.columnconfigure(0, weight=1)
		r.rowconfigure(1, weight=1)

		# the frame strip, as in the old editor
		self.strip = tk.Canvas(r, height=THUMB + 18, bg="#3a3a46", highlightthickness=0)
		self.strip.grid(row=0, column=0, columnspan=3, sticky="ew")
		self.strip.bind("<Button-1>", self._strip_click)
		self.strip.bind("<Double-Button-1>", self._strip_double)
		self.strip.bind("<B1-Motion>", self._strip_motion)
		self.strip.bind("<ButtonRelease-1>", self._strip_release)
		self._sdrag = None

		# the painting area
		ef = ttk.Frame(r)
		ef.grid(row=1, column=0, sticky="nsew")
		ef.rowconfigure(0, weight=1); ef.columnconfigure(0, weight=1)
		self.ed = tk.Canvas(ef, bg="#24242c", highlightthickness=0, cursor="crosshair")
		xs = ttk.Scrollbar(ef, orient="horizontal", command=self.ed.xview)
		ys = ttk.Scrollbar(ef, orient="vertical", command=self.ed.yview)
		self.ed.configure(xscrollcommand=xs.set, yscrollcommand=ys.set)
		self.ed.grid(row=0, column=0, sticky="nsew"); ys.grid(row=0, column=1, sticky="ns"); xs.grid(row=1, column=0, sticky="ew")
		for b, col in ((1, "fg"), (3, "bg")):
			self.ed.bind("<ButtonPress-%d>" % b, lambda e, c=col: self._press(e, c))
			self.ed.bind("<B%d-Motion>" % b, self._motion)
			self.ed.bind("<ButtonRelease-%d>" % b, self._release)
		self.ed.bind("<Motion>", self._hover)
		self.ed.bind("<Control-MouseWheel>", lambda e: self.set_zoom(self.zoom + (1 if e.delta > 0 else -1)))
		self.ed.bind("<Control-Button-4>", lambda e: self.set_zoom(self.zoom + 1))
		self.ed.bind("<Control-Button-5>", lambda e: self.set_zoom(self.zoom - 1))
		self.ed.bind("<Button-4>", lambda e: self.ed.yview_scroll(-2, "units"))
		self.ed.bind("<Button-5>", lambda e: self.ed.yview_scroll(2, "units"))
		self.ed.bind("<MouseWheel>", lambda e: self.ed.yview_scroll(-1 if e.delta > 0 else 1, "units"))

		# the side panel
		side = ttk.Frame(r, padding=6)
		side.grid(row=1, column=1, sticky="ns")
		row = 0

		def section(text):
			nonlocal row
			ttk.Label(side, text=text, font=("TkDefaultFont", 9, "bold")).grid(row=row, column=0, columnspan=4, sticky="w", pady=(8, 2))
			row += 1

		def spin(label, attr, lo, hi, col=0, target="frame"):
			nonlocal row
			ttk.Label(side, text=label).grid(row=row, column=col, sticky="w")
			v = tk.StringVar()
			sb = ttk.Spinbox(side, from_=lo, to=hi, textvariable=v, width=6)
			sb.grid(row=row, column=col + 1, sticky="w", padx=(2, 8))
			v.trace_add("write", lambda *_: self._field_changed(target, attr, v, lo, hi))
			self.fields[(target, attr)] = v
			if col == 2:
				row += 1
			return sb

		self.fields = {}
		section("Sprite")
		ttk.Label(side, text="name").grid(row=row, column=0, sticky="w")
		self.name_var = tk.StringVar()
		ne = ttk.Entry(side, textvariable=self.name_var, width=18)
		ne.grid(row=row, column=1, columnspan=3, sticky="w")
		self.name_var.trace_add("write", self._name_changed)
		row += 1

		section("Animation")
		self.anim_var = tk.StringVar()
		cb = ttk.Combobox(side, textvariable=self.anim_var, values=self._anim_labels(), state="readonly", width=24)
		cb.grid(row=row, column=0, columnspan=4, sticky="w")
		cb.bind("<<ComboboxSelected>>", lambda e: self.select_anim(cb.current()))
		self.anim_box = cb
		row += 1
		spin("frames", "num_frames", 1, MAX_FRAMES, 0, "anim")
		self.loop_var = tk.BooleanVar()
		ttk.Checkbutton(side, text="loop", variable=self.loop_var, command=self._loop_changed).grid(row=row, column=2, columnspan=2, sticky="w")
		row += 1
		spin("loop start", "loop_start", 0, MAX_FRAMES - 1, 0, "anim")
		spin("loop end", "loop_end", 0, MAX_FRAMES - 1, 2, "anim")

		pf = ttk.Frame(side)
		pf.grid(row=row, column=0, columnspan=4, sticky="w", pady=(4, 0)); row += 1
		self.play_btn = ttk.Button(pf, text="▶ play", width=8, command=self.toggle_play)
		self.play_btn.pack(side="left")
		ttk.Checkbutton(pf, text="move by x-y inc", variable=self.preview_move).pack(side="left", padx=6)
		self.preview = tk.Canvas(side, width=264, height=140, bg="#101018", highlightthickness=0)
		self.preview.grid(row=row, column=0, columnspan=4, pady=4); row += 1
		self.preview_state = {"frame": 0, "tick": 0, "x": 0.0, "y": 0.0}

		section("Frame")
		self.size_label = ttk.Label(side, text="")
		self.size_label.grid(row=row, column=0, columnspan=2, sticky="w")
		ttk.Button(side, text="resize…", command=self.resize_frame).grid(row=row, column=2, columnspan=2, sticky="w")
		row += 1
		spin("ticks", "ticks", 0, 5000, 0)
		row += 1
		spin("x inc", "x_inc", -20, 20, 0)
		spin("y inc", "y_inc", -20, 20, 2)
		spin("gun x", "gun_x", 0, MAX_SIZE, 0)
		spin("gun y", "gun_y", 0, MAX_SIZE, 2)

		section("Tools")
		tf = ttk.Frame(side)
		tf.grid(row=row, column=0, columnspan=4, sticky="w"); row += 1
		for i, (t, key) in enumerate(TOOLS):
			ttk.Radiobutton(tf, text="%s (%s)" % (t, key), value=t, variable=self.tool).grid(row=i // 3, column=i % 3, sticky="w", padx=(0, 6))

		# the palette, a column of its own
		palf = ttk.Frame(r, padding=(4, 6, 8, 6))
		palf.grid(row=1, column=2, sticky="ns")
		ttk.Label(palf, text="Palette", font=("TkDefaultFont", 9, "bold")).grid(row=0, column=0, sticky="w")
		ttk.Label(palf, text="left button draws, right button\ndraws the second colour;\n0 is see-through;\ndouble-click to change a colour",
			foreground="#666").grid(row=1, column=0, sticky="w", pady=(0, 4))
		self.colours = tk.Canvas(palf, width=60, height=26, highlightthickness=0, bg="#2b2b33")
		self.colours.grid(row=2, column=0, sticky="w")
		self.colour_label = ttk.Label(palf, text="")
		self.colour_label.grid(row=3, column=0, sticky="w")
		self.pal_canvas = tk.Canvas(palf, width=16 * 16 + 1, height=16 * 16 + 1, highlightthickness=0, bg="#000")
		self.pal_canvas.grid(row=4, column=0, pady=4)
		self.pal_canvas.bind("<Button-1>", lambda e: self._pal_click(e, "fg"))
		self.pal_canvas.bind("<Button-3>", lambda e: self._pal_click(e, "bg"))
		self.pal_canvas.bind("<Double-Button-1>", self._pal_edit)
		self.pal_note = ttk.Label(palf, text="", foreground="#666", wraplength=256)
		self.pal_note.grid(row=5, column=0, sticky="w")

		self.status = ttk.Label(r, text="", anchor="w", padding=(6, 2))
		self.status.grid(row=2, column=0, columnspan=3, sticky="ew")

	def _bind_keys(self):
		r = self.root
		def k(seq, fn):
			r.bind(seq, lambda e: None if self._typing(e) else fn())
		r.bind("<Control-n>", lambda e: self.new())
		r.bind("<Control-o>", lambda e: self.open())
		r.bind("<Control-s>", lambda e: self.save())
		r.bind("<Control-S>", lambda e: self.save_as())
		r.bind("<Control-q>", lambda e: self.quit())
		r.bind("<Control-z>", self.undo)
		r.bind("<Control-y>", self.redo)
		r.bind("<Control-Z>", self.redo)
		k("<Control-c>", self.copy_frame)
		k("<Control-v>", self.paste_frame)
		for t, key in TOOLS:
			k(key.lower(), lambda t=t: self.tool.set(t))
		k("x", self._swap_colours)
		k("h", self.fliph)
		k("v", self.flipv)
		k("<Delete>", self.clear_frame)
		k("<Insert>", self.add_frame)
		k("<space>", self.toggle_play)
		k("<numbersign>", lambda: (self.show_grid.set(not self.show_grid.get()), self.refresh_editor()))
		k("o", lambda: (self.onion.set(not self.onion.get()), self.refresh_editor()))
		k("<plus>", lambda: self.set_zoom(self.zoom + 1))
		k("<equal>", lambda: self.set_zoom(self.zoom + 1))
		k("<minus>", lambda: self.set_zoom(self.zoom - 1))
		k("<Left>", lambda: self.select_frame(self.frame_i - 1))
		k("<Right>", lambda: self.select_frame(self.frame_i + 1))
		k("<Prior>", lambda: self.select_anim(self.anim_i - 1))
		k("<Next>", lambda: self.select_anim(self.anim_i + 1))
		k("<Shift-Left>", lambda: self.move_frame(-1, 0))
		k("<Shift-Right>", lambda: self.move_frame(1, 0))
		k("<Shift-Up>", lambda: self.move_frame(0, -1))
		k("<Shift-Down>", lambda: self.move_frame(0, 1))

	def _typing(self, e):
		return isinstance(e.widget, (tk.Entry, ttk.Entry, ttk.Spinbox, ttk.Combobox, tk.Spinbox))

	def _anim_labels(self):
		out = []
		for i, n in enumerate(ANIM_NAMES):
			a = self.sprite.anims[i]
			out.append("%2d  %s%s" % (i, n, "" if a.has_content() else "   (empty)"))
		return out

	# ------------------------------------------------------------ refreshing

	def refresh_all(self):
		self.updating = True
		try:
			self.name_var.set(self.sprite.name)
			self.anim_box.configure(values=self._anim_labels())
			self.anim_box.current(self.anim_i)
			a, f = self.anim, self.frame
			for (target, attr), v in self.fields.items():
				obj = a if target == "anim" else f
				v.set(str(getattr(obj, attr)))
			self.loop_var.set(bool(a.loop_on))
			self.size_label.configure(text="%d x %d" % (f.w, f.h) if not f.is_empty() else "empty")
		finally:
			self.updating = False
		self.refresh_strip()
		self.refresh_editor()
		self.refresh_palette()
		self._update_title()

	def _update_title(self):
		name = os.path.basename(self.path) if self.path else "untitled"
		self.root.title("%s%s — spriter" % ("*" if self.dirty else "", name))

	def frame_image(self, f, rgba=True):
		"""A frame as an RGBA image, 0 see-through."""
		if f.is_empty():
			return None
		im = Image.frombytes("P", (f.w, f.h), bytes(f.data))
		im.putpalette(sf.flat_palette(self.palette))
		if not rgba:
			return im
		out = im.convert("RGBA")
		alpha = Image.frombytes("L", (f.w, f.h), bytes(255 if v else 0 for v in f.data))
		out.putalpha(alpha)
		return out

	def _checker(self, w, h, cell=8):
		key = (w, h, cell)
		if key not in self._checker_cache:
			im = Image.new("RGB", (w, h), (70, 70, 80))
			d = ImageDraw.Draw(im)
			for y in range(0, h, cell):
				for x in range((y // cell) % 2 * cell, w, cell * 2):
					d.rectangle([x, y, x + cell - 1, y + cell - 1], fill=(96, 96, 108))
			self._checker_cache = {key: im}
		return self._checker_cache[key].copy()

	def refresh_editor(self):
		f = self.frame
		self.ed.delete("all")
		if f.is_empty():
			self.ed.create_text(20, 20, anchor="nw", fill="#aaa",
				text="This frame is empty.\nResize it (Frame ▸ Resize) or load an image into it (File ▸ Load frame).")
			self.ed.configure(scrollregion=(0, 0, 400, 100))
			return
		z = self.zoom
		W, H = f.w * z, f.h * z
		show = f
		if self.temp:
			show = f.copy()
			for (x, y), c in self.temp.items():
				show.set(x, y, c)
		img = self._checker(W, H, max(4, z * 2))
		if self.onion.get() and self.anim.num_frames > 1:
			prev = self.anim.frames[(self.frame_i - 1) % self.anim.num_frames]
			pim = self.frame_image(prev)
			if pim is not None:
				pim = pim.resize((prev.w * z, prev.h * z), Image.NEAREST)
				a = pim.getchannel("A").point(lambda v: v * 90 // 255)
				pim.putalpha(a)
				img.paste(pim, (0, 0), pim)
		fim = self.frame_image(show).resize((W, H), Image.NEAREST)
		img.paste(fim, (0, 0), fim)
		d = ImageDraw.Draw(img)
		if self.show_grid.get() and z >= 4:
			for x in range(0, W, z):
				d.line([(x, 0), (x, H)], fill=(40, 40, 48) if x % (8 * z) else (20, 20, 26))
			for y in range(0, H, z):
				d.line([(0, y), (W, y)], fill=(40, 40, 48) if y % (8 * z) else (20, 20, 26))
		if self.show_gun.get():
			# the old editor flashed a 4x1 bar there
			gx, gy = f.gun_x * z, f.gun_y * z
			d.rectangle([gx, gy, gx + 4 * z - 1, gy + z - 1], outline=(255, 0, 255), width=max(1, z // 3))
		self._ed_photo = ImageTk.PhotoImage(img)
		self.ed.create_image(0, 0, anchor="nw", image=self._ed_photo)
		self.ed.create_rectangle(-1, -1, W, H, outline="#888")
		self.ed.configure(scrollregion=(-8, -8, W + 8, H + 8))

	def refresh_strip(self):
		c = self.strip
		c.delete("all")
		self._strip_photos = []
		for i in range(MAX_FRAMES):
			x = 6 + i * (THUMB + 6)
			used = i < self.anim.num_frames
			c.create_rectangle(x, 4, x + THUMB, 4 + THUMB, fill="#2a2a33" if used else "#33333c", outline="")
			f = self.anim.frames[i]
			if used and not f.is_empty():
				s = min(THUMB / f.w, THUMB / f.h, 2.0)
				w, h = max(1, int(f.w * s)), max(1, int(f.h * s))
				im = self.frame_image(f).resize((w, h), Image.NEAREST)
				bgim = self._checker(THUMB, THUMB, 6)
				bgim.paste(im, ((THUMB - w) // 2, THUMB - h), im)
				ph = ImageTk.PhotoImage(bgim)
				self._strip_photos.append(ph)
				c.create_image(x, 4, anchor="nw", image=ph)
			if not used:
				c.create_text(x + THUMB / 2, 4 + THUMB / 2, text="+", fill="#666", font=("TkDefaultFont", 16))
			col = "#ffcc33" if i == self.frame_i else ("#777" if used else "#444")
			c.create_rectangle(x, 4, x + THUMB, 4 + THUMB, outline=col, width=2 if i == self.frame_i else 1)
			a = self.anim
			mark = ""
			if a.loop_on and used:
				mark = "[" if i == a.loop_start else ""
				mark += "]" if i == a.loop_end else ""
			c.create_text(x + THUMB / 2, THUMB + 11, text="%d %s" % (i, mark), fill="#ccc" if used else "#555")

	def refresh_palette(self):
		c = self.pal_canvas
		c.delete("all")
		for i, (r, g, b) in enumerate(self.palette):
			x, y = (i % 16) * 16, (i // 16) * 16
			if i == 0:
				c.create_rectangle(x, y, x + 16, y + 16, fill="#555", outline="")
				c.create_line(x, y + 16, x + 16, y, fill="#e33", width=2)
			else:
				c.create_rectangle(x, y, x + 16, y + 16, fill="#%02x%02x%02x" % (r, g, b), outline="")
		for idx, col in ((self.bg, "#00e0ff"), (self.fg, "#ffffff")):
			x, y = (idx % 16) * 16, (idx // 16) * 16
			c.create_rectangle(x, y, x + 15, y + 15, outline="#000", width=3)
			c.create_rectangle(x + 1, y + 1, x + 14, y + 14, outline=col)
		cc = self.colours
		cc.delete("all")
		for (idx, x) in ((self.bg, 22), (self.fg, 4)):
			r, g, b = self.palette[idx]
			fill = "#555" if idx == 0 else "#%02x%02x%02x" % (r, g, b)
			cc.create_rectangle(x, 4 + (x - 4) // 3, x + 30, 20 + (x - 4) // 3, fill=fill, outline="#ddd")
		self.colour_label.configure(text="draw %d   second %d   (X swaps)" % (self.fg, self.bg))
		where = os.path.basename(self.palette_path) if self.palette_path else None
		if self.palette_embedded:
			note = "the sprite's own%s" % (" (from %s)" % where if where else "")
		else:
			note = where or "built-in (load one: Palette menu)"
		if (self.path or "").lower().endswith(".xml"):
			note += "; saved in the sprite"
		self.pal_note.configure(text="palette: %s" % note)

	# ------------------------------------------------------------ fields

	def _name_changed(self, *_):
		if self.updating:
			return
		self.sprite.name = self.name_var.get()[:15]
		self.mark()

	def _field_changed(self, target, attr, var, lo, hi):
		if self.updating:
			return
		try:
			v = int(var.get())
		except ValueError:
			return
		if not lo <= v <= hi:
			return
		a = self.anim
		if target == "anim":
			if attr == "num_frames":
				for i in range(a.num_frames, v):
					self._ensure_size(a.frames[i], a.frames[i - 1])
				a.num_frames = v
				a.loop_start = min(a.loop_start, v - 1)
				a.loop_end = min(a.loop_end, v - 1)
				self.frame_i = min(self.frame_i, v - 1)
			elif attr in ("loop_start", "loop_end"):
				setattr(a, attr, min(v, a.num_frames - 1))
		else:
			setattr(self.frame, attr, v)
		self.mark()
		self.root.after_idle(self._refresh_after_field)

	def _refresh_after_field(self):
		self.refresh_strip()
		self.refresh_editor()
		self.size_label.configure(text="%d x %d" % (self.frame.w, self.frame.h) if not self.frame.is_empty() else "empty")

	def _loop_changed(self):
		self.anim.loop_on = 1 if self.loop_var.get() else 0
		self.mark(); self.refresh_strip()

	# ------------------------------------------------------------ selection

	def select_anim(self, i):
		self.anim_i = i % NUM_ANIMS
		self.frame_i = min(self.frame_i, self.anim.num_frames - 1)
		self.preview_state.update(frame=0, tick=0, x=0.0, y=0.0)
		self.refresh_all()

	def select_frame(self, i):
		self.frame_i = i % self.anim.num_frames
		self.refresh_all()

	def _strip_index(self, e):
		i = (e.x - 6) // (THUMB + 6)
		return i if 0 <= i < MAX_FRAMES else None

	def _strip_click(self, e):
		i = self._strip_index(e)
		self._sdrag = None
		if i is not None and i < self.anim.num_frames:
			self.select_frame(i)
			self._sdrag = {"x": e.x_root, "y": e.y_root, "anim": self.anim_i, "frame": i, "on": False}

	def _strip_motion(self, e):
		"""Dragging a frame from the strip onto the sprite sheet."""
		d = self._sdrag
		if not d:
			return
		if not d["on"]:
			if abs(e.x_root - d["x"]) + abs(e.y_root - d["y"]) < 6:
				return
			w = self.sheet_win
			f = self.sprite.anims[d["anim"]].frames[d["frame"]]
			if not w or f.is_empty():
				if not w:
					self.status.configure(text="Open the sprite sheet (Sheet menu) to drag frames onto it")
				self._sdrag = None
				return
			src = None		# what the ghost shows: the file's frame, if it's the same
			if self.path and not self.dirty:
				from sheet import Source
				try:
					src = next((q for q in w.sheet.sources if q.path == os.path.abspath(self.path)), None) or \
						Source(0, self.path, self.palette_path)
				except Exception:
					src = None
			a, i = d["anim"], d["frame"]
			from sheet import cut
			_, _, cw, ch, _ = cut(f, w.sheet.crop)
			if not cw:
				self._sdrag = None
				return
			w.begin_drag([(src, a, i, cw, ch)], lambda: self._strip_drop(a, i))
			d["on"] = True
		self.sheet_win.drag_over(e.x_root, e.y_root)

	def _strip_release(self, e):
		d, self._sdrag = self._sdrag, None
		if d and d["on"] and self.sheet_win:
			self.sheet_win.end_drag(e.x_root, e.y_root)

	def _strip_drop(self, anim, i):
		"""The frame dropped on the sheet: the sheet takes it from the file."""
		w = self.sheet_win
		if not self.path or self.dirty:
			if not messagebox.askyesno("spriter", "The sheet takes sprites from their files: save this one first?",
						   parent=w.win):
				return None
			if not self.save():
				return None
		src = w._add_source(self.path, self.palette_path)
		return [(src, anim, i)] if src else None

	def _strip_double(self, e):
		"""Double-click the next unused cell to add a frame."""
		i = self._strip_index(e)
		if i is not None and i == self.anim.num_frames:
			self.add_frame()

	def _pal_click(self, e, which):
		i = min(15, e.y // 16) * 16 + min(15, e.x // 16)
		setattr(self, which, i)
		self.refresh_palette()

	def _pal_edit(self, e):
		i = min(15, e.y // 16) * 16 + min(15, e.x // 16)
		if i == 0:
			return
		c = colorchooser.askcolor(color="#%02x%02x%02x" % self.palette[i], title="Colour %d" % i, parent=self.root)
		if c and c[0]:
			self.palette[i] = tuple(int(v) for v in c[0])
			self.palette_path = (self.palette_path or "palette") + (" (edited)" if "edited" not in (self.palette_path or "") else "")
			if (self.path or "").lower().endswith(".xml"):
				self.mark()		# the palette is saved in the sprite
			self.refresh_all()

	def _swap_colours(self):
		self.fg, self.bg = self.bg, self.fg
		self.refresh_palette()

	def set_zoom(self, z):
		self.zoom = max(1, min(24, z))
		self.refresh_editor()

	# ------------------------------------------------------------ painting

	def _pixel(self, e):
		z = self.zoom
		return int(self.ed.canvasx(e.x) // z), int(self.ed.canvasy(e.y) // z)

	def _hover(self, e):
		f = self.frame
		x, y = self._pixel(e)
		if not f.is_empty() and 0 <= x < f.w and 0 <= y < f.h:
			v = f.get(x, y)
			self.status.configure(text="x %d  y %d   colour %d %s   |   anim %d %s, frame %d   |   zoom %d" % (
				x, y, v, "(see-through)" if v == 0 else "rgb%s" % (self.palette[v],),
				self.anim_i, ANIM_NAMES[self.anim_i], self.frame_i, self.zoom))
		else:
			self.status.configure(text="anim %d %s, frame %d   |   zoom %d" % (
				self.anim_i, ANIM_NAMES[self.anim_i], self.frame_i, self.zoom))

	def _press(self, e, which):
		f = self.frame
		if f.is_empty():
			return
		x, y = self._pixel(e)
		c = self.fg if which == "fg" else self.bg
		t = self.tool.get()
		if t == "picker":
			if 0 <= x < f.w and 0 <= y < f.h:
				setattr(self, which, f.get(x, y))
				self.refresh_palette()
			return
		self.push_undo()
		if t == "gun":
			f.gun_x, f.gun_y = max(0, min(f.w, x)), max(0, min(f.h, y))
			self.mark(); self.refresh_all()
			return
		if t == "fill":
			self.flood(x, y, c)
			self.mark(); self.refresh_editor(); self.refresh_strip()
			return
		self.drag = (c, x, y, x, y)
		if t == "pencil":
			f.set(x, y, c)
			self.mark(); self.refresh_editor()
		else:
			self.temp = {(x, y): c}
			self.refresh_editor()

	def _motion(self, e):
		if not self.drag:
			return
		c, sx, sy, lx, ly = self.drag
		x, y = self._pixel(e)
		t = self.tool.get()
		if t == "pencil":
			for px, py in bresenham(lx, ly, x, y):
				self.frame.set(px, py, c)
		elif t == "line":
			self.temp = {p: c for p in bresenham(sx, sy, x, y)}
		elif t in ("rect", "box"):
			self.temp = {p: c for p in rect_points(sx, sy, x, y, t == "box")}
		self.drag = (c, sx, sy, x, y)
		self.refresh_editor()
		self._hover(e)

	def _release(self, e):
		if not self.drag:
			return
		if self.temp:
			for (x, y), c in self.temp.items():
				self.frame.set(x, y, c)
		self.temp = None
		self.drag = None
		self.mark()
		self.refresh_editor()
		self.refresh_strip()

	def flood(self, x, y, c):
		f = self.frame
		if not (0 <= x < f.w and 0 <= y < f.h):
			return
		old = f.get(x, y)
		if old == c:
			return
		stack = [(x, y)]
		while stack:
			px, py = stack.pop()
			if 0 <= px < f.w and 0 <= py < f.h and f.get(px, py) == old:
				f.set(px, py, c)
				stack += [(px + 1, py), (px - 1, py), (px, py + 1), (px, py - 1)]

	# ------------------------------------------------------------ frame ops

	def _frame_op(fn):
		def wrapped(self, *a):
			if self.frame.is_empty() and fn.__name__ not in ("paste_frame", "resize_frame"):
				return
			self.push_undo()
			fn(self, *a)
			self.mark()
			self.refresh_all()
		wrapped.__name__ = fn.__name__
		return wrapped

	def _remap(self, w, h, src_xy):
		"""A new w x h bitmap, each pixel from src_xy(x, y) in the old one (or 0)."""
		f = self.frame
		old, ow, oh = f.data, f.w, f.h
		new = bytearray(w * h)
		for y in range(h):
			for x in range(w):
				sx, sy = src_xy(x, y)
				if 0 <= sx < ow and 0 <= sy < oh:
					new[x + y * w] = old[sx + sy * ow]
		f.w, f.h, f.data = w, h, new

	def resize_frame(self):
		f = self.frame
		r = FieldsDialog(self.root, "Resize frame", [
			("width", f.w or 32, 1, MAX_SIZE), ("height", f.h or 32, 1, MAX_SIZE),
			("anchor: 0 top-left, 1 bottom-middle", 0, 0, 1)],
			note="The picture stays where the anchor says; anything outside the new size is cut off.").result
		if not r:
			return
		w, h, anchor = r
		self.push_undo()
		if anchor == 1 and not f.is_empty():
			dx, dy = (w - f.w) // 2, h - f.h
			self._remap(w, h, lambda x, y: (x - dx, y - dy))
			f.gun_x += dx; f.gun_y += dy
		else:
			self._remap(w, h, lambda x, y: (x, y))
		self.mark(); self.refresh_all()

	@_frame_op
	def crop_frame(self):
		f = self.frame
		xs = [i % f.w for i, v in enumerate(f.data) if v]
		ys = [i // f.w for i, v in enumerate(f.data) if v]
		if not xs:
			return
		x0, y0 = min(xs), min(ys)
		self._remap(max(xs) - x0 + 1, max(ys) - y0 + 1, lambda x, y: (x + x0, y + y0))
		f.gun_x = max(0, f.gun_x - x0); f.gun_y = max(0, f.gun_y - y0)

	@_frame_op
	def move_frame(self, dx, dy):
		self._remap(self.frame.w, self.frame.h, lambda x, y: (x - dx, y - dy))

	def move_frame_dialog(self):
		r = FieldsDialog(self.root, "Move frame", [("delta x", 0, -50, 50), ("delta y", 0, -50, 50)]).result
		if r:
			self.move_frame(*r)

	@_frame_op
	def fliph(self):
		f = self.frame
		self._remap(f.w, f.h, lambda x, y: (f.w - 1 - x, y))

	@_frame_op
	def flipv(self):
		f = self.frame
		self._remap(f.w, f.h, lambda x, y: (x, f.h - 1 - y))

	@_frame_op
	def clear_frame(self):
		self.frame.data = bytearray(len(self.frame.data))

	def copy_frame(self):
		self.clipboard = self.frame.copy()
		self.status.configure(text="copied frame %d" % self.frame_i)

	@_frame_op
	def paste_frame(self):
		if self.clipboard:
			self.anim.frames[self.frame_i] = self.clipboard.copy()

	def _anim_op(fn):
		def wrapped(self, *a):
			self.push_undo_anim()
			fn(self, *a)
			self.mark()
			self.refresh_all()
		wrapped.__name__ = fn.__name__
		return wrapped

	@_anim_op
	def insert_frame(self):
		self._insert_at(self.frame_i)

	@_anim_op
	def add_frame(self):
		if self._insert_at(self.frame_i + 1):
			self.frame_i += 1

	def _insert_at(self, i):
		a = self.anim
		if a.num_frames >= MAX_FRAMES:
			messagebox.showinfo("spriter", "An animation has at most %d frames." % MAX_FRAMES)
			return False
		like = a.frames[min(i, a.num_frames - 1)]
		nf = Frame(like.w or 32, like.h or 32)
		nf.ticks, nf.x_inc, nf.y_inc, nf.gun_x, nf.gun_y = like.ticks, like.x_inc, like.y_inc, like.gun_x, like.gun_y
		a.frames.insert(i, nf)
		a.frames.pop()
		a.num_frames += 1
		return True

	@_anim_op
	def delete_frame(self):
		a = self.anim
		if a.num_frames <= 1:
			a.frames[0] = Frame(a.frames[0].w, a.frames[0].h)
			return
		a.frames.pop(self.frame_i)
		a.frames.append(Frame())
		a.num_frames -= 1
		a.loop_start = min(a.loop_start, a.num_frames - 1)
		a.loop_end = min(a.loop_end, a.num_frames - 1)
		self.frame_i = min(self.frame_i, a.num_frames - 1)

	@_anim_op
	def set_all_from_first(self):
		a = self.anim
		f0 = a.frames[0]
		for f in a.frames[1:a.num_frames]:
			f.ticks, f.gun_x, f.gun_y, f.x_inc, f.y_inc = f0.ticks, f0.gun_x, f0.gun_y, f0.x_inc, f0.y_inc

	def mirror_anim(self):
		"""Walk right -> walk left (or back): every frame flipped, gun and x inc mirrored."""
		src = self.anim_i
		dst = (src + 10) % NUM_ANIMS
		if self.sprite.anims[dst].has_content() and not messagebox.askyesno(
				"spriter", "Replace “%s” with a mirror of “%s”?" % (ANIM_NAMES[dst], ANIM_NAMES[src])):
			return
		self._copy_anim(src, dst, mirror=True)

	def copy_anim_to(self):
		r = FieldsDialog(self.root, "Copy animation", [("to animation number", (self.anim_i + 1) % NUM_ANIMS, 0, NUM_ANIMS - 1)],
			note="\n".join("%2d %s" % (i, n) for i, n in enumerate(ANIM_NAMES))).result
		if r and r[0] != self.anim_i:
			if self.sprite.anims[r[0]].has_content() and not messagebox.askyesno(
					"spriter", "Replace “%s”?" % ANIM_NAMES[r[0]]):
				return
			self._copy_anim(self.anim_i, r[0], mirror=False)

	def _copy_anim(self, src, dst, mirror):
		s, d = self.sprite.anims[src], self.sprite.anims[dst]
		self.anim_i = dst
		self.push_undo_anim()
		d.num_frames, d.loop_on, d.loop_start, d.loop_end = s.num_frames, s.loop_on, s.loop_start, s.loop_end
		d.frames = [f.copy() for f in s.frames]
		if mirror:
			for f in d.frames:
				if f.is_empty():
					continue
				f.data = bytearray(b for y in range(f.h) for b in reversed(f.data[y * f.w:(y + 1) * f.w]))
				f.gun_x = max(0, f.w - f.gun_x - 4)	# the gun's a 4-wide bar
				f.x_inc = -f.x_inc
		self.frame_i = min(self.frame_i, d.num_frames - 1)
		self.mark()
		self.refresh_all()

	# ------------------------------------------------------------ preview

	def toggle_play(self):
		self.playing = not self.playing
		self.play_btn.configure(text="■ stop" if self.playing else "▶ play")
		self.preview_state.update(frame=0, tick=0, x=0.0, y=0.0)

	def _preview_tick(self):
		a = self.anim
		st = self.preview_state
		if self.playing:
			st["tick"] += 1
			f = a.frames[st["frame"] % a.num_frames]
			if st["tick"] > f.ticks:	# as the old editor: a frame shows for ticks + 1
				st["tick"] = 0
				if self.preview_move.get():
					st["x"] += f.x_inc; st["y"] += f.y_inc
				nxt = st["frame"] + 1
				if a.loop_on and st["frame"] == a.loop_end:
					nxt = a.loop_start
				st["frame"] = nxt % a.num_frames
			idx = st["frame"] % a.num_frames
		else:
			idx = self.frame_i
		self._draw_preview(a.frames[idx])
		self.root.after(TICK_MS, self._preview_tick)

	def _draw_preview(self, f):
		c = self.preview
		c.delete("all")
		W, H = int(c["width"]), int(c["height"])
		c.create_line(0, H - 8, W, H - 8, fill="#334")
		if f.is_empty():
			return
		s = 2 if f.w * 2 <= W - 20 and f.h * 2 <= H - 12 else 1
		im = self.frame_image(f).resize((f.w * s, f.h * s), Image.NEAREST)
		self._pv_photo = ImageTk.PhotoImage(im)
		st = self.preview_state
		x = (W - f.w * s) // 2
		y = H - 8 - f.h * s
		if self.playing and self.preview_move.get():
			span = W + f.w * s
			x = int((x + st["x"] * s) % span) - f.w * s // 2
			y += int(st["y"] * s) % 40 if st["y"] else 0
		c.create_image(x, y, anchor="nw", image=self._pv_photo)

	# ------------------------------------------------------------ files

	def _confirm_discard(self):
		if not self.dirty:
			return True
		r = messagebox.askyesnocancel("spriter", "Save the changes to %s first?" % (
			os.path.basename(self.path) if self.path else "this sprite"))
		if r is None:
			return False
		if r:
			return self.save()
		return True

	def new(self):
		if not self._confirm_discard():
			return
		self.sprite = Sprite()
		self._new_frames_default()
		self.path = None
		self.dirty = False
		self.anim_i = self.frame_i = 0
		self.undo_stack.clear(); self.redo_stack.clear()
		self.refresh_all()

	def open(self):
		if not self._confirm_discard():
			return
		p = filedialog.askopenfilename(title="Open sprite", filetypes=SPRITE_TYPES,
			initialdir=os.path.dirname(self.path) if self.path else None)
		if p:
			self.open_path(p)

	def open_path(self, p):
		try:
			self.sprite = sf.load_sprite(p)
		except (OSError, ValueError, Exception) as e:
			messagebox.showerror("spriter", "Couldn't open %s:\n%s" % (p, e))
			return
		self.path = p
		self.undo_stack.clear(); self.redo_stack.clear()
		first = next((i for i, a in enumerate(self.sprite.anims) if a.has_content()), 0)
		self.anim_i, self.frame_i = first, 0
		if self.sprite.palette:
			self._set_palette(self.sprite.palette, self.sprite.palette_source)
			self.palette_embedded = True
		elif self.palette_embedded or not self.palette_path:
			# the last sprite's own palette isn't this one's
			self.palette_embedded = False
			pal = find_default_palette(os.path.dirname(p))
			if pal:
				self._set_palette(sf.load_palette(pal), pal)
		self._apply_editor(self.sprite.editor)
		self.dirty = False
		self.refresh_all()

	def _editor_settings(self):
		"""What an XML sprite keeps of the editor."""
		return {"zoom": self.zoom, "grid": self.show_grid.get(), "onion": self.onion.get(),
			"gun": self.show_gun.get(), "move": self.preview_move.get(), "fg": self.fg, "bg": self.bg,
			"tool": self.tool.get(), "anim": self.anim_i, "frame": self.frame_i}

	def _apply_editor(self, ed):
		if not ed:
			return
		def num(k, lo, hi, default):
			try:
				return max(lo, min(hi, int(ed.get(k, default))))
			except ValueError:
				return default
		self.zoom = num("zoom", 1, 32, self.zoom)
		for k, var in (("grid", self.show_grid), ("onion", self.onion), ("gun", self.show_gun), ("move", self.preview_move)):
			if k in ed:
				var.set(ed[k] == "1")
		self.fg, self.bg = num("fg", 0, 255, self.fg), num("bg", 0, 255, self.bg)
		if ed.get("tool") in [t for t, _ in TOOLS]:
			self.tool.set(ed["tool"])
		self.anim_i = num("anim", 0, NUM_ANIMS - 1, self.anim_i)
		self.frame_i = min(num("frame", 0, MAX_FRAMES - 1, 0), self.anim.num_frames - 1)

	def save(self):
		if not self.path:
			return self.save_as()
		try:
			src = self.palette_path if self.palette_path and os.path.isfile(self.palette_path) else None
			sf.save_sprite(self.sprite, self.path, self.palette, src, self._editor_settings())
		except OSError as e:
			messagebox.showerror("spriter", "Couldn't save:\n%s" % e)
			return False
		self.dirty = False
		self._update_title()
		self.status.configure(text="saved %s" % self.path)
		if self.sheet_win:
			self.sheet_win.sprite_saved(self.path)
		return True

	def save_as(self, xml=None):
		"""Save as a .spr, or as an XML sprite (with its palette and the
		editor's settings): by the name's extension."""
		if xml is None:
			xml = bool(self.path) and self.path.lower().endswith(".xml")
		ext = ".xml" if xml else ".spr"
		types = [("XML sprites", "*.xml"), (".spr sprites", "*.spr")]
		p = filedialog.asksaveasfilename(title="Save sprite as XML" if xml else "Save sprite", defaultextension=ext,
			filetypes=types if xml else types[::-1], initialfile=(self.sprite.name or "sprite") + ext,
			initialdir=os.path.dirname(self.path) if self.path else None)
		if not p:
			return False
		if not os.path.splitext(p)[1]:
			p += ext
		self.path = p
		self.palette_embedded = p.lower().endswith(".xml")	# a .spr has no palette
		ok = self.save()
		self.refresh_palette()
		return ok

	def save_as_xml(self):
		return self.save_as(xml=True)

	def quit(self):
		if self._confirm_discard() and (not self.sheet_win or self.sheet_win._confirm_discard()):
			self.root.destroy()

	# ------------------------------------------------------------ sprite sheets

	def sheet_window(self):
		"""The sprite sheet window (sheetwin.py): a new sheet, or the open one."""
		if self.sheet_win:
			self.sheet_win.win.lift()
			return self.sheet_win
		from sheetwin import SheetWindow
		self.sheet_win = SheetWindow(self)
		return self.sheet_win

	def open_sheet(self):
		w = self.sheet_window()
		w.open()

	# ------------------------------------------------------------ palettes

	def _set_palette(self, pal, path):
		self.palette = list(pal)
		self.palette_path = path
		if self.palette_embedded and (self.path or "").lower().endswith(".xml"):
			self.mark()		# it's saved in the sprite

	def load_palette(self):
		p = filedialog.askopenfilename(title="Load palette", filetypes=[("Palettes", "*.pcx *.PCX *.png *.gif *.pal"), ("All files", "*")])
		if not p:
			return
		try:
			self._set_palette(sf.load_palette(p), p)
		except (OSError, ValueError) as e:
			messagebox.showerror("spriter", str(e))
			return
		self.refresh_all()

	def save_palette(self):
		p = filedialog.asksaveasfilename(title="Save palette", defaultextension=".pal", filetypes=[("JASC palette", "*.pal")])
		if p:
			sf.save_palette(self.palette, p)

	# ------------------------------------------------------------ images in and out

	def _to_indices(self, im):
		"""An image as palette indices: indexed images keep theirs (offering to
		take on their palette); others are matched to the nearest colour."""
		if im.mode == "P":
			p = im.getpalette() or []
			theirs = [tuple(p[i * 3:i * 3 + 3]) for i in range(len(p) // 3)]
			used = sorted(set(im.getdata()))
			differs = any(i < len(theirs) and theirs[i] != self.palette[i] for i in used if i)
			if differs and messagebox.askyesno("spriter",
					"This image has its own palette, different from the one in use.\n\n"
					"Use its palette? (No keeps the pixels' numbers and shows them in the current palette.)"):
				self._set_palette((theirs + [(0, 0, 0)] * 256)[:256], getattr(im, "filename", "image") or "image")
			t = im.info.get("transparency")
			data = bytearray(im.tobytes())
			if isinstance(t, int) and t != 0:
				data = bytearray(0 if v == t else (v if v != 0 else t) for v in data)
			return data
		im = im.convert("RGBA")
		cache = {}
		pal = self.palette
		out = bytearray()
		for r, g, b, a in im.getdata():
			if a < 128:
				out.append(0)
				continue
			k = (r, g, b)
			if k not in cache:
				cache[k] = min(range(1, 256), key=lambda i: (pal[i][0] - r) ** 2 + (pal[i][1] - g) ** 2 + (pal[i][2] - b) ** 2)
			out.append(cache[k])
		return out

	def _open_image(self, title):
		p = filedialog.askopenfilename(title=title, filetypes=IMAGE_TYPES)
		if not p:
			return None, None
		try:
			return p, Image.open(p)
		except OSError as e:
			messagebox.showerror("spriter", "Couldn't open %s:\n%s" % (p, e))
			return None, None

	def import_frame(self):
		p, im = self._open_image("Load frame from image")
		if im is None:
			return
		if im.width > MAX_SIZE or im.height > MAX_SIZE:
			if not messagebox.askyesno("spriter", "That's %dx%d; a frame is at most %dx%d. Use its top-left corner?" % (
					im.width, im.height, MAX_SIZE, MAX_SIZE)):
				return
			im = im.crop((0, 0, min(MAX_SIZE, im.width), min(MAX_SIZE, im.height)))
		self.push_undo()
		f = self.frame
		f.w, f.h = im.width, im.height
		f.data = self._to_indices(im)
		self.mark(); self.refresh_all()

	def import_sheet(self):
		p, im = self._open_image("Load frames from a sheet")
		if im is None:
			return
		a = self.anim
		r = FieldsDialog(self.root, "Frames from a sheet", [
			("cell width", min(im.width, 32), 1, im.width), ("cell height", min(im.height, 43), 1, im.height),
			("row (from 0)", 0, 0, 999), ("first column", 0, 0, 999),
			("how many", MAX_FRAMES - self.frame_i, 1, MAX_FRAMES - self.frame_i),
			("trim to what's drawn (0/1)", 1, 0, 1)],
			note="%s is %dx%d. The frames go into “%s” from frame %d on, replacing what's there. "
			     "Trimming keeps the frames lined up with each other (one box round all of them)." % (
				os.path.basename(p), im.width, im.height, ANIM_NAMES[self.anim_i], self.frame_i)).result
		if not r:
			return
		cw, ch, row, col, n, trim = r
		cells = []
		for k in range(n):
			x0, y0 = (col + k) * cw, row * ch
			if x0 + cw > im.width or y0 + ch > im.height:
				break
			cells.append(im.crop((x0, y0, x0 + cw, y0 + ch)))
		if not cells:
			messagebox.showerror("spriter", "No cells there: the sheet's too small for that row and column.")
			return
		if cw > MAX_SIZE or ch > MAX_SIZE:
			messagebox.showerror("spriter", "Cells are at most %dx%d." % (MAX_SIZE, MAX_SIZE))
			return
		datas = [self._to_indices(c) if k == 0 else None for k, c in enumerate(cells)]
		for k in range(1, len(cells)):	# the palette question once, for the first only
			c = cells[k]
			datas[k] = bytearray(c.tobytes()) if c.mode == "P" else self._to_indices(c)
		box = (0, 0, cw, ch)
		if trim:
			xs = [i % cw for d in datas for i, v in enumerate(d) if v]
			ys = [i // cw for d in datas for i, v in enumerate(d) if v]
			if xs:
				box = (min(xs), min(ys), max(xs) + 1, max(ys) + 1)
		self.push_undo_anim()
		bw, bh = box[2] - box[0], box[3] - box[1]
		for k, d in enumerate(datas):
			f = Frame(bw, bh)
			old = a.frames[self.frame_i + k]
			f.ticks, f.x_inc, f.y_inc, f.gun_x, f.gun_y = old.ticks, old.x_inc, old.y_inc, old.gun_x, old.gun_y
			for y in range(bh):
				for x in range(bw):
					f.data[x + y * bw] = d[(x + box[0]) + (y + box[1]) * cw]
			a.frames[self.frame_i + k] = f
		a.num_frames = max(a.num_frames, self.frame_i + len(datas))
		self.mark(); self.refresh_all()

	def _save_png(self, im, title, initial):
		p = filedialog.asksaveasfilename(title=title, defaultextension=".png", filetypes=[("PNG", "*.png")], initialfile=initial)
		if p:
			im.save(p, transparency=0)
			self.status.configure(text="wrote %s" % p)

	def _indexed(self, w, h):
		im = Image.new("P", (w, h), 0)
		im.putpalette(sf.flat_palette(self.palette))
		return im

	def export_frame(self):
		im = self.frame_image(self.frame, rgba=False)
		if im is not None:
			self._save_png(im, "Export frame", "%s_%d_%d.png" % (self.sprite.name, self.anim_i, self.frame_i))

	def _strip_of(self, a, cw, ch):
		im = self._indexed(cw * a.num_frames, ch)
		for i, f in enumerate(a.frames[:a.num_frames]):
			fi = self.frame_image(f, rgba=False)
			if fi is not None:
				mask = Image.frombytes("1", (f.w, f.h), bytes(255 if v else 0 for v in f.data))
				im.paste(fi, (i * cw + (cw - f.w) // 2, ch - f.h), mask.convert("L"))
		return im

	def export_anim(self):
		a = self.anim
		fs = [f for f in a.frames[:a.num_frames] if not f.is_empty()]
		if not fs:
			return
		cw, ch = max(f.w for f in fs), max(f.h for f in fs)
		self._save_png(self._strip_of(a, cw, ch), "Export animation strip",
			"%s_%s.png" % (self.sprite.name, ANIM_NAMES[self.anim_i].replace(" ", "_")))

	def export_sheet(self):
		"""Every animation with something in it, a row each, frames bottom-aligned in equal cells."""
		rows = [a for a in self.sprite.anims if a.has_content()]
		fs = [f for a in rows for f in a.frames[:a.num_frames] if not f.is_empty()]
		if not fs:
			return
		cw, ch = max(f.w for f in fs), max(f.h for f in fs)
		cols = max(a.num_frames for a in rows)
		sheet = self._indexed(cw * cols, ch * len(rows))
		for j, a in enumerate(rows):
			sheet.paste(self._strip_of(a, cw, ch), (0, j * ch))
		self._save_png(sheet, "Export sprite sheet", "%s_sheet.png" % self.sprite.name)


def main():
	root = tk.Tk()
	root.geometry("1320x820")
	try:
		ttk.Style().theme_use("clam")
	except tk.TclError:
		pass
	Spriter(root, sys.argv[1] if len(sys.argv) > 1 else None)
	root.mainloop()


if __name__ == "__main__":
	main()
