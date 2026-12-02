#
#	Create the assets for the ROM cartridge for Bloodlust, and assets.asm which contains palettes etc,
#	and assets.h, which contains cartridge offsets for loading content from cartridge ROM.
#
#


from PIL import Image
import struct
import os

def convertImage(im, theAsmFile, theBinFile, name, w, h): 

	for y in range(0, h):
		word = 0
		for x in range(0, w):
			word >>= 4
			col = im.getpixel((x, y)) 
			word = (word & 0xfff) | ((col & 0xf) << 12)
			if ((x & 3) == 3):
				theBinFile.write(struct.pack('H', word))
				word = 0
	theAsmFile.write("{}_palette:\n".format(name))

	palette = im.getpalette()
	print (im.getpalette())

	for i in range(0, int(len(palette)/3)):
		alpha = 15
		if i == 0:
			alpha = 0
		theAsmFile.write("\tdw 0x%01x%01x%01x%01x\n" % (alpha, int(palette[i*3] / 16), int(palette[i*3+1] / 16), int(palette[i*3+2] / 16)))


with open("assets.asm", "w") as theAsmFile:  
	theAsmFile.write("\t.padto 0x8000\n\n")

	with open("sprites.bin", "wb") as theBinFile:
		im = Image.open("sprites1.png")	# Sprites.png, cleaned up by gen-sprites.py
		convertImage(im, theAsmFile, theBinFile, "bloodlust_sprites", im.width, im.height)
	with open("tiles.bin", "wb") as theBinFile:
		im = Image.open("Tiles.png")
		convertImage(im, theAsmFile, theBinFile, "bloodlust_tiles", im.width, im.height)

	import xml.etree.ElementTree as ET

	# Empty rows added above each map, so the maps can be scrolled down
	# (src/video.c MAP_PAD_ROWS) to sit on a lower water line.
	MAP_PAD_ROWS = 2
	pad = ",".join(["0"] * (256 * MAP_PAD_ROWS)) + ","

	tree = ET.parse('Background.tmx')
	root = tree.getroot()

	for l in root.findall('layer'):
		theAsmFile.write("bg1_tilemap:\n")
		d = l.find('data')
		i = 0
		word = 0
		for dat in (pad + d.text.strip()).split(','):
			word >>= 8
			dat2 = int(dat) - 1
			if (dat2 < 0):
				dat2 = 255
			word = (word & 0xff)  | (dat2 << 8)
			if (i & 1 == 1):
				theAsmFile.write("\tdw 0x%x\n" % word)
				word = 0
			i += 1

	tree = ET.parse('Background2.tmx')
	root = tree.getroot()

	for l in root.findall('layer'):
		theAsmFile.write("bg2_tilemap:\n")
		d = l.find('data')
		i = 0
		word = 0
		for dat in (pad + d.text.strip()).split(','):
			word >>= 8
			dat2 = int(dat) - 1
			if (dat2 < 0):
				dat2 = 255
			word = (word & 0xff)  | (dat2 << 8)
			if (i & 1 == 1):
				theAsmFile.write("\tdw 0x%x\n" % word)
				word = 0
			i += 1





#
#	Intro pictures: 320 x 200 screens (indexed with VGA's 6 bit palettes,
#	or RGB) of up to 30 colours and black, as the hardware shows them (4
#	bits a channel: colours that come out the same are one), each shown as the two background layers, 4 bits a
#	pixel with 16 x 16 tiles: the 15 colours used most in layer A, the
#	next 15 in layer B, each layer see-through (colour 0) where the other's
#	colours are, and both where it is black, which the screen's black
#	background shows through. More than 30 colours: the least used are
#	drawn as the nearest of the others.
#
#	While the intro runs the upper bank is all its own (intro.c copies the
#	game's graphics back after): layer A's tiles go in the sprite sheet's
#	place (INTRO_SHEET_A), layer B's in the tile set's (INTRO_SHEET_B,
#	running on over sprites2), each sheet 256 pixels (16 tiles) wide. The
#	two maps, a byte a tile, INTRO_MAP_ROW_TILES tiles a row, go in the
#	last row of tiles of sheet A (INTRO_MAPS), so a layer can have at most
#	INTRO_MAX_TILES tiles; tile 255 is empty to the hardware. A picture with
#	the fire (drawn as a sprite in sheet B's place, intro.c) must have all
#	its colours in layer A.
#
#	In flash, each picture is its layer A tiles (whole rows of them), its
#	layer B tiles, then the two maps.
#

FLASH_IMAGE_WORD = 0x80000		# flash DMA word address of the image's start
BUNDLE_OFFSET = 65024			# bytes into the image, see game.mk

