/* vim: set et ts=4 sw=4: */

/*
		slurmemu-ng : Next-Generation SlURM16 Emulator

Slurm16SoC.h: Top level SoC class

License: MIT License

Copyright 2023 J.R.Sharp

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

#include <cstdint>
#include "Slurm16CPU.h"
#include "PortController.h"
#include "GFXCore.h"

#include "ElfDebug.h"
#include "FrameSnapshot.h"

class Slurm16SoC {

    public:
    
        Slurm16SoC(const char* boot_rom_file, const char* flash_rom_file);
        ~Slurm16SoC();

        void executeOneCycle(bool& emitAudio, std::int16_t &left, std::int16_t &right, ElfDebug& edbg, bool& hs, bool& vs);

        const Slurm16CPU& get_cpu() { return m_cpu; }
        GFXCore* getGfxCore() { return m_pcon.getGfxCore(); }

        uint16_t* get_mem() { return m_memory; }

        /* Copy what the renderer needs to draw the frame (call at vsync) */
        void snapshot(FrameSnapshot& s);

        /* Sprite collisions found by the renderer */
        void setCollisionMap(std::uint32_t* collisions) { m_pcon.getGfxCore()->getSpConMut().setCollisionMap(collisions); }

        const PortController& get_pcon() { return m_pcon; }

        void setTraceRead(std::uint16_t v) { m_pcon.setTraceRead(v); }

    private:

        Slurm16CPU      m_cpu;
        PortController  m_pcon;    
    
        uint16_t*       m_memory;

};

