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

The enemies and power ups, and where John starts, are objects in its
`actors` layer, their type one of `john`, `coin`, `heart`, `star`,
`wombat`, `flyer` or `bird`; a flyer or a bird flies back and forth across
its object's width. At most ten can be in any 16x16 tiles of the map.

`make` builds them all into `build/jpta.bin`, with the applets in flash after
the asset bundle. Run it in the emulator (from the `slurmemu-ng` directory):

    build/slurmemu-ng ../games_n_demos/bootloader/build/bootloader.bin \
        ../games_n_demos/JPTA/build/jpta.bin ../games_n_demos/JPTA/build/jpta.elf
