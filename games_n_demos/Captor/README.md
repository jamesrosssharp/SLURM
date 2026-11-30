Captor
======

A vertical scrolling shooter in the style of the old WWII arcade games, set
in a futuristic world where sewage is used to create energy. The evil
Trillionaire, Magnus Grasp'em, has kidnapped your sister and holds her
captive in his vast sewage treatment complex. You must set her free.

Fly up the sludge river through four stages of fighters, jets, bombers,
gunboats and gun emplacements, and sink Magnus's dreadnought at the end of
each one.

Controls
--------

* d-pad: fly
* A: fire
* B: evasive roll - you cannot be hit while rolling (three per plane)

Shoot down a whole silver formation of fighters and a worker escapes from the
works: pick him up for more guns and some energy. Enemy shots cost a quarter
of your energy, collisions half of it; a plane is lost when it runs out.

Press A on the title screen to start; left alone, the title runs a demo.
The title screen plays SNG1; left and right choose another song.

Music
-----

The songs are the MIDI files in `assets/songs`, played by a software FM
synthesiser. `assets/fmsongs.py` turns each one into a stream of key ons,
key offs and waits (allocating the synthesiser's 9 voices as it goes) and
picks an instrument (a "patch") for each note from its General MIDI program,
or its drum on channel 10; the patches are defined there too. The streams go
at the end of the asset bundle in flash, and `music_play()` (`src/sound.h`)
loads one into memory and starts it.

The audio core plays a 512 sample buffer at 24.4 kHz and interrupts at each
half. The interrupt (`src/fm.asm`) runs the song and the envelopes
(`src/sound.c`), then renders 256 samples of each voice that is sounding:
two sine operators, a modulator and a carrier, or for drums and cymbals a
noise generator. That takes up to about a quarter of the CPU with all 9
voices playing.

Building
--------

`make` builds `build/captor.bin` (the flash image). `assets/gen-assets.py`
makes the sprite sheet, tile set, map, story pictures, songs and the
generated headers from the images, the Tiled map and the MIDI files in
`assets/` (it needs Python 3 and Pillow).
