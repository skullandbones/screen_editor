# SE Build Environment & Comprehensive Toolchain Setup Guide

This guide describes how to configure the host build environment, set up the
complete `tools/` directory containing all compilers, firmware, and emulators,
build every Screen Editor (SE) variant, execute automated verification suites,
and adhere to project development standards.

> **Setting Up From Scratch?** If configuring a clean host machine from zero,
> see also [`REPLICATION_GUIDE.md`](REPLICATION_GUIDE.md) for host package
> installation commands and initial repository cloning instructions.

---

## 1. System Requirements & Architecture Overview

The Screen Editor build system is engineered for dual-mode flexibility:
1. **Hermetic Workspace `tools/` Installation (Unprivileged / Portable)**:
   Compilers, emulators, runtimes, and firmware packages can reside inside a
   workspace `tools/` directory (e.g. `experiment/tools/`), requiring no root
   (`sudo`) privileges.
2. **Host System Package Installation**:
   Alternatively, standard distribution package managers (Debian, Ubuntu,
   Fedora) can provide system compilers, with the `Makefile` automatically
   falling back to system paths.

### 1.1 Directory Layout

The standard workspace layout maps toolchains relative to repository roots:

```text
experiment/
├── tools/                          # Hermetic toolchains & emulators
│   ├── z88dk/                      # Z80 assembler & C cross-compiler
│   ├── romwbw_src/                 # RomWBW firmware, diskdefs & cpmtools
│   ├── rc2014_emu/                 # RC2014 hardware emulator
│   ├── zesarux/                    # ZX Spectrum Next emulator
│   ├── fake_libs/                  # Headless library stubs for ZEsarUX
│   ├── gfortran/                   # GNU Fortran compiler & wrappers
│   ├── go/                         # Go language toolchain
│   ├── sbcl/                       # Steel Bank Common Lisp
│   ├── fpc/                        # Free Pascal Compiler & fpc.cfg
│   ├── gnat/                       # GNAT Ada compiler & wrappers
│   ├── algol68g/                   # Algol 68 Genie interpreter & wrappers
│   ├── jdk/                        # OpenJDK Java compiler & runtime
│   ├── rust/                       # Rust compiler (rustc) & Cargo
│   └── cpmtools/                   # RomWBW diskdefs & disk utilities
└── src/
    └── screen_editor/              # Main repository (master branch)
    └── se.com_dev/
        └── agy6_dev/               # Feature branch development worktree
            ├── Makefile            # Main multi-target build orchestration
            ├── src/                # SE.COM, SEC.COM, SE_NEXT, and core C
            ├── ports/              # Linux native language ports
            ├── plugins/            # Modular CP/M and Linux .so plugins
            ├── tests/              # Automated headless test suites
            └── docs/               # Architecture, UI/UX, and build guides
```

### 1.2 Makefile Toolchain Resolution Algorithm

The `Makefile` resolves tool locations dynamically using candidate probing.
The variable `TOOLS_ROOT` is resolved in the following priority order:
1. Explicit shell override: `export TOOLS_DIR=/path/to/tools` or
   `make TOOLS_DIR=/path/to/tools`.
2. Workspace relative directories (`$(WORKSPACE_ROOT)/tools`,
   `$(CURDIR)/../../tools`, `$(CURDIR)/../tools`).
3. Well-known absolute development paths:
   `/home/ai_user/projects/experiment/tools`.
4. If a specific tool is not found under `TOOLS_ROOT`, the `Makefile` falls back
   to the system PATH executable (e.g. `gfortran`, `go`, `sbcl`, `fpc`,
   `gnatmake`, `javac`, `java`, `rustc`, `cargo`).

### 1.3 General Host Prerequisites

