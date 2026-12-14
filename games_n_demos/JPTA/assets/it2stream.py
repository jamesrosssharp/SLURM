#!/usr/bin/env python3
#
#	it2stream.py: turn an Impulse Tracker module (INTRO.IT) into music for
#	JPTA's sample player (src/music.c, src/music.asm), which is BloodLust's
#	(games_n_demos/BloodLust) with sample positions of 32 bits, and two
#	more events, for the effects.
#
#	The samples are far too big for memory, so they stay in flash and the
#	player streams them: each audio block (256 samples at 25 MHz / 1024 =
#	24414 Hz, 95.4 a second) it reads by DMA, for each channel sounding,
#	just the bytes the next block will play. For that to be one read, each
#	sample is followed in flash by PAD bytes: the start of its loop again
#	(as many times as needed), or silence. A sample that would be played
#	faster than MAX_STEP bytes an output sample (tiny looped waveforms,
#	played high) is shrunk to fit, and its rate with it.
#
#	The effects are worked out here, a tick at a time, as the player's
#	volume and pitch changes: volume slides (D, K), portamento (E, F, G),
#	vibrato (H, K, U), retrigger (Q), sample offset (O), note delay and cut
#	(SDx, SCx), speed and tempo (A, T), and position jumps and pattern
#	breaks (B, C). Others are reported and ignored.
#
#	The song is played from an order (a module can hold more than one tune,
#	each looping round with B), until it ends or comes back to a row it
#	has played: there it loops, from the end back to that row (the loop
#	point; the start of the song if it just ends).
#
#	The stream, timed in blocks (each event at the block nearest its time):
#
#	  0x00              end of song: go on from the loop point, at byte
#	                    'loop' of the stream (even)
#	  0x01 - 0x7f       wait that many blocks
#	  0x80 + c, s, lo, hi, v
#	                    note on channel c: sample s from its start, a step
#	                    (hi << 8 | lo, sample bytes per output sample,
#	                    2.14 fixed point), volume v (0 - MAXVOL)
#	  0x90 + c, v       channel c's volume
#	  0xa0 + c          channel c off (a note cut)
#	  0xb0 + c, lo, hi  channel c's step
#	  0xc0 + c, o0, o1, o2, s, lo, hi, v
#	                    a note on from sample byte o2 << 16 | o1 << 8 | o0
#	                    (0xc0 - 0xcf)
#	  0xfe, lo, hi      the last pattern starts: hi << 8 | lo blocks to its
#	                    row fade_row (only in a tune converted with fade_row,
#	                    for the player to fade it out over them)
#	  0xff              nothing (puts the loop point on an even byte)
#
#	The player mixes in mono; panning is ignored.
#
#	Used by gen-assets.py: convert(path, first_order) returns the stream,
#	its loop point and the samples.
#

import math
import struct
import sys

SAMPLE_RATE = 25000000 / 1024
BLOCK = 256
BLOCK_RATE = SAMPLE_RATE / BLOCK
MAX_STEP = 2.0			# sample bytes per output sample, at the most
PAD = int(MAX_STEP * BLOCK) + 8	# bytes after each sample: more than a block reads

class ITError(Exception):
	pass

#
#	Reading the module
#

def decompress8(d, pos, length, it215):
	"""IT 2.14 / 2.15 compressed 8 bit sample data: signed bytes"""
	out = bytearray()
	while len(out) < length:
		blklen = min(0x8000, length - len(out))
		clen = struct.unpack_from("<H", d, pos)[0]
		pos += 2
		block = d[pos:pos + clen]
		pos += clen
		bitpos = 0

		def bits(n):
			nonlocal bitpos
			v = 0
			for i in range(n):
				byte = block[(bitpos + i) >> 3] if (bitpos + i) >> 3 < len(block) else 0
				v |= ((byte >> ((bitpos + i) & 7)) & 1) << i
			bitpos += n
			return v

		width, d1, d2, n = 9, 0, 0, 0
		while n < blklen:
			value = bits(width)
			if width < 7:
				if value == 1 << (width - 1):
					value = bits(3) + 1
					width = value if value < width else value + 1
					continue
			elif width < 9:
				border = (0xff >> (9 - width)) - 4
				if border < value <= border + 8:
					value -= border
					width = value if value < width else value + 1
					continue
			elif width == 9:
				if value & 0x100:
					width = (value + 1) & 0xff
					continue
			else:
				raise ITError("bad compressed sample data")
			if width < 8:
				shift = 8 - width
				v = ((value << shift) & 0xff)
				v = (v - 256 if v > 127 else v) >> shift
			else:
				v = value & 0xff
				v = v - 256 if v > 127 else v
			d1 = (d1 + v) & 0xff
			d2 = (d2 + d1) & 0xff
			out.append(d2 if it215 else d1)
			n += 1
	return bytes(out)

