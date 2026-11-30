/*
 * intro.h: BloodLust's intro, before the title screen: VGA-002.png, the
 * logo (VGA-000.png) over a fire, then VGA-003.png, each faded in from
 * black, held for 20 s and faded out over 2 s.
 */

#ifndef INTRO_H
#define INTRO_H

/* Call each frame from the first: returns 1 when the intro is over, with
 * the screen black (video_fade(15)) and the title's graphics back in
 * place. 'skip' (A pressed) moves on: from a picture to its fade out, and
 * from the fade out to the next picture. */
short intro_frame(short skip);

#endif
