#!/usr/bin/env python3
#
#	squeeze-it.py: an Impulse Tracker module with more channels than the
#	game's player mixes (MUSIC_CHANNELS, src/music.c: 4) squeezed into
#	that many, as another module (to listen to in a tracker, and for
#	gen-assets.py).
#
#	    python3 squeeze-it.py OZZY.IT ozzy_squeeze.it [channels]
#
#	It goes through the song in order, timing the rows (speed, A), and
#	gives each note one of the channels: the one its own channel had
#	(it plays on there), or one whose note has ended (its sample has run
#	out, it was cut, or it has faded to nothing), or else it takes the
#	one with the oldest, quietest note. The effects and volumes that
#	follow a note go with it while its channel keeps it, and are dropped
#	once another note has taken it. The song's own effects (A, B, C, T, V,
#	W, SBx, SEx, S6x) are all kept. Each order gets its own copy of its
#	pattern, since what is sounding when a pattern plays depends on where;
#	copies that come out the same are kept once, and the module's table of
#	patterns grows if they still don't fit.
#
#	Only sample mode modules (no instruments), as it2stream.py plays.
#

import math
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import it2stream

CMD_A, CMD_B, CMD_C, CMD_D, CMD_G, CMD_K, CMD_L, CMD_O, CMD_S, CMD_T, CMD_V, CMD_W = \
	1, 2, 3, 4, 7, 11, 12, 15, 19, 20, 22, 23

def is_global(fx):
	cmd, p = fx
	if cmd in (CMD_A, CMD_B, CMD_C, CMD_T, CMD_V, CMD_W):
		return True
	return cmd == CMD_S and p >> 4 in (0x6, 0xb, 0xe)

def is_porta(ev):
	"""a note that slides the one sounding (G, L, or the volume column's)"""
	return ev.get("fx", (0, 0))[0] in (CMD_G, CMD_L) or 193 <= ev.get("vol", 0) <= 202

class Voice:
	def __init__(self):
		self.src = None		# the module's channel it plays for
		self.start = 0.0	# when its note began, seconds
		self.end = 0.0		# when it ends (math.inf: a loop, until cut)

