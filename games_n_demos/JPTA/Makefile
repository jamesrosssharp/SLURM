# JPTA: a resident program (src/) and the applets it loads (src/applets/),
# see src/applet.h.
#
#   build/jpta.bin           the flash image: the resident program at 0 (the
#                            boot loader copies it to 0x200), the asset
#                            bundle at 65024 bytes, then an applet a slot
#                            (APPLET_SLOT bytes) from the first slot after it
#   build/jpta.elf           the resident program
#   build/exports.ld         what it gives the applets (src/exports.asm)
#   build/<applet>/<applet>.elf, .bin
#
# Each applet is the sources in its folder, with screen.c and header.asm
# (src/applets) and the clang runtime routines it uses. The Kakadu level
# also has common/enemyvm, to run its enemies' scripts (assets/enemies,
# made with tools/enemyed). Middle Australia (level 2, the middle applet)
# is the Kakadu level's code again, built with level 2's map.

GAMES_DIR := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))..
include $(GAMES_DIR)/../common/clang.mk

NAME      = jpta
# The level's map (assets/): make LEVEL=level1.tmx for another one (after
# touching it, to build the assets again)
LEVEL    ?= level1_3.tmx
BUILD_DIR = build
TARGET    = $(BUILD_DIR)/$(NAME).bin
BUNDLE    = assets/bundle.bin
ASSET_H   = assets/level.h assets/john.h assets/kakadu.h assets/enemies.h assets/title.h assets/song.h assets/crawl.h assets/ranger.h assets/gameover.h assets/tally.h assets/level2.h assets/suburb.h assets/kakadu2.h assets/enemies2.h assets/tally2.h assets/explain.h assets/won.h

# In the order of their slots: APPLET_CRAWL, ... in src/applet.h
APPLETS = crawl title kakadu ranger gameover tally middle suburb tally2 explain won

# Must match src/applet.h
BUNDLE_OFFSET = 65024
APPLET_SLOT   = 32768
APPLET_SIZE   = 23296

# make DEMO=1 BUILD_DIR=build-demo: a build that shows the screens after
# the game (the explain and won applets) over and over, without playing it
ifdef DEMO
CFLAGS += -DJPTA_DEMO
endif

CFLAGS += -I$(GAMES_DIR)/../include -I$(GAMES_DIR)/include -Isrc -Iassets -I$(BUILD_DIR)

