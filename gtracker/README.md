gtracker
========

The G-tracker of 1999 (`MAIN2.CPP` and `FMPLAY.CPP`, for DOS) for the
Linux terminal: ncurses for the screen, ALSA for the sound. It edits and
plays the tracker's own songs (`.SNG`, the format of the original's
`SNG.HPP`), such as Captor's music in `games_n_demos/Captor/assets/songs`.

The sound is Captor's FM synthesiser (`games_n_demos/Captor`: `src/sound.c`
and `src/fm.asm`), ported to C in `synth.c`: two operator voices in the
manner of the OPL2, with the patches of
`games_n_demos/Captor/assets/songs/PATCH.H` (included as it is), at the SLURM16's
24414 Hz in blocks of 256 samples, with the same envelopes and arithmetic,
so a song sounds as it does in the game. It plays as the original player
did: a row each speed + 1 ticks of the PC's 18.2 Hz timer, tracks 1 - 9 on
the 9 voices, and a cell with an instrument keys its voice off and on again
at `freqTable[note + 12 x octave]`. Nothing else keys a voice off, so a note
rings until its envelope ends or the next note on its track.

Building and running
--------------------

Needs the ALSA and ncursesw development files (`libasound2-dev`,
`libncurses-dev`).

    make
    ./gtracker ../games_n_demos/Captor/assets/songs/SNG1.SNG
    ./gtracker -D hw:0 new.sng     # another ALSA device; a new song

Captor builds its music from those files, so a song saved there is in the
game after the next `make` in `games_n_demos/Captor`.

The terminal must be at least 80 x 25 (29 rows show the key help too).

Keys
----

The screen is the original's: a column of positions, then 9 tracks of
`note octave instrument` cells. The view starts at the row to play next,
and follows the song while it plays.

| key | |
|-----|-|
| arrows (shift: faster) | move the cursor between the note, octave and instrument of each track |
| z s x d c v g b h n j m | (note column) a note, C to B, at the current octave and instrument; it sounds |
| 1 - 9 | (octave column) the cell's octave, which becomes the current one |
| Enter | (instrument column) set the cell's instrument to the current one |
| Del, Backspace | (note column) empty the cell |
| + / - | the current instrument (its name and number are in the header) |
| Tab / Shift-Tab | the current octave |
| PgUp / PgDn, Home / End | scroll; scrolling past the end makes the song longer |
| F5 | play from the top |
| F6 | stop; when stopped, silence any ringing notes |
| F8 | the speed, 0 - 7 (timer ticks a row, less 1) |
| F9 / F10, > / < | the song's length in rows |
| Ctrl-C | copy: up and down choose the rows, then Ctrl-C again (Esc cancels) |
| Ctrl-V | paste the rows copied into the cursor's track |
| Ctrl-Z, u | undo the last edit (notes, octaves, instruments, clearing, pastes, the length and speed), up to 256 of them; the cursor goes to the cells put back |
| Space | jam: the note keys play the current instrument without editing, until Space again |
| F1, Ctrl-S | save |
| Esc | quit (asks first if there are unsaved changes) |

Differences from the original
-----------------------------

- The original read the keyboard directly, so it knew which keys were
  held: jamming was "hold Space and play", copying "hold Ctrl-C and move".
  A terminal only sends key presses, so Space and Ctrl-C toggle instead.
- F1 and F10 are often taken by the terminal, so Ctrl-S saves and < and >
  change the length too.
- There is an undo, which the original did not have.
- The instrument wraps from 175 to 1 (not to 0, which would enter empty
  cells), the header shows the speed, and quitting asks before losing
  changes.
- As in the original, a save writes the header and `length` rows, and the
  song plays one row more than that before it loops (the game plays the
  songs the same way).
