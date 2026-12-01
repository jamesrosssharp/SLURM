"""The sprite sheet window of spriter (sheet.py is the sheet itself)."""
import os
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, colorchooser

from PIL import Image, ImageTk

import sprfile as sf
from sheet import Sheet, MODES, MODE_NAMES, rgb444, word444


class SheetWindow:
	def __init__(self, app, sheet=None):
		self.app = app
		self.win = tk.Toplevel(app.root)
		self.win.geometry("1280x820")
		self.sheet = sheet or Sheet()
		self.dirty = False
		self.zoom = 2
		self.sel = None			# a Placement
		self.drag = None
		self.photos = {}
		self._build_menu()
		self._build_ui()
		self.win.protocol("WM_DELETE_WINDOW", self.close)
		self.win.bind("<Control-s>", lambda e: self.save())
		self.win.bind("<Delete>", lambda e: self.remove_selected())
		for k, d in (("Left", (-1, 0)), ("Right", (1, 0)), ("Up", (0, -1)), ("Down", (0, 1))):
			self.win.bind("<%s>" % k, lambda e, d=d: self.nudge(*d))
		self.load_settings()
		self.refresh_all()
		for m in getattr(self.sheet, "missing", []):
			messagebox.showwarning("Sprite sheet", m, parent=self.win)

	# ------------------------------------------------------------ UI

	def _build_menu(self):
		m = tk.Menu(self.win)
		f = tk.Menu(m, tearoff=0)
		f.add_command(label="New sheet", command=self.new)
		f.add_command(label="Open sheet…", command=self.open)
		f.add_command(label="Save sheet", accelerator="Ctrl+S", command=self.save)
		f.add_command(label="Save sheet as…", command=self.save_as)
		f.add_separator()
		f.add_command(label="Export PNG and raw…", command=self.export)
		f.add_separator()
		f.add_command(label="Close", command=self.close)
		m.add_cascade(label="File", menu=f)
		s = tk.Menu(m, tearoff=0)
		s.add_command(label="Add sprite…", command=self.add_sprite)
		s.add_command(label="Add the sprite being edited", command=self.add_current)
		s.add_command(label="Put the chosen frames on the sheet", command=self.put_chosen)
		s.add_separator()
		s.add_command(label="Pack (lay all the frames out again)", command=self.pack)
		s.add_command(label="Make the palette from the frames", command=self.make_palette)
		s.add_command(label="Take all the frames off", command=self.clear)
		m.add_cascade(label="Sheet", menu=s)
		self.win.configure(menu=m)

	def _build_ui(self):
		w = self.win
		top = ttk.Frame(w, padding=(8, 6))
		top.pack(side="top", fill="x")
		ttk.Label(top, text="Name").pack(side="left")
		self.name_var = tk.StringVar()
		self.name_var.trace_add("write", lambda *_: self._setting("name", self.name_var.get()))
		ttk.Entry(top, textvariable=self.name_var, width=10).pack(side="left", padx=(4, 10))
		ttk.Label(top, text="Mode").pack(side="left")
		self.mode_var = tk.StringVar()
		mc = ttk.Combobox(top, textvariable=self.mode_var, values=[MODE_NAMES[m] for m in MODES], state="readonly", width=16)
		mc.pack(side="left", padx=(4, 12))
		mc.bind("<<ComboboxSelected>>", lambda e: self.set_mode())
		self.dither_var = tk.BooleanVar()
		ttk.Checkbutton(top, text="Dither", variable=self.dither_var, command=self.set_dither).pack(side="left")
		self.crop_var = tk.BooleanVar()
		ttk.Checkbutton(top, text="Crop", variable=self.crop_var, command=self.set_crop).pack(side="left", padx=(8, 0))
		ttk.Label(top, text="Palette").pack(side="left", padx=(12, 4))
		self.palmode_var = tk.StringVar()
		ttk.Radiobutton(top, text="auto", value="auto", variable=self.palmode_var,
				command=self.set_palmode).pack(side="left")
		ttk.Radiobutton(top, text="fixed", value="fixed", variable=self.palmode_var,
				command=self.set_palmode).pack(side="left", padx=(4, 0))
		ttk.Label(top, text="Grid").pack(side="left", padx=(12, 4))
		self.gw_var, self.gh_var = tk.StringVar(), tk.StringVar()
		for v in (self.gw_var, self.gh_var):
			ttk.Spinbox(top, from_=1, to=128, textvariable=v, width=4, command=self.set_grid).pack(side="left")
			v.trace_add("write", lambda *_: self.set_grid())
		self.show_grid = tk.BooleanVar(value=True)
		ttk.Checkbutton(top, text="show", variable=self.show_grid, command=self.draw).pack(side="left", padx=(4, 0))
		ttk.Label(top, text="Zoom").pack(side="left", padx=(12, 4))
		self.zoom_var = tk.StringVar(value="2")
		zc = ttk.Combobox(top, textvariable=self.zoom_var, values=("1", "2", "3", "4"), state="readonly", width=3)
		zc.pack(side="left")
		zc.bind("<<ComboboxSelected>>", lambda e: self.set_zoom(int(self.zoom_var.get())))
		ttk.Button(top, text="Export…", command=self.export).pack(side="right")
		ttk.Button(top, text="Save", command=self.save).pack(side="right", padx=4)
		ttk.Button(top, text="Pack", command=self.pack).pack(side="right", padx=4)

		self.status = ttk.Label(w, text="", anchor="w", padding=(8, 2))
		self.status.pack(side="bottom", fill="x")

		main = ttk.PanedWindow(w, orient="horizontal")
		main.pack(fill="both", expand=True, padx=6, pady=(0, 4))

		left = ttk.Frame(main, padding=(0, 0, 6, 0))
		main.add(left, weight=0)
		ttk.Label(left, text="Sprites", font=("TkDefaultFont", 10, "bold")).pack(anchor="w")
		self.tree = ttk.Treeview(left, show="tree", selectmode="extended", height=20)
		self.tree.column("#0", width=230)
		self.tree.pack(fill="both", expand=True)
		self.tree.bind("<Double-1>", lambda e: self.put_chosen())
		self.tree.bind("<ButtonPress-1>", self._tree_press)
		self.tree.bind("<B1-Motion>", self._tree_motion)
		self.tree.bind("<ButtonRelease-1>", self._tree_release)
		self._tdrag = None
		self.dragging = None		# frames being dragged onto the sheet
		row = ttk.Frame(left)
		row.pack(fill="x", pady=4)
		ttk.Button(row, text="Add sprite…", command=self.add_sprite).pack(side="left")
		ttk.Button(row, text="This sprite", command=self.add_current).pack(side="left", padx=4)
		ttk.Button(row, text="Palette…", command=self.choose_source_palette).pack(side="left")
		ttk.Button(row, text="Remove", command=self.remove_source).pack(side="left", padx=4)
		ttk.Button(left, text="Put the chosen frames on the sheet", command=self.put_chosen).pack(fill="x")
		ttk.Label(left, text="Choose a sprite, animations or frames (Ctrl / Shift click)\n"
			  "and drag them onto the sheet, or double click to put\nthem in the first free place.",
			  foreground="#666").pack(anchor="w", pady=4)

		cf = ttk.Frame(main)
		main.add(cf, weight=1)
		self.canvas = tk.Canvas(cf, bg="#2a2a33", highlightthickness=0)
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
		c.bind("<Button-4>", lambda e: c.yview_scroll(-3, "units"))
		c.bind("<Button-5>", lambda e: c.yview_scroll(3, "units"))
		c.bind("<MouseWheel>", lambda e: c.yview_scroll(-1 if e.delta > 0 else 1, "units"))

		right = ttk.Frame(main, padding=(6, 0, 0, 0))
		main.add(right, weight=0)
		ttk.Label(right, text="Palette", font=("TkDefaultFont", 10, "bold")).pack(anchor="w")
		self.pal_canvas = tk.Canvas(right, width=8 * 26, height=4 * 26, highlightthickness=0, bg="#dcdad5")
		self.pal_canvas.pack(anchor="w", pady=4)
		self.pal_canvas.bind("<Button-1>", self._pal_click)
		self.pal_note = ttk.Label(right, text="", foreground="#555", wraplength=220, justify="left")
		self.pal_note.pack(anchor="w")
		ttk.Button(right, text="Make it from the frames", command=self.make_palette).pack(anchor="w", pady=4)
		ttk.Separator(right).pack(fill="x", pady=6)
		self.info = ttk.Label(right, text="", justify="left", wraplength=220)
		self.info.pack(anchor="w")
		self.sel_info = ttk.Label(right, text="", justify="left", wraplength=220, foreground="#1f4e9e")
		self.sel_info.pack(anchor="w", pady=(8, 0))
		self.problems = tk.Text(right, width=30, height=12, wrap="word", font=("TkDefaultFont", 9), bg="#fbfbf8",
					fg="#b3261e", borderwidth=0, highlightthickness=0, state="disabled")
		self.problems.pack(fill="both", expand=True, pady=(8, 0))

	# ------------------------------------------------------------ settings

	def load_settings(self):
		s = self.sheet
		self._loading = True
		self.name_var.set(s.name)
		self.mode_var.set(MODE_NAMES[(s.bpp, s.width)])
		self.dither_var.set(s.dither)
		self.crop_var.set(s.crop)
		self.palmode_var.set(s.palette_mode)
		self.gw_var.set(str(s.grid[0]))
		self.gh_var.set(str(s.grid[1]))
		self._loading = False

	def _setting(self, attr, v):
		if getattr(self, "_loading", False) or getattr(self.sheet, attr) == v:
			return
		setattr(self.sheet, attr, v)
		self.mark()

	def set_mode(self):
		mode = next(m for m in MODES if MODE_NAMES[m] == self.mode_var.get())
		if mode != (self.sheet.bpp, self.sheet.width):
			self.sheet.set_mode(*mode)
			self.mark()
			self.refresh_all()

	def set_dither(self):
		self.sheet.dither = self.dither_var.get()
		self.mark()
		self.draw()

	def set_crop(self):
		"""Frames cropped to what's drawn, or whole: they keep their places
		(Pack lays them out again)."""
		self.sheet.set_crop(self.crop_var.get())
		self.photos.clear()
		self.mark()
		self.refresh_all()
		self.status.configure(text="Frames %s: Pack to lay them out again" % (
			"cropped to what's drawn" if self.sheet.crop else "whole"))

	def set_palmode(self):
		self.sheet.palette_mode = self.palmode_var.get()
		if self.sheet.palette_mode == "auto":
			self.sheet.make_palette()
		self.mark()
		self.refresh_all()

	def set_grid(self):
		if getattr(self, "_loading", False):
			return
		try:
			g = (max(1, int(self.gw_var.get())), max(1, int(self.gh_var.get())))
		except ValueError:
			return
		if g != self.sheet.grid:
			self.sheet.grid = g
			self.mark()
			self.draw()

	def set_zoom(self, z):
		self.zoom = z
		self.photos.clear()
		self.draw()

	def mark(self):
		if not self.dirty:
			self.dirty = True
		self._title()

	def _title(self):
		name = os.path.basename(self.sheet.path) if self.sheet.path else "untitled"
		self.win.title("Sprite sheet — %s%s" % (name, " *" if self.dirty else ""))

	# ------------------------------------------------------------ files

	def _confirm_discard(self):
		if not self.dirty:
			return True
		r = messagebox.askyesnocancel("Sprite sheet", "Save the sheet first?", parent=self.win)
		if r is None:
			return False
		return self.save() if r else True

	def new(self):
		if self._confirm_discard():
			self.sheet = Sheet()
			self.dirty = False
			self.sel = None
			self.load_settings()
			self.refresh_all()

	def open(self):
		if not self._confirm_discard():
			return
		p = filedialog.askopenfilename(parent=self.win, title="Open a sprite sheet",
					       filetypes=[("Sprite sheets", "*.xml"), ("All files", "*")])
		if p:
			self.open_path(p)

	def open_path(self, p):
		try:
			s = Sheet.load(p, self._fallback())
		except Exception as ex:
			messagebox.showerror("Sprite sheet", "Couldn't open %s:\n%s" % (p, ex), parent=self.win)
			return
		self.sheet = s
		self.dirty = False
		self.sel = None
		self.photos.clear()
		self.load_settings()
		self.refresh_all()
		for m in s.missing:
			messagebox.showwarning("Sprite sheet", m, parent=self.win)
		self._palette_warnings()

	def save(self):
		if not self.sheet.path:
			return self.save_as()
		try:
			self.sheet.save(self.sheet.path)
		except OSError as ex:
			messagebox.showerror("Sprite sheet", str(ex), parent=self.win)
			return False
		self.dirty = False
		self._title()
		self.status.configure(text="Saved %s" % self.sheet.path)
		return True

	def save_as(self):
		p = filedialog.asksaveasfilename(parent=self.win, title="Save the sprite sheet", defaultextension=".xml",
						 filetypes=[("Sprite sheets", "*.xml")], initialfile=self.sheet.name + ".xml")
		if not p:
			return False
		self.sheet.path = p
		return self.save()

	def export(self):
		if not self.sheet.frames:
			messagebox.showinfo("Sprite sheet", "There are no frames on the sheet.", parent=self.win)
			return
		probs = self.sheet.problems()
		if probs and not messagebox.askyesno("Sprite sheet", "%d frames have problems (%s). Export anyway?" % (
				len(probs), probs[0][1]), parent=self.win):
			return
		d = os.path.dirname(self.sheet.path) if self.sheet.path else None
		p = filedialog.asksaveasfilename(parent=self.win, title="Export: the PNG (and .bin, _pal.bin, .h beside it)",
						 defaultextension=".png", filetypes=[("PNG", "*.png")],
						 initialfile=self.sheet.name + ".png", initialdir=d)
		if not p:
			return
		self.win.configure(cursor="watch")
		self.win.update_idletasks()
		try:
			files = self.sheet.export(p)
		finally:
			self.win.configure(cursor="")
		s = self.sheet
		self.status.configure(text="Exported %s (%dx%d, %d bpp, %d words)" % (
			", ".join(os.path.basename(f) for f in files), s.width, s.height, s.bpp, s.height * s.stride))

	def close(self):
		if self._confirm_discard():
			self.win.destroy()
			self.app.sheet_win = None

	# ------------------------------------------------------------ sprites

	def add_sprite(self):
		ps = filedialog.askopenfilenames(parent=self.win, title="Sprites for the sheet",
						 filetypes=[("Sprites", "*.spr *.SPR *.xml"), ("All files", "*")])
		for p in ps:
			self._add_source(p)

	def add_current(self):
		app = self.app
		if not app.path or app.dirty:
			if not messagebox.askyesno("Sprite sheet", "The sheet takes sprites from their files: save this one first?",
						   parent=self.win):
				return
			if not app.save():
				return
		self._add_source(app.path, app.palette_path)

	def _fallback(self):
		"""spriter's palette, for a sprite with none of its own or near it."""
		app = self.app
		return (app.palette, app.palette_path if app.palette_path and os.path.isfile(app.palette_path) else None)

	def _palette_warnings(self):
		bad = [s.name for s in self.sheet.sources if s.palette_from == "built-in"]
		if bad:
			messagebox.showwarning("Sprite sheet", "%s: no palette found, so the built-in one is used and the colours "
					       "will be wrong. Choose its palette (Palette… under the sprites)." % ", ".join(bad),
					       parent=self.win)

	def choose_source_palette(self):
		ids = {int(i.split(":")[1]) for i in self.tree.selection()}
		srcs = [s for s in self.sheet.sources if s.id in ids]
		if not srcs:
			self.status.configure(text="Choose a sprite on the left first")
			return
		own = [s.name for s in srcs if s.palette_from == "own"]
		srcs = [s for s in srcs if s.palette_from != "own"]
		if own:
			messagebox.showinfo("Sprite sheet", "%s: an XML sprite has its own palette (change it in spriter)." %
					    ", ".join(own), parent=self.win)
		if not srcs:
			return
		p = filedialog.askopenfilename(parent=self.win, title="The palette of %s" % ", ".join(s.name for s in srcs),
					       filetypes=[("Palettes", "*.pcx *.PCX *.png *.gif *.pal"), ("All files", "*")])
		if not p:
			return
		try:
			for s in srcs:
				self.sheet.set_source_palette(s, p)
		except (OSError, ValueError) as ex:
			messagebox.showerror("Sprite sheet", str(ex), parent=self.win)
			return
		self.photos.clear()
		self.mark()
		self.refresh_all()

	def _add_source(self, p, palette_path=None):
		try:
			src = self.sheet.source(p, palette_path, self._fallback())
		except Exception as ex:
			messagebox.showerror("Sprite sheet", "Couldn't load %s:\n%s" % (p, ex), parent=self.win)
			return None
		self.mark()
		self.refresh_tree()
		self.tree.selection_set("s:%d" % src.id)
		self.tree.item("s:%d" % src.id, open=True)
		self.status.configure(text="%s (colours: %s): drag its frames onto the sheet" % (src.name, src.palette_note))
		if src.palette_from == "built-in":
			self._palette_warnings()
		return src

	def remove_source(self):
		ids = {int(i.split(":")[1]) for i in self.tree.selection()}
		for src in [s for s in self.sheet.sources if s.id in ids]:
			n = sum(p.src is src for p in self.sheet.frames)
			if n and not messagebox.askyesno("Sprite sheet", "Take %s and its %d frames off the sheet?" % (src.name, n),
							 parent=self.win):
				continue
			self.sheet.remove_source(src)
			self.mark()
		self.sel = None
		self.refresh_all()

	def _chosen_frames(self, iids):
		"""The frames tree items stand for: [(source, anim, frame)]"""
		out = []
		for iid in iids:
			parts = iid.split(":")
			src = next((q for q in self.sheet.sources if q.id == int(parts[1])), None)
			if not src:
				continue
			anims = [int(parts[2])] if len(parts) > 2 else range(sf.NUM_ANIMS)
			for a in anims:
				frames = [int(parts[3])] if len(parts) > 3 else range(src.sprite.anims[a].num_frames)
				out += [(src, a, i) for i in frames if src.frame(a, i)]
		return list(dict.fromkeys(out))

	def put_chosen(self):
		chosen = {}
		for iid in self.tree.selection():
			parts = iid.split(":")
			src = next((s for s in self.sheet.sources if s.id == int(parts[1])), None)
			if not src:
				continue
			anims = [int(parts[2])] if len(parts) > 2 else range(sf.NUM_ANIMS)
			for a in anims:
				frames = [int(parts[3])] if len(parts) > 3 else range(src.sprite.anims[a].num_frames)
				for i in frames:
					if src.frame(a, i):
						chosen.setdefault(src, []).append((a, i))
		if not chosen:
			self.status.configure(text="Choose a sprite, animations or frames on the left first")
			return
		have = {(p.src, p.anim, p.frame) for p in self.sheet.frames}
		n = skipped = 0
		for src, frames in chosen.items():
			new = [(a, i) for a, i in dict.fromkeys(frames) if (src, a, i) not in have]
			skipped += len(frames) - len(new)
			n += len(self.sheet.add(src, new))
		self.mark()
		self.refresh_all()
		self.status.configure(text="Put %d frames on the sheet%s" % (n, " (%d were on it already)" % skipped if skipped else ""))

	def sprite_saved(self, path):
		"""spriter saved a sprite: if the sheet has it, read it again."""
		if self.sheet.reload(path):
			self.photos.clear()
			self.refresh_all()

	# ------------------------------------------------------------ the sheet

	def pack(self):
		self.sheet.pack()
		self.mark()
		self.draw()

	def make_palette(self):
		self.sheet.make_palette(force=True)
		self.mark()
		self.refresh_all()

	def clear(self):
		if self.sheet.frames and messagebox.askyesno("Sprite sheet", "Take all the frames off the sheet?", parent=self.win):
			self.sheet.frames = []
			self.sheet.make_palette()
			self.sel = None
			self.mark()
			self.refresh_all()

	def remove_selected(self):
		if self.sel and self.sel in self.sheet.frames:
			self.sheet.remove(self.sel)
			self.sel = None
			self.mark()
			self.refresh_all()

	def nudge(self, dx, dy):
		if not self.sel or isinstance(self.win.focus_get(), (tk.Entry, ttk.Entry, ttk.Spinbox, ttk.Treeview)):
			return
		p = self.sel
		p.x = self.sheet.align(max(0, p.x + dx * self.sheet.ppw))	# a word across, a pixel down
		p.y = max(0, p.y + dy)
		self.mark()
		self.draw()

	# ------------------------------------------------------------ drag and drop

	def _tree_press(self, e):
		t = self.tree
		iid = t.identify_row(e.y)
		self._tdrag = None
		if not iid or "indicator" in t.identify_element(e.x, e.y):
			return None
		self._tdrag = {"x": e.x_root, "y": e.y_root, "iid": iid, "on": False, "defer": False}
		if iid in t.selection() and not e.state & 0x5:
			# keep the selection, to drag all of it; a plain click chooses just this, on release
			self._tdrag["defer"] = True
			return "break"
		return None

	def _tree_motion(self, e):
		d = self._tdrag
		if not d:
			return None
		if not d["on"]:
			if abs(e.x_root - d["x"]) + abs(e.y_root - d["y"]) < 6:
				return "break" if d["defer"] else None
			t = self.tree
			iids = t.selection() if d["iid"] in t.selection() else (d["iid"],)
			frames = self._chosen_frames(iids)
			if not frames:
				self._tdrag = None
				return None
			d["on"] = True
			crop = self.sheet.crop
			ghosts = [(src, a, i) + tuple(src.cut(a, i, crop)[2:4]) for src, a, i in frames]
			self.begin_drag([g for g in ghosts if g[3]], lambda: frames)
		self.drag_over(e.x_root, e.y_root)
		return "break"

	def _tree_release(self, e):
		d, self._tdrag = self._tdrag, None
		if not d:
			return None
		if d["on"]:
			self.end_drag(e.x_root, e.y_root)
			return "break"
		if d["defer"]:
			self.tree.selection_set(d["iid"])
		return None

	def begin_drag(self, ghosts, frames):
		"""Start dragging frames onto the sheet. ghosts: [(source or None,
		anim, frame, w, h)] to show; frames: called on the drop for the
		[(source, anim, frame)] to put down (or None not to)."""
		self.dragging = (ghosts, frames)
		self.win.configure(cursor="hand2")
		self.status.configure(text="Drop %d frame%s on the sheet" % (len(ghosts), "" if len(ghosts) == 1 else "s"))

	def _over_canvas(self, x_root, y_root):
		"""Sheet pixels under the pointer, or None when it isn't over the sheet."""
		c = self.canvas
		if c.winfo_containing(x_root, y_root) is not c:
			return None
		cx = c.canvasx(x_root - c.winfo_rootx())
		cy = c.canvasy(y_root - c.winfo_rooty())
		return int(cx // self.zoom), int(cy // self.zoom)

	def drag_over(self, x_root, y_root):
		c, z = self.canvas, self.zoom
		c.delete("ghost")
		if not self.dragging:
			return
		at = self._over_canvas(x_root, y_root)
		if at is None:
			return
		# scroll when near the top or bottom
		y = y_root - c.winfo_rooty()
		if y < 24:
			c.yview_scroll(-1, "units")
		elif y > c.winfo_height() - 24:
			c.yview_scroll(1, "units")
		ghosts = self.dragging[0]
		spots = self.sheet.layout_group([(w, h) for _, _, _, w, h in ghosts], *at)
		for (src, a, i, w, h), (x, y) in zip(ghosts, spots):
			if src is not None:
				c.create_image(x * z, y * z, anchor="nw", image=self._ghost_photo(src, a, i), tags="ghost")
			c.create_rectangle(x * z, y * z, (x + w) * z, (y + h) * z, outline="#ffd34f", dash=(4, 3), tags="ghost")

	def _ghost_photo(self, src, a, i):
		"""A frame in its sprite's own colours (the sheet's palette may not
		have them yet)."""
		key = ("ghost", src.path, a, i, self.sheet.crop, self.zoom)
		if key not in self.photos:
			_, _, w, h, data = src.cut(a, i, self.sheet.crop)
			im = Image.frombytes("P", (w, h), data)
			im.putpalette(sf.flat_palette(src.palette))
			im = im.convert("RGBA")
			im.putalpha(Image.frombytes("L", (w, h), bytes(200 if v else 0 for v in data)))
			self.photos[key] = ImageTk.PhotoImage(im.resize((w * self.zoom, h * self.zoom), Image.NEAREST))
		return self.photos[key]

	def end_drag(self, x_root, y_root):
		self.canvas.delete("ghost")
		self.win.configure(cursor="")
		if not self.dragging:
			return
		_, frames_fn = self.dragging
		self.dragging = None
		at = self._over_canvas(x_root, y_root)
		if at is None:
			self.status.configure(text="")
			return
		frames = frames_fn()
		if not frames:
			return
		placed = self.sheet.drop(frames, *at)
		if placed:
			self.sel = placed[0]
			self.mark()
			self.refresh_all()
			self.status.configure(text="Put %d frame%s at %d, %d" % (
				len(placed), "" if len(placed) == 1 else "s", placed[0].x, placed[0].y))

	# ------------------------------------------------------------ the mouse

	def _pos(self, e):
		z = self.zoom
		return int(self.canvas.canvasx(e.x) // z), int(self.canvas.canvasy(e.y) // z)

	def _at(self, x, y):
		for p in reversed(self.sheet.frames):
			l, t, r, b = p.rect()
			if l <= x < r and t <= y < b:
				return p
		return None

	def _press(self, e):
		self.canvas.focus_set()
		x, y = self._pos(e)
		self.sel = self._at(x, y)
		if self.sel:
			self.drag = (self.sel, x - self.sel.x, y - self.sel.y, self.sel.x, self.sel.y)
			self.sheet.frames.remove(self.sel)		# on top
			self.sheet.frames.append(self.sel)
		self.draw()

	def _motion(self, e):
		if not self.drag:
			return
		p, ox, oy, _, _ = self.drag
		x, y = self._pos(e)
		nx, ny = self.sheet.snap(x - ox, y - oy)
		if (nx, ny) != (p.x, p.y):
			p.x, p.y = nx, ny
			self.draw()

	def _release(self, e):
		if self.drag:
			p, _, _, x0, y0 = self.drag
			if (p.x, p.y) != (x0, y0):
				self.mark()
			self.drag = None
			self.draw()

	def _right(self, e):
		x, y = self._pos(e)
		p = self._at(x, y)
		if p:
			self.sel = p
			self.remove_selected()

	def _pal_click(self, e):
		i = (e.y // 26) * 8 + e.x // 26
		s = self.sheet
		if not 1 <= i < s.colours:
			return
		c = colorchooser.askcolor(color="#%02x%02x%02x" % s.palette[i], parent=self.win,
					  title="Colour %d (it becomes RGB444; the palette becomes fixed)" % i)
		if not c or not c[0]:
			return
		s.palette[i] = rgb444(tuple(int(v) for v in c[0]))
		s.palette_mode = "fixed"
		self.palmode_var.set("fixed")
		s._cache.clear()
		self.mark()
		self.refresh_all()

	# ------------------------------------------------------------ drawing

	def refresh_all(self):
		self._title()
		self.refresh_tree()
		self.draw()

	def refresh_tree(self):
		t = self.tree
		open_ = {i for i in self._all_items() if t.item(i, "open")}
		t.delete(*t.get_children())
		placed = {(p.src, p.anim, p.frame) for p in self.sheet.frames}
		for s in self.sheet.sources:
			sid = "s:%d" % s.id
			n = sum(p.src is s for p in self.sheet.frames)
			t.insert("", "end", iid=sid, text="%s%s  (%s; %s)  %d on the sheet" % (
				"⚠ " if s.palette_from == "built-in" else "", s.name, os.path.basename(s.path), s.palette_note, n),
				 open=sid in open_)
			for a, an in enumerate(s.sprite.anims):
				frames = [i for i in range(an.num_frames) if s.frame(a, i)]
				if not frames:
					continue
				aid = "a:%d:%d" % (s.id, a)
				t.insert(sid, "end", iid=aid, text="%s  (%d)" % (sf.ANIM_NAMES[a], len(frames)), open=aid in open_)
				for i in frames:
					f = s.frame(a, i)
					_, _, cw, ch, _ = s.cut(a, i, True)
					size = "%dx%d" % (f.w, f.h) + (", %dx%d cropped" % (cw, ch) if (cw, ch) != (f.w, f.h) else "")
					t.insert(aid, "end", iid="f:%d:%d:%d" % (s.id, a, i),
						 text="frame %d  %s%s" % (i, size, "  ✓" if (s, a, i) in placed else ""))

	def _all_items(self, parent=""):
		for i in self.tree.get_children(parent):
			yield i
			yield from self._all_items(i)

	def _photo(self, p):
		s = self.sheet
		key = (p.src.path, p.anim, p.frame, tuple(s.palette), s.dither, self.zoom)
		if key not in self.photos:
			im = s.frame_image(p)
			self.photos[key] = ImageTk.PhotoImage(im.resize((im.width * self.zoom, im.height * self.zoom), Image.NEAREST))
		return self.photos[key]

	def draw(self):
		c, s, z = self.canvas, self.sheet, self.zoom
		c.delete("all")
		H = max(s.height + 96, 256)
		W = s.width
		c.configure(scrollregion=(0, 0, (W + 32) * z, H * z))
		c.create_rectangle(0, 0, W * z, H * z, fill="#14141a", outline="")
		c.create_rectangle(0, 0, W * z, s.height * z, fill="#101014", outline="#5a5a70")
		gw, gh = s.grid
		if self.show_grid.get():
			if gw * z >= 4:
				for x in range(0, W + 1, gw):
					c.create_line(x * z, 0, x * z, H * z, fill="#24243a")
			if gh * z >= 4:
				for y in range(0, H + 1, gh):
					c.create_line(0, y * z, W * z, y * z, fill="#24243a")
		c.create_line(W * z, 0, W * z, H * z, fill="#d0a040", width=2)
		bad = {id(p) for p, _ in s.problems()}
		for p in s.frames:
			c.create_image(p.x * z, p.y * z, anchor="nw", image=self._photo(p))
			if id(p) in bad:
				c.create_rectangle(p.x * z, p.y * z, (p.x + p.w) * z, (p.y + p.h) * z, outline="#ff4040", width=2)
		if self.sel in s.frames:
			p = self.sel
			c.create_rectangle(p.x * z - 1, p.y * z - 1, (p.x + p.w) * z + 1, (p.y + p.h) * z + 1, outline="#ffd34f", width=2)
		self._draw_palette()
		self._update_info()

	def _draw_palette(self):
		c, s = self.pal_canvas, self.sheet
		c.delete("all")
		rows = s.colours // 8
		c.configure(height=rows * 26)
		for i, col in enumerate(s.palette):
			x, y = (i % 8) * 26, (i // 8) * 26
			if i == 0:
				c.create_rectangle(x + 1, y + 1, x + 24, y + 24, fill="#ffffff", outline="#888")
				c.create_line(x + 1, y + 24, x + 24, y + 1, fill="#c33")
			else:
				c.create_rectangle(x + 1, y + 1, x + 24, y + 24, fill="#%02x%02x%02x" % col, outline="#888")
		used = len(s.histogram())
		self.pal_note.configure(text="%d colours and see-through (0), RGB444. The frames have %d colours%s. %s" % (
			s.colours - 1, used, "" if used < s.colours else ": brought down%s" % (" with dithering" if s.dither else ""),
			"Made from the frames whenever they change." if s.palette_mode == "auto" else
			"Fixed: click a colour to change it."))

	def _update_info(self):
		s = self.sheet
		words = s.height * s.stride
		self.info.configure(text="%d frames from %d sprites\n%d x %d pixels at %d bpp\n%d words a row, %d words (%d bytes)\n"
				    "a frame starts on a word: x a multiple of %d" % (
					    len(s.frames), len(s.sources), s.width, s.height, s.bpp, s.stride, words, words * 2, s.ppw)
				    + ("\nThat's more than 64K words: more than a 16 bit word address reaches" if words > 0x10000 else ""))
		p = self.sel if self.sel in s.frames else None
		self.sel_info.configure(text="%s\nat %d, %d, %d x %d: word %d%s" % (
			p.label, p.x, p.y, p.w, p.h, p.y * s.stride + p.x // s.ppw,
			"\ncropped: %d, %d into the frame" % (p.ox, p.oy) if p.crop and (p.ox or p.oy or (p.w, p.h) != (p.f.w, p.f.h)) else "")
			if p else "")
		t = self.problems
		t.configure(state="normal")
		t.delete("1.0", "end")
		for q, what in s.problems():
			t.insert("end", "%s %s\n" % (q.label, what))
		t.configure(state="disabled")
