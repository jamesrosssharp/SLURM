#!/usr/bin/env python3
#
#	midi2s3m.py: convert a standard MIDI file to a Scream Tracker 3
#	module (.s3m).
#
#	MIDI has no sounds of its own, so the module gets simple ones made
#	here: a looped single cycle wave for each General MIDI program used
#	(pulse, square, saw, triangle or sine, chosen by the program's family)
#	and a one shot sample for each kind of drum on MIDI channel 10 (kick,
#	snare, hi hat, cymbal, tom, other). Replace them in a tracker if you
#	like; the notes stay.
#
#	Timing: each beat (quarter note) is --rows-per-beat rows of --speed
#	ticks. A note that starts between rows gets a note delay (SDx) and one
#	that ends between rows a note cut (SCx), so timing is kept to the
#	tick. MIDI tempo changes become Txx effects. With the defaults (4 rows
#	a beat, speed 6) the S3M tempo is the MIDI tempo in beats a minute.
#
#	Notes are shared out over --channels tracker channels (8 by default,
#	as many as slurmsng has, see it2slurmsng.py), keeping a MIDI channel
#	on the same tracker channels where it can. Notes that find no free
#	channel are dropped and counted. Velocity, channel volume (CC 7) and
#	expression (CC 11) set the volume column; pitch bend, pan and the
#	other controllers are ignored.
#
#	The song ends at the MIDI file's end (rounded up to a beat) with a
#	pattern break, so that it loops in time.
#
#	Usage: python3 midi2s3m.py song.mid [-o song.s3m] [--channels 8]
#	       [--rows-per-beat 4] [--speed 6] [--transpose 0] [--no-drums]
#

import argparse
import math
import random
import struct
import sys

#
#	MIDI
#

class Note:
	def __init__(self, start, end, key, vel, chan, prog, vol):
		self.start, self.end = start, end	# MIDI ticks
		self.key, self.vel = key, vel
		self.chan, self.prog = chan, prog	# MIDI channel 0-15, program 0-127
		self.vol = vol				# CC 7 x CC 11, 0-1

def fail(msg):
	sys.exit("midi2s3m: " + msg)

def read_var(d, i):
	v = 0
	while True:
		b = d[i]
		i += 1
		v = (v << 7) | (b & 0x7f)
		if not b & 0x80:
			return v, i

