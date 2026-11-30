#!/usr/bin/env python3
#
#	s3m2stream.py: turn a Scream Tracker 3 module (DANCE.S3M) into music
#	for BloodLust's sample player (src/music.c, src/music.asm).
#
#	The module's samples are far too big for memory (100 kB and more), so
#	they stay in flash and the player streams them: each audio block (256
#	samples at 25 MHz / 1024 = 24414 Hz, 95.4 a second) it reads by DMA,
#	for each channel sounding, just the bytes the next block will play.
#	For that to be one read, each sample is followed in flash by PAD bytes:
#	the start of its loop again (as many times as needed), or silence.
#
#	The patterns become a stream of events and waits, timed in blocks
#	(each row at the block nearest its time), which the player follows:
#
#	  0x00              end of song: start again from the beginning
#	  0x01 - 0x7f       wait that many blocks
#	  0x80 + c, s, lo, hi, v
#	                    note on channel c: sample s from its start, a step
#	                    (hi << 8 | lo, sample bytes per output sample,
#	                    2.14 fixed point), volume v (0 - MAXVOL)
#	  0x90 + c, v       channel c's volume
#	  0xa0 + c          channel c off (a note cut)
#
#	Only notes, instruments, the volume column and the speed and tempo
#	(effects A and T) are played: other effects are reported and ignored.
#
#	The sound effects (sfx.py) go after the song's samples, as samples of
#	the same kind, for the player to play on channels of their own.
#
#	usage: s3m2stream.py song.s3m song.bin song.h
#	song.bin is the event stream then the samples, all to go in flash at
#	MUSIC_FLASH (gen-assets.py puts it after the bundle); song.h has the
#	tables the player needs, and sfx.h (next to it) the effects' names.
#

import math
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sfx

SAMPLE_RATE = 25000000 / 1024
BLOCK = 256
BLOCK_RATE = SAMPLE_RATE / BLOCK
CHANNELS = 9			# mixed: the module's channels 0 - 8
MAXVOL = 28			# 9 x 127 x 28 < 32768: the mix cannot overflow
SFX_CHANNELS = 3		# for the sound effects, after the song's
SONG_PEAK = 15661		# DANCE.S3M's mix at its loudest: the effects have the rest
PAD = 400			# bytes after each sample (> a block at the fastest step)
FLASH_IMAGE_WORD = 0x80000	# flash DMA word address of the image's start
MUSIC_OFFSET = 65024 + 65536	# bytes into the image: after the program and the bundle

def read_s3m(path):
	d = open(path, "rb").read()
	assert d[0x2c:0x30] == b"SCRM", "%s: not an S3M module" % path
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
		assert pack == 0 and not iflags & 6, "packed, stereo or 16 bit samples are not supported"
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

