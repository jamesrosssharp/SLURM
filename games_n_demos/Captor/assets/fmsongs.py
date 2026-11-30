#!/usr/bin/env python3
#
#	fmsongs.py: turn the MIDI files in songs/ into event streams for the
#	software FM synthesiser (src/sound.c, src/fm.asm). Used by gen-assets.py.
#
#	The synthesiser runs one "block" of 256 samples per audio interrupt:
#	25 MHz / 1024 = 24414 samples a second, so 95.4 blocks a second. All
#	timing in a song is in blocks, and the voices are allocated here, so the
#	player only has to follow the stream:
#
#	  0x00              end of song: start again from the beginning
#	  0x01 - 0x7f       wait that many blocks
#	  0x80 + v, n, p, l key on voice v: note n (MIDI note number), patch p,
#	                    level l (velocity, 0 - 127)
#	  0x90 + v          key off voice v
#
#	A voice is two FM operators (a modulator and a carrier, both sines) or,
#	for drums and the like, a noise generator. A patch says which, and gives
#	the frequency ratio, the modulation index and its envelope, and the
#	amplitude envelope. General MIDI program numbers (and, on channel 10, the
#	drum notes) pick the patch.
#

import math
import os
import struct

SAMPLE_RATE = 25000000 / 1024
BLOCK = 256				# samples per block (half the audio buffer)
BLOCK_RATE = SAMPLE_RATE / BLOCK
VOICES = 9				# the songs need at most 9 at once
SONG_SLOTS = 14				# SNG0 - SNG13
MAX_E = 7280				# carrier level: a voice is at most MAX_E / 2
					# loud, so 9 of them cannot overflow

MODE_FM, MODE_NOISE = 1, 2

#
#	Patches
#
#	ratio      modulator frequency / carrier frequency
#	index      modulation index (radians, at most 2 pi) at the key on ...
#	index_sus  ... moving towards this ...
#	index_hl   ... with this half life (seconds)
#	level      peak amplitude, 0 - 1
#	attack     seconds to reach the peak
#	decay_hl   half life of the fall from the peak to the sustain level
#	sustain    sustain level, a fraction of the peak
#	release_hl half life of the fall to silence after the key off
#	sweep      pitch half life (drums: the pitch falls away)
#	sweep_t    how long the pitch falls for (seconds)
#	note       play at this note, whatever the song says (drums, noise)
#
#	For noise the note sets how often a new random value is taken: the
#	higher the note the brighter the noise.
#

def P(mode=MODE_FM, ratio=1.0, detune=0, index=1.0, index_sus=None, index_hl=0.0,
      level=1.0, attack=0.0, decay_hl=0.0, sustain=1.0, release_hl=0.08,
      sweep=0.0, sweep_t=0.0, note=None):
	return dict(mode=mode, ratio=ratio, detune=detune, index=index,
		    index_sus=index if index_sus is None else index_sus, index_hl=index_hl,
		    level=level, attack=attack, decay_hl=decay_hl, sustain=sustain,
		    release_hl=release_hl, sweep=sweep, sweep_t=sweep_t, note=note)

N = MODE_NOISE

