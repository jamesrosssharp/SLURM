/* Exercises the instructions and their flags: 16/32/64 bit, signed and
 * unsigned, division, shifts, jump tables, bytes, memcpy, recursion */
static int16_t acc[4];
static int32_t big;
static uint64_t huge;
static int8_t bytes[6];

static int16_t fib(int16_t n)
{
	return n < 2 ? n : fib(n - 1) + fib(n - 2);
}

static int16_t pick(int16_t v)
{
	switch (v & 7)		/* a jump table */
	{
	case 0: return 11;
	case 1: return -3;
	case 2: return v * 3;
	case 3: return v / 3;
	case 4: return -v;
	case 5: return v ^ 0x55;
	case 6: return v >> 2;
	default: return 1234;
	}
}

void setup(struct enemyed* s)
{
	big = 100000;
	huge = 0x123456789ull;
	s->vars[7] = fib(10);
}

void loop(struct enemyed* s, uint16_t gravity)
{
	int16_t t = s->ticks, i;
	uint16_t u = (uint16_t)(t * 2731u + 17);
	int16_t v = (int16_t)(u ^ 0xa5a5);
	struct { int16_t a, b, c; } p = { t, -t, (int16_t)u }, q;

	acc[0] += v / (t + 1) - v % 7;
	acc[1] ^= (int16_t)((uint16_t)u >> (t & 15)) + (v << (t & 7)) + (v >> (t % 9));
	acc[2] = (u > 30000u) + (v > 1000) * 2 + (v < -1000) * 4 + (u < (uint16_t)v) * 8;
	acc[3] = pick(v) + pick(t) + pick(-t);
	big = big * 3 / 2 + v - (int32_t)u * t;
	big ^= big >> 7;
	huge = huge * 6364136223846793005ull + 1442695040888963407ull;
	for (i = 0; i < 6; i++)
		bytes[i] = (int8_t)(bytes[(i + 1) % 6] + v + i * 37);
	memcpy(&q, &p, sizeof q);

	s->vars[0] = acc[0];
	s->vars[1] = acc[1];
	s->vars[2] = acc[2];
	s->vars[3] = acc[3];
	s->vars[4] = (int16_t)big ^ (int16_t)(big >> 16);
	s->vars[5] = (int16_t)(huge >> 48) + (int16_t)(huge >> 20);
	s->vars[6] = bytes[0] * 256 + (uint8_t)bytes[3] + q.c - q.b;
	s->health = (int16_t)((int32_t)v * (int32_t)u >> 12);
	s->state = (int16_t)(((uint32_t)u * 40503u) >> 16);
	s->vx = (int16_t)(s->vx + gravity) % 31;
	enemyed_trace(acc[1]);
}