def convert(song):
	used = {}			# module instrument -> sample index
	samples = []
	events = []			# (seconds, bytes)
	t = 0.0
	speed, tempo = song["speed"], song["tempo"]
	ch_ins = [0] * 32
	ignored = {}
	gv = song["gvol"] / 64.0

	def volume(v):
		return int(round(min(v, 64) * gv * MAXVOL / 64))

	for o in song["orders"]:
		if o == 255:
			break
		if o == 254:
			continue
		for row in song["patterns"][o]:
			for ev in row:
				c = ev["ch"]
				fx = ev.get("fx", 0)
				if fx == 1 and ev["param"]:		# Axx: speed
					speed = ev["param"]
				elif fx == 20 and ev["param"] >= 32:	# Txx: tempo
					tempo = ev["param"]
				elif fx:
					ignored[chr(64 + fx)] = ignored.get(chr(64 + fx), 0) + 1
				if c >= CHANNELS:
					if "note" in ev and ev["note"] < 254:
						ignored["channel %d" % (c + 1)] = 1
					continue
				note = ev.get("note", 255)
				ins = ev.get("ins", 0)
				if ins:
					ch_ins[c] = ins
				vol = ev.get("vol")
				if note == 254:
					events.append((t, bytes([0xa0 + c])))
				elif note < 254 and ch_ins[c]:
					i = song["instruments"][ch_ins[c] - 1]
					if i is None:
						continue
					if ch_ins[c] not in used:
						used[ch_ins[c]] = len(samples)
						samples.append(i)
					n = (note >> 4) * 12 + (note & 15)
					step = i["c2spd"] * 2 ** ((n - 48) / 12.0) / SAMPLE_RATE
					assert step * BLOCK + 4 < PAD, "a step too big for the padding: %f" % step
					s = int(round(step * 16384))
					v = volume(i["vol"] if vol is None else vol)
					events.append((t, bytes([0x80 + c, used[ch_ins[c]], s & 255, s >> 8, v])))
				elif vol is not None or ins:
					if vol is None:
						i = song["instruments"][ins - 1]
						vol = i["vol"] if i else 0
					events.append((t, bytes([0x90 + c, volume(vol)])))
			t += speed * 2.5 / tempo
	end = t

	data = bytearray()
	now = 0
	for (when, ev) in events:
		b = int(round(when * BLOCK_RATE))
		while b > now:
			n = min(b - now, 0x7f)
			data.append(n)
			now += n
		data += ev
	b = int(round(end * BLOCK_RATE))
	while b > now:
		n = min(b - now, 0x7f)
		data.append(n)
		now += n
	data.append(0)
	if len(data) & 1:
		data.append(0)
	return bytes(data), samples, end, ignored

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
	src, out_bin, out_h = sys.argv[1:4]
	song = read_s3m(src)
	stream, samples, seconds, ignored = convert(song)

	n_song = len(samples)
	for name, data, step in sfx.SAMPLES:
		samples.append(dict(data=data, loop=False, lbeg=len(data), lend=len(data)))

	blob = bytearray(stream)
	table = []
	for s in samples:
		table.append((len(blob) // 2, len(s["data"]), s["lbeg"], s["lend"], s["loop"]))
		blob += padded(s)
	assert all(len(s["data"]) + PAD < 65536 for s in samples)
	assert MAXVOL * CHANNELS * 127 <= 32767
	open(out_bin, "wb").write(blob)

	base = FLASH_IMAGE_WORD + MUSIC_OFFSET // 2
	h = "/* Generated by s3m2stream.py from %s - do not edit */\n\n" % src
	h += "#ifndef SONG_H\n#define SONG_H\n\n"
	h += "#define MUSIC_FLASH\t0x%xUL\t/* flash word address of the events */\n" % base
	h += "#define MUSIC_STREAM_BYTES\t%d\n" % len(stream)
	h += "#define MUSIC_CHANNELS\t%d\n" % CHANNELS
	h += "#define MUSIC_SAMPLES\t%d\n" % len(samples)
	h += "#define MUSIC_PAD\t%d\t/* bytes after each sample in flash */\n\n" % PAD
	h += "/* The samples: flash word address, length, loop (end == length: none) */\n"
	h += "static const struct music_sample {\n"
	h += "\tunsigned long flash;\n\tunsigned short length, loop_start, loop_end;\n"
	h += "} MUSIC_SAMPLE[MUSIC_SAMPLES] = {\n"
	for (w, n, lb, le, loop) in table:
		h += "\t{ 0x%xUL, %d, %d, %d },\n" % (base + w, n, lb, le)
	h += "};\n\n"

	h += "/* The sound effects: samples MUSIC_SONG_SAMPLES on (sfx.py), played on\n"
	h += " * SFX_CHANNELS channels after the song's */\n"
	h += "#define MUSIC_SONG_SAMPLES\t%d\n" % n_song
	h += "#define SFX_CHANNELS\t%d\n\n" % SFX_CHANNELS
	h += "#include \"sfx.h\"\n\n"
	h += "static const struct sfx_sound {\n"
	h += "\tunsigned char sample, vol, priority;\t/* priority: higher takes a channel from lower */\n"
	h += "\tunsigned short step;\t\t\t/* 2.14 */\n"
	h += "} SFX_SOUND[SFX_COUNT] = {\n"
	names = [n for n, _, _ in sfx.SAMPLES]
	loudest = sorted((v for _, _, _, v, _ in sfx.SOUNDS), reverse=True)[:SFX_CHANNELS]
	assert SONG_PEAK + 127 * sum(loudest) <= 32767, "the effects are too loud: the mix could overflow"
	for name, smp, speed, vol, prio in sfx.SOUNDS:
		k = names.index(smp)
		h += "\t{ %d, %d, %d, %d },\t/* %s */\n" % (n_song + k, vol, prio,
			int(round(sfx.SAMPLES[k][2] * speed)), name)
	h += "};\n\n#endif\n"
	open(out_h, "w").write(h)

	# the effects' names, for the game (sfx_play())
	e = "/* Generated by s3m2stream.py from sfx.py - do not edit */\n\n"
	e += "#ifndef SFX_H\n#define SFX_H\n\nenum {\n"
	for name, _, _, _, _ in sfx.SOUNDS:
		e += "\tSFX_%s,\n" % name
	e += "\tSFX_COUNT\n};\n\n#endif\n"
	open(os.path.join(os.path.dirname(out_h), "sfx.h"), "w").write(e)

	print("%s: %d samples, %d bytes of events, %d bytes in all, %.1f s" %
	      (src, len(samples), len(stream), len(blob), seconds))
	if ignored:
		print("not played: %s" % ", ".join("%s (%d)" % kv for kv in sorted(ignored.items())))

if __name__ == "__main__":
	main()