def decompress16(d, pos, length, it215):
	"""IT 2.14 / 2.15 compressed 16 bit sample data: signed 16 bit values"""
	out = []
	while len(out) < length:
		blklen = min(0x4000, length - len(out))
		clen = struct.unpack_from("<H", d, pos)[0]
		pos += 2
		block = d[pos:pos + clen]
		pos += clen
		bitpos = 0

		def bits(n):
			nonlocal bitpos
			v = 0
			for i in range(n):
				byte = block[(bitpos + i) >> 3] if (bitpos + i) >> 3 < len(block) else 0
				v |= ((byte >> ((bitpos + i) & 7)) & 1) << i
			bitpos += n
			return v

		width, d1, d2, n = 17, 0, 0, 0
		while n < blklen:
			value = bits(width)
			if width < 7:
				if value == 1 << (width - 1):
					value = bits(4) + 1
					width = value if value < width else value + 1
					continue
			elif width < 17:
				border = (0xffff >> (17 - width)) - 8
				if border < value <= border + 16:
					value -= border
					width = value if value < width else value + 1
					continue
			elif width == 17:
				if value & 0x10000:
					width = (value + 1) & 0xff
					continue
			else:
				raise ITError("bad compressed sample data")
			if width < 16:
				shift = 16 - width
				v = (value << shift) & 0xffff
				v = (v - 65536 if v > 32767 else v) >> shift
			else:
				v = value & 0xffff
				v = v - 65536 if v > 32767 else v
			d1 = (d1 + v) & 0xffff
			d2 = (d2 + d1) & 0xffff
			r = d2 if it215 else d1
			out.append(r - 65536 if r > 32767 else r)
			n += 1
	return out

def to8(values):
	"""signed 16 bit values as signed bytes (their top 8 bits, rounded)"""
	return bytes((min(127, (v + 128) >> 8)) & 0xff for v in values)

def read_it(path):
	d = open(path, "rb").read()
	if d[:4] != b"IMPM":
		raise ITError("%s: not an IT module" % path)
	ordnum, insnum, smpnum, patnum, cwt, cmwt, flags, special = struct.unpack_from("<8H", d, 0x20)
	gvol, mvol, speed, tempo = d[0x30], d[0x31], d[0x32], d[0x33]
	if flags & 4:
		raise ITError("%s: instrument mode is not supported, only samples" % path)
	chvol = list(d[0x80:0xc0])
	o = 0xc0
	orders = list(d[o:o + ordnum])
	o += ordnum + 4 * insnum
	smp_off = struct.unpack_from("<%dI" % smpnum, d, o)
	o += 4 * smpnum
	pat_off = struct.unpack_from("<%dI" % patnum, d, o)

	samples = []
	for p in smp_off:
		if d[p:p + 4] != b"IMPS":
			raise ITError("bad sample header")
		gv, sflags, vol = d[p + 0x11], d[p + 0x12], d[p + 0x13]
		cvt = d[p + 0x2e]
		length, lbeg, lend, c5, _, _, ptr = struct.unpack_from("<7I", d, p + 0x30)
		if not sflags & 1 or length == 0:
			samples.append(None)
			continue
		if sflags & 4:
			raise ITError("stereo samples are not supported")
		if sflags & 2:			# 16 bit: played as 8
			if sflags & 8:
				data = to8(decompress16(d, ptr, length, cmwt >= 0x215 and cvt & 4))
			else:
				v = struct.unpack_from("<%dh" % length if cvt & 1 else "<%dH" % length, d, ptr)
				data = to8(v if cvt & 1 else [x - 32768 for x in v])
		elif sflags & 8:
			data = decompress8(d, ptr, length, cmwt >= 0x215 and cvt & 4)
		else:
			data = d[ptr:ptr + length]
			if not cvt & 1:		# unsigned
				data = bytes(x ^ 0x80 for x in data)
		loop = bool(sflags & 16) and lend > lbeg
		if loop:
			data = data[:lend]
		samples.append(dict(data=data, vol=min(vol, 64), gv=min(gv, 64), c5=c5, loop=loop,
				    lbeg=lbeg if loop else len(data), lend=lend if loop else len(data)))

	patterns = []
	for p in pat_off:
		if p == 0:
			patterns.append([[] for _ in range(64)])
			continue
		plen, nrows = struct.unpack_from("<HH", d, p)
		q = p + 8
		rows = [[] for _ in range(nrows)]
		masks = [0] * 64
		last = [dict(note=0, ins=0, vol=0, fx=(0, 0)) for _ in range(64)]
		r = 0
		while r < nrows:
			cv = d[q]
			q += 1
			if cv == 0:
				r += 1
				continue
			c = (cv - 1) & 63
			if cv & 128:
				masks[c] = d[q]
				q += 1
			m = masks[c]
			ev = dict(ch=c)
			if m & 1:
				ev["note"] = last[c]["note"] = d[q]
				q += 1
			if m & 2:
				ev["ins"] = last[c]["ins"] = d[q]
				q += 1
			if m & 4:
				ev["vol"] = last[c]["vol"] = d[q]
				q += 1
			if m & 8:
				ev["fx"] = last[c]["fx"] = (d[q], d[q + 1])
				q += 2
			if m & 16:
				ev["note"] = last[c]["note"]
			if m & 32:
				ev["ins"] = last[c]["ins"]
			if m & 64:
				ev["vol"] = last[c]["vol"]
			if m & 128:
				ev["fx"] = last[c]["fx"]
			rows[r].append(ev)
		patterns.append(rows)
	return dict(orders=orders, samples=samples, patterns=patterns, gvol=gvol, chvol=chvol,
		    speed=speed, tempo=tempo, linear=bool(flags & 8), old_fx=bool(flags & 16),
		    compat_g=bool(flags & 32))