A Linux host system (Ubuntu, Debian, Fedora, or equivalent) requires the
following standard utilities:
* **GNU Make** (`4.3+`)
* **Python** (`3.10+`) with standard library (`pty`, `select`, `subprocess`)
* **GCC / Clang C & C++ Compilers** (`13.3.0+` recommended)
* **Standard Build Tools**: `curl`, `unzip`, `tar`, `pkg-config`, `git`

---

## 2. SE Variant & Toolchain Matrix

Screen Editor supports 17 distinct build profiles across vintage 8-bit CP/M
systems and modern 64-bit Linux native environments. Every profile maps to
a concrete toolchain in `tools/`:

| Prof | Target Variant | Toolchain in `tools/` | Primary Compiler |
| :--- | :--- | :--- | :--- |
| **1** | `SE.COM` (CP/M) | `z88dk`, `romwbw_src` | `z88dk-z80asm` / `rc2014` |
| **2** | `SE_NEXT.COM` | `z88dk`, `zesarux` | `z88dk-z80asm` / `zesarux` |
| **3** | `SE.NEX` / `.se` | `z88dk`, `zesarux` | `z88dk-appmake` / `zesarux` |
| **4** | `se-linux` (C) | Host / System GCC | `cc` / `gcc` |
| **5** | `SEC.COM` (C CP/M)| `z88dk`, `romwbw_src` | `zcc` / `rc2014` |
| **6** | `se-rs` (Rust) | `tools/rust` | `rustc` / `cargo` |
| **7** | `se-py` (Python)| System Python 3.10+ | `python3` (`ctypes`) |
| **9** | `se-pas` (Pascal)| `tools/fpc` | `fpc` (`ppcx64`) |
| **10**| `se-ada` (Ada) | `tools/gnat` | `gnatmake` (GNAT 13+) |
| **11**| `se-a68` (Algol)| `tools/algol68g` | `a68g` |
| **12**| `se-go` (Go) | `tools/go` | `go` (1.22+) |
| **13**| `se-for` (Fort) | `tools/gfortran` | `gfortran` (GCC 13+) |
| **14**| `se-pl` (Perl) | System Perl 5.34+ | `perl` (`DynaLoader`) |
| **15**| `se-lisp` (Lisp)| `tools/sbcl` | `sbcl` (SBCL 2.4+) |
| **16**| `se-cpp` (C++) | Host / System G++ | `g++` (`-std=c++20`) |
| **17**| `se-java` (Java)| `tools/jdk` | `javac` / `java` (JDK 21+) |

---

## 3. RomWBW Firmware & CP/M-80 Emulation Stack

The primary CP/M target (`SE.COM`) runs on the RomWBW operating system for the
RC2014 modular computer.

### 3.1 RomWBW Firmware Distribution (`tools/romwbw_src/`)

Obtain the official RomWBW release package (**v3.6.0 or later**, strictly
required for `SE.COM` Far RAM banking and HBIOS support):

```bash
cd tools
mkdir -p romwbw_src
cd romwbw_src

# Download RomWBW distribution package
curl -L -o romwbw.zip \
  https://github.com/wwarthen/RomWBW/releases/latest/download/RomWBW.zip

# Unpack distribution
unzip -q romwbw.zip

# Verify critical files
ls -l Binary/RC2014_std.rom        # Standard RC2014 512KB ROM image
ls -l Binary/hd1k_combo.img        # Master 512B/sector disk image
ls -l Tools/cpmtools/diskdefs      # RomWBW disk geometry definitions
ls -l Tools/Linux/uz80as           # Micro Z80 macro assembler

# Ensure execution permissions on bundled Linux tools
chmod +x Tools/Linux/* 2>/dev/null || true
```

### 3.2 CP/M Disk Utilities & Workspace Disk Isolation (`tools/cpmtools/`)

`cpmtools` allows reading from and writing to RomWBW CP/M disk images on the
Linux host.

#### Disk Definitions Setup
Copy or symlink the RomWBW disk definitions:
```bash
cd tools
mkdir -p cpmtools
cp romwbw_src/Tools/cpmtools/diskdefs cpmtools/diskdefs
export DISKDEFS="$(pwd)/cpmtools/diskdefs"
```

