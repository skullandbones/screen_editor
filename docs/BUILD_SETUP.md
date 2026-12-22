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
│   ├── apc_control/                # APC AP7920 PDU scripts (RC2014 HIL)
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
│   ├── cpmtools/                   # RomWBW diskdefs & disk utilities
│   ├── mtools/                     # FAT16/32 SD/MMC tools (mcopy/mdir)
│   ├── dosfstools/                 # FAT filesystem tools (mkfs.vfat)
│   ├── unzip/                      # Info-ZIP unzip / zipinfo utilities
│   ├── zip/                        # Info-ZIP archive creation utility
│   └── xxd/                        # Hex dump and binary inspection tool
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

A Linux host system (Ubuntu, Debian, Fedora, or equivalent) can build all SE
variants either using system-installed packages or using hermetic tools in
`tools/`.

#### Host System Package Installation (Turnkey Setup)
To install all compiler and toolchain prerequisites system-wide using root
(`sudo`):

- **Debian / Ubuntu**:
  ```bash
  sudo apt-get update && sudo apt-get install -y \
      build-essential gcc g++ gfortran gnat fpc golang-go sbcl algol68g \
      default-jdk rustc cargo perl libmodern-perl-perl python3 \
      python3-pip python3-venv cpmtools mtools dosfstools curl unzip zip \
      xxd tar pkg-config git bison flex m4 libxml2-dev libicu-dev \
      liblzma-dev zlib1g-dev libboost-all-dev texinfo libgmp-dev
  ```

- **Fedora / RHEL**:
  ```bash
  sudo dnf install -y \
      gcc gcc-c++ make gcc-gfortran gcc-gnat fpc golang sbcl \
      java-21-openjdk-devel perl perl-Modern-Perl python3 \
      cpmtools mtools dosfstools curl unzip zip vim-common tar pkg-config \
      git bison flex libxml2-devel zlib-devel boost-devel texinfo \
      gmp-devel
  ```

If using system packages, the `Makefile` automatically discovers and uses
executables in your system `PATH`. For unprivileged, hermetic installations
inside `tools/`, see Sections 3, 4, and 5 below.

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
| **10**| `se-ada` (Ada) | `tools/gnat` | `gnatmake` (GNAT 12+) |
| **11**| `se-a68` (Algol)| `tools/algol68g` | `a68g` |
| **12**| `se-go` (Go) | `tools/go` | `go` (1.22+) |
| **13**| `se-for` (Fort) | `tools/gfortran` | `gfortran` (GCC 12+) |
| **14**| `se-pl` (Perl) | System Perl 5.34+ | `perl` (`DynaLoader`) |
| **15**| `se-lisp` (Lisp)| `tools/sbcl` | `sbcl` (SBCL 2.4+) |
| **16**| `se-cpp` (C++) | Host / System G++ | `g++` (`-std=c++20`) |
| **17**| `se-java` (Java)| `tools/jdk` | `javac` / `java` (JDK 17+) |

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

# Download RomWBW v3.6.0 distribution package
# (Note: releases/latest/download/RomWBW.zip returns HTTP 404)
URL="https://github.com/wwarthen/RomWBW/releases/download"
curl -fL -o romwbw.zip "${URL}/v3.6.0/RomWBW-v3.6.0-Package.zip"

# Unpack distribution (or use Python if unzip is not installed)
unzip -q romwbw.zip || python3 -m zipfile -e romwbw.zip .
rm -f romwbw.zip

# Lock the master golden disk image read-only (AGENTS.md Rule 10)
chmod 444 Binary/hd1k_combo.img

# Verify critical files
ls -l Binary/RC2014_std.rom        # Standard RC2014 512KB ROM image
ls -l Binary/hd1k_combo.img        # Master 512B/sector disk image
ls -l Tools/cpmtools/diskdefs      # RomWBW disk geometry definitions
```

### 3.2 CP/M Disk Utilities & Workspace Disk Isolation (`tools/cpmtools/`)

`cpmtools` allows reading from and writing to RomWBW CP/M disk images on the
Linux host.

#### 3.2.1 Obtaining CP/M Disk Utilities
RomWBW v3.6.0 does not bundle precompiled Linux `cpmtools` binaries in
`Tools/Linux/` (only Windows `.exe` files are present under `Tools/cpmtools/`).
Build the non-ncurses Linux binaries directly from RomWBW's bundled Unix
sources in `Tools/unix/cpmtools/` and install them into `Tools/Linux/`:

```bash
cd tools/romwbw_src/Tools/unix/cpmtools

# Build required utilities (skip fsed.cpm which requires ncurses.h)
make -j$(nproc) cpmls cpmcp cpmrm mkfs.cpm fsck.cpm cpmchmod cpmchattr