#
#	Playing it, a tick at a time
#

def fx_name(fx):
	return chr(64 + fx)

class Chan:
	def __init__(self):
		self.smp = 0			# sample number (1 up), 0: none
		self.on = False
		self.pitch = 0.0		# semitones above C-0, with slides
		self.target = 0.0		# tone portamento's
		self.vol = 0			# 0 - 64
		self.vib_pos = 0
		self.vib_speed = self.vib_depth = 0
		self.d_mem = self.ef_mem = self.g_mem = self.q_mem = self.o_mem = 0
		self.retrig = 0
		self.sent_vol = self.sent_step = None

def play(song, chmap, first_order, separate, ignored):
	"""A tune, from an order, a tick at a time: its events (the timeline),
	its length, the time it loops back to and the time its last pattern
	(the last order it plays) starts, and the time each of its rows starts"""
	samples = song["samples"]
	speed, tempo = song["speed"], song["tempo"]
	n_ch = len(chmap)

	chans = [Chan() for _ in range(n_ch)]
	notes = []			# (time, ch, sample, pitch, vol, offset), for the steps they need
	timeline = []			# (time, kind, ch, args)
	t = 0.0

	def note_on(ch, c, time, offset=0):
		s = samples[c.smp - 1]
		c.on = True
		c.vib_pos = 0
		timeline.append((time, "on", ch, (c.smp, c.pitch, c.vol, offset)))
		c.sent_vol = c.vol
		c.sent_step = c.pitch

	def vol_slide(c, p, tick):
		if p:
			c.d_mem = p
		p = c.d_mem
		x, y = p >> 4, p & 15
		if y == 0 and x:			# up
			if tick:
				c.vol = min(64, c.vol + x)
		elif x == 0 and y:			# down
			if tick:
				c.vol = max(0, c.vol - y)
		elif y == 15 and x:			# fine up
			if not tick:
				c.vol = min(64, c.vol + x)
		elif x == 15 and y:			# fine down
			if not tick:
				c.vol = max(0, c.vol - y)

	def porta(c, p, tick, down):
		if p:
			c.ef_mem = p
			if not song["compat_g"]:
				c.g_mem = p
		p = c.ef_mem
		if p >= 0xf0:				# fine: 1/16 semitone, once
			amount = (p & 15) / 16.0 if not tick else 0
		elif p >= 0xe0:				# extra fine: 1/64 semitone, once
			amount = (p & 15) / 64.0 if not tick else 0
		else:
			amount = p / 16.0 if tick else 0
		c.pitch += -amount if down else amount

	orders = song["orders"]
	row_time = {}			# (order, row) -> when it was played
	loop_time = 0.0
	oi, r = first_order, 0
	jumped = False			# got to this order by B or C
	cur_order, last_pattern, last_rows = None, 0.0, {}
	while True:
		if oi >= len(orders) or orders[oi] == 255:
			break			# the end: round again from the start
		if orders[oi] == 254:		# a separator
			if separate and not jumped:
				break		# the tune's end: round again from its start
			oi += 1		# (or skipped)
			continue
		rows = song["patterns"][orders[oi]]
		if r >= len(rows):
			oi, r, jumped = oi + 1, 0, False
			continue
		if (oi, r) in row_time:
			loop_time = row_time[(oi, r)]	# here before: loop back to it
			break
		row_time[(oi, r)] = t
		if oi != cur_order:
			cur_order, last_pattern, last_rows = oi, t, {}
		last_rows.setdefault(r, t)
		row = rows[r]
		# after it: B to an order, C to a row of the next (or B's) order
		to_order = to_row = None
		for ev in row:
			fx = ev.get("fx", (0, 0))
			if fx[0] == 2:
				to_order = fx[1]
			elif fx[0] == 3:
				to_row = fx[1]
		if to_order is not None or to_row is not None:
			oi, r = (oi + 1 if to_order is None else to_order), (to_row or 0)
			jumped = True
		else:
			r += 1
			jumped = False
		evs = {}
		for ev in row:
			fx = ev.get("fx", (0, 0))
			if fx[0] == 1 and fx[1]:		# Axx
				speed = fx[1]
			elif fx[0] == 20:			# Txx
				if fx[1] >= 0x20:
					tempo = fx[1]
			if ev["ch"] in chmap:
				evs[chmap[ev["ch"]]] = ev
			elif fx[0] not in (0, 1, 2, 3, 20):
				ignored["%s on an empty channel" % fx_name(fx[0])] = 1
		tick_len = 2.5 / tempo
		for ch, c in enumerate(chans):
			ev = evs.get(ch, {})
			fx, p = ev.get("fx", (0, 0))
			delay = (p & 15) if fx == 19 and p >> 4 == 0xd else 0
			cut = (p & 15) if fx == 19 and p >> 4 == 0xc else None
			vib = fx in (8, 11, 21)
			for tick in range(speed):
				when = t + tick * tick_len
				if tick == delay:
					note = ev.get("note")		# None: none
					ins = ev.get("ins", 0)
					vol = ev.get("vol")
					if ins and samples[ins - 1] is None:
						ins = 0
					if ins:
						c.smp = ins
						c.vol = samples[ins - 1]["vol"]
					if vol is not None and vol <= 64:
						c.vol = vol
					elif vol is not None:
						ignored["volume column %d" % vol] = 1
					if note is None:
						pass
					elif note >= 120:	# off, cut or fade
						if c.on:
							timeline.append((when, "off", ch, ()))
						c.on = False
					elif note < 120 and c.smp:
						if fx == 7 and c.on:	# tone portamento: no new note
							c.target = note
						else:
							c.pitch = c.target = note
							offset = 0
							if fx == 15:
								if p:
									c.o_mem = p
								offset = c.o_mem * 256
							c.retrig = 0
							note_on(ch, c, when, offset)
				if fx == 4 or fx == 11:				# D, K
					vol_slide(c, p, tick)
				elif fx == 5:					# E
					porta(c, p, tick, True)
				elif fx == 6:					# F
					porta(c, p, tick, False)
				elif fx == 7:					# G
					if p:
						c.g_mem = p
						if not song["compat_g"]:
							c.ef_mem = p
					if tick:
						step = c.g_mem / 16.0
						if c.pitch < c.target:
							c.pitch = min(c.target, c.pitch + step)
						else:
							c.pitch = max(c.target, c.pitch - step)
				elif fx == 17:					# Q
					if p:
						c.q_mem = p
					c.retrig += 1
					if c.q_mem & 15 and c.retrig % (c.q_mem & 15) == 0 and c.on and tick:
						if c.q_mem >> 4:
							ignored["Q with a volume change"] = 1
						note_on(ch, c, when)
				elif fx == 19 and p >> 4 in (0xc, 0xd):		# SCx, SDx
					pass
				elif fx not in (0, 1, 2, 3, 8, 15, 20, 21):
					ignored["%s%02X" % (fx_name(fx), p)] = ignored.get("%s%02X" % (fx_name(fx), p), 0) + 1
				if fx in (8, 21) and p:				# H, U (fine)
					if p >> 4:
						c.vib_speed = p >> 4
					if p & 15:
						c.vib_depth = (p & 15) / (1 if fx == 8 else 4.0)
				if cut is not None and tick == cut and c.on:
					timeline.append((when, "off", ch, ()))
					c.on = False

				# the pitch and volume at the end of the tick
				pitch = c.pitch
				if vib and (tick or song["old_fx"]):
					depth = c.vib_depth / (32.0 if song["old_fx"] else 16.0)
					pitch += depth * math.sin(c.vib_pos * 2 * math.pi / 256)
					c.vib_pos = (c.vib_pos + c.vib_speed * 4) & 255
				if c.on:
					if c.vol != c.sent_vol:
						timeline.append((when, "vol", ch, (c.vol,)))
						c.sent_vol = c.vol
					if pitch != c.sent_step:
						timeline.append((when, "step", ch, (c.smp, pitch)))
						c.sent_step = pitch
		t += speed * tick_len
	end = t
	return timeline, end, loop_time, last_pattern, last_rows

