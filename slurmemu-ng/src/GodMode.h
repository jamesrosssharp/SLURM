/* vim: set et ts=4 sw=4: */

/*
	slurmemu-ng : Next-Generation SlURM16 Emulator

    GodMode.h: type "I AM A GOD" in the emulator's window and the trace port
    (0x6000) reads GOD_MODE_VALUE, which a game may take as a cheat (JPTA:
    John loses no hearts); type it again and it reads 0, as on the hardware.

License: MIT License

Copyright 2026 J.R.Sharp

Permission is hereby granted, free of charge, to any person obtaining a copy of
this software and associated documentation files (the "Software"), to deal in
the Software without restriction, including without limitation the rights to
use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies
of the Software, and to permit persons to whom the Software is furnished to do
so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

*/

#pragma once

#include <cctype>
#include <cstdint>
#include <cstring>

static constexpr std::uint16_t GOD_MODE_VALUE = 0x30dd;

class GodMode {

    public:

        /* A key pressed (SDL_KEYDOWN's sym; key presses rather than text
         * input, which the web page's handling of space would lose): true if
         * it finished the phrase, and the trace port's value has changed (to
         * traceValue()) */
        bool key(std::int32_t sym)
        {
            if (!(sym == ' ' || (sym >= 'a' && sym <= 'z')))
            {
                memset(m_last, 0, kLen);    /* anything else spoils it */
                return false;
            }
            memmove(m_last, m_last + 1, kLen - 1);
            m_last[kLen - 1] = (char)toupper((int)sym);
            if (memcmp(m_last, kPhrase, kLen) != 0)
                return false;
            m_on = !m_on;
            memset(m_last, 0, kLen);
            return true;
        }

        bool on() const { return m_on; }
        std::uint16_t traceValue() const { return m_on ? GOD_MODE_VALUE : 0; }

    private:

        static constexpr const char* kPhrase = "I AM A GOD";
        static constexpr std::size_t kLen = 10;
        char m_last[kLen] = {};
        bool m_on = false;
};
