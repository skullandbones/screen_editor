# Makefile for CP/M Full-Screen Editor (SE.COM)
# Assembler: z88dk-z80asm (Z80 Macro Assembler from z88dk)

# Support absolute or relative tools directory (TOOLS_DIR or TOOL_DIR).
# If neither is set, fall back to $(WORKSPACE_ROOT)/tools.
WORKSPACE_ROOT ?= ../..

# Candidate locations for tools root containing z88dk / romwbw_src / algol68g
TOOLS_CANDIDATES = \
	$(TOOLS_DIR) \
	$(TOOL_DIR) \
	$(TOOLS_DIR)/../.. \
	$(TOOLS_DIR)/../../.. \
	$(WORKSPACE_ROOT)/tools \
	$(WORKSPACE_ROOT)/se_tools \
	$(CURDIR)/../../tools \
	$(CURDIR)/../../se_tools \
	$(CURDIR)/../tools \
	$(CURDIR)/../se_tools \
	$(CURDIR)/tools \
	$(CURDIR)/se_tools \
	$(CURDIR)/../../../tools \
	$(CURDIR)/../../../se_tools \
	$(HOME)/projects/se_tools \
	$(HOME)/projects/tools \
	$(HOME)/se_tools \
	$(HOME)/tools \
	/home/ai_user/projects/experiment/tools \
	/home/ai_user/projects/experiment/src/tools

TOOLS_ROOT := $(firstword $(foreach dir,$(TOOLS_CANDIDATES),\
	$(if $(wildcard $(dir)/z88dk),$(abspath $(dir)),\
	$(if $(wildcard $(dir)/algol68g),$(abspath $(dir)),\
	$(if $(wildcard $(dir)/sbcl),$(abspath $(dir)),\
	$(if $(wildcard $(dir)/romwbw_src),$(abspath $(dir)),))))))

ifeq ($(TOOLS_ROOT),)
  TOOLS_DEFAULT := $(if $(TOOLS_DIR),$(TOOLS_DIR),$(WORKSPACE_ROOT)/tools)
  TOOLS_ROOT := $(abspath $(TOOLS_DEFAULT))
endif

export TOOLS_DIR := $(TOOLS_ROOT)
export TOOL_DIR := $(TOOLS_ROOT)

ROMWBW_TOOLS ?= $(TOOLS_ROOT)/romwbw_src/Tools/Linux
Z80ASM_BIN := $(firstword $(wildcard \
	$(TOOLS_ROOT)/z88dk/bin/z88dk-z80asm \
	$(TOOLS_DIR)/z88dk/bin/z88dk-z80asm \
	$(WORKSPACE_ROOT)/tools/z88dk/bin/z88dk-z80asm \
	$(WORKSPACE_ROOT)/se_tools/z88dk/bin/z88dk-z80asm \
	$(CURDIR)/../../tools/z88dk/bin/z88dk-z80asm \
	$(CURDIR)/../../se_tools/z88dk/bin/z88dk-z80asm \
	$(CURDIR)/../tools/z88dk/bin/z88dk-z80asm \
	$(CURDIR)/../se_tools/z88dk/bin/z88dk-z80asm \
	$(CURDIR)/tools/z88dk/bin/z88dk-z80asm \
	$(CURDIR)/se_tools/z88dk/bin/z88dk-z80asm \
	$(HOME)/projects/se_tools/z88dk/bin/z88dk-z80asm \
	$(HOME)/projects/tools/z88dk/bin/z88dk-z80asm \
	$(HOME)/se_tools/z88dk/bin/z88dk-z80asm \
	$(HOME)/tools/z88dk/bin/z88dk-z80asm))
Z80ASM ?= $(if $(Z80ASM_BIN),$(Z80ASM_BIN),z88dk-z80asm)

APPMAKE_BIN := $(firstword $(wildcard \
	$(TOOLS_ROOT)/z88dk/bin/z88dk-appmake \
	$(TOOLS_DIR)/z88dk/bin/z88dk-appmake \
	$(WORKSPACE_ROOT)/tools/z88dk/bin/z88dk-appmake \
	$(WORKSPACE_ROOT)/se_tools/z88dk/bin/z88dk-appmake \
	$(CURDIR)/../../tools/z88dk/bin/z88dk-appmake \
	$(CURDIR)/../../se_tools/z88dk/bin/z88dk-appmake \
	$(CURDIR)/../tools/z88dk/bin/z88dk-appmake \
	$(CURDIR)/../se_tools/z88dk/bin/z88dk-appmake \
	$(CURDIR)/tools/z88dk/bin/z88dk-appmake \
	$(CURDIR)/se_tools/z88dk/bin/z88dk-appmake \
	$(HOME)/projects/se_tools/z88dk/bin/z88dk-appmake \
	$(HOME)/projects/tools/z88dk/bin/z88dk-appmake \
	$(HOME)/se_tools/z88dk/bin/z88dk-appmake \
	$(HOME)/tools/z88dk/bin/z88dk-appmake))
APPMAKE ?= $(if $(APPMAKE_BIN),$(APPMAKE_BIN),z88dk-appmake)
GOLDEN_IMAGE ?= $(TOOLS_ROOT)/romwbw_src/Binary/hd1k_combo.img
IMAGE_DIR ?= disks
IMAGE ?= $(IMAGE_DIR)/hd1k_combo.img
export DISKDEFS ?= $(TOOLS_ROOT)/romwbw_src/Tools/cpmtools/diskdefs
CPMCP ?= $(ROMWBW_TOOLS)/cpmcp
CPMRM ?= $(ROMWBW_TOOLS)/cpmrm

TARGET = SE.COM
TARGET_SEC = SEC.COM
ASM_SRC = src/se.asm

TARGET_NEXT_CPM = SE_NEXT.COM
ASM_SRC_NEXT_CPM = src/se_next_cpm.asm

TARGET_NEXT_NEX = SE.NEX
TARGET_NEXT_DOT = .se
TARGET_NEXT_HELLO = HELLO.NEX
ASM_SRC_NEXT = src/se_next.asm

