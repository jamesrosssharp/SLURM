#!/usr/bin/env python3
#
#	fmsongs.py: turn the G-tracker songs in songs/ (SNGn.SNG, the format of
#	SNG.HPP) into event streams for the software FM synthesiser
#	(src/sound.c, src/fm.asm). Used by gen-assets.py.
#
#	The synthesiser is a two operator FM voice in the manner of the OPL2
#	(Adlib) chip, as the tracker and the original game played them, with
#	the same General MIDI bank, songs/PATCH.H (the Allegro library's OPL2
#	patches): 128 programs, then 47 drums. The patches go into songs.h byte
#	for byte, and sound.c reads them as the chip would its registers:
#	frequency multiple, total level and key scaling, attack, decay, sustain
#	and release, the envelope type, tremolo and vibrato, and the waveform of
#	each operator, then the feedback and whether the operators are in
#	series (FM) or parallel (additive).
#
#	A song is a header, then rows ("ticks") of 11 tracks; the player of
#	the time (FMPLAY.CPP) played tracks 0 - 8 on the chip's 9 voices, so
#	track n is voice n here too. A cell with an instrument (1 - 175: the
#	patch, plus 1) keys its voice off and on again, at the pitch
#	freqTable[note + 12 x octave] (the chip's block and F-number); nothing
#	else keys a voice off, so a note sounds until its envelope ends or the
#	track's next note. A row lasts speed + 1 ticks of the PC's 18.2 Hz
#	timer, and the song loops after row 'length' (one more than it has).
#	The cells' volume and effect bytes are not used.
#
#	The synthesiser runs one "block" of 256 samples per audio interrupt:
#	25 MHz / 1024 = 24414 samples a second, so 95.4 blocks a second. All
#	timing in a song is in blocks (each row starts at the block nearest its
#	time), so the player only has to follow the stream:
#
#	  0x00              end of song: start again from the beginning
#	  0x01 - 0x7f       wait that many blocks
#	  0x80 + v, n, p    key on voice v: note n (an index of FREQ_TABLE),
#	                    patch p
#

import math
import os
import re
import struct

SAMPLE_RATE = 25000000 / 1024
BLOCK = 256				# samples per block (half the audio buffer)
BLOCK_RATE = SAMPLE_RATE / BLOCK
BLOCK_MS = 1000.0 / BLOCK_RATE
VOICES = 9				# the chip's melodic voices: tracks 0 - 8
SONG_SLOTS = 14				# SNG0 - SNG13
CMAX = 6552				# carrier level at full volume: a voice is at
					# most CMAX / 2 loud, so the 9 voices of the
					# songs and 1 for sound effects cannot overflow
OPL_CLOCK = 49716.0			# the OPL2's sample rate: 14.318 MHz / 288
PIT_HZ = 1193182 / 65536.0		# the PC timer's tick
PATCH_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "songs", "PATCH.H")

# FMPLAY.CPP's pitches: (block << 10) + F-number for each note + 12 x
# octave of the tracker (0 below index 19: silent, used to cut a note)
FREQ_TABLE = [
	0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
	0, 0, 0, 0, 0, 0, 0, 516, 547, 580, 614, 651,
	689, 730, 774, 820, 869, 920, 975, 1540, 1571, 1604, 1638, 1675,
	1713, 1754, 1798, 1844, 1893, 1944, 1999, 2564, 2595, 2628, 2662, 2699,
	2737, 2778, 2822, 2868, 2917, 2968, 3023, 3588, 3619, 3652, 3686, 3723,
	3761, 3802, 3846, 3892, 3941, 3992, 4047, 4612, 4643, 4676, 4710, 4747,
	4785, 4826, 4870, 4916, 4965, 5016, 5071, 5636, 5667, 5700, 5734, 5771,
	5809, 5850, 5894, 5940, 5989, 6040, 6095, 6660, 6691, 6724, 6758, 6795,
	6833, 6874, 6918, 6964, 7013, 7064, 7119, 7684, 7715, 7748, 7782, 7819,
]

