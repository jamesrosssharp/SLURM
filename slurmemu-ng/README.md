New Emulator
============

Goals:

  - Rewrite in C++
  - On desktop, implement a JIT for faster emulation of CPU
  - Compile (without JIT) to web assembly for web if possible
  - Use OpenGL to render sprites, backgrounds, and copper effects
  - Execution frame locked to audio frame rate for zero audio stuttering



Web build
---------

`web/` builds the emulator for WebAssembly (WebGL 2, one thread) and a page
to run it with a choice of ROMs (`web/roms.json`). With emsdk's `em++` on the
path and the boot ROM built (`make -C ../games_n_demos/bootloader`):

    make -C web site     # web/dist: the page, emulator, boot ROM and ROMs
    make -C web serve    # serve it on http://localhost:8000

WebGL 2 has no storage buffers, so there the sprite collisions are found on
the CPU (`web/SpriteCollision.cpp`) rather than by `sp.frag`. The workflow
`.github/workflows/pages.yml` publishes the page to GitHub Pages on each push
to main.
