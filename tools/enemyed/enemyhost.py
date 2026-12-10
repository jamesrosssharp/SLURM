"""The game's side of an enemy, as include/enemyed.h says, in Python: for
enemyed's preview and maped's simulation.

Each frame the host sets the inputs (flags, player position, frame size,
frame, ticks), calls loop(), stops the enemy at the level's solid boxes
(zeroing the velocity that took it into one) and sets the flags for the
next loop, then animates it: a frame of s->anim shows for its ticks + 1
frames; changing s->anim starts it at its first frame; the script may
choose the frame itself. It's gone when s->state is ENEMYED_GONE (or
ENEMYED_BEATEN).

A world is anything with rects(l, t, r, b): the solid boxes (pixels, right
and bottom exclusive) that overlap that box.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "spriter"))

import sprfile as sf
import scriptc
import slurmvm

F_GROUND, F_WLEFT, F_WRIGHT, F_CEIL, F_HIT, F_END = 1, 2, 4, 8, 16, 32
F_FACING_LEFT = 64		# in a bullet's setup: its shooter faced left
FLAG_NAMES = [(F_GROUND, "ON_GROUND"), (F_WLEFT, "WALL_LEFT"), (F_WRIGHT, "WALL_RIGHT"),
	      (F_CEIL, "CEILING"), (F_HIT, "HIT"), (F_END, "ANIM_END"), (F_FACING_LEFT, "FACING_LEFT")]
LEFT = 10			# ENEMYED_LEFT: anims from here face left
GONE = -1
BEATEN = -2			# ENEMYED_BEATEN: gone, and beaten
SHOOT = 3			# ENEMYED_SHOOT: a state that fires the enemy's bullet
MAX_BULLETS = 64		# the previews stop firing past this many
VADDR = scriptc.STRUCT_VADDR


def s16(v):
	return v - 0x10000 if v & 0x8000 else v


class RectWorld:
	"""A level made of boxes: [(l, t, r, b)] in pixels."""

	def __init__(self, boxes):
		self.boxes = list(boxes)

	def rects(self, l, t, r, b):
		return [x for x in self.boxes if l < x[2] and r > x[0] and t < x[3] and b > x[1]]


def _overlap(world, box):
	"""The solid boxes (1/16 pixels) that a box (1/16 pixels) overlaps."""
	l, t, r, b = box
	out = []
	for rl, rt, rr, rb in world.rects(l >> 4, t >> 4, (r + 15) >> 4, (b + 15) >> 4):
		rl, rt, rr, rb = rl * 16, rt * 16, rr * 16, rb * 16
		if l < rr and r > rl and t < rb and b > rt:
			out.append((rl, rt, rr, rb))
	return out


def push_out(world, box, prev, vel):
	"""Stop a box at the world's solids. It moved from prev to box (1/16
	pixels: l, t, r, b, the same size): across then down, each way only as
	far as the first solid it runs into, and the velocity that took it into
	one is zeroed. Solids it was already in don't stop it (it can walk out
	of a wall it was put in). Returns the (dx, dy) to add to where it is
	now, and the new (vx, vy)."""
	pl, pt, pr, pb = prev
	mx, my = box[0] - pl, box[1] - pt
	vx, vy = vel

	def move(start, d, axis):
		"""How far start can go by d along axis (0: x, 1: y)."""
		if not d:
			return 0
		moved = tuple(v + (d if i % 2 == axis else 0) for i, v in enumerate(start))
		inside = set(_overlap(world, start))
		forward = d > 0
		for rl, rt, rr, rb in _overlap(world, moved):
			if (rl, rt, rr, rb) in inside:
				continue
			if axis == 0:
				d = min(d, rl - start[2]) if forward else max(d, rr - start[0])
			else:
				d = min(d, rt - start[3]) if forward else max(d, rb - start[1])
		return d

	ax = move(prev, mx, 0)
	if ax != mx:
		vx = min(vx, 0) if mx > 0 else max(vx, 0)
	mid = (pl + ax, pt, pr + ax, pb)
	ay = move(mid, my, 1)
	if ay != my:
		vy = min(vy, 0) if my > 0 else max(vy, 0)
	return ax - mx, ay - my, vx, vy


def touching_flags(world, box):
	"""The ENEMYED_ flags for what a box (1/16 pixels) touches, a pixel away."""
	l, t, r, b = box

	def hits(ox, oy):
		L, T, R, B = l + ox, t + oy, r + ox, b + oy
		return any(L < rr * 16 and R > rl * 16 and T < rb * 16 and B > rt * 16
			   for rl, rt, rr, rb in world.rects(L >> 4, T >> 4, (R + 15) >> 4, (B + 15) >> 4))

	flags = 0
	if hits(0, 16):
		flags |= F_GROUND
	if hits(0, -16):
		flags |= F_CEIL
	if hits(-16, 0):
		flags |= F_WLEFT
	if hits(16, 0):
		flags |= F_WRIGHT
	return flags


class Actor:
	"""One enemy: a compiled program, its sprite (or None), its RAM."""

	def __init__(self, program, sprite=None, out=None):
		self.program = program
		self.sprite = sprite
		self.vm = slurmvm.VM(program.image, program.ram_size, out=out)
		self.anim = self.frame_i = self.tick = 0
		self.flags = 0
		self.ticks = 0
		self.ended = None		# why it's finished: "gone", "fell", "fault"
		self.fault = None		# (function, error) when it faulted
		self.setup_insns = self.loop_insns = self.loop_most = 0
		self.shot = False		# it fired its bullet in the last step
		self.beaten = False		# it went with ENEMYED_BEATEN

	# the struct
	def get(self, name):
		_, signed, off, size = scriptc.FIELD[name]
		v = self.vm.word(VADDR + off)
		if size == 4:
			v |= self.vm.word(VADDR + off + 2) << 16
		bits = 8 * size
		return v - (1 << bits) if signed and v >> (bits - 1) else v

	def put(self, name, v):
		_, _, off, size = scriptc.FIELD[name]
		v = int(v)
		self.vm.set_word(VADDR + off, v & 0xffff)
		if size == 4:
			self.vm.set_word(VADDR + off + 2, (v >> 16) & 0xffff)

	# the sprite
	def frame(self, anim=None, i=None):
		anim = self.anim if anim is None else anim
		i = self.frame_i if i is None else i
		if not self.sprite or not 0 <= anim < sf.NUM_ANIMS:
			return None
		a = self.sprite.anims[anim]
		f = a.frames[i % max(1, a.num_frames)]
		return None if f.is_empty() else f

	def frame_size(self, anim=None, i=None):
		f = self.frame(anim, i)
		return (f.w, f.h) if f else (16, 16)

	def box16(self, w=None, h=None):
		"""Where it is, 1/16 pixels: (l, t, r, b), from x (the middle) and y (the feet)."""
		if w is None:
			w, h = self.frame_size()
		x, y = self.get("x"), self.get("y")
		return (x - w * 8, y - h * 16, x + w * 8, y)

	def box(self):
		"""Where it is, pixels."""
		l, t, r, b = self.box16()
		return (l >> 4, t >> 4, r >> 4, b >> 4)

	# running it
	def setup(self, x, y, player=(0, 0), init=None):
		"""Set it up at x, y (1/16 pixels); init: other fields to set
		first, {name: value}."""
		for name, v in (init or {}).items():
			self.put(name, v)
		self.put("x", x)
		self.put("y", y)
		w, h = self.frame_size(0, 0)
		self.put("w", w)
		self.put("h", h)
		self.put("player_x", player[0])
		self.put("player_y", player[1])
		err = self.vm.call(self.program.setup, VADDR)
		self.setup_insns = self.vm.insns
		if err:
			self.fault = ("setup", err)
			self.ended = "fault"
		else:
			self._take_anim()
		return err

	def step(self, world, player, gravity, hit=False, fall_out=None):
		"""A frame. player: (x, y), 1/16 pixels. fall_out: below this
		(pixels) it's fallen out of the level."""
		self.shot = False
		if self.ended:
			return 0
		w, h = self.frame_size()
		a = self.sprite.anims[self.anim] if self.sprite and 0 <= self.anim < sf.NUM_ANIMS else None
		at_end = a is not None and self.frame_i == max(1, a.num_frames) - 1
		self.put("frame", self.frame_i)
		self.put("flags", self.flags | (F_HIT if hit else 0) | (F_END if at_end else 0))
		self.put("ticks", self.ticks)
		self.put("player_x", player[0])
		self.put("player_y", player[1])
		self.put("w", w)
		self.put("h", h)
		prev = self.box16(w, h)

		err = self.vm.call(self.program.loop, VADDR, gravity)
		self.loop_insns = self.vm.insns
		self.loop_most = max(self.loop_most, self.loop_insns)
		if err:
			self.fault = ("loop", err)
			self.ended = "fault"
			return err

		dx, dy, vx, vy = push_out(world, self.box16(w, h), prev, (self.get("vx"), self.get("vy")))
		self.put("x", self.get("x") + dx)
		self.put("y", self.get("y") + dy)
		self.put("vx", vx)
		self.put("vy", vy)
		self.flags = touching_flags(world, self.box16(w, h))
		self._animate()
		self.ticks += 1
		if self.get("state") in (GONE, BEATEN):
			self.ended = "gone"
			self.beaten = self.get("state") == BEATEN
		elif fall_out is not None and self.get("y") >> 4 > fall_out:
			self.ended = "fell"
		else:
			self.shot = self.get("state") == SHOOT
		return 0

	def gun16(self):
		"""Where it fires from, 1/16 pixels: the middle of its frame's gun
		(the spriter's 4 x 1 bar at gun_x, gun_y from the frame's top
		left), or the middle of the frame if it has none (gun at 0, 0)."""
		l, t, r, b = self.box16()
		f = self.frame()
		if f is None or not (f.gun_x or f.gun_y):
			return ((l + r) // 2, (t + b) // 2)
		return (l + (f.gun_x + 2) * 16, t + f.gun_y * 16 + 8)

	def fire(self, program, sprite=None, player=(0, 0), out=None):
		"""Its bullet, as enemyed.h says: a new enemy, set up centred on
		its gun, with its vx, vy and vars[], and flags ENEMYED_FACING_LEFT
		if this one faces left. Returns the Actor (its .fault is set if its
		setup faulted)."""
		b = Actor(program, sprite, out=out)
		bw, bh = b.frame_size(0, 0)
		gx, gy = self.gun16()
		init = {"vx": self.get("vx"), "vy": self.get("vy"),
			"flags": F_FACING_LEFT if self.get("anim") >= LEFT else 0}
		init.update((n, self.get(n)) for n, *_ in scriptc.FIELDS if n.startswith("vars["))
		b.setup(gx, gy + bh * 8, player, init)
		return b

	def _take_anim(self):
		a = self.get("anim")
		if a != self.anim:
			self.anim, self.frame_i, self.tick = a, 0, 0

	def _animate(self):
		f = self.get("frame")
		prev = self.anim
		self._take_anim()
		if self.anim != prev or not self.sprite or not 0 <= self.anim < sf.NUM_ANIMS:
			return
		a = self.sprite.anims[self.anim]
		n = max(1, a.num_frames)
		if f != self.frame_i:		# the script chose one
			self.frame_i, self.tick = f % n, 0
			return
		self.tick += 1
		if self.tick > a.frames[self.frame_i % n].ticks:
			self.tick = 0
			nxt = self.frame_i + 1
			if a.loop_on and self.frame_i == a.loop_end:
				nxt = a.loop_start
			self.frame_i = nxt % n

	# saying what went wrong
	def where(self, addr):
		p = self.program
		if VADDR <= addr < VADDR + scriptc.STRUCT_SIZE:
			return "s->%s" % scriptc.field_at(addr - VADDR)[0]
		if addr >= VADDR + scriptc.STRUCT_SIZE + p.bss_size:
			return "the stack" if addr < VADDR + p.ram_size else "nowhere"
		s = p.symbol_at(addr)
		return "%s+%d" % (s[0], addr - s[1]) if s and addr != s[1] else s[0] if s else "?"

	def fault_message(self):
		if not self.fault:
			return ""
		fn, err = self.fault
		p, vm = self.program, self.vm
		listing = dict((a, t) for a, _, t in slurmvm.disassemble(p.image, p.code_end, p.addr_names()))
		msg = "%s() faulted at 0x%04x (%s: %s): %s" % (fn, vm.pc, self.where(vm.pc), listing.get(vm.pc & 0xfffe, "?"),
							      slurmvm.ERRORS[err])
		if err in (slurmvm.BAD_ADDR, slurmvm.READ_ONLY):
			msg += ", at 0x%04x" % vm.addr
			if vm.addr < len(p.image) or vm.addr >= VADDR:
				msg += " (%s)" % self.where(vm.addr)
		return msg
