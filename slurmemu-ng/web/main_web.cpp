/* vim: set et ts=4 sw=4: */

/*
	slurmemu-ng : Next-Generation SlURM16 Emulator

main_web.cpp: Entry point for the WebAssembly build

License: MIT License

Copyright 2023 J.R.Sharp

*/

/*
 * The browser gives one thread, so emulation and drawing share it: each
 * animation frame runs as many emulated frames (59.52 Hz) as the time since
 * the last asks for, then draws the newest. The page chooses a ROM by
 * writing it to the in-memory file system and calling slurm_load().
 */

#include <SDL2/SDL.h>
#include <emscripten.h>
#include <emscripten/html5.h>

#include <cstdint>
#include <cstdio>
#include <memory>
#include <stdexcept>

#include "Slurm16SoC.h"
#include "AudioSDL2.h"
#include "Renderer.h"
#include "ElfDebug.h"
#include "SpriteCollision.h"
#include "GodMode.h"

static constexpr double kClockHz = 25000000.0;
static constexpr double kFrameMs = TOTAL_X * TOTAL_Y / kClockHz * 1000.0;   /* 16.8 ms */

static constexpr const char* kBootRom = "/boot.bin";

namespace {

struct Emulator {
    SDL_Window* window = nullptr;
    std::unique_ptr<AudioSDL2> audio;
    std::unique_ptr<Renderer> renderer;
    std::unique_ptr<ElfDebug> edbg;
    std::unique_ptr<Slurm16SoC> soc;
    std::unique_ptr<FrameSnapshot> frame;
    bool haveFrame = false;
    bool paused = false;
    double last = 0, owed = 0;
    unsigned frames = 0;
    std::uint32_t collisions[256];
    GodMode god;                /* "I AM A GOD": the trace port reads 0x30dd */
};

Emulator g;

void button(GpioEnum b, bool pushed)
{
    if (!g.soc)
        return;
    if (pushed)
        g.soc->get_pcon().getGPIO().push_button(b);
    else
        g.soc->get_pcon().getGPIO().release_button(b);
}

void handleEvents()
{
    SDL_Event e;
    while (SDL_PollEvent(&e))
    {
        if (e.type != SDL_KEYDOWN && e.type != SDL_KEYUP)
            continue;

        bool down = e.type == SDL_KEYDOWN;

        if (down && !e.key.repeat && g.god.key(e.key.keysym.sym))
        {
            if (g.soc)
                g.soc->setTraceRead(g.god.traceValue());
            std::printf("God mode %s\n", g.god.on() ? "on" : "off");
        }

        switch (e.key.keysym.sym)
        {
            case 'a':           button(BUTTON_A, down); break;
            case 'b':
            case 's':           button(BUTTON_B, down); break;
            case SDLK_UP:       button(BUTTON_UP, down); break;
            case SDLK_DOWN:     button(BUTTON_DOWN, down); break;
            case SDLK_LEFT:     button(BUTTON_LEFT, down); break;
            case SDLK_RIGHT:    button(BUTTON_RIGHT, down); break;
            default: break;
        }
    }
}

/* One frame, up to and including the vsync */
void emulateFrame()
{
    bool vs = false;
    do
    {
        bool emitAudio, hs = false;
        std::int16_t left = 0, right = 0;

        vs = false;
        g.soc->executeOneCycle(emitAudio, left, right, *g.edbg, hs, vs);

        if (emitAudio)
            g.audio->feedRingbuffer(left, right);
    }
    while (!vs);

    g.soc->snapshot(*g.frame);
    findSpriteCollisions(*g.frame, g.collisions);
    g.soc->setCollisionMap(g.collisions);
    g.haveFrame = true;
    g.frames++;
}

void tick()
{
    handleEvents();

    double now = emscripten_get_now();
    double elapsed = now - g.last;
    g.last = now;

    if (g.soc && !g.paused)
    {
        /* after a stall (a hidden tab) carry on from now rather than
         * rushing to catch up */
        g.owed += elapsed;
        if (g.owed > 4 * kFrameMs)
            g.owed = kFrameMs;

        /* A machine too slow to keep up runs the game slower, a frame an
         * animation frame, rather than blocking the page */
        bool ran = false;
        while (g.owed >= kFrameMs)
        {
            emulateFrame();
            g.owed -= kFrameMs;
            ran = true;
            if (emscripten_get_now() - now > kFrameMs)
            {
                g.owed = 0;
                break;
            }
        }
        if (!ran)
            return;
    }

    int w, h;
    emscripten_get_canvas_element_size("#canvas", &w, &h);

    if (g.haveFrame)
    {
        std::uint32_t unused[256];
        bool gotCollisions;
        g.renderer->renderScene(*g.frame, w, h, unused, gotCollisions);
    }
    else
    {
        glViewport(0, 0, w, h);
        glClearColor(0, 0, 0, 1);
        glClear(GL_COLOR_BUFFER_BIT);
    }
}

}

extern "C" {

/* Start the ROM (a flash image in the file system) from reset. Returns 0
 * if it could not be loaded. */
EMSCRIPTEN_KEEPALIVE int slurm_load(const char* flashImage)
{
    try
    {
        g.soc.reset();
        g.soc = std::make_unique<Slurm16SoC>(kBootRom, flashImage);
        g.soc->setTraceRead(g.god.traceValue());
    }
    catch (const std::exception& e)
    {
        std::fprintf(stderr, "Could not load %s: %s\n", flashImage, e.what());
        g.soc.reset();
        return 0;
    }
    g.haveFrame = false;
    g.owed = 0;
    g.last = emscripten_get_now();
    return 1;
}

EMSCRIPTEN_KEEPALIVE void slurm_pause(int paused)
{
    g.paused = paused != 0;
    g.owed = 0;
}

/* Emulated frames since the start, for the page's frame rate */
EMSCRIPTEN_KEEPALIVE unsigned slurm_frames()
{
    return g.frames;
}

/* For the page's on-screen buttons: 0 up, 1 down, 2 left, 3 right, 4 A, 5 B */
EMSCRIPTEN_KEEPALIVE void slurm_button(int b, int pushed)
{
    static const GpioEnum map[] = { BUTTON_UP, BUTTON_DOWN, BUTTON_LEFT, BUTTON_RIGHT, BUTTON_A, BUTTON_B };
    if (b >= 0 && b < 6)
        button(map[b], pushed != 0);
}

}

int main()
{
    if (SDL_Init(SDL_INIT_AUDIO | SDL_INIT_EVENTS | SDL_INIT_VIDEO) < 0)
    {
        std::printf("Could not init SDL: %s\n", SDL_GetError());
        return 1;
    }

    SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK, SDL_GL_CONTEXT_PROFILE_ES);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION, 3);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION, 0);

    g.window = SDL_CreateWindow("slurmemu-ng", SDL_WINDOWPOS_UNDEFINED, SDL_WINDOWPOS_UNDEFINED,
                                640, 480, SDL_WINDOW_OPENGL);
    if (!g.window || !SDL_GL_CreateContext(g.window))
    {
        std::printf("Could not create a WebGL 2 context: %s\n", SDL_GetError());
        return 1;
    }

    g.audio = std::make_unique<AudioSDL2>();
    g.renderer = std::make_unique<Renderer>();
    g.edbg = std::make_unique<ElfDebug>("");
    g.frame = std::make_unique<FrameSnapshot>();
    g.last = emscripten_get_now();

    EM_ASM({ if (Module.onEmulatorReady) Module.onEmulatorReady(); });

    emscripten_set_main_loop(tick, 0, false);
    return 0;
}
