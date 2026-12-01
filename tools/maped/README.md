maped
=====

A level editor: load a [Tiled](https://www.mapeditor.org/) map, add enemies
made with `tools/enemyed` (their XML), put them in the level, and try it. In
the simulation a player runs and jumps about, and each enemy runs its
compiled scripts in the virtual slurm16, as the game will.

    python3 maped.py [level.tmx] [enemy.xml ...]

Needs Python 3 with Tk and Pillow. Enemies whose XML has no machine code are
compiled when they're loaded (that needs the clang slurm16 toolchain).

Editing
-------

| Tool | |
|------|-|
| Select (S) | click an enemy to choose it, drag to move it; Delete or right click takes it away |
| Enemy (E) | click to put the enemy chosen on the left, its feet where you click |
| Player start (P) | where the player starts |
| Solid tiles (T) | click a tile to make it, and every tile like it, solid or open |

Snap puts feet on tile tops and x on half tiles. Tiles > Guess the solid
tiles is a start: a tile is solid where at least half its pixels aren't sky
blue, dark or see-through (JPTA's rule for sky and caves); then click the
ones it got wrong. Show solid shows them in red.

Enemies are drawn as they'll start (their `setup()` is run to see which
animation). Reload (F5) reads the XMLs again, after changing them in enemyed.

Simulating
----------

Simulate (F8): the arrows move the player, Up (or Space, Z, W) jumps. Landing
on an enemy hits it (`ENEMYED_HIT`) and bounces the player; touching one
otherwise hurts. Clicking an enemy hits it too. F7 pauses, F9 starts again,
Esc stops. The status line counts the virtual slurm16's instructions each
frame. "Enemies sleep off screen" stops those away from the view, as JPTA
does. Simulate > Player sprite gives the player a `.spr` to look like.

Each enemy is run as `include/enemyed.h` says, by `tools/enemyed/enemyhost.py`
(which enemyed's preview uses too): the inputs, `loop()`, stopping at solid
tiles, the flags, the animation. The map's sides are walls; above and below
it is open, and what falls out of the bottom is gone.

What's saved
------------

All in Tiled's own terms, so Tiled still opens the map, and `tmx2bg.py` (which
reads only the tile layers and the tile set's image) doesn't see it:

* an object layer called `enemies` in the `.tmx`: a point object of class
  `enemy` for each, at its feet, with a file property `enemy` (its XML,
  relative to the map); and one of class `player`.
* a map property `gravity` (int, 1/16 pixels a frame per frame).
* a bool property `solid` on each solid tile, in the tile set (the `.tsx`,
  or the map for an embedded one). A tile layer called `collision` or
  `solid`, if the map has one, says what's solid instead.

File > Export C header writes the level's enemies for `enemyvm`: each kind's
`struct enemyvm_prog`, and `level_enemies[]`, where each starts (1/16
pixels), with `LEVEL_GRAVITY` and `LEVEL_PLAYER_X/Y`.

Maps can be orthogonal, CSV or base64 (zlib, gzip) layers, any number of
tile sets with one image each, flipped tiles; not infinite.

Files
-----

| File | |
|------|-|
| `maped.py` | the editor and the simulation |
| `tmxmap.py` | Tiled maps: loading, drawing, solid tiles, the enemies, saving |