def read_midi(path):
	"""The notes (sorted by start), tempo changes [(tick, us per beat)], ticks
	per beat, and the tick the song ends (its last note, or the end of the
	longest track if that's later)."""
	d = open(path, "rb").read()
	if d[:4] != b"MThd":
		fail("%s is not a MIDI file" % path)
	hlen, fmt, ntracks, division = struct.unpack(">IHHH", d[4:14])
	if division & 0x8000:
		fail("SMPTE time division isn't supported")
	if fmt == 2:
		fail("MIDI format 2 (separate songs) isn't supported")

	events = []		# (tick, order, kind, data): merged from all tracks
	i = 8 + hlen
	order = 0
	for _ in range(ntracks):
		if d[i:i + 4] != b"MTrk":
			fail("bad track header at byte %d" % i)
		tlen = struct.unpack(">I", d[i + 4:i + 8])[0]
		j, end = i + 8, i + 8 + tlen
		tick, status = 0, 0
		while j < end:
			delta, j = read_var(d, j)
			tick += delta
			b = d[j]
			if b & 0x80:
				status = b
				j += 1
			elif status == 0:
				fail("running status with no status at byte %d" % j)
			if status == 0xff:
				mtype = d[j]
				mlen, j = read_var(d, j + 1)
				if mtype == 0x51 and mlen == 3:
					events.append((tick, order, "tempo", (d[j] << 16) | (d[j + 1] << 8) | d[j + 2]))
				j += mlen
				if mtype == 0x2f:
					events.append((tick, order, "end", None))
					break
				status = 0
			elif status in (0xf0, 0xf7):
				slen, j = read_var(d, j)
				j += slen
				status = 0
			else:
				kind, chan = status & 0xf0, status & 0x0f
				nbytes = 1 if kind in (0xc0, 0xd0) else 2
				data = d[j:j + nbytes]
				j += nbytes
				events.append((tick, order, kind, (chan,) + tuple(data)))
			order += 1
		i = end

	events.sort(key=lambda e: (e[0], e[1]))
	notes, tempos = [], []
	prog = [0] * 16
	cc7 = [100] * 16
	cc11 = [127] * 16
	sounding = {}		# (chan, key) -> [Note]
	for tick, _, kind, data in events:
		if kind == "end":
			continue
		if kind == "tempo":
			tempos.append((tick, data))
		elif kind == 0x90 and data[2] > 0:
			chan, key, vel = data
			n = Note(tick, None, key, vel, chan, prog[chan], cc7[chan] * cc11[chan] / (127 * 127))
			sounding.setdefault((chan, key), []).append(n)
			notes.append(n)
		elif kind in (0x80, 0x90):
			chan, key = data[0], data[1]
			if sounding.get((chan, key)):
				sounding[(chan, key)].pop(0).end = tick
		elif kind == 0xc0:
			prog[data[0]] = data[1]
		elif kind == 0xb0:
			chan, ctl, val = data
			if ctl == 7:
				cc7[chan] = val
			elif ctl == 11:
				cc11[chan] = val
			elif ctl in (120, 123):		# all sound / notes off
				for (c, k), ns in sounding.items():
					if c == chan:
						for n in ns:
							n.end = tick
						ns.clear()
	last = max([n.start for n in notes] + [e[0] for e in events] + [0])
	for n in notes:
		if n.end is None:
			n.end = last
	notes.sort(key=lambda n: (n.start, -n.key))
	return notes, tempos, division, max([last] + [n.end for n in notes])

#
#	Sounds
#

CYCLE = 32			# samples in a wave's single cycle
C4_HZ = 261.6256		# MIDI note 60, S3M C-4 (played at the sample's C2SPD)
DRUM_RATE = 16000		# Hz, drum samples' C2SPD

def wave_for(prog):
	"""(name, kind) for a General MIDI program"""
	family = prog // 8
	return [
		("piano", "pulse25"), ("chromatic", "pulse25"), ("organ", "square"),
		("guitar", "saw"), ("bass", "triangle"), ("strings", "saw"),
		("ensemble", "saw"), ("brass", "pulse25"), ("reed", "pulse12"),
		("pipe", "sine"), ("synth lead", "square"), ("synth pad", "saw"),
		("synth fx", "triangle"), ("ethnic", "pulse25"), ("percussive", "triangle"),
		("sound fx", "square"),
	][family]

def cycle(kind):
	out = []
	for i in range(CYCLE):
		p = i / CYCLE
		if kind == "square":
			v = 1 if p < 0.5 else -1
		elif kind == "pulse25":
			v = 1 if p < 0.25 else -1
		elif kind == "pulse12":
			v = 1 if p < 0.125 else -1
		elif kind == "saw":
			v = 2 * p - 1
		elif kind == "triangle":
			v = 4 * p - 1 if p < 0.5 else 3 - 4 * p
		else:
			v = math.sin(2 * math.pi * p)
		out.append(v * 0.75)
	return out

# General MIDI drum keys -> kind of drum
DRUM_KINDS = {35: "kick", 36: "kick", 37: "snare", 38: "snare", 39: "snare", 40: "snare",
	      42: "hihat", 44: "hihat", 46: "open hat", 49: "cymbal", 51: "cymbal",
	      52: "cymbal", 53: "cymbal", 55: "cymbal", 57: "cymbal", 59: "cymbal",
	      41: "tom", 43: "tom", 45: "tom", 47: "tom", 48: "tom", 50: "tom"}
# and for toms, the note to play them at (S3M note number, 12 a octave): low to high
TOM_NOTES = {41: 43, 43: 45, 45: 47, 47: 48, 48: 50, 50: 52}