#
#	The bank
#
def read_bank(path=PATCH_FILE):
	"""-> [(14 bytes, name)]: the 128 programs of the USE_PATCH1 set, then
	the 47 drums of inst_bank"""
	src = open(path).read()
	first = src.index("#ifdef USE_PATCH1")
	alt = src.index("#else", first)
	drums = src.index("#endif", alt)
	end = src.index("};", drums)
	kinds = {"FM_HH": 0, "FM_CY": 1, "FM_TT": 2, "FM_SD": 3, "FM_BD": 4}

	def entries(text):
		out = []
		for m in re.finditer(r"\{([^{}]*)\}\s*,?\s*/\*\s*(.*?)\s*\*/", text):
			vals = [v.strip() for v in m.group(1).split(",") if v.strip()]
			b = [kinds[v] if v in kinds else int(v, 0) for v in vals]
			out.append((bytes((b + [0] * 14)[:14]), m.group(2)))
		return out

	bank = entries(src[first:alt]) + entries(src[drums:end])
	assert len(bank) == 175, "%s: %d patches" % (path, len(bank))
	return bank

BANK = read_bank()

#
#	Songs
#

SNG_MAGIC = 0x4B525447			# "GTRK"
SNG_HEADER = "<IIBBBBI24I"		# 112 bytes
SNG_CELL = "<BBBBI"			# note, octave, instrument, volume, effect
SNG_TRACKS = 11

