/* The editor's starter: walks, turns at walls, falls, goes when hit */
#define SPEED	8

void setup(struct enemyed* s)
{
	s->vx = SPEED;
	s->health = 1;
	s->anim = ENEMYED_WALK + ENEMYED_RIGHT;
}

void loop(struct enemyed* s, uint16_t gravity)
{
	if (s->flags & ENEMYED_WALL_LEFT)
		s->vx = SPEED;
	else if (s->flags & ENEMYED_WALL_RIGHT)
		s->vx = -SPEED;
	else if (s->vx == 0)
		s->vx = SPEED;

	if ((s->flags & ENEMYED_HIT) && s->ticks > 30)
		s->state = ENEMYED_GONE;

	s->vy += gravity;
	s->x += s->vx;
	s->y += s->vy;
	s->anim = ENEMYED_WALK + (s->vx < 0 ? ENEMYED_LEFT : ENEMYED_RIGHT);
}