APPLET_FLASH_H = $(BUILD_DIR)/applet_flash.h
HEADERS = $(wildcard src/*.h) $(APPLET_FLASH_H)

# Small rather than fast where speed doesn't matter (the crawl's drawing is
# in crawl.asm, the music's mixing in music.asm)
SMALL = crawl/crawl.o kakadu/actors.o kakadu/kakadu.o
$(BUILD_DIR)/music.o: CFLAGS += -Os

all: $(TARGET)

# Where the applets go in flash: the first whole slot after the bundle
$(APPLET_FLASH_H): $(BUNDLE)
	mkdir -p $(BUILD_DIR)
	size=$$(stat -c %s $(BUNDLE)); \
	echo "#define APPLET_FLASH_OFFSET $$((($(BUNDLE_OFFSET) + size + $(APPLET_SLOT) - 1) / $(APPLET_SLOT) * $(APPLET_SLOT)))UL" > $@

#
# The resident program
#

RES_C   = $(wildcard src/*.c)
RES_ASM = $(wildcard src/*.asm)
RES_OBJ = $(patsubst src/%.c,$(BUILD_DIR)/%.o,$(RES_C)) \
          $(patsubst src/%.asm,$(BUILD_DIR)/%.asmo,$(RES_ASM))
RES_ELF = $(BUILD_DIR)/$(NAME).elf
RES_BIN = $(BUILD_DIR)/$(NAME)_app.bin
EXPORTS = $(BUILD_DIR)/exports.ld

$(BUILD_DIR)/%.o: src/%.c $(HEADERS) $(ASSET_H)
	mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -c -o $@ $<

$(BUILD_DIR)/%.asmo: src/%.asm
	mkdir -p $(dir $@)
	$(AS) -o $@ $< > $@.log || { cat $@.log; exit 1; }

# top.asm first: its vectors go at 0x200
$(RES_ELF): $(RES_OBJ) src/resident.ld
	$(LD) -s src/resident.ld -o $@ $(BUILD_DIR)/top.asmo $(filter-out $(BUILD_DIR)/top.asmo,$(RES_OBJ)) \
		$(CLANG_RT_OBJS) > $(BUILD_DIR)/link.log || { cat $(BUILD_DIR)/link.log; exit 1; }

$(RES_BIN): $(RES_ELF)
	$(OBJCOPY) $< $@

$(EXPORTS): src/exports.asm $(RES_ELF) tools/exports.py
	python3 tools/exports.py src/exports.asm $(RES_ELF) $@

#
# The applets
#

APPLET_COMMON = $(BUILD_DIR)/applets/header.asmo $(BUILD_DIR)/applets/screen.o

$(BUILD_DIR)/applets/%.o: src/applets/%.c $(HEADERS) $(ASSET_H)
	mkdir -p $(dir $@)
	$(CC) $(CFLAGS) $(if $(filter $*.o,$(SMALL)),-Os) -c -o $@ $<

$(BUILD_DIR)/applets/%.asmo: src/applets/%.asm src/applet.h
	mkdir -p $(dir $@)
	$(AS) -o $@ $< > $@.log || { cat $@.log; exit 1; }

$(BUILD_DIR)/applets/%.ld: $(EXPORTS) src/applets/applet.ld
	mkdir -p $(dir $@)
	cat $^ > $@

ENEMYVM_C = $(GAMES_DIR)/../common/enemyvm/enemyvm.c

# Small rather than fast: the Kakadu applet is nearly full
$(BUILD_DIR)/applets/kakadu/enemyvm.o: $(ENEMYVM_C) $(GAMES_DIR)/../include/enemyvm.h $(GAMES_DIR)/../include/enemyed.h
	mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -Os -c -o $@ $<

EXTRA_OBJ_kakadu = $(BUILD_DIR)/applets/kakadu/enemyvm.o

# Middle Australia: kakadu's sources with level 2's header (assets/level2.h,
# see src/jpta.h), into build/applets/middle, small as the Kakadu level's.
# Its map is 2048 tiles across, pixels 0-32767: the tests for past its right
# hand edge can't be true, which the compiler would say
SOURCES_middle   = kakadu
EXTRA_OBJ_middle = $(BUILD_DIR)/applets/kakadu/enemyvm.o

$(BUILD_DIR)/applets/middle/%.o: src/applets/kakadu/%.c $(HEADERS) $(ASSET_H)
	mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -Os -DLEVEL_HEADER='"level2.h"' -Wno-tautological-constant-out-of-range-compare -c -o $@ $<

# Middle Australia's tally screen: the tally's sources with its picture's
# header (assets/tally2.h, with tally.h's names)
SOURCES_tally2 = tally

$(BUILD_DIR)/applets/tally2/%.o: src/applets/tally/%.c $(HEADERS) $(ASSET_H)
	mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -DTALLY_HEADER='"tally2.h"' -c -o $@ $<

# An applet's objects: its sources' folder's (its own, or SOURCES_<applet>),
# and any others it has
applet_src = $(or $(SOURCES_$(1)),$(1))
applet_obj = $(patsubst src/applets/$(call applet_src,$(1))/%.c,$(BUILD_DIR)/applets/$(1)/%.o,$(wildcard src/applets/$(call applet_src,$(1))/*.c)) \
             $(patsubst src/applets/$(call applet_src,$(1))/%.asm,$(BUILD_DIR)/applets/$(1)/%.asmo,$(wildcard src/applets/$(call applet_src,$(1))/*.asm)) \
             $(EXTRA_OBJ_$(1))

define applet_rules
$(BUILD_DIR)/applets/$(1).elf: $(APPLET_COMMON) $(call applet_obj,$(1)) $(BUILD_DIR)/applets/$(1).ld
	$$(LD) -s $(BUILD_DIR)/applets/$(1).ld -o $$@ $(APPLET_COMMON) $(call applet_obj,$(1)) \
		$$(CLANG_RT_OBJS) > $(BUILD_DIR)/applets/$(1).log || { cat $(BUILD_DIR)/applets/$(1).log; exit 1; }

$(BUILD_DIR)/applets/$(1).bin: $(BUILD_DIR)/applets/$(1).elf
	$$(OBJCOPY) $$< $$@
endef

$(foreach a,$(APPLETS),$(eval $(call applet_rules,$(a))))

APPLET_BINS = $(foreach a,$(APPLETS),$(BUILD_DIR)/applets/$(a).bin)

#
# The flash image
#

# The image ends with the last applet: an applet's image has its bss in it,
# as zeros, and the loader copies the rest of its memory from past the end
# of the image, which nothing reads.
$(TARGET): $(RES_BIN) $(BUNDLE) $(APPLET_BINS) $(APPLET_FLASH_H)
	@for a in $(APPLET_BINS); do \
		if [ $$(stat -c %s $$a) -gt $(APPLET_SIZE) ]; then echo "$$a is more than $(APPLET_SIZE) bytes"; exit 1; fi; done
	dd if=/dev/zero of=$@ bs=1M count=3 status=none
	dd if=$(RES_BIN) of=$@ conv=notrunc status=none
	dd if=$(BUNDLE) of=$@ bs=$(BUNDLE_OFFSET) seek=1 conv=notrunc status=none
	first=$$(sed -n 's/.*APPLET_FLASH_OFFSET \([0-9]*\)UL/\1/p' $(APPLET_FLASH_H)); \
	n=0; for a in $(APPLET_BINS); do \
		dd if=$$a of=$@ bs=$(APPLET_SLOT) seek=$$((first / $(APPLET_SLOT) + n)) conv=notrunc status=none; \
		n=$$((n + 1)); done; \
	truncate -s $$((first + (n - 1) * $(APPLET_SLOT) + $$(stat -c %s $(lastword $(APPLET_BINS))))) $@
	@grep "ram offset" $(BUILD_DIR)/link.log
	@for a in $(APPLETS); do echo "$$a: $$(grep 'applet offset' $(BUILD_DIR)/applets/$$a.log)"; done

ASSETS_SRC = assets/$(LEVEL) assets/tiles1.tsx assets/tiles1.png assets/sprites/john_right_walk_still_sheet.xml assets/sprites/john_right_jump_duck_turn_sheet.xml assets/sprites/john.xml assets/sprites/kakadu_sheet.xml assets/sprites/wombat.xml assets/sprites/poo.xml assets/sprites/cockatoo.xml assets/sprites/coin.xml assets/sprites/numbers.xml assets/sprites/health-up.xml assets/sprites/star.xml assets/sprites/bullet2.xml assets/sprites/spike1.xml assets/sprites/title_sheet.xml assets/sprites/chain.xml assets/sprites/JohnBoxer.xml assets/sprites/PeteBoxer.xml assets/sprites/title.spr assets/sprites/FRUIT.PCX $(wildcard assets/enemies/*.xml) assets/INTRO.IT assets/JPTE_1.IT assets/Font.png assets/ranger.png assets/gameover.png assets/tally.png assets/tally2.png assets/level2.tmx assets/tiles2.tsx assets/tiles2.png assets/suburb.png assets/ozzy_squeeze.it assets/surf_squeeze.it assets/sprites/level2_sheet.xml assets/sprites/shopper.xml assets/sprites/drunk.spr assets/sprites/can.xml $(wildcard assets/enemies2/*.xml) assets/PleaseExplain.png assets/Won1.png

$(BUNDLE) $(ASSET_H): $(ASSETS_SRC) assets/gen-assets.py assets/sfx.py assets/tmx2bg.py assets/tileclass.py assets/it2stream.py ../../tools/spriter/sheet.py ../../tools/spriter/sprfile.py ../../tools/enemyed/enemyxml.py
	cd assets; LEVEL=$(LEVEL) python3 gen-assets.py

# Middle Australia's music: OZZY.IT in 8 channels
#assets/ozzy_squeeze.it: assets/OZZY.IT assets/squeeze-it.py assets/it2stream.py
#	cd assets; python3 squeeze-it.py OZZY.IT ozzy_squeeze.it 8
# then SURF.IT, the same way
#assets/surf_squeeze.it: assets/SURF.IT assets/squeeze-it.py assets/it2stream.py
#	cd assets; python3 squeeze-it.py SURF.IT surf_squeeze.it 8

clean:
	rm -rf $(BUILD_DIR)

dump: $(RES_ELF)
	$(OBJDUMP) $(RES_ELF)

.PHONY: all clean dump
.DELETE_ON_ERROR:
