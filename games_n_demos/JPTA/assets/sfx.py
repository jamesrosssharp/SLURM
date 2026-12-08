#!/usr/bin/env python3
# sfx.py: the sound effects, made here rather than recorded: each one a
# signed 8 bit sample at half the music's rate (12207 Hz), which the music
# player (src/music.c, sfx_play()) plays over the music on a channel of its
# own, stepping half a byte a sample.
#
# gen-assets.py puts them in the bundle and names them in song.h (SFX_*),
# in the order of SOUNDS: a sound cuts in on one that is playing unless
# that one comes later in the list, so the more important ones are last.
#
#	python3 sfx.py [dir]	writes each one as a .wav there, to listen to
#
# The noise is seeded, so the same sounds come out each time.

import math
import random
import struct
import sys
import wave

RATE = 25000000 / 1024 / 2		# Hz: the music's, at a step of 1/2


def secs(n):
	return int(n * RATE)


def env(t, attack, decay):
	"""Up over attack seconds, then down by e every decay seconds."""
	if t < attack:
		return t / attack
	return math.exp(-(t - attack) / decay)


def lowpass(x, cutoff):
	"""One pole; cutoff in Hz, or a function of the sample's index."""
	y, out = 0.0, []
	for i, v in enumerate(x):
		c = cutoff(i) if callable(cutoff) else cutoff
		a = 1 - math.exp(-2 * math.pi * c / RATE)
		y += a * (v - y)
		out.append(y)
	return out


def highpass(x, cutoff):
	lo = lowpass(x, cutoff)
	return [v - l for v, l in zip(x, lo)]


def mix(*parts):
	n = max(len(p) for p in parts)
	return [sum(p[i] for p in parts if i < len(p)) for i in range(n)]


def delayed(x, seconds):
	return [0.0] * secs(seconds) + list(x)


def coin():
	"""Clink: a small bright strike, then a higher one, each a few
	inharmonic partials (a struck bit of metal) dying away fast."""
	def strike(f, length, decay):
		partials = ((1.0, 1.0), (2.76, 0.5), (5.40, 0.25), (8.93, 0.12))
		return [env(i / RATE, 0.001, decay) *
			sum(a * math.sin(2 * math.pi * f * m * i / RATE) for m, a in partials if f * m < RATE / 2)
			for i in range(secs(length))]
	return mix(strike(1320, 0.12, 0.03), delayed(strike(1980, 0.25, 0.06), 0.07))


def heart():
	"""A heart beat: lub-dub, two soft thumps whose pitch falls."""
	def thump(f0, f1, length, decay):
		out, ph = [], 0.0
		for i in range(secs(length)):
			t = i / RATE
			f = f1 + (f0 - f1) * math.exp(-t / 0.04)
			ph += 2 * math.pi * f / RATE
			# a little of the second and third harmonics: small speakers
			# don't play 50 Hz
			out.append(env(t, 0.008, decay) * (math.sin(ph) + 0.5 * math.sin(2 * ph) + 0.25 * math.sin(3 * ph)))
		return out
	return mix(thump(110, 55, 0.25, 0.06), delayed([0.8 * v for v in thump(130, 65, 0.25, 0.05)], 0.18))


def fart(rnd):
	"""A wobbling low buzz: a pulse wave whose pitch wanders and sags,
	sputtering on and off, muffled."""
	n = secs(0.55)
	out, ph, f = [], 0.0, 95.0
	for i in range(n):
		t = i / RATE
		f += rnd.uniform(-3, 3) - (f - 80 + 40 * t) * 0.002
		ph += f / RATE
		ph -= math.floor(ph)
		pulse = 1.0 if ph < 0.3 else -0.45
		sputter = 0.7 + 0.3 * math.sin(2 * math.pi * 23 * t + 2 * math.sin(2 * math.pi * 7 * t))
		out.append(pulse * sputter * env(t, 0.02, 0.25) + rnd.uniform(-0.15, 0.15))
	return lowpass(lowpass(out, 700), 900)


def explosion(rnd):
	"""Boom: noise that starts bright and dulls as it dies away, over a low
	thump."""
	n = secs(0.9)
	noise = [rnd.uniform(-1, 1) * env(i / RATE, 0.003, 0.22) for i in range(n)]
	rumble = lowpass(lowpass(noise, lambda i: 150 + 2500 * math.exp(-i / RATE / 0.08)), 1800)
	thump = []
	ph = 0.0
	for i in range(secs(0.3)):
		t = i / RATE
		ph += 2 * math.pi * (40 + 80 * math.exp(-t / 0.05)) / RATE
		thump.append(env(t, 0.003, 0.08) * math.sin(ph))
	return mix([2 * v for v in rumble], [0.8 * v for v in thump])


def squawk(rnd):
	"""A cockatoo's screech: a harsh, rasping tone that leaps up and falls,
	rough with noise, its harmonics in the kHz."""
	n = secs(0.42)
	out, ph = [], 0.0
	for i in range(n):
		t = i / RATE
		u = t / (n / RATE)
		f = 620 + 520 * math.sin(math.pi * min(1.0, u * 1.6)) ** 0.6 - 150 * u
		f *= 1 + 0.06 * math.sin(2 * math.pi * 31 * t)	# a wobble
		ph += f / RATE
		ph -= math.floor(ph)
		saw = 2 * ph - 1
		rasp = 0.55 + 0.45 * math.sin(2 * math.pi * 73 * t)	# a growl in the throat
		a = min(1.0, t / 0.015) * min(1.0, (n / RATE - t) / 0.08)
		out.append(a * (rasp * saw + 0.35 * rnd.uniform(-1, 1)))
	return lowpass(highpass(out, 500), 3500)


