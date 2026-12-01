/* Writing an initialised static: they're in the program, which is read only */
static int16_t speed = 5;

void setup(struct enemyed* s)
{
	s->vx = speed;
}

void loop(struct enemyed* s, uint16_t gravity)
{
	s->x += s->vx;
	if (s->ticks == 3)
		speed = s->x;
}
