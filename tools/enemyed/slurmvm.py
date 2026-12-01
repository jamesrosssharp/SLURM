"""The virtual slurm16 that runs enemy scripts, and a disassembler.

The same machine as common/enemyvm/enemyvm.c (include/enemyvm.h), which the
games use: the program (code, then initialised data) at 0, read only; the
enemy's RAM (struct enemyed, the script's zeroed statics, its stack) at
0x8000. The instructions follow clang/tools/slurm16-sim, so the HDL.
"""

RAM = 0x8000
RETURN = 0xfffe
MAX_INSNS = 4000

OK, BAD_INSN, BAD_ADDR, READ_ONLY, TOO_LONG = range(5)
ERRORS = {
	OK: "ok",
	BAD_INSN: "an instruction a script can't use",
	BAD_ADDR: "an address outside its memory",
	READ_ONLY: "a write to the program (initialised statics are read only)",
	TOO_LONG: "ran %d instructions without returning" % MAX_INSNS,
}

ALU = ["mov", "add", "adc", "sub", "sbb", "and", "or", "xor",
       "mul", "mulu", "rrn", "rln", "cmp", "test", "umulu", "bswap"]
ALU1 = ["asr", "lsr", "lsl", "rolc", "rorc", "rol", "ror", "cc",
	"sc", "cz", "sz", "cs", "ss", "stf", "rsf", "?"]
BRANCH = ["bz", "bnz", "bs", "bns", "bc", "bnc", "bv", "bnv",
	  "blt", "ble", "bgt", "bge", "bleu", "bgtu", "ba", "bl"]


def _s16(v):
	return v - 0x10000 if v & 0x8000 else v