def resonate(x, f, bw):
	"""A two pole resonator (a formant) at f Hz, bw Hz wide; f may be a
	function of the sample's index."""
	y1 = y2 = 0.0
	out = []
	r = math.exp(-math.pi * bw / RATE)
	for i, v in enumerate(x):
		fi = f(i) if callable(f) else f
		c = 2 * r * math.cos(2 * math.pi * fi / RATE)
		y = (1 - r) * v + c * y1 - r * r * y2
		y2, y1 = y1, y
		out.append(y)
	return out


def ow(rnd):
	"""John's "Ow!": a voice, its pitch falling, its vowel going from "ah"
	to "oo" (the formants gliding down), cut short."""
	n = secs(0.34)
	glot, ph = [], 0.0
	for i in range(n):
		t = i / RATE
		f0 = 210 - 70 * t / (n / RATE) + 6 * math.sin(2 * math.pi * 5 * t)
		ph += f0 / RATE
		if ph >= 1:
			ph -= 1
		# a glottal pulse: a quick rise and a slower fall, and a breath
		g = (ph / 0.4) if ph < 0.4 else max(0.0, 1 - (ph - 0.4) / 0.25)
		a = min(1.0, t / 0.02) * min(1.0, (n / RATE - t) / 0.12)
		glot.append(a * (g - 0.35 + 0.05 * rnd.uniform(-1, 1)))
	u = lambda i: min(1.0, i / n * 1.4)		# "ah" to "oo"
	f1 = resonate(glot, lambda i: 750 - 430 * u(i), 90)
	f2 = resonate(glot, lambda i: 1150 - 350 * u(i), 110)
	f3 = resonate(glot, 2500, 200)
	return mix(f1, [0.6 * v for v in f2], [0.15 * v for v in f3])


def zhut(rnd):
	"""An enemy beaten: "zhut", a buzzing hiss sliding down that stops
	dead, then the click of the t."""
	zh_n = secs(0.16)
	out, ph = [], 0.0
	for i in range(zh_n):
		t = i / RATE
		f = 900 * math.exp(-t / 0.08) + 120	# a zap, falling
		ph += f / RATE
		ph -= math.floor(ph)
		buzz = 1.0 if ph < 0.5 else -1.0
		hiss = rnd.uniform(-1, 1)
		a = min(1.0, t / 0.005)
		out.append(a * (0.6 * buzz + 0.6 * hiss * (0.6 + 0.4 * buzz)))
	out = lowpass(highpass(out, 300), 4000)
	out += [0.0] * secs(0.035)			# the tongue stops it
	click = [rnd.uniform(-1, 1) * math.exp(-i / RATE / 0.006) for i in range(secs(0.04))]
	out += [0.9 * v for v in highpass(click, 2000)]
	return out


def laser(rnd):
	"""John's 10% GST ray: "pew", a reedy pulse wave that swoops down fast,
	with a little ring of a fifth above it, short, as he fires it again and
	again."""
	n = secs(0.16)
	out, ph, ph2 = [], 0.0, 0.0
	for i in range(n):
		t = i / RATE
		f = 300 + 2200 * math.exp(-t / 0.035)
		ph += f / RATE
		ph -= math.floor(ph)
		ph2 += 1.5 * f / RATE
		ph2 -= math.floor(ph2)
		duty = 0.25 + 0.2 * t / (n / RATE)		# thickening as it falls
		pulse = 1.0 if ph < duty else -1.0
		ring = math.sin(2 * math.pi * ph2)
		a = min(1.0, t / 0.002) * math.exp(-t / 0.07)
		out.append(a * (0.8 * pulse + 0.3 * ring))
	return lowpass(out, 4500)


# (name, made by, how loud: of the most a byte can be), the most important
# last (above). The enemy scripts use the numbers of the first four: add new
# ones after explosion.
SOUNDS = [
	("laser", laser, 0.6),
	("squawk", squawk, 0.85),
	("fart", fart, 0.95),
	("explosion", explosion, 1.0),
	("zhut", zhut, 1.0),
	("coin", coin, 0.8),
	("heart", heart, 1.0),
	("ow", ow, 1.0),
]


def make():
	"""[(name, signed 8 bit bytes)], in the order of SOUNDS."""
	out = []
	for name, fn, loud in SOUNDS:
		rnd = random.Random(name)
		x = fn(rnd) if fn.__code__.co_argcount else fn()
		peak = max(abs(v) for v in x) or 1
		# a short fade at the end, so it doesn't click off
		tail = min(len(x), secs(0.01))
		for k in range(tail):
			x[len(x) - 1 - k] *= k / tail
		data = bytes(max(-127, min(127, int(round(v / peak * 127 * loud)))) & 255 for v in x)
		out.append((name, data))
	return out


def write_wavs(d):
	import os
	os.makedirs(d, exist_ok=True)
	for name, data in make():
		with wave.open(os.path.join(d, name + ".wav"), "wb") as w:
			w.setnchannels(1)
			w.setsampwidth(1)
			w.setframerate(int(round(RATE)))
			w.writeframes(bytes((b ^ 0x80) for b in data))	# WAV's 8 bit is unsigned
		print("%s.wav: %.2f s" % (name, len(data) / RATE))


if __name__ == "__main__":
	write_wavs(sys.argv[1] if len(sys.argv) > 1 else ".")
