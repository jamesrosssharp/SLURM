#!/usr/bin/env python3
#
#	s3m2stream.py: turn Scream Tracker 3 modules (DANCE.S3M for the title,
#	BL_MOD.S3M for the game) into music for BloodLust's sample player
#	(src/music.c, src/music.asm).
#
#	The modules' samples are far too big for memory (100 kB and more), so
#	they stay in flash and the player streams them: each audio block (256
#	samples at 25 MHz / 1024 = 24414 Hz, 95.4 a second) it reads by DMA,
#	for each channel sounding, just the bytes the next block will play.
#	For that to be one read, each sample is followed in flash by PAD bytes:
#	the start of its loop again (as many times as needed), or silence. A
#	sample that would be played faster than MAX_STEP bytes an output sample
#	is shrunk to fit, and its rate with it.
#
#	The effects are worked out here, a tick at a time, as the player's
#	volume and pitch changes: volume slides (D), portamento (E, F, G),
#	vibrato (H), retrigger (Q), sample offset (O), note cut and delay (SCx,
#	SDx), speed and tempo (A, T). Others are reported and ignored. Each song
#	becomes a stream of events and waits, timed in blocks (each event at
#	the block nearest its time), which the player follows:
#
#	  0x00              end of song: start again from the beginning
#	  0x01 - 0x7f       wait that many blocks
#	  0x80 + c, s, lo, hi, v
#	                    note on channel c: sample s from its start, a step
#	                    (hi << 8 | lo, sample bytes per output sample,
#	                    2.14 fixed point), volume v
#	  0x90 + c, v       channel c's volume
#	  0xa0 + c          channel c off (a note cut)
#	  0xb0 + c, lo, hi  channel c's step
#	  0xc0 + c, o, s, lo, hi, v
#	                    a note on from sample byte o * 256
#
#	The mix (music.asm) adds the channels up in 16 bits and can't clip, so
#	each song's volumes are scaled to keep its loudest moment (found by
#	playing it here, as the player does) under 32767, less room for the
#	three loudest sound effects at once.
#
#	The sound effects (sfx.py) go after the songs' samples, as samples of
#	the same kind, for the player to play on channels of their own.
#
#	usage: s3m2stream.py song.bin song.h song.s3m ...
#	song.bin is the songs' event streams then the samples, all to go in
#	flash at MUSIC_FLASH (gen-assets.py puts it after the bundle); song.h
#	has the tables the player needs, and sounds.h (next to it) the songs'
#	and the effects' names, for the game.
#

import math
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sfx

SAMPLE_RATE = 25000000 / 1024
BLOCK = 256
BLOCK_RATE = SAMPLE_RATE / BLOCK
MAX_CHANNELS = 13		# the player's song channels, at the most
MAXVOL = 28			# a song's volumes go up to this, or less if it's loud
SFX_CHANNELS = 3		# for the sound effects, after the songs'
PAD = 400			# bytes after each sample (> a block at the fastest step)
MAX_STEP = (PAD - 8) / BLOCK	# sample bytes per output sample, at the most
FLASH_IMAGE_WORD = 0x80000	# flash DMA word address of the image's start
MUSIC_OFFSET = 65024 + 65536	# bytes into the image: after the program and the bundle

