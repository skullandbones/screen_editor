# SE: CP/M Full-Screen Text Editor for RomWBW / RC2014

**SE** (`SE.COM`) is a high-performance, full-screen text editor written in 100%
Z80 assembly, specifically designed and supported to run on CP/M 2.2 / 3.0
systems running **RomWBW v3.6.0 or later** (e.g. RC2014, SC126, Zeta 2, SBC)
communicating over **Minicom** or any standard VT100/ANSI terminal emulator.

---

## Key Features

* **RomWBW v3.6.0+ Firmware Requirement**: Engineered strictly for RomWBW
  v3.6.0 and later. Interfaces directly with standardized HBIOS `RST 08H`
  vectors for Far RAM bank discovery, fast memory copying, and RAM drive
  protection. See
  [docs/HARDWARE_COMPATIBILITY.md](docs/HARDWARE_COMPATIBILITY.md).
* **512KB Extended Memory Buffer**: Breaks the classic 64KB CP/M memory ceiling
  by utilizing RomWBW HBIOS bank switching (`RST 08H`) to allocate and edit
  large files (such as multi-thousand line Z80 assembly source files) in upper
  RAM banks.
* **Canonical Full-Screen UI/UX & Terminal Interface**: Mathematically centered
  workspaces, boxed modal dialogs, universal status bar, direct in-place block
  manipulation, and VT100/ANSI keybindings across all SE variants. See
  [docs/UI_UX_DESIGN.md](docs/UI_UX_DESIGN.md) for the authoritative UI/UX
  specification.
* **Pure Z80 Assembly Implementation**: Self-contained assembly codebase
  (`src/se.asm`) assembled into `SE.COM` via `z88dk-z80asm`.

---

## Toolchain & Build Environment

`SE.COM`, `SEC.COM`, and the companion plugin subsystem are built using the
following tools:
* **`z88dk-z80asm`**: Z80 macro assembler used to assemble `SE.COM` and
  assembly plugins (4K, 8K, 16K, 32K classes).
* **`z88dk` (`zcc` with `sccz80`)**: C cross-compiler toolchain targeting CP/M
  (`+cpm -compiler=sccz80`). Used to compile the C semantic equivalent CP/M
  executable (`SEC.COM`) and the FAT filesystem plugin
  (`plugins/fat/FATFS.PRL`).
* **GNAT Ada (`gnatmake`)**: Ada 2012 compiler used to build the native
  Linux Ada profile (`se-ada`).
* **Algol 68 Genie (`a68g`)**: Algol 68 compiler-interpreter used to run
  and validate the native Linux Algol-68 profile (`se-a68`).
* **Go Toolchain (`go`)**: Go compiler and toolchain (version 1.22+ or 1.27+)
  used to build and validate the native Linux Go profile (`se-go`).
* **Steel Bank Common Lisp (`sbcl`)**: Common Lisp compiler and runtime
  (version 2.4+ or 2.6+) used to build and validate the native Linux LISP
  profile (`se-lisp`).
* **Perl 5 (`perl`)**: Perl 5 interpreter (version 5.20+ or 5.38+) used to run
  and validate the native Linux Perl profile (`se-pl`).
* **GNU Fortran (`gfortran`)**: Modern Fortran (Fortran 2008/2018) compiler
  used to build the native Linux Fortran profile (`se-for`).
* **GCC / Clang C++ (`g++` / `clang++`)**: Modern C++ compiler supporting
  C++20 used to build the native Linux C++ profile (`se-cpp`).
* **OpenJDK (`javac` and `java`)**: Java Development Kit (version 21+)
  used to compile and run the native Linux Java profile (`se-java`).
* **RomWBW Tools & `cpmtools`**: Host Linux tools (`cpmcp`, `cpmrm`, and
  `diskdefs`) used to create and manipulate CP/M disk images (`hd1k_combo.img`).

### Installing the Z88DK Toolchain (`sccz80`)

The Z88DK cross-compiler suite provides `zcc`, `sccz80`, and `z88dk-z80asm`.

#### 1. System Package Prerequisites (Debian / Ubuntu)

Install standard build prerequisites:

```bash
sudo apt-get update
sudo apt-get install -y build-essential libxml2-dev subversion bison flex \
    zlib1g-dev libboost-all-dev texinfo m4
```

#### 2. Build and Install Z88DK from Source

Clone and build the Z88DK repository:

```bash
cd /path/to/tools
git clone --recursive https://github.com/z88dk/z88dk.git z88dk
cd z88dk

# Compile the z88dk toolchain (builds zcc, sccz80, z88dk-z80asm in bin/)
./build.sh
```

#### 3. Environment Configuration

Export `PATH` and `ZCCCFG` to activate Z88DK in your shell:

```bash
export PATH="/path/to/tools/z88dk/bin:$PATH"
export ZCCCFG="/path/to/tools/z88dk/lib/config"
```

Verify that the compiler and assembler operate correctly:

```bash
zcc --help
z88dk-z80asm -h
```

### Tools Directory Structure

The build system expects the tools to be arranged in a standard layout:

```text
<tools_directory>/
├── z88dk/
│   ├── bin/ (z88dk-z80asm, zcc, z88dk-sccz80)
│   └── lib/config/
├── romwbw_src/
│   ├── Binary/ (hd1k_combo.img, RC2014_std.rom)
│   └── Tools/
│       ├── Linux/ (cpmcp, cpmrm, uz80as)
│       └── cpmtools/diskdefs
└── rc2014_emu/
    └── rc2014 (hardware emulator for tests)
```

---

## Specifying the Tools Location (`TOOLS_DIR` / `TOOL_DIR`)

When cloning the repository outside the default workspace, specify the
location of your tools directory using `TOOLS_DIR` (or `TOOL_DIR`). Both
absolute and relative paths are fully supported.

### Option 1: Pass on the `make` Command Line (Recommended)

You can pass `TOOLS_DIR` directly on any make target:

```bash
# Build SE.COM and all plugins using an absolute path:
make TOOLS_DIR=/tools

# Build using a relative path:
make TOOLS_DIR=../../tools

# Either TOOLS_DIR or TOOL_DIR may be used:
make TOOL_DIR=/opt/retro_tools
```

### Option 2: Set in Environment

Export `TOOLS_DIR` in your terminal session to avoid specifying it on every
command:

```bash
export TOOLS_DIR=/tools

# Standard make targets now automatically use /tools:
make
make image
make check-plugins
```

### Option 3: Monorepo Workspace Default

If neither `TOOLS_DIR` nor `TOOL_DIR` is set, `make` defaults to:
`$(WORKSPACE_ROOT)/tools` (default: `../../tools`).

---

## Building `SE.COM` & Plugins

### Standard Make Targets

From the repository root:

```bash
# 1. Build SE.COM and all plugins (default target):
make
# or
make all

# 2. Build ZX Spectrum Next targets:
make se-next-cpm       # NextCPM 80-column binary (SE_NEXT.COM)
make se-next-native    # Native NextZXOS binaries (SE.NEX, .se)

# 3. Build native Linux targets:
make se-linux          # Linux native C profile
make se-cpp            # Linux native C++ profile (se-cpp)
make se-java           # Linux native Java profile (se-java)
make se-rs             # Linux native Rust profile
make se-pas            # Linux native Free Pascal binary (se-pas)
make se-ada            # Linux native Ada profile
make se-a68            # Linux native Algol-68 profile (se-a68)
make se-go             # Linux native Go profile (se-go)
make se-lisp           # Linux native Common Lisp profile (se-lisp)
make se-pl             # Linux native Perl profile (se-pl)
make se-for            # Linux native Fortran profile (se-for)

# 4. Build plugins only (ROT13, WORDCNT, BEAUTIFY, FATFS, etc.):
make plugins

# 5. Create CP/M disk image and inject SE.COM and plugins:
make image

# 6. Check binary footprints and ABI conformance:
make check-tpa
make check-plugins
make check-lines

# 7. Run test suites:
make test              # Fast sanity integration test
make test-conformity   # Full regression suite
make test-cpp          # Linux native C++ automated test suite
make test-java         # Linux native Java automated test suite
make test-pascal       # Linux Native Pascal automated test suite
make test-ada          # Linux native Ada test suite
make test-go           # Linux native Go test suite
make test-lisp         # Linux native Common Lisp test suite
make test-pl           # Linux native Perl automated test suite
make test-monkey       # Drunken monkey chaos / fuzz test suite
make view-monkey       # Launch visual HTML / TUI session player

# 8. Clean build artifacts:
make clean
```

### Running Python Build Scripts Standalone

When invoking Python build utilities directly outside of `make`, provide
`TOOLS_DIR` or `TOOL_DIR` via the environment:

```bash
TOOLS_DIR=/tools python3 plugins/build_plugins.py
```

### Native CP/M Build on SC131 / RC2014 (`SECZ80` & `GIT.COM`)

Both `SE.COM` (Z80 Assembly) and `SEC.COM` (ANSI C) can be built natively on
RomWBW CP/M hardware using the `SECZ80` toolchain (with automatic HBIOS Far-RAM
detection and `MD0:` RAM drive protection):

```text
J>GIT CLONE SE --SUBDIR src --MAX-KB 0 --FULL
Repo URL: <repository URL>
J>SEZAS -MMAP
J>SUBMIT BUILDSE     ; Builds SENEW.COM  (Z80 Assembly, bit-for-bit SE.COM)
J>SUBMIT BUILDSEC    ; Builds SECNEW.COM (ANSI C, bit-for-bit SEC_CZ80.COM)
J>SENEW              ; or J>SECNEW
```

