/*
 * enemyvm.c: a virtual slurm16, to run enemy scripts (include/enemyvm.h).
 *
 * The instructions do what they do in the HDL (src/slurm16_cpu_*.v), flag
 * quirks and all, as clang/tools/slurm16-sim does; tools/enemyed/slurmvm.py
 * is the same thing in Python, for the editor. It builds for slurm16 (the
 * games) and for the host (tools/enemyed/test).
 */

#include "enemyed.h"
#include "enemyvm.h"

uint16_t enemyvm_pc;
uint16_t enemyvm_addr;
uint16_t enemyvm_insns;
void (*enemyvm_out)(uint16_t port, uint16_t value);

void enemyvm_init(const struct enemyvm_prog* p, uint16_t* ram)
{
	uint16_t i;
	for (i = 0; i < p->ram_size / 2; i++)
		ram[i] = 0;
}

short enemyvm_setup(const struct enemyvm_prog* p, uint16_t* ram)
{
	return enemyvm_call(p, ram, p->setup, ENEMYED_VADDR, 0);
}

short enemyvm_loop(const struct enemyvm_prog* p, uint16_t* ram, uint16_t gravity)
{
	return enemyvm_call(p, ram, p->loop, ENEMYED_VADDR, gravity);
}

static short cond(unsigned c, uint16_t z, uint16_t cf, uint16_t s, uint16_t v)
{
	switch (c)
	{
	case 0: return z;
	case 1: return !z;
	case 2: return s;
	case 3: return !s;
	case 4: return cf;
	case 5: return !cf;
	case 6: return v;
	case 7: return !v;
	case 8: return s ^ v;
	case 9: return z | (s ^ v);
	case 10: return (s == v) & !z;
	case 11: return s == v;
	case 12: return cf | z;
	case 13: return !cf & !z;
	default: return 1;
	}
}

