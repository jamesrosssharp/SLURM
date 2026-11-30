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
Between screens the picture fades out to black or white (at random) and the
music with it. The title screen plays SNG1, the Magnus screen SNG3 and the
game SNG13; losing the last plane plays SNG6, then the title comes back.

Music
-----

The songs are the G-tracker songs in `assets/songs` (`SNGn.SNG`, the
tracker's own format), played by a software FM synthesiser modelled on the
OPL2 (Adlib) chip that the tracker played them on, with the same
instruments: the General MIDI bank in `assets/songs/PATCH.H` (the Allegro
library's OPL2 patches, 128 programs and 47 drums). `assets/fmsongs.py`
copies the bank into `assets/songs.h` and turns each song into a stream of
key ons and waits: tracks 0 - 8 play on the synthesiser's 9 voices, at the
tracker's pitches and tempo, as its player did. The streams go at the end
of the asset bundle in flash, and `music_play()` (`src/sound.h`) loads one
into memory and starts it.

The audio core plays a 512 sample buffer at 24.4 kHz and interrupts at each
half. The interrupt (`src/fm.asm`) runs the song and the envelopes
(`src/sound.c`), then renders 256 samples of each voice that is sounding.
A voice is two operators, as on the chip: a modulator with feedback and a
carrier, in series (FM) or in parallel (additive), each with one of the
chip's four waveforms, a frequency multiple, a total level with key
scaling, an attack-decay-sustain-release envelope (held at the sustain
level, or percussive), and tremolo and vibrato. `sound.c` reads all of it
from a patch's register values at the key on. A tenth voice plays the sound
effects (`sfx_play()`), out of the music's way: firing plays the bank's
gunshot, and an enemy blowing up a deep rumble of noise (random values a
few hundred times a second, smoothed) with the gunshot's envelope. A shot
does not cut an explosion short. The rendering takes up to about a quarter of the CPU with all the
voices playing.

Building
--------

`make` builds `build/captor.bin` (the flash image). `assets/gen-assets.py`
makes the sprite sheet, tile set, map, story pictures, songs and the
generated headers from the images, the Tiled map and the songs in
`assets/` (it needs Python 3 and Pillow).
