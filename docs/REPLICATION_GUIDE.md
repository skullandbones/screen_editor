# Replicating the SE.COM Antigravity Build Environment from Scratch

This guide provides step-by-step instructions to replicate the complete
**`SE.COM`** development, compilation, emulation, and testing environment on a
fresh Linux host (Debian, Ubuntu, Linux Mint, or compatible distribution).

Following these steps allows any developer or AI agent to construct the exact
toolchains, firmware images, emulator, and multi-worktree environment used by
the Antigravity agent system.

---

## 1. Host System Package Prerequisites

Update your package index and install the native build tools, compiler
prerequisites, Python 3 environment, and CP/M disk utilities:

```bash
sudo apt-get update
sudo apt-get install -y \
    build-essential \
    git \
    curl \
    unzip \
    zip \
    xxd \
    pkg-config \
    bison \
    flex \
    m4 \
    libxml2-dev \
    libicu-dev \
    liblzma-dev \
    zlib1g-dev \
    libboost-all-dev \
    libgmp-dev \
    libmodern-perl-perl \
    cpmtools \
    mtools \
    dosfstools \
    python3 \
    python3-venv \
    python3-pip
```

> **Unprivileged / Container Environments**: When `sudo` or system package
> installation is unavailable or prohibited (see `AGENTS.md` Section 3.4),
> follow Method B in `docs/BUILD_SETUP.md` (Section 3.4 and Section 5) to
> extract packages hermetically into `tools/` using unprivileged
> `apt-get download` + `dpkg -x` with a private apt cache:
>
> ```bash
> APT_USER=/tmp/apt_user_utils
> mkdir -p "$APT_USER/lists/partial" "$APT_USER/cache/archives/partial" \
>     "$APT_USER/debs"
> touch "$APT_USER/status"
> APT_OPTS="-o Dir::State::lists=$APT_USER/lists \
>   -o Dir::Cache=$APT_USER/cache -o Dir::State::status=$APT_USER/status"
> apt-get $APT_OPTS update
> cd "$APT_USER/debs"
> apt-get $APT_OPTS download mtools dosfstools unzip zip xxd
> for pkg in mtools dosfstools unzip zip xxd; do
>     mkdir -p "$HOME/experiment/tools/$pkg"
>     for deb in ${pkg}_*.deb; do
>         dpkg -x "$deb" "$HOME/experiment/tools/$pkg"
>     done
> done
> ```
>
> For NextCPM regression suites (`make test-nextcpm-reg`), also stage the CP/M
> 3 system archive:
> ```bash
> curl -fLo "$HOME/experiment/tools/zesarux/cpm3bin_unix.zip" \
>     http://www.cpm.z80.de/download/cpm3bin_unix.zip
> cp "$HOME/experiment/tools/zesarux/cpm3bin_unix.zip" disks/cpm3bin_unix.zip
> ```

---

## 2. Verified Tool & Component Versions

The complete development stack is verified against these tool versions:

| Component | Version / Commit | Purpose / Origin |
| :--- | :--- | :--- |
| **Antigravity** | `2.19.1` | Agentic AI coding environment |
| **`z88dk-z80asm`** | `v2.4+` (`b9b1d45`) | Z80 Macro Assembler (z88dk/z88dk) |
| **`rc2014` Emulator** | Master (`b145b90`) | RC2014 hardware emulator |
| **`apc_control`** | `main` (`22cde89`) | APC AP7920 PDU scripts (RC2014 HIL) |
| **RomWBW** | `v3.6.0` (2026-03-28) | RC2014 ROM and master disk images |
| **`cpmtools`** | RomWBW bundle | `cpmcp` / `cpmrm` disk utilities |
| **`mtools`** | `4.0.43` | FAT16/32 SD/MMC tools (`mcopy`, `mdir`, `mtype`) |
| **`dosfstools`** | `4.2` | FAT16 test image formatter (`mkfs.vfat`) |
| **`unzip` / `zip`** | `6.00` / `3.0` | Archive utilities (RomWBW, CP/M 3) |
| **`xxd`** | `2023-10-25` | Binary hex dump inspection |
| **`diskdefs`** | `wbw_hd1k_0` format | RomWBW 512B/sector disk geometry |
| **Python** | `3.12.3` | Test harness & automation runner |
| **`pyserial`** | `3.5` | Serial terminal emulation library |
| **`xmodem`** | `0.5.0` | Hardware binary transfer protocol |
| **GCC** | `13.3.0` | C compiler for emulator & plugins |
| **GNU Make** | `4.3` | Build orchestration engine |

---

## 3. Directory Layout & Repository Setup

