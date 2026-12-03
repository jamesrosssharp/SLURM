#!/usr/bin/env python3
"""Differential tests of the enemy script toolchain and the two virtual
slurm16s. Each test/scripts/*.c (a whole script: setup and loop) is compiled
with scriptc.py and run by driver.c (or its Python twin below):

	native	the script compiled for the host and called directly
	pyvm	the compiled script in slurmvm.py (the editor's)
	hostvm	... in common/enemyvm/enemyvm.c, built for the host
	slurm16	... in enemyvm.c built for slurm16, in clang's slurm16-sim

and every output must be the same. Scripts called fault_*.c are meant to
fault, so they're not run natively.

	run_tests.py [-v] [script.c ...]
"""
import glob
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import enemyxml
import scriptc
import slurmvm

TOP = scriptc.TOP
CLANG_BUILD = os.environ.get("SLURM_CLANG_BUILD", os.path.join(TOP, "clang", "build"))
SIM = os.path.join(CLANG_BUILD, "bin", "slurm16-sim")
if not os.access(SIM, os.X_OK):
	SIM = os.path.join(TOP, "clang", "tools", "slurm16-sim", "slurm16-sim")
VM_C = os.path.join(TOP, "common", "enemyvm", "enemyvm.c")
INC = ["-I" + scriptc.INCLUDE]
FRAMES = 60


def s16(v):
	return v - 0x10000 if v & 0x8000 else v


def run_pyvm(prog):
	"""driver.c, in Python."""
	out = []

	def port(p, v):
		out.append("trace %d" % s16(v) if p == scriptc.TRACE_PORT else "out %04x %04x" % (p, v))

	vm = slurmvm.VM(prog.image, prog.ram_size, out=port)
	B = scriptc.STRUCT_VADDR

	def get(n):
		_, signed, off, size = scriptc.FIELD[n]
		v = vm.word(B + off) | (vm.word(B + off + 2) << 16 if size == 4 else 0)
		return v - (1 << 8 * size) if signed and v >> (8 * size - 1) else v

	def put(n, v):
		_, _, off, size = scriptc.FIELD[n]
		vm.set_word(B + off, v & 0xffff)
		if size == 4:
			vm.set_word(B + off + 2, (v >> 16) & 0xffff)

	def dump(what, n):
		out.append("%s %d: %s" % (what, n, " ".join(str(s16(vm.word(B + 2 * i))) for i in range(scriptc.STRUCT_SIZE // 2))))

	def failed(err):
		if err:
			out.append("fault %d at %04x addr %04x" % (err, vm.pc, vm.addr))
		return err

	put("x", 1000)
	put("y", 800)
	if failed(vm.call(prog.setup, B)):
		return "\n".join(out) + "\n"
	dump("setup", 0)
	flags = 0
	for f in range(FRAMES):
		put("ticks", f); put("frame", f % 3); put("w", 16); put("h", 24)
		put("player_x", (f * 37) % 4000); put("player_y", 800 + (f * 13) % 200)
		put("flags", flags | (0x10 if f % 17 == 5 else 0))
		if failed(vm.call(prog.loop, B, 4)):
			break
		flags = 0
		if get("y") > 1600:
			put("y", 1600); put("vy", 0); flags |= 1
		if get("x") > 3000:
			put("x", 3000); put("vx", 0); flags |= 4
		if get("x") < 100:
			put("x", 100); put("vx", 0); flags |= 2
		dump("loop", f)
		if get("state") == -1:
			break
	return "\n".join(out) + "\n"



def sh(cmd, **kw):
	p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **kw)
	if p.returncode != 0:
		raise RuntimeError("%s\n%s%s" % (" ".join(cmd), p.stdout[-2000:], p.stderr[-2000:]))
	return p.stdout


def test(path, work, verbose):
	name = os.path.splitext(os.path.basename(path))[0]
	d = os.path.join(work, name)
	os.makedirs(d, exist_ok=True)
	prog = scriptc.compile_file(path)
	e = enemyxml.Enemy()
	e.name, e.program = "test", prog
	# through the XML and back, as a game would get it
	enemyxml.save(e, os.path.join(d, "t.xml"))
	e = enemyxml.load(os.path.join(d, "t.xml"))
	assert e.program.image == prog.image
	prog_h = os.path.join(d, "prog.h")
	with open(prog_h, "w") as f:
		f.write(enemyxml.c_header([e], prog_h))
	defs = ["-DPROG_H=\"%s\"" % prog_h, "-DPROG=enemy_test", "-DPROG_RAM_WORDS=ENEMY_TEST_RAM_WORDS"]
	drv = os.path.join(HERE, "driver.c")

	outs = {}
	if not name.startswith("fault_"):
		exe = os.path.join(d, "native")
		sh(["cc", "-O1", "-w", "-DNATIVE", "-DENEMYED_SCRIPT", "-include", "enemyed.h"] + INC + ["-o", exe, drv, path])
		outs["native"] = sh([exe])
	outs["pyvm"] = run_pyvm(prog)
	exe = os.path.join(d, "hostvm")
	sh(["cc", "-O1", "-Wall", "-Wno-unused-function"] + INC + defs + ["-o", exe, drv, VM_C])
	outs["hostvm"] = sh([exe])
	elf = os.path.join(d, "t.elf")
	sh([os.path.join(CLANG_BUILD, "bin", "clang"), "--target=slurm16", "-O2", "-w"] + INC + defs + ["-o", elf, drv, VM_C])
	outs["slurm16"] = sh([SIM, "-m", "400000000", elf])

	ref_name = "native" if "native" in outs else "pyvm"
	ref = outs[ref_name]
	ok = True
	for k, v in outs.items():
		if v != ref:
			ok = False
			a, b = ref.splitlines(), v.splitlines()
			i = next((i for i in range(min(len(a), len(b))) if a[i] != b[i]), min(len(a), len(b)))
			print("  %s: %s differs from %s at line %d:\n    %s: %s\n    %s: %s" % (
				name, k, ref_name, i + 1, ref_name, a[i] if i < len(a) else "(end)", k, b[i] if i < len(b) else "(end)"))
	lines = ref.splitlines()
	print("%s %s: %d lines, %s%s" % ("ok  " if ok else "FAIL", name, len(lines), ", ".join(outs),
					   "" if not verbose else "\n    " + "\n    ".join(lines[:3] + ["..."] + lines[-2:])))
	return ok


def main(argv):
	verbose = "-v" in argv
	paths = [a for a in argv if a != "-v"] or sorted(glob.glob(os.path.join(HERE, "scripts", "*.c")))
	work = tempfile.mkdtemp(prefix="enemyed-test-")
	bad = 0
	for p in paths:
		try:
			if not test(p, work, verbose):
				bad += 1
		except (RuntimeError, scriptc.CompileError) as e:
			bad += 1
			print("FAIL %s: %s\n%s" % (os.path.basename(p), e, getattr(e, "log", "")))
	print("%d of %d passed (work in %s)" % (len(paths) - bad, len(paths), work))
	return 1 if bad else 0


if __name__ == "__main__":
	sys.exit(main(sys.argv[1:]))