def tune_starts(path):
	"""The orders a module's tunes start at: the first order, and the first
	after each separator (+++)"""
	orders = read_it(path)["orders"]
	starts = [0]
	for i, o in enumerate(orders[:-1]):
		if o == 254 and orders[i + 1] < 200:
			starts.append(i + 1)
	return starts

def convert(path, first_order=0, fade_row=None):
	"""The tune from an order: its stream, loop point and samples"""
	m = convert_tunes(path, [first_order], False, fade_row)
	r = dict(m)
	r.update(m["tunes"][0])
	return r

def convert_tunes(path, firsts, separate, fade_row=None):
	"""The tunes from each of the orders 'firsts', sharing one set of
	samples. If 'separate', a tune ends at a separator it plays on into
	(not one a jump skips), and loops back to its start. With 'fade_row',
	each marks its last pattern's start (0xfe), for the player to fade it
	out by that row of it (by its end, if the pattern stops before it)."""
	song = read_it(path)
	samples = song["samples"]
	gv = song["gvol"] / 128.0
	ignored = {}

	# The channels with notes, in order: the player's channels
	used_ch = set()
	for o in song["orders"]:
		if o < 200:
			for row in song["patterns"][o]:
				for ev in row:
					if ev.get("note", 255) < 120:
						used_ch.add(ev["ch"])
	chmap = {c: i for i, c in enumerate(sorted(used_ch))}
	n_ch = len(chmap)
	if n_ch > 16:
		raise ITError("%d channels: the player has 16 at most" % n_ch)
	maxvol = 32767 // (n_ch * 128)	# the mix cannot overflow

	plays = [play(song, chmap, first, separate, ignored) for first in firsts]

	# The samples played, and how fast: those played too fast are shrunk
	fastest = {}
	for (when, kind, ch, a) in sum((p[0] for p in plays), []):
		if kind in ("on", "step"):
			s = samples[a[0] - 1]
			f = s["c5"] * 2 ** ((a[1] - 60) / 12.0) / SAMPLE_RATE
			fastest[a[0]] = max(fastest.get(a[0], 0), f)
	out_samples = []
	index = {}
	for smp in sorted(fastest):
		s = dict(samples[smp - 1])
		k = fastest[smp] / MAX_STEP * 1.01	# a little over: the length is rounded
		s["scale"] = 1.0
		if k > 1:
			s = shrink(s, k)
		index[smp] = len(out_samples)
		out_samples.append(s)

	def step_of(smp, pitch):
		s = out_samples[index[smp]]
		f = s["c5"] * s["scale"] * 2 ** ((pitch - 60) / 12.0) / SAMPLE_RATE
		v = int(round(f * 16384))
		if v >= 65536 or f > MAX_STEP + 1e-9:
			raise ITError("a step too big: %f" % f)
		return v

	def volume(ch, v, smp):
		s = samples[smp - 1]
		return int(round(v * s["gv"] / 64.0 * song["chvol"][sorted(chmap)[ch]] / 64.0 * gv * maxvol / 64))

	tunes = []
	for timeline, end, loop_time, last_pattern, last_rows in plays:
		events = []
		if fade_row is not None:
			silent = last_rows.get(fade_row, end)
			n = max(1, int(round(silent * BLOCK_RATE)) - int(round(last_pattern * BLOCK_RATE)))
			events.append((last_pattern, bytes([0xfe, n & 255, n >> 8])))
		cur_smp = [0] * n_ch
		for (when, kind, ch, a) in timeline:
			if kind == "on":
				smp, pitch, vol, offset = a
				cur_smp[ch] = smp
				s = out_samples[index[smp]]
				st = step_of(smp, pitch)
				v = volume(ch, vol, smp)
				offset = int(offset * s["scale"])
				if offset >= len(s["data"]):
					continue
				if offset:
					events.append((when, bytes([0xc0 + ch, offset & 255, (offset >> 8) & 255, offset >> 16,
								    index[smp], st & 255, st >> 8, v])))
				else:
					events.append((when, bytes([0x80 + ch, index[smp], st & 255, st >> 8, v])))
			elif kind == "vol":
				events.append((when, bytes([0x90 + ch, volume(ch, a[0], cur_smp[ch])])))
			elif kind == "step":
				st = step_of(a[0], a[1])
				events.append((when, bytes([0xb0 + ch, st & 255, st >> 8])))
			elif kind == "off":
				events.append((when, bytes([0xa0 + ch])))
		events.sort(key=lambda e: e[0])		# stable: a tick's events stay in order

		data = bytearray()
		now = 0
		loop_block = int(round(loop_time * BLOCK_RATE))
		loop = None
		for (when, ev) in events + [(end, b"")]:
			b = int(round(when * BLOCK_RATE))
			if loop is None and b >= loop_block:
				while loop_block > now:
					n = min(loop_block - now, 0x7f)
					data.append(n)
					now += n
				if len(data) & 1:
					data.append(0xff)
				loop = len(data)
			while b > now:
				n = min(b - now, 0x7f)
				data.append(n)
				now += n
			data += ev
		data.append(0)
		if len(data) & 1:
			data.append(0)
		tunes.append(dict(stream=bytes(data), loop=loop, seconds=end, loop_seconds=loop_time))
	return dict(tunes=tunes, samples=out_samples, channels=n_ch, maxvol=maxvol, ignored=ignored)