#### Vendor Golden Image Immutability Mandate
* The master disk image at `tools/romwbw_src/Binary/hd1k_combo.img` is strictly
  immutable (`chmod 444`).
* Under no circumstances may build scripts or tests inject files directly into
  this golden base image.
* Every workspace initializes an isolated, local disk image via copy-on-write
  sparse allocation:
  ```bash
  make image
  # Executes: cp --sparse=always tools/romwbw_src/Binary/hd1k_combo.img disks/
  ```

### 3.3 RC2014 Hardware Emulator (`tools/rc2014_emu/`)

The automated CP/M test harness runs headlessly against Alan Cox's multi-system
RC2014 emulator, which simulates Z80 CPU execution and RomWBW HBIOS banking:

```bash
cd tools
git clone https://github.com/etchedpixels/RC2014.git rc2014_emu
cd rc2014_emu
make rc2014
chmod +x rc2014

# Verify emulator build
./rc2014 -h 2>&1 | head -n 5
```

---

## 4. Z80 Cross-Compilers & Spectrum Next Emulation

### 4.1 Z88DK Z80 Cross-Compiler & Assembler (`tools/z88dk/`)

`SE.COM`, `SEC.COM`, `SE_NEXT.COM`, `SE.NEX`, `.se`, and all CP/M plugins are
built using `z88dk-z80asm` and `zcc`. To ensure byte-for-byte reproducible
assemblies, exact binary sizes, and stable linker scripts across all
environments, z88dk is pinned to a specific, validated git commit ID.

#### 4.1.1 Host Prerequisites & Build Dependencies

Before compiling z88dk from source, install host build tools, parsers, and
development headers:

- **Debian / Ubuntu**:
  ```bash
  sudo apt-get update && sudo apt-get install -y \
      build-essential bison flex libxml2-dev zlib1g-dev m4 \
      libboost-all-dev texinfo libgmp-dev curl git \
      libmodern-perl-perl
  ```
- **Fedora / RHEL**:
  ```bash
  sudo dnf install -y \
      gcc gcc-c++ make bison flex libxml2-devel zlib-devel m4 \
      boost-devel texinfo gmp-devel curl git \
      perl-Modern-Perl
  ```

> [!NOTE]
> `libmodern-perl-perl` (`Modern::Perl`) is required during the z88dk target
> library compilation phase (`./build.sh`). Without it, Perl code generators
> fail with `Can't locate Modern/Perl.pm in @INC`.

