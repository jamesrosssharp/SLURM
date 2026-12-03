NAME = jpta

BUNDLE     = assets/bundle.bin
EXTRA_DEPS = assets/level.h assets/john.h assets/kakadu.h assets/title.h assets/song.h assets/crawl.h

include ../game.mk

# Small rather than fast: the program's memory is nearly full (and its stack
# grows down into what's left), and the crawl's drawing is in crawl.asm
build/crawl.o: CFLAGS += -Os
build/actors.o: CFLAGS += -Os

ASSETS_SRC = assets/level1.tmx assets/tiles1.tsx assets/tiles1.png assets/sprites/john_right_walk_still_sheet.xml assets/sprites/john_right_jump_duck_turn_sheet.xml assets/sprites/john.xml assets/sprites/kakadu_sheet.xml assets/sprites/wombat.xml assets/sprites/poo.xml assets/sprites/cockatoo.xml assets/sprites/coin.xml assets/sprites/numbers.xml assets/sprites/health-up.xml assets/sprites/star.xml assets/sprites/bullet2.xml assets/sprites/title_sheet.xml assets/sprites/chain.xml assets/sprites/JohnBoxer.xml assets/sprites/PeteBoxer.xml assets/sprites/title.spr assets/sprites/FRUIT.PCX assets/INTRO.IT assets/Font.png

assets/bundle.bin assets/level.h assets/john.h assets/kakadu.h assets/title.h assets/song.h assets/crawl.h: $(ASSETS_SRC) assets/gen-assets.py assets/tmx2bg.py assets/it2stream.py ../../tools/spriter/sheet.py ../../tools/spriter/sprfile.py
	cd assets; python3 gen-assets.py
