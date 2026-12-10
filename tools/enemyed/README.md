enemyed
=======

An enemy editor. An enemy is a sprite (a `.spr`, as `tools/spriter` makes)
and two C functions that make it behave:

    void setup(struct enemyed* s);                    /* once, when it appears */
    void loop(struct enemyed* s, uint16_t gravity);   /* every frame */

They're compiled with the clang slurm16 toolchain (`clang/`) and run in the
game by a virtual slurm16, so a game can load enemies as data.

    python3 enemyed.py [enemy.xml | sprite.spr]

Needs Python 3 with Tk and Pillow, and `clang/build.sh` to have been run
(or `SLURM_CLANG_BUILD` pointing at a build).

The editor
----------

* **setup()**, **loop()** and **shared** tabs: the two functions, and
  anything both use (`#define`s, constants, `static` helpers). `struct
  enemyed` and the `ENEMYED_` names come from `include/enemyed.h` (Help menu).
* **Compile** (F5): errors and warnings are marked in the code and listed
  under Output (click one to go to it); **Machine code** shows what was made.
* **Compile → XML** (F6): compiles and saves the enemy: its sprite's name,
  the scripts, and the machine code (below).
* The preview runs the compiled enemy on a test level, as the game would:
  Run (F8), Step (F10), Start again (F9). The mouse is the player
  (`player_x`, `player_y`); click the enemy to hit it (`ENEMYED_HIT`); right
  click to start it somewhere else. The struct is shown live: double click a
  field to change it. Faults (a bad address, writing the program, more than
  4000 instructions) stop it and show where. `enemyed_trace(v)` prints to
  Output, and so does `enemyed_sound(n)`, which in the game plays its sound
  effect `n` (JPTA's are `SFX_*` in its `assets/song.h`). The status line shows each call's instruction count and how much
  of the stack it used.
* **Bullet…**: another enemy's XML, which this one fires. Each frame
  `loop()` leaves `s->state` at `ENEMYED_SHOOT`, the bullet is set up centred
  on the gun of the frame the enemy is showing (the spriter's gun position;
  the middle of the frame if it has none), with its `vx`, `vy` and `vars[]`,
  and `flags` set to `ENEMYED_FACING_LEFT` if the enemy faced left (so its
  `setup()` can tell which way to go); then it's an enemy like any other. The preview runs the
  bullets too (click one to hit it); ✕ takes the bullet away.
* File > Export C header: the enemy as C, for `enemyvm` (also
  `enemyxml.py --header`); its bullet comes too, as `bullet` in its
  `struct enemyvm_prog`.

To put enemies in a level and try them there, use `tools/maped`.

The game's side
---------------

`include/enemyed.h` is `struct enemyed` and its constants, for the scripts and
the game. It says what the game does each frame: set the inputs (flags,
player position, frame size), call `loop`, push the enemy out of the level
and set its flags, animate it, and take it away when `state` is
`ENEMYED_GONE` or `ENEMYED_BEATEN` (gone, and beaten by the player: for an
enemy that plays a death after it's hit), and fire its bullet (if it has one) when `state` is
`ENEMYED_SHOOT`.

`common/enemyvm/enemyvm.c` with `include/enemyvm.h` runs the scripts: add
`enemyvm.c` to a game's sources, then

    python3 tools/enemyed/enemyxml.py --header assets/enemies.h a.xml b.xml

gives a `struct enemyvm_prog enemy_<name>` for each, for `enemyvm_init`,
`enemyvm_setup` and `enemyvm_loop`.

The virtual slurm16 has its own registers and its own 64k:

| Address | |
|---------|-|
| `0x0000` | the program: `dw setup, loop`, the code, then initialised data. Read only, shared by every enemy that runs it |
| `0x8000` | the enemy's RAM: `struct enemyed`, then the script's zeroed statics, then its stack (sp starts at the top) |

`setup` is called with `r4 = 0x8000`, `loop` with `r4 = 0x8000, r5 = gravity`,
and the link register at `0xfffe`: returning there ends the call. Anything
outside the two areas, port reads, `sleep`, interrupts and the upper bank
fault. The instructions, flag quirks and all, are the HDL's, as
`clang/tools/slurm16-sim`.

So in a script there are no globals shared between enemies: each has its own
statics (they start at zero), `s->state` and `s->vars[]`. A static with an
initial value is read only (clang may store a two-valued one as a flag in the
zeroed statics, but don't count on it). There's no library but `memcpy` and
`memset`; division and 32/64 bit maths work, but cost (a 64 bit modulo is
about 1100 instructions).

The XML
-------

    <enemy name="hopper">
      <sprite name="koori" file="abo.spr"/>
      <bullet file="spear.xml"/>      (optional: what it fires)
      <source stack="64"> <shared>…</shared> <setup>…</setup> <loop>…</loop> </source>
      <program arch="slurm16" struct="0x8000" struct-size="44" ram="108" bss="0"
               stack="64" setup="0x0168" loop="0x0004" code-end="384">
        <image words="196"> 0168 0004 c410 1001 … </image>
        <symbols> <symbol name="loop" addr="0x0004"/> … </symbols>
      </program>
    </enemy>

`image` is the program as 16 bit words from address 0 (little endian in
memory). An enemy needs `ram` bytes of RAM. `examples/` has two.

Files
-----

| File | |
|------|-|
| `enemyed.py` | the editor |
| `scriptc.py` | compiling: clang -S, slurmasm-ng, slurmlink with a linker script for the layout above, reading the ELF |
| `slurmvm.py` | the virtual slurm16 in Python (the preview's), and a disassembler |
| `enemyxml.py` | the XML, and C headers from it |
| `enemyhost.py` | the game's side of an enemy (inputs, `loop()`, stopping at solids, flags, animation), for the preview and `tools/maped` |
| `test/run_tests.py` | runs each `test/scripts/*.c` natively, in `slurmvm.py`, and in `enemyvm.c` on the host and on slurm16 (in `slurm16-sim`): the outputs must match |