To build any or all of the 22 official Z80 assembly `SE.COM` plugins natively
with `SEZAS.COM` + `SEZPRL.COM` (100% SHA-256 bit-for-bit parity with Linux
`make plugins`; `FATFS.PRL` remains host-built via `z88dk`):

```text
J>GIT CLONE SEPLG --SUBDIR plugins --MAX-KB 0 --FULL
Repo URL: <repository URL>
J>SUBMIT BLDPLG ROT13   ; Single plugin (e.g. ROT13, GIT, Z80DBG, ...)
J>SUBMIT BLDPLG1        ; Batch 1 of 2 (11 plugins)
J>SUBMIT BLDPLG2        ; Batch 2 of 2 (11 plugins)
```

- Omitting the URL on the command line prompts `Repo URL:` interactively so
  exact case is preserved (CP/M CCP uppercases CLI arguments; `-F <URLFILE>`
  or an inline URL is also supported).
- `src/BUILDSE.SUB` runs `SEZAS -B -MAUTO -O SENEW.COM SE.ASM`, emitting
  `SENEW.COM` bit-for-bit identical to Linux-built `SE.COM` without
  overwriting an installed `SE.COM`.
- `src/BUILDSEC.SUB` compiles all 17 C modules (`SEZCPP -> SEZP1 -> SEZCG ->
  SEZOPT -> SEZAS`) and links `SECNEW.COM` via
  `SEZLD -M -O SECNEW.COM @SECLNK.CFG` (using `CRT0.OBJ`, `SECTRM.OBJ`, and
  `LIBC.LIB`), achieving 100% SHA-256 bit-for-bit parity with Linux-built
  `SEC_CZ80.COM` without overwriting an installed `SEC.COM`.
- `plugins/BLDPLG.SUB` (`BLDPLG1.SUB` / `BLDPLG2.SUB`) assembles each plugin
  at `0100H` and `0200H` (`SEZAS -P -ORG 0200H`) and packages `.PRL`/`.OVL`
  via `SEZPRL -C PLGCFG.CFG` with auto-synthesized `PLGVER.CFG` stamps.
- Offline non-`GIT.COM` transfers (XMODEM / SD card) are supported for
  `BUILDSE.SUB` (`HAL_MEM.ASM`, `HAL_STOR.ASM`, `HAL_CON.ASM`, `SE_VER.INC`),
  `BUILDSEC.SUB` (`HAL_CON.C`, `HAL_KBD.C`, `HAL_MEM.C`, `HAL_STOR.C`,
  `SECLNK.CFG`, `SECTRM.OBJ`), and `BLDPLG*.SUB` (`PLGCFG.CFG`, `PLGDEF.CFG`,
  `PLGVER.INC`, `PLGVR.INC`, `PLGDAT.INC`, `CPNET_CR.INC`).
- Full instructions and Far-RAM options (`-MAUTO`, `-MFAR`, `-MTPA`,
  `-MBANKS N`, `-MMAP`) are documented in
  [docs/SECZ80_USER_GUIDE.md](docs/SECZ80_USER_GUIDE.md) (Sections 4.1.1,
  4.1.2 & 4.1.3) and [docs/GITGUIDE.TXT](docs/GITGUIDE.TXT) (Examples H, I &
  J).

### Standalone CP/M Text Search Utility (`GREP.COM`)

Build `GREP.COM` (`make grep-com`) for multi-backend text search on CP/M 2.2/3.0
and RomWBW SC131/RC2014 (`CCP` preserved, `+1,331 B` headroom below `0xD000`):

- **Interactive `grep>` REPL** (`GREP` or `GREP -I`): case-preserving BDOS 6
  line editor (arrows, Home/End, 16-entry Up/Down history, `!N`/`!!`), 22-line
  `--More--` pager, default `<filename>:<line>:` 24-column text alignment
  (`align on|off`, also available in batch CLI via `-T`), and `drives` / `fat` /
  `net` / `cd` / `unit` helpers.
- **Unified targets**: CP/M drives and user areas (`-d A,C`, `-u 0-15`,
  `C0-1:*.TXT`), RomWBW HBIOS FAT12/16/32 SD/CF units (`U2:/*.TXT`,
  `U4:/DOCS/*.MD` with `-r` recursion and LFN), and direct clean-room CP/NET
  1.2 (`NET:*.ASM`, `-r NET:/` via HBIOS Char Unit `1..7`).
- Full CLI and REPL reference: [docs/GREP.TXT](docs/GREP.TXT).

### Building Release Snapshots (`RELEASES/`)

To build all 19 core variants plus companion CP/M tools and populate a flat,
checksummed `RELEASES/` tree (`CPM-80/`, `SECZ80/`, `CPM-NEXT/`, `NEXT/`,
`Linux-<ARCH>/`, and `DOCS/CPMTXT/`):

```bash
python3 create_releases.py --build --clean --verify
```

- Snapshot existing build outputs without rebuilding:
  `python3 create_releases.py --verify`.