def squeeze(path, n_out):
	song = it2stream.read_it(path)
	samples, patterns, orders = song["samples"], song["patterns"], song["orders"]
	voices = [Voice() for _ in range(n_out)]
	src_voice, src_ins, src_vol, src_off = {}, {}, {}, {}
	speed, tempo = song["speed"], song["tempo"]
	t = 0.0
	out_patterns = []		# one a played order: rows of {voice: event}
	out_orders = []
	notes = cut = dropped = 0

	def reset():
		for v in voices:
			v.src, v.start, v.end = None, 0.0, 0.0
		src_voice.clear()

	def sample_secs(ins, note, offset):
		s = samples[ins - 1] if 0 < ins <= len(samples) else None
		if s is None:
			return 0.0
		if s["loop"]:
			return math.inf
		left = max(0, len(s["data"]) - offset)
		return left / (s["c5"] * 2 ** ((note - 60) / 12.0))

	def loudness(v):
		return src_vol.get(v.src, 64) if v.src is not None else 0

	cuts = [0]

	def take(c, now):
		"""a voice for a note on the module's channel c"""
		if c in src_voice:
			return src_voice[c]
		free = [i for i, v in enumerate(voices) if v.end <= now or loudness(v) == 0]
		if free:
			i = min(free, key=lambda i: voices[i].end)
		else:
			# the oldest note, the quieter first among those as old
			i = min(range(n_out), key=lambda i: (voices[i].start + loudness(voices[i]) / 64.0 * 0.5))
			cuts[0] += 1
		old = voices[i].src
		if old is not None:
			src_voice.pop(old, None)
		voices[i].src = c
		src_voice[c] = i
		return i

	for o in orders:
		if o == 255:
			out_orders.append(255)
			break
		if o == 254:
			out_orders.append(254)
			reset()
			continue
		out_orders.append(len(out_patterns))
		rows = []
		broke = False
		for row in patterns[o]:
			out = {}
			glob = []
			if broke:
				rows.append(out)
				continue
			for ev in row:
				c = ev["ch"]
				fx = ev.get("fx", (0, 0))
				if fx[0] and is_global(fx):
					glob.append(fx)
					if fx[0] == CMD_A and fx[1]:
						speed = fx[1]
					if fx[0] == CMD_T and fx[1] >= 0x20:
						tempo = fx[1]
					if fx[0] in (CMD_B, CMD_C):
						broke = True
					fx = (0, 0)
				note = ev.get("note")
				e = {}
				if note is not None and note < 120:
					notes += 1
					porta = is_porta(ev) and c in src_voice
					i = take(c, t)
					ins = ev.get("ins") or src_ins.get(c, 0)
					if ev.get("ins"):
						src_ins[c] = ev["ins"]
						s = samples[ins - 1] if 0 < ins <= len(samples) else None
						src_vol[c] = s["vol"] if s else 64
					if fx[0] == CMD_O:
						if fx[1]:
							src_off[c] = fx[1] * 256
					e["note"] = note
					if ins and not porta:
						e["ins"] = ins
					if not porta:
						voices[i].start = t
						off = src_off.get(c, 0) if fx[0] == CMD_O else 0
						voices[i].end = t + sample_secs(ins, note, off)
					if not porta and fx[0] in (CMD_G, CMD_L):
						fx = (0, 0) if fx[0] == CMD_G else (CMD_D, fx[1])
					if "vol" in ev:
						e["vol"] = ev["vol"]
					elif not ev.get("ins") and c in src_vol:
						e["vol"] = src_vol[c]	# as it was in its own channel
				elif note is not None:		# note cut, off or fade
					i = src_voice.get(c)
					if i is None:
						continue
					e["note"] = note
					voices[i].end = min(voices[i].end, t)
				else:
					i = src_voice.get(c)
					if i is None:
						if ev.get("ins") or "vol" in ev or fx[0]:
							dropped += 1
						continue
					if ev.get("ins"):
						e["ins"] = ev["ins"]
						src_ins[c] = ev["ins"]
						s = samples[ev["ins"] - 1] if 0 < ev["ins"] <= len(samples) else None
						src_vol[c] = s["vol"] if s else 64
					if "vol" in ev:
						e["vol"] = ev["vol"]
				if "vol" in e and e["vol"] <= 64:
					src_vol[c] = e["vol"]
				if fx[0]:
					e["fx"] = fx
					if fx[0] in (CMD_D, CMD_K, CMD_L) and c in src_vol:
						src_vol[c] = slid(src_vol[c], fx[1], speed)
				if e:
					out[i] = e
			# the song's effects, each in a channel with none of its own
			for g in glob:
				spare = [i for i in range(n_out) if "fx" not in out.get(i, {})]
				i = spare[0] if spare else n_out - 1
				out.setdefault(i, {})["fx"] = g
			rows.append(out)
			t += speed * 2.5 / tempo
		out_patterns.append(rows)
	cut = cuts[0]
	return out_patterns, out_orders, notes, cut, dropped

def slid(vol, p, speed):
	"""the volume after a row of D (or K, L) with parameter p"""
	hi, lo = p >> 4, p & 15
	if p == 0:
		return vol
	if lo == 0xf and hi:
		return min(64, vol + hi)
	if hi == 0xf and lo:
		return max(0, vol - lo)
	if lo == 0:
		return min(64, vol + hi * (speed - 1))
	if hi == 0:
		return max(0, vol - lo * (speed - 1))
	return vol

