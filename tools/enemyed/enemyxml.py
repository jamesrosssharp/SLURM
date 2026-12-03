#!/usr/bin/env python3
"""Enemy XML: a sprite, its scripts, and the scripts compiled for the
virtual slurm16 (include/enemyed.h, include/enemyvm.h).

	<enemy name="wombat">
	  <sprite name="WOMBAT" file="wombat.spr"/>
	  <bullet file="poo.xml"/>		optional: the enemy it fires (enemyed.h)
	  <source stack="64">
	    <shared>...</shared> <setup>...</setup> <loop>...</loop>
	  </source>
	  <program arch="slurm16" struct="0x8000" struct-size="44" ram="110"
	           bss="2" stack="64" setup="0x00e8" loop="0x0086" code-end="246">
	    <image words="128">00e8 0086 33d2 ...</image>	the program, at 0
	    <symbols><symbol name="loop" addr="0x0086"/>...</symbols>
	  </program>
	</enemy>

The image is 16 bit words (the instructions as the CPU reads them; little
endian in memory), from address 0: the setup and loop addresses, the code,
then the initialised data. An enemy's RAM is 'ram' bytes: the struct, 'bss'
bytes of zeroed statics, then the stack.

	enemyxml.py --header enemies.h wombat.xml cockatoo.xml	a C header for enemyvm
	enemyxml.py --info wombat.xml
"""
import os
import re
import sys
import xml.etree.ElementTree as ET

import scriptc
from scriptc import Program

STARTER_SHARED = """\
/* Anything both functions use: #defines, constants, helpers.
 * struct enemyed and the ENEMYED_ names are in include/enemyed.h. */

#define SPEED	8	/* 1/16 pixels a frame */
"""

STARTER_SETUP = """\
/* Once, when the enemy appears: s->x and s->y are where. */
void setup(struct enemyed* s)
{
	s->vx = SPEED;
	s->health = 1;
	s->anim = ENEMYED_WALK + ENEMYED_RIGHT;
}
"""

STARTER_LOOP = """\
/* Every frame. Walk, turning at walls; fall when there's no floor. */
void loop(struct enemyed* s, uint16_t gravity)
{
	if (s->flags & ENEMYED_WALL_LEFT)
		s->vx = SPEED;
	else if (s->flags & ENEMYED_WALL_RIGHT)
		s->vx = -SPEED;
	else if (s->vx == 0)
		s->vx = SPEED;

	if (s->flags & ENEMYED_HIT)
		s->state = ENEMYED_GONE;

	s->vy += gravity;
	s->x += s->vx;
	s->y += s->vy;
	s->anim = ENEMYED_WALK + (s->vx < 0 ? ENEMYED_LEFT : ENEMYED_RIGHT);
}
"""


class Enemy:
	def __init__(self):
		self.name = "enemy"
		self.sprite_name = ""		# the .spr's own name
		self.sprite_file = ""		# absolute, or "" (relative in the XML)
		self.bullet_file = ""		# the enemy XML it fires: absolute, or ""
		self.path = ""			# where it was loaded from, absolute
		self.shared = STARTER_SHARED
		self.setup = STARTER_SETUP
		self.loop = STARTER_LOOP
		self.stack = scriptc.DEFAULT_STACK
		self.program = None		# a Program, once compiled
		self.stale = False		# compiled for another struct enemyed

	def compiled(self):
		"""Its program, compiled now if it hasn't one or it's stale
		(raises scriptc.CompileError)."""
		if self.program is None or self.stale:
			self.program = scriptc.compile_script(self.shared, self.setup, self.loop, self.stack)
			self.stale = False
		return self.program

	@property
	def c_name(self):
		n = re.sub(r"\W", "_", self.name.strip().lower()) or "enemy"
		return "_" + n if n[0].isdigit() else n


def _cdata(text):
	return "<![CDATA[%s]]>" % text.replace("]]>", "]]]]><![CDATA[>")