def read_sng(path):
	"""-> (length, speed, rows of SNG_TRACKS (note, octave, instrument))"""
	d = open(path, "rb").read()
	magic, length, tracks, perc, use_gm, num_inst, speed = struct.unpack_from(SNG_HEADER, d, 0)[:7]
	assert magic == SNG_MAGIC, "%s: not a G-tracker song" % path
	size = struct.calcsize(SNG_HEADER)
	cell = struct.calcsize(SNG_CELL)
	n = min(length, (len(d) - size) // (cell * SNG_TRACKS))
	rows = []
	for r in range(n):
		base = size + r * cell * SNG_TRACKS
		rows.append([struct.unpack_from(SNG_CELL, d, base + t * cell)[:3] for t in range(SNG_TRACKS)])
	return length, speed, rows

def convert(path):
	"""-> (stream, blocks to the loop, cells not played)"""
	length, speed, rows = read_sng(path)
	def block(row):
		return int(round(row * (speed + 1) / PIT_HZ * BLOCK_RATE))

	data = bytearray()
	now = 0
	skipped = 0
	def wait_until(b):
		nonlocal now
		while b > now:
			n = min(b - now, 0x7f)
			data.append(n)
			now += n
	for (r, row) in enumerate(rows):
		for (v, (note, octave, instr)) in enumerate(row[:VOICES]):
			if not instr:
				continue
			n = note + 12 * octave
			if instr > len(BANK) or n >= len(FREQ_TABLE):
				skipped += 1
				continue
			wait_until(block(r))
			data += bytes([0x80 + v, n, instr - 1])
	skipped += sum(1 for row in rows for c in row[VOICES:] if c[2])
	loop = block(length + 1)
	wait_until(loop)
	data.append(0)
	if len(data) & 1:
		data.append(0)
	return bytes(data), loop, skipped

#
#	Output
#
#	Levels are attenuations in "exp units", 256 to each 6 dB (a halving of
#	the amplitude), as on the chip: the total level is in steps of 0.75 dB
#	(32 units), the sustain level 3 dB (128). An envelope keeps its
#	attenuation 8 times finer, 0 - 4095 << 3.
#

KSL_ROM = [0, 32, 40, 45, 48, 51, 53, 55, 56, 58, 59, 60, 61, 62, 63, 64]

def note_tables():
	"""-> phase increment, key code and key scaling of each note"""
	inc, kc, ksl = [], [], []
	for v in FREQ_TABLE:
		blk, fnum = v >> 10, v & 1023
		f = fnum * OPL_CLOCK / 2 ** (20 - blk)
		inc.append(min(65535, int(round(f * 65536 / SAMPLE_RATE))))
		kc.append(blk * 2 + (fnum >> 9))		# key code, for the rate scaling
		k = max(0, KSL_ROM[fnum >> 6] * 4 - (8 - blk) * 32)	# 0.1875 dB, 6 dB an octave
		ksl.append(k * 8)
	return inc, kc, ksl

def rate_tables():
	"""-> attack factors and decay steps per block for each of the 64
	effective rates (4 x the rate of the register + the key scaling)"""
	attack, decay = [], []
	for r in range(64):
		if r < 4:
			attack.append(65535)		# rate 0: no change
			decay.append(0)
			continue
		speed = 2 ** (min(r, 60) // 4 - 1) * (1 + (min(r, 60) % 4) / 4.0)
		t_decay = 39280.0 / speed		# ms for 96 dB
		t_attack = 2826.24 / speed		# ms for 96 dB to 0
		blocks = t_attack / BLOCK_MS
		if r >= 60 or blocks < 1:
			attack.append(0)		# at once
		else:
			# the attenuation falls by a fraction of itself each step,
			# from 4095 to 16 (0.4 dB) in the attack time
			attack.append(int(round((16 / 4095.0) ** (1 / blocks) * 65536)))
		decay.append(min(32767, int(round(4096 * 8 * BLOCK_MS / t_decay))))
	return attack, decay

def feedback_table():
	"""fm.asm adds (h1 + h2) * F / 65536 * G to the modulator's phase, h1
	and h2 being its last two outputs. On the chip the feedback is
	2^(fb - 9) of the sum of the outputs in units of the phase, which is
	16 h for an FM voice; an additive voice's modulator has the carrier's
	scale."""
	out = []
	for conn in (0, 1):
		for fb in range(8):
			if fb == 0:
				out.append((0, 0))
				continue
			f = 2.0 ** (fb - 5)
			if conn:
				f *= 32768.0 / CMAX
			g = 1
			while f / g > 0.25:
				g *= 2
			out.append((int(round(f / g * 65536)), g))
	return out

def waves():
	"""the OPL2's four waveforms, 256 steps: sine, half sine, absolute sine,
	pulse sine (the rising quarters of the absolute sine)"""
	out = []
	for w in range(4):
		for i in range(256):
			s = math.sin(2 * math.pi * i / 256)
			if w == 1:
				s = max(0.0, s)
			elif w == 2:
				s = abs(s)
			elif w == 3:
				s = abs(s) if i % 128 < 64 else 0.0
			out.append(int(round(32767 * s)))
	return out

def c_array(name, ctype, vals, per_line=8, attr="FM_TABLE"):
	s = "static %s %s %s[%d] = {" % (attr, ctype, name, len(vals))
	for i, v in enumerate(vals):
		s += ("\n\t" if i % per_line == 0 else " ") + "%d," % v
	return s + "\n};\n\n"

def build(songs_dir):
	"""-> (bundle data, songs.h text, report lines)"""
	blob = bytearray()
	table = [(0, 0)] * SONG_SLOTS
	report = []
	for n in range(SONG_SLOTS):
		path = os.path.join(songs_dir, "SNG%d.SNG" % n)
		if not os.path.exists(path):
			continue
		data, blocks, skipped = convert(path)
		table[n] = (len(blob) // 2, len(data))
		blob += data
		report.append("SNG%d.SNG: %d bytes, %.1f s%s" % (n, len(data), blocks / BLOCK_RATE,
			", %d cells not played" % skipped if skipped else ""))
	buf = max(size for (_, size) in table)
	inc, kc, ksl = note_tables()
	attack, decay = rate_tables()

	h = "/* Generated by gen-assets.py (fmsongs.py) - do not edit */\n\n"
	h += "#ifndef SONGS_H\n#define SONGS_H\n\n"
	h += "/* FM_TABLE: where the tables go (sound.c puts them in hidata) */\n"
	h += "#ifndef FM_TABLE\n#define FM_TABLE const\n#endif\n\n"
	h += "#define FM_VOICES\t%d\n#define FM_BLOCK\t%d\n#define N_SONGS\t\t%d\n" % (VOICES, BLOCK, SONG_SLOTS)
	h += "#define SONG_BUF_SIZE\t%d\t/* bytes: the longest song */\n" % buf
	h += "#define FM_NOTES\t%d\t/* the notes of FREQ_TABLE */\n" % len(inc)
	h += "#define FM_PATCHES\t%d\t/* GM programs, then the drums */\n" % len(BANK)
	h += "#define FM_CMAX\t\t%d\t/* carrier level at full volume */\n" % CMAX
	h += "/* LFOs: phase steps a block (65536 a cycle), and depths */\n"
	h += "#define FM_TREM_INC\t%d\t/* 3.7 Hz */\n" % round(3.7 / BLOCK_RATE * 65536)
	h += "#define FM_TREM_DEPTH\t%d\t/* 1 dB, in exp units */\n" % round(256 / (20 * math.log10(2)))
	h += "#define FM_VIB_INC\t%d\t/* 6.1 Hz */\n" % round(6.07 / BLOCK_RATE * 65536)
	h += "#define FM_VIB_DEPTH\t%d\t/* 7 cents, of 65536 */\n\n" % round((2 ** (7 / 1200.0) - 1) * 65536)
	h += "/* Songs: word offset from FLASH_SONGS and length in bytes (0: none) */\n"
	h += "static const struct song { unsigned short offset, bytes; } SONGS[N_SONGS] = {\n"
	for (off, size) in table:
		h += "\t{ %d, %d },\n" % (off, size)
	h += "};\n\n"
	h += "/* Phase increment (65536 a cycle) of each note */\n"
	h += c_array("NOTE_INC", "unsigned short", inc)
	h += "/* Key code (2 x block + the top bit of the F-number) of each note */\n"
	h += c_array("NOTE_KC", "unsigned char", kc, 16)
	h += "/* Key scale attenuation of each note at 6 dB an octave, exp units */\n"
	h += c_array("NOTE_KSL", "unsigned short", ksl)
	h += "/* 32767 x 2^(-i / 256): an attenuation's amplitude */\n"
	h += c_array("FM_EXP", "unsigned short", [int(round(32767 * 2 ** (-i / 256.0))) for i in range(256)])
	h += "/* Each effective rate's attack factor (0.16) a block (0: at once) ... */\n"
	h += c_array("FM_ATTACK", "unsigned short", attack)
	h += "/* ... and its decay (and release) step a block, exp units << 3 */\n"
	h += c_array("FM_DECAY", "unsigned short", decay)
	h += "/* Feedback multipliers F, G for FM (0 - 7) then additive (8 - 15) */\n"
	h += "static FM_TABLE unsigned short FM_FB[16][2] = {\n"
	for (f, g) in feedback_table():
		h += "\t{ %d, %d },\n" % (f, g)
	h += "};\n\n"
	h += "/* The OPL2's waveforms, 4 x 256 steps, for fm.asm */\n#define FM_WAVE_DATA"
	for i, v in enumerate(waves()):
		h += (" \\\n\t" if i % 8 == 0 else " ") + "%d," % v
	h += "\n\n"
	h += "/*\n * The patches, as in PATCH.H: for the modulator then the carrier,\n"
	h += " * 0x20 (AM, VIB, EG type, KSR, multiple), 0x40 (KSL, total level),\n"
	h += " * 0x60 (attack, decay), 0x80 (sustain, release), 0xe0 (waveform);\n"
	h += " * then 0xc0 (feedback, connection); for a drum, the frequency (0xa0,\n"
	h += " * 0xb0) and rhythm instrument of the chip's rhythm mode (not used).\n */\n"
	h += "static FM_TABLE unsigned char OPL_PATCHES[FM_PATCHES][14] = {\n"
	for (p, name) in BANK:
		h += "\t{ " + ", ".join("0x%02x" % b for b in p) + " },\t/* %s */\n" % name
	h += "};\n\n#endif\n"
	return bytes(blob), h, report

if __name__ == "__main__":
	blob, h, report = build(os.path.join(os.path.dirname(os.path.abspath(__file__)), "songs"))
	print("\n".join(report))
	print("%d bytes in all" % len(blob))
