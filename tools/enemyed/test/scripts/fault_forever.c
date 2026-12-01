/* A loop that never ends is stopped */
void setup(struct enemyed* s)
{
	s->vx = 1;
}

void loop(struct enemyed* s, uint16_t gravity)
{
	if (s->ticks > 4)
		for (;;)
			s->vars[0]++;
	s->x += s->vx;
}
