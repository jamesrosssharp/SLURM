#version 330 core
out vec4 FragColor;
  
in vec2 TexCoord;

uniform sampler2D BG0Texture;
uniform sampler2D BG1Texture;
uniform sampler2D SpritesTexture;
uniform sampler2D PaletteTexture;

uniform float yFlip;
uniform sampler2D alphaOverride;

uniform float videoMode;

uniform sampler2D xpan;	// 1 x 525

void main()
{
	vec2 t = TexCoord;

	float xp = texture(xpan, vec2(0.5, t.y)).r;

	t.x += xp / 800.0;

	if (videoMode == 1.0)	
	{
		t.x *= 0.5;	
		t.y = t.y*0.5;
	}

	vec2 tt = t;

	float yf = (yFlip / (525.0));
	
	if (t.y > yf)
		t.y = (2.0*yf) - t.y;

	float bg0 = texture(BG0Texture, t).r;
	float bg1 = texture(BG1Texture, t).r;
	float sp = texture(SpritesTexture, t).r;
	vec2  pal;

	pal.x = 0.0;

	// Priority as gfx.v / background_controller2.v: sprites, then
	// background layer 0, then background layer 1.
	if (bg1 != 0.0)
		pal.x = bg1;
	if (bg0 != 0.0)
		pal.x = bg0;
	if (sp != 0.0)
		pal.x = sp;

	pal.y = TexCoord.y;

	FragColor = texture(PaletteTexture, pal);

	float over = texture(alphaOverride, (vec2(0.0, TexCoord.y))).r;
	float alpha = texture(alphaOverride, (vec2(1.5, TexCoord.y))).r;

	if ((over == 1.0) && (pal.x != 0.0))
		FragColor.a = alpha;
}