def shrink(s, k):
	"""The sample resampled to 1/k of its length (averaging), loop and all"""
	data = s["data"]
	n = max(2, int(math.ceil(len(data) / k)))
	scale = n / len(data)
	out = bytearray()
	for i in range(n):
		a = int(i / scale)
		b = max(a + 1, int((i + 1) / scale))
		vals = [(x - 256 if x > 127 else x) for x in data[a:b]] or [0]
		out.append(int(round(sum(vals) / len(vals))) & 255)
	r = dict(s)
	r["data"] = bytes(out)
	r["scale"] = scale
	if s["loop"]:
		r["lbeg"] = int(round(s["lbeg"] * scale))
		r["lend"] = n
		if r["lend"] <= r["lbeg"]:
			r["lbeg"] = r["lend"] - 1
	else:
		r["lbeg"] = r["lend"] = n
	return r

def padded(s):
	"""a sample and its padding, a whole number of words"""
	d = bytearray(s["data"])
	if s["loop"]:
		loop = d[s["lbeg"]:s["lend"]]
		while len(d) < s["lend"] + PAD:
			d += loop
		d = d[:s["lend"] + PAD]
	else:
		d += bytes(PAD)
	if len(d) & 1:
		d.append(0)
	return bytes(d)

if __name__ == "__main__":
	m = convert(sys.argv[1])
	print("%d channels, %d samples (%d bytes), %d bytes of events, %.1f s, looping from %.1f s (byte %d)" %
	      (m["channels"], len(m["samples"]), sum(len(padded(s)) for s in m["samples"]),
	       len(m["stream"]), m["seconds"], m["loop_seconds"], m["loop"]))
	for s in m["samples"]:
		if s["scale"] != 1:
			print("shrunk to %.3f: %d bytes" % (s["scale"], len(s["data"])))
	if m["ignored"]:
		print("not played: %s" % ", ".join("%s (%s)" % kv for kv in sorted(m["ignored"].items())))
