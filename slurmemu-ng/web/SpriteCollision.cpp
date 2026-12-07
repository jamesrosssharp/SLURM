/* vim: set et ts=4 sw=4: */

/*
	slurmemu-ng : Next-Generation SlURM16 Emulator

SpriteCollision.cpp: sprite collisions found on the CPU, for WebGL 2. The
pixel tests are those of sp.frag, done at each pixel's centre.

License: MIT License

Copyright 2023 J.R.Sharp

*/

#include "SpriteCollision.h"

#include <algorithm>
#include <cmath>
#include <cstring>

namespace {

constexpr int kChannels = 9;
enum { kX, kEn, kPalHi, kStride, kY, kW, kEndY, kAddress, k5bpp };

/* the sprite last drawn at each pixel, as its number / 16; 15 is none */
std::uint8_t g_prev[TOTAL_X * TOTAL_Y];

inline float fract(float v) { return v - std::floor(v); }

/* 4 bpp: four pixels a word, the first in the low nibble */
inline bool opaque4(const std::uint16_t* mem, float addr)
{
    float frac = fract(addr) * 4.0f;
    std::uint16_t w = mem[(unsigned)std::floor(addr) & 0xffff];
    int nib;
    if (frac > 0.0f && frac <= 1.0f)      nib = 0;
    else if (frac > 1.0f && frac <= 2.0f) nib = 1;
    else if (frac > 2.0f && frac <= 3.0f) nib = 2;
    else if (frac > 3.0f && frac <= 4.0f) nib = 3;
    else return false;
    return ((w >> (nib * 4)) & 15) != 0;
}

/* 5 bpp: three pixels a word, the first in the low bits */
inline bool opaque5(const std::uint16_t* mem, float addr)
{
    float frac = fract(addr) * 3.0f;
    std::uint16_t w = mem[(unsigned)std::floor(addr) & 0xffff];
    int field;
    if (frac > 0.0f && frac < 1.0f)       field = 0;
    else if (frac >= 1.0f && frac < 2.0f) field = 1;
    else if (frac >= 2.0f && frac < 3.0f) field = 2;
    else return false;
    return ((w >> (field * 5)) & 31) != 0;
}

}

void findSpriteCollisions(const FrameSnapshot& s, std::uint32_t* collisions)
{
    std::memset(g_prev, 15, sizeof(g_prev));
    std::memset(collisions, 0, 256 * sizeof(std::uint32_t));

    for (int spr = 0; spr < 256; spr++)
    {
        const float* d = &s.sprites[spr * kChannels];

        if (d[kEn] != 1.0f)
            continue;

        const float x = d[kX], y = d[kY], w = d[kW], y2 = d[kEndY];
        const float stride = d[kStride], address = d[kAddress];
        const bool fivebpp = d[k5bpp] != 0.0f;

        /* a box around the sprite; the tests below decide each pixel */
        int x0 = std::max(0, (int)std::floor(x) - 1);
        int x1 = std::min(TOTAL_X - 1, (int)std::ceil(x + w) + 2);
        int y0 = std::max(0, (int)std::floor(y) - 1);
        int y1 = std::min(TOTAL_Y - 1, (int)y2 + 1);

        for (int py = y0; py <= y1; py++)
        {
            const float sy = py + 0.5f;

            if (!(sy >= y && std::floor(sy) <= y2))
                continue;

            for (int px = x0; px <= x1; px++)
            {
                const float sx = px + 0.5f;
                bool hit;

                if (!fivebpp)
                {
                    if (!(sx >= x && sx <= x + w + 1.0f))
                        continue;
                    float addr = address + std::floor(sy - y) * stride / 4.0f;
                    addr += (sx - x) / 4.0f;
                    hit = opaque4(s.mem, addr);
                }
                else
                {
                    if (!(sx >= x && std::floor(sx - x) <= w - std::floor(w / 4.0f)))
                        continue;
                    float addr = address + std::floor(std::floor(sy - y) * stride / 4.0f);
                    addr += (sx - x) / 3.0f;
                    hit = opaque5(s.mem, addr);
                }

                if (hit)
                {
                    std::uint8_t& prev = g_prev[py * TOTAL_X + px];
                    if (prev != 15)
                        collisions[spr] |= 1u << prev;
                    prev = spr / 16;
                }
            }
        }
    }
}