PATCHES = {
	# melodic
	"piano":	P(ratio=1, index=2.6, index_sus=0.4, index_hl=0.15, decay_hl=0.5, sustain=0.0, release_hl=0.1),
	"epiano":	P(ratio=1, index=3.4, index_sus=0.6, index_hl=0.08, decay_hl=0.4, sustain=0.0, release_hl=0.1),
	"bell":		P(ratio=3.5, index=3.0, index_sus=0.8, index_hl=0.3, decay_hl=0.4, sustain=0.0, release_hl=0.3),
	"mallet":	P(ratio=4.0, index=1.8, index_sus=0.0, index_hl=0.03, decay_hl=0.12, sustain=0.0, release_hl=0.08),
	"organ":	P(ratio=2.0, index=1.1, attack=0.01, release_hl=0.04, level=0.8),
	"guitar":	P(ratio=1, index=3.2, index_sus=0.5, index_hl=0.08, decay_hl=0.35, sustain=0.15, release_hl=0.06),
	"bass":		P(ratio=1, index=2.4, index_sus=0.8, index_hl=0.07, decay_hl=0.3, sustain=0.5, release_hl=0.04),
	"strings":	P(ratio=1, index=1.1, attack=0.12, sustain=0.9, decay_hl=0.5, release_hl=0.2, level=0.8),
	"brass":	P(ratio=1, index=0.8, index_sus=2.4, index_hl=0.04, attack=0.03, decay_hl=0.4, sustain=0.85, release_hl=0.06),
	"reed":		P(ratio=2.0, index=1.6, index_sus=1.2, index_hl=0.1, attack=0.03, sustain=0.9, decay_hl=0.4, release_hl=0.05),
	"flute":	P(ratio=1, index=0.5, attack=0.05, sustain=0.9, decay_hl=0.5, release_hl=0.08, level=0.85),
	"square":	P(ratio=2.0, index=2.2, attack=0.005, release_hl=0.04, level=0.7),
	"saw":		P(ratio=1, index=2.6, index_sus=2.0, index_hl=0.2, attack=0.005, release_hl=0.05, level=0.7),
	"pad":		P(ratio=1, detune=3, index=1.4, index_sus=0.8, index_hl=0.6, attack=0.3, sustain=1.0, release_hl=0.4, level=0.7),
	"pluck":	P(ratio=1, index=2.8, index_sus=0.0, index_hl=0.03, decay_hl=0.25, sustain=0.0, release_hl=0.08),
	"kalimba":	P(ratio=3.0, index=1.8, index_sus=0.2, index_hl=0.05, decay_hl=0.2, sustain=0.0, release_hl=0.08),
	"agogo":	P(ratio=2.5, index=2.2, index_sus=0.6, index_hl=0.06, decay_hl=0.12, sustain=0.0, release_hl=0.05),
	"steeldrum":	P(ratio=1.5, index=1.6, index_sus=0.4, index_hl=0.1, decay_hl=0.25, sustain=0.0, release_hl=0.08),
	"woodblock":	P(ratio=3.3, index=1.2, index_sus=0.0, index_hl=0.01, decay_hl=0.03, sustain=0.0, release_hl=0.02),
	"tom":		P(ratio=1, index=0.7, index_sus=0.0, index_hl=0.03, decay_hl=0.15, sustain=0.0, release_hl=0.06,
			  sweep=0.15, sweep_t=0.2),
	"synthdrum":	P(ratio=1, index=0.4, index_sus=0.0, index_hl=0.02, decay_hl=0.12, sustain=0.0, release_hl=0.05,
			  sweep=0.06, sweep_t=0.25),
	"scifi":	P(ratio=1.41, index=0.5, index_sus=4.0, index_hl=0.3, attack=0.02, sustain=0.8, decay_hl=0.4, release_hl=0.2,
			  level=0.7),
	# noise
	"revcymbal":	P(N, attack=0.6, decay_hl=0.05, sustain=0.0, release_hl=0.05, note=124, level=0.6),
	"fret":		P(N, decay_hl=0.03, sustain=0.0, release_hl=0.02, note=100, level=0.6),
	"breath":	P(N, attack=0.04, decay_hl=0.15, sustain=0.3, release_hl=0.1, note=110, level=0.5),
	"seashore":	P(N, attack=0.4, decay_hl=0.6, sustain=0.6, release_hl=0.4, note=96, level=0.5),
	"gunshot":	P(N, decay_hl=0.08, sustain=0.0, release_hl=0.05, note=90, level=1.0),
	# drum kit (channel 10)
	"kick":		P(ratio=1, index=0.6, index_sus=0.0, index_hl=0.01, decay_hl=0.12, sustain=0.0, release_hl=0.06,
			  sweep=0.03, sweep_t=0.15, note=52, level=1.0),
	"snare":	P(N, decay_hl=0.05, sustain=0.0, release_hl=0.04, note=118, level=0.8),
	"stick":	P(N, decay_hl=0.012, sustain=0.0, release_hl=0.01, note=112, level=0.7),
	"clap":		P(N, decay_hl=0.04, sustain=0.0, release_hl=0.03, note=108, level=0.7),
	"hihat":	P(N, decay_hl=0.015, sustain=0.0, release_hl=0.01, note=127, level=0.45),
	"openhat":	P(N, decay_hl=0.12, sustain=0.0, release_hl=0.06, note=127, level=0.4),
	"crash":	P(N, decay_hl=0.4, sustain=0.0, release_hl=0.3, note=125, level=0.45),
	"ride":		P(N, decay_hl=0.25, sustain=0.0, release_hl=0.2, note=127, level=0.3),
	"tambourine":	P(N, decay_hl=0.04, sustain=0.0, release_hl=0.03, note=127, level=0.4),
	"lowtom":	P(ratio=1, index=0.5, index_sus=0.0, index_hl=0.03, decay_hl=0.15, sustain=0.0, release_hl=0.08,
			  sweep=0.2, sweep_t=0.2, note=45, level=0.9),
	"midtom":	P(ratio=1, index=0.5, index_sus=0.0, index_hl=0.03, decay_hl=0.14, sustain=0.0, release_hl=0.08,
			  sweep=0.2, sweep_t=0.2, note=50, level=0.9),
	"hitom":	P(ratio=1, index=0.5, index_sus=0.0, index_hl=0.03, decay_hl=0.13, sustain=0.0, release_hl=0.08,
			  sweep=0.2, sweep_t=0.2, note=55, level=0.9),
}
PATCH_NAMES = list(PATCHES)