INTRO_SHEET_A = 0x8000
INTRO_SHEET_B = 0xc000
INTRO_MAX_TILES = 240			# rows 0-14 of 16; row 15 holds the maps
INTRO_MAPS = INTRO_SHEET_A + INTRO_MAX_TILES // 16 * 1024
INTRO_MAP_ROW_TILES = 32		# the hardware's shortest row
INTRO_MAP_ROWS = 18			# enough for the whole screen below INTRO_MAP_PAD
INTRO_MAP_PAD = 3			# empty rows above the picture: see intro.c
INTRO_MAP_WORDS = INTRO_MAP_ROW_TILES * INTRO_MAP_ROWS // 2
EMPTY_TILE = 255
FIRE_WORDS = 320 * 64 // 4		# the fire's picture, at INTRO_SHEET_B
assert INTRO_MAPS + 2 * INTRO_MAP_WORDS <= INTRO_SHEET_B

def colour12(rgb, six_bit):
	"""a colour as the hardware shows it: 4 bits a channel"""
	if six_bit:
		return tuple(v >> 2 for v in rgb)	# VGA's 6 bits to 4
	return tuple((v * 15 + 127) // 255 for v in rgb)	# 8 bits to 4, rounded

def intro_picture(name, fire):
	"""The picture (indexed, with a VGA palette of 6 bits a channel, or
	RGB) as the hardware's colours, 4 bits a channel: each pixel's, and how
	many pixels have each, black (see-through) left out"""
	img = Image.open(name)
	assert img.size == (320, 200), name
	if img.mode == "P":
		six_bit = max(img.getpalette()) < 64
	else:
		six_bit = False
	img = img.convert("RGB")
	px12 = [[colour12(img.getpixel((x, y)), six_bit) for x in range(320)] for y in range(200)]
	count = {}
	for row in px12:
		for c in row:
			count[c] = count.get(c, 0) + 1
	count.pop((0, 0, 0), None)
	rgb = lambda c: c
	# More than 30 colours: the least used go to the nearest of the others
	merged = {}
	while len(count) > 30:
		c = min(count, key=lambda c: count[c])
		near = min((o for o in count if o != c),
			   key=lambda o: sum((a - b) ** 2 for (a, b) in zip(rgb(c), rgb(o))))
		n = count.pop(c)
		count[near] += n
		merged[c] = near
		for (k, v) in merged.items():
			if v == c:
				merged[k] = near
		print("%s: colour %s (%d pixels) drawn as %s" % (name, c, n, near))
	used = sorted(count, key=lambda c: -count[c])
	layer_colours = [used[:15], used[15:]]
	if fire and layer_colours[1]:
		raise SystemExit("%s: a picture with the fire can have only 15 colours and black, not %d" % (name, len(used)))
	# each colour: its layer, and its number (1-15) there; black is 0 in both
	where = {}
	for l, cs in enumerate(layer_colours):
		for n, c in enumerate(cs):
			where[c] = (l, n + 1)
	where.update({c: where[m] for (c, m) in merged.items()})
	def pixel(l, x, y):
		w = where.get(px12[y][x]) if y < 200 else None
		return w[1] if w and w[0] == l else 0
	sheets, maps, palettes = [], [], []
	for l in range(2):
		tiles, index = [], {}
		m = [EMPTY_TILE] * (INTRO_MAP_ROW_TILES * INTRO_MAP_ROWS)
		for ty in range((200 + 15) // 16):
			for tx in range(320 // 16):
				t = tuple(pixel(l, tx * 16 + i, ty * 16 + j) for j in range(16) for i in range(16))
				if not any(t):
					continue
				if t not in index:
					index[t] = len(tiles)
					tiles.append(t)
				m[(INTRO_MAP_PAD + ty) * INTRO_MAP_ROW_TILES + tx] = index[t]
		if len(tiles) > INTRO_MAX_TILES:
			raise SystemExit("%s: layer %s has %d different tiles, more than %d"
					 % (name, "AB"[l], len(tiles), INTRO_MAX_TILES))
		# the sheet: whole rows of 16 tiles, 64 words a row of pixels
		rows = (len(tiles) + 15) // 16
		words = [0] * (rows * 1024)
		for n, t in enumerate(tiles):
			for j in range(16):
				for i in range(0, 16, 4):
					words[(n // 16 * 16 + j) * 64 + n % 16 * 4 + i // 4] = \
						t[j * 16 + i] | t[j * 16 + i + 1] << 4 | t[j * 16 + i + 2] << 8 | t[j * 16 + i + 3] << 12
		sheets.append(words)
		maps += [m[k] | m[k + 1] << 8 for k in range(0, len(m), 2)]
		palettes.append([0] + [0xf000 | r << 8 | g << 4 | b for (r, g, b) in layer_colours[l]]
				+ [0] * (15 - len(layer_colours[l])))
		print("%s: layer %s, %d colours, %d tiles" % (name, "AB"[l], len(layer_colours[l]), len(tiles)))
	if fire and len(sheets[1]):
		raise SystemExit("%s: layer B is where the fire burns" % name)
	return sheets, maps, palettes

def write_intro_pictures(outbundle, pictures):
	h = "/* Generated by gen-assets.py - do not edit */\n\n#ifndef PICTURES_H\n#define PICTURES_H\n\n"
	h += "/* flash word addresses of the sprite sheet, and of the tile set with\n"
	h += " * sprites2 after it (in the bundle) */\n"
	h += "#define FLASH_SPRITES\t0x%xUL\n" % (FLASH_IMAGE_WORD + BUNDLE_OFFSET // 2)
	h += "#define FLASH_TILES\t0x%xUL\n" % (FLASH_IMAGE_WORD + (BUNDLE_OFFSET + 32768) // 2)
	h += "#define SPRITES_WORDS\t16384\n#define TILES_SPRITES2_WORDS\t16384\n\n"
	h += "/* The pictures, each two background layers (gen-assets.py): the tiles\n"
	h += " * of layer A at INTRO_SHEET_A, of layer B at INTRO_SHEET_B, and their\n"
	h += " * maps (A's then B's, INTRO_MAP_ROW_TILES a row, the picture from row\n"
	h += " * INTRO_MAP_PAD) at INTRO_MAPS: word addresses */\n"
	h += "#define INTRO_SHEET_A\t0x%04x\n#define INTRO_SHEET_B\t0x%04x\n" % (INTRO_SHEET_A, INTRO_SHEET_B)
	h += "#define INTRO_MAPS\t0x%04x\n#define INTRO_MAP_WORDS\t%d\t/* each */\n" % (INTRO_MAPS, INTRO_MAP_WORDS)
	h += "#define INTRO_MAP_ROW_TILES\t%d\n#define INTRO_MAP_PAD\t%d\n" % (INTRO_MAP_ROW_TILES, INTRO_MAP_PAD)
	h += "#define PICTURE_H\t200\n#define INTRO_PICTURES\t%d\n\n" % len(pictures)
	h += "static const struct intro_picture {\n"
	h += "\tunsigned long flash;\t/* word address: the tiles of A, of B, the maps */\n"
	h += "\tunsigned short words_a, words_b;\t/* of tiles */\n"
	h += "\tshort fire;\t\t/* the fire burns below it */\n"
	h += "\tshort palette_a[16], palette_b[16];\n"
	h += "} INTRO_PICTURE[INTRO_PICTURES] = {\n"
	for (name, fire) in pictures:
		sheets, maps, palettes = intro_picture(name, fire)
		at = outbundle.tell()
		assert at % 2 == 0
		h += "\t{ 0x%xUL, %d, %d, %d,\t/* %s */\n" % (FLASH_IMAGE_WORD + (BUNDLE_OFFSET + at) // 2,
								len(sheets[0]), len(sheets[1]), fire, name)
		h += ",\n".join("\t\t{ " + ", ".join("0x%04x" % c for c in p) + " }" for p in palettes) + " },\n"
		for v in sheets[0] + sheets[1] + maps:
			outbundle.write(struct.pack("<H", v))
	h += "};\n\n#endif\n"
	open("pictures.h", "w").write(h)

bundle_start = 65536
bundle_files = [("sprites.bin", "spritesheet"), ("tiles.bin", "tileset"), ("sprites2.bin", "spritesheet2")]
bundle_load_address = 1024*1024 + bundle_start

offset = bundle_load_address
with open("bundle.h", "w") as header:
	with open("bundle.bin", "wb") as outbundle:
		for (bfile, bname) in bundle_files:
			size = os.path.getsize(bfile)
			with open(bfile, "rb") as infile:
				filebytes = infile.read(size)
				outbundle.write(filebytes)
				header.write("#define %s_rom_offset = %d\n" % (bname, offset)) 
				offset += size
		# The music (s3m2stream.py) after the 64 kB the boot loader copies
		# to memory: it stays in flash, and the player reads it from there
		assert offset - bundle_load_address <= 65536
		outbundle.write(bytes(65536 - (offset - bundle_load_address)))
		with open("song.bin", "rb") as infile:
			outbundle.write(infile.read())

		# The intro's pictures after the music, also read from flash (by
		# intro.c, over the sprite sheet), and pictures.h for them
		write_intro_pictures(outbundle, [("VGA-002.png", 0), ("VGA-000.png", 1), ("VGA-003.png", 0)])

