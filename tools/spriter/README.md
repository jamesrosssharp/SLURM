spriter
=======

A sprite editor for the .spr sprites of "John and Pete's taxcellent
adventure", after the DOS one in Mouldy/jh2/se (main.c), with painting added.

    python3 spriter.py [sprite.spr]

Needs Python 3 with Tk and Pillow. Reads and writes the same SPRT format, byte
for byte (sprfile.py), and a newer XML sprite (File > Save as XML sprite):
the same sprite, with its palette in it and the editor's settings (zoom, grid,
onion skin, gun, colours, tool, the animation and frame being edited). An XML
sprite opens with its own palette; Save keeps the format the sprite has, and
Save as goes by the name's extension. Sprite sheets, enemyed and maped read
either kind. A .spr and its XML convert back and forth without a byte lost. The palette is FRUIT.PCX if there's one beside or above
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

Sprite sheets
-------------

Sheet > Sprite sheet… lays out frames of one or more sprites in a sheet as the
slurm16 sprite hardware takes them (`sheet.py`, `sheetwin.py`):

| Mode | |
|------|-|
| 4 bpp, 256 or 320 wide | four pixels a word, the leftmost in the low nibble; 15 colours |
| 5 bpp, 192 wide | three pixels a word in bits 4:0, 9:5, 14:10; 31 colours |

Colour 0 is always see-through. Rows follow each other (64 words a row, or 80
at 320 wide), and a frame starts on a word: its x is a multiple of 4 (4 bpp)
or 3 (5 bpp).

Add sprites (Add sprite…, or This sprite for the one being edited), choose
sprites, animations or frames on the left and drag them onto the sheet: they
go where you drop them, left to right on the grid (a row down at the edge),
shown as you drag; frames already on the sheet move there. Frames can be
dragged from the main window's frame strip too. Double click puts them in
the first free place instead. Drag frames about (they snap to
the grid, whose size you set, then to a word), arrows nudge the chosen one,
Delete or right click takes it off, Pack lays them all out again. Frames
that overlap, go past the edge or don't start on a word are outlined in red.

Crop (on for a new sheet) puts each frame on the sheet cropped to the
smallest box around what's drawn (its colour-0 border taken off); where that
picture was in the frame, ox and oy, is kept in the XML and the header, so a
game draws it at the frame's x + ox, y + oy. Pack lays the frames out again
after turning it on or off.

Each sprite's colours come from its own palette (an XML sprite), else the
palette file chosen for it (Palette… under the sprites), else FRUIT.PCX
beside or above it, else the palette spriter is using; the sheet keeps which
file, or the colours themselves when they're not from a file. If none of
those is there it warns, and the sprite is marked ⚠ until its palette is
chosen.

The palette is made from the frames' colours (median cut, RGB444, as the
hardware's), again whenever they change; or fixed, and click a colour to
change it. Dither brings the colours down with Floyd-Steinberg, inside each
frame's opaque pixels only.

Save keeps the sheet as a formula (XML): the sprites, which frames go where,
the mode, dithering, grid and the final palette. A sheet keeps its sprites by
file, so saving a sprite updates an open sheet that uses it. Export writes
the sheet as a PNG (indexed, colour 0 see-through), and beside it the raw
words (`.bin`, little endian), the palette (`_pal.bin`, RGB444 words) and a
C header (`.h`: the size, palette, and for each frame where it is, its crop
offset and the word it starts at).
