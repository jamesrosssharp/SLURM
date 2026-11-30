#!/usr/bin/env python3
#
#	sfx.py: BloodLust's sound effects, made here (there are no recordings):
#	the jet's shot, an explosion and thunder. s3m2stream.py puts them in
#	flash after the song's samples, for the music player to play on
#	channels of their own (music.c, sfx_play()).
#
#	Each is signed 8 bit, at the player's rate (24414 Hz, a step of 1), or
#	for the thunder, which is all rumble, half that (a step of 1/2), to
#	keep it under the player's 64K bytes a sample. Played slower, a sound
#	is deeper and longer: SOUNDS uses that for more effects from the same
#	samples (the enemies' shots, big explosions).
#
#	The random numbers are seeded: the same sounds every build.
#
#	usage: sfx.py out.wav ...    writes each sample as a .wav, to listen to
#

import math
import random
import struct
import sys
import wave

RATE = 25000000 / 1024

def normalise(x, peak=127):
	m = max(abs(v) for v in x) or 1
	return bytes(int(round(v * peak / m)) & 255 for v in x)

def lowpass(x, cutoff, rate):
	"""One pole low pass; cutoff (Hz) a number, or a list, one per sample"""
	out, y = [], 0.0
	for i, v in enumerate(x):
		c = cutoff[i] if isinstance(cutoff, list) else cutoff
		a = 1 - math.exp(-2 * math.pi * c / rate)
		y += a * (v - y)
		out.append(y)
	return out

def shot():
	"""A blaster: a square wave falling fast in pitch, with a burst of noise"""
	r = random.Random(1)
	n = int(0.11 * RATE)
	out, ph = [], 0.0
	for i in range(n):
		t = i / RATE
		f = 250 + 1700 * math.exp(-t * 38)
		ph += f / RATE
		sq = 1.0 if (ph % 1) < 0.5 else -1.0
		noise = r.uniform(-1, 1) * math.exp(-t * 120)
		env = math.exp(-t * 22) * min(1, i / 40)
		out.append((0.75 * sq + 0.6 * noise) * env)
	return normalise(lowpass(out, 6000, RATE))

def explosion():
	"""Noise, its low pass closing as it dies away, a thump under it and
	some crackle"""
	r = random.Random(2)
	n = int(0.95 * RATE)
	noise = [r.uniform(-1, 1) for _ in range(n)]
	cut = [180 + 3500 * math.exp(-i / RATE * 7) for i in range(n)]
	body = lowpass(lowpass(noise, cut, RATE), cut, RATE)
	body = [v * (3680 / c) ** 0.75 for v, c in zip(body, cut)]	# it loses level as it closes
	m = max(abs(v) for v in body)
	out, ph = [], 0.0
	for i in range(n):
		t = i / RATE
		ph += (35 + 70 * math.exp(-t * 9)) / RATE
		thump = math.sin(2 * math.pi * ph) * math.exp(-t * 7)
		crackle = r.uniform(-1, 1) if r.random() < 0.02 * math.exp(-t * 5) else 0
		env = min(1, i / 60) * (math.exp(-t * 3.5) * 0.8 + 0.2 * math.exp(-t * 1.8))
		out.append((body[i] / m * 1.1 + 0.8 * thump + 0.6 * crackle) * env)
	return normalise(out)

def thunder():
	"""A crack, then the rumble rolling in swells as it dies away"""
	rate = RATE / 2
	r = random.Random(3)
	n = int(2.8 * rate)
	white = [r.uniform(-1, 1) for _ in range(n)]
	rumble = lowpass(lowpass(white, 170, rate), 120, rate)
	mr = max(abs(v) for v in rumble)
	crack = lowpass(white, 2500, rate)
	mc = max(abs(v) for v in crack)
	swells = [(0.05, 0.10, 1.0), (0.35, 0.25, 0.8), (0.9, 0.35, 0.65), (1.6, 0.5, 0.45)]
	out = []
	for i in range(n):
		t = i / rate
		swell = sum(a * math.exp(-((t - c) / w) ** 2) for c, w, a in swells)
		decay = math.exp(-t * 0.9)
		c = crack[i] / mc * math.exp(-t * 28) * 0.9
		out.append(c + rumble[i] / mr * (0.35 + swell) * decay * 2.2)
	# squash the peaks a little: the rumble, not just the crack, near full
	return normalise([math.tanh(1.6 * v) for v in out])

# The samples: name, data, the step it is made for (2.14 fixed point)
SAMPLES = [
	("SHOT", shot(), 16384),
	("EXPLOSION", explosion(), 16384),
	("THUNDER", thunder(), 8192),
]

# The effects: name, sample, how fast (of its own rate), volume (0 - 63:
# s3m2stream.py checks that the three loudest together can't overflow the
# mix), priority (higher takes a channel from lower)
SOUNDS = [
	("SHOT", "SHOT", 1.0, 22, 1),
	("ORB", "SHOT", 0.62, 16, 0),		# the enemies' shots: lower, quieter
	("EXPLOSION", "EXPLOSION", 1.0, 34, 2),
	("BIG_EXPLOSION", "EXPLOSION", 0.72, 40, 3),	# dragons, giants, the jet
	("THUNDER", "THUNDER", 1.0, 54, 4),
]

if __name__ == "__main__":
	for (name, data, step), path in zip(SAMPLES, sys.argv[1:]):
		w = wave.open(path, "wb")
		w.setnchannels(1)
		w.setsampwidth(1)
		w.setframerate(int(RATE * step / 16384))
		w.writeframes(bytes((b ^ 0x80) for b in data))	# .wav: unsigned
		w.close()
	for name, data, step in SAMPLES:
		print("%s: %d bytes, %.2f s" % (name, len(data), len(data) / (RATE * step / 16384)))