class VM:
	"""One enemy: its RAM, and a CPU to call its functions with."""

	def __init__(self, image, ram_size, out=None):
		self.image = bytes(image)
		self.words = [self.image[i] | (self.image[i + 1] << 8) for i in range(0, len(self.image) - 1, 2)]
		self.ram = bytearray(ram_size)
		self.out = out			# out(port, value), for port writes
		self.pc = self.addr = self.insns = 0
		self.min_sp = RAM + ram_size	# the deepest the stack has been

	# memory ------------------------------------------------------

	def _rd(self, a):
		a &= 0xfffe
		if a < len(self.image):
			return self.words[a >> 1]
		o = a - RAM
		if 0 <= o < len(self.ram):
			return self.ram[o] | (self.ram[o + 1] << 8)
		raise _Fault(BAD_ADDR, a)

	def _rdb(self, a):
		if a < len(self.image):
			return self.image[a]
		o = a - RAM
		if 0 <= o < len(self.ram):
			return self.ram[o]
		raise _Fault(BAD_ADDR, a)

	def _wr(self, a, v, byte=False):
		if not byte:
			a &= 0xfffe
		o = a - RAM
		if 0 <= o < len(self.ram):
			self.ram[o] = v & 0xff
			if not byte:
				self.ram[o + 1] = (v >> 8) & 0xff
			return
		raise _Fault(READ_ONLY if a < len(self.image) else BAD_ADDR, a)

	def word(self, a):
		"""A word of RAM, at virtual address a (for the struct's fields)."""
		o = a - RAM
		return self.ram[o] | (self.ram[o + 1] << 8)

	def set_word(self, a, v):
		o = a - RAM
		self.ram[o] = v & 0xff
		self.ram[o + 1] = (v >> 8) & 0xff

	# the CPU -----------------------------------------------------

	def call(self, addr, a0=0, a1=0, max_insns=MAX_INSNS):
		"""Run the function at addr with r4 = a0, r5 = a1; an error code
		(OK, ...). self.pc, self.addr, self.insns tell more."""
		r = [0] * 16
		r[4], r[5] = a0 & 0xffff, a1 & 0xffff
		r[13] = RAM + len(self.ram)
		r[15] = RETURN
		f = self.flags = {"Z": 0, "C": 0, "S": 0, "V": 0}
		pc, imm, n = addr, 0, 0
		self.addr = 0
		err = OK
		try:
			while True:
				if pc == RETURN:
					break
				self.pc = pc
				if n >= max_insns:
					err = TOO_LONG
					break
				if pc >= len(self.image):
					raise _Fault(BAD_ADDR, pc)
				ins = self.words[pc >> 1]
				pc = (pc + 2) & 0xffff
				imm16 = ((imm << 4) | (ins & 15)) & 0xffff
				cls, ri, rd, rs = ins >> 12, (ins >> 8) & 15, (ins >> 4) & 15, ins & 15
				keep = False
				if cls == 0:
					if ri == 0:
						keep = True
					elif ri == 1:
						if ins & 1:
							raise _Fault(BAD_INSN)
						pc = r[15]
					elif ri == 2:
						r[rs] = ((imm << 4) | (f["V"] << 3) | (f["S"] << 2) | (f["C"] << 1) | f["Z"]) & 0xffff
					elif ri == 3:
						pass
					elif ri == 4:
						op = 16 + rd
						res = self._alu(op, r[rs], r[rs])
						if op <= 22 or op == 29:
							r[rs] = res
					else:
						raise _Fault(BAD_INSN)
				elif cls == 1:
					imm = ins & 0xfff
					keep = True
				elif cls in (2, 3):
					res = self._alu(ri, r[rd], r[rs] if cls == 2 else imm16)
					if ri not in (12, 13):
						r[rd] = res
				elif cls == 4:
					if self._cond(ri):
						target = (r[rd] + imm16) & 0xffff
						if ri == 15:
							r[15] = pc
						pc = target
				elif cls == 5:
					if self._cond(ri):
						r[rd] = r[rs]
				elif cls == 9:
					op, c = imm & 15, (imm >> 4) & 15
					if self._cond(c):
						res = self._alu(op, r[rd], r[rs])
						if op not in (12, 13):
							r[ri] = res
				elif cls == 8:
					v = self._rdb((r[ri] + imm16) & 0xffff)
					r[rd] = (v | 0xff00) if v & 0x80 else v
				elif cls == 0xa:
					r[rd] = self._rdb((r[ri] + imm16) & 0xffff)
				elif cls == 0xb:
					self._wr((r[ri] + imm16) & 0xffff, r[rd], byte=True)
				elif cls == 0xc:
					r[rd] = self._rd((r[ri] + imm16) & 0xffff)
				elif cls == 0xd:
					self._wr((r[ri] + imm16) & 0xffff, r[rd])
				elif cls == 0xf:
					if self.out:
						self.out((r[ri] + imm16) & 0xffff, r[rd])
				else:
					raise _Fault(BAD_INSN)
				r[0] = 0
				if not keep:
					imm = 0
				if r[13] < self.min_sp:
					self.min_sp = r[13]
				n += 1
		except _Fault as e:
			err, self.addr = e.err, e.addr
		self.insns = n
		self.regs = r
		return err

	def _cond(self, c):
		f = self.flags
		Z, C, S, V = f["Z"], f["C"], f["S"], f["V"]
		return [Z, not Z, S, not S, C, not C, V, not V, S ^ V, Z or (S ^ V),
			(S == V) and not Z, S == V, C or Z, not C and not Z, True, True][c]

	def _alu(self, op, A, B):
		"""As slurm16-sim's alu(): the result, and the flags as the HDL sets them."""
		f = self.flags
		sgn = lambda v: (v >> 15) & 1
		add = A + B
		sub = (A - B) & 0x1ffff
		out = 0
		if op == 0:
			out = B
		elif op == 1:
			out = add & 0xffff
			f["C"] = add >> 16; f["Z"] = int(out == 0); f["S"] = sgn(out)
			f["V"] = int(not (sgn(A) ^ sgn(B)) and bool(sgn(B) ^ sgn(add)))
		elif op == 2:
			adc = A + B + f["C"]
			out = adc & 0xffff
			f["C"] = (adc >> 16) & 1; f["Z"] = int(out == 0); f["S"] = sgn(out)
			f["V"] = int(not (sgn(A) ^ sgn(B)) and bool(sgn(B) ^ sgn(add)))
		elif op in (3, 12):
			out = A if op == 12 else sub & 0xffff
			f["C"] = (sub >> 16) & 1; f["Z"] = int(sub & 0xffff == 0); f["S"] = sgn(sub)
			f["V"] = int(bool(sgn(A) ^ sgn(B)) and not (sgn(B) ^ sgn(sub)))
		elif op == 4:
			sbb = (A - B - f["C"]) & 0x1ffff
			out = sbb & 0xffff
			f["C"] = (sbb >> 16) & 1; f["Z"] = int(out == 0); f["S"] = sgn(out)
			f["V"] = int(bool(sgn(A) ^ sgn(B)) and not (sgn(B) ^ sgn(sub)))
		elif op in (5, 6):
			out = (A & B) if op == 5 else (A | B)
			f["Z"] = int(out == 0); f["C"] = 0; f["S"] = sgn(out)
		elif op == 7:
			out = A ^ B
			f["C"] = 0; f["S"] = sgn(A | B); f["Z"] = int(out == 0)
		elif op in (8, 9):
			m = (_s16(A) * _s16(B)) & 0xffffffff
			out = m & 0xffff if op == 8 else m >> 16
			f["Z"] = int(out == 0); f["C"] = 0; f["S"] = sgn(out)
		elif op == 10:
			out = ((B >> 4) | (B << 12)) & 0xffff
		elif op == 11:
			out = ((B << 4) | (B >> 12)) & 0xffff
		elif op == 13:
			out = A
			f["Z"] = int(A & B == 0)
		elif op == 14:
			out = (A * B) >> 16
			f["Z"] = int(out == 0); f["C"] = 0; f["S"] = sgn(out)
		elif op == 15:
			out = ((B >> 8) | (B << 8)) & 0xffff
		elif op == 16:
			out = (_s16(B) >> 1) & 0xffff; f["Z"] = int(out == 0)
		elif op == 17:
			out = B >> 1; f["Z"] = int(out == 0)
		elif op == 18:
			out = (B << 1) & 0xffff; f["Z"] = int(out == 0)
		elif op == 19:
			out = ((B << 1) | f["C"]) & 0xffff; f["C"] = B >> 15
		elif op == 20:
			out = (B >> 1) | (f["C"] << 15); f["C"] = B & 1
		elif op == 21:
			out = ((B << 1) | (B >> 15)) & 0xffff
		elif op == 22:
			out = ((B >> 1) | (B << 15)) & 0xffff
		elif op in (23, 24):
			f["C"] = op - 23
		elif op in (25, 26):
			f["Z"] = op - 25
		elif op in (27, 28):
			f["S"] = op - 27
		elif op == 29:
			out = (f["V"] << 3) | (f["S"] << 2) | (f["C"] << 1) | f["Z"]
		elif op == 30:
			f["C"] = (B >> 1) & 1; f["S"] = (B >> 2) & 1; f["Z"] = B & 1; f["V"] = (B >> 3) & 1
		for k in f:
			f[k] = int(bool(f[k]))
		return out


