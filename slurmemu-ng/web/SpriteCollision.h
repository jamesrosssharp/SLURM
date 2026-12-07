/* vim: set et ts=4 sw=4: */

/*
	slurmemu-ng : Next-Generation SlURM16 Emulator

SpriteCollision.h: sprite collisions found on the CPU, for WebGL 2, which
has no storage buffers for sp.frag to write them to.

License: MIT License

Copyright 2023 J.R.Sharp

*/

#pragma once

#include <cstdint>
#include "FrameSnapshot.h"

/* As sp.frag: for each sprite, a bit for each group of 16 sprites (sprite
 * number / 16) whose pixel it was drawn over. 'collisions' is 256 words. */
void findSpriteCollisions(const FrameSnapshot& s, std::uint32_t* collisions);
