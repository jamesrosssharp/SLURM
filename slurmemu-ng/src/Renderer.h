/* vim: set et ts=4 sw=4: */

/*
	slurmemu-ng : Next-Generation SlURM16 Emulator

Renderer.h: OpenGL renderer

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

#define GL_GLEXT_PROTOTYPES 

#ifdef __EMSCRIPTEN__
/* WebGL 2: OpenGL ES 3.0 */
#include <GLES3/gl3.h>
#else
#include <GL/gl.h>
#include <GLES3/gl3.h>
#include <GLES3/gl32.h>
#include <GL/glext.h>
#include <GL/glcorearb.h>
#endif

#include "FrameSnapshot.h"
#include <vector>

class Renderer {

    public:
        Renderer();
        ~Renderer();

        /* Draw a frame. Returns the CPU time taken in ms. If the sprite
         * collisions of an earlier frame are ready, they are copied to
         * 'collisions' (256 words) and gotCollisions is set. Under
         * WebGL there are none: the caller finds them on the CPU. */
        float renderScene(const FrameSnapshot& s, int w, int h,
                          std::uint32_t* collisions, bool& gotCollisions);

    private:

        GLuint loadShaders(const char* vertex_shader, const char* fragment_shader);

        GLuint m_layersShaderProgram;
        GLuint m_copperShaderProgram;
        GLuint m_backgroundShaderProgram;
        GLuint m_spriteShaderProgram;

        GLuint m_vertexArrayID;
        GLuint m_vertexBufferID;
        GLuint m_indexBufferID;

        static constexpr int kBG0Texture            = 0;
        static constexpr int kBG1Texture            = 1;
        static constexpr int kSpriteTexture         = 2;
        static constexpr int kPaletteTexture        = 3;
        static constexpr int kXPanTexture           = 4;
        static constexpr int kAlphaOverrideTexture  = 5;
        static constexpr int kCopperTexture         = 6;  
        static constexpr int kMem4bppTexture        = 7;
        static constexpr int kMem8bppTexture        = 8;
        static constexpr int kBG0TextureOut         = 9;
        static constexpr int kBG1TextureOut         = 10;
        static constexpr int kSpriteTextureOut      = 11;
        static constexpr int kSpriteDataTexture     = 12;
        static constexpr int kMem5bppTexture        = 13;

        static constexpr int kNumTextures           = 14;

        GLuint m_textures[kNumTextures];

        GLuint m_framebuffer;

        /* Sprite collisions: two buffers, so last frame's can be read
         * (once its fence says the GPU is done) while this frame's are drawn */
        GLuint m_ssbo[2];
        GLsync m_fence[2];
        int m_frame;

        std::vector<GLfloat> m_vertexData;
        std::vector<GLfloat> m_vertexData2;
        std::vector<GLuint>  m_indexData;

        std::uint32_t m_collisionSSBO[256];

#ifdef __EMSCRIPTEN__
        /* WebGL lacks the desktop's BGRA and 1_5_5_5_REV texture formats:
         * the palette and 5 bpp memory are converted to RGBA8 for it */
        std::vector<std::uint32_t> m_paletteRGBA;
        std::vector<std::uint32_t> m_mem5bppRGBA;
#endif
};

