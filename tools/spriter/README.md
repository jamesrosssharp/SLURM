spriter
=======

A sprite editor for the .spr sprites of "John and Pete's taxcellent
adventure", after the DOS one in Mouldy/jh2/se (main.c), with painting added.

    python3 spriter.py [sprite.spr]

Needs Python 3 with Tk and Pillow. Reads and writes the same SPRT format, byte
for byte (sprfile.py). The palette is FRUIT.PCX if there's one beside or above
the sprite, as the old editor used; Palette > Load takes a PCX, PNG, GIF or .pal.

As in the old editor: 20 animations (walk, jump, duck, shoot, hurt, die, wake,
turn, still, spec1; right and left) of up to 10 frames; frames up to 128x128
with ticks, x/y inc and gun position; loop on/start/end; resize, move, flip,
"set all from 1st"; load a frame from a PCX.

Added: pencil, line, rect, box, flood fill, picker and a gun tool (click to put
the gun); undo/redo; onion skin; an animation preview that plays at the old
editor's speed (a tick is 20 ms, a frame shows for ticks + 1) and follows the
loop; insert/delete/copy/paste frames; mirror an animation into the other
direction (flips frames, gun x and x inc); frames from a sheet of equal cells
(e.g. scratch/ObeJohnSprites.png, 60x106 cells); PNG export of a frame, an
animation strip or the whole sprite.

Keys: P L R B F I G tools, X swap colours, left/right frame, PgUp/PgDn
animation, Shift+arrows move the picture, H/V flip, + - zoom (or Ctrl+wheel),
# grid, O onion skin, Space play, Insert add frame, Delete clear,
Ctrl+Z/Y undo/redo, Ctrl+C/V copy/paste frame, Ctrl+N/O/S new/open/save.