short enemyvm_call(const struct enemyvm_prog* p, uint16_t* ram, uint16_t addr, uint16_t a0, uint16_t a1)
{
	const uint16_t* code = p->code;
	const uint8_t* code8 = (const uint8_t*)p->code;
	uint8_t* ram8 = (uint8_t*)ram;
	uint16_t code_size = p->code_size, ram_size = p->ram_size;
	uint16_t r[16];
	uint16_t pc = addr, at = addr, imm = 0, n;
	uint16_t fz = 0, fc = 0, fs = 0, fv = 0;
	short err = ENEMYVM_OK;
	short i;

	for (i = 0; i < 16; i++)
		r[i] = 0;
	r[4] = a0;
	r[5] = a1;
	r[13] = ENEMYVM_RAM + ram_size;
	r[15] = ENEMYVM_RETURN;
	enemyvm_addr = 0;

	for (n = 0; ; n++)
	{
		uint16_t ins, imm16, ea, o, A, B, out;
		unsigned op, cls, rd, rs, ri, dst;

		if (pc == ENEMYVM_RETURN)
			break;
		at = pc;
		if (n >= ENEMYVM_MAX_INSNS)
		{
			err = ENEMYVM_TOO_LONG;
			break;
		}
		if (pc >= code_size)
		{
			err = ENEMYVM_BAD_ADDR;
			enemyvm_addr = pc;
			break;
		}
		ins = code[pc >> 1];
		pc += 2;
		imm16 = (uint16_t)(imm << 4) | (ins & 15);
		cls = ins >> 12;
		ri = (ins >> 8) & 15;
		rd = (ins >> 4) & 15;
		rs = ins & 15;

		switch (cls)
		{
		case 0x0:
			switch (ri)
			{
			case 0x0:		/* nop: keeps imm */
				continue;
			case 0x1:
				if (ins & 1)	/* iret */
					goto bad_insn;
				pc = r[15];	/* ret */
				break;
			case 0x2:		/* stix */
				r[rs] = (uint16_t)(imm << 4) | (fv << 3) | (fs << 2) | (fc << 1) | fz;
				break;
			case 0x3:		/* rsix */
				break;
			case 0x4:		/* one register ALU op */
				op = 16 + rd;
				A = B = r[rs];
				dst = (op <= 22 || op == 29) ? rs : 0;
				goto alu;
			default:		/* sti / cli, sleep, ... */
				goto bad_insn;
			}
			break;
		case 0x1:			/* imm */
			imm = ins & 0xfff;
			continue;
		case 0x2:
		case 0x3:
			op = ri;
			A = r[rd];
			B = cls == 2 ? r[rs] : imm16;
			dst = (op == 12 || op == 13) ? 0 : rd;
			goto alu;
		case 0x4:			/* branches */
			if (cond(ri, fz, fc, fs, fv))
			{
				uint16_t target = r[rd] + imm16;
				if (ri == 15)
					r[15] = pc;
				pc = target;
			}
			break;
		case 0x5:			/* conditional move */
			if (cond(ri, fz, fc, fs, fv))
				r[rd] = r[rs];
			break;
		case 0x9:			/* three register conditional ALU op */
			op = imm & 15;
			if (!cond((imm >> 4) & 15, fz, fc, fs, fv))
				break;
			A = r[rd];
			B = r[rs];
			dst = (op == 12 || op == 13) ? 0 : ri;
			goto alu;
		case 0x8:			/* ldbsx */
		case 0xa:			/* ldb */
			ea = r[ri] + imm16;
			o = ea - ENEMYVM_RAM;
			if (ea < code_size)
				out = code8[ea];
			else if (o < ram_size)
				out = ram8[o];
			else
			{
				enemyvm_addr = ea;
				goto bad_addr;
			}
			r[rd] = cls == 0x8 ? (uint16_t)(int16_t)(int8_t)out : out;
			break;
		case 0xc:			/* ld */
			ea = (r[ri] + imm16) & ~1u;
			o = ea - ENEMYVM_RAM;
			if (ea < code_size)
				r[rd] = code[ea >> 1];
			else if (o < ram_size)
				r[rd] = ram[o >> 1];
			else
			{
				enemyvm_addr = ea;
				goto bad_addr;
			}
			break;
		case 0xb:			/* stb */
		case 0xd:			/* st */
			ea = r[ri] + imm16;
			if (cls == 0xd)
				ea &= ~1u;
			o = ea - ENEMYVM_RAM;
			if (o < ram_size)
			{
				if (cls == 0xd)
					ram[o >> 1] = r[rd];
				else
					ram8[o] = (uint8_t)r[rd];
			}
			else if (ea < code_size)
			{
				enemyvm_addr = ea;
				err = ENEMYVM_READ_ONLY;
				goto done;
			}
			else
			{
				enemyvm_addr = ea;
				goto bad_addr;
			}
			break;
		case 0xf:			/* out */
			if (enemyvm_out)
				enemyvm_out(r[ri] + imm16, r[rd]);
			break;
		default:			/* extended registers, upper bank, in */
			goto bad_insn;
		}
		goto next;

	alu:
		out = 0;
		switch (op)
		{
		case 0: out = B; break;
		case 1:
			out = A + B;
			fc = out < A;
			fv = (uint16_t)(~(A ^ B) & (B ^ out)) >> 15;
			goto zs;
		case 2: {
			uint16_t t = A + B;
			out = t + fc;
			fc = (t < A) | (out < t);
			fv = (uint16_t)(~(A ^ B) & (B ^ t)) >> 15;
			goto zs;
		}
		case 3:
		case 12: {
			uint16_t d = A - B;
			fc = A < B;
			fv = (uint16_t)((A ^ B) & ~(B ^ d)) >> 15;
			fz = d == 0;
			fs = d >> 15;
			out = op == 12 ? A : d;
			break;
		}
		case 4: {
			uint16_t d = A - B;
			out = d - fc;
			fc = (A < B) | (d < fc);
			fv = (uint16_t)((A ^ B) & ~(B ^ d)) >> 15;
			goto zs;
		}
		case 5: out = A & B; fc = 0; goto zs;
		case 6: out = A | B; fc = 0; goto zs;
		case 7:
			out = A ^ B;
			fc = 0;
			fs = (A | B) >> 15;	/* sic: the HDL's */
			fz = out == 0;
			break;
		case 8: out = (uint16_t)((unsigned)A * B); fc = 0; goto zs;
		case 9: out = (uint16_t)((uint32_t)((int32_t)(int16_t)A * (int16_t)B) >> 16); fc = 0; goto zs;
		case 10: out = (uint16_t)((B >> 4) | (B << 12)); break;
		case 11: out = (uint16_t)((B << 4) | (B >> 12)); break;
		case 13: out = A; fz = (A & B) == 0; break;
		case 14: out = (uint16_t)(((uint32_t)A * B) >> 16); fc = 0; goto zs;
		case 15: out = (uint16_t)((B >> 8) | (B << 8)); break;
		case 16: out = (uint16_t)((int16_t)B >> 1); fz = out == 0; break;
		case 17: out = B >> 1; fz = out == 0; break;
		case 18: out = (uint16_t)(B << 1); fz = out == 0; break;
		case 19: out = (uint16_t)(B << 1) | fc; fc = B >> 15; break;
		case 20: out = (B >> 1) | (uint16_t)(fc << 15); fc = B & 1; break;
		case 21: out = (uint16_t)((B << 1) | (B >> 15)); break;
		case 22: out = (uint16_t)((B >> 1) | (B << 15)); break;
		case 23: fc = 0; break;
		case 24: fc = 1; break;
		case 25: fz = 0; break;
		case 26: fz = 1; break;
		case 27: fs = 0; break;
		case 28: fs = 1; break;
		case 29: out = (fv << 3) | (fs << 2) | (fc << 1) | fz; break;
		case 30:
			fc = (B >> 1) & 1;
			fs = (B >> 2) & 1;
			fz = B & 1;
			fv = (B >> 3) & 1;
			break;
		}
		goto store;
	zs:
		fz = out == 0;
		fs = out >> 15;
	store:
		r[dst] = out;

	next:
		r[0] = 0;
		imm = 0;
	}
	goto done;

bad_insn:
	err = ENEMYVM_BAD_INSN;
	goto done;
bad_addr:
	err = ENEMYVM_BAD_ADDR;
done:
	enemyvm_pc = at;
	enemyvm_insns = n;
	return err;
}
