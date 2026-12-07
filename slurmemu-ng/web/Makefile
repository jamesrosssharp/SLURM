# WebAssembly build of slurmemu-ng and the web page that runs it.
#
#   make            # build/slurmemu-ng.js and .wasm (needs emsdk's em++)
#   make site       # dist/: the page, the emulator, the boot ROM and the
#                   # ROMs listed in roms.json, ready to serve
#   make serve      # serve dist/ on http://localhost:8000
#
# The boot ROM must be built first: make -C ../../games_n_demos/bootloader

EMXX      ?= em++
SRC_DIR    = ../src
ELF_DIR    = ../../common/host/ELF
GAMES_DIR  = ../../games_n_demos
BOOT_ROM  ?= $(GAMES_DIR)/bootloader/build/bootloader.bin

BUILD_DIR  = build
DIST_DIR   = dist
TARGET     = $(BUILD_DIR)/slurmemu-ng.js

CPP_SRC = $(filter-out $(SRC_DIR)/main.cpp,$(wildcard $(SRC_DIR)/*.cpp)) \
          $(ELF_DIR)/ElfFile.cpp main_web.cpp SpriteCollision.cpp
HEADERS = $(wildcard $(SRC_DIR)/*.h) $(wildcard *.h)
SHADERS = $(wildcard $(SRC_DIR)/*.frag)
OBJ     = $(addprefix $(BUILD_DIR)/,$(notdir $(CPP_SRC:.cpp=.o)))

CXXFLAGS = -std=c++20 -O3 -flto -fwasm-exceptions -sUSE_SDL=2 -I$(SRC_DIR) -I$(ELF_DIR) -I.

# The renderer reads its shaders from src/ at run time: embed them there
LDFLAGS = -O3 -flto -fwasm-exceptions -sUSE_SDL=2 \
          -sMIN_WEBGL_VERSION=2 -sMAX_WEBGL_VERSION=2 \
          -sALLOW_MEMORY_GROWTH=1 -sINITIAL_MEMORY=64MB \
          -sENVIRONMENT=web -sFORCE_FILESYSTEM=1 \
          -sEXPORTED_RUNTIME_METHODS=FS,ccall \
          $(foreach s,$(SHADERS),--embed-file $(s)@src/$(notdir $(s)))

vpath %.cpp $(SRC_DIR) $(ELF_DIR) .

all: $(TARGET)

$(BUILD_DIR)/%.o: %.cpp $(HEADERS)
	@mkdir -p $(BUILD_DIR)
	@echo "EMXX $<"
	@$(EMXX) $(CXXFLAGS) -c -o $@ $<

$(TARGET): $(OBJ) $(SHADERS)
	@echo "LNK $@"
	@$(EMXX) -o $@ $(OBJ) $(LDFLAGS)

site: $(TARGET) index.html roms.json $(BOOT_ROM)
	rm -rf $(DIST_DIR)
	mkdir -p $(DIST_DIR)/roms
	cp index.html roms.json $(DIST_DIR)/
	cp $(TARGET) $(TARGET:.js=.wasm) $(DIST_DIR)/
	cp $(BOOT_ROM) $(DIST_DIR)/boot.bin
	python3 -c 'import json, shutil, sys; \
	    [shutil.copy(sys.argv[1] + "/" + r["source"], sys.argv[2] + "/roms/" + r["id"] + ".bin") \
	     for r in json.load(open("roms.json"))]' $(GAMES_DIR) $(DIST_DIR)

serve: site
	cd $(DIST_DIR) && python3 -m http.server 8000

clean:
	rm -rf $(BUILD_DIR) $(DIST_DIR)

.PHONY: all site serve clean
