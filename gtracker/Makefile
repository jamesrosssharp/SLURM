CC      ?= cc
CFLAGS  ?= -O2 -g
CFLAGS  += -std=gnu11 -Wall -Wno-missing-braces -Wno-unused-variable
LDLIBS  = -lasound -lncursesw -lpthread -lm

gtracker: gtracker.o synth.o
	$(CC) $(LDFLAGS) -o $@ $^ $(LDLIBS)

gtracker.o: gtracker.c synth.h
synth.o: synth.c synth.h ../games_n_demos/Captor/assets/songs/PATCH.H

clean:
	rm -f gtracker *.o

.PHONY: clean