> [!WARNING]
> **Debian 12 (Bookworm) / Raspberry Pi 5 Boost Requirement & SDCC**:
> Debian 12 (Bookworm) and Raspberry Pi OS (Bookworm) package Boost 1.74 by
> default (`libboost-all-dev`). However, compiling the bundled SDCC compiler
> requires Boost $\ge 1.79.0$ (due to upstream SDCC issue #3772).
>
> 1. **Do NOT Set `BUILD_SDCC` (Recommended)**:
>    In z88dk's `Makefile`, SDCC build rules are conditioned on
>    `ifdef BUILD_SDCC`. In GNU Make, `ifdef` evaluates to true for ANY defined
>    value (including `0`). Setting `BUILD_SDCC=0` inadvertently DEFINES the
>    variable, forcing GNU Make to check out and compile SDCC!
>    To build without SDCC, ensure `BUILD_SDCC` is completely unset:
>    ```bash
>    unset BUILD_SDCC
>    rm -rf src/sdcc-build   # Remove any partial SDCC build
>    MAKE_CONCURRENCY=-j$(nproc) ./build.sh
>    ```
>    Screen Editor does not use SDCC (it relies exclusively on `sccz80` and
>    `z88dk-z80asm`). Leaving `BUILD_SDCC` unset avoids compiling SDCC and
>    completely eliminates the Boost $\ge 1.79.0$ check.
>
> 2. **Upgrade Boost via Backports (if SDCC is explicitly required)**:
>    Install Boost 1.83 from Debian Bookworm backports:
>    ```bash
>    echo "deb http://deb.debian.org/debian bookworm-backports main" | \
>        sudo tee /etc/apt/sources.list.d/backports.list
>    sudo apt-get update
>    sudo apt-get install -t bookworm-backports -y libboost1.83-all-dev
>    ```

#### 4.1.2 Repository Cloning, Commit Pinning & Submodule Setup

The z88dk repository must be cloned, checked out at the verified commit ID,
and have its internal third-party submodules initialized recursively:

- **Pinned Commit ID**: `b9b1d45749e01a896fe329b1bdcdd8dc628ee2d4`
  (Merge pull request #3095 from `z88dk/math32-gbz80`).

Execute the following commands in the workspace `tools/` directory:

```bash
cd tools

# 1. Clone the official z88dk Git repository
git clone https://github.com/z88dk/z88dk.git z88dk
cd z88dk

# 2. Check out the verified pinned commit ID
git checkout b9b1d45749e01a896fe329b1bdcdd8dc628ee2d4

# 3. Initialize and fetch all submodules recursively
git submodule update --init --recursive
```

> [!IMPORTANT]
> The `git submodule update --init --recursive` step is strictly mandatory.
> z88dk depends on five internal vendor submodules located in `ext/`:
> - `ext/UNIXem` (commit `c5467f7`): UNIX emulation library for cross-compiles
> - `ext/optparse` (commit `cdc96b2`): Command-line argument parser
> - `ext/Unity` (commit `18fb339`): Embedded C unit test framework
> - `ext/regex` (commit `6669b2f`): Regular expression engine
> - `ext/uthash` (commit `d2dfc78`): Hash table and data structure library
>
> If submodules are not populated, `./build.sh` will fail immediately with
> `** Error: git submodule '<name>' missing`.

#### 4.1.3 Building the Toolchain Binaries and Libraries

Run the z88dk build script to compile the native host tools (`bin/`) and
target libraries (`libsrc/`):

```bash
# Standard compilation of tools and target libraries (without SDCC)
# Ensure BUILD_SDCC is unset so GNU Make does not trigger SDCC compilation
unset BUILD_SDCC
MAKE_CONCURRENCY=-j$(nproc) ./build.sh
```

- **`BUILD_SDCC` must remain unset**: In z88dk's `Makefile`, `ifdef BUILD_SDCC`
  triggers building SDCC. Passing `BUILD_SDCC=0` still defines the variable in
  GNU Make, which erroneously activates SDCC compilation and fails on Boost
  < 1.79.0. Keeping `BUILD_SDCC` unset ensures only native z88dk tools
  (`sccz80`, `z88dk-z80asm`, etc.) are built.
- **`MAKE_CONCURRENCY=-j$(nproc)`**: Accelerates the target library
  compilation phase by building libraries in parallel across available cores.

#### 4.1.4 Build Verification

Confirm that all required compiler and assembler executables were built
successfully in `bin/`:

```bash
# Verify the Z80 macro assembler
./bin/z88dk-z80asm -h

# Verify the C cross-compiler frontend
./bin/zcc -h

# Verify the ZX Spectrum Next application packager
./bin/z88dk-appmake -h
```

Key binaries utilized by the Screen Editor build system:
- `bin/z88dk-z80asm`: Assembles `SE.COM`, `SE_NEXT.COM`, and CP/M plugins.
- `bin/zcc`: Compiles `SEC.COM` (C CP/M binary) using `sccz80`.
- `bin/z88dk-appmake`: Generates `.nex` executables and `.se` dot commands.
- `bin/z88dk-sccz80`: Native C cross-compiler code generator.

#### 4.1.5 Environment Loader Script (`tools/source_z88dk`)

Create the helper script to export z88dk paths into your active shell:

```bash
cat << 'EOF' > ../source_z88dk
EXP_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PATH="$EXP_ROOT/z88dk/bin:$PATH"
export ZCCCFG="$EXP_ROOT/z88dk/lib/config"
EOF
chmod +x ../source_z88dk
```

Test the environment from the repository root:

```bash
source tools/source_z88dk
make SE.COM
make SEC.COM
```

### 4.2 ZEsarUX ZX Spectrum Next Emulator (`tools/zesarux/`)

Testing ZX Spectrum Next targets (`SE_NEXT.COM`, `SE.NEX`, `.se`) relies on the
ZEsarUX emulator with NextZXOS SD card image (`tbblue.mmc`):

```bash
cd tools
# Unpack ZEsarUX Linux distribution into tools/zesarux
# Ensure tools/zesarux/zesarux executable is present
chmod +x zesarux/zesarux
```

#### Headless Decoupling via `tools/fake_libs/`
To run ZEsarUX headlessly in CI and automated test environments without host
sound cards or graphical X11/SDL dependencies, build stub shared libraries:
```bash
cd tools/fake_libs
gcc -shared -fPIC -o libSDL-1.2.so.0 sdl.c
gcc -shared -fPIC -o libncurses.so.6 ncurses.c
gcc -shared -fPIC -o libpulse-simple.so.0 pulse.c
gcc -shared -fPIC -o libsndfile.so.1 sndfile.c
```
The test harness launches ZEsarUX with:
```bash
export LD_LIBRARY_PATH="$TOOLS_DIR/fake_libs:$LD_LIBRARY_PATH"
```

---

## 5. Linux Native Port Toolchains (Hermetic Setup & Wrappers)

To ensure full cross-variant reproducibility without requiring root privileges
or polluting host system packages, native compilers can be extracted directly
into `tools/` with standalone executable wrappers.

### 5.1 GNU Fortran (`tools/gfortran/`)
* **Role**: Builds Profile 13 (`se-for`).
* **Installation**: Extract `gfortran-13` and library packages into
  `tools/gfortran/usr/`.
* **Wrapper Script** (`tools/gfortran/bin/gfortran`):
  ```sh
  #!/bin/sh
  SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
  GFORTRAN_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

  export LD_LIBRARY_PATH="$GFORTRAN_ROOT/usr/lib/x86_64-linux-gnu:\
  $GFORTRAN_ROOT/usr/lib/gcc/x86_64-linux-gnu/13:$LD_LIBRARY_PATH"
  export COMPILER_PATH="$GFORTRAN_ROOT/usr/libexec/gcc/x86_64-linux-gnu/13:\
  $COMPILER_PATH"
  export PATH="$GFORTRAN_ROOT/usr/bin:$PATH"

  exec "$GFORTRAN_ROOT/usr/bin/x86_64-linux-gnu-gfortran-13" \
      -B"$GFORTRAN_ROOT/usr/libexec/gcc/x86_64-linux-gnu/13/" \
      -L"$GFORTRAN_ROOT/usr/lib/gcc/x86_64-linux-gnu/13" \
      -L"$GFORTRAN_ROOT/usr/lib/x86_64-linux-gnu" \
      -Wl,-rpath,"$GFORTRAN_ROOT/usr/lib/x86_64-linux-gnu" \
      -Wl,-rpath,"$GFORTRAN_ROOT/usr/lib/gcc/x86_64-linux-gnu/13" \
      "$@"
  ```
* **Verification**: `tools/gfortran/bin/gfortran --version`

### 5.2 Go Toolchain (`tools/go/`)
* **Role**: Builds Profile 12 (`se-go`).
* **Installation**: Download official Go tarball (`go1.22+.linux-amd64.tar.gz`)
  and unpack directly into `tools/go/`.
* **Verification**: `tools/go/bin/go version`

### 5.3 Steel Bank Common Lisp (`tools/sbcl/`)
* **Role**: Builds Profile 15 (`se-lisp`).
* **Installation**: Download SBCL binary tarball and unpack into `tools/sbcl/`.
* **Verification**: `tools/sbcl/bin/sbcl --version`

### 5.4 Free Pascal Compiler (`tools/fpc/`)
* **Role**: Builds Profile 9 (`se-pas`).
* **Installation**: Extract FPC packages into `tools/fpc/usr/`.
* **Configuration** (`tools/fpc/etc/fpc.cfg`):
  ```text
  -Fu/path/to/tools/fpc/usr/lib/x86_64-linux-gnu/fpc/3.2.2/units/x86_64-linux/*
  -Fl/usr/lib/x86_64-linux-gnu
  -Fl/lib/x86_64-linux-gnu
  ```
* **Wrapper Script** (`tools/fpc/bin/fpc`):
  ```sh
  #!/bin/sh
  SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
  FPC_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
  exec "$FPC_ROOT/usr/lib/x86_64-linux-gnu/fpc/3.2.2/ppcx64" \
      @"$FPC_ROOT/etc/fpc.cfg" "$@"
  ```
* **Verification**: `tools/fpc/bin/fpc -iV`

### 5.5 GNAT Ada Compiler (`tools/gnat/`)
* **Role**: Builds Profile 10 (`se-ada`).
* **Installation**: Extract `gnat-13` packages into `tools/gnat/usr/`.
* **Wrapper Script** (`tools/gnat/bin/gnatmake`):
  ```sh
  #!/bin/sh
  SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
  GNAT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

  export LD_LIBRARY_PATH="$GNAT_ROOT/usr/lib/x86_64-linux-gnu:\
  $GNAT_ROOT/usr/lib/gcc/x86_64-linux-gnu/13/adalib:$LD_LIBRARY_PATH"
  export COMPILER_PATH="$GNAT_ROOT/usr/libexec/gcc/x86_64-linux-gnu/13:\
  $COMPILER_PATH"
  export PATH="$GNAT_ROOT/usr/bin:$PATH"

  RTS_ARG="--RTS=$GNAT_ROOT/usr/lib/gcc/x86_64-linux-gnu/13"
  CARG="-B$GNAT_ROOT/usr/libexec/gcc/x86_64-linux-gnu/13/"
  LARG1="-L$GNAT_ROOT/usr/lib/x86_64-linux-gnu"
  LARG2="-Wl,-rpath=$GNAT_ROOT/usr/lib/x86_64-linux-gnu"
  LARG3="-L$GNAT_ROOT/usr/lib/gcc/x86_64-linux-gnu/13/adalib"

  exec "$GNAT_ROOT/usr/bin/x86_64-linux-gnu-gnatmake-13" \
      "$RTS_ARG" "$@" -cargs "$CARG" -largs "$LARG1" "$LARG2" "$LARG3"
  ```
* **Verification**: `tools/gnat/bin/gnatmake --version`

### 5.6 OpenJDK Java (`tools/jdk/`)
* **Role**: Builds Profile 17 (`se-java`).
* **Installation**: Extract OpenJDK 21 into `tools/jdk/`.
* **Wrapper Script** (`tools/jdk/bin/javac`):
  ```sh
  #!/bin/sh
  SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
  JDK_HOME="$(cd "$SCRIPT_DIR/../usr/lib/jvm/java-21-openjdk-amd64" && pwd)"
  export JAVA_HOME="$JDK_HOME"
  exec "$JDK_HOME/bin/javac" "$@"
  ```
* **Verification**: `tools/jdk/bin/javac -version`

### 5.7 Algol 68 Genie (`tools/algol68g/`)
* **Role**: Builds Profile 11 (`se-a68`).
* **Installation**: Extract or compile `a68g` into `tools/algol68g/`.
* **Wrapper Script** (`tools/algol68g/bin/a68g`):
  ```sh
  #!/bin/sh
  SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
  A68G_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
  export CPATH="$A68G_ROOT/usr/include:$CPATH"
  export C_INCLUDE_PATH="$A68G_ROOT/usr/include:$C_INCLUDE_PATH"
  exec "$A68G_ROOT/usr/bin/a68g" "$@"
  ```
* **Verification**: `tools/algol68g/bin/a68g --version`

### 5.8 Rust Toolchain (`tools/rust/`)
* **Role**: Builds Profile 6 (`se-rs`).
* **Download Official Hermetic Release**:
  Official standalone Rust binary archives are hosted on the static Rust
  release distribution server (`https://static.rust-lang.org/dist/`):
  ```bash
  # Architecture: x86_64-unknown-linux-gnu or aarch64-unknown-linux-gnu
  ARCH="x86_64-unknown-linux-gnu"
  VERSION="1.99.0"  # Or desired release version, e.g. stable
  TARBALL="rust-${VERSION}-${ARCH}.tar.gz"

  mkdir -p tools/rust_dl
  cd tools/rust_dl
  curl -LO "https://static.rust-lang.org/dist/${TARBALL}"
  tar -xzf "${TARBALL}"
  ```
* **Hermetic User-Space Installation**:
  Execute the standalone distribution installer (`install.sh`) with an
  unprivileged `--prefix` pointing directly into `tools/rust/`:
  ```bash
  cd "tools/rust_dl/rust-${VERSION}-${ARCH}"
  ./install.sh --prefix="$(pwd)/../../rust"
  ```
  - Installed binaries and components:
    * `tools/rust/bin/rustc`: Compiler (`rustc`)
    * `tools/rust/bin/cargo`: Build manager & package runner (`cargo`)
    * Standard libraries (`rust-std-x86_64-unknown-linux-gnu`)
    * Tooling: `rustfmt`, `clippy-preview`, and `rust-analyzer-preview`
  - Installation logs and component manifests are stored in:
    `tools/rust/lib/rustlib/install.log`
  - The installation requires no `sudo` privileges or system-level packages.
* **Verification**:
  ```bash
  tools/rust/bin/rustc --version
  tools/rust/bin/cargo --version
  ```
* **Host Package Fallback**:
  If `tools/rust/bin/cargo` is absent, the `Makefile` automatically falls back
  to system `PATH` binaries (`cargo` / `rustc` via `apt install cargo rustc`
  or `rustup`).

### 5.9 Linux Shared Object (.so) Plugin Discipline
* **Mandate**: Built-in plugins must be strictly avoided in preference to using
  loadable `.so` shared library plugins on Linux SE.
* All plugins (`WORDCNT`, `ROT13`, `BEAUTIFY`, `MARKDOWN`) must be compiled to
  64-bit ELF shared objects adhering to `src/include/se_plugin_abi.h`.
* Build target: `make plugins-linux` outputs `plugins/*.so`.

---

## 6. Compilation & Build Targets

All primary build targets are managed through the central `Makefile`:

### 6.1 CP/M & ZX Spectrum Next Targets
```bash
make SE.COM            # Primary Z80 assembly CP/M binary (47,872 bytes)
make SEC.COM           # Semantic equivalent C CP/M binary via z88dk zcc
make plugins           # Assemble all CP/M plugin overlays (ROT13, FATFS, etc.)
make image             # Create isolated disks/hd1k_combo.img and inject files
make se-next-cpm       # ZX Spectrum Next CP/M binary (SE_NEXT.COM)
make se-next-nex       # ZX Spectrum Next standalone executable (SE.NEX)
make se-next-dot       # ZX Spectrum Next dot command (.se)
```

### 6.2 Linux Native Variant Targets
```bash
make se-linux          # Profile 4: Native C implementation
make se-cpp            # Profile 16: C++20 implementation
make se-rs             # Profile 6: Rust implementation
make se-py             # Profile 7: Python implementation
make se-pas            # Profile 9: Free Pascal implementation
make se-ada            # Profile 10: Ada 2012 implementation
make se-a68            # Profile 11: Algol 68 implementation
make se-go             # Profile 12: Go implementation
make se-for            # Profile 13: GNU Fortran implementation
make se-pl             # Profile 14: Perl implementation
make se-lisp           # Profile 15: Common Lisp implementation
make se-java           # Profile 17: Java implementation
make plugins-linux     # Build all Linux shared library plugins (*.so)
```

### 6.3 Multi-Variant Build Verification (`make build-all`)
Automates building all 18 SE variants sequentially, continuing past failures,
capturing error diagnostics, and printing an 80-column summary table:
```bash
make build-all
# or directly:
python3 build_all_variants.py
```
Options include `--list` to enumerate targets, `--only <list>` to run a subset,
`--verbose` for live streaming output, and `--clean` to clean each target
before building.

---

## 7. Quality Assurance & Static Checks

Before running functional tests, run repository static audit checks:

### 7.1 Line Length Audit (`make check-lines`)
Enforces strict $\le 80$ characters per line across all source code, tests,
and markdown files:
```bash
make check-lines
```

### 7.2 CP/M TPA Headroom Audit (`make check-tpa`)
Asserts positive memory headroom below BDOS (`0xD800` / 55,296 bytes):
```bash
make check-tpa
```

### 7.3 Plugin ABI Conformance (`make check-plugins`)
Audits all CP/M `.PRL` and `.OVL` binary headers against size classes (4K, 8K,
16K, 32K) and relocatability bitmaps:
```bash
make check-plugins
```

---

## 8. Test Automation & Verification Suites

### 8.1 CP/M Headless Regression Suite
Runs the 74-step automated regression test suite against the `rc2014` emulator:
```bash
python3 tests/test_editor_headless.py
```
To run an isolated single step:
```bash
python3 tests/isolate_step.py 65        # Run Step 65 (About Screen)
```

### 8.2 Linux Native Regression Harness (`test_linux_native.py`)
Validates terminal lifecycle, screen geometry, horizontal panning, block ops,
and modal dialogs across all native variants:
```bash
python3 tests/test_linux_native.py --c
python3 tests/test_linux_native.py --cpp
python3 tests/test_linux_native.py --rust
python3 tests/test_linux_native.py --python
python3 tests/test_linux_native.py --pascal
python3 tests/test_linux_native.py --ada
python3 tests/test_linux_native.py --a68
python3 tests/test_linux_native.py --go
python3 tests/test_linux_native.py --for
python3 tests/test_linux_native.py --pl
python3 tests/test_linux_native.py --lisp
python3 tests/test_linux_native.py --java
```

### 8.3 Terminal Restoration & Navigation Audits
Mandatory validation ensuring clean terminal restore and 5-geometry scaling:
```bash
python3 tests/test_shell_terminal_restore.py --<variant>
python3 tests/test_directory_navigation.py --<variant>
```

### 8.4 Dynamic Shared Library Plugin Verification
Verifies dynamic shared library loading and execution via the Plugin Palette:
```bash
python3 tests/test_linux_wordcnt_plugin.py
python3 tests/test_linux_rot13_plugin.py
python3 tests/test_linux_beautify_plugin.py
```

---

## 9. Git Workflow & Conventional Commits

Direct commits to `master` are strictly prohibited by repository hooks.
All work must occur on dedicated feature branches (e.g. `agy6_dev_branch`).

Commit messages must satisfy `.githooks/commit-msg`:
* **Subject line**: Maximum 72 characters, `<type>(<scope>): <summary>`
* **Blank line** following subject.
* **`Why:` section**: Compact bullet list detailing rationale.
* **`How:` section**: Compact bullet list detailing implementation changes.
* **Body line length**: Maximum 80 characters strictly across all lines.