The project uses a structured workspace where toolchains reside in `tools/` and
isolated development branches reside in `src/se.com_dev/`:

```bash
# 1. Create main project root
mkdir -p ~/experiment
cd ~/experiment

# 2. Create tools directory
mkdir -p tools
```

### 2.1 Cloning the Screen Editor Repository

Clone the master repository into `src/screen_editor`:

```bash
mkdir -p src
git clone <git-repo-url> src/screen_editor
cd src/screen_editor
```

### 2.2 Configuring Git Hooks & Agent Worktrees

The Antigravity system uses git worktrees to keep feature development isolated
from the `master` branch while sharing git objects:

```bash
# Configure conventional commit message validation hook
git config core.hooksPath .githooks

# Create development worktree for feature branch agy1_dev_branch
git worktree add ../se.com_dev/agy1_dev -b agy1_dev_branch

# Configure commit hook inside the worktree
cd ../se.com_dev/agy1_dev
git config core.hooksPath .githooks
```

---

## 4. Bootstrapping Toolchains in `tools/`

Return to `~/experiment` to set up the external tool components:

```bash
cd ~/experiment/tools
```

### 4.1 Z88DK (Z80 Macro Assembler: `z88dk-z80asm`)

`SE.COM` relies on `z88dk-z80asm` for assembly, symbol map generation, and
binary generation.

```bash
# Clone the official z88dk repository
git clone https://github.com/z88dk/z88dk.git z88dk
cd z88dk

# Checkout tested commit and initialize required submodules
git checkout b9b1d45749e01a896fe329b1bdcdd8dc628ee2d4
git submodule update --init --recursive

# Compile z88dk toolchain binaries (builds z88dk-z80asm and zcc in bin/)
# NOTE: BUILD_SDCC must be unset (BUILD_SDCC=0 still triggers SDCC in make)
unset BUILD_SDCC
MAKE_CONCURRENCY=-j$(nproc) ./build.sh

cd ~/experiment/tools
```

Create the environment helper script `tools/source_z88dk`:

```bash
cat << 'EOF' > ~/experiment/tools/source_z88dk
EXP_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$EXP_ROOT/tools/z88dk/bin:$PATH"
export ZCCCFG="$EXP_ROOT/tools/z88dk/lib/config"
EOF
```

### 4.2 RC2014 Hardware Emulator (`rc2014`)

The automated regression test suite executes against Alan Cox's multi-system
RC2014 emulator with RomWBW HBIOS bank-switching support. In headless
containers without `libsdl2-dev`, clone from the local `colossus` mirror which
includes the headless SDL2 patch:

```bash
# Local mirror with headless SDL2 patch (preferred in containers):
git clone ssh://git@192.168.1.53:2223/git_repos/rc2014_emu.git rc2014_emu
# Or upstream GitHub (requires SDL2 headers if unpatched):
# git clone https://github.com/etchedpixels/RC2014.git rc2014_emu
cd rc2014_emu

# Compile the rc2014 executable
make -j$(nproc) rc2014

cd ~/experiment/tools
```

### 4.3 RomWBW Firmware & Master Disk Image (`romwbw_src`)

Obtain the official RomWBW release package (**v3.6.0 or later**, strictly
required for `SE.COM` runtime and banking support) containing standard RC2014
ROM binaries, master disk images, and disk definitions:

```bash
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

# Build native Linux cpmtools from RomWBW's bundled Unix sources
# (v3.6.0 does not pre-bundle Tools/Linux/ binaries; skip fsed.cpm which
# requires ncurses.h). This bakes Tools/cpmtools/diskdefs into the binaries.
cd Tools/unix/cpmtools
make -j$(nproc) cpmls cpmcp cpmrm mkfs.cpm fsck.cpm cpmchmod cpmchattr
mkdir -p ../../Linux
cp -f cpmls cpmcp cpmrm mkfs.cpm fsck.cpm cpmchmod cpmchattr ../../Linux/
chmod +x ../../Linux/*

cd ~/experiment/tools
```

### 4.4 CP/M Disk Definitions Setup

Ensure the RomWBW disk definition for `wbw_hd1k_0` is accessible:

```bash
mkdir -p cpmtools
cp romwbw_src/Tools/cpmtools/diskdefs cpmtools/diskdefs
export DISKDEFS="$HOME/experiment/tools/cpmtools/diskdefs"
```

### 4.5 APC AP7920 PDU Control Scripts (`apc_control`, Optional for HIL)

Physical RC2014 Hardware-in-the-Loop (HIL) tests (`tests/hil/`) control AC
power cycling on the APC AP7920 Switched Rack PDU (`192.168.1.105`) through a
separate zero-dependency Python 3 repository (`apc_control`, standard library
only). Clone it into `tools/apc_control`:

