maped
=====

A level editor: load a [Tiled](https://www.mapeditor.org/) map, add enemies
made with `tools/enemyed` (their XML), put them in the level, and try it. In
the simulation a player runs and jumps about, and each enemy runs its
compiled scripts in the virtual slurm16, as the game will.

    python3 maped.py [level.tmx] [enemy.xml ...]

Needs Python 3 with PySide6 and Pillow (`pip install PySide6 Pillow`).
Enemies whose XML has no machine code are compiled when they're loaded (that
needs the clang slurm16 toolchain).

The map is drawn a chunk of tiles at a time, only where it's in view, so big
maps (JPTA's level is 1024x256 tiles) open and scroll as fast as small ones.

Editing
-------

| Tool | |
|------|-|
| Select (S) | click something to choose it, drag to move it; Delete or right click takes it away |
| Put (E) | click to put what's chosen on the left: an enemy (its feet where you click), or another of a kind of object the map has (a coin, a spike...) |
| Player start (P) | where the player starts |
| Solid tiles (T) | click (or drag) to make a 4x4 block of a tile, and of every tile like it, solid or open; Shift+click picks the tile |

Snap puts feet on tile tops and x on half tiles, and other objects on the
tile grid. The middle button drags the map about, Ctrl and the wheel zooms,
Shift and the wheel scrolls across. Home goes to the player start. The list
on the left has everything in the level; the filter finds kinds of thing.

Enemies are drawn as they'll start (their `setup()` is run to see which
animation). View > Show enemies' boxes shows the boxes of enemies that are
box objects. Reload (F5) reads the XMLs again, after changing them in enemyed.

Show solid (Ctrl+L) shows what's solid in red, as the simulation has it.

Each tile is solid or open in 4x4 blocks (4x4 pixels of a 16x16 tile). The
Solid tiles panel (View > Solid tiles; it opens with the Solid tiles tool)
shows the whole tile set with each tile's solid blocks, and the tile picked
(click it there, or Shift+click it in the map) large, to click or drag over
its blocks. Open and Solid make the whole tile so; Reset puts it back to
what tileclass.py (or its solid property) says. A change is to the tile, so
to every cell of the map that has it. Tiles with blocks of their own have a
yellow corner.

For a map whose solid tiles are its own (no tileclass.py), Tiles > Guess the
solid tiles is a start: a tile is solid where at least half its pixels
aren't sky blue, dark or see-through (JPTA's rule for sky and caves); then
fix the ones it got wrong.

Simulating
----------

Simulate (F8): the arrows move the player, Up (or Space, Z, W) jumps. Landing
on an enemy hits it (`ENEMYED_HIT`) and bounces the player; touching one
otherwise hurts. Clicking an enemy hits it too. F7 pauses, F9 starts again,
Esc stops. The status line counts the virtual slurm16's instructions each
frame. "Enemies sleep off screen" (on at first) stops those away from the
view, as JPTA does. Simulate > Player sprite gives the player a `.spr` to look
like.

Each enemy is run as `include/enemyed.h` says, by `tools/enemyed/enemyhost.py`
(which enemyed's preview uses too): the inputs, `loop()`, stopping at solids,
the flags, the animation. The map's sides are walls; above and below it is
open, and what falls out of the bottom is gone.

The map
-------

All in Tiled's own terms, so Tiled still opens the map (`tmxmap.py`):

* The objects, in any object layer:
  * the player start: type (or class) `player` or `john`
  * an enemy: its type the name of an XML in the map's `enemies` folder
    (JPTA's way: type `wombat` is `enemies/wombat.xml`), or class `enemy`
    with a file property `enemy`, its XML (maped's own way, for an enemy
    that isn't in the map's `enemies` folder)
  * anything else is kept as it is, and shown as a box with its type
    (JPTA's coins, hearts, stars and spikes)

  An enemy's feet are a point object's point, or the middle of the bottom of
  a box object. New enemies are put the way the map's are.
* a map property `gravity` (int, 1/16 pixels a frame per frame).
* What's solid: a tile layer called `collision` or `solid` if the map has
  one (a cell is solid where it has a tile; change it in Tiled). Otherwise
  each tile's solid 4x4 blocks, the first of:
  * an int property `solid_mask` on the tile, in the tile set (the `.tsx`,
    or the map for an embedded one): bit `by * 4 + bx` for the block `bx`
    across and `by` down. The Solid tiles tool and panel write it.
  * a `tileclass.py` beside the tile set's image, with `solid_mask(image,
    tile)`: from the tile's pixels, as JPTA's game has them. JPTA's
    gen-assets.py and genmap.py take a tile's `solid_mask` property first
    too (`tileclass.mask_overrides()`), so the game is as maped shows it.
  * a bool property `solid` on the tile: all of it solid

  A tile's `solid_mask` is only kept where it differs from what the others
  say.

Saving changes only what was changed: the object layers that were edited,
the map's start tag and properties when the objects' ids or the gravity
changed, and a `.tsx` whose solid tiles changed. The rest of the file stays as
it was, so a save makes a small diff.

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
| `tmxmap.py` | Tiled maps: loading, what's solid, the objects, saving |
