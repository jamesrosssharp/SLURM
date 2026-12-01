/* Hops after the player: states, a sine table, statics, signed division */
enum { IDLE, HOP, HURT };

static const signed char wave[16] = { 0, 4, 7, 9, 10, 9, 7, 4, 0, -4, -7, -9, -10, -9, -7, -4 };
static int16_t hops;		/* zeroed: each enemy has its own */
static uint8_t seen[4];

static int16_t sign(int16_t v)
{
	return v < 0 ? -1 : v > 0;
}

void setup(struct enemyed* s)
{
	s->health = 3;
	s->vars[0] = s->x;
	hops = 0;
}

void loop(struct enemyed* s, uint16_t gravity)
{
	int16_t dx = s->player_x - s->x;

	if (s->flags & ENEMYED_HIT)
	{
		s->health--;
		s->state = HURT;
		s->vars[1] = 10;
		s->vy = -40;
	}
	switch (s->state)
	{
	case IDLE:
		s->vx = 0;
		if ((s->flags & ENEMYED_ON_GROUND) && dx / 64 != 0)
			s->state = HOP;
		break;
	case HOP:
		if (s->flags & ENEMYED_ON_GROUND)
		{
			s->vy = -48 + wave[hops & 15];
			s->vx = sign(dx) * (12 + dx % 5);
			hops++;
			seen[hops & 3] = (uint8_t)(dx >> 4);
		}
		break;
	case HURT:
		if (--s->vars[1] <= 0)
			s->state = s->health > 0 ? IDLE : ENEMYED_GONE;
		break;
	}
	s->vy += gravity;
	s->x += s->vx;
	s->y += s->vy;
	s->vars[2] = hops;
	s->vars[3] = seen[1] + seen[2] * 3 - seen[3];
	s->vars[4] = s->x / 7 - s->y % 13;
	s->anim = (s->state == HURT ? ENEMYED_HURT : ENEMYED_JUMP) + (dx < 0 ? ENEMYED_LEFT : 0);
}