TARGET_LINUX = se-linux
TARGET_RUST = se-rs
TARGET_PASCAL = se-pas
TARGET_ADA = se-ada
TARGET_A68 = se-a68
TARGET_GO = se-go
TARGET_LISP = se-lisp
TARGET_PERL = se-pl
TARGET_FORTRAN = se-for
TARGET_CPP = se-cpp
TARGET_JAVA = se-java
JAVA_SRCS = $(wildcard ports/java/src/se/*.java)
JAVA_C_SRCS = ports/java/c/se_plugin_jni.c
JAVA_JNI_LIB = ports/java/build/libse_plugin_jni.so
RUST_SRCS = $(wildcard ports/rust/src/*.rs) ports/rust/Cargo.toml
PASCAL_SRCS = $(wildcard ports/pascal/src/*.pas)
ADA_SRCS = $(wildcard ports/ada/src/*.ad[sb])
A68_SRCS = $(wildcard ports/a68/src/*.a68) ports/a68/src/se_plugin_bridge.c
PERL_SRCS = $(wildcard ports/perl/lib/SE/*.pm) ports/perl/bin/se-pl
PERL_BRIDGE_SRC = ports/perl/c/se_plugin_bridge.c
PERL_BRIDGE_SO = ports/perl/lib/se_plugin_bridge.so
GO_SRCS = $(wildcard ports/go/cmd/se-go/*.go) ports/go/go.mod
LISP_SRCS = $(wildcard ports/lisp/src/*.lisp) ports/lisp/build.lisp
FORTRAN_SRCS = $(wildcard ports/fortran/src/*.f90)
CPP_SRCS = $(wildcard ports/cpp/src/*.cpp)
CPP_HEADERS = $(wildcard ports/cpp/include/*.hpp)
CXX ?= g++
CXXFLAGS ?= -std=c++20 -O2 -Wall -Wextra -pedantic \
	-Iports/cpp/include -Isrc/include
GFORTRAN_BIN := $(firstword $(wildcard \
	$(TOOLS_ROOT)/gfortran/bin/gfortran \
	$(TOOLS_DIR)/gfortran/bin/gfortran \
	$(WORKSPACE_ROOT)/tools/gfortran/bin/gfortran \
	$(CURDIR)/../../tools/gfortran/bin/gfortran \
	$(CURDIR)/../tools/gfortran/bin/gfortran \
	$(CURDIR)/../../../tools/gfortran/bin/gfortran \
	/home/ai_user/projects/experiment/tools/gfortran/bin/gfortran))
GFORTRAN ?= $(if $(GFORTRAN_BIN),$(GFORTRAN_BIN),gfortran)
GO_BIN := $(firstword $(wildcard \
	$(TOOLS_ROOT)/go/bin/go \
	$(TOOLS_DIR)/go/bin/go \
	$(WORKSPACE_ROOT)/tools/go/bin/go \
	$(CURDIR)/../../tools/go/bin/go \
	$(CURDIR)/../tools/go/bin/go \
	$(CURDIR)/../../../tools/go/bin/go \
	/home/ai_user/projects/experiment/tools/go/bin/go))
GO ?= $(if $(GO_BIN),$(GO_BIN),go)
SBCL_BIN := $(firstword $(wildcard \
	$(TOOLS_ROOT)/sbcl/bin/sbcl \
	$(TOOLS_DIR)/sbcl/bin/sbcl \
	$(WORKSPACE_ROOT)/tools/sbcl/bin/sbcl \
	$(CURDIR)/../../tools/sbcl/bin/sbcl \
	$(CURDIR)/../tools/sbcl/bin/sbcl \
	$(CURDIR)/../../../tools/sbcl/bin/sbcl \
	/home/ai_user/projects/experiment/tools/sbcl/bin/sbcl))
SBCL ?= $(if $(SBCL_BIN),$(SBCL_BIN),sbcl)
FPC_BIN := $(firstword $(wildcard \
	$(TOOLS_ROOT)/fpc/bin/fpc \
	$(TOOLS_DIR)/fpc/bin/fpc \
	$(WORKSPACE_ROOT)/tools/fpc/bin/fpc \
	$(CURDIR)/../../tools/fpc/bin/fpc \
	$(CURDIR)/../tools/fpc/bin/fpc \
	$(CURDIR)/../../../tools/fpc/bin/fpc \
	/home/ai_user/projects/experiment/tools/fpc/bin/fpc))
FPC ?= $(if $(FPC_BIN),$(FPC_BIN),fpc)

GNAT_BIN := $(firstword $(wildcard \
	$(TOOLS_ROOT)/gnat/bin/gnatmake \
	$(TOOLS_DIR)/gnat/bin/gnatmake \
	$(WORKSPACE_ROOT)/tools/gnat/bin/gnatmake \
	$(CURDIR)/../../tools/gnat/bin/gnatmake \
	$(CURDIR)/../tools/gnat/bin/gnatmake \
	$(CURDIR)/../../../tools/gnat/bin/gnatmake \
	/home/ai_user/projects/experiment/tools/gnat/bin/gnatmake))
GNATMAKE ?= $(if $(GNAT_BIN),$(GNAT_BIN),gnatmake)

A68G_BIN := $(firstword $(wildcard \
	$(TOOLS_ROOT)/algol68g/bin/a68g \
	$(TOOLS_DIR)/algol68g/bin/a68g \
	$(WORKSPACE_ROOT)/tools/algol68g/bin/a68g \
	$(CURDIR)/../../tools/algol68g/bin/a68g \
	$(CURDIR)/../tools/algol68g/bin/a68g \
	$(CURDIR)/../../../tools/algol68g/bin/a68g \
	/home/ai_user/projects/experiment/tools/algol68g/bin/a68g \
	/home/ai_user/projects/experiment/src/tools/algol68g/bin/a68g))
A68G ?= $(if $(A68G_BIN),$(A68G_BIN),a68g)

JAVAC_BIN := $(firstword $(wildcard \
	$(TOOLS_ROOT)/jdk/bin/javac \
	$(TOOLS_DIR)/jdk/bin/javac \
	$(WORKSPACE_ROOT)/tools/jdk/bin/javac \
	$(CURDIR)/../../tools/jdk/bin/javac \
	$(CURDIR)/../tools/jdk/bin/javac \
	$(CURDIR)/../../../tools/jdk/bin/javac \
	/home/ai_user/projects/experiment/tools/jdk/bin/javac))
JAVAC ?= $(if $(JAVAC_BIN),$(JAVAC_BIN),javac)

JAVA_BIN := $(firstword $(wildcard \
	$(TOOLS_ROOT)/jdk/bin/java \
	$(TOOLS_DIR)/jdk/bin/java \
	$(WORKSPACE_ROOT)/tools/jdk/bin/java \
	$(CURDIR)/../../tools/jdk/bin/java \
	$(CURDIR)/../tools/jdk/bin/java \
	$(CURDIR)/../../../tools/jdk/bin/java \
	/home/ai_user/projects/experiment/tools/jdk/bin/java))
JAVA ?= $(if $(JAVA_BIN),$(JAVA_BIN),java)

JDK_DEFAULT_INC = usr/lib/jvm/java-21-openjdk-amd64/include
JAVA_INCLUDE ?= $(firstword $(wildcard \
	$(TOOLS_ROOT)/jdk/$(JDK_DEFAULT_INC) \
	$(TOOLS_ROOT)/jdk/include \
	$(TOOLS_DIR)/jdk/$(JDK_DEFAULT_INC) \
	$(TOOLS_DIR)/jdk/include \
	/usr/lib/jvm/java-21-openjdk-amd64/include \
	/usr/lib/jvm/default-java/include))

ifeq ($(wildcard $(A68G)),)
  ifeq ($(shell command -v $(A68G) 2>/dev/null),)
    ifneq ($(A68G_BIN),)
      override A68G := $(A68G_BIN)
    endif
  endif
endif
C_CORE_SRCS = src/core/buffer.c src/core/memory.c src/core/editor.c \
	src/core/block.c src/core/search.c src/core/ui_render.c \
	src/core/ui_modal.c src/core/ui_browser.c src/core/config.c \
	src/core/plugin_mgr.c src/core/beautify.c src/core/file_io.c
C_HAL_LINUX_SRCS = src/hal/linux/hal_linux_console.c \
	src/hal/linux/hal_linux_keyboard.c src/hal/linux/hal_linux_memory.c \
	src/hal/linux/hal_linux_storage.c
LINUX_MAIN_SRC = src/se_linux.c
C_HAL_CPM_SRCS = src/hal/cpm/hal_cpm_console.c \
	src/hal/cpm/hal_cpm_keyboard.c src/hal/cpm/hal_cpm_memory.c \
	src/hal/cpm/hal_cpm_storage.c
CPM_MAIN_SRC = src/sec_cpm.c
ZCC ?= $(TOOLS_ROOT)/z88dk/bin/zcc
ZCCCFG ?= $(TOOLS_ROOT)/z88dk/lib/config
export ZCCCFG
CARGO ?= $(TOOLS_ROOT)/rust/bin/cargo
RUSTC ?= $(TOOLS_ROOT)/rust/bin/rustc
export RUSTC
export PATH := $(TOOLS_ROOT)/z88dk/bin:$(TOOLS_ROOT)/rust/bin:\
	$(TOOLS_ROOT)/algol68g/bin:$(PATH)
ifneq ($(A68G_BIN),)
  export PATH := $(dir $(A68G_BIN)):$(PATH)
endif
CC ?= gcc
CFLAGS ?= -Wall -Wextra -Werror -O2 -Isrc/include

.PHONY: all build-all audit-sizes bench-native bench-cpm bench-all \
	sec-cpm se-py test-py test-linux se-rust test-rust test-pascal \
	test-ada test-a68 test-go test-lisp test-perl test-pl test-for \
	test-fortran test-cpp test-se-cpp test-java se-next-cpm \
	se-next-native hello-nex test-next demo-next plugins plugins-linux \
	git-com git-nex next-wifi crc32-com \
	image next-image \
	init-image clean-image check-tpa check-ccp check-plugins check-lines \
	check-security check-repo-security \
	test test-sec test-sanity test-conformity test_editor_headless.py \
	tests/test_editor_headless.py test-paging test-config test-32k \
	test-cpm3 test-plugins test-beautifier test-popup test-slots \
	test-plugin-cfg test-fatfs test-fatfs-slot test-fatfs-vfs \
	test-fatfs-hook test-full test-silver-tour record-silver-tour clean

build-all:
	python3 build_all_variants.py

audit-sizes:
	python3 tools/audit_variant_sizes.py

bench-native:
	python3 tests/bench_native_variants.py

bench-cpm:
	python3 tests/bench_cpm_variants.py

bench-all:
	python3 bench_all_variants.py

all: $(TARGET) $(TARGET_SEC) $(TARGET_NEXT_CPM) plugins git-com crc32-com \
	secz80 image

sec-cpm: $(TARGET_SEC)

$(TARGET_SEC): $(CPM_MAIN_SRC) $(C_CORE_SRCS) $(C_HAL_CPM_SRCS)
	@echo "==> Compiling $(TARGET_SEC) with zcc -compiler=sccz80 +cpm..."
	$(ZCC) +cpm -compiler=sccz80 -O3 -create-app -m \
		-pragma-define:CRT_TRIM_BSS=1 \
		-pragma-define:REGISTER_SP=0xD000 \
		-pragma-define:CRT_ENABLE_COMMANDLINE=0 \
		-pragma-define:CRT_COMMANDLINE_REDIRECTION=0 \
		-pragma-define:CLIB_OPEN_MAX=0 \
		-pragma-define:CLIB_FOPEN_MAX=0 \
		-pragma-define:CRT_ENABLE_STDIO=0 \
		-pragma-define:CRT_ON_EXIT=0 \
		-pragma-output:noprotectmsdos=1 \
		-Isrc/include -o $(TARGET_SEC) \
		$(CPM_MAIN_SRC) $(C_CORE_SRCS) $(C_HAL_CPM_SRCS)
	@echo "==> Auditing $(TARGET_SEC) CCP preservation..."
	python3 check_ccp.py $(TARGET_SEC)

$(TARGET_LINUX): $(LINUX_MAIN_SRC) $(C_CORE_SRCS) $(C_HAL_LINUX_SRCS)
	@echo "==> Compiling $(TARGET_LINUX) with $(CC)..."
	$(CC) $(CFLAGS) -o $(TARGET_LINUX) $(LINUX_MAIN_SRC) $(C_CORE_SRCS) \
		$(C_HAL_LINUX_SRCS) -ldl

# Linux Dynamic Shared Object Plugins
PLUGINS_LINUX_DIR = plugins
PLUGIN_VERSIONS_H = plugins/plugin_versions.h
PLUGIN_VER_GEN    = $(PLUGINS_LINUX_DIR)/ver_gen

$(PLUGIN_VERSIONS_H): plugins/VERSIONS.TXT tools/plugin_versions.py
	@echo "==> Generating plugin version headers from VERSIONS.TXT..."
	python3 tools/plugin_versions.py --check --gen-headers

$(PLUGIN_VER_GEN)/ver_linux_%.h: plugins/VERSIONS.TXT tools/plugin_versions.py
	@echo "==> Generating plugin version headers from VERSIONS.TXT..."
	python3 tools/plugin_versions.py --check --gen-headers

MARKDOWN_SO       = $(PLUGINS_LINUX_DIR)/markdown.so
MARKDOWN_SRCS     = $(PLUGINS_LINUX_DIR)/markdown/markdown.c \
                    $(PLUGINS_LINUX_DIR)/markdown/md_parser.c \
                    $(PLUGINS_LINUX_DIR)/markdown/md_render.c

$(MARKDOWN_SO): $(MARKDOWN_SRCS) src/include/se_plugin_abi.h \
                $(PLUGIN_VER_GEN)/ver_linux_markdown.h
	@echo "==> Compiling $(MARKDOWN_SO) with $(CC)..."
	$(CC) $(CFLAGS) -fPIC -shared -Isrc/include -o $@ $(MARKDOWN_SRCS)

BEAUTIFY_SO        = $(PLUGINS_LINUX_DIR)/beautify.so
BEAUTIFY_SRCS      = $(PLUGINS_LINUX_DIR)/beautify/beautify.c \
                     $(PLUGINS_LINUX_DIR)/beautify/asm_parser.c

$(BEAUTIFY_SO): $(BEAUTIFY_SRCS) $(PLUGINS_LINUX_DIR)/beautify/beautify.h \
                src/include/se_plugin_abi.h \
                $(PLUGIN_VER_GEN)/ver_linux_beautify.h
	@echo "==> Compiling $(BEAUTIFY_SO) with $(CC)..."
	$(CC) $(CFLAGS) -fPIC -shared -Isrc/include -o $@ $(BEAUTIFY_SRCS)

ROT13_SO           = $(PLUGINS_LINUX_DIR)/rot13.so
ROT13_SRCS         = $(PLUGINS_LINUX_DIR)/rot13/rot13.c

$(ROT13_SO): $(ROT13_SRCS) $(PLUGINS_LINUX_DIR)/rot13/rot13.h \
             src/include/se_plugin_abi.h $(PLUGIN_VER_GEN)/ver_linux_rot13.h
	@echo "==> Compiling $(ROT13_SO) with $(CC)..."
	$(CC) $(CFLAGS) -fPIC -shared -Isrc/include -o $@ $(ROT13_SRCS)

WORDCNT_SO         = $(PLUGINS_LINUX_DIR)/wordcnt.so
WORDCNT_SRCS       = $(PLUGINS_LINUX_DIR)/wordcnt/wordcnt.c

$(WORDCNT_SO): $(WORDCNT_SRCS) $(PLUGINS_LINUX_DIR)/wordcnt/wordcnt.h \
              src/include/se_plugin_abi.h $(PLUGIN_VER_GEN)/ver_linux_wordcnt.h
	@echo "==> Compiling $(WORDCNT_SO) with $(CC)..."
	$(CC) $(CFLAGS) -fPIC -shared -Isrc/include -o $@ $(WORDCNT_SRCS)

ASMCONV_SO         = $(PLUGINS_LINUX_DIR)/asmconv.so
ASMCONV_SRCS       = $(PLUGINS_LINUX_DIR)/asmconv/asmconv.c \
                     $(PLUGINS_LINUX_DIR)/asmconv/asm_tokenizer.c \
                     $(PLUGINS_LINUX_DIR)/asmconv/dialect_scanner.c \
                     $(PLUGINS_LINUX_DIR)/asmconv/anomaly_checker.c \
                     $(PLUGINS_LINUX_DIR)/asmconv/dialect_conv.c

$(ASMCONV_SO): $(ASMCONV_SRCS) $(PLUGINS_LINUX_DIR)/asmconv/asmconv.h \
               src/include/se_plugin_abi.h $(PLUGIN_VER_GEN)/ver_linux_asmconv.h
	@echo "==> Compiling $(ASMCONV_SO) with $(CC)..."
	$(CC) $(CFLAGS) -fPIC -shared -Isrc/include \
		-I$(PLUGINS_LINUX_DIR)/asmconv -o $@ $(ASMCONV_SRCS)

FILEMGR_SO         = $(PLUGINS_LINUX_DIR)/filemgr.so
FILEMGR_SRCS       = $(PLUGINS_LINUX_DIR)/filemgr/filemgr.c

$(FILEMGR_SO): $(FILEMGR_SRCS) src/include/se_plugin_abi.h \
               $(PLUGIN_VER_GEN)/ver_linux_filemgr.h
	@echo "==> Compiling $(FILEMGR_SO) with $(CC)..."
	$(CC) $(CFLAGS) -fPIC -shared -Isrc/include -o $@ $(FILEMGR_SRCS)

Z80ASM_SO          = $(PLUGINS_LINUX_DIR)/z80asm.so
Z80ASM_SRCS        = $(PLUGINS_LINUX_DIR)/z80asm/z80asm.c \
                     $(PLUGINS_LINUX_DIR)/z80asm/z80asm_expr.c \
                     $(PLUGINS_LINUX_DIR)/z80asm/z80asm_enc.c

$(Z80ASM_SO): $(Z80ASM_SRCS) $(PLUGINS_LINUX_DIR)/z80asm/z80asm.h \
              src/include/se_plugin_abi.h $(PLUGIN_VER_GEN)/ver_linux_z80asm.h
	@echo "==> Compiling $(Z80ASM_SO) with $(CC)..."
	$(CC) $(CFLAGS) -fPIC -shared -Isrc/include \
		-I$(PLUGINS_LINUX_DIR)/z80asm -o $@ $(Z80ASM_SRCS)

plugins-linux:
	@echo "==> Resolving git-anchored Linux plugin versions..."
	@python3 tools/plugin_versions.py --check --gen-headers
	@$(MAKE) $(MARKDOWN_SO) $(BEAUTIFY_SO) $(ROT13_SO) $(WORDCNT_SO) \
		$(ASMCONV_SO) $(FILEMGR_SO) $(Z80ASM_SO)
	@python3 tools/plugin_versions.py --summary linux

se-rust: $(TARGET_RUST)

$(TARGET_RUST): $(RUST_SRCS)
	@echo "==> Compiling $(TARGET_RUST) with cargo..."
	$(CARGO) build --release --manifest-path ports/rust/Cargo.toml
	cp -f ports/rust/target/release/se-rs $(TARGET_RUST)

$(TARGET_PASCAL): $(PASCAL_SRCS)
	@echo "==> Compiling $(TARGET_PASCAL) with Free Pascal..."
	mkdir -p ports/pascal/build
	$(FPC) -O2 -gl -FUports/pascal/build -FE. -o$(TARGET_PASCAL) \
		ports/pascal/src/se_pas.pas

$(TARGET_ADA): $(ADA_SRCS)
	@echo "==> Compiling $(TARGET_ADA) with gnatmake..."
	mkdir -p ports/ada/build
	$(GNATMAKE) -O2 -gnat2012 -D ports/ada/build -Iports/ada/src \
		-o $(TARGET_ADA) ports/ada/src/se_ada.adb -largs -ldl

$(TARGET_A68): $(A68_SRCS)
	@echo "==> Compiling $(TARGET_A68) plugin bridge..."
	mkdir -p ports/a68/build
	$(CC) -shared -fPIC -O2 -Wall -Wextra ports/a68/src/se_plugin_bridge.c \
		-Isrc/include -ldl -o ports/a68/build/se_plugin_bridge.so
	@echo "==> Compiling $(TARGET_A68) with $(A68G) -O2 C backend..."
	$(A68G) --quiet -O2 --norun ports/a68/src/se_a68.a68
	@echo "==> Generating $(TARGET_A68) launcher..."
	@echo '#!/bin/sh' > $(TARGET_A68)
	@echo 'SCRIPT_DIR="$$(cd "$$(dirname "$$0")" && pwd)"' >> $(TARGET_A68)
	@echo 'BRIDGE_SO="$$SCRIPT_DIR/ports/a68/build/se_plugin_bridge.so"' \
		>> $(TARGET_A68)
	@echo 'if [ -f "$$BRIDGE_SO" ]; then' >> $(TARGET_A68)
	@echo '  export LD_PRELOAD="$$BRIDGE_SO$${LD_PRELOAD:+:$$LD_PRELOAD}"' \
		>> $(TARGET_A68)
	@echo 'fi' >> $(TARGET_A68)
	@echo 'A68G="$${A68G:-$(strip $(A68G))}"' >> $(TARGET_A68)
	@echo 'if [ ! -x "$$A68G" ] && \' >> $(TARGET_A68)
	@echo '   ! command -v "$$A68G" >/dev/null 2>&1; then' >> $(TARGET_A68)
	@echo '  for cand in \' >> $(TARGET_A68)
	@echo '    "$$SCRIPT_DIR/../../tools/algol68g/bin/a68g" \' \
		>> $(TARGET_A68)
	@echo '    "$$SCRIPT_DIR/../tools/algol68g/bin/a68g" \' \
		>> $(TARGET_A68)
	@echo '    "$$SCRIPT_DIR/../../../tools/algol68g/bin/a68g" \' \
		>> $(TARGET_A68)
	@echo '   "/home/ai_user/projects/experiment/tools/algol68g/bin/a68g"' \
		>> $(TARGET_A68)
	@echo '  do' >> $(TARGET_A68)
	@echo '    if [ -x "$$cand" ]; then' >> $(TARGET_A68)
	@echo '      A68G="$$cand"' >> $(TARGET_A68)
	@echo '      break' >> $(TARGET_A68)
	@echo '    fi' >> $(TARGET_A68)
	@echo '  done' >> $(TARGET_A68)
	@echo 'fi' >> $(TARGET_A68)
	@echo 'OLD_TTY=""' >> $(TARGET_A68)
	@echo 'if [ -t 0 ] && [ "$$1" != "--help" ] && \' >> $(TARGET_A68)
	@echo '   [ "$$1" != "-h" ]; then' >> $(TARGET_A68)
	@echo '  SZ="$$(stty size 2>/dev/null)"' >> $(TARGET_A68)
	@echo '  if [ -n "$$SZ" ]; then' >> $(TARGET_A68)
	@echo '    LINES="$${SZ%% *}"' >> $(TARGET_A68)
	@echo '    COLUMNS="$${SZ##* }"' >> $(TARGET_A68)
	@echo '    export LINES COLUMNS' >> $(TARGET_A68)
	@echo '  fi' >> $(TARGET_A68)
	@echo '  OLD_TTY="$$(stty -g 2>/dev/null)"' >> $(TARGET_A68)
	@echo '  stty raw -echo min 0 time 1 2>/dev/null' >> $(TARGET_A68)
	@echo '  trap '\''if [ -n "$$OLD_TTY" ]; then \' >> $(TARGET_A68)
	@echo '    stty "$$OLD_TTY" 2>/dev/null || \' >> $(TARGET_A68)
	@echo '    stty sane 2>/dev/null; \' >> $(TARGET_A68)
	@echo '  fi'\'' EXIT INT TERM HUP' >> $(TARGET_A68)
	@echo 'fi' >> $(TARGET_A68)
	@echo 'RUN_FLAG=""' >> $(TARGET_A68)
	@echo 'if [ -f "$$SCRIPT_DIR/ports/a68/src/se_a68.so" ]; then' \
		>> $(TARGET_A68)
	@echo '  RUN_FLAG="--rerun"' >> $(TARGET_A68)
	@echo 'else' >> $(TARGET_A68)
	@echo '  RUN_FLAG="-O2"' >> $(TARGET_A68)
	@echo 'fi' >> $(TARGET_A68)
	@echo '"$$A68G" --quiet --heap 67108864 $$RUN_FLAG \' >> $(TARGET_A68)
	@echo '  "$$SCRIPT_DIR/ports/a68/src/se_a68.a68" \' >> $(TARGET_A68)
	@echo '  -- "$$@"' >> $(TARGET_A68)
	@echo 'RC=$$?' >> $(TARGET_A68)
	@echo 'if [ -n "$$OLD_TTY" ]; then' >> $(TARGET_A68)
	@echo '  stty "$$OLD_TTY" 2>/dev/null || \' >> $(TARGET_A68)
	@echo '  stty sane 2>/dev/null' >> $(TARGET_A68)
	@echo 'fi' >> $(TARGET_A68)
	@echo 'exit $$RC' >> $(TARGET_A68)
	@chmod +x $(TARGET_A68)

$(TARGET_GO): $(GO_SRCS)
	@echo "==> Compiling $(TARGET_GO) with Go..."
	(cd ports/go && \
		$(GO) build -ldflags="-s -w" -o ../../$(TARGET_GO) ./cmd/se-go)

$(TARGET_LISP): $(LISP_SRCS)
	@echo "==> Compiling $(TARGET_LISP) with SBCL..."
	$(SBCL) --noinform --non-interactive \
		--load ports/lisp/build.lisp

$(PERL_BRIDGE_SO): $(PERL_BRIDGE_SRC) src/include/se_plugin_abi.h
	@echo "==> Compiling Perl plugin bridge ($@)..."
	mkdir -p $(dir $@)
	$(CC) -shared -fPIC -O2 -Wall -Wextra \
		$$(perl -MExtUtils::Embed -e ccopts) \
		-Isrc/include \
		$< -o $@ -ldl

$(TARGET_PERL): $(PERL_SRCS) $(PERL_BRIDGE_SO)
	@echo "==> Generating $(TARGET_PERL) launcher..."
	cp -f ports/perl/bin/se-pl $(TARGET_PERL)
	chmod +x $(TARGET_PERL)

$(TARGET_FORTRAN): $(FORTRAN_SRCS)
	@echo "==> Compiling $(TARGET_FORTRAN) with GFortran..."
	mkdir -p ports/fortran/build
	$(GFORTRAN) -O2 -c ports/fortran/src/se_constants.f90 \
		-Jports/fortran/build -Iports/fortran/build \
		-o ports/fortran/build/se_constants.o
	$(GFORTRAN) -O2 -c ports/fortran/src/se_c_posix.f90 \
		-Jports/fortran/build -Iports/fortran/build \
		-o ports/fortran/build/se_c_posix.o
	$(GFORTRAN) -O2 -c ports/fortran/src/se_config.f90 \
		-Jports/fortran/build -Iports/fortran/build \
		-o ports/fortran/build/se_config.o
	$(GFORTRAN) -O2 -c ports/fortran/src/se_hal.f90 \
		-Jports/fortran/build -Iports/fortran/build \
		-o ports/fortran/build/se_hal.o
	$(GFORTRAN) -O2 -c ports/fortran/src/se_buffer.f90 \
		-Jports/fortran/build -Iports/fortran/build \
		-o ports/fortran/build/se_buffer.o
	$(GFORTRAN) -O2 -c ports/fortran/src/se_fileio.f90 \
		-Jports/fortran/build -Iports/fortran/build \
		-o ports/fortran/build/se_fileio.o
	$(GFORTRAN) -O2 -c ports/fortran/src/se_block.f90 \
		-Jports/fortran/build -Iports/fortran/build \
		-o ports/fortran/build/se_block.o
	$(GFORTRAN) -O2 -c ports/fortran/src/se_beautify.f90 \
		-Jports/fortran/build -Iports/fortran/build \
		-o ports/fortran/build/se_beautify.o
	$(GFORTRAN) -O2 -c ports/fortran/src/se_ui_modal.f90 \
		-Jports/fortran/build -Iports/fortran/build \
		-o ports/fortran/build/se_ui_modal.o
	$(GFORTRAN) -O2 -c ports/fortran/src/se_ui_render.f90 \
		-Jports/fortran/build -Iports/fortran/build \
		-o ports/fortran/build/se_ui_render.o
	$(GFORTRAN) -O2 -c ports/fortran/src/se_search.f90 \
		-Jports/fortran/build -Iports/fortran/build \
		-o ports/fortran/build/se_search.o
	$(GFORTRAN) -O2 -c ports/fortran/src/se_ui_browser.f90 \
		-Jports/fortran/build -Iports/fortran/build \
		-o ports/fortran/build/se_ui_browser.o
	$(GFORTRAN) -O2 -c ports/fortran/src/se_plugin_mgr.f90 \
		-Jports/fortran/build -Iports/fortran/build \
		-o ports/fortran/build/se_plugin_mgr.o
	$(GFORTRAN) -O2 -c ports/fortran/src/se_editor.f90 \
		-Jports/fortran/build -Iports/fortran/build \
		-o ports/fortran/build/se_editor.o
	$(GFORTRAN) -O2 -c ports/fortran/src/se_for.f90 \
		-Jports/fortran/build -Iports/fortran/build \
		-o ports/fortran/build/se_for.o
	$(GFORTRAN) -O2 ports/fortran/build/se_constants.o \
		ports/fortran/build/se_c_posix.o \
		ports/fortran/build/se_config.o \
		ports/fortran/build/se_hal.o \
		ports/fortran/build/se_buffer.o \
		ports/fortran/build/se_fileio.o \
		ports/fortran/build/se_block.o \
		ports/fortran/build/se_beautify.o \
		ports/fortran/build/se_ui_modal.o \
		ports/fortran/build/se_ui_render.o \
		ports/fortran/build/se_search.o \
		ports/fortran/build/se_ui_browser.o \
		ports/fortran/build/se_plugin_mgr.o \
		ports/fortran/build/se_editor.o \
		ports/fortran/build/se_for.o \
		-ldl -o $(TARGET_FORTRAN)

$(TARGET_CPP): $(CPP_SRCS) $(CPP_HEADERS)
	@echo "==> Compiling $(TARGET_CPP) with $(CXX)..."
	$(CXX) $(CXXFLAGS) -o $(TARGET_CPP) $(CPP_SRCS) -ldl

$(JAVA_JNI_LIB): $(JAVA_C_SRCS)
	@echo "==> Compiling $(JAVA_JNI_LIB)..."
	mkdir -p ports/java/build
	$(CC) $(CFLAGS) -fPIC -shared -Isrc/include \
		-I$(JAVA_INCLUDE) -I$(JAVA_INCLUDE)/linux \
		-o $(JAVA_JNI_LIB) $(JAVA_C_SRCS) -ldl

$(TARGET_JAVA): $(JAVA_SRCS) $(JAVA_JNI_LIB)
	@echo "==> Compiling $(TARGET_JAVA) with $(JAVAC)..."
	mkdir -p ports/java/build
	$(JAVAC) -d ports/java/build $(JAVA_SRCS)
	cp -f ports/java/bin/se-java $(TARGET_JAVA)
	chmod +x $(TARGET_JAVA)

se-next-cpm: $(TARGET_NEXT_CPM)

se-next-native: $(TARGET_NEXT_NEX) $(TARGET_NEXT_DOT)

SE_ASM_CORE_DEPS = src/SE_VERSION tools/gen_se_version.py \
	$(wildcard src/core/*.asm) \
	$(filter-out src/include/se_version.inc,$(wildcard src/include/*.inc))
SE_CPM_DEPS = $(ASM_SRC) $(SE_ASM_CORE_DEPS) $(wildcard src/hal/cpm/*.asm)
SE_NEXT_CPM_DEPS = $(ASM_SRC_NEXT_CPM) $(SE_ASM_CORE_DEPS) \
	$(wildcard src/hal/next_cpm/*.asm)
SE_NEXT_NAT_DEPS = $(ASM_SRC_NEXT) $(SE_ASM_CORE_DEPS) \
	$(wildcard src/hal/next_native/*.asm) tools/next_hello/font8x8.inc \
	tools/build_nex.py

$(TARGET): $(SE_CPM_DEPS)
	@python3 tools/gen_se_version.py
	@echo "==> Assembling $(TARGET) with z88dk-z80asm..."
	$(Z80ASM) -b -m -s -o=$(TARGET) $(ASM_SRC)
	@echo "==> Auditing CCP preservation and page alignment margin..."
	python3 check_ccp.py $(TARGET)

$(TARGET_NEXT_CPM): $(SE_NEXT_CPM_DEPS)
	@python3 tools/gen_se_version.py
	@echo "==> Assembling $(TARGET_NEXT_CPM) with z88dk-z80asm..."
	$(Z80ASM) -b -m -s -o=$(TARGET_NEXT_CPM) $(ASM_SRC_NEXT_CPM)
	@echo "==> Auditing $(TARGET_NEXT_CPM) CCP preservation and margin..."
	python3 check_ccp.py $(TARGET_NEXT_CPM)

$(TARGET_NEXT_NEX): $(SE_NEXT_NAT_DEPS)
	@python3 tools/gen_se_version.py
	@echo "==> Assembling $(TARGET_NEXT_NEX) with z88dk-z80asm..."
	$(Z80ASM) -b -m -s -o=SE_NEX.BIN $(ASM_SRC_NEXT)
	python3 tools/build_nex.py --bin SE_NEX.BIN --map SE_NEX.map \
		--out $(TARGET_NEXT_NEX)

$(TARGET_NEXT_DOT): $(SE_NEXT_NAT_DEPS)
	@python3 tools/gen_se_version.py
	@echo "==> Assembling $(TARGET_NEXT_DOT) with z88dk-z80asm..."
	$(Z80ASM) -DNEXT_DOT_COMMAND -b -m -s -o=dot_se.bin $(ASM_SRC_NEXT)
	cp -f dot_se.bin $(TARGET_NEXT_DOT)
	cp -f dot_se.bin SE

hello-nex: $(TARGET_NEXT_HELLO)

$(TARGET_NEXT_HELLO): tools/next_hello/hello.asm \
	tools/next_hello/font8x8.inc tools/next_hello/build_hello_nex.py
	@echo "==> Assembling $(TARGET_NEXT_HELLO) with z88dk-z80asm..."
	$(Z80ASM) -b -m -s -o=tools/next_hello/hello.bin \
		tools/next_hello/hello.asm
	python3 tools/next_hello/build_hello_nex.py \
		--bin tools/next_hello/hello.bin --out $(TARGET_NEXT_HELLO)

check-ccp:
	@echo "==> Auditing CCP preservation and page alignment margin..."
	python3 check_ccp.py $(TARGET)
	python3 check_ccp.py $(TARGET_NEXT_CPM)
	python3 check_ccp.py $(TARGET_SEC)

check-tpa: $(TARGET)
	@echo "==> Checking $(TARGET) memory footprint against TPA..."
	python3 check_tpa.py $(TARGET)

check-plugins:
	@echo "==> Checking plugin binaries and ABI conformance..."
	python3 check_plugin.py --all

check-lines:
	@echo "==> Checking for lines exceeding 80 characters..."
	python3 check_line_length.py

check-security:
	@echo "==> Auditing Python scripts for security & backdoor patterns..."
	python3 check_py_security.py
	@echo "==> Auditing non-Python repo files (polyglot security)..."
	python3 check_repo_security.py

check-repo-security:
	@echo "==> Auditing non-Python repo files (polyglot security)..."
	python3 check_repo_security.py

plugins:
	@echo "==> Building plugins (4K, 8K, 16K, 32K)..."
	TOOLS_DIR="$(TOOLS_ROOT)" TOOL_DIR="$(TOOLS_ROOT)" \
		python3 plugins/build_plugins.py
	@echo "==> Building FAT plugin (FATFS.PRL, FATTEST.COM)..."
	$(MAKE) -C plugins/fat TOOLS_DIR="$(TOOLS_ROOT)" \
		TOOL_DIR="$(TOOLS_ROOT)" all
	cp -f plugins/fat/FATFS.PRL plugins/FATFS.PRL
	@python3 tools/plugin_versions.py --summary cpm

git-com: GIT.COM

GIT.COM: tools/git_cpm/git.asm tools/cpnet_crypto/cpnet_crypto.inc \
         tools/git_cpm/gen_git_version.py
	@python3 tools/git_cpm/gen_git_version.py
	@echo "==> Assembling GIT.COM (CP/NET-GIT standalone utility)..."
	$(Z80ASM) -b -o=GIT.COM tools/git_cpm/git.asm

next-wifi: NEXTWIFI.COM CPNETW.COM GITNEXT.COM GIT.NEX

git-nex: GIT.NEX

GIT.NEX: tools/git_cpm/git.asm tools/cpnet_crypto/cpnet_crypto.inc \
         tools/git_cpm/gen_git_version.py tools/git_nex/git_nex_hal.asm \
         tools/git_nex/git_nex_wifi.asm \
         src/hal/next_native/hal_next_esx_tramp.asm \
         src/hal/next_native/hal_next_keyboard.asm \
         tools/next_hello/font8x8.inc tools/build_nex.py
	@python3 tools/git_cpm/gen_git_version.py
	@echo "==> Assembling GIT.NEX (NextZXOS Native WiFi Git client)..."
	$(Z80ASM) -DTARGET_NEXT_CPM -DTARGET_NEXT_NATIVE -b -m -s \
		-o=GIT_NEX.BIN tools/git_cpm/git.asm
	python3 tools/build_nex.py --bin GIT_NEX.BIN --map GIT_NEX.map \
		--out GIT.NEX

NEXTWIFI.COM: tools/next_wifi/nextwifi.asm tools/next_wifi/next_uart.inc \
              tools/cpnet_crypto/cpnet_crypto.inc
	@echo "==> Assembling NEXTWIFI.COM (NextCPM WiFi CP/NET-SEC tunnel)..."
	$(Z80ASM) -DTARGET_NEXT_CPM -b -o=NEXTWIFI.COM \
		tools/next_wifi/nextwifi.asm

CPNETW.COM: tools/next_wifi/cpnetw.asm tools/next_wifi/next_uart.inc \
            tools/cpnet_crypto/cpnet_crypto.inc
	@echo "==> Assembling CPNETW.COM (NextCPM WiFi file client)..."
	$(Z80ASM) -DTARGET_NEXT_CPM -DCRYPTO_NO_X25519 -b -o=CPNETW.COM \
		tools/next_wifi/cpnetw.asm

GITNEXT.COM: tools/git_cpm/git.asm tools/cpnet_crypto/cpnet_crypto.inc \
             tools/git_cpm/gen_git_version.py
	@python3 tools/git_cpm/gen_git_version.py
	@echo "==> Assembling GITNEXT.COM (NextCPM WiFi CP/NET-GIT client)..."
	$(Z80ASM) -DTARGET_NEXT_CPM -b -o=GITNEXT.COM tools/git_cpm/git.asm

crc32-com: CRC32.COM

CRC32.COM: tools/crc32_cpm/crc32.asm
	@echo "==> Assembling CRC32.COM (CP/M fast CRC32 scanner)..."
	$(Z80ASM) -b -o=CRC32.COM tools/crc32_cpm/crc32.asm

GREP_SRCS = tools/grep_cpm/grep_main.c tools/grep_cpm/grep_io.c \
	tools/grep_cpm/grep_match.c tools/grep_cpm/grep_bdos.c \
	tools/grep_cpm/grep_fat.c tools/grep_cpm/grep_net.c \
	tools/grep_cpm/grep_ff.c
GREP_HDRS = tools/grep_cpm/grep_cpm.h tools/grep_cpm/ffconf.h \
	plugins/fat/source/ff.c plugins/fat/source/diskio.c

grep-com: GREP.COM

GREP.COM: $(GREP_SRCS) $(GREP_HDRS) tools/grep_cpm/gen_grep_version.py
	@python3 tools/grep_cpm/gen_grep_version.py
	@echo "==> Compiling GREP.COM (CP/M + FAT U2/U4 + CP/NET grep)..."
	$(ZCC) $(CZ_ZCC_FLG) -Itools/grep_cpm -Iplugins/fat/source \
		-o GREP.COM $(GREP_SRCS)
	python3 check_ccp.py GREP.COM

CZVER_HDR   = tools/secz80/src/cz80_ver.h
SEZOPT_HDRS = tools/secz80/src/cz80_defs.h $(CZVER_HDR)
SEZP1_HDRS  = tools/secz80/src/cz80_obj.h tools/secz80/src/cz80_ir.h \
	tools/secz80/src/cz80_p1.h $(CZFAR_HDR) $(CZVER_HDR)
SEZP1_SRCS  = tools/secz80/src/cz80_bio.c tools/secz80/src/cz80_far.c \
	tools/secz80/src/czp1_io.c tools/secz80/src/czp1_lex.c \
	tools/secz80/src/czp1_expr.c tools/secz80/src/czp1_stmt.c \
	tools/secz80/src/czp1_main.c
SEZCG_HDRS  = tools/secz80/src/cz80_obj.h tools/secz80/src/cz80_ir.h \
	$(CZFAR_HDR) $(CZVER_HDR)
SEZCG_SRCS  = tools/secz80/src/cz80_bio.c tools/secz80/src/cz80_far.c \
	tools/secz80/src/czcg_main.c

SEZOPT_SRCS = tools/secz80/src/cz80_io.c tools/secz80/src/cz80_far.c \
	tools/secz80/src/czopt_main.c
CZOBJ_HDR  = tools/secz80/src/cz80_obj.h $(CZVER_HDR)
CZFAR_HDR  = tools/secz80/src/cz80_far.h
CZBIO_SRC  = tools/secz80/src/cz80_bio.c
SEZCPP_SRCS = $(CZBIO_SRC) tools/secz80/src/cz80_far.c \
	tools/secz80/src/czcpp_main.c
SEZAS_SRCS  = $(CZBIO_SRC) tools/secz80/src/cz80_far.c \
	tools/secz80/src/czas_main.c
SEZLD_SRCS  = $(CZBIO_SRC) tools/secz80/src/cz80_far.c \
	tools/secz80/src/czld_main.c
SEZAR_SRCS  = $(CZBIO_SRC) tools/secz80/src/czar_main.c
SEZPRL_SRCS = $(CZBIO_SRC) tools/secz80/src/czprl_main.c
CZDRV_SRCS = $(CZBIO_SRC) tools/secz80/src/cz80_drv.c
CZ_ZCC_FLG = +cpm -compiler=sccz80 -O3 -create-app -m \
	-pragma-define:CRT_TRIM_BSS=1 \
	-pragma-define:REGISTER_SP=0xD000 \
	-pragma-define:CRT_ENABLE_COMMANDLINE=0 \
	-pragma-define:CRT_COMMANDLINE_REDIRECTION=0 \
	-pragma-define:CLIB_OPEN_MAX=0 \
	-pragma-define:CLIB_FOPEN_MAX=0 \
	-pragma-define:CLIB_EXIT_STACK_SIZE=0 \
	-pragma-define:CRT_ENABLE_STDIO=0 \
	-pragma-define:CRT_ON_EXIT=0 \
	-pragma-output:noprotectmsdos=1 \
	-Itools/secz80/src
CZ_LIB_ASMS = $(filter-out tools/secz80/lib/crt0.asm,\
	$(sort $(wildcard tools/secz80/lib/*.asm)))
CZ_LIB_OBJS = $(patsubst %.asm,%.OBJ,$(CZ_LIB_ASMS))
CZ_FLT_SRCS = $(sort $(wildcard tools/secz80/libfloat/*.c))
CZ_FLT_OBJS = $(patsubst %.c,%.OBJ,$(CZ_FLT_SRCS))

$(CZVER_HDR): tools/secz80/SECZ80_VERSION tools/secz80/gen_secz80_version.py
	@python3 tools/secz80/gen_secz80_version.py

.PHONY: secz80 sec-secz80 secz80-dist test-secz80
secz80:
	@python3 tools/secz80/gen_secz80_version.py
	@$(MAKE) sezcpp SEZCPP.COM sezp1 SEZP1.COM sezcg SEZCG.COM \
		sezopt SEZOPT.COM sezas SEZAS.COM \
		sezld SEZLD.COM sezar SEZAR.COM sezprl SEZPRL.COM \
		sezcc SECZ80.COM \
		tools/secz80/lib/CRT0.OBJ tools/secz80/lib/CRT0_PRL.OBJ \
		tools/secz80/lib/SECTRM.OBJ \
		tools/secz80/lib/LIBC.LIB tools/secz80/lib/LIBFLOAT.LIB

sec-secz80: secz80
	@echo "==> Compiling SEC.COM with SECZ80 toolchain..."
	python3 tools/secz80/build_sec_secz80.py

secz80-dist: secz80 SE.COM plugins
	@echo "==> Packaging SECZ80 CP/M-80 release bundle (dist/secz80)..."
	python3 tools/secz80/package_dist.py --out dist/secz80 \
		--image dist/secz80/secz80_cpm.img

sezcpp: $(SEZCPP_SRCS) $(CZOBJ_HDR) $(CZFAR_HDR)
	@echo "==> Compiling sezcpp (host Linux C89)..."
	$(CC) -std=c89 -Wall -Wextra -Werror -O2 -Itools/secz80/src \
		-o sezcpp $(SEZCPP_SRCS)

SEZCPP.COM: $(SEZCPP_SRCS) $(CZOBJ_HDR) $(CZFAR_HDR)
	@echo "==> Compiling SEZCPP.COM with zcc -compiler=sccz80 +cpm..."
	$(ZCC) $(CZ_ZCC_FLG) -o SEZCPP.COM $(SEZCPP_SRCS)
	python3 check_ccp.py SEZCPP.COM

sezopt: $(SEZOPT_SRCS) $(SEZOPT_HDRS) $(CZFAR_HDR)
	@echo "==> Compiling sezopt (host Linux C89)..."
	$(CC) -std=c89 -Wall -Wextra -Werror -O2 -Itools/secz80/src \
		-o sezopt $(SEZOPT_SRCS)

SEZOPT.COM: $(SEZOPT_SRCS) $(SEZOPT_HDRS) $(CZFAR_HDR)
	@echo "==> Compiling SEZOPT.COM with zcc -compiler=sccz80 +cpm..."
	$(ZCC) $(CZ_ZCC_FLG) -o SEZOPT.COM $(SEZOPT_SRCS)
	python3 check_ccp.py SEZOPT.COM

sezas: $(SEZAS_SRCS) $(CZOBJ_HDR) $(CZFAR_HDR)
	@echo "==> Compiling sezas (host Linux C89)..."
	$(CC) -std=c89 -Wall -Wextra -Werror -O2 -Itools/secz80/src \
		-o sezas $(SEZAS_SRCS)

SEZAS.COM: $(SEZAS_SRCS) $(CZOBJ_HDR) $(CZFAR_HDR)
	@echo "==> Compiling SEZAS.COM with zcc -compiler=sccz80 +cpm..."
	$(ZCC) $(CZ_ZCC_FLG) -o SEZAS.COM $(SEZAS_SRCS)
	python3 check_ccp.py SEZAS.COM

sezld: $(SEZLD_SRCS) $(CZOBJ_HDR) $(CZFAR_HDR)
	@echo "==> Compiling sezld (host Linux C89)..."
	$(CC) -std=c89 -Wall -Wextra -Werror -O2 -Itools/secz80/src \
		-o sezld $(SEZLD_SRCS)

SEZLD.COM: $(SEZLD_SRCS) $(CZOBJ_HDR) $(CZFAR_HDR)
	@echo "==> Compiling SEZLD.COM with zcc -compiler=sccz80 +cpm..."
	$(ZCC) $(CZ_ZCC_FLG) -o SEZLD.COM $(SEZLD_SRCS)
	python3 check_ccp.py SEZLD.COM

sezar: $(SEZAR_SRCS) $(CZOBJ_HDR)
	@echo "==> Compiling sezar (host Linux C89)..."
	$(CC) -std=c89 -Wall -Wextra -Werror -O2 -Itools/secz80/src \
		-o sezar $(SEZAR_SRCS)

SEZAR.COM: $(SEZAR_SRCS) $(CZOBJ_HDR)
	@echo "==> Compiling SEZAR.COM with zcc -compiler=sccz80 +cpm..."
	$(ZCC) $(CZ_ZCC_FLG) -o SEZAR.COM $(SEZAR_SRCS)
	python3 check_ccp.py SEZAR.COM

sezprl: $(SEZPRL_SRCS) $(CZOBJ_HDR)
	@echo "==> Compiling sezprl (host Linux C89)..."
	$(CC) -std=c89 -Wall -Wextra -Werror -O2 -Itools/secz80/src \
		-o sezprl $(SEZPRL_SRCS)

SEZPRL.COM: $(SEZPRL_SRCS) $(CZOBJ_HDR)
	@echo "==> Compiling SEZPRL.COM with zcc -compiler=sccz80 +cpm..."
	$(ZCC) $(CZ_ZCC_FLG) -o SEZPRL.COM $(SEZPRL_SRCS)
	python3 check_ccp.py SEZPRL.COM

sezcc: $(CZDRV_SRCS) $(CZOBJ_HDR)
	@echo "==> Compiling sezcc driver (host Linux C89)..."
	$(CC) -std=c89 -Wall -Wextra -Werror -O2 -Itools/secz80/src \
		-o sezcc $(CZDRV_SRCS)

SECZ80.COM: $(CZDRV_SRCS) $(CZOBJ_HDR)
	@echo "==> Compiling SECZ80.COM with zcc -compiler=sccz80 +cpm..."
	$(ZCC) $(CZ_ZCC_FLG) -o SECZ80.COM $(CZDRV_SRCS)
	python3 check_ccp.py SECZ80.COM

tools/secz80/lib/CRT0.OBJ: tools/secz80/lib/crt0.asm sezas
	./sezas -o $@ $<

tools/secz80/lib/CRT0_PRL.OBJ: tools/secz80/crt/crt0_prl.asm sezas
	./sezas -o $@ $<

tools/secz80/lib/SECTRM.OBJ: tools/secz80/sec_hal_tramp.asm sezas
	./sezas -o $@ $<

tools/secz80/lib/%.OBJ: tools/secz80/lib/%.asm sezas
	./sezas -o $@ $<

tools/secz80/lib/LIBC.LIB: $(CZ_LIB_OBJS) sezar
	@echo "==> Archiving modular LIBC.LIB ($(words $(CZ_LIB_OBJS)) mods)..."
	./sezar r $@ $(CZ_LIB_OBJS)

tools/secz80/libfloat/%.OBJ: tools/secz80/libfloat/%.c \
		sezcc sezcpp sezp1 sezcg sezopt sezas
	./sezcc -O1 -c -I tools/secz80/include -o $@ $<

tools/secz80/lib/LIBFLOAT.LIB: $(CZ_FLT_OBJS) sezar
	@echo "==> Archiving LIBFLOAT.LIB ($(words $(CZ_FLT_OBJS)) mods)..."
	./sezar r $@ $(CZ_FLT_OBJS)

sezp1: $(SEZP1_SRCS) $(SEZP1_HDRS)
	@echo "==> Compiling sezp1 (host Linux C89)..."
	$(CC) -std=c89 -Wall -Wextra -Werror -O2 -Itools/secz80/src \
		-o sezp1 $(SEZP1_SRCS)

SEZP1.COM: $(SEZP1_SRCS) $(SEZP1_HDRS)
	@echo "==> Compiling SEZP1.COM with zcc -compiler=sccz80 +cpm..."
	$(ZCC) $(CZ_ZCC_FLG) -o SEZP1.COM $(SEZP1_SRCS)
	python3 check_ccp.py SEZP1.COM

sezcg: $(SEZCG_SRCS) $(SEZCG_HDRS)
	@echo "==> Compiling sezcg (host Linux C89)..."
	$(CC) -std=c89 -Wall -Wextra -Werror -O2 -Itools/secz80/src \
		-o sezcg $(SEZCG_SRCS)

SEZCG.COM: $(SEZCG_SRCS) $(SEZCG_HDRS)
	@echo "==> Compiling SEZCG.COM with zcc -compiler=sccz80 +cpm..."
	$(ZCC) $(CZ_ZCC_FLG) -o SEZCG.COM $(SEZCG_SRCS)
	python3 check_ccp.py SEZCG.COM

test-secz80: secz80 plugins
	@echo "==> Running SECZ80 Phases 1-5 differential & plugin suites..."
	python3 tests/test_secz80_phase1.py
	python3 tests/test_secz80_phase2.py
	python3 tests/test_secz80_phase3.py
	python3 tests/test_secz80_phase4.py
	python3 tests/test_secz80_phase5.py

$(IMAGE):
	@mkdir -p $(IMAGE_DIR)
	@echo "==> Initializing workspace-isolated disk image..."
	cp --sparse=always $(GOLDEN_IMAGE) $(IMAGE)
	chmod 644 $(IMAGE)

init-image: $(IMAGE)

clean-image:
	rm -rf $(IMAGE_DIR)

image: $(IMAGE) $(TARGET) $(TARGET_SEC) $(TARGET_NEXT_CPM) plugins
	@echo "==> Injecting binaries & plugins into hd1k image (0 & 3)..."
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:SE.COM 0:se.com 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) $(TARGET) 0:SE.COM
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:SEC.COM 0:sec.com 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) $(TARGET_SEC) 0:SEC.COM
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:SE_NEXT.COM 0:se_next.com \
		2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) $(TARGET_NEXT_CPM) 0:SE_NEXT.COM
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:PLUGIN.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/PLUGIN.PRL 0:PLUGIN.PRL
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:PLUGIN.CFG 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/PLUGIN.CFG 0:PLUGIN.CFG
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:ROT13.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/ROT13.PRL 0:ROT13.PRL
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:WORDCNT.OVL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/WORDCNT.OVL 0:WORDCNT.OVL
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:BEAUTIFY.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/BEAUTIFY.PRL 0:BEAUTIFY.PRL
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:MIDPLUG.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/MIDPLUG.PRL 0:MIDPLUG.PRL
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:HALFPLUG.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/HALFPLUG.PRL 0:HALFPLUG.PRL
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:BIGPLUG.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/BIGPLUG.PRL 0:BIGPLUG.PRL
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:FATFS.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/fat/FATFS.PRL 0:FATFS.PRL
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:NEXTFS.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/NEXTFS.PRL 0:NEXTFS.PRL
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:MARKDOWN.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/MARKDOWN.PRL 0:MARKDOWN.PRL
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:ASMCONV.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/ASMCONV.PRL 0:ASMCONV.PRL
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:DIFF.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/DIFF.PRL 0:DIFF.PRL
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:FATTEST.COM 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/fat/FATTEST.COM 0:FATTEST.COM
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:VFSTEST.COM 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/fat/VFSTEST.COM 0:VFSTEST.COM
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:HIBERN.OVL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/HIBERN.OVL 0:HIBERN.OVL
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:HELP.OVL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/HELP.OVL 0:HELP.OVL
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:HELPNEXT.OVL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) plugins/HELPNEXT.OVL 0:HELPNEXT.OVL
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:2.TXT 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) examples/2.TXT 0:2.TXT
	$(CPMRM) -f wbw_hd1k_0 $(IMAGE) 0:DEMO.MD 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_0 $(IMAGE) examples/DEMO.MD 0:DEMO.MD
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:SE.COM 0:se.com 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) $(TARGET) 0:SE.COM
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:SEC.COM 0:sec.com 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) $(TARGET_SEC) 0:SEC.COM
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:SE_NEXT.COM 0:se_next.com \
		2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) $(TARGET_NEXT_CPM) 0:SE_NEXT.COM
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:PLUGIN.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/PLUGIN.PRL 0:PLUGIN.PRL
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:PLUGIN.CFG 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/PLUGIN.CFG 0:PLUGIN.CFG
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:ROT13.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/ROT13.PRL 0:ROT13.PRL
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:WORDCNT.OVL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/WORDCNT.OVL 0:WORDCNT.OVL
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:BEAUTIFY.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/BEAUTIFY.PRL 0:BEAUTIFY.PRL
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:MIDPLUG.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/MIDPLUG.PRL 0:MIDPLUG.PRL
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:HALFPLUG.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/HALFPLUG.PRL 0:HALFPLUG.PRL
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:BIGPLUG.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/BIGPLUG.PRL 0:BIGPLUG.PRL
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:FATFS.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/fat/FATFS.PRL 0:FATFS.PRL
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:NEXTFS.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/NEXTFS.PRL 0:NEXTFS.PRL
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:MARKDOWN.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/MARKDOWN.PRL 0:MARKDOWN.PRL
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:ASMCONV.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/ASMCONV.PRL 0:ASMCONV.PRL
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:DIFF.PRL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/DIFF.PRL 0:DIFF.PRL
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:FATTEST.COM 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/fat/FATTEST.COM 0:FATTEST.COM
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:VFSTEST.COM 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/fat/VFSTEST.COM 0:VFSTEST.COM
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:HIBERN.OVL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/HIBERN.OVL 0:HIBERN.OVL
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:HELP.OVL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/HELP.OVL 0:HELP.OVL
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:HELPNEXT.OVL 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) plugins/HELPNEXT.OVL 0:HELPNEXT.OVL
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:2.TXT 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) examples/2.TXT 0:2.TXT
	$(CPMRM) -f wbw_hd1k_3 $(IMAGE) 0:DEMO.MD 2>/dev/null || true
	$(CPMCP) -f wbw_hd1k_3 $(IMAGE) examples/DEMO.MD 0:DEMO.MD

next-image: se-next-cpm se-next-native plugins
	@echo "==> Populating ZX Spectrum Next MMC image (tbblue.mmc)..."
	python3 tools/populate_next_disk.py

test: test-sanity

test-sanity: image
	@echo "==> Running fast SE.COM sanity test suite..."
	python3 tests/test_sanity.py

test-sec: image
	@echo "==> Running fast SEC.COM sanity test suite..."
	python3 tests/test_sanity.py --sec

test_editor_headless.py tests/test_editor_headless.py: image
	@echo "==> Running full SE.COM conformity regression test suite..."
	python3 tests/test_editor_headless.py $(ARGS)

test-conformity: test_editor_headless.py

test-paging: image
	@echo "==> Running SE.COM large file paging test suite (3,400 lines)..."
	python3 tests/test_large_file_paging.py

test-config: image
	@echo "==> Running SE.CFG configuration file test suite..."
	python3 tests/test_config_file.py

test-32k: image
	@echo "==> Running 32K document lines test suite..."
	python3 tests/test_32k_lines.py

test-cpm3: image
	@echo "==> Running CP/M 3.1 Z80 emulator test suite..."
	python3 tests/test_cpm3.py

test-plugins: image
	@echo "==> Running CP/M 3 PRL & OVL plugin subsystem test suite..."
	python3 tests/test_plugin_subsystem.py

test-beautifier: image
	@echo "==> Running SE.COM Z80 beautifier plugin test suite..."
	python3 tests/test_beautifier_cpm.py

test-popup: image
	@echo "==> Running SE.COM context-aware plugin popup test suite..."
	python3 tests/test_ctrl_p_popup.py

test-slots: image
	@echo "==> Running SE.COM modular plugin slots test suite..."
	python3 tests/test_plugin_slots.py

test-plugin-cfg: image
	@echo "==> Running SE.COM PLUGIN.CFG save & autoload test suite..."
	python3 tests/test_plugin_cfg_save_reload.py

test-fatfs:
	@echo "==> Running FATFS plugin build and structure test suite..."
	python3 tests/test_fatfs_plugin.py

test-fatfs-slot: image
	@echo "==> Running FATFS 32KB plugin slot integration test suite..."
	python3 tests/test_fatfs_slot.py

test-fatfs-vfs: image
	@echo "==> Running FATFS headless VFS integration test suite..."
	PATH="$(TOOLS_ROOT)/dosfstools/usr/sbin:$$PATH" \
		python3 tests/test_fatfs_vfs.py

test-fatfs-hook: image
	@echo "==> Running FATFS Phase 2 VFS hook & status bar test suite..."
	python3 tests/test_fatfs_vfs_hook.py

test-next: se-next-cpm se-next-native plugins
	@echo "==> Running ZX Spectrum Next multi-target test suite..."
	PATH="$(TOOLS_ROOT)/mtools/usr/bin:$$PATH" \
		python3 tests/test_next_targets.py

test-nextcpm-reg: se-next-cpm plugins
	@echo "==> Running NextCPM end-to-end regression test suite..."
	PATH="$(TOOLS_ROOT)/mtools/usr/bin:$$PATH" \
		python3 tests/test_nextcpm_regression.py

demo-next: se-next-cpm se-next-native
	@echo "==> Running live ZX Spectrum Next emulator demo..."
	python3 tools/demo_next.py --target all

test-linux: $(TARGET_LINUX) $(MARKDOWN_SO) $(BEAUTIFY_SO) \
	$(ROT13_SO) $(WORDCNT_SO) $(ASMCONV_SO) $(FILEMGR_SO) $(Z80ASM_SO)
	@echo "==> Running Linux Native Profile automated test suite..."
	python3 tests/test_linux_native.py
	python3 tests/test_browser_file_management.py
	python3 tests/test_linux_plugins.py
	python3 tests/test_linux_markdown_plugin.py
	python3 tests/test_linux_beautify_plugin.py
	python3 tests/test_linux_rot13_plugin.py
	python3 tests/test_linux_wordcnt_plugin.py
	python3 tests/test_linux_filemgr_plugin.py
	python3 tests/test_linux_z80asm_plugin.py
	python3 tests/test_asmconv_plugin.py
	python3 tests/test_asmconv_inconsistent_conv.py

test-asmconv: $(TARGET_LINUX) $(ASMCONV_SO)
	@echo "==> Running ASMCONV plugin automated test suite..."
	python3 tests/test_asmconv_plugin.py
	python3 tests/test_asmconv_inconsistent_conv.py

test-rust: $(TARGET_RUST)
	@echo "==> Running Linux Native Rust Profile automated test suite..."
	python3 tests/test_linux_native.py --rust

test-pascal: $(TARGET_PASCAL)
	@echo "==> Running Linux Native Pascal Profile automated test suite..."
	python3 tests/test_linux_native.py --pascal

test-ada: $(TARGET_ADA)
	@echo "==> Running Linux Native Ada Profile automated test suite..."
	python3 tests/test_linux_native.py --ada

test-a68: $(TARGET_A68)
	@echo "==> Running Linux Native Algol-68 Profile test suite..."
	python3 tests/test_linux_native.py --a68

test-go: $(TARGET_GO)
	@echo "==> Running Linux Native Go Profile test suite..."
	python3 tests/test_linux_native.py --go

test-lisp: $(TARGET_LISP)
	@echo "==> Running Linux Native Lisp Profile test suite..."
	python3 tests/test_linux_native.py --lisp

test-perl: $(TARGET_PERL)
	@echo "==> Running Linux Native Perl Profile test suite..."
	python3 tests/test_linux_native.py --pl
	python3 tests/test_browser_file_management.py --pl
	python3 tests/test_directory_navigation.py --pl
	python3 tests/test_shell_terminal_restore.py --pl

test-pl: test-perl

test-for: $(TARGET_FORTRAN)
	@echo "==> Running Linux Native Fortran Profile test suite..."
	python3 tests/test_linux_native.py --for
	python3 tests/test_directory_navigation.py --for
	python3 tests/test_shell_terminal_restore.py --for

test-fortran: test-for

test-cpp: $(TARGET_CPP)
	@echo "==> Running Linux Native C++ Profile test suite..."
	python3 tests/test_linux_native.py --cpp
	python3 tests/test_directory_navigation.py --se-cpp
	python3 tests/test_shell_terminal_restore.py --cpp

test-se-cpp: test-cpp

test-java: $(TARGET_JAVA)
	@echo "==> Running Linux Native Java Profile test suite..."
	python3 tests/test_shell_terminal_restore.py --java
	python3 tests/test_directory_navigation.py --java
	python3 tests/test_browser_file_management.py --java
	python3 tests/test_linux_native.py --java

test-tour: $(TARGET_LINUX)
	@echo "==> Running cross-profile screen tour regression suite..."
	python3 tests/test_screen_tour.py --linux \
		--compare tests/golden_screen_tour.txt

test-silver-tour: $(TARGET_LINUX)
	@echo "==> Running tour regression against silver reference..."
	python3 tests/test_screen_tour.py --linux --silver

record-tour: image
	@echo "==> Recording golden reference screen tour on CP/M SE.COM..."
	python3 tests/test_screen_tour.py --cpm \
		--record tests/golden_screen_tour.txt

record-silver-tour: $(TARGET_LINUX)
	@echo "==> Recording silver reference screen tour on Linux C native..."
	python3 tests/test_screen_tour.py --linux \
		--record tests/silver_linux_screen_tour.txt
	ln -sf silver_linux_screen_tour.txt tests/silver_screen_tour.txt

test-monkey: image
	@echo "==> Running SE.COM drunken monkey chaos test suite..."
	python3 tests/test_drunken_monkey.py --steps $(or $(STEPS),50)

view-monkey:
	@echo "==> Launching interactive drunken monkey session viewer..."
	python3 tools/monkey_viewer.py \
		$(or $(SESSION),tests/monkey_session_sample.json)

se-py:
	@echo "==> Running native Python SE editor..."
	python3 ports/python/bin/se $(ARGS)

test-py: plugins-linux
	@echo "==> Running native Python SE test suite..."
	python3 tests/test_python_port.py

test-ui-ux-compliance:
	@echo "==> Running UI/UX Design System Compliance test suite..."
	python3 tests/test_ui_ux_compliance.py $(ARGS)

test-full: test-config test-32k test-cpm3 test-conformity test-plugins \
	test-beautifier test-popup test-slots test-plugin-cfg test-fatfs \
	test-fatfs-slot test-fatfs-vfs test-fatfs-hook test-next \
	test-nextcpm-reg test-linux \
	test-rust test-pascal test-ada test-a68 test-sec test-paging \
	test-monkey test-py test-ui-ux-compliance


clean:
	rm -f $(TARGET) $(TARGET_SEC) $(TARGET_LINUX) $(TARGET_RUST) \
		$(TARGET_GO) $(TARGET_LISP) $(TARGET_PERL) $(TARGET_FORTRAN) \
		$(TARGET_CPP) $(TARGET_JAVA) ports/java/build/*.class \
		ports/java/build/*.so \
		ports/fortran/build/*.o ports/fortran/build/*.mod \
		$(TARGET_PASCAL) ports/pascal/build/*.ppu \
		ports/pascal/build/*.o \
		$(TARGET_ADA) ports/ada/build/*.ali ports/ada/build/*.o \
		$(TARGET_A68) ports/a68/src/*.so ports/a68/build/* \
		$(TARGET_NEXT_CPM) $(TARGET_NEXT_NEX) $(TARGET_NEXT_HELLO) \
		SE.nex GIT.COM GIT.NEX GIT_NEX.BIN GIT_NEX.map GIT_NEX.sym \
		CRC32.COM NEXTWIFI.COM CPNETW.COM GITNEXT.COM \
		GREP.COM GREP.map GREP_BSS.bin \
		sezcc SECZ80.COM SECZ80.map SECZ80_BSS.bin \
		sezcpp SEZCPP.COM SEZCPP.map SEZCPP_BSS.bin \
		sezp1 SEZP1.COM SEZP1.map SEZP1_BSS.bin \
		sezcg SEZCG.COM SEZCG.map SEZCG_BSS.bin \
		sezcc1 SEZCC1.COM SEZCC1.map SEZCC1_BSS.bin \
		sezopt SEZOPT.COM SEZOPT.map SEZOPT_BSS.bin \
		sezas SEZAS.COM SEZAS.map SEZAS_BSS.bin \
		sezld SEZLD.COM SEZLD.map SEZLD_BSS.bin \
		sezar SEZAR.COM SEZAR.map SEZAR_BSS.bin \
		sezprl SEZPRL.COM SEZPRL.map SEZPRL_BSS.bin \
		tools/secz80/lib/CRT0.OBJ tools/secz80/lib/CRT0_PRL.OBJ \
		tools/secz80/lib/SECTRM.OBJ \
		tools/secz80/lib/LIBC.LIB \
		tools/secz80/lib/LIBFLOAT.LIB $(CZ_LIB_OBJS) $(CZ_FLT_OBJS) \
		$(CZ_FLT_OBJS:.OBJ=.i) $(CZ_FLT_OBJS:.OBJ=.ir) \
		$(CZ_FLT_OBJS:.OBJ=.s0) $(CZ_FLT_OBJS:.OBJ=.asm) \
		tools/git_cpm/*.o tools/crc32_cpm/*.o tools/next_wifi/*.o \
		tools/next_hello/hello.bin tools/next_hello/hello.o \
		tools/next_hello/hello.map tools/next_hello/hello.sym \
		$(TARGET_NEXT_DOT) SE SE_NEX.BIN dot_se.bin SEC.map *.lst \
		src/*.lst *.obj src/*.obj *.lis *.def *.map *.sym src/*.o \
		src/*.map src/*.sym plugins/*.PRL plugins/*.OVL plugins/*.bin \
		plugins/*.lst plugins/*.sym plugins/*.so \
		plugins/plugin_versions.h plugins/plugin_versions.inc \
		src/include/se_version.inc tools/secz80/src/cz80_ver.h \
		ports/perl/lib/se_plugin_bridge.so
	rm -rf plugins/ver_gen