- Full options, layout details, multi-architecture accumulation, and in-place
  execution notes:
  [BUILD_SETUP.md](docs/BUILD_SETUP.md#64-building-release-snapshots-releases).

---

## Python Environment & Automated Tools

The test harness and hardware serial utilities use an isolated Python
virtual environment:

```bash
# Create and activate virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies (pyserial, xmodem)
pip install -r requirements.txt
```

---

## Drunken Monkey Chaos & Fuzz Testing

The repository includes an automated chaos and fuzz testing suite
(`tests/test_drunken_monkey.py`) and visual session viewer
(`tools/monkey_viewer.py`) designed to validate the stability, responsiveness,
and visual layout of `SE.COM` and `SEC.COM` under unpredictable, high-speed user
input.

### 1. Chaos Testing Model & Quality Criteria

The monkey test runner spins up the RC2014 RomWBW hardware emulator inside a
pseudo-terminal (`openpty`), boots CP/M, loads `SE.COM` (or `SEC.COM`), and
injects randomized character sequences (alphanumerics, cursor movements,
editing controls, and VT100 escape sequences) one byte at a time.

When modal input dialogs appear (e.g. File Open, Save, Goto Line, Search, or
Plugin Manager prompts), the harness intelligently provides valid parameters
(such as `TEST.TXT`, `SAMPLE.ASM`, or line numbers) to thoroughly exercise
disk I/O and plugin routines under chaotic conditions.

Throughout execution, an internal virtual VT100 terminal monitor continuously
audits terminal output against three strict quality criteria:
1. **No System Hangs**: A watchdog timer monitors emulator responsiveness to
   guarantee that no key sequence or disk operation hangs the editor.
2. **Behavioral Integrity**: Output streams are audited against crash
   signatures, unhandled CP/M BDOS errors, and corrupt terminal escapes.
3. **Crisp Screen Layout**: Screen geometry is strictly validated. The cursor
   must never exceed screen boundaries, the status bar must stay locked to Row
   24 (or Row 40 in 120x40 mode), modal dialog borders must remain intact, and
   hardware screen smearing is prevented.

### 2. Prerequisites & Setup

The test suite runs on Linux and requires Python 3.8+ (using standard library
modules `pty`, `select`, `json`, and `termios`).

1. **Activate Python Virtual Environment**:
   ```bash
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
2. **Initialize Disk Image & Build Editor**:
   ```bash
   # Build SE.COM and assemble the workspace disk image:
   make image
   ```

### 3. Running Chaos Tests

#### Using Make Targets

```bash
# Run default 50-step chaos test:
make test-monkey

# Run extended chaos test (e.g. 200 steps):
make test-monkey STEPS=200
```

#### Running Standalone (`test_drunken_monkey.py`)

The test script accepts several CLI arguments for deterministic testing:

```bash
# Run default 100-step test:
python3 tests/test_drunken_monkey.py --steps 100

# Deterministic reproducible run with a specific random seed:
python3 tests/test_drunken_monkey.py --steps 200 --seed 4242

# Record event trace to a specific session file:
python3 tests/test_drunken_monkey.py --steps 100 --record tests/my_run.json

# Replay an existing recorded session deterministically:
python3 tests/test_drunken_monkey.py --replay tests/my_run.json

# Test the SEC.COM (C port) binary instead of SE.COM:
python3 tests/test_drunken_monkey.py --sec --steps 100

# Test 120x40 extended terminal geometry:
python3 tests/test_drunken_monkey.py --mode 120x40 --steps 100

# Override editor configuration settings:
python3 tests/test_drunken_monkey.py --ram 512k --tab 4 --lines 32k

# Explicitly specify retro tools directory:
python3 tests/test_drunken_monkey.py --tools-dir /path/to/tools

# Or provide via environment variable:
TOOLS_DIR=/path/to/tools python3 tests/test_drunken_monkey.py
```

#### Command-Line Arguments Reference

| Option | Description |
|---|---|
| `--tools-dir <dir>` | Retro tools path (or `TOOLS_DIR` environment var). |
| `--steps <N>` | Number of random chaos actions to send (default: 100). |
| `--seed <N>` | Integer seed for deterministic, reproducible runs. |
| `--record <file>` | Path to save recorded session JSON. |
| `--replay <file>` | Path to recorded session JSON to replay step-by-step. |
| `--sec` | Test `SEC.COM` binary instead of `SE.COM`. |
| `--mode {80x24,120x40}` | Screen geometry mode (default: 80x24). |
| `--speed <float>` | Playback speed multiplier in replay mode (default: 1.0). |
| `--ram <mode>` | RAM mode in `SE.CFG` (`128k`, `512k`, `preserve`, etc.). |
| `--plugin <mode>` | Plugin manager mode (`autoload`, `disabled`, etc.). |
| `--no-plugin` | Disable plugin subsystem completely. |
| `--tab {4,8}` | Tab width setting in `SE.CFG`. |
| `--lines {16k,32k}` | Maximum document line ceiling. |
| `--show-grabs` / `--no-grabs` | Toggle periodic live screen dumps. |
| `--grab-interval <N>` | Steps between live screen dumps (default: 10). |
| `--keep-disk` | Preserve ephemeral virtual disk image after testing. |
| `--view [file]` | Launch visual HTML player for a recorded session. |

### 4. Visual Session Inspection & Playback

Every test run can record an event session trace (JSON) containing exact timing,
keystrokes, terminal escape sequences, and screen buffer snapshots.

#### Interactive HTML Session Player

Generate and open a visual HTML playback interface in your web browser:

```bash
# View sample session via make:
make view-monkey

# View a recorded session directly:
python3 tools/monkey_viewer.py tests/monkey_session.json

# Generate HTML viewer without opening a browser window:
python3 tools/monkey_viewer.py tests/monkey_session.json --no-browse

# Serve viewer over local network / Wi-Fi for mobile inspection:
python3 tools/monkey_viewer.py tests/monkey_session.json --serve 8000
```

The generated HTML player is saved to `docs/monkey_viewer.html` and offers:
* Step-by-step forward and reverse frame stepping.
* Real-time animation playback with variable speed controls.
* CRT scanline and green/amber phosphor visual filters.
* Live inspection of raw ANSI streams and active cursor coordinates.

#### Terminal TUI & Non-Interactive Dumps

To inspect sessions directly inside the console without a browser:

```bash
# Interactive curses-style TUI playback in the terminal:
python3 tools/monkey_viewer.py tests/monkey_session.json --cli

# Non-interactive dump of a specific step:
python3 tools/monkey_viewer.py tests/monkey_session.json --step 42

# Dump all recorded frames sequentially:
python3 tools/monkey_viewer.py tests/monkey_session.json --all
```

---

## Automated Screen Tour & Cross-Profile Regression Testing

The test suite provides an automated, deterministic screen tour and visual
regression testing engine (`tests/test_screen_tour.py`). It exercises all
primary workspaces (Tier 1) and modal dialogs / popups (Tier 2) specified in
[`docs/UI_UX_DESIGN.md`](docs/UI_UX_DESIGN.md).

The harness captures real-time terminal output through an internal ANSI/VT100
virtual terminal emulator, generates formatted 80x24 bounded ASCII snapshots,
and supports cross-profile visual regression comparisons against a golden
reference artifact (`tests/golden_screen_tour.txt`).

### 1. The 17-Step Tour Coverage

The tour deterministically navigates 17 distinct visual surfaces:

1. **Splash Screen**: Main launcher menu with version, geometry, and drives.
2. **About Screen (`A`)**: Modal containing author and build metadata.
3. **Configure Settings (`C`)**: Editor settings (tabs, screen geometry, etc.).
4. **Memory Information (`M`)**: RomWBW CP/M bank tables or Linux buffers.
5. **Plugin Manager (`P`)**: Operational plugin registry table.
6. **Empty Document Buffer (`E`)**: Clean editor workspace with status bar.
7. **Document Editing**: Inserted sample text and cursor positioning.
8. **Open File Dialog (`^O`)**: Interactive file selection modal.
9. **Save File Dialog (`^S`)**: File save destination modal.
10. **Find / Search Dialog (`^F`)**: String query entry modal.
11. **Goto Line Dialog (`^L`)**: Line number navigation modal.
12. **Context Plugin Menu (`^P`)**: In-editor popup plugin actions.
13. **Close / Discard Dialog (`^W`)**: Dirty buffer confirmation prompt.
14. **Re-enter Editor (`E`)**: Restored document buffer.
15. **Clean Exit to Splash (`^Q`)**: Transition back to root splash menu.
16. **Exit Confirmation Modal (`Q`)**: Confirmation prompt before exiting.
17. **CP/M Console / Shell Exit (`y`)**: Clean shutdown to system prompt.

### 2. Using Make Targets

```bash
# Run cross-profile visual regression test (se-linux vs golden reference):
make test-tour

# Tour SE.COM in the RomWBW CP/M emulator and record fresh golden baseline:
make record-tour
```

### 3. Running Standalone (`test_screen_tour.py`)

The standalone test harness supports three operating modes across all SE
target profiles.

#### Passive Tour & Snapshot Export (`--output`)

To take a tour and append all 17 bounded ASCII screen snapshots to a file
without running regression comparisons:

```bash
# Tour CP/M-80 SE.COM in emulator and dump screens:
python3 tests/test_screen_tour.py --cpm --output tour_cpm.txt

# Tour native Linux C editor:
python3 tests/test_screen_tour.py --linux --output tour_linux.txt

# Tour native Linux Python editor:
python3 tests/test_screen_tour.py --python --output tour_py.txt
```

#### Golden Reference Recording (`--record`)

To record a canonical reference artifact for regression testing:

```bash
# Record RomWBW RC2014 CP/M golden baseline:
python3 tests/test_screen_tour.py --cpm --record tests/golden_screen_tour.txt
```

#### Cross-Profile Regression Validation (`--compare`)

To validate any profile against the golden reference file step-by-step:

```bash
# Define reference baseline path:
GOLDEN=tests/golden_screen_tour.txt

# Validate Linux C profile against golden reference:
python3 tests/test_screen_tour.py --linux --compare $GOLDEN

# Validate Python profile:
python3 tests/test_screen_tour.py --python --compare $GOLDEN

# Validate SEC.COM (CP/M C port):
python3 tests/test_screen_tour.py --sec --compare $GOLDEN

# Validate Rust, Pascal, Ada, or Algol-68 profiles:
python3 tests/test_screen_tour.py --rust --compare $GOLDEN
python3 tests/test_screen_tour.py --pascal --compare $GOLDEN
python3 tests/test_screen_tour.py --ada --compare $GOLDEN
python3 tests/test_screen_tour.py --a68 --compare $GOLDEN
```

If any unexpected visual regression occurs, the test halts immediately and
reports the step number, description, and an exact coordinate diff showing
the expected golden row versus the actual candidate row.

### 4. Command-Line Arguments Reference

| Option | Description |
|---|---|
| `--cpm` | Target CP/M-80 Z80 `SE.COM` in RC2014 RomWBW emulator (default). |
| `--sec` | Target CP/M-80 C `SEC.COM` in RC2014 RomWBW emulator. |
| `--linux` | Target native Linux C profile (`se-linux`). |
| `--python` | Target native Linux Python 3 profile (`src/se-py/se.py`). |
| `--rust` | Target native Linux Rust profile (`se-rs`). |
| `--pascal` | Target native Linux Free Pascal profile (`se-pas`). |
| `--ada` | Target native Linux GNAT Ada profile (`se-ada`). |
| `--a68` | Target native Linux Algol 68 profile (`se-a68`). |
| `--fortran` | Target native Linux Fortran profile (`se-for`). |
| `--output <file>` | Append all 17 formatted ASCII screen captures to file. |
| `--record <file>` | Record a new golden reference baseline file. |
| `--compare <file>` | Compare tour steps against golden reference file. |

### 5. Rule-Based Divergence Accommodation

Because different host platforms have inherent environmental variations, the
regression comparison engine applies rule-based normalizations to accommodate
expected cross-profile divergencies while strictly enforcing spatial framing,
prompts, borders, and UI/UX invariants:

* **Status Bar Platform Tags**: The normalizer tolerates platform tags (`CP/M`,
  `Linux`, `Python`, `FreePascal`, `Ada`, `Algol68`, `Fortran`) and dynamic
  free memory readouts on Row 24 while strictly validating status bar
  geometry, line/col counters, and active filename indicators.
* **About Screen Metadata**: Permitted variations in platform architecture
  strings, compiler IDs, and release dates are accommodated while validating
  modal borders, key action legends, and banner placement.
* **Memory Map Architecture**: CP/M profiles display a 16-bank RomWBW RAM
  layout; native Linux profiles display virtual memory and page slots.
  Internal table content is normalized while preserving table outer borders.
* **Directory Listings**: File sizes, dates, and host filesystem paths in the
  File Open modal are masked to prevent false positives from local directory
  contents.
* **Splash Screen Options**: Splash menu geometry accommodates native profile
  options (e.g. Option `[3] set native` on Linux terminals) by aligning
  banners to canonical coordinates.
* **Plugin Registry Counts**: Context and manager plugin menus accommodate
  platform-specific registered plugin counts while verifying dialog frames.

---

## Using `SE.COM` (Screen Editor)

### 1. Command-Line Launch & Goto Line

`SE.COM` can be launched directly from the CP/M command line with an optional
target filename and line number:
```text
C>SE <filename>[:<line>]
```
Examples:
* `C>SE 30.TXT` — Opens `30.TXT` directly in the editor at Line 1.
* `C>SE 30.TXT:15` — Opens `30.TXT` with viewport centered on Line 15.
* `C>SE B:MYFILE.ASM:42` — Opens file on Drive B: centered on Line 42
  (matching compiler error output).
* `C>SE 1C:SOURCE.C` — Opens `SOURCE.C` on Drive C: in User Area 1.
* `C>SE C1:SOURCE.C:42` — Opens `SOURCE.C` in User Area 1 on Line 42.

### 2. UI/UX Design, Workspaces, Modals & Keybindings

All interactive user interface surfaces, screen geometries (`80x24` baseline
default, `120x40` extended console, and `NATIVE` host mode), Tier 1 full-screen
workspaces (Splash, Help, Configuration Manager, Directory Browser, About,
Memory Info, Plugin Manager), Tier 2 modal dialogs, status bar layout, block
manipulation, and keybindings across all SE variants are governed by a single
authoritative specification:

* **[`docs/UI_UX_DESIGN.md`](docs/UI_UX_DESIGN.md)** — Canonical Look and Feel,
  functional behavior, keybinding matrix, and configuration specification.


---

## Deploying & Running on RC2014

### 1. In the Local RC2014 Hardware Emulator

From the project workspace root:
```bash
# Build SE.COM, inject into modern hd1k image, and launch emulator
make run
```

### 2. On Real Hardware (RC2014 via Minicom & XM.COM)

#### Option A: Direct Minicom XMODEM Transfer

1. Connect to your RC2014 serial port at `115200 bps 8N1` with full-duplex
   RTR/CTS hardware flow control (via RTS/CTS pins):
   ```bash
   minicom -b 115200 -D /dev/ttyUSB0
   ```
2. Set Minicom terminal emulation:
   * Terminal type: `VT102` or `ANSI`
   * Backspace key: `BS` (0x08) or `DEL` (0x7F)
3. On the CP/M SBC, switch to your target drive (e.g. `J:`) and start receiver:
   ```text
   A>J:
   J>A:XM R SE.COM
   ```
4. In Minicom, press `Ctrl+A` then `S`, choose `xmodem`, and select `SE.COM`.
5. Launch on the SBC:
   ```text
   J>SE
   ```

#### Option B: Automated Python Script Transfer
1. On your CP/M SBC, start the receiver:
   ```text
   J>A:XM R SE.COM
   ```
2. From the host terminal (ensure Minicom is closed so port is free):
   ```bash
   .venv/bin/python tests/send_xmodem.py SE.COM /dev/ttyUSB0
   ```
3. Re-open Minicom and run `J>SE`.

### 3. Virtual Disk Drive via Serial B (RC2014 / SC131 CP/NET 1.2 & `CPNET.PRL`)

A zero-dependency Python CP/NET 1.2 server in this repository
(`tests/hil/cpnet_server.py`) exposes any Linux host directory over the 2nd
UART (HBIOS Char Unit 1: `ASCI1:` on SC131, `SIO1:` on RC2014). Two client
modes are supported on Serial B — **use one at a time** (do not load both
simultaneously):

| Mode | Client | TPA Impact | Use Case |
| :--- | :--- | :--- | :--- |
| **Mode A** | `CPN12SER.LBR` | `0xC900` (reboot for SE) | Shell `PIP` / `K:` |
| **Mode B** | `CPNET.PRL` | **0 B** (`8 KB` Far RAM) | In-editor Open/Save |

#### Hardware & Port Wiring (SC131 & RC2014)
* **Serial A (Console, HBIOS Char 0 — `ASCI0:` / `SIO0:`)**:
  `/dev/ttyUSB0` on SC131 (or `/dev/ttyACM0`, `tcp://<host>:7001` / `7003`),
  `115200 8N1`, **RTS/CTS hardware flow control enabled**.
  ```bash
  minicom -b 115200 -D /dev/ttyUSB0
  ```
* **Serial B (CP/NET Link, HBIOS Char 1 — `ASCI1:` / `SIO1:`)**:
  * **RC2014 (`SIO1:`)**: `/dev/ttyACM1` (`tcp://<host>:7002`), `115200 8N1`,
    RTS/CTS enabled.
  * **SC131 (`ASCI1:`)**: `/dev/ttyUSB1` (`tcp://<host>:7004`), `115200 8N1`,
    **RTS/CTS disabled (`--no-rtscts` / `--no-rtscts-b`)** — Z180 `ASCI1`
    silicon has no `/RTS1` output pin, so enabling RTS/CTS on `/dev/ttyUSB1`
    stalls Linux→SC131 TX.
* Verify RomWBW detects both ports (`ASCI0:`/`ASCI1:` on SC131;
  `SIO0:`/`SIO1:` on RC2014) and ensure CP/M 2.2 `Ctrl+P` printer echo is
  **OFF** at the shell prompt (otherwise CP/M mirrors shell output to `ASCI1`).
* **Dual-Mode Host TCP Bridge (Human + HIL Coexistence)**:
  Run one bridge per board on separate TCP port pairs so RC2014 and SC131
  can run side-by-side and switch seamlessly between human and HIL use:
  ```bash
  # RC2014 bridge (Port A=7001, Port B=7002, RTS/CTS on both):
  python3 tools/hil_serial_bridge.py \
      --port-a /dev/ttyACM0 --tcp-a 7001 \
      --port-b /dev/ttyACM1 --tcp-b 7002

  # SC131 bridge (Port A=7003 RTS/CTS, Port B=7004 --no-rtscts-b):
  python3 tools/hil_serial_bridge.py \
      --port-a /dev/ttyUSB0 --tcp-a 7003 \
      --port-b /dev/ttyUSB1 --tcp-b 7004 --no-rtscts-b
  ```
  For interactive human console access over the SC131 bridge (press `Ctrl+]`
  to detach cleanly before running HIL):
  ```bash
  socat -,raw,echo=0,escape=0x1d tcp:127.0.0.1:7003
  ```

#### Step 1: Start the Host CP/NET Virtual Disk Server (Linux, Serial B)
Both **Mode A** (`CPN12SER.LBR`) and **Mode B** (`CPNET.PRL`) talk to the same
Python CP/NET 1.2 server on Serial B. Create a writable host directory and
serve it:
```bash
mkdir -p ~/sc131_share

# SC131 via hil_serial_bridge.py TCP Port B (recommended for Human + HIL):
python3 -m tests.hil.cpnet_server \
    --root ~/sc131_share --endpoint tcp://127.0.0.1:7004 --baud 115200

# SC131 direct USB-UART (when bridge is stopped; --no-rtscts required):
python3 -m tests.hil.cpnet_server \
    --root ~/sc131_share --endpoint /dev/ttyUSB1 --baud 115200 --no-rtscts

# RC2014 via hil_serial_bridge.py TCP Port B:
python3 -m tests.hil.cpnet_server \
    --root ~/rc2014_share --endpoint tcp://127.0.0.1:7002 --baud 115200
```
(Substitute `.venv/bin/python` if using a virtualenv; ensure no other client
holds the serial device or TCP port.) Press `Ctrl+C` to stop cleanly.

#### Mode A: Original RomWBW CP/NET 1.2 Driver (`CPN12SER.LBR`)
1. **One-Time Client Extraction (SC131 / RC2014 Console on Serial A)**:
   Extract `CPN12SER.LBR` from RomWBW User Area 4 onto `A0:` using `NULU`:
   ```text
   A>NULU 4:CPN12SER
   -READY A0:>-E *.*
   -Extract members A0:>-X
   A>DIR CPNET*.*
   ```
   This installs `CPNETLDR.COM`, `NDOS.SPR`, `SNIOS.SPR`, `LOGIN.COM`,
   `NETWORK.COM`, `LOCAL.COM`, `LOGOFF.COM`, and `CPNETSTS.COM` on `A0:`.
2. **Mount Drive `K:` and Copy Files**:
   With `cpnet_server` running on `/dev/ttyUSB1`:
   ```text
   A>CPNETLDR
   A>LOGIN
   A>NETWORK K:=A:
   A>DIR K:
   A>J:
   J>A:PIP J:SE.COM=K:SE.COM[V]
   J>A:PIP J:PLUGIN.PRL=K:PLUGIN.PRL[V]
   J>A:PIP J:CPNET.PRL=K:CPNET.PRL[V]
   ```
   To copy files back from local storage (`J:`) to the Linux host (`K:`):
   ```text
   J>A:PIP K:OUT.TXT=J:OUT.TXT
   ```
3. **Detach & Reboot Before Running `SE.COM` / `SEC.COM`**:
   `CPNETLDR` loads `NDOS.SPR` + `SNIOS.SPR` resident below BDOS, lowering
   CP/M 2.2 TPA from `0xD800` to `0xC900`. Because `SE.COM` (`0xCB00`) and
   `SEC.COM` (`0xCF7E`) require full `0xD800` TPA, detach and reset CP/M 2.2
   before launching the editor:
   ```text
   J>A:LOCAL K:
   J>A:LOGOFF
   ```
   Then reset the board into clean CP/M 2.2 before running `SE` or `SEC`.
   (Avoid `A:NETDOWN` unless powering off; RomWBW `NETDOWN` halts waiting for
   a hardware reset.)

#### Mode B: `CPNET.PRL` In-Editor Virtual Disk Plugin (Zero TPA Overhead)
`CPNET.PRL` is a clean-room `8 KB` Far RAM CP/NET 1.2 client that talks
directly to HBIOS Char Unit 1 (`ASCI1:` / `SIO1:`) via Host API `+116`
(`TRAMP_HBIOS`). It requires **no `CPNETLDR`**, **no `NDOS.SPR`/`SNIOS.SPR`**,
and **no reboot**.

1. **Stage Plugin & Configure `PLUGIN.CFG`**:
   Copy `SE.COM`, `PLUGIN.PRL`, and `CPNET.PRL` onto the working drive (e.g.,
   via Mode A `PIP` or XMODEM). Add `CPNET.PRL` to `PLUGIN.CFG` as `DYNAMIC`
   (or load it on demand from the `Ctrl+P` Plugin Manager):
   ```text
   SLOT0=CPNET.PRL,DYNAMIC
   ```
2. **Start `cpnet_server` on Serial B (`/dev/ttyUSB1`)** (see Step 1 above).
3. **Launch `SE.COM` (or `SEC.COM`) on Serial A (`/dev/ttyUSB0`)**:
   Ensure `CPNETLDR` is **not** loaded (if resident CP/NET is detected via
   `BDOS FNC 12`, `CPNET.PRL` aborts safely with a modal notice to prevent
   UART 1 contention).
   ```text
   J>SE
   ```
4. **Open the `CPNET:` Browser**:
   Press `Ctrl+P` and select `CPNET`. The plugin drains stale RX bytes,
   performs CP/NET `LOGIN` (`FNC 64`), probes optional subdirectory support
   (`FNC 0x80`), and lists the host directory under `CPNET:/`:
   * `Up`/`Down`/`j`/`k`: Select file or `<DIR>` subdirectory.
   * `Enter`: Open selected file into `SE.COM`/`SEC.COM` (status bar shows
     `CPNET:<FILENAME>`), or enter selected `<DIR>` subdirectory.
   * `Backspace` / `..`: Ascend to parent Linux directory (sandboxed to root).
   * `Ctrl+S` (in editor) / `Ctrl+Q` → `Y`: Save active `CPNET:` document
     directly back to the Linux host via `CPNET.PRL` Action 3 (`+9`).
   * `S` (in browser): Save active document under a new 8.3 filename.
   * `D`: Delete the selected host file (with confirmation prompt).
   * `R`: Rename the selected host file.
   * `L`: Refresh the host directory listing.
   * `ESC`: Send `LOGOFF` (`FNC 65`), unload Far RAM (`DYNAMIC`), and return.
5. **Optional Config (`[C]` in `Ctrl+P` Plugin Manager)**:
   Defaults to HBIOS Char Unit `1` (`ASCI1:` / `SIO1:`), Server ID `00h`,
   Client ID `FFh`, and `2s` handshake timeout (with non-blocking `[ESC]`
   abort). Unit `0` (active console) is automatically blocked to prevent
   binary frames on Serial A.
6. **Architecture & Protocol Reference**:
   See [plugins/CPNET_PLUGIN_SPEC.md](plugins/CPNET_PLUGIN_SPEC.md) for the
   complete wire protocol, safety interlocks, and verification details.

#### Automated HIL Runners with `--transport cpnet`
HIL test runners support `--transport cpnet` (in addition to XMODEM),
automatically staging binaries over Port B `K:`, restoring full `0xD800` TPA
via PDU reboot, and pulling outputs back for SHA-256 verification:
```bash
# Dedicated CP/NET deploy + 46 KB SHA-256 pull + SE.COM launch smoke test:
python3 tests/hil/test_cpnet_deploy_smoke.py

# Core CPNET.PRL browse / open / save verification on SE.COM:
python3 tests/hil/test_cpnet_plugin_hil.py

# 24 KB multi-extent (Extent 0 -> 1) Open/Edit/Save + SHA-256 on SE.COM:
python3 tests/hil/test_cpnet_large_file_hil.py

# Boundary sizes, Rename/Delete, DYNAMIC RAM, timeout recovery & SEC.COM:
python3 tests/hil/test_cpnet_full_verification_hil.py

# Direct Ctrl+S and Ctrl+Q->Y save-back via CPNET: on SE.COM:
python3 tests/hil/test_cpnet_direct_save_hil.py

# Linux host subdirectory traversal (FNC 0x80..0x83) + nested Ctrl+S:
python3 tests/hil/test_cpnet_subdir_hil.py

# Headless fault-injection & safety-interlock suite (no hardware required):
python3 tests/test_cpnet_fault_injection.py

# Any Tier 3/4/5/7/8 HIL runner via CP/NET virtual disk:
python3 tests/hil/test_tier3_smoke.py --transport cpnet
python3 tests/hil/test_tier4_storage.py --transport cpnet
python3 tests/hil/test_tier5_plugins.py --transport cpnet
python3 tests/hil/test_tier7_plugin_lifecycle.py --transport cpnet
python3 tests/hil/test_tier8_plugins_deep.py --transport cpnet

# Offline loopback protocol unit tests (no hardware required):
python3 tests/test_hil_cpnet_protocol.py
```

---

## Deploying & Running on ZX Spectrum Next

The editor supports two operating environments on the ZX Spectrum Next:
1. **NextCPM**: Full CP/M 2.2 with 80-column ANSI console (`SE_NEXT.COM`).
2. **Native NextZXOS**: Standalone executable (`SE.NEX`) and dot command
   (`.se` / `SE`).

### 1. Host Emulator Dependencies (ZEsarUX)

The bundled ZEsarUX emulator (`$TOOLS_DIR/zesarux/zesarux`) requires the
SDL 1.2 compatibility runtime and audio libraries on the host Linux system.

Install the prerequisites on your host distribution:

* **Ubuntu / Debian / Linux Mint**:
  ```bash
  sudo apt update
  sudo apt install -y libsdl1.2debian libsndfile1 libpulse0
  ```

* **Fedora / RHEL**:
  ```bash
  sudo dnf install -y sdl12-compat libsndfile pulseaudio-libs
  ```

* **Arch Linux / Manjaro**:
  ```bash
  sudo pacman -S --needed sdl12-compat libsndfile libpulse
  ```

### 2. Running Next CP/M in ZEsarUX (Interactive Emulation)

Reaching the CP/M `A>` prompt needs a one-time image preparation and a
launcher that hard-resets the emulated Next after the card is attached.
Both are automated by `tools/next_cpm_setup.py`.

**Step 1 - download the CP/M 3 system files (once).** The files are
licensed for distribution by *The Unofficial CP/M Web Site* and cannot be
bundled with this repository:

```bash
curl -fLo cpm3bin_unix.zip http://www.cpm.z80.de/download/cpm3bin_unix.zip
```

*(Note the file name ends in `unix`, not `uniz`.)*

**Step 2 - prepare the MMC image.** This creates `disks/tbblue.mmc` from
the bundled template if missing, then sets a valid video timing in
`config.ini`, installs the CP/M files into `C:/NEXTZXOS/CPM`, and writes
a one-line `autoexec.bas` (`.cpm`) that boots straight into CP/M:

```bash
python3 tools/next_cpm_setup.py prepare --zip cpm3bin_unix.zip
```

Use `--autoexec keep` to leave the stock NextZXOS welcome and menu in
place (select **More... > CP/M** from the menu instead). Requires
`mtools` (`mcopy`, `mdir`).

**Step 3 - launch the emulator:**

```bash
python3 tools/next_cpm_setup.py run
```

The first CP/M start sets up drive `A:` and imports the system files
(`27 file(s) imported`, takes a minute or two). When
`Press SPACE to exit to NextZXOS` appears, press <kbd>Space</kbd>, then
close the emulator and run Step 3 again. Every later start goes
straight to the `A>` prompt.

To verify the `A>` prompt without a display (headless), capture the
console as text; the screenshot is decoded locally with the ZX ROM font:

```bash
python3 tools/next_cpm_setup.py run --headless --seconds 60 \
    --screen /tmp/next.bmp
```

Why these steps are needed:
* The stock image has `timing=8` in `/machines/next/config.ini`, which
  leaves the firmware waiting forever on a monitor test card.
* Without the CP/M files, CP/M only prints download instructions and
  has no `A:` drive. `A:` is the image `C:/NEXTZXOS/CPM-A.P3D`.
* The emulated CPU executes empty memory unless it is hard reset after
  the MMC is attached; the `run` command does this over ZRCP.

*(Manual launch: `zesarux --machine TBBlue --enable-mmc --enable-divmmc
--mmc-file disks/tbblue.mmc`, then hard reset from the emulator menu.
Append `--vo curses` for a text terminal window.)*

Once the `A>` prompt is shown:
1. Launch the editor. `SE_NEXT.COM` sits on the FAT root of the card,
   which CP/M cannot read directly. Copy it into `A:` once with
   `IMPORT <nextzxos-file> <cpm-drive>`, then run it (tested; CP/M
   accepts lowercase commands too):
   ```text
   A>IMPORT C:/SE_NEXT.COM A:
   A>SE_NEXT
   ```
   To stage the file and drive this headlessly:
   ```bash
   python3 tools/next_cpm_setup.py prepare --zip cpm3bin_unix.zip \
       --add-file SE_NEXT.COM
   python3 tools/next_cpm_setup.py run --headless --seconds 60 \
       --type "IMPORT C:/SE_NEXT.COM A:" --type-wait 12 \
       --type "SE_NEXT" --type-wait 15 --screen /tmp/next.bmp
   ```
   The editor splash screen is drawn with VT52/VT100 attributes (the
   status bar is highlighted). The text OCR cannot decode the splash
   art, so inspect `/tmp/next.bmp` directly.
2. Use the splash screen and editor controls as specified in
   [docs/UI_UX_DESIGN.md](docs/UI_UX_DESIGN.md).

### 3. Automated Demo Harness

To run automated headless verification and demos via ZEsarUX:

```bash
# Demo NextCPM variant:
PATH="../../tools/zesarux:$PATH" python3 tools/demo_next.py --target cpm

# Demo all Next variants (SE.NEX, .se, and SE_NEXT.COM):
PATH="../../tools/zesarux:$PATH" python3 tools/demo_next.py --target all
```

### 4. Running on Real ZX Spectrum Next Hardware

1. Copy `SE_NEXT.COM` (optionally renamed to `SE.COM`) to your SD card.
2. Boot your ZX Spectrum Next into NextZXOS.
3. Run `.cpm` to start NextCPM.
4. Execute `SE_NEXT` at the `A>` prompt.

---

## Linux Native Free Pascal Profile (`se-pas`)

The repository includes a native Linux port of SE written in Free Pascal
(`ports/pascal/src/`), providing a high-performance native terminal binary
(`se-pas`) that runs directly on Linux without emulators while conforming
100% to the canonical look and feel specified in
[`docs/UI_UX_DESIGN.md`](docs/UI_UX_DESIGN.md).

### 1. Toolchain Installation

The Pascal profile requires the Free Pascal Compiler (`fpc`), version 3.2.0
or later (version 3.2.2 recommended).

#### Option A: Host Package Manager

Install the Free Pascal compiler using your Linux distribution package
manager:

* **Ubuntu / Debian / Linux Mint**:
  ```bash
  sudo apt-get update
  sudo apt-get install -y fpc
  ```

* **Fedora / RHEL**:
  ```bash
  sudo dnf install -y fpc
  ```

* **Arch Linux / Manjaro**:
  ```bash
  sudo pacman -S --needed fpc
  ```

#### Option B: Standalone / Workspace Pre-bundled Toolchain

If operating within an isolated development environment where `sudo` is
unavailable, Free Pascal can be unpacked into the project retro tools
directory at `<tools_directory>/fpc` (e.g. `../../tools/fpc` or `tools/fpc`).

The build system (`Makefile`) automatically detects and uses the compiler at
`$(TOOLS_DIR)/fpc/bin/fpc` if present, falling back to system `fpc` in `PATH`.

#### Verify Installation

Confirm that the Free Pascal compiler is operational:

```bash
fpc -iV
```

### 2. Building the Pascal SE Editor (`se-pas`)

From the repository root:

```bash
# Compile se-pas using the detected or system Free Pascal compiler:
make se-pas

# Or explicitly pass the path to the FPC compiler binary:
make se-pas FPC=/path/to/fpc

# Or pass a custom TOOLS_DIR:
make se-pas TOOLS_DIR=../../tools
```

The resulting executable is generated as `./se-pas` in the workspace root.
Compiled units (`*.ppu`) and object files (`*.o`) are placed in
`ports/pascal/build/`.

To clean Pascal build artifacts:

```bash
make clean
```

### 3. Running `se-pas`

Launch the native editor directly from your terminal:

```bash
# Open editor with an empty scratchpad:
./se-pas

# Open a specific file at Line 1:
./se-pas document.txt

# Open a file and jump directly to Line 42:
./se-pas document.txt:42

# Specify a custom configuration file:
./se-pas --config my_custom.cfg document.txt

# Display CLI help:
./se-pas --help
```

#### Key Capabilities & Design Conformance

* **Geometry Modes**: Supports `80x24` baseline, `120x40` extended console, and
  `NATIVE` terminal modes with dynamic `SIGWINCH` resize handling.
* **Full VT100 / ANSI Engine**: Complete keyboard escape burst parser, raw
  termios console lifecycle, and non-blocking input handling.
* **Canonical UI Workspaces**: Splash screen, 22-line Help screen, 9-line About
  box, Extended Memory Map, Configuration Manager, and Directory Browser.
* **Editing & Block Operations**: In-place block marking (`Ctrl+K`), copy, move,
  delete, search & replace (`Ctrl+F`, `Ctrl+N`, `Ctrl+R`), and auto-indent.
* **Loadable Plugins**: Loadable ROT13, Word Count, and Code Beautifier shared
  libraries (`.so`) executable via Plugin Palette dialog (`Ctrl+P`).
  Built-in plugins are avoided in preference to loadable `.so` plugins.

### 4. Running Pascal SE Test Cases

The Pascal profile is validated using the standardized Linux native automated
test harness (`tests/test_linux_native.py`), which executes 42 rigorous tests
verifying terminal lifecycles, viewport alignment, horizontal panning quanta,
status bar invariance, modal dialog geometry, file I/O, search & replace, and
block operations.

#### Running Tests via Make

```bash
# Build se-pas and execute the automated Pascal test suite:
make test-pascal
```

#### Running Tests via Python Harness Directly

```bash
# Run the automated test suite targeting the Pascal profile:
python3 tests/test_linux_native.py --pascal

# Test a specific custom binary path:
python3 tests/test_linux_native.py --pascal --bin ./se-pas
```

---

## Native Linux Ada Profile (`se-ada`)

`se-ada` is the native Linux port of SE (Screen Editor) implemented in standard
Ada 2012, strictly conforming to the canonical user experience and visual design
specified in [`docs/UI_UX_DESIGN.md`](docs/UI_UX_DESIGN.md).

It provides high reliability through Ada's strong typing, modular packages,
dynamic line buffering, Tier 1/2 UI state machines, termios raw terminal I/O,
and loadable `.so` plugins (ROT13, Word Count, and Beautifier).

### 1. Ada Toolchain Installation

Building `se-ada` requires a GNAT Ada compiler supporting the Ada 2012 standard
(GNAT 10 or later, such as GNAT 12 or 13).

#### Package Manager Installation

Install the GNAT compiler on your host Linux distribution:

* **Ubuntu / Debian / Linux Mint**:
  ```bash
  sudo apt update
  sudo apt install -y gnat
  ```

* **Fedora / RHEL**:
  ```bash
  sudo dnf install -y gcc-gnat
  ```

* **Arch Linux / Manjaro**:
  ```bash
  sudo pacman -S --needed gcc-ada
  ```

#### Workspace Toolchain

If a local or user-space GNAT toolchain is installed in `tools/gnat/bin/` (e.g.
`tools/gnat/bin/gnatmake`), the build system will automatically detect and use
it. A custom path can also be provided explicitly via the `GNATMAKE` variable:
```bash
make se-ada GNATMAKE=/path/to/gnatmake
```

### 2. Building `se-ada`

To compile the Ada native binary from the repository root:

```bash
# Build se-ada with default or detected gnatmake:
make se-ada

# Build se-ada using a specific gnatmake binary in PATH:
make se-ada GNATMAKE=gnatmake

# Clean compiler build artifacts (removes se-ada and ports/ada/build/):
make clean
```

The resulting executable `se-ada` is placed in the project root directory.

### 3. Running `se-ada`

`se-ada` can be launched directly from the Linux terminal:

```bash
# Launch interactive editor with splash screen landing:
./se-ada

# Open an existing document:
./se-ada document.txt

# Open an existing document centered at a specific line number:
./se-ada document.txt:42

# Open in line numbers display mode:
./se-ada -l document.txt

# Load an alternative configuration file:
./se-ada --config custom.cfg document.txt

# Display command-line usage and options:
./se-ada --help
```

Within the editor:
* Press `e` at the splash screen to open an empty workspace.
* Press `Ctrl+K` for the Block Operations menu.
* Press `Ctrl+P` for the Archetype D Plugin Palette dialog.
* Press `Ctrl+Z` to access the Plugin Manager.
* Press `Ctrl+O` to open the file browser.
* Press `Ctrl+S` to save.
* Press `Ctrl+Q` to exit back to the Linux shell.

### 4. Running Testcases

Automated validation for `se-ada` is integrated into the native Linux test
harness (`tests/test_linux_native.py`), validating 53 behavioral test phases
including PTY lifecycle, status bar invariants, dialogs, dynamic blocks,
horizontal panning, and plugins:

```bash
# Run the Ada automated test suite via make:
make test-ada

# Run the test suite standalone via Python:
python3 tests/test_linux_native.py --ada

# Run the complete project regression suite including Ada:
make test-full
```

---

## Native Linux Algol-68 Profile (`se-a68`)

`se-a68` is the native Linux port of SE (Screen Editor) implemented in
standard Algol 68 (Revised Report) using Algol 68 Genie (`a68g`), strictly
conforming to the canonical user experience and visual design specified in
[`docs/UI_UX_DESIGN.md`](docs/UI_UX_DESIGN.md).

### 1. Algol-68 Toolchain Installation

Building and running `se-a68` requires Algol 68 Genie (`a68g`), version 3.x
or later.

#### Package Manager Installation

Install Algol 68 Genie on host Linux distributions:

* **Ubuntu / Debian / Linux Mint**:
  ```bash
  sudo apt update
  sudo apt install -y algol68g
  ```

* **Fedora / RHEL**:
  ```bash
  sudo dnf install -y algol68g
  ```

* **Arch Linux / Manjaro**:
  ```bash
  sudo pacman -S --needed algol68g
  ```

#### Workspace Toolchain

If a local or user-space toolchain is installed in `tools/algol68g/bin/` (e.g.
`tools/algol68g/bin/a68g`), the build system will automatically detect and use
it. A custom path can also be provided explicitly via the `A68G` variable:
```bash
make se-a68 A68G=/path/to/a68g
```

### 2. Building `se-a68`

To validate syntax and generate the native launcher from the repository root:

```bash
# Build se-a68 with default or detected a68g:
make se-a68

# Build se-a68 using a specific a68g binary in PATH:
make se-a68 A68G=a68g

# Clean build artifacts:
make clean
```

The resulting executable `se-a68` is placed in the project root directory.

### 3. Running `se-a68`

`se-a68` can be launched directly from the Linux terminal:

```bash
# Launch interactive editor:
./se-a68

# Display command-line usage and options:
./se-a68 --help
```

### 4. Running Testcases

Automated validation for `se-a68` is integrated into the native Linux test
harness (`tests/test_linux_native.py`):

```bash
# Run the Algol-68 automated test suite via make:
make test-a68

# Run the test suite standalone via Python:
python3 tests/test_linux_native.py --a68
```

---

## Native Linux Go Profile (`se-go`)

`se-go` is the native Linux port of SE (Screen Editor) implemented in Go,
strictly conforming to the canonical user experience and visual design
specified in [`docs/UI_UX_DESIGN.md`](docs/UI_UX_DESIGN.md).

### 1. Go Toolchain Installation

Building and running `se-go` requires the Go toolchain (version 1.22 or
later; 1.27+ recommended).

#### Package Manager Installation

Install Go on host Linux distributions:

* **Ubuntu / Debian / Linux Mint**:
  ```bash
  sudo apt update
  sudo apt install -y golang-go
  ```

* **Fedora / RHEL**:
  ```bash
  sudo dnf install -y golang
  ```

* **Arch Linux / Manjaro**:
  ```bash
  sudo pacman -S --needed go
  ```

#### Workspace Toolchain (Official Binary Tarball)

If system package managers are unavailable or an unprivileged local toolchain
is preferred, the official Go binary archive can be unpacked into the project
tools directory:

```bash
# Download official Go release tarball:
curl -L -o /tmp/go.tar.gz https://go.dev/dl/go1.27.3.linux-amd64.tar.gz

# Verify SHA256 checksum:
SHA="65efbc80fdc1fa2cd2631cad5b481777a68e8725f34e89f50fc6ac714e379b40"
echo "$SHA  /tmp/go.tar.gz" | sha256sum -c -

# Extract into workspace tools directory:
tar -C /home/ai_user/projects/experiment/tools -xzf /tmp/go.tar.gz
rm -f /tmp/go.tar.gz

# Verify installation:
/home/ai_user/projects/experiment/tools/go/bin/go version
```

To configure shell access, add the Go binary path to `PATH` or create
symlinks:

```bash
mkdir -p ~/.local/bin
ln -sf /home/ai_user/projects/experiment/tools/go/bin/go ~/.local/bin/go
ln -sf /home/ai_user/projects/experiment/tools/go/bin/gofmt \
  ~/.local/bin/gofmt
```

### 2. Building `se-go`

To compile the Go native binary from the repository root:

```bash
# Build se-go binary:
go build -o se-go ./ports/go/cmd/se-go

# Clean build artifacts:
rm -f se-go
```

The resulting executable `se-go` is placed in the project root directory.

### 3. Running `se-go`

`se-go` can be launched directly from the Linux terminal:

```bash
# Launch interactive editor:
./se-go

# Display command-line usage and options:
./se-go --help
```

---

## Native Linux LISP Profile (`se-lisp`)

`se-lisp` is the native Linux port of SE (Screen Editor) implemented in
Common Lisp (SBCL), strictly conforming to the canonical user experience
and visual design specified in [`docs/UI_UX_DESIGN.md`](docs/UI_UX_DESIGN.md).

### 1. Common Lisp Toolchain Installation

Building and running `se-lisp` requires Steel Bank Common Lisp (`sbcl`,
version 2.4 or later; 2.6.10+ recommended).

#### Package Manager Installation

Install SBCL on host Linux distributions:

* **Ubuntu / Debian / Linux Mint**:
  ```bash
  sudo apt update
  sudo apt install -y sbcl
  ```

* **Fedora / RHEL**:
  ```bash
  sudo dnf install -y sbcl
  ```

* **Arch Linux / Manjaro**:
  ```bash
  sudo pacman -S --needed sbcl
  ```

#### Workspace Toolchain (Official Binary Release)

If system package managers are unavailable or an unprivileged local toolchain
is preferred, the official SBCL binary release archive can be unpacked and
installed into the project tools directory:

```bash
# Download official SBCL release tarball:
URL="http://prdownloads.sourceforge.net/sbcl"
curl -L -o /tmp/sbcl.tar.bz2 \
  "$URL/sbcl-2.6.10-x86-64-linux-binary.tar.bz2"

# Verify SHA256 checksum:
SHA="96e26b0be3aa6ca2a3f03dfd5fc117647fffb96790a9c235e8dcf27df2eba726"
echo "$SHA  /tmp/sbcl.tar.bz2" | sha256sum -c -

# Unpack and install into workspace tools directory:
tar -C /tmp -xjf /tmp/sbcl.tar.bz2
cd /tmp/sbcl-2.6.10-x86-64-linux
INSTALL_ROOT=/home/ai_user/projects/experiment/tools/sbcl sh install.sh
rm -f /tmp/sbcl.tar.bz2

# Verify installation:
/home/ai_user/projects/experiment/tools/sbcl/bin/sbcl --version
```

To configure shell access, add the SBCL binary path to `PATH` or create
symlinks:

```bash
mkdir -p ~/.local/bin
ln -sf /home/ai_user/projects/experiment/tools/sbcl/bin/sbcl ~/.local/bin/sbcl
```

### 2. Building `se-lisp`

To compile the native Common Lisp standalone binary from the repository root:

```bash
# Build se-lisp binary:
make se-lisp

# Or build directly with SBCL:
sbcl --noinform --non-interactive \
  --load ports/lisp/build.lisp

# Clean build artifacts:
rm -f se-lisp
```

The resulting executable `se-lisp` is placed in the project root directory.

### 3. Running `se-lisp`

`se-lisp` can be launched directly from the Linux terminal:

```bash
# Launch interactive editor:
./se-lisp

# Display command-line usage and options:
./se-lisp --help
```

---

## Native Linux Perl Profile (`se-pl`)

`se-pl` is the native Linux port of SE (Screen Editor) implemented in Perl 5,
strictly conforming to the canonical user experience and visual design
specified in [`docs/UI_UX_DESIGN.md`](docs/UI_UX_DESIGN.md).

### 1. Perl Toolchain Installation

Running and validating `se-pl` requires Perl 5 (version 5.20 or later; 5.38+
recommended). Core modules utilized (`POSIX`, `IO::Select`, `FindBin`,
`Getopt::Long`, `File::Basename`) are included in standard Perl distributions.

#### Package Manager Installation

Install Perl 5 on host Linux distributions:

* **Ubuntu / Debian / Linux Mint**:
  ```bash
  sudo apt update
  sudo apt install -y perl perl-base
  ```

* **Fedora / RHEL**:
  ```bash
  sudo dnf install -y perl
  ```

* **Arch Linux / Manjaro**:
  ```bash
  sudo pacman -S --needed perl
  ```

### 2. Building `se-pl`

To stage and install the Perl executable launcher in the repository root:

```bash
# Build / stage se-pl launcher:
make se-pl

# Or install manually from ports directory:
cp ports/perl/bin/se-pl se-pl
chmod +x se-pl

# Clean build artifacts:
rm -f se-pl
```

The resulting executable `se-pl` is placed in the project root directory.

### 3. Running `se-pl`

`se-pl` can be launched directly from the Linux terminal:

```bash
# Launch interactive editor:
./se-pl

# Open a specific file directly:
./se-pl filename.txt

# Display command-line usage and options:
./se-pl --help
```

### 4. Running the Perl Test Suite

The native Linux test harness validates `se-pl` across headless PTY sessions:

```bash
# Run test suite via make:
make test-pl

# Or execute test runner directly:
python3 tests/test_linux_native.py --pl
```

---

## Native Linux Fortran Profile (`se-for`)

`se-for` is the native Linux port of SE (Screen Editor) implemented in modern
Fortran (Fortran 2008/2018), strictly conforming to the canonical user
experience and visual design specified in
[`docs/UI_UX_DESIGN.md`](docs/UI_UX_DESIGN.md).

### 1. Fortran Toolchain Installation

Building and running `se-for` requires GNU Fortran (`gfortran`) version 9 or
later (11+ recommended), supporting modern Fortran standard features and the
`ISO_C_BINDING` module for POSIX system call interoperability.

#### Package Manager Installation

Install GNU Fortran on host Linux distributions:

* **Ubuntu / Debian / Linux Mint**:
  ```bash
  sudo apt update
  sudo apt install -y gfortran
  ```

* **Fedora / RHEL / CentOS**:
  ```bash
  sudo dnf install -y gcc-gfortran
  ```

* **Arch Linux / Manjaro**:
  ```bash
  sudo pacman -S --needed gcc-fortran
  ```

* **Verify Installation**:
  ```bash
  gfortran --version
  ```

### 2. Building `se-for`

From the repository root:

```bash
# Compile se-for using the detected or system GFortran compiler:
make se-for

# Or explicitly pass the path to the GFortran compiler binary:
make se-for GFORTRAN=/path/to/gfortran

# Clean build artifacts:
make clean
```

The resulting executable `se-for` is placed in the project root directory.
Compiled module interfaces (`*.mod`) and object files (`*.o`) are placed in
`ports/fortran/build/`.

### 3. Running `se-for`

`se-for` can be launched directly from the Linux terminal:

```bash
# Launch interactive editor with an empty scratchpad:
./se-for

# Open a specific file at Line 1:
./se-for filename.txt

# Open a file and jump directly to Line 42:
./se-for filename.txt:42

# Display command-line usage and options:
./se-for --help
```

### 4. Running the Fortran Test Suite

The native Linux test harness validates `se-for` across headless PTY sessions:

```bash
# Run Fortran test suite via make:
make test-for

# Or execute individual test harnesses directly:
python3 tests/test_editor_headless.py --fortran
python3 tests/test_shell_terminal_restore.py --fortran
python3 tests/test_directory_navigation.py --fortran
```

---

## Native Linux C++ Profile (`se-cpp`)

`se-cpp` is the native Linux port of SE (Screen Editor) implemented in modern
C++ (C++20), strictly conforming to the canonical user experience and visual
design specified in [`docs/UI_UX_DESIGN.md`](docs/UI_UX_DESIGN.md).

### 1. C++ Toolchain Installation

Building and running `se-cpp` requires a C++ compiler supporting the C++20
standard (such as GCC 10+ or Clang 11+).

#### Package Manager Installation

Install a modern C++ compiler on host Linux distributions:

* **Ubuntu / Debian / Linux Mint**:
  ```bash
  sudo apt update
  sudo apt install -y g++ build-essential
  ```

* **Fedora / RHEL / CentOS**:
  ```bash
  sudo dnf install -y gcc-c++
  ```

* **Arch Linux / Manjaro**:
  ```bash
  sudo pacman -S --needed gcc
  ```

* **Verify Installation**:
  ```bash
  g++ --version
  ```

### 2. Building `se-cpp`

From the repository root:

```bash
# Compile se-cpp using the default g++ compiler:
make se-cpp

# Or explicitly pass an alternative compiler (e.g. clang++):
make se-cpp CXX=clang++

# Clean build artifacts:
make clean
```

The resulting executable `se-cpp` is placed in the project root directory.

### 3. Running `se-cpp`

`se-cpp` can be launched directly from the Linux terminal:

```bash
# Launch interactive editor with an empty scratchpad:
./se-cpp

# Open a specific file at Line 1:
./se-cpp filename.txt

# Open a file and jump directly to Line 42:
./se-cpp filename.txt:42

# Display command-line usage and options:
./se-cpp --help
```

### 4. Running the C++ Test Suite

The native Linux test harnesses validate `se-cpp` across headless PTY sessions:

```bash
# Run C++ test suite via make:
make test-cpp

# Or execute individual test harnesses directly:
python3 tests/test_shell_terminal_restore.py --cpp
python3 tests/test_directory_navigation.py --se-cpp
python3 tests/test_linux_native.py --cpp
python3 tests/test_editor_headless.py --cpp
```

---

## Native Linux Java Profile (`se-java`)

`se-java` is the native Linux port of SE (Screen Editor) implemented in Java
(OpenJDK 21+), strictly conforming to the canonical user experience and visual
design specified in [`docs/UI_UX_DESIGN.md`](docs/UI_UX_DESIGN.md).

### 1. Java Toolchain Installation

Building and running `se-java` requires OpenJDK 21 or later (`javac`
and `java`).

#### Package Manager Installation

Install OpenJDK 21 on host Linux distributions:

* **Ubuntu / Debian / Linux Mint**:
  ```bash
  sudo apt update
  sudo apt install -y openjdk-21-jdk
  ```

* **Fedora / RHEL / CentOS**:
  ```bash
  sudo dnf install -y java-21-openjdk-devel
  ```

* **Arch Linux / Manjaro**:
  ```bash
  sudo pacman -S --needed jdk21-openjdk
  ```

#### Portable / Standalone Archive Installation

Alternatively, download and extract an OpenJDK binary archive (e.g. Eclipse
Temurin or Oracle OpenJDK):

```bash
# Extract JDK archive to tools directory:
mkdir -p tools
tar -xzf openjdk-21*_linux-x64_bin.tar.gz -C tools/

# Symlink to standard tools/jdk location:
ln -sfn tools/jdk-21* tools/jdk
export PATH="$PWD/tools/jdk/bin:$PATH"
```

The `se-java` launcher and Makefile automatically inspect `tools/jdk/bin/javac`
and standard system paths.

* **Verify Installation**:
  ```bash
  javac -version
  java -version
  ```

### 2. Building `se-java`

From the repository root:

```bash
# Compile se-java using javac toolchain via Makefile:
make se-java

# Or explicitly pass an alternative javac path (e.g. custom JDK):
make se-java JAVAC=/path/to/jdk/bin/javac

# Or compile manually using javac:
mkdir -p ports/java/build
javac -d ports/java/build ports/java/src/se/*.java
cp -f ports/java/bin/se-java se-java
chmod +x se-java

# Clean build artifacts:
make clean
```

The resulting launcher `se-java` is placed in the project root directory.

### 3. Running `se-java`

`se-java` can be launched directly from the Linux terminal:

```bash
# Launch interactive editor with an empty scratchpad:
./se-java

# Open a specific file at Line 1:
./se-java filename.txt

# Open a file and jump directly to Line 42:
./se-java filename.txt:42

# Display command-line usage and options:
./se-java --help
```

### 4. Running the Java Test Suite

The native Linux test harnesses validate `se-java` across headless PTY sessions:

```bash
# Run Java test suite via make:
make test-java

# Or execute individual test harnesses directly:
python3 tests/test_shell_terminal_restore.py --java
python3 tests/test_directory_navigation.py --java
python3 tests/test_browser_file_management.py --java
python3 tests/test_linux_native.py --java
```

---

## Project Structure

```
screen_editor/
├── Makefile                # Build targets (SE.COM, plugins, image, test)
├── README.md               # Toolchain setup, build guide & documentation
├── README.TXT              # Plain-text alias / link to README.md
├── CODING_GUIDELINES.md    # Coding and formatting standards
├── requirements.txt        # Python dependencies for tests & tools
├── SE.COM                  # Assembled CP/M binary
├── se-cpp                  # Linux native C++ binary
├── se-java                 # Linux native Java executable launcher
├── se-pas                  # Linux native Free Pascal binary
├── se-ada                  # Linux native Ada binary
├── se-a68                  # Linux native Algol-68 binary launcher
├── se-go                   # Linux native Go binary
├── se-lisp                 # Linux native Common Lisp binary
├── se-pl                   # Linux native Perl launcher / binary
├── se-for                  # Linux native Fortran binary
├── src/
│   └── se.asm              # 100% Z80 assembly editor implementation
├── ports/                  # Native multi-language platform ports
│   ├── a68/                # Algol 68 native Linux profile (se-a68)
│   │   ├── build/          # Build and validation directory
│   │   └── src/            # Algol 68 source files (se_a68.a68, etc.)
│   ├── ada/                # Linux native Ada 2012 profile (se-ada)
│   ├── cpp/                # C++ native Linux profile (se-cpp)
│   │   ├── include/        # Headers (se_buffer.hpp, se_editor.hpp, etc.)
│   │   └── src/            # C++ sources (main.cpp, se_buffer.cpp, etc.)
│   ├── fortran/            # Fortran native Linux profile (se-for)
│   │   ├── build/          # Compiled module (.mod) and object (.o) outputs
│   │   └── src/            # Fortran source modules (se_editor.f90, etc.)
│   ├── go/                 # Go native Linux profile (se-go)
│   ├── java/               # Java native Linux profile (se-java)
│   │   ├── bin/            # Launcher script (se-java)
│   │   ├── build/          # Compiled class files
│   │   └── src/se/         # Java source files (Editor.java, HAL.java, etc.)
│   ├── lisp/               # Common Lisp native Linux profile (se-lisp)
│   │   ├── build.lisp      # SBCL standalone image compilation script
│   │   └── src/            # Common Lisp source files (main.lisp, etc.)
│   ├── pascal/             # Free Pascal native Linux profile (se-pas)
│   │   ├── build/          # Compiled Free Pascal unit outputs (.ppu, .o)
│   │   └── src/            # Pascal units (SeBuffer, SeHal, SeUiRender, etc.)
│   ├── perl/               # Perl 5 native Linux profile (se-pl)
│   │   ├── bin/            # Executable launcher scripts (se-pl)
│   │   └── lib/SE/         # Modular Perl packages (Buffer, Modal, etc.)
│   ├── python/             # Python 3 native Linux profile
│   └── rust/               # Rust native Linux profile (se-rs)
├── plugins/                # Modular CP/M 3 plugin subsystem (PRL / OVL)
│   ├── build_plugins.py    # Reference plugin packaging script
│   ├── PLUGIN_ABI.md       # Plugin architecture and ABI specification
│   └── fat/                # 32KB Far-RAM FAT filesystem plugin & tests
├── tools/                  # Host development and packaging utilities
│   ├── mkprl.py            # CP/M 3 PRL and OVL binary packager
│   ├── monkey_viewer.py    # Visual HTML / TUI session playback tool
│   └── z80_beautifier/     # Multi-dialect Z80 assembly reformatter
├── docs/                   # Architecture, UI/UX, and reference specs
│   ├── ARCHITECTURE.md     # Technical specification & memory layout
│   ├── BUILD_SETUP.md      # Toolchain setup and verification
│   ├── USER_GUIDE.md       # Complete user guide and manual
│   ├── TROUBLESHOOTING.md  # Diagnostic & troubleshooting guide
│   ├── HARDWARE_COMPATIBILITY.md # Hardware & RomWBW requirements
│   ├── UI_UX_DESIGN.md     # Authoritative UI/UX & keybinding specification
│   ├── KEYBINDINGS.md      # Complete editor and splash key reference
│   └── monkey_viewer.html  # Standalone visual HTML session playback player
└── tests/                  # Automated integration and regression suites
    ├── README.md           # Test suite documentation
    ├── test_sanity.py      # Fast integration sanity test
    ├── test_editor_headless.py # Full PTY emulator conformity suite
    └── test_drunken_monkey.py  # Chaos & fuzz test harness
```
