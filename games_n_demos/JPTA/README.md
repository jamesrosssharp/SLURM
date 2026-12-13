John and Pete's taxcellent adventure
====================================

In the year 1999, John Howard, the prime minister of Australia must liberate his 
countrymen from the tyranny of hidden sales taxes with his 10% GST ray. His treasurer,
Peter Costello, may help him, too.

It opens, a long time ago in a galaxy far, far away, with the story crawling
away over the stars (`src/applets/crawl`); A or B skips to the title screen.

The program
-----------

There isn't room in memory for all of it at once, so it is a small resident
program and three applets, loaded one at a time into the same 22.75K bytes
(`src/applet.h`):

  - `src/`: the resident program: the loader (`loader.c`), the music player,
    the interrupt handlers and flash DMA. It loads and runs the crawl, then
    the title screen, then the Kakadu level. The music keeps playing while
    the next applet loads: `INTRO.IT` for the crawl and the title screen,
    and for the level, each of the tunes in `JPTE_1.IT` in turn, played
    twice then faded out.
  - `src/applets/crawl`, `title`, `ranger`, `kakadu`: an applet each
    (`ranger` is the Kakadu level's intro screen, `assets/ranger.png`,
    painted by `assets/paint-ranger.py`, its words added by
    `gen-assets.py`), linked with
    `screen.c` (sprites) and with what `src/exports.asm` lists from the
    resident program. Each one's `applet_main()` returns flags to the loader:
    `APPLET_PETE` from the title screen if Pete was chosen, and
    `APPLET_DIED` from the level when John is out of hearts (the loader
    then starts the level again).

The level
---------

`assets/level1.tmx` is 1024x256 tiles: hills and trees on the surface, and
fourteen bands of caves under it, joined by tunnels and ladders. It was made
by `assets/genmap.py`, which lays the terrain out and then tiles it the way
the first, smaller level (`assets/example.tmx`) is tiled, so that its edges
join up as the artist drew them. Open it in Tiled to change it, or make
another (`python3 genmap.py --seed N`, from `assets`).

The game is built with `assets/level1_3.tmx` unless `make
LEVEL=level1_2.tmx` (or another map) says otherwise, after touching the
map to build the assets again.

`assets/level1_2.tmx` is 512x128 tiles, made by `assets/genmap1_2.py`,
which tiles it the same way. John runs along the surface among cockatoos
and wombats until a wall of radioactive barrels stops him. A ladder takes
him down to a massive cavern of wombats and spikes, with ledges in it.
Ladders lead down from its floor to small caves with power ups, which go
nowhere. At the cavern's far end a ladder goes up to the surface past the
barrels, where there are more wombats. The map's `clear_x` property (500)
is where the stage is cleared: John runs off the screen on his own while
STAGE CLEARED flashes, and the game goes back to the title screen.

The enemies and power ups, and where John starts, are objects in its
`actors` layer, their type one of `john`, `coin`, `heart`, `star`, or the
name of an enemy in `assets/enemies` (`wombat`, `cockatoo`); an enemy's
feet are at the bottom middle of its object. At most ten can be in any
16x16 tiles of the map.

The enemies
-----------

Each enemy is an XML in `assets/enemies`, made with `tools/enemyed`: a
sprite and two C functions, `setup()` and `loop()`, compiled for slurm16.
`gen-assets.py` puts their compiled scripts in `assets/enemies.h` (as
`enemyxml.py --header` does), with their sprites' animations, whose frames
come from `assets/sprites/kakadu_sheet.xml` (an animation that isn't in the
sheet shows the walk; facing left is facing right mirrored, unless the
sprite's left frames are the right ones as they are). The level runs them
in a virtual slurm16 (`common/enemyvm`) as `include/enemyed.h` says, as
`tools/enemyed` and `tools/maped` do: the wombat walks and drops `poo.xml`
(its bullet) on John, the cockatoo flies at him. To change one, edit it in
enemyed, Compile -> XML, and `make`. A new enemy needs its sprite in the
sheet, and objects of its name in the map; at most 8 enemies and bullets
are out at once. A bullet's `setup()` sees `ENEMYED_FACING_LEFT` in its
flags if its shooter faced left (Middle Australia's drunk throws his can
that way).

Middle Australia's enemies are in `assets/enemies2`, their frames in
`assets/sprites/level2_sheet.xml`. The drunk and the shopper are too big
for both to be in memory at once, so they are in banks (`LEVEL_SPRITES` in
`gen-assets.py`): the same memory holds one or the other, and actors.c
copies in the other's frames when one of them comes and none of the first
are about. So keep drunks and shoppers more than a window (32 columns)
apart in the map: one that comes while the other kind is about waits
until they have gone.

John hits an enemy (`ENEMYED_HIT` in its next loop) by landing on it, with
his ray, or by touching it with a star; one that goes (`ENEMYED_GONE`) in
the loop it was hit in is beaten, for 100 points, and so is one that goes
with `ENEMYED_BEATEN`, as the drunk and the shopper do when their deaths
have played. In Middle Australia a beaten drunk throws out 5 coins and a
shopper 3 (`coins` in `LEVEL_SPRITES`, `gen-assets.py`): they bounce, and
lie where they land until John picks them up. Touching one costs him a
heart.

After the game over screen comes "Please explain?" (`src/applets/explain`,
`assets/PleaseExplain.png`), and after the last stage's tally, John and
Pete's karaoke (`src/applets/won`, `assets/Won1.png`): "I was made for tax
reform baby, ...", a line at a time, the words turning yellow under a
bouncing ball. Both pictures are in 30 colours, BloodLust's way: the 15
colours used most on one background layer, the next 15 on the other
(`PICTURES30` in `gen-assets.py`, with the lyrics and their beats).
`make DEMO=1 BUILD_DIR=build-demo` builds an image that shows only these two
screens, over and over.

`make` builds them all into `build/jpta.bin`, with the applets in flash after
the asset bundle. Run it in the emulator (from the `slurmemu-ng` directory):

    build/slurmemu-ng ../games_n_demos/bootloader/build/bootloader.bin \
        ../games_n_demos/JPTA/build/jpta.bin ../games_n_demos/JPTA/build/jpta.elf