def _attr(v):
	return str(v).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")


def _rel(f, base):
	"""A file's path for the XML: relative to it, unless it's far away."""
	r = os.path.relpath(f, base) if f else ""
	return f if r.startswith(os.path.join("..", "..", "..")) else r


def to_xml(e, path=None):
	base = os.path.dirname(os.path.abspath(path)) if path else os.getcwd()
	sf = _rel(e.sprite_file, base)
	out = ['<?xml version="1.0" encoding="UTF-8"?>',
	       "<!-- An enemy made with tools/enemyed: its sprite, its scripts, and the",
	       "     scripts compiled for the virtual slurm16 (include/enemyvm.h). -->",
	       '<enemy name="%s">' % _attr(e.name),
	       '  <sprite name="%s" file="%s"/>' % (_attr(e.sprite_name), _attr(sf))]
	if e.bullet_file:
		out.append('  <bullet file="%s"/>' % _attr(_rel(e.bullet_file, base)))
	out.append('  <source stack="%d">' % e.stack)
	for part in scriptc.UNITS:
		out.append("    <%s>%s</%s>" % (part, _cdata(getattr(e, part)), part))
	out.append("  </source>")
	p = e.program
	if p:
		words = [p.image[i] | (p.image[i + 1] << 8) for i in range(0, len(p.image), 2)]
		out.append('  <program arch="slurm16" struct="0x%04x" struct-size="%d" ram="%d" bss="%d" stack="%d" '
			   'setup="0x%04x" loop="0x%04x" code-end="%d">' % (
				   scriptc.STRUCT_VADDR, scriptc.STRUCT_SIZE, p.ram_size, p.bss_size, p.stack_size,
				   p.setup, p.loop, p.code_end))
		out.append('    <image words="%d">' % len(words))
		for i in range(0, len(words), 8):
			out.append("      " + " ".join("%04x" % w for w in words[i:i + 8]))
		out.append("    </image>")
		out.append("    <symbols>")
		for name, a in sorted(p.symbols.items(), key=lambda kv: kv[1]):
			if not name.startswith("."):
				out.append('      <symbol name="%s" addr="0x%04x"/>' % (_attr(name), a))
		out.append("    </symbols>")
		out.append("  </program>")
	out.append("</enemy>")
	return "\n".join(out) + "\n"


def save(e, path):
	text = to_xml(e, path)
	with open(path, "w") as f:
		f.write(text)


def load(path):
	root = ET.parse(path).getroot()
	if root.tag != "enemy":
		raise ValueError("%s isn't an enemy (its top element is <%s>)" % (path, root.tag))
	e = Enemy()
	e.path = os.path.abspath(path)
	e.name = root.get("name", "enemy")
	here = os.path.dirname(e.path)
	sp = root.find("sprite")
	if sp is not None:
		e.sprite_name = sp.get("name", "")
		f = sp.get("file", "")
		e.sprite_file = os.path.normpath(os.path.join(here, f)) if f else ""
	b = root.find("bullet")
	if b is not None and b.get("file"):
		e.bullet_file = os.path.normpath(os.path.join(here, b.get("file")))
	src = root.find("source")
	if src is not None:
		e.stack = int(src.get("stack", scriptc.DEFAULT_STACK))
		for part in scriptc.UNITS:
			el = src.find(part)
			setattr(e, part, (el.text or "") if el is not None else "")
	p = root.find("program")
	if p is not None:
		if int(p.get("struct-size", scriptc.STRUCT_SIZE)) != scriptc.STRUCT_SIZE:
			print("%s: compiled for an older struct enemyed: compile it again" % path, file=sys.stderr)
			e.stale = True
		words = [int(w, 16) for w in (p.find("image").text or "").split()]
		image = b"".join(bytes((w & 0xff, w >> 8)) for w in words)
		syms = {s.get("name"): int(s.get("addr"), 0) for s in p.iter("symbol")}
		e.program = Program(image, int(p.get("code-end", len(image))), int(p.get("bss", 0)),
				    int(p.get("stack", e.stack)), int(p.get("setup"), 0), int(p.get("loop"), 0), syms)
	return e