def drum(kind):
	rnd = random.Random(kind)		# the same noise every run
	r = DRUM_RATE
	out = []
	if kind == "kick":
		phase = 0
		for i in range(int(r * 0.18)):
			t = i / r
			phase += 2 * math.pi * (50 + 110 * math.exp(-t * 30)) / r
			out.append(math.sin(phase) * math.exp(-t * 14))
	elif kind == "snare":
		phase = 0
		for i in range(int(r * 0.16)):
			t = i / r
			phase += 2 * math.pi * 190 / r
			out.append((0.35 * math.sin(phase) + 0.65 * rnd.uniform(-1, 1)) * math.exp(-t * 22))
	elif kind == "tom":
		phase = 0
		for i in range(int(r * 0.25)):
			t = i / r
			phase += 2 * math.pi * (110 + 40 * math.exp(-t * 20)) / r
			out.append(math.sin(phase) * math.exp(-t * 11))
	else:
		length, decay = {"hihat": (0.05, 80), "open hat": (0.3, 10), "cymbal": (0.6, 6)}.get(kind, (0.08, 40))
		prev = 0
		for i in range(int(r * length)):
			n = rnd.uniform(-1, 1)
			out.append((n - prev) * 0.6 * math.exp(-i / r * decay))	# high passed noise
			prev = n
	return [v * 0.9 for v in out]

class Sample:
	def __init__(self, name, data, c2spd, loop):
		self.name, self.data, self.c2spd, self.loop = name, data, c2spd, loop

	def bytes(self):
		"""unsigned 8 bit"""
		return bytes(max(0, min(255, int(round(v * 127)) + 128)) for v in self.data)

#
#	Patterns
#

ROWS = 64
NOTE_CUT = 254
FX_BREAK, FX_TEMPO, FX_S = 3, 20, 19	# C, T, S

class Cell:
	__slots__ = ("note", "ins", "vol", "fx", "param")
	def __init__(self):
		self.note = self.ins = self.vol = self.fx = None
		self.param = 0

