/* A pointer to outside the enemy's memory */
void setup(struct enemyed* s)
{
	s->vx = 1;
}

void loop(struct enemyed* s, uint16_t gravity)
{
	s->x += s->vx;
	if (s->ticks == 2)
		s[30].x = 5;
}