# Install into Tools/Linux/ where Makefile and tests expect them
mkdir -p ../../Linux
cp -f cpmls cpmcp cpmrm mkfs.cpm fsck.cpm cpmchmod cpmchattr ../../Linux/
chmod +x ../../Linux/*
```

> [!NOTE]
> Building RomWBW's `Tools/unix/cpmtools` bakes
> `-DDISKDEFS=".../Tools/cpmtools/diskdefs"` directly into the binaries with
> zero extra runtime library dependencies. By contrast, Ubuntu's packaged
> `cpmtools` ignores the `DISKDEFS` environment variable (checking only
> `./diskdefs` or `/etc/cpmtools/diskdefs`) and requires `libdsk4`.
> Run `cpmls` outside `Tools/unix/cpmtools/` (which contains an upstream
> `./diskdefs` lacking `wbw_hd1k_0`) to verify:
> ```bash
> tools/romwbw_src/Tools/Linux/cpmls -f wbw_hd1k_0 \
>     tools/romwbw_src/Binary/hd1k_combo.img | head -n 10
> ```

#### 3.2.2 Disk Definitions Setup
Copy or symlink the RomWBW disk definitions:
```bash
cd tools
mkdir -p cpmtools
cp romwbw_src/Tools/cpmtools/diskdefs cpmtools/diskdefs
export DISKDEFS="$(pwd)/cpmtools/diskdefs"
```

#### 3.2.3 Vendor Golden Image Immutability Mandate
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
RC2014 emulator, which simulates Z80 CPU execution and RomWBW HBIOS banking.
For headless containers without `libsdl2-dev`, clone from the local `colossus`
mirror which includes the headless SDL2 patch:

```bash
cd tools
# Local mirror with headless SDL2 patch (preferred in containers):
git clone ssh://git@192.168.1.53:2223/git_repos/rc2014_emu.git rc2014_emu
# Or upstream GitHub (requires SDL2 headers if unpatched):
# git clone https://github.com/etchedpixels/RC2014.git rc2014_emu

cd rc2014_emu
make -j$(nproc) rc2014
chmod +x rc2014

# Verify emulator build
./rc2014 -h 2>&1 | head -n 5
```

### 3.4 Host Disk, Archive & Inspection Utilities (`tools/`)

Several FAT filesystem, ZX Spectrum Next MMC, and diagnostic test suites depend
on standard Linux disk and archive utilities:

| Package | Key Binaries | Primary Role in SE Build & Tests |
| :--- | :--- | :--- |
| **`mtools`** | `mcopy`, `mdir`, `mtype` | Next `tbblue.mmc` FAT tools |
| **`dosfstools`** | `mkfs.vfat`, `fsck.vfat` | FAT16 partition test formatter |
| **`unzip`** | `unzip`, `zipinfo` | Extract RomWBW & `cpm3bin_unix.zip` |
| **`zip`** | `zip` | Create zip archives & test fixtures |
| **`xxd`** | `xxd` | Hex dump inspection of binaries |

- **`mtools`** (`mcopy`, `mdir`, `mmd`, `mdel`, `mtype`): populates and
  verifies FAT partitions inside `disks/tbblue.mmc` for `make test-next`,
  `make test-nextcpm-reg`, `tools/populate_next_disk.py`, and
  `tools/next_cpm_setup.py`.
- **`dosfstools`** (`mkfs.vfat`, `mkfs.fat`, `fsck.vfat`): formats FAT16 test
  partitions on `disks/hd1k_combo.img` for `make test-fatfs-vfs` and
  `tests/test_fattest_enhanced.py`.

#### Method A: Host System Packages (Requires `sudo`)
- **Debian / Ubuntu**:
  ```bash
  sudo apt-get update && sudo apt-get install -y \
      mtools dosfstools unzip zip xxd
  ```
- **Fedora / RHEL**:
  ```bash
  sudo dnf install -y mtools dosfstools unzip zip vim-common
  ```

#### Method B: Hermetic User-Space Extraction (Unprivileged / Containers)
When `sudo` or system package installation is unavailable (see `AGENTS.md`
Section 3.4), extract these `.deb` packages directly into `tools/` using a
private user-space apt cache:

```bash
APT_USER=/tmp/apt_user_utils
mkdir -p "$APT_USER/lists/partial" "$APT_USER/cache/archives/partial" \
    "$APT_USER/debs"
touch "$APT_USER/status"
APT_OPTS="-o Dir::State::lists=$APT_USER/lists \
  -o Dir::Cache=$APT_USER/cache -o Dir::State::status=$APT_USER/status"

apt-get $APT_OPTS update
cd "$APT_USER/debs"
apt-get $APT_OPTS download mtools dosfstools unzip zip xxd

TOOLS_DIR=/home/ai_user/projects/experiment/tools
for pkg in mtools dosfstools unzip zip xxd; do
    mkdir -p "$TOOLS_DIR/$pkg"
    for deb in ${pkg}_*.deb; do
        dpkg -x "$deb" "$TOOLS_DIR/$pkg"
    done
done
```

Verify the extracted binaries:
```bash
"$TOOLS_DIR/mtools/usr/bin/mtools" --version | head -n 1
"$TOOLS_DIR/dosfstools/usr/sbin/mkfs.vfat" --help 2>&1 | head -n 1
"$TOOLS_DIR/unzip/usr/bin/unzip" -v | head -n 1
"$TOOLS_DIR/zip/usr/bin/zip" -v | head -n 1
"$TOOLS_DIR/xxd/usr/bin/xxd" -v 2>&1 | head -n 1
```

The `Makefile` targets (`test-next`, `test-nextcpm-reg`, `test-fatfs-vfs`) and
Python helpers (`tests/test_next_targets.py`, `tools/populate_next_disk.py`,
`tests/test_fatfs_vfs.py`, `tests/test_fattest_enhanced.py`) automatically
discover `tools/mtools/usr/bin` and `tools/dosfstools/usr/sbin` when those
binaries are absent from the system `PATH`.

### 3.5 APC AP7920 PDU Control Scripts (`tools/apc_control/`, Optional for HIL)

Automated physical RC2014 HIL suites (`tests/hil/`) use
`tests/hil/pdu_manager.py` to power-cycle the RC2014 test rig via an APC
AP7920 Switched Rack PDU (`192.168.1.105`). The controller scripts live in a
separate zero-dependency Python 3 repository on Colossus (`apc_control.git`):

```bash
cd tools
git clone ssh://git@192.168.1.53:2223/git_repos/apc_control.git apc_control

# Run offline SNMPv1 codec unit tests
python3 -m unittest discover -s apc_control -p "test_*.py"

# Query PDU status (requires LAN reachability to 192.168.1.105)
python3 apc_control/apc_ctl.py status
```

`tests/hil/pdu_manager.py` probes for `apc_ctl.py` in priority order:
1. `APC_CTL_DIR` (direct directory containing `apc_ctl.py`).
2. `$TOOLS_DIR/apc_control` or `$TOOL_DIR/apc_control`.
3. `<ancestor>/tools/apc_control` at depths 3, 4, or 5 above
   `tests/hil/pdu_manager.py` (for example, `experiment/tools/apc_control`).
   Cloning into `<repo_root>/tools/apc_control` (depth 2) is not
   auto-discovered without setting `APC_CTL_DIR` or `TOOLS_DIR`.
4. Static fallback paths (`/home/ai_user/projects/experiment/tools/apc_control`
   and legacy host paths).

On standalone HIL hosts (such as a Raspberry Pi 5), either place the clone in
`<parent_of_screen_editor>/tools/apc_control` or export
`APC_CTL_DIR=/path/to/apc_control`. PDU connection overrides (`APC_HOST`,
`APC_SNMP_PORT`, `APC_READ_COMMUNITY`, `APC_WRITE_COMMUNITY`) are documented
in `apc_control/README.md`.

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
      build-essential bison flex libxml2-dev libicu-dev liblzma-dev \
      zlib1g-dev m4 pkg-config libboost-all-dev texinfo libgmp-dev \
      curl git libmodern-perl-perl
  ```
- **Fedora / RHEL**:
  ```bash
  sudo dnf install -y \
      gcc gcc-c++ make bison flex libxml2-devel libicu-devel \
      zlib-devel m4 pkg-config boost-devel texinfo gmp-devel curl \
      git perl-Modern-Perl
  ```

> [!NOTE]
> `libmodern-perl-perl` (`Modern::Perl`) is required during the z88dk target
> library compilation phase (`./build.sh`). On Ubuntu 24.04 (`noble`),
> `libxml2-dev` includes `<unicode/ucnv.h>`, so `libicu-dev` (and
> `pkg-config`) is also required to compile `support/graphics/z80svg.c`.
>
> In unprivileged containers where `sudo` / `apt-get install` is unavailable,
> extract these build-time `.deb` packages into a temporary user-space sysroot
> (e.g. `/tmp/z88dk_sysroot`) via `apt-get download` + `dpkg -x` and export
> `PATH`, `BISON_PKGDATADIR`, `M4`, `CPATH`, `LIBRARY_PATH`, `PKG_CONFIG_PATH`,
> and `PERL5LIB` during `./build.sh`. The resulting binaries link against
> standard system runtime libraries (`libxml2.so.2`, `libz.so.1`,
> `libgmp.so.10`) and have no runtime dependency on the temporary sysroot.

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
ZEsarUX emulator with the NextZXOS SD card image (`tbblue.mmc`).

#### 4.2.1 Downloading and Installing Standalone ZEsarUX Release
Official precompiled 64-bit Linux distributions are hosted on GitHub:

```bash
cd tools
VERSION="13.0"  # Pinned release version
# Release 13.0 uses distro-specific Linux tarballs
# (ubuntu24_x86_64, debian13_x86_64, fedora42_x86_64)
TARBALL="ZEsarUX_linux-${VERSION}-ubuntu24_x86_64.tar.gz"
BASE_URL="https://github.com/chernandezba/zesarux/releases/download"
URL="${BASE_URL}/ZEsarUX-${VERSION}/${TARBALL}"

curl -fLO "${URL}"
tar -xzf "${TARBALL}"
rm -f "${TARBALL}"

# Ensure directory is named tools/zesarux and set execution permissions
if [ -d "ZEsarUX-${VERSION}" ] && [ ! -d "zesarux" ]; then
    mv "ZEsarUX-${VERSION}" zesarux
fi
chmod +x zesarux/zesarux
```

#### 4.2.2 NextZXOS SD Card Image & CP/M 3 System Setup
The Next CP/M build relies on `disks/tbblue.mmc`. ZEsarUX distributions bundle
the base NextZXOS image (`tbblue.mmc`). To configure CP/M 3 on the image:

1. Download the CP/M 3 system files archive (licensed from The Unofficial CP/M
   Web Site) into `tools/zesarux/` and stage a copy into the workspace `disks/`
   directory:
   ```bash
   curl -fLo tools/zesarux/cpm3bin_unix.zip \
       http://www.cpm.z80.de/download/cpm3bin_unix.zip
   mkdir -p disks
   cp tools/zesarux/cpm3bin_unix.zip disks/cpm3bin_unix.zip
   ```
   *(Alternatively, set `export CPM3_ZIP=/path/to/cpm3bin_unix.zip`.)*
2. Initialize and configure the disk image using `tools/next_cpm_setup.py`:
   ```bash
   python3 tools/next_cpm_setup.py prepare --zip disks/cpm3bin_unix.zip
   ```
   *(Requires `mtools` (`mcopy`, `mdir`, `mmd`, `mdel`, `mtype`); install via
   system package or hermetic extraction into `tools/mtools/` per Section
   3.4.)*

#### 4.2.3 Headless Decoupling via `tools/fake_libs/`
To run ZEsarUX headlessly in automated test harnesses and CI environments
without requiring host X11, SDL, or audio server daemons, stub libraries can
be built in `tools/fake_libs/`:

```bash
mkdir -p tools/fake_libs
cd tools/fake_libs

# Create minimal stubs (with ELF symbol version scripts for Ubuntu 24.04)
cat << 'EOF' > sdl.c
int SDL_Init(unsigned int f) { return 0; }
int SDL_InitSubSystem(unsigned int f) { return 0; }
void SDL_Quit(void) {}
const char *SDL_GetError(void) { return ""; }
int SDL_OpenAudio(void *d, void *o) { return 0; }
void SDL_CloseAudio(void) {}
void SDL_PauseAudio(int p) {}
void SDL_MixAudio(void *d, const void *s, unsigned int l, int v) {}
int SDL_NumJoysticks(void) { return 0; }
const char *SDL_JoystickName(int i) { return ""; }
void *SDL_JoystickOpen(int i) { return (void *)0; }
int SDL_JoystickNumAxes(void *j) { return 0; }
int SDL_JoystickNumButtons(void *j) { return 0; }
int SDL_JoystickNumHats(void *j) { return 0; }
short SDL_JoystickGetAxis(void *j, int a) { return 0; }
unsigned char SDL_JoystickGetButton(void *j, int b) { return 0; }
unsigned char SDL_JoystickGetHat(void *j, int h) { return 0; }
void *SDL_SetVideoMode(int w, int h, int b, unsigned int f) {
    return (void *)0;
}
void *SDL_CreateRGBSurface(unsigned int f, int w, int h, int d,
                           unsigned int r, unsigned int g,
                           unsigned int b, unsigned int a) { return (void *)0; }
void **SDL_ListModes(void *f, unsigned int fl) { return (void **)0; }
int SDL_PollEvent(void *e) { return 0; }
int SDL_ShowCursor(int t) { return 0; }
int SDL_SoftStretch(void *s, void *sr, void *d, void *dr) { return 0; }
void SDL_UpdateRect(void *s, int x, int y, int w, int h) {}
void SDL_WM_SetCaption(const char *t, const char *i) {}
void *SDL_AddTimer(unsigned int i, void *cb, void *p) { return (void *)0; }
int SDL_RemoveTimer(void *id) { return 0; }
EOF

cat << 'EOF' > ncurses.c
void *initscr(void) { return (void *)0; }
int endwin(void) { return 0; }
int nodelay(void *w, int b) { return 0; }
int noecho(void) { return 0; }
int cbreak(void) { return 0; }
int curs_set(int v) { return 0; }
int getmouse(void *e) { return 0; }
int has_colors(void) { return 0; }
int init_pair(short p, short f, short b) { return 0; }
int intrflush(void *w, int b) { return 0; }
int keypad(void *w, int b) { return 0; }
unsigned long mousemask(unsigned long n, unsigned long *o) { return 0; }
int raw(void) { return 0; }
int start_color(void) { return 0; }
int waddch(void *w, unsigned long ch) { return 0; }
int waddnstr(void *w, const char *s, int n) { return 0; }
int wattr_on(void *w, unsigned long a, void *o) { return 0; }
int wclear(void *w) { return 0; }
int wgetch(void *w) { return -1; }
unsigned long winch(void *w) { return 0; }
int wmove(void *w, int y, int x) { return 0; }
int wrefresh(void *w) { return 0; }
void wtimeout(void *w, int d) {}
EOF

cat << 'EOF' > ncurses.map
NCURSES6_5.0.19991023 {
    global:
        endwin; getmouse; has_colors; init_pair; initscr; mousemask; noecho;
        start_color; waddch; waddnstr; wattr_on; wclear; wgetch; winch; wmove;
        wrefresh;
    local: *;
};
EOF

cat << 'EOF' > pulse.c
void *pa_simple_new(void) { return (void *)0; }
void pa_simple_free(void *s) {}
int pa_simple_read(void *s, void *d, unsigned long b, int *e) { return 0; }
int pa_simple_write(void *s, const void *d, unsigned long b, int *e) {
    return 0;
}
EOF

cat << 'EOF' > pulse.map
PULSE_0 {
    global: pa_simple_new; pa_simple_free; pa_simple_read; pa_simple_write;
    local: *;
};
EOF

cat << 'EOF' > sndfile.c
void *sf_open(const char *p, int m, void *s) { return (void *)0; }
int sf_close(void *s) { return 0; }
const char *sf_strerror(void *s) { return ""; }
long sf_write_raw(void *s, const void *p, long b) { return 0; }
EOF

cat << 'EOF' > sndfile.map
libsndfile.so.1.0 {
    global: sf_open; sf_close; sf_strerror; sf_write_raw;
    local: *;
};
EOF

gcc -shared -fPIC -o libSDL-1.2.so.0 sdl.c
gcc -shared -fPIC -Wl,--version-script=ncurses.map -o libncurses.so.6 ncurses.c
gcc -shared -fPIC -Wl,--version-script=pulse.map -o libpulse-simple.so.0 pulse.c
gcc -shared -fPIC -Wl,--version-script=sndfile.map -o libsndfile.so.1 sndfile.c
```

The test harness launches ZEsarUX headlessly using:
```bash
export LD_LIBRARY_PATH="$TOOLS_DIR/fake_libs:$LD_LIBRARY_PATH"
```

---

## 5. Linux Native Port Toolchains (Hermetic Setup & Wrappers)

To ensure full cross-variant reproducibility without requiring root privileges
or polluting host system packages, native compilers can be extracted directly
into `tools/` with standalone executable wrappers.

Each native toolchain supports two installation methods:
1. **Host System Package (Turnkey / Requires `sudo`)**: Install using the
   host distribution package manager. The `Makefile` automatically discovers
   and invokes system `PATH` executables (except `CARGO`/`RUSTC`, which default
   to `tools/rust/bin/`).
2. **Hermetic User-Space Extraction (Portable / Unprivileged)**: Download
   official standalone archives or extract distribution packages directly into
   `tools/` with standalone shell wrappers, requiring no `sudo` access.

> [!TIP]
> **Minimal Containers with Empty `/var/lib/apt/lists/`**:
> When running unprivileged `apt-get download` in a clean container image,
> initialize a private user-space apt cache first so package resolution works
> without `sudo`:
> ```bash
> APT_USER=/tmp/apt_user
> mkdir -p "$APT_USER/lists/partial" "$APT_USER/cache/archives/partial"
> touch "$APT_USER/status"
> APT_OPTS="-o Dir::State::lists=$APT_USER/lists \
>   -o Dir::Cache=$APT_USER/cache -o Dir::State::status=$APT_USER/status"
> apt-get $APT_OPTS update
> # Then invoke: apt-get $APT_OPTS download <packages...>
> ```

### 5.1 GNU Fortran (`tools/gfortran/`)
* **Role**: Builds Profile 13 (`se-for`).
* **Method A: Host System Package**:
  - **Debian / Ubuntu / Raspberry Pi OS**:
    ```bash
    sudo apt-get install -y gfortran
    ```
    *(Note: On Debian 12 / Raspberry Pi OS Bookworm, this installs
    `gfortran-12`. On Ubuntu 24.04, this installs `gfortran-13`. The
    `Makefile` invokes `gfortran` from system `PATH` on all releases).*
  - **Fedora / RHEL**: `sudo dnf install -y gcc-gfortran`
  - *Fallback*: The `Makefile` automatically invokes `gfortran` from `PATH`.
* **Method B: Hermetic User-Space Extraction**:
  Download distribution packages using unprivileged `apt-get download`:
  ```bash
  mkdir -p tools/gfortran_dl tools/gfortran/bin tools/gfortran/usr
  cd tools/gfortran_dl
  # Debian 12 / Raspberry Pi OS (Bookworm):
  # apt-get download gfortran-12 gcc-12 libgfortran-12-dev libgfortran5
  # Ubuntu 24.04 (Noble) -- gfortran-13/gcc-13 are wrapper meta-packages;
  # actual compiler binaries and crtbeginS.o require the subpackages below:
  apt-get download gfortran-13 gfortran-13-x86-64-linux-gnu \
      gcc-13 gcc-13-x86-64-linux-gnu libgcc-13-dev \
      libgfortran-13-dev libgfortran5
  for deb in *.deb; do dpkg -x "$deb" ../gfortran; done
  ```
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
      -B"$GFORTRAN_ROOT/usr/lib/gcc/x86_64-linux-gnu/13/" \
      -L"$GFORTRAN_ROOT/usr/lib/gcc/x86_64-linux-gnu/13" \
      -L"$GFORTRAN_ROOT/usr/lib/x86_64-linux-gnu" \
      -Wl,-rpath,"$GFORTRAN_ROOT/usr/lib/x86_64-linux-gnu" \
      -Wl,-rpath,"$GFORTRAN_ROOT/usr/lib/gcc/x86_64-linux-gnu/13" \
      "$@"
  ```
  Ensure execution permissions: `chmod +x tools/gfortran/bin/gfortran`.
* **Verification**: `tools/gfortran/bin/gfortran --version` or
  `gfortran --version`.

### 5.2 Go Toolchain (`tools/go/`)
* **Role**: Builds Profile 12 (`se-go`).
* **Method A: Host System Package**:
  - **Debian / Ubuntu**: `sudo apt-get install -y golang-go`
  - **Fedora / RHEL**: `sudo dnf install -y golang`
  - *Fallback*: The `Makefile` automatically invokes `go` from `PATH`.
* **Method B: Official Standalone Archive**:
  Official binary tarballs are hosted on `https://go.dev/dl/`:
  ```bash
  VERSION="1.22.8"  # Or desired release version, e.g. 1.23.2
  ARCH="amd64"      # Or arm64
  TARBALL="go${VERSION}.linux-${ARCH}.tar.gz"

  cd tools
  curl -LO "https://go.dev/dl/${TARBALL}"
  tar -xzf "${TARBALL}"
  # Unpacks directly into tools/go/bin/go
  ```
* **Verification**: `tools/go/bin/go version` or `go version`.

### 5.3 Steel Bank Common Lisp (`tools/sbcl/`)
* **Role**: Builds Profile 15 (`se-lisp`).
* **Method A: Host System Package**:
  - **Debian / Ubuntu**: `sudo apt-get install -y sbcl`
  - **Fedora / RHEL**: `sudo dnf install -y sbcl`
  - *Fallback*: The `Makefile` automatically invokes `sbcl` from `PATH`.
* **Method B: Official Standalone Archive**:
  Official standalone binary archives are hosted on SourceForge:
  ```bash
  VERSION="2.4.9"   # Or desired release version
  ARCH="x86-64"     # Or arm64
  TARBALL="sbcl-${VERSION}-${ARCH}-linux-binary.tar.bz2"
  SF_URL="https://downloads.sourceforge.net/project/sbcl/sbcl/${VERSION}"
  URL="${SF_URL}/${TARBALL}"

  mkdir -p tools/sbcl_dl
  cd tools/sbcl_dl
  curl -fLO "${URL}"
  tar -xjf "${TARBALL}"
  cd "sbcl-${VERSION}-${ARCH}-linux"
  INSTALL_ROOT="$(pwd)/../../sbcl" sh install.sh
  ```
  This installs `tools/sbcl/bin/sbcl` and `tools/sbcl/lib/sbcl/sbcl.core`.
* **Verification**: `tools/sbcl/bin/sbcl --version` or `sbcl --version`.

### 5.4 Free Pascal Compiler (`tools/fpc/`)
* **Role**: Builds Profile 9 (`se-pas`).
* **Method A: Host System Package**:
  - **Debian / Ubuntu**:
    `sudo apt-get install -y fpc fp-compiler fp-units-base fp-units-rtl`
  - **Fedora / RHEL**: `sudo dnf install -y fpc`
  - *Fallback*: The `Makefile` automatically invokes `fpc` from `PATH`.
* **Method B: Hermetic User-Space Extraction**:
  Download distribution packages using unprivileged `apt-get download`:
  ```bash
  mkdir -p tools/fpc_dl tools/fpc/bin tools/fpc/etc tools/fpc/usr
  cd tools/fpc_dl
  apt-get download fpc fp-compiler-3.2.2 fp-units-base-3.2.2 \
      fp-units-rtl-3.2.2 fp-utils-3.2.2
  for deb in *.deb; do dpkg -x "$deb" ../fpc; done
  ```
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
  Ensure execution permissions: `chmod +x tools/fpc/bin/fpc`.
* **Verification**: `tools/fpc/bin/fpc -iV` or `fpc -iV`.

### 5.5 GNAT Ada Compiler (`tools/gnat/`)
* **Role**: Builds Profile 10 (`se-ada`).
* **Method A: Host System Package**:
  - **Debian / Ubuntu / Raspberry Pi OS**:
    ```bash
    sudo apt-get install -y gnat
    ```
    *(Note: On Debian 12 and Raspberry Pi OS Bookworm, the official package is
    `gnat` which pulls `gnat-12`. Do not run `sudo apt-get install gnat-13` on
    Raspberry Pi OS / Debian Bookworm because version 13 is not packaged in the
    standard repository, resulting in "unable to locate package gnat-13". On
    Ubuntu 24.04, `gnat` pulls `gnat-13`. Both versions fully support
    `-gnat2012`).*
  - **Fedora / RHEL**: `sudo dnf install -y gcc-gnat`
  - *Fallback*: The `Makefile` automatically invokes `gnatmake` from `PATH`.
* **Method B: Hermetic User-Space Extraction**:
  Download distribution packages using unprivileged `apt-get download`:
  ```bash
  mkdir -p tools/gnat_dl tools/gnat/bin tools/gnat/usr
  cd tools/gnat_dl
  # Debian 12 / Raspberry Pi OS (Bookworm):
  # apt-get download gnat-12 libgnat-12 gcc-12
  # Ubuntu 24.04 (Noble) -- gnat-13/gcc-13 are wrapper meta-packages;
  # actual compiler binaries and libgcc require the subpackages below:
  apt-get download gnat-13 gnat-13-x86-64-linux-gnu libgnat-13 \
      gcc-13 gcc-13-x86-64-linux-gnu libgcc-13-dev
  for deb in *.deb; do dpkg -x "$deb" ../gnat; done
  ```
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
  CARG1="-B$GNAT_ROOT/usr/libexec/gcc/x86_64-linux-gnu/13/"
  CARG2="-B$GNAT_ROOT/usr/lib/gcc/x86_64-linux-gnu/13/"
  LARG0="-B$GNAT_ROOT/usr/lib/gcc/x86_64-linux-gnu/13/"
  LARG1="-L$GNAT_ROOT/usr/lib/x86_64-linux-gnu"
  LARG2="-L$GNAT_ROOT/usr/lib/gcc/x86_64-linux-gnu/13"
  LARG3="-Wl,-rpath=$GNAT_ROOT/usr/lib/x86_64-linux-gnu"
  LARG4="-L$GNAT_ROOT/usr/lib/gcc/x86_64-linux-gnu/13/adalib"

  exec "$GNAT_ROOT/usr/bin/x86_64-linux-gnu-gnatmake-13" \
      "$RTS_ARG" "$@" -cargs "$CARG1" "$CARG2" \
      -largs "$LARG0" "$LARG1" "$LARG2" "$LARG3" "$LARG4"
  ```
  Ensure execution permissions: `chmod +x tools/gnat/bin/gnatmake`.
* **Verification**: `tools/gnat/bin/gnatmake --version` or
  `gnatmake --version`.

### 5.6 OpenJDK Java (`tools/jdk/`)
* **Role**: Builds Profile 17 (`se-java`).
* **Method A: Host System Package**:
  - **Debian / Ubuntu / Raspberry Pi OS**:
    ```bash
    sudo apt-get install -y default-jdk
    ```
    *(Note: On Debian 12 and Raspberry Pi OS Bookworm, `default-jdk` installs
    OpenJDK 17, which builds `se-java` cleanly. `openjdk-21-jdk` is not in
    standard Bookworm repositories. On Ubuntu 24.04, `default-jdk` installs
    OpenJDK 21).*
  - **Fedora / RHEL**: `sudo dnf install -y java-21-openjdk-devel`
  - *Fallback*: The `Makefile` automatically invokes `javac` and `java`
    from `PATH`.
* **Method B: Official Standalone Archive (Adoptium Temurin)**:
  Official distribution-agnostic OpenJDK tarballs are hosted by Adoptium:
  ```bash
  VERSION="21.0.5_11"
  TAG="jdk-21.0.5%2B11"
  ARCH="x64"        # Or aarch64
  TARBALL="OpenJDK21U-jdk_${ARCH}_linux_hotspot_${VERSION}.tar.gz"
  GH_REL="https://github.com/adoptium/temurin21-binaries/releases/download"
  URL="${GH_REL}/${TAG}/${TARBALL}"

  mkdir -p tools/jdk
  cd tools
  curl -LO "${URL}"
  tar -xzf "${TARBALL}" --strip-components=1 -C jdk
  ```
  This extracts `tools/jdk/bin/javac`, `tools/jdk/bin/java`, and JNI headers
  into `tools/jdk/include/` directly without wrapper scripts.
* **Alternative: Unprivileged Package Extraction**:
  ```bash
  mkdir -p tools/jdk_dl tools/jdk/bin tools/jdk/usr
  cd tools/jdk_dl
  apt-get download openjdk-21-jdk-headless openjdk-21-jre-headless
  for deb in *.deb; do dpkg -x "$deb" ../jdk; done
  ```
  Wrapper script (`tools/jdk/bin/javac`):
  ```sh
  #!/bin/sh
  SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
  JDK_HOME="$(cd "$SCRIPT_DIR/../usr/lib/jvm/java-21-openjdk-amd64" && pwd)"
  export JAVA_HOME="$JDK_HOME"
  exec "$JDK_HOME/bin/javac" "$@"
  ```
  Ensure execution permissions: `chmod +x tools/jdk/bin/javac`.
* **Verification**: `tools/jdk/bin/javac -version` and
  `tools/jdk/bin/java -version`.

### 5.7 Algol 68 Genie (`tools/algol68g/`)
* **Role**: Builds Profile 11 (`se-a68`).
* **Method A: Host System Package**:
  - **Debian / Ubuntu**: `sudo apt-get install -y algol68g`
  - *Fallback*: The `Makefile` automatically invokes `a68g` from `PATH`.
* **Method B: Source Tarball Compilation or Unprivileged Extraction**:
  1. **Option 1: Compile from Official Source Release**:
     ```bash
     cd tools
     VERSION="3.5.15"
     curl -LO "https://jmvdveer.home.xs4all.nl/algol68g-${VERSION}.tar.gz"
     tar -xzf "algol68g-${VERSION}.tar.gz"
     cd "algol68g-${VERSION}"
     ./configure --prefix="$(pwd)/../../algol68g"
     make -j$(nproc) && make install
     ```
  2. **Option 2: Unprivileged Package Extraction**:
     ```bash
     mkdir -p tools/algol68g_dl tools/algol68g/bin tools/algol68g/usr
     cd tools/algol68g_dl
     # Include shared runtime libraries needed in minimal containers
     apt-get download algol68g libgsl27 libgslcblas0 libmpfr6 \
         libpq5 libreadline8t64
     for deb in *.deb; do dpkg -x "$deb" ../algol68g; done
     ```
     Wrapper script (`tools/algol68g/bin/a68g`):
     ```sh
     #!/bin/sh
     SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
     A68G_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
     export LD_LIBRARY_PATH="$A68G_ROOT/usr/lib/x86_64-linux-gnu:\
     $LD_LIBRARY_PATH"
     export CPATH="$A68G_ROOT/usr/include:$CPATH"
     export C_INCLUDE_PATH="$A68G_ROOT/usr/include:$C_INCLUDE_PATH"
     exec "$A68G_ROOT/usr/bin/a68g" "$@"
     ```
     Ensure execution permissions: `chmod +x tools/algol68g/bin/a68g`.
* **Verification**: `tools/algol68g/bin/a68g --version` or `a68g --version`.

### 5.8 Rust Toolchain (`tools/rust/`)
* **Role**: Builds Profile 6 (`se-rs`).
* **Method A: Host System Package**:
  - **Debian / Ubuntu**: `sudo apt-get install -y cargo rustc`
  - **Fedora / RHEL**: `sudo dnf install -y cargo rustc`
  - *Note*: `Makefile` defaults `CARGO`/`RUSTC` to `$(TOOLS_ROOT)/rust/bin/`.
    When using system packages, either pass `CARGO=cargo RUSTC=rustc` or
    symlink `/usr/bin/{cargo,rustc}` into `tools/rust/bin/`.
* **Method B: Official Standalone Hermetic Release**:
  Official standalone Rust binary archives are hosted on the static Rust
  release distribution server (`https://static.rust-lang.org/dist/`):
  ```bash
  # Architecture: x86_64-unknown-linux-gnu or aarch64-unknown-linux-gnu
  ARCH="x86_64-unknown-linux-gnu"
  VERSION="1.85.0"  # Verified release version (or stable)
  TARBALL="rust-${VERSION}-${ARCH}.tar.gz"

  mkdir -p tools/rust_dl
  cd tools/rust_dl
  curl -LO "https://static.rust-lang.org/dist/${TARBALL}"
  tar -xzf "${TARBALL}"
  ```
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

### 5.9 Interpreters & Native Host Compilers
Standard scripting and C/C++ variants run directly using host system tools:
* **Python (`se-py`, Profile 7)**: Requires Python 3.10+ with standard library
  `ctypes`. Verify with `python3 --version`.
* **Perl (`se-pl`, Profile 14)**:
  Requires Perl 5.34+ with standard `DynaLoader`. Verify with `perl -v`.
* **Native C (`se-linux`, Profile 4)**: Standard GCC / Clang C compiler.
  Verify with `gcc --version`.
* **C++20 (`se-cpp`, Profile 16)**: Standard GCC / Clang compiler supporting
  `-std=c++20` (GCC 13+ recommended). Verify with `g++ --version`.

### 5.10 Linux Shared Object (.so) Plugin Discipline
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
make SE.COM            # Primary Z80 assembly CP/M binary (47,360 bytes)
make SEC.COM           # Semantic equivalent C CP/M binary via z88dk zcc
make plugins           # Assemble all CP/M plugin overlays (ROT13, FATFS, etc.)
make git-com           # Standalone CP/M Git utility (GIT.COM)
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
Automates building all 19 SE variants sequentially, continuing past failures,
capturing error diagnostics, and printing an 80-column summary table:
```bash
make build-all
# or directly:
python3 build_all_variants.py
```
Options include `--list` to enumerate targets, `--only <list>` to run a subset,
`--verbose` for live streaming output, and `--clean` to clean each target
before building.

### 6.4 Building Release Snapshots (`RELEASES/`)
`create_releases.py` creates and populates a top-level `RELEASES/` directory
(gitignored) with a flat, deduplicated snapshot of all latest build artifacts
grouped by OS-CPU directory, along with generated technical reports and
SHA-256 checksums:

```bash
# Full clean build of all 19 core targets + companion tools, then snapshot:
python3 create_releases.py --build --clean --verify

# Snapshot existing build outputs without rebuilding:
python3 create_releases.py --verify

# Custom output directory or explicit Linux architecture label:
python3 create_releases.py --arch Linux-x86-64 --output /tmp/SE_RELEASES
```

#### Command-Line Options
- `--build`: Runs `build_all_variants.py` (all 19 core targets) plus companion
  CP/M targets (`make crc32-com`, `make grep-com`, `make secz80`) before
  populating `RELEASES/`.
- `--clean`: Deletes the existing `RELEASES/` tree before repopulating.
  Without `--clean`, sibling `Linux-<other-arch>/` directories are preserved
  so running on both `x86_64` and `aarch64` hosts accumulates a combined
  multi-architecture snapshot.
- `--verify`: Validates every file listed in `RELEASES/SHA256SUMS` and asserts
  that every OS-CPU directory is non-empty.
- `--arch <label>`: Overrides auto-detected Linux directory name
  (`Linux-x86-64` on `x86_64`, `Linux-ARM64` on `aarch64`).
- `--output <path>`: Writes the snapshot to a custom target path instead of
  `<repo_root>/RELEASES`.

#### Generated `RELEASES/` Layout
```text
RELEASES/
├── MANIFEST.txt       # Snapshot metadata, per-OS summary, full file list
├── SHA256SUMS         # SHA-256 checksums (verify via sha256sum -c SHA256SUMS)
├── CPM-80/            # SE.COM, SEC.COM, SEC_CZ80.COM, GIT.COM, GREP.COM,
│                      # CRC32.COM, PLUGIN.CFG, guides, 21 RomWBW plugins
├── SECZ80/            # Native CP/M-80 SECZ80 C compiler suite, runtime
│                      # objects (CRT0*.OBJ), LIBC/LIBFLOAT, CRLF *.H headers
├── CPM-86/            # Populated automatically when SE.CMD is present
├── CPM-NEXT/          # SE_NEXT.COM, PLUGIN.CFG, 11 4K/8K Next plugins
├── NEXT/              # SE.NEX, SE, .se, HELPNEXT.OVL (NextZXOS)
├── Linux-<ARCH>/      # All 12 Linux executables/launchers flat, shared
│                      # plugins/{PLUGIN.CFG, *.so}, and supporting runtime
│                      # libraries under ports/{a68,java,perl,python}/
└── DOCS/              # RELEASE_NOTES.md, TPA_REPORT.txt, PLUGIN_ABI_REPORT,
                       # PLUGIN_VERSIONS.txt, guides, LICENSE, CPMTXT/*.TXT
```

#### Running & Verifying Staged Binaries In Place
- **Checksum verification**:
  ```bash
  cd RELEASES && sha256sum -c SHA256SUMS
  ```
- **Linux editors**: Run directly inside `RELEASES/Linux-<ARCH>/` so all 12
  ports autoload `plugins/PLUGIN.CFG` and `plugins/*.so` automatically:
  ```bash
  cd RELEASES/Linux-ARM64   # or Linux-x86-64
  ./se-linux                # or ./se-rs, ./se-cpp, ./se-py, ./se-java, ...
  ```
  Launcher ports (`se-a68`, `se-pl`, `se-java`, `se-py`) resolve their
  supporting runtime libraries under `ports/{a68,perl,java,python}/` relative
  to the launcher directory even when invoked from another working directory.
- **CP/M-80 & Next**: Copy the flat files inside `RELEASES/CPM-80/` or
  `RELEASES/CPM-NEXT/` onto a CP/M drive/user area to run directly in place.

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