def s3m_note(n):
	"""an S3M note byte for semitone n (12 a octave, 48 = C-4), kept in octaves 0-7"""
	while n < 0:
		n += 12
	while n > 7 * 12 + 11:
		n -= 12
	return ((n // 12) << 4) | (n % 12)

def convert(notes, tempos, division, song_end, args):
	speed = args.speed
	tpr = speed * args.rows_per_beat	# S3M ticks a beat

	def s3m_tick(t):
		return int(round(t * tpr / division))

	# instruments: one per program used, one per kind of drum
	samples, ins_of = [], {}
	def instrument(key, make):
		if key not in ins_of:
			samples.append(make())
			ins_of[key] = len(samples)
		return ins_of[key]

	events = []		# (start tick, end tick, note, instrument, volume, MIDI channel)
	for n in notes:
		if n.chan == 9:
			if args.no_drums:
				continue
			kind = DRUM_KINDS.get(n.key, "other")
			ins = instrument(("drum", kind), lambda: Sample(kind, drum(kind), DRUM_RATE, False))
			note = TOM_NOTES.get(n.key, 48)
		else:
			name, kind = wave_for(n.prog)
			ins = instrument(("prog", kind), lambda: Sample("%s (%s)" % (kind, name), cycle(kind),
									round(C4_HZ * CYCLE), True))
			note = n.key - 12 + args.transpose	# MIDI 60 -> 48, C-4
		vol = max(1, min(64, round(n.vel / 127 * n.vol * 64 * 1.3)))
		start, end = s3m_tick(n.start), s3m_tick(n.end)
		events.append((start, max(end, start + 1), note, ins, vol, n.chan))
	if len(samples) > 99:
		fail("more than 99 instruments")

	nchan = args.channels
	free_at = [0] * nchan		# tick each channel's last note ends
	last_row = [-1] * nchan		# row of its last note
	last_midi = [-1] * nchan
	placed = []			# (channel, event)
	dropped = 0
	for ev in events:
		start, end, _, _, _, mchan = ev
		row = start // speed
		free = [c for c in range(nchan) if free_at[c] <= start and last_row[c] < row]
		if not free:
			dropped += 1
			continue
		# the same MIDI channel's, or the one free longest
		c = min(free, key=lambda c: (last_midi[c] != mchan, free_at[c]))
		free_at[c], last_row[c], last_midi[c] = end, row, mchan
		placed.append((c, ev))

	# the song's length: to its end, in whole beats
	rpb = args.rows_per_beat
	total_rows = max([e[1] // speed + 1 for _, e in placed] + [(s3m_tick(song_end) + speed - 1) // speed, 1])
	total_rows = (total_rows + rpb - 1) // rpb * rpb
	npat = (total_rows + ROWS - 1) // ROWS
	if npat > 100:
		print("midi2s3m: warning: %d patterns, more than Scream Tracker's 100" % npat)
	grid = [[[Cell() for _ in range(nchan)] for _ in range(ROWS)] for _ in range(npat)]
	def cell(row, c):
		return grid[row // ROWS][row % ROWS][c]

	# notes, and note cuts where nothing follows straight away
	by_chan = [[] for _ in range(nchan)]
	for c, ev in placed:
		by_chan[c].append(ev)
	for c in range(nchan):
		evs = by_chan[c]
		for k, (start, end, note, ins, vol, _) in enumerate(evs):
			x = cell(start // speed, c)
			x.note, x.ins, x.vol = s3m_note(note), ins, vol
			if start % speed:
				x.fx, x.param = FX_S, 0xd0 | (start % speed)
			nxt = evs[k + 1][0] if k + 1 < len(evs) else None
			erow, esub = end // speed, end % speed
			if erow == start // speed:
				if x.fx is None:
					# ends in the row it starts: cut after esub ticks
					x.fx, x.param = FX_S, 0xc0 | esub
					continue
				erow, esub = erow + 1, 0	# delayed too: cut at the next row
			if nxt is not None and nxt // speed <= erow:
				continue		# the next note takes over by then
			y = cell(erow, c)
			if esub == 0:
				y.note = NOTE_CUT
			else:
				y.fx, y.param = FX_S, 0xc0 | esub

	# tempo changes, on any channel with its effect free on that row
	tempo0 = None
	for tick, us in tempos:
		bpm = 60e6 / us
		t = bpm * args.rows_per_beat * speed / 24
		if not 32 <= t <= 255:
			print("midi2s3m: warning: tempo %.1f bpm is S3M tempo %.0f, kept to 32-255" % (bpm, t))
		t = max(32, min(255, round(t)))
		row = s3m_tick(tick) // speed
		if row == 0:
			tempo0 = t
			continue
		if row >= npat * ROWS:
			continue
		cs = [c for c in range(nchan) if cell(row, c).fx is None] or [nchan - 1]
		x = cell(row, cs[0])
		x.fx, x.param = FX_TEMPO, t
	# end the last pattern there, so that the song loops in time
	if total_rows % ROWS:
		cs = [c for c in range(nchan) if cell(total_rows - 1, c).fx is None]
		if cs:
			x = cell(total_rows - 1, cs[0])
			x.fx, x.param = FX_BREAK, 0
		else:
			print("midi2s3m: warning: no room for the pattern break at the end")
	if tempo0 is None:
		tempo0 = max(32, min(255, round(120 * args.rows_per_beat * speed / 24)))

	return grid, samples, tempo0, dropped, len(placed)

#
#	S3M file
#

def pack_pattern(rows):
	out = bytearray()
	for row in rows:
		for c, x in enumerate(row):
			what = 0
			if x.note is not None or x.ins is not None:
				what |= 0x20
			if x.vol is not None:
				what |= 0x40
			if x.fx is not None:
				what |= 0x80
			if not what:
				continue
			out.append(what | c)
			if what & 0x20:
				out += bytes((255 if x.note is None else x.note, x.ins or 0))
			if what & 0x40:
				out.append(x.vol)
			if what & 0x80:
				out += bytes((x.fx, x.param))
		out.append(0)
	return struct.pack("<H", len(out) + 2) + out

def write_s3m(path, title, grid, samples, speed, tempo, nchan):
	nord = len(grid) + 1			# the patterns in order, then the end mark
	nord += nord & 1			# an even number
	orders = list(range(len(grid))) + [255] * (nord - len(grid))

	f = bytearray()
	f += title.encode("ascii", "replace")[:27].ljust(28, b"\0")
	f += bytes((0x1a, 16, 0, 0))
	f += struct.pack("<HHHHHH", nord, len(samples), len(grid), 0, 0x1320, 2)
	f += b"SCRM"
	f += bytes((64, speed, tempo, 0x80 | 48, 0, 0)) + bytes(8) + struct.pack("<H", 0)
	# channels: left and right in turn, the rest off
	f += bytes((c // 2 + (8 if c & 1 else 0)) if c < nchan else 255 for c in range(32))
	f += bytes(orders)
	ptr_at = len(f)
	f += bytes(2 * (len(samples) + len(grid)))

	def align():
		while len(f) % 16:
			f.append(0)
		return len(f) // 16

	ins_ptrs, headers_at = [], []
	for s in samples:
		ins_ptrs.append(align())
		headers_at.append(len(f))
		f += bytes(0x50)
	pat_ptrs = []
	for rows in grid:
		pat_ptrs.append(align())
		f += pack_pattern(rows)
	for s, at in zip(samples, headers_at):
		ptr = align()
		data = s.bytes()
		f += data
		h = bytearray()
		h.append(1)					# a sample
		h += s.name.encode("ascii", "replace")[:12].ljust(12, b"\0")
		h += bytes((ptr >> 16,)) + struct.pack("<H", ptr & 0xffff)
		h += struct.pack("<III", len(data), 0, len(data) if s.loop else 0)
		h += bytes((64, 0, 0, 1 if s.loop else 0))
		h += struct.pack("<I", s.c2spd) + bytes(12)
		h += s.name.encode("ascii", "replace")[:27].ljust(28, b"\0")
		h += b"SCRS"
		f[at:at + 0x50] = h
	struct.pack_into("<%dH" % (len(ins_ptrs) + len(pat_ptrs)), f, ptr_at, *(ins_ptrs + pat_ptrs))
	open(path, "wb").write(f)

def main():
	ap = argparse.ArgumentParser(description="convert a MIDI file to a Scream Tracker 3 module")
	ap.add_argument("midi")
	ap.add_argument("-o", "--out", help="output file (default: the MIDI file's name, .s3m)")
	ap.add_argument("--channels", type=int, default=8, help="tracker channels, 1-32 (default 8)")
	ap.add_argument("--rows-per-beat", type=int, default=4, help="default 4")
	ap.add_argument("--speed", type=int, default=6, help="ticks a row, 1-31 (default 6)")
	ap.add_argument("--transpose", type=int, default=0, help="semitones")
	ap.add_argument("--no-drums", action="store_true", help="leave out MIDI channel 10")
	args = ap.parse_args()
	if not 1 <= args.channels <= 32:
		fail("--channels must be 1-32")
	if not 1 <= args.speed <= 31:
		fail("--speed must be 1-31")
	if args.rows_per_beat < 1:
		fail("--rows-per-beat must be at least 1")

	out = args.out or args.midi.rsplit(".", 1)[0] + ".s3m"
	notes, tempos, division, song_end = read_midi(args.midi)
	if not notes:
		fail("no notes in %s" % args.midi)
	grid, samples, tempo, dropped, kept = convert(notes, tempos, division, song_end, args)
	title = args.midi.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
	write_s3m(out, title, grid, samples, args.speed, tempo, args.channels)
	print("%s: %d patterns, %d instruments, %d notes on %d channels, speed %d tempo %d"
	      % (out, len(grid), len(samples), kept, args.channels, args.speed, tempo))
	if dropped:
		print("midi2s3m: warning: %d notes dropped with no channel free (try --channels)" % dropped)

if __name__ == "__main__":
	main()