def gm_patch(prog):
	"""General MIDI program (0 - 127) -> patch name"""
	special = {
		4: "epiano", 5: "epiano",
		8: "bell", 9: "bell", 10: "bell", 14: "bell",
		11: "mallet", 12: "mallet", 13: "mallet", 15: "mallet",
		80: "square", 81: "saw", 82: "flute", 83: "reed", 84: "guitar", 85: "reed", 86: "saw", 87: "saw",
		96: "bell", 97: "pad", 98: "bell", 99: "pad", 100: "bell", 101: "pad", 102: "pad", 103: "scifi",
		104: "pluck", 105: "pluck", 106: "pluck", 107: "pluck", 108: "kalimba", 109: "reed", 110: "strings", 111: "reed",
		112: "bell", 113: "agogo", 114: "steeldrum", 115: "woodblock", 116: "tom", 117: "tom",
		118: "synthdrum", 119: "revcymbal",
		120: "fret", 121: "breath", 122: "seashore", 123: "scifi", 124: "square",
		125: "seashore", 126: "seashore", 127: "gunshot",
	}
	if prog in special:
		return special[prog]
	return ["piano", "bell", "organ", "guitar", "bass", "strings", "strings", "brass",
		"reed", "flute", "square", "pad", "bell", "pluck", "tom", "scifi"][prog // 8]

def gm_drum(note):
	"""General MIDI drum note (channel 10) -> patch name"""
	return {
		35: "kick", 36: "kick", 37: "stick", 38: "snare", 39: "clap", 40: "snare",
		41: "lowtom", 42: "hihat", 43: "lowtom", 44: "hihat", 45: "midtom", 46: "openhat",
		47: "midtom", 48: "hitom", 49: "crash", 50: "hitom", 51: "ride", 52: "crash",
		53: "ride", 54: "tambourine", 55: "crash", 56: "woodblock", 57: "crash", 59: "ride",
	}.get(note, "stick")

#
#	MIDI file reading
#

def read_vlq(d, i):
	v = 0
	while True:
		b = d[i]
		i += 1
		v = (v << 7) | (b & 0x7f)
		if not b & 0x80:
			return v, i

def read_midi(path):
	"""-> (ticks per beat, [(tick, kind, channel, a, b)]) with kind one of
	'on', 'off', 'prog', 'tempo' (a = microseconds per beat)"""
	d = open(path, "rb").read()
	assert d[0:4] == b"MThd", path
	hlen = struct.unpack(">I", d[4:8])[0]
	fmt, ntracks, division = struct.unpack(">HHH", d[8:14])
	assert not division & 0x8000, "SMPTE time is not supported"
	i = 8 + hlen
	events = []
	order = 0
	for _ in range(ntracks):
		assert d[i:i + 4] == b"MTrk", path
		end = i + 8 + struct.unpack(">I", d[i + 4:i + 8])[0]
		i += 8
		tick = 0
		status = 0
		while i < end:
			dt, i = read_vlq(d, i)
			tick += dt
			if d[i] == 0xff:
				kind = d[i + 1]
				n, j = read_vlq(d, i + 2)
				if kind == 0x51:
					events.append((tick, order, "tempo", 0, int.from_bytes(d[j:j + n], "big"), 0))
				i = j + n
			elif d[i] in (0xf0, 0xf7):
				n, j = read_vlq(d, i + 1)
				i = j + n
			else:
				if d[i] & 0x80:
					status = d[i]
					i += 1
				kind, ch = status & 0xf0, status & 0x0f
				if kind in (0xc0, 0xd0):
					a, b = d[i], 0
					i += 1
				else:
					a, b = d[i], d[i + 1]
					i += 2
				if kind == 0x90 and b > 0:
					events.append((tick, order, "on", ch, a, b))
				elif kind == 0x80 or kind == 0x90:
					events.append((tick, order, "off", ch, a, 0))
				elif kind == 0xc0:
					events.append((tick, order, "prog", ch, a, 0))
			order += 1
		i = end
	events.sort(key=lambda e: (e[0], e[1]))
	return division, [(t, k, ch, a, b) for (t, _, k, ch, a, b) in events]

#
#	Conversion
#

def convert(path):
	division, events = read_midi(path)

	# ticks -> blocks, following the tempo changes
	tempo_map = [(0, 0.0, 500000)]		# (tick, seconds, us per beat)
	for (t, k, ch, a, b) in events:
		if k == "tempo":
			t0, s0, us = tempo_map[-1]
			tempo_map.append((t, s0 + (t - t0) * us / 1e6 / division, a))
	def seconds(tick):
		for (t0, s0, us) in reversed(tempo_map):
			if tick >= t0:
				return s0 + (tick - t0) * us / 1e6 / division
	def block(tick):
		return int(round(seconds(tick) * BLOCK_RATE))

	# notes: (on block, off block, channel, note, patch, level)
	programs = [0] * 16
	held = {}
	notes = []
	last_tick = 0
	for (t, k, ch, a, b) in events:
		last_tick = max(last_tick, t)
		if k == "prog":
			programs[ch] = a
		elif k == "on":
			if (ch, a) in held:
				notes.append(held.pop((ch, a)) + (t,))
			held[(ch, a)] = (t, ch, a, b, programs[ch])
		elif k == "off" and (ch, a) in held:
			notes.append(held.pop((ch, a)) + (t,))
	for n in held.values():
		notes.append(n + (last_tick,))

	# loop at the end of the bar (4 beats) that holds the last event
	bar = 4 * division
	loop_tick = max(bar, -(-last_tick // bar) * bar)
	loop_block = block(loop_tick)

	out = []
	for (t_on, ch, note, vel, prog, t_off) in notes:
		if ch == 9:
			patch = gm_drum(note)
		else:
			patch = gm_patch(prog)
		fixed = PATCHES[patch]["note"]
		b_on = block(t_on)
		b_off = max(block(t_off), b_on + 1)	# sound for at least a block
		out.append((b_on, b_off, ch, fixed if fixed is not None else note,
			    PATCH_NAMES.index(patch), vel))
	out.sort(key=lambda n: (n[0], n[2]))

	# voice allocation. A voice keeps sounding after its key off (the
	# release), so prefer the one that has been quiet longest, and the one
	# the channel used last (tracker channels are monophonic). With every
	# voice held, the note held longest is cut short.
	voice_note = [None] * VOICES		# note held on each voice
	voice_free = [-1000] * VOICES		# block of its key off
	voice_ch = [-1] * VOICES
	assigned = []				# voice of each note
	steals = 0
	for (i, (b_on, b_off, ch, note, patch, vel)) in enumerate(out):
		for v in range(VOICES):
			j = voice_note[v]
			if j is not None and out[j][1] <= b_on:
				voice_free[v] = out[j][1]
				voice_note[v] = None
		free = [v for v in range(VOICES) if voice_note[v] is None]
		if free:
			same = [v for v in free if voice_ch[v] == ch]
			v = same[0] if same else min(free, key=lambda v: voice_free[v])
		else:
			steals += 1
			v = min(range(VOICES), key=lambda v: out[voice_note[v]][0])
		voice_note[v] = i
		voice_ch[v] = ch
		assigned.append(v)

	# (block, key offs first, event)
	timeline = []
	for (i, (b_on, b_off, ch, note, patch, vel)) in enumerate(out):
		v = assigned[i]
		timeline.append((b_on, 1, bytes([0x80 + v, note, patch, vel])))
		b_off = min(b_off, loop_block)
		# no key off if a later note has taken the voice by then
		taken = any(assigned[j] == v and out[j][0] <= b_off for j in range(i + 1, len(out)))
		if not taken:
			timeline.append((b_off, 0, bytes([0x90 + v])))
	timeline.sort(key=lambda e: (e[0], e[1]))

	data = bytearray()
	now = 0
	for (b, o, ev) in timeline:
		while b > now:
			n = min(b - now, 0x7f)
			data.append(n)
			now += n
		data += ev
	while loop_block > now:
		n = min(loop_block - now, 0x7f)
		data.append(n)
		now += n
	data.append(0)
	if len(data) & 1:
		data.append(0)
	return bytes(data), steals, loop_block

#
#	Output
#

def fixed16(x):
	return max(0, min(65535, int(round(x * 65536))))

def per_block(half_life):
	"""per block factor (16 bit fraction) for a half life in seconds"""
	if half_life <= 0:
		return 0
	return min(65535, fixed16(0.5 ** (1.0 / (half_life * BLOCK_RATE))))

def mod_level(index):
	"""modulation index (radians) -> the modulator level (see fm.asm)"""
	return min(32767, int(round(index / (2 * math.pi) * 32768)))

def patch_c(name, p):
	sweep_blocks = int(round(p["sweep_t"] * BLOCK_RATE)) if p["sweep"] > 0 else 0
	return "\t{ %d, 0, %d, %d, %d, %d, %d, %d, %d, %d, %d, %d, %d, %d, %d },\t/* %s */\n" % (
		p["mode"], int(round(p["ratio"] * 256)), p["detune"],
		mod_level(p["index"]), mod_level(p["index_sus"]), per_block(p["index_hl"]) if p["index_hl"] > 0 else 0,
		int(round(p["level"] * MAX_E)), max(1, int(round(p["attack"] * BLOCK_RATE))),
		per_block(p["decay_hl"]), fixed16(min(p["sustain"], 0.99999)), per_block(p["release_hl"]),
		per_block(p["sweep"]), sweep_blocks, 0, name)

def build(songs_dir):
	"""-> (bundle data, songs.h text, report lines)"""
	blob = bytearray()
	table = [(0, 0)] * SONG_SLOTS
	report = []
	for n in range(SONG_SLOTS):
		path = os.path.join(songs_dir, "SNG%d.mid" % n)
		if not os.path.exists(path):
			continue
		data, steals, blocks = convert(path)
		table[n] = (len(blob) // 2, len(data))
		blob += data
		report.append("SNG%d.mid: %d bytes, %.1f s%s" % (n, len(data), blocks / BLOCK_RATE,
			", %d notes cut short" % steals if steals else ""))
	buf = max(size for (_, size) in table)

	h = "/* Generated by gen-assets.py (fmsongs.py) - do not edit */\n\n"
	h += "#ifndef SONGS_H\n#define SONGS_H\n\n"
	h += "/* FM_TABLE: where the tables go (sound.c puts them in hidata) */\n"
	h += "#ifndef FM_TABLE\n#define FM_TABLE const\n#endif\n\n"
	h += "#define FM_VOICES\t%d\n#define FM_BLOCK\t%d\n#define N_SONGS\t\t%d\n" % (VOICES, BLOCK, SONG_SLOTS)
	h += "#define SONG_BUF_SIZE\t%d\t/* bytes: the longest song */\n\n" % buf
	h += "enum { FM_OFF, FM_FM, FM_NOISE };\n\n"
	h += "/* Songs: word offset from FLASH_SONGS and length in bytes (0: none) */\n"
	h += "static const struct song { unsigned short offset, bytes; } SONGS[N_SONGS] = {\n"
	for (off, size) in table:
		h += "\t{ %d, %d },\n" % (off, size)
	h += "};\n\n"
	h += "/* Carrier phase increment for each MIDI note */\n"
	h += "static FM_TABLE unsigned short NOTE_INC[128] = {"
	for n in range(128):
		f = 440.0 * 2 ** ((n - 69) / 12.0)
		inc = min(65535, int(round(f * 65536 / SAMPLE_RATE)))
		h += ("\n\t" if n % 8 == 0 else " ") + "%d," % inc
	h += "\n};\n\n"
	h += "/* A sine wave, 256 steps, for fm.asm */\n#define FM_SINE_DATA"
	for i in range(256):
		h += (" \\\n\t" if i % 8 == 0 else " ") + "%d," % int(round(32767 * math.sin(2 * math.pi * i / 256)))
	h += "\n\n"
	h += "struct fm_patch {\n"
	h += "\tunsigned char mode;\t\t/* FM_FM or FM_NOISE */\n"
	h += "\tunsigned char pad;\n"
	h += "\tunsigned short ratio;\t\t/* modulator / carrier frequency, 8.8 */\n"
	h += "\tunsigned short detune;\t\t/* added to the modulator increment */\n"
	h += "\tunsigned short mod_peak;\t/* modulator level at the key on ... */\n"
	h += "\tunsigned short mod_sus;\t\t/* ... going towards this ... */\n"
	h += "\tunsigned short mod_fall;\t/* ... by this factor (0.16) a block */\n"
	h += "\tunsigned short level;\t\t/* peak carrier level at velocity 127 */\n"
	h += "\tunsigned short attack;\t\t/* blocks to reach the peak */\n"
	h += "\tunsigned short decay;\t\t/* factor (0.16) a block towards the sustain level */\n"
	h += "\tunsigned short sustain;\t\t/* fraction (0.16) of the peak */\n"
	h += "\tunsigned short release;\t\t/* factor (0.16) a block after the key off */\n"
	h += "\tunsigned short sweep;\t\t/* pitch factor (0.16) a block ... */\n"
	h += "\tunsigned short sweep_blocks;\t/* ... for this many blocks */\n"
	h += "\tunsigned short unused;\n"
	h += "};\n\n"
	h += "static FM_TABLE struct fm_patch PATCHES[] = {\n"
	for name in PATCH_NAMES:
		h += patch_c(name, PATCHES[name])
	h += "};\n\n#endif\n"
	return bytes(blob), h, report

if __name__ == "__main__":
	blob, h, report = build(os.path.join(os.path.dirname(os.path.abspath(__file__)), "songs"))
	print("\n".join(report))
	print("%d bytes in all" % len(blob))