class _Fault(Exception):
	def __init__(self, err, addr=0):
		super().__init__(ERRORS[err])
		self.err, self.addr = err, addr


# ------------------------------------------------------------- disassembly

def _num(v):
	return str(v) if v < 10 else "0x%x" % v


def disassemble(image, code_end, symbols=None, code_start=4):
	"""A listing: [(address, word, text)]. Code from code_start (after the
	header) up to code_end; the rest is data, shown as words. symbols maps
	addresses to names."""
	symbols = symbols or {}
	words = [image[i] | (image[i + 1] << 8) for i in range(0, len(image) - 1, 2)]
	out = []
	imm = None
	for i, w in enumerate(words):
		a = i * 2
		if a < code_start or a >= code_end:
			out.append((a, w, "dw %s" % symbols.get(w, "0x%04x" % w) if a < code_start else "dw 0x%04x" % w))
			continue
		cls, ri, rd, rs = w >> 12, (w >> 8) & 15, (w >> 4) & 15, w & 15
		v = ((imm or 0) << 4 | rs) & 0xffff
		text = None
		if cls == 1:
			imm = w & 0xfff
			out.append((a, w, "imm 0x%03x" % imm))
			continue
		if cls == 0:
			text = {0: "nop", 1: "iret" if w & 1 else "ret", 2: "stix r%d" % rs, 3: "rsix r%d" % rs,
				4: "%s r%d" % (ALU1[rd], rs), 6: "sti" if w & 1 else "cli", 7: "sleep"}.get(ri, "?")
		elif cls == 2:
			text = "%s r%d, r%d" % (ALU[ri], rd, rs)
		elif cls == 3:
			text = "%s r%d, %s" % (ALU[ri], rd, _num(v))
		elif cls == 4:
			t = v if rd == 0 else None
			dest = ("%s" % symbols.get(t, "0x%04x" % t)) if t is not None else "[r%d, %s]" % (rd, _num(v))
			text = "%s %s" % (BRANCH[ri], dest)
		elif cls == 5:
			text = "mov.%s r%d, r%d" % (BRANCH[ri][1:], rd, rs)
		elif cls == 9:
			text = "%s.%s r%d, r%d, r%d" % (ALU[(imm or 0) & 15], BRANCH[((imm or 0) >> 4) & 15][1:], ri, rd, rs)
		elif cls in (8, 0xa, 0xc):
			text = "%s r%d, [r%d, %s]" % ({8: "ldbsx", 0xa: "ldb", 0xc: "ld"}[cls], rd, ri, _sym(v, ri, symbols))
		elif cls in (0xb, 0xd):
			text = "%s [r%d, %s], r%d" % ("stb" if cls == 0xb else "st", ri, _sym(v, ri, symbols), rd)
		elif cls == 0xe:
			text = "in r%d, [r%d, %s]" % (rd, ri, _num(v))
		elif cls == 0xf:
			text = "out [r%d, %s], r%d" % (ri, _num(v), rd)
		else:
			text = "? (class %d)" % cls
		imm = None
		out.append((a, w, text))
	return out


def _sym(v, ri, symbols):
	if ri == 0 and v in symbols:
		return symbols[v]
	if v >= 0x8000 and ri != 0:
		return str(_s16(v))
	return _num(v)
