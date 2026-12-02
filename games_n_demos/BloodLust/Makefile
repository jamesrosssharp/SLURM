NAME = bloodlust

LEGACY_ASM = assets/assets.asm
BUNDLE     = assets/bundle.bin
EXTRA_DEPS = assets/frames.h assets/song.h assets/sounds.h assets/pictures.h

include ../game.mk

ASSETS_SRC = assets/sprites1.png assets/Tiles.png assets/Background.tmx assets/Background2.tmx \
	     assets/VGA-002.png assets/VGA-000.png assets/VGA-003.png

# gen-sprites.py builds sprites1.png (Sprites.png, cleaned up), sprites2.bin
# and frames.h; gen-assets.py builds the
# palettes and tile maps (assets.asm) and the bundle (sprites, tiles, sprites2,
# then the music and the intro's pictures, which stay in flash: pictures.h).
assets/frames.h assets/sprites1.png assets/sprites2.bin: assets/Sprites.png assets/gen-sprites.py
	cd assets; python3 gen-sprites.py

# s3m2stream.py turns the songs (DANCE.S3M for the title screens, BL_MOD.S3M
# for the game) into events and samples to stream from flash (song.bin,
# which gen-assets.py puts after the bundle) and their tables (song.h, and
# their names in sounds.h); the sound effects (sfx.py) go with the songs'
# samples.
SONGS = assets/DANCE.S3M assets/BL_MOD.S3M

assets/song.bin assets/song.h assets/sounds.h: $(SONGS) assets/s3m2stream.py assets/sfx.py
	cd assets; python3 s3m2stream.py song.bin song.h $(notdir $(SONGS))

assets/assets.asm assets/bundle.bin assets/pictures.h: $(ASSETS_SRC) assets/gen-assets.py assets/sprites2.bin assets/song.bin
	cd assets; python3 gen-assets.py
