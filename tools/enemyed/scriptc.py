"""Compiling enemy scripts for the virtual slurm16, with the clang slurm16
toolchain (clang/README.md): clang -S, slurmasm-ng, then slurmlink with a
linker script that lays the program out as the virtual slurm16 sees it
(include/enemyvm.h):

	0x0000	a header: the addresses of setup and loop (so they're kept)
		code
		initialised data (const tables, string constants)
	0x8000	struct enemyed				(the enemy's RAM)
		zeroed statics (.bss)
		stack, ending at the top of the RAM

The tools are looked for in clang/build (or $SLURM_CLANG_BUILD).
"""
import os
import re
import shutil
import struct
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.abspath(os.path.join(HERE, "..", ".."))
INCLUDE = os.path.join(TOP, "include")
HEADER = os.path.join(INCLUDE, "enemyed.h")

DEFAULT_STACK = 64
UNITS = ("shared", "setup", "loop")


def _header_define(name):
	m = re.search(r"#define\s+%s\s+(\w+)" % name, open(HEADER).read())
	return int(m.group(1), 0)


SIZES = {"int16_t": 2, "uint16_t": 2, "int32_t": 4, "uint32_t": 4}


def _header_fields():
	"""struct enemyed's fields, from the header: [(name, signed, offset,
	size)], arrays as name[0], name[1], ... (each field is at an offset
	that's a multiple of its size, as clang lays it out for slurm16)."""
	body = re.search(r"struct enemyed \{(.*?)\};", open(HEADER).read(), re.S).group(1)
	body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
	out = []
	off = 0
	for typ, names in re.findall(r"\b(u?int(?:16|32)_t)\s+([^;]+);", body):
		size = SIZES[typ]
		for n in names.split(","):
			n = n.strip()
			m = re.match(r"(\w+)\[(\d+)\]$", n)
			names_ = ["%s[%d]" % (m.group(1), i) for i in range(int(m.group(2)))] if m else [n]
			for x in names_:
				off = (off + size - 1) // size * size
				out.append((x, not typ.startswith("u"), off, size))
				off += size
	return out


FIELDS = _header_fields()
FIELD = {f[0]: f for f in FIELDS}
STRUCT_SIZE = _header_define("ENEMYED_SIZE")
assert FIELDS[-1][2] + FIELDS[-1][3] == STRUCT_SIZE, "enemyed.h: the fields don't add up to ENEMYED_SIZE"


def field_at(offset):
	"""The field at a byte offset in the struct, or None."""
	for f in FIELDS:
		if f[2] <= offset < f[2] + f[3]:
			return f
	return None


STRUCT_VADDR = _header_define("ENEMYED_VADDR")
TRACE_PORT = _header_define("ENEMYED_TRACE_PORT")
SOUND_PORT = _header_define("ENEMYED_SOUND_PORT")
MAX_RAM = 0xfffe - 2 - STRUCT_VADDR		# RAM ends below ENEMYVM_RETURN


class CompileError(Exception):
	"""diagnostics: [(unit, line, col, severity, message)]; log: all of it."""

	def __init__(self, message, log="", diagnostics=()):
		super().__init__(message)
		self.log = log
		self.diagnostics = list(diagnostics)


class Program:
	"""A compiled enemy: what the virtual slurm16 runs."""

	def __init__(self, image, code_end, bss_size, stack_size, setup, loop, symbols=None):
		self.image = bytes(image)	# at 0: header, code, initialised data
		self.code_end = code_end	# where the code ends and the data starts
		self.bss_size = bss_size
		self.stack_size = stack_size
		self.setup = setup
		self.loop = loop
		self.symbols = symbols or {}	# name: address
		self.asm = ""			# the compiler's assembly
		self.log = ""			# warnings

	@property
	def ram_size(self):
		return STRUCT_SIZE + self.bss_size + self.stack_size

	def addr_names(self):
		"""address: name, the nicest name for each."""
		out = {}
		for name, a in sorted(self.symbols.items(), key=lambda kv: (kv[0].startswith("."), kv[0])):
			out.setdefault(a, name)
		return out

	def symbol_at(self, addr):
		"""The function or object addr is in, and how far in."""
		best = None
		for name, a in self.symbols.items():
			if name.startswith(".") or a > addr:
				continue
			if best is None or a > best[1]:
				best = (name, a)
		return best


# ---------------------------------------------------------------- tools

def find_tools():
	build = os.environ.get("SLURM_CLANG_BUILD", os.path.join(TOP, "clang", "build"))

	def find(name, *dirs):
		for d in dirs:
			p = os.path.join(build, d, name)
			if os.access(p, os.X_OK):
				return p
		return shutil.which(name)

	tools = {
		"clang": find("clang", "bin"),
		"as": find("slurmasm-ng", "bin", "slurm-tools"),
		"ld": find("slurmlink", "bin", "slurm-tools"),
		"rt": os.path.join(build, "slurm16", "lib", "rt"),
	}
	missing = [k for k in ("clang", "as", "ld") if not tools[k]]
	if missing or not os.path.isdir(tools["rt"]):
		raise CompileError("The clang slurm16 toolchain isn't built (no %s in %s): run clang/build.sh, "
				   "or set SLURM_CLANG_BUILD" % (", ".join(missing) or "runtime", build))
	return tools


def runtime_objects(rt):
	"""Division, wide shifts and maths, memcpy/memset: slurmlink keeps what's used."""
	objs = [os.path.join(rt, "libgcc16.o"), os.path.join(rt, "string.o")]
	objs += sorted(os.path.join(rt, f) for f in os.listdir(rt) if f.startswith("crt_") and f.endswith(".o"))
	return [o for o in objs if os.path.exists(o)]


HEADER_ASM = """\t.section vectors
enemyed_header:
\tdw setup
\tdw loop
\t.extern setup
\t.extern loop
\t.end
"""


def linker_script(stack):
	# (slurmlink wants the blank lines)
	return """MEMORY {
	code (rx) : ORIGIN = 0x0000, LENGTH = 0x%x
	ram (wx) : ORIGIN = 0x%x, LENGTH = 0x%x
}

SECTIONS
{
	.text : {
		KEEP(*(.vectors))
		*( .text .text.* )
		. = ALIGN(2);
	} > code

	.rodata : {
		. = ALIGN(2);
		*( .data .rodata .rodata.* )
		. = ALIGN(2);
	} > code

	.bss (NOLOAD) : {
		. = ALIGN(2);
		*( .bss .bss.* )
		. = ALIGN(2);
	} > ram

}
""" % (STRUCT_VADDR, STRUCT_VADDR + STRUCT_SIZE, MAX_RAM - STRUCT_SIZE - stack)


# ---------------------------------------------------------------- compiling

def generate_source(shared, setup, loop):
	"""The C file: the header, then each part, with #line so the compiler's
	messages say which part and line."""
	return "#include <enemyed.h>\n#line 1 \"shared\"\n%s\n#line 1 \"setup\"\n%s\n#line 1 \"loop\"\n%s\n" % (
		shared, setup, loop)


DIAG = re.compile(r"^(?P<unit>[^:\n]+):(?P<line>\d+):(?P<col>\d+): (?P<sev>error|warning|note|fatal error): (?P<msg>.*)$", re.M)


def parse_diagnostics(text):
	out = []
	for m in DIAG.finditer(text):
		unit = m.group("unit")
		unit = unit if unit in UNITS else os.path.basename(unit)
		out.append((unit, int(m.group("line")), int(m.group("col")), m.group("sev"), m.group("msg")))
	return out


def _run(cmd, cwd):
	p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
	return p.returncode, p.stdout


def compile_script(shared, setup, loop, stack=DEFAULT_STACK, opt="-Os", keep_dir=None):
	"""Compile the three parts: a Program, or a CompileError."""
	tools = find_tools()
	if not STRUCT_SIZE + 16 <= STRUCT_SIZE + stack <= MAX_RAM:
		raise CompileError("The stack should be 16 to %d bytes" % (MAX_RAM - STRUCT_SIZE))
	work = keep_dir or tempfile.mkdtemp(prefix="enemyed-")
	os.makedirs(work, exist_ok=True)
	try:
		with open(os.path.join(work, "enemy.c"), "w") as f:
			f.write(generate_source(shared, setup, loop))
		with open(os.path.join(work, "header.asm"), "w") as f:
			f.write(HEADER_ASM)
		with open(os.path.join(work, "enemy.ld"), "w") as f:
			f.write(linker_script(stack))

		# compile
		rc, out = _run([tools["clang"], "--target=slurm16", opt, "-ffreestanding", "-nostdlibinc",
				"-fno-color-diagnostics", "-DENEMYED_SCRIPT", "-I" + INCLUDE, "-Wall",
				"-Wno-unused-function", "-S", "enemy.c", "-o", "enemy.s"], work)
		diags = parse_diagnostics(out)
		if rc != 0:
			raise CompileError("It didn't compile", out, diags)
		log = out
		asm = open(os.path.join(work, "enemy.s")).read()

		# assemble
		for src, obj in (("enemy.s", "enemy.o"), ("header.asm", "header.o")):
			rc, aout = _run([tools["as"], "-o", obj, src], work)
			if rc != 0 or not os.path.exists(os.path.join(work, obj)):
				raise CompileError("The assembler failed on %s" % src, log + aout)

		# link
		rc, lout = _run([tools["ld"], "-s", "enemy.ld", "-o", "enemy.elf", "header.o", "enemy.o"]
				+ runtime_objects(tools["rt"]), work)
		if rc != 0 or not os.path.exists(os.path.join(work, "enemy.elf")):
			raise CompileError(_link_message(lout), log + lout)

		prog = program_from_elf(open(os.path.join(work, "enemy.elf"), "rb").read(), stack)
		prog.asm, prog.log = asm, log
		return prog
	finally:
		if not keep_dir:
			shutil.rmtree(work, ignore_errors=True)


def _link_message(out):
	m = re.search(r"symbol '([^']+)' could not be resolved", out)
	if m:
		return ("'%s' isn't anywhere: a script has only its own functions (and "
			"division, memcpy, memset), no library" % m.group(1))
	m = re.search(r"memory overflowed by (-?\d+) bytes", out)
	if m:
		return "It doesn't fit: over by %s bytes" % m.group(1).lstrip("-")
	m = re.search(r"Error: ([^\n]*)", out) or re.search(r"what\(\):\s*([^\n]*)", out)
	return "The linker failed: %s" % (m.group(1) if m else out.strip()[-300:])


# ---------------------------------------------------------------- ELF

def read_elf(d):
	"""sections {name: (type, addr, bytes)} and symbols {name: (value, info)}."""
	if d[:4] != b"\x7fELF":
		raise CompileError("not an ELF file")
	shoff, = struct.unpack_from("<I", d, 32)
	shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 46)
	secs = [struct.unpack_from("<10I", d, shoff + i * shentsize) for i in range(shnum)]

	def name(off, base):
		return d[base + off:d.index(b"\0", base + off)].decode("latin-1")

	strtab = secs[shstrndx][4]
	sections, symbols = {}, {}
	for s in secs:
		nm = name(s[0], strtab)
		sections[nm] = (s[1], s[3], d[s[4]:s[4] + s[5]] if s[1] != 8 else bytes(s[5]))
		if s[1] == 2:			# SYMTAB
			st = secs[s[6]][4]
			for o in range(s[4], s[4] + s[5], 16):
				n, v, _, info, _, shn = struct.unpack_from("<IIIBBH", d, o)
				sym = name(n, st)
				if sym:
					symbols[sym] = (v, info)
	return sections, symbols


def _clean(sym):
	"""slurmlink names a file's local symbols f<n>.<name>"""
	m = re.match(r"^f\d+\.(.*)$", sym)
	return m.group(1) if m else sym


def program_from_elf(d, stack):
	sections, symbols = read_elf(d)
	if ".text" not in sections:
		raise CompileError("The linker made no code")
	_, taddr, text = sections[".text"]
	image = bytearray(text)
	code_end = taddr + len(text)
	if ".rodata" in sections and sections[".rodata"][2]:
		_, raddr, rodata = sections[".rodata"]
		image += bytes(raddr - len(image))
		image += rodata
	if taddr != 0:
		raise CompileError("The code isn't at 0")
	if len(image) & 1:
		image += b"\0"
	bss = 0
	if ".bss" in sections:
		_, baddr, b = sections[".bss"]
		bss = baddr + len(b) - (STRUCT_VADDR + STRUCT_SIZE)
	syms = {_clean(k): v for k, (v, info) in symbols.items() if k}
	for f in ("setup", "loop"):
		if f not in syms:
			raise CompileError("There's no %s()" % f)
	setup_a, loop_a = struct.unpack_from("<HH", image, 0)
	if (setup_a, loop_a) != (syms["setup"], syms["loop"]):
		raise CompileError("The header doesn't point at setup() and loop()")
	return Program(image, code_end, bss, stack, setup_a, loop_a, syms)


def compile_file(path, stack=DEFAULT_STACK, **kw):
	"""A whole C file (with setup and loop) as one: for tests."""
	return compile_script("", open(path).read(), "", stack, **kw)