def pack(rows):
	"""a pattern, packed as IT keeps it (every field given, no masks kept)"""
	data = bytearray()
	for out in rows:
		for i in sorted(out):
			e = out[i]
			mask = (1 if "note" in e else 0) | (2 if "ins" in e else 0) | \
			       (4 if "vol" in e else 0) | (8 if "fx" in e else 0)
			data += bytes((0x80 | (i + 1), mask))
			if "note" in e:
				data.append(e["note"])
			if "ins" in e:
				data.append(e["ins"])
			if "vol" in e:
				data.append(e["vol"])
			if "fx" in e:
				data += bytes(e["fx"])
		data.append(0)
	return struct.pack("<HHI", len(data), len(rows), 0) + data

def share(out_patterns, out_orders):
	"""the patterns packed, those that came out the same kept once, and
	the orders pointing at them"""
	packed, index, orders = [], {}, []
	for o in out_orders:
		if o >= 254:
			orders.append(o)
			continue
		data = pack(out_patterns[o])
		if data not in index:
			index[data] = len(packed)
			packed.append(data)
		orders.append(index[data])
	return packed, orders

def grow(d, patnum):
	"""the module d with room for patnum patterns' offsets: the table made
	longer, and the offsets of what was after it moved on to match"""
	ordnum, insnum, smpnum, old = struct.unpack_from("<4H", d, 0x20)
	special = struct.unpack_from("<H", d, 0x2e)[0]
	ins = 0xc0 + ordnum
	smp = ins + 4 * insnum
	end = smp + 4 * smpnum + 4 * old
	delta = 4 * (patnum - old)
	d = d[:end] + bytearray(delta) + d[end:]
	struct.pack_into("<H", d, 0x26, patnum)
	def move(at):
		v = struct.unpack_from("<I", d, at)[0]
		if v >= end:
			struct.pack_into("<I", d, at, v + delta)
	for i in range(insnum):
		move(ins + 4 * i)
	for i in range(smpnum):
		move(smp + 4 * i)
		move(struct.unpack_from("<I", d, smp + 4 * i)[0] + 0x48)	# its data
	for p in range(old):
		move(smp + 4 * smpnum + 4 * p)
	if special & 1:
		move(0x38)		# the message
	return d

def write(src_path, dst_path, out_patterns, out_orders, n_out):
	out_patterns, out_orders = share(out_patterns, out_orders)
	d = bytearray(open(src_path, "rb").read())
	ordnum, insnum, smpnum, patnum = struct.unpack_from("<4H", d, 0x20)
	if len(out_orders) > ordnum:
		raise SystemExit("%s: more orders than the module has room for" % src_path)
	if len(out_patterns) > patnum:
		d = grow(d, len(out_patterns))
		patnum = len(out_patterns)
	name = b"squeezed to %d channels" % n_out
	d[0x04:0x1e] = name[:26].ljust(26, b"\0")
	for c in range(64):
		d[0x40 + c] = 32 if c < n_out else 32 | 128	# middle; the rest off
		d[0x80 + c] = 64
	d[0xc0:0xc0 + ordnum] = bytes(out_orders + [255] * (ordnum - len(out_orders)))
	table = 0xc0 + ordnum + 4 * insnum + 4 * smpnum
	for p in range(patnum):
		if p < len(out_patterns):
			while len(d) & 3:
				d.append(0)
			struct.pack_into("<I", d, table + 4 * p, len(d))
			d += out_patterns[p]
		else:
			struct.pack_into("<I", d, table + 4 * p, 0)
	open(dst_path, "wb").write(d)

if __name__ == "__main__":
	if len(sys.argv) not in (3, 4):
		raise SystemExit("usage: squeeze-it.py in.it out.it [channels]")
	n = int(sys.argv[3]) if len(sys.argv) == 4 else 4
	pats, ords, notes, cut, dropped = squeeze(sys.argv[1], n)
	write(sys.argv[1], sys.argv[2], pats, ords, n)
	print("%s: %d channels, %d patterns (%d different): %d notes, %d of them cut another short; "
	      "%d volumes and effects dropped (their note was cut)" % (sys.argv[2], n, len(pats), len(share(pats, ords)[0]), notes, cut, dropped))