def with_bullets(enemies):
	"""The enemies and the bullets they fire (and those bullets' bullets),
	each once: bullets not in the list are loaded from their XML."""
	out = list(enemies)
	by_path = {e.path: e for e in out if e.path}
	i = 0
	while i < len(out):
		f = out[i].bullet_file
		if f and f not in by_path:
			b = load(f)
			by_path[f] = b
			out.append(b)
		i += 1
	return out, by_path


def c_header(enemies, out_name="enemies.h"):
	"""C for include/enemyvm.h: a struct enemyvm_prog for each enemy, and
	for each bullet they fire."""
	enemies, by_path = with_bullets(enemies)
	guard = "ENEMYXML_" + re.sub(r"\W", "_", os.path.basename(out_name).upper())
	lines = ["/* %s: made by tools/enemyed/enemyxml.py; don't edit */" % os.path.basename(out_name), "",
		 "#ifndef %s" % guard, "#define %s" % guard, "", '#include "enemyvm.h"', ""]
	if any(e.bullet_file for e in enemies):
		lines += ["static const struct enemyvm_prog enemy_%s;" % e.c_name for e in enemies] + [""]
	for e in enemies:
		p = e.compiled()
		n = e.c_name
		words = [p.image[i] | (p.image[i + 1] << 8) for i in range(0, len(p.image), 2)]
		bullet = by_path[e.bullet_file] if e.bullet_file else None
		lines.append("/* %s: sprite %s%s */" % (e.name, e.sprite_name or "(none)",
							 ", fires %s" % bullet.name if bullet else ""))
		lines.append("#define ENEMY_%s_RAM_WORDS\t%d" % (n.upper(), (p.ram_size + 1) // 2))
		lines.append("static const uint16_t enemy_%s_code[%d] = {" % (n, len(words)))
		for i in range(0, len(words), 8):
			lines.append("\t" + " ".join("0x%04x," % w for w in words[i:i + 8]))
		lines.append("};")
		lines.append("static const struct enemyvm_prog enemy_%s = {" % n)
		lines.append('\t"%s", "%s", enemy_%s_code, %d, %d, %d, 0x%04x, 0x%04x, %s' % (
			e.name.replace('"', ""), e.sprite_name.replace('"', ""), n, len(p.image), p.bss_size,
			p.ram_size, p.setup, p.loop, "&enemy_%s" % bullet.c_name if bullet else "0"))
		lines.append("};")
		lines.append("")
	lines.append("#endif")
	return "\n".join(lines) + "\n"


def main(argv):
	if len(argv) >= 3 and argv[0] == "--header":
		out = argv[1]
		text = c_header([load(p) for p in argv[2:]], out)
		with open(out, "w") as f:
			f.write(text)
		return 0
	if len(argv) >= 2 and argv[0] == "--info":
		for path in argv[1:]:
			e = load(path)
			p = e.program
			print("%s: enemy %s, sprite %s (%s)" % (path, e.name, e.sprite_name or "-", e.sprite_file or "-"))
			if e.bullet_file:
				print("  fires %s" % e.bullet_file)
			if p:
				print("  program %d bytes (code %d), RAM %d bytes (struct %d, statics %d, stack %d)" % (
					len(p.image), p.code_end, p.ram_size, scriptc.STRUCT_SIZE, p.bss_size, p.stack_size))
				print("  setup 0x%04x, loop 0x%04x" % (p.setup, p.loop))
			else:
				print("  not compiled")
		return 0
	print(__doc__.strip().split("\n\n")[-1], file=sys.stderr)
	return 2


if __name__ == "__main__":
	sys.exit(main(sys.argv[1:]))