```bash
git clone ssh://git@192.168.1.53:2223/git_repos/apc_control.git apc_control

# Verify SNMPv1 unit tests (no PDU required)
python3 -m unittest discover -s apc_control -p "test_*.py"

# Query live PDU load and outlet states (requires lab LAN access)
python3 apc_control/apc_ctl.py status
```

`tests/hil/pdu_manager.py` resolves `apc_ctl.py` automatically in this order:
1. `APC_CTL_DIR` environment variable (direct path containing `apc_ctl.py`).
2. `$TOOLS_DIR/apc_control` or `$TOOL_DIR/apc_control`.
3. `<ancestor>/tools/apc_control` at depths 3, 4, or 5 above
   `tests/hil/pdu_manager.py` (for example, `~/experiment/tools/apc_control`).
   Note that `<repo_root>/tools/apc_control` is depth 2 and requires exporting
   `APC_CTL_DIR` or `TOOLS_DIR`.
4. Static fallback paths (`/home/ai_user/projects/experiment/tools/apc_control`
   and legacy host paths).

If cloning outside `~/experiment/tools/apc_control` (such as on a standalone
Raspberry Pi HIL runner), export `APC_CTL_DIR`:

```bash
export APC_CTL_DIR=/path/to/apc_control
```

Optional runtime overrides supported by `apc_ctl.py`: `APC_HOST` (default
`192.168.1.105`), `APC_SNMP_PORT` (`161`), `APC_READ_COMMUNITY` (`public`),
and `APC_WRITE_COMMUNITY` (`private`).

---

## 5. Python Virtual Environment Setup

Set up a Python 3 virtual environment for serial interaction and test harness
support:

```bash
cd ~/experiment/src/se.com_dev/agy1_dev

python3 -m venv .venv
source .venv/bin/activate
pip install pyserial xmodem
```

---

## 6. Verification Checklist: Testing the Fresh Environment

Execute these sanity checks in sequence to verify that every component is
correctly installed and functional:

### Step 1: Verify Assembler
```bash
source ~/experiment/tools/source_z88dk
z88dk-z80asm -h
```
*Expected*: Displays `z88dk-z80asm` version and usage flags.

### Step 2: Assemble SE.COM
```bash
cd ~/experiment/src/se.com_dev/agy1_dev
make -B SE.COM
```
*Expected*: Assembles `src/se.asm` into `SE.COM` (47,360 bytes).

### Step 3: Check Memory Headroom (TPA)
```bash
make check-tpa
```
*Expected*: Outputs `VERDICT: [ PASS ] Headroom: +2,048 bytes`.

### Step 4: Check 80-Column Line Length & Python Security
```bash
make check-lines
make check-security
```
*Expected*: Outputs `[+] Line length check PASSED` and
`[+] Python security audit PASSED`.

### Step 5: Build Plugins & Verify All 19 Variants
```bash
make plugins
python3 build_all_variants.py
```
*Expected*: Assembles all 22 CP/M plugin overlays and Far RAM binaries, and
achieves `Total Targets: 19 | Passed: 19 | Failed: 0`.

### Step 6: Initialize Test Disk Image
```bash
make image
```
*Expected*: Creates `disks/hd1k_combo.img` and copies `SE.COM` and plugins.

### Step 7: Run an Isolated Emulator Test
```bash
python3 tests/isolate_step.py 65
```
*Expected*: Boots the RC2014 emulator, runs the About Screen test, and
reports `[+] STEP 65 PASSED`.

### Step 8: Run Block Modal Tests
```bash
python3 tests/test_block_modal.py
```
*Expected*: Tests 1-10 pass cleanly (`[+] All Block Modal tests PASSED`).

### Step 9: Run Full Regression Suite
```bash
python3 tests/test_editor_headless.py
```
*Expected*: All 74 automated emulator tests pass cleanly.

---

## 7. Physical Hardware Deployment (Optional)

If running on real hardware (RC2014, SC126, SC130, SC131):

1. **Connect Serial Console**:
   - Speed / Framing: `115200 bps 8N1`
   - Flow Control: Full-duplex RTR/CTS hardware flow control via RTS/CTS pins
   - Emulation: `VT100` / `ANSI` (e.g. Minicom:
     `minicom -D /dev/ttyUSB0 -b 115200`).
2. **Transfer Binary**:
   - In CP/M: `A>XMODEM R SE.COM`
   - In Minicom: Send file via XMODEM protocol.
3. **Launch**:
   - `A>SE`