# ST3's periods for an octave; a note's is 8363 * 16 * this >> octave / c2spd
PERIODS = [1712, 1616, 1524, 1440, 1356, 1280, 1208, 1140, 1076, 1016, 960, 907]
# Qxy's volume changes, by x
RETRIG_VOL = [lambda v: v, lambda v: v - 1, lambda v: v - 2, lambda v: v - 4, lambda v: v - 8,
	      lambda v: v - 16, lambda v: v * 2 // 3, lambda v: v // 2, lambda v: v,
	      lambda v: v + 1, lambda v: v + 2, lambda v: v + 4, lambda v: v + 8, lambda v: v + 16,
	      lambda v: v * 3 // 2, lambda v: v * 2]

class Error(Exception):
	pass

def read_s3m(path):
	d = open(path, "rb").read()
	if d[0x2c:0x30] != b"SCRM":
		raise Error("%s: not an S3M module" % path)
	ordnum, insnum, patnum, flags, cwt, ffi = struct.unpack_from("<HHHHHH", d, 0x20)
	gvol, speed, tempo = d[0x30], d[0x31], d[0x32]
	o = 0x60
	orders = list(d[o:o + ordnum])
	o += ordnum
	para_ins = struct.unpack_from("<%dH" % insnum, d, o)
	o += 2 * insnum
	para_pat = struct.unpack_from("<%dH" % patnum, d, o)

	instruments = []
	for p in para_ins:
		b = p * 16
		if d[b] != 1:
			instruments.append(None)
			continue
		memseg = (d[b + 0x0d] << 16) | struct.unpack_from("<H", d, b + 0x0e)[0]
		length, lbeg, lend = struct.unpack_from("<III", d, b + 0x10)
		vol, pack, iflags = d[b + 0x1c], d[b + 0x1e], d[b + 0x1f]
		c2spd = struct.unpack_from("<I", d, b + 0x20)[0]
		if pack or iflags & 6:
			raise Error("%s: packed, stereo or 16 bit samples are not supported" % path)
		data = d[memseg * 16:memseg * 16 + length]
		if ffi == 2:			# unsigned samples
			data = bytes((x ^ 0x80) for x in data)
		loop = bool(iflags & 1) and lend > lbeg
		if loop:
			data = data[:lend]
		instruments.append(dict(data=data, vol=min(vol, 64), c2spd=c2spd, loop=loop,
					lbeg=lbeg if loop else len(data), lend=lend if loop else len(data)))

	patterns = []
	for p in para_pat:
		rows = [[] for _ in range(64)]
		if p:
			b = p * 16
			q = b + 2
			row = 0
			while row < 64:
				w = d[q]
				q += 1
				if w == 0:
					row += 1
					continue
				ev = dict(ch=w & 31)
				if w & 32:
					ev["note"], ev["ins"] = d[q], d[q + 1]
					q += 2
				if w & 64:
					ev["vol"] = d[q]
					q += 1
				if w & 128:
					ev["fx"], ev["param"] = d[q], d[q + 1]
					q += 2
				rows[row].append(ev)
		patterns.append(rows)
	return dict(orders=orders, instruments=instruments, patterns=patterns,
		    gvol=gvol, speed=speed, tempo=tempo)


#
#	Playing a module, a tick at a time
#

class Chan:
	def __init__(self):
		self.ins = 0			# instrument (1 up), 0: none
		self.on = False
		self.period = self.target = 0.0
		self.vol = 0			# 0 - 64
		self.vib_pos = self.vib_speed = self.vib_depth = 0
		self.d_mem = self.ef_mem = self.g_mem = self.q_mem = self.o_mem = 0
		self.q_count = 0
		self.sent_vol = self.sent_freq = None

def note_period(note, c2spd):
	return 8363 * 16 * PERIODS[note & 15] / 2 ** (note >> 4) / c2spd

def play(song, name):
	"""The module as a timeline: (seconds, kind, channel, args), kinds "on"
	(instrument, frequency, volume, offset), "vol" (volume), "freq"
	(frequency), "off". Volumes 0 - 64, frequencies in Hz."""
	ins = song["instruments"]
	speed, tempo = song["speed"], song["tempo"]
	ignored = {}

	used = set()
	for o in song["orders"]:
		if o < 254:
			for row in song["patterns"][o]:
				for ev in row:
					if ev.get("note", 255) < 254:
						used.add(ev["ch"])
	chmap = {c: i for i, c in enumerate(sorted(used))}
	if len(chmap) > MAX_CHANNELS:
		raise Error("%s: %d channels, more than %d" % (name, len(chmap), MAX_CHANNELS))
	chans = [Chan() for _ in chmap]
	timeline = []
	t = 0.0

	def freq(period):
		return 14317056 / max(period, 1)

	def note_on(ch, c, when, offset=0):
		c.on = True
		c.vib_pos = 0
		timeline.append((when, "on", ch, (c.ins, freq(c.period), c.vol, offset)))
		c.sent_vol, c.sent_freq = c.vol, freq(c.period)

	def note_ignored(what):
		ignored[what] = ignored.get(what, 0) + 1

	for o in song["orders"]:
		if o == 255:
			break
		if o == 254:
			continue
		for row in song["patterns"][o]:
			evs = {}
			for ev in row:
				fx, p = ev.get("fx", 0), ev.get("param", 0)
				if fx == 1 and p:			# Axx
					speed = p
				elif fx == 20 and p >= 32:		# Txx
					tempo = p
				if ev["ch"] in chmap:
					evs[chmap[ev["ch"]]] = ev
			tick_len = 2.5 / tempo
			for ch, c in enumerate(chans):
				ev = evs.get(ch, {})
				fx, p = ev.get("fx", 0), ev.get("param", 0)
				delay = (p & 15) if fx == 19 and p >> 4 == 0xd else 0
				cut = (p & 15) if fx == 19 and p >> 4 == 0xc else None
				if fx == 8:				# H: depth and speed kept apart
					if p >> 4:
						c.vib_speed = p >> 4
					if p & 15:
						c.vib_depth = p & 15
				for tick in range(speed):
					when = t + tick * tick_len
					if tick == delay:
						note, i, vol = ev.get("note", 255), ev.get("ins", 0), ev.get("vol")
						if i and ins[i - 1] is None:
							i = 0
						if i:
							c.ins = i
							c.vol = ins[i - 1]["vol"]
						if vol is not None:
							c.vol = min(vol, 64)
						if note == 254:
							if c.on:
								timeline.append((when, "off", ch, ()))
							c.on = False
						elif note < 254 and c.ins:
							period = note_period(note, ins[c.ins - 1]["c2spd"])
							if fx == 7 and c.on:	# G: slide to it, no new note
								c.target = period
							else:
								c.period = c.target = period
								offset = 0
								if fx == 15:
									c.o_mem = p or c.o_mem
									offset = c.o_mem
								c.q_count = 0
								note_on(ch, c, when, offset)
					if fx == 4:				# D
						c.d_mem = p or c.d_mem
						x, y = c.d_mem >> 4, c.d_mem & 15
						if y == 15 and x:		# fine up
							if tick == 0:
								c.vol = min(64, c.vol + x)
						elif x == 15 and y:		# fine down
							if tick == 0:
								c.vol = max(0, c.vol - y)
						elif tick:
							c.vol = max(0, min(64, c.vol + x - y if not (x and y) else c.vol - y))
					elif fx in (5, 6):			# E (down), F (up)
						c.ef_mem = p or c.ef_mem
						q = c.ef_mem
						if q >= 0xf0:
							amount = (q & 15) * 4 if tick == 0 else 0
						elif q >= 0xe0:
							amount = (q & 15) if tick == 0 else 0
						else:
							amount = q * 4 if tick else 0
						c.period += amount if fx == 5 else -amount
						c.target = c.period
					elif fx == 7:				# G
						c.g_mem = p or c.g_mem
						if tick:
							if c.period < c.target:
								c.period = min(c.target, c.period + c.g_mem * 4)
							else:
								c.period = max(c.target, c.period - c.g_mem * 4)
					elif fx == 17:				# Q
						c.q_mem = p or c.q_mem
						c.q_count += 1
						y = c.q_mem & 15
						if y and tick and c.q_count % y == 0 and c.on:
							c.vol = max(0, min(64, RETRIG_VOL[c.q_mem >> 4](c.vol)))
							note_on(ch, c, when)
					elif fx not in (0, 1, 8, 15, 19, 20):
						note_ignored(chr(64 + fx))
					elif fx == 19 and p >> 4 not in (0xc, 0xd):
						note_ignored("S%X" % (p >> 4))
					if cut is not None and tick == cut and c.on:
						timeline.append((when, "off", ch, ()))
						c.on = False

					period = c.period
					if fx == 8:
						if tick:
							period += math.sin(c.vib_pos * 2 * math.pi / 64) * c.vib_depth * 8
							c.vib_pos = (c.vib_pos + c.vib_speed) & 63
					if c.on:
						if c.vol != c.sent_vol:
							timeline.append((when, "vol", ch, (c.vol,)))
							c.sent_vol = c.vol
						f = freq(period)
						if f != c.sent_freq:
							timeline.append((when, "freq", ch, (c.ins, f)))
							c.sent_freq = f
			t += speed * tick_len
	return timeline, len(chans), t, ignored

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
	r = dict(s, data=bytes(out), scale=scale)
	if s["loop"]:
		r["lbeg"] = min(int(round(s["lbeg"] * scale)), n - 1)
		r["lend"] = n
	else:
		r["lbeg"] = r["lend"] = n
	return r

def encode(timeline, end, index, samples, gv, maxvol):
	"""The timeline as the player's stream. index: instrument -> sample
	number; samples: the samples, by number (scaled, perhaps)"""
	def step(i, f):
		s = samples[index[i]]
		v = int(round(f * s["scale"] / SAMPLE_RATE * 16384))
		if v / 16384 > MAX_STEP + 0.01:
			raise Error("a step too big: %f" % (v / 16384))
		return v

	def volume(v):
		return int(round(v * gv * maxvol / 64))

	events = []
	cur = {}
	for (when, kind, ch, a) in timeline:
		if kind == "on":
			i, f, vol, offset = a
			cur[ch] = i
			st, v = step(i, f), volume(vol)
			o = int(offset * samples[index[i]]["scale"])
			if o * 256 >= len(samples[index[i]]["data"]):
				continue
			if o:
				events.append((when, bytes([0xc0 + ch, o, index[i], st & 255, st >> 8, v])))
			else:
				events.append((when, bytes([0x80 + ch, index[i], st & 255, st >> 8, v])))
		elif kind == "vol":
			events.append((when, bytes([0x90 + ch, volume(a[0])])))
		elif kind == "freq":
			st = step(a[0], a[1])
			events.append((when, bytes([0xb0 + ch, st & 255, st >> 8])))
		else:
			events.append((when, bytes([0xa0 + ch])))
	events.sort(key=lambda e: e[0])		# stable: a tick's events stay in order

	data = bytearray()
	now = 0
	for when, ev in events + [(end, b"")]:
		b = int(round(when * BLOCK_RATE))
		while b > now:
			n = min(b - now, 0x7f)
			data.append(n)
			now += n
		data += ev
	data.append(0)
	if len(data) & 1:
		data.append(0)
	return bytes(data)

def loudest(stream, samples, channels):
	"""Play the stream once through as the player does (music.c, music.asm):
	the biggest sum of the channels it comes to"""
	padded_data = [np.frombuffer(padded(s), dtype=np.int8).astype(np.int32) for s in samples]
	ch = [None] * channels		# [sample, pos, frac, step 16.16, vol]
	k = np.arange(BLOCK, dtype=np.int64)
	i = wait = peak = 0
	while True:
		if wait:
			wait -= 1
		end = False
		while not wait:
			e = stream[i]
			i += 1
			c = e & 15
			if e == 0:
				end = True
				break
			elif e < 0x80:
				wait = e
			elif e < 0x90 or e >= 0xc0:
				o = 0
				if e >= 0xc0:
					o = stream[i] * 256
					i += 1
				s, lo, hi, v = stream[i:i + 4]
				i += 4
				st = hi << 8 | lo
				ch[c] = [s, o, 0, (st >> 14) << 16 | ((st << 2) & 0xffff), v]
			elif e < 0xa0:
				if ch[c]:
					ch[c][4] = stream[i]
				i += 1
			elif e < 0xb0:
				ch[c] = None
			else:
				st = stream[i + 1] << 8 | stream[i]
				i += 2
				if ch[c]:
					ch[c][3] = (st >> 14) << 16 | ((st << 2) & 0xffff)
		if end:
			return peak
		mix = np.zeros(BLOCK, dtype=np.int64)
		for c in range(channels):
			if not ch[c]:
				continue
			s, pos, frac, step, v = ch[c]
			at = frac + step * k
			s0 = padded_data[s][pos + (at >> 16)]
			s1 = padded_data[s][pos + (at >> 16) + 1]
			# between s0 and s1 by the fraction, as music.asm: the high
			# half of (s1 - s0) 2v times frac / 2 (the filter after it
			# can't make the mix louder)
			mix += s0 * v + (((s1 - s0) * 2 * v * ((at & 0xffff) >> 1)) >> 16)
			adv = (frac + step * BLOCK)
			pos += adv >> 16
			frac = adv & 0xffff
			smp = samples[s]
			if smp["loop"]:
				while pos >= smp["lend"]:
					pos -= smp["lend"] - smp["lbeg"]
			elif pos >= len(smp["data"]):
				ch[c] = None
				continue
			ch[c][1], ch[c][2] = pos, frac
		peak = max(peak, int(np.abs(mix).max()))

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

def main():
	out_bin, out_h = sys.argv[1:3]
	paths = sys.argv[3:]

	names = [n for n, _, _ in sfx.SAMPLES]
	loud = sorted((v for _, _, _, v, _ in sfx.SOUNDS), reverse=True)[:SFX_CHANNELS]
	limit = 32767 - 127 * sum(loud)		# for the songs: the effects have the rest

	samples = []				# all of them: the songs', then the effects'
	songs = []				# (name, stream, seconds, channels, maxvol, peak)
	for path in paths:
		song = read_s3m(path)
		timeline, channels, seconds, ignored = play(song, path)
		# the samples it plays, and how fast
		fastest = {}
		for (when, kind, ch, a) in timeline:
			if kind in ("on", "freq"):
				fastest[a[0]] = max(fastest.get(a[0], 0), a[1] / SAMPLE_RATE)
		index = {}
		for i in sorted(fastest):
			s = dict(song["instruments"][i - 1], scale=1.0)
			k = fastest[i] / MAX_STEP
			if k > 1:
				s = shrink(s, k * 1.01)	# a little over: the length is rounded
			index[i] = len(samples)
			samples.append(s)
		gv = song["gvol"] / 64.0
		maxvol = MAXVOL
		while True:
			stream = encode(timeline, seconds, index, samples, gv, maxvol)
			peak = loudest(stream, samples, channels)
			if peak <= limit:
				break
			maxvol -= 1
		songs.append((os.path.basename(path), stream, seconds, channels, maxvol, peak))
		if ignored:
			print("%s: not played: %s" % (path, ", ".join("%s (%d)" % kv for kv in sorted(ignored.items()))))

	n_songs = len(samples)
	for name, data, step in sfx.SAMPLES:
		samples.append(dict(data=data, loop=False, lbeg=len(data), lend=len(data), scale=1.0))
	for s in samples:
		if len(s["data"]) + PAD >= 65536:
			raise Error("a sample too long for the player: %d bytes" % len(s["data"]))

	blob = bytearray()
	song_at = []
	for name, stream, _, _, _, _ in songs:
		song_at.append(len(blob))
		blob += stream
	table = []
	for s in samples:
		table.append((len(blob) // 2, len(s["data"]), s["lbeg"], s["lend"]))
		blob += padded(s)
	open(out_bin, "wb").write(blob)

	base = FLASH_IMAGE_WORD + MUSIC_OFFSET // 2
	h = "/* Generated by s3m2stream.py from %s and sfx.py - do not edit */\n\n" % ", ".join(paths)
	h += "#ifndef SONG_H\n#define SONG_H\n\n"
	h += "#include \"sounds.h\"\n\n"
	h += "#define MUSIC_STREAM_BYTES\t%d\t/* the longest song's events */\n" % max(len(s[1]) for s in songs)
	h += "#define MUSIC_CHANNELS\t%d\t/* the most a song has */\n" % max(s[3] for s in songs)
	h += "#define MUSIC_SAMPLES\t%d\n" % len(samples)
	h += "#define MUSIC_PAD\t%d\t/* bytes after each sample in flash */\n\n" % PAD
	h += "/* The songs' events: flash word address, bytes */\n"
	h += "static const struct music_song {\n\tunsigned long flash;\n\tunsigned short bytes;\n"
	h += "} MUSIC_SONG[MUSIC_SONGS] = {\n"
	for (name, stream, _, _, _, _), at in zip(songs, song_at):
		h += "\t{ 0x%xUL, %d },\t/* %s */\n" % (base + at // 2, len(stream), name)
	h += "};\n\n"
	h += "/* The samples: flash word address, length, loop (end == length: none) */\n"
	h += "static const struct music_sample {\n"
	h += "\tunsigned long flash;\n\tunsigned short length, loop_start, loop_end;\n"
	h += "} MUSIC_SAMPLE[MUSIC_SAMPLES] = {\n"
	for (w, n, lb, le) in table:
		h += "\t{ 0x%xUL, %d, %d, %d },\n" % (base + w, n, lb, le)
	h += "};\n\n"

	h += "/* The sound effects: samples MUSIC_SONG_SAMPLES on (sfx.py), played on\n"
	h += " * SFX_CHANNELS channels after the songs' */\n"
	h += "#define MUSIC_SONG_SAMPLES\t%d\n" % n_songs
	h += "#define SFX_CHANNELS\t%d\n\n" % SFX_CHANNELS
	h += "static const struct sfx_sound {\n"
	h += "\tunsigned char sample, vol, priority;\t/* priority: higher takes a channel from lower */\n"
	h += "\tunsigned short step;\t\t\t/* 2.14 */\n"
	h += "} SFX_SOUND[SFX_COUNT] = {\n"
	for name, smp, speed, vol, prio in sfx.SOUNDS:
		k = names.index(smp)
		h += "\t{ %d, %d, %d, %d },\t/* %s */\n" % (n_songs + k, vol, prio,
			int(round(sfx.SAMPLES[k][2] * speed)), name)
	h += "};\n\n#endif\n"
	open(out_h, "w").write(h)

	# the songs' and the effects' names, for the game (music_play(), sfx_play())
	e = "/* Generated by s3m2stream.py - do not edit */\n\n"
	e += "#ifndef SOUNDS_H\n#define SOUNDS_H\n\n"
	e += "/* The songs (music_play()) */\nenum {\n"
	for name, _, _, _, _, _ in songs:
		e += "\tSONG_%s,\n" % "".join(ch if ch.isalnum() else "_" for ch in os.path.splitext(name)[0].upper())
	e += "\tMUSIC_SONGS\n};\n\n"
	e += "/* The sound effects (sfx_play()) */\nenum {\n"
	for name, _, _, _, _ in sfx.SOUNDS:
		e += "\tSFX_%s,\n" % name
	e += "\tSFX_COUNT\n};\n\n#endif\n"
	open(os.path.join(os.path.dirname(out_h) or ".", "sounds.h"), "w").write(e)

	for name, stream, seconds, channels, maxvol, peak in songs:
		print("%s: %d channels, %.1f s, %d bytes of events, volumes to %d (loudest %d of %d)" %
		      (name, channels, seconds, len(stream), maxvol, peak, limit))
	print("%d samples, %d bytes in all" % (len(samples), len(blob)))

if __name__ == "__main__":
	try:
		main()
	except Error as e:
		sys.exit("s3m2stream.py: %s" % e)
