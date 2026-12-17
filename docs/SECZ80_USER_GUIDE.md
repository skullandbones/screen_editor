# SECZ80 User Guide — Standalone C Toolchain & SE.COM Plugin

Comprehensive user guide for the **SECZ80** native CP/M-80 (Z80/Z180) ANSI C89
and C99-Lite compiler toolchain (`SECZ80.COM` + `SEZ*.COM`) and the
**`SECZ80.PRL`** in-editor 32 KB Far RAM compiler plugin for `SE.COM` /
`SEC.COM`.

---

## 1. Overview

SECZ80 provides two complementary ways to write, compile, debug, and run C
programs on CP/M 2.2, CP/M 3.0, and RomWBW (RC2014 / SC131) hardware:

1. **Standalone Multi-Pass Toolchain (`SECZ80.COM` + `SEZ*.COM`)**:
   - Full ANSI C89 core + **C99-Lite** extensions: `int`, `char`, `short`,
     `unsigned`, 32-bit `long`, native IEEE-754 `float`/`double`,
     `_Bool`/`bool`, `struct`/`union` (including whole-struct/union `LDIR`
     value assignment, pass-by-value, return-by-value, inline nested named
     structs/unions, multi-level anonymous structs/unions, and global/local
     brace initializers), `enum`
     with trailing comma, `typedef`, pointers, function pointers, general
     `sizeof(expr)`, `switch` (with dense jump tables), `goto`,
     `inline`/`restrict`, `//` comments, mixed decls/stmts,
     `for (int i = 0; ...)`, `__func__`, implicit `main()` `return 0;`,
     `__fastcall`, `__callee`, `__naked`, `__banked`, `__far`, and
     `#asm`..`#endasm`.
   - Split two-pass C compiler (`SEZP1.COM` front-end/type-checker -> binary
     `.IR` -> `SEZCG.COM` Z80/Z180 register-allocating code generator), full
     C89 preprocessor (`SEZCPP.COM` with `#line` tracking), dual-mode
     optimizer (`SEZOPT.COM`: compact `-O1`/`-Os` for CP/M self-hosting and
     high-speed `-O2` beating Hi-Tech C v3.09 across integer and float
     benchmarks), 2-pass relocating Z80/Z180 assembler (`SEZAS.COM`),
     section-level dead-code-stripping relocating linker (`SEZLD.COM` with
     `--gc-sections`, `.DBG` source-debug emission, `-mprl`/`-movl` SE plugin
     output, and RomWBW Far-RAM banking), library archiver (`SEZAR.COM`),
     CP/M 3 PRL/OVL plugin packager (`SEZPRL.COM`),
     modular 90-module `LIBC.LIB` (buffered `FILE *`, `malloc`/`free`,
     `qsort`, `<ctype.h>`, `<stdarg.h>`, `<setjmp.h>`, `<fcntl.h>`,
     `<unistd.h>`, `<hbios.h>`, `<z180.h>`, `<se_plugin.h>`), and 18-module
     auto-linked `LIBFLOAT.LIB` with hand-tuned Z80 and Z180 `MLT` assembly
     core routines.
   - Dual-target & self-hosting: identical C89 source builds both native CP/M
     `.COM` tools (`SEZ*.COM`), fast Linux host cross-tools (`sezcc`,
     `sezcpp`, `sezp1`, `sezcg`, `sezopt`, `sezas`, `sezld`, `sezar`,
     `sezprl`), and
     passes 3-stage Stage 2 == Stage 3 zero-diff self-hosting on RomWBW.
   - Git-anchored auto-versioning: all 9 dual-target binaries accept `-V` /
     `--version` (reporting `<tool> v<MAJOR.MINOR.PATCH> (<sha>, <date>)`),
     generated at build time from `tools/secz80/SECZ80_VERSION` by
     `tools/secz80/gen_secz80_version.py` into `tools/secz80/src/cz80_ver.h`.
2. **In-Editor SE.COM Plugin (`SECZ80.PRL`)**:
   - Hand-crafted Z80 assembly single-pass C89-subset compiler running in a
     32 KB Far RAM bank (`+9,070 B` headroom, zero Bank 0 TPA used).
   - Supports `struct`/`union`, `typedef`, `switch`, `do..while`, 32-bit
     `long`, and C99-Lite ergonomics; compiles the active `SE.COM` document
     buffer straight to `.ASM` with `[B]` one-key Build+Assemble chaining
     into `Z80ASM.PRL`, `[O]` Open `.ASM`, and a scrollable Error Modal with
     cursor Jump-to-Line.

### Standalone vs. Plugin Comparison

| Capability | `SECZ80.COM` Toolchain | `SECZ80.PRL` Plugin |
|---|---|---|
| Execution | CP/M CCP prompt or Linux | Inside `SE.COM` (`Ctrl+P`) |
| Language | Full C89 + C99-Lite + `float` | C89 subset (`struct`, `long`) |
| Preproc | Full C89 (`SEZCPP.COM`) | `#define`, `#ifdef`, `#asm` |
| Optimizer | `-O0`, `-O1`/`-Os`, `-O2` | Direct Z80/Z180 emission |
| Linking | Multi-file + `.LIB` + GC | Single file + built-ins |
| Output | `.COM`, `.PRL`, `.OVL`, `.DBG` | `.ASM` (`[B]` -> `Z80ASM.PRL`) |
| Z180 | `-Z180` / `-mz180` (MLT/IN0) | Config `[1] Z180 (MLT)` |
| Far RAM | First-class `__banked`/`__far` | Runs inside 32 KB Far RAM |

---

## 2. Building & Deploying to CP/M

From the repository root on the Linux host:

```bash
# Build SE.COM, SEC.COM, all 23 CP/M plugins (including SECZ80.PRL),
# GIT.COM, and the complete SECZ80/SEZ* toolchain + libraries:
make all

# Or build only the SECZ80 toolchain and libraries:
make secz80

# Or compile SEC.COM itself with the SECZ80 toolchain:
make sec-secz80

# Or build only the SE.COM plugins (including plugins/SECZ80.PRL):
make plugins

# Remove all build and toolchain artifacts:
make clean
```

### Automated Deployment via `send_binaries.py`

Normal `send_binaries.py` transfers skip the SECZ80 toolchain so standard SE
deployments stay fast. Pass `--secz80-only` (or `--secz80`) to deploy the
SECZ80 toolchain batch:

```bash
python3 send_binaries.py --secz80-only -p /dev/ttyUSB0 -d J:
```

To upload the curated CP/M C test and example suite (`examples/C89TEST.C` plus
the programs under `examples/c/*.C`, CRLF-staged) into user area 1 (`J1:`)
while keeping `J0:` uncluttered:

```bash
python3 send_binaries.py --c-tests -p /dev/ttyUSB0 -d J:
```

Target user area defaults to `1` (`J1:`) with `--c-tests` and can be overridden
via `-u <0..15>` or drive+user notation (e.g. `-d J2:`). `send_binaries.py`
erases prior copies inside the target user area (`USER <N>` + `ERA`), invokes
`A:XM R J1:<FILE>` from `USER 0` so RomWBW resolves `A0:XM.COM`, and restores
`USER 0` upon completion or abort.

To transfer **all** CP/M-80 relevant files in one batch to a single destination
drive/user (default `J:`):

```bash
python3 send_binaries.py --all -p /dev/ttyUSB0 -d J:
```

### Validating C89 & `argc`/`argv` on CP/M

Compile and run the bundled `C89TEST.C` suite directly on RomWBW CP/M:

```text
J>SECZ80 -O2 -T B: -O C89TEST.COM C89TEST.C
J>C89TEST FOO BAR 123
J>C89TEST "HELLO WORLD" 42
```

Programs declaring `int main(int argc, char **argv)` or
`int main(int argc, char *argv[])` automatically link `rt_argv.OBJ` from
`LIBC.LIB`, which tokenizes the CP/M `0x0080` command tail (`argv[0] = ""`,
spaces/tabs, `"quoted args"`, up to 16 arguments, `argv[argc] = NULL`).
Programs declaring `int main(void)` omit `rt_argv.OBJ` completely.

---

## 3. Quickstart: `HELLO.C` to `HELLO.COM`

Create `HELLO.C`:

```c
#include <stdio.h>

int main(void)
{
    puts("Hello from SECZ80!");
    return 0;
}
```

### Method A: Standalone CP/M Command Line (`SECZ80.COM`)

On RomWBW (using RAM drive `B:` or `A:` for fast temporary files):

```text
J>SECZ80 -O2 -T B: -O HELLO.COM HELLO.C
J>HELLO
Hello from SECZ80!
```

`SECZ80.COM` writes `A:$$$.SUB` and returns to CCP, which runs `SEZP1`,
`SEZCG`, `SEZOPT`, `SEZAS`, and `SEZLD` automatically in sequence. Every pass
preserves the CP/M CCP (`SP = 0xD000`) with zero warm-boot overhead.

### Method B: Linux Host Cross-Compile (`sezcc`)

```bash
./sezcc -O2 -I tools/secz80/include -L tools/secz80/lib \
    -o HELLO.COM HELLO.C
```

### Method C: Inside `SE.COM` (`SECZ80.PRL` + `Z80ASM.PRL`)

1. Add `SECZ80.PRL` and `Z80ASM.PRL` to `PLUGIN.CFG`:
   ```text
   SLOT0=SECZ80.PRL,DYNAMIC
   SLOT1=Z80ASM.PRL,DYNAMIC
   ```
2. Open `HELLO.C` in `SE.COM`: `J>SE HELLO.C`
3. Press `Ctrl+P`, select `SECZ80`, and press `Enter`.
4. At `SECZ80 C COMPILER REPORT` (`HELLO.ASM (OK)`, `Errors : 0`), press
   `B` to chain straight into `Z80ASM.PRL` and assemble `HELLO.COM` in one
   step (or press `O` to inspect `HELLO.ASM` first).
5. Exit `SE.COM` (`Ctrl+Q`) and run `J>HELLO`.

---

## 4. Standalone Toolchain CLI Reference

### 4.1 `SECZ80.COM` / `sezcc` — Multi-Pass Driver

CP/M syntax:

```text
SECZ80 [options] FILE1.C [FILE2.C ...] [MOD.OBJ ...]
```

| Flag (CP/M / Linux) | Description |
|---|---|
| `-O0` | Disable `SEZOPT` optimizer |
| `-O1` / `-Os` | Compact peephole, branch-shortening & cross-jump mode |
| `-O2` | Speed mode: inline `(IX+d)` & `__cz_scmp_k`, loop rotation |
| `-CPP` | Run full C89 preprocessor (`SEZCPP`) before `SEZP1` |
| `-D SYM` / `-D SYM=VAL` | Define preprocessor macro (implies `-CPP`) |
| `-I DRV:` / `-I dir` | Include search drive (CP/M) or directory (Linux) |
| `-T DRV:` | Temporary work drive on CP/M (recommended: `-T B:`) |
| `-Z180` / `-mz180` | Z180 `MLT` + `f32_mul_z180`, `TST`, `IN0`/`OUT0` |
| `-LFLOAT` / `-lfloat` | Force-link `LIBFLOAT.LIB` (auto-linked on float use) |
| `-PRL` / `-prl` | Emit CP/M 3 page-relocatable `.PRL` binary |
| `-MPRL` / `-mprl` | Build `SE.COM` Far-RAM `.PRL` plugin (`CRT0_PRL.OBJ`) |
| `-MOVL` / `-movl` | Build `SE.COM` 4 KB Bank-0 `.OVL` plugin |
| `-G` / `-g` | Emit `.SYM` + `.DBG` C source-debug info for `Z80DBG.PRL` |
| `-M` / `-m` | Emit sorted `.MAP` symbol and section size report |
| `-E` / `-S` / `-C` | Stop after `.I` (preproc), `.ASM`, or `.OBJ` |
| `-K` / `-k` | Keep intermediate `.I`/`.IR`/`.S0`/`.ASM` files |
| `-N` | Dry run on CP/M (print queued passes without submit) |
| `-WALL` / `-Wall` | Enable modern C diagnostics (6 warning categories) |
| `-WERROR` / `-Werror` | Promote warnings to hard compile errors |
| `-FSYNTAX-ONLY` | Run front-end checks and warnings without codegen |
| `-FDIAG FILE` | Export machine-readable diagnostics for `SE.COM` modals |
| `-C99` / `-std=c99` | Strict C99-Lite mode (missing builtin header = error) |
| `-MAUTO` / `-MFAR` / `-MTPA` | Far-RAM policy (6 tools, default `-MAUTO`) |
| `-MBANKS N` | Cap Far-RAM usage to `N` 32 KB banks (`>= 2`) |
| `-MMAP` | Probe RomWBW HBIOS Far RAM, print telemetry, exit `0` |
| `-ORG <HEX>` (`SEZAS`) | Override initial `ORG` (e.g. `-ORG 0200H` for PRL) |
| `-P` (`SEZAS`) | Emit flat binary with 8-byte `ZPRL` exact-length header |
| `-C CFG NAME` (`SEZPRL`) | Package `T100.BIN` + `T200.BIN` via `PLGCFG.CFG` |
| `@FILE` (`SEZLD`) | Expand linker response file (e.g. `@SECLNK.CFG`) |
| `-O FILE` / `-o file` | Output filename (default: first input stem + `.COM`) |

### 4.1.1 Native `SE.COM` Assembly on SC131 / RC2014 (`SEZAS.COM` & Far RAM)

`SEZAS.COM` supports RomWBW HBIOS Far-RAM auto-detection (`SYSGET 0xF8/0xF5`),
preserving HBIOS (`0x80`), the `MD0:` RAM drive (`< app_first`), and TPA
(`>= tpa_bank`). Pre-use memory telemetry is always printed before any Far RAM
bank is accessed.

- Probe available RomWBW Far RAM safely: `SEZAS -MMAP`
- With `GIT.COM` (100% bit-for-bit SHA-256 parity with Linux `SE.COM`):
  ```text
  J>GIT CLONE SE --SUBDIR src --MAX-KB 0 --FULL
  Repo URL: <repository URL>
  J>SUBMIT BUILDSE
  ```
  Omitting the URL on the command line prompts `Repo URL:` interactively to
  preserve exact case (CP/M CCP uppercases CLI arguments; `-F <URLFILE>` or
  an inline URL is also accepted). `cpnet_git.py` synthesizes `SE_VERSI.INC`
  automatically and `BUILDSE.SUB` runs `SEZAS -B -MAUTO -O SENEW.COM SE.ASM`
  (emitting `SENEW.COM`, avoiding `_` which CP/M 2.2 CCP treats as a
  delimiter, and never overwriting an installed `SE.COM` prior to
  verification).
- Without `GIT.COM` (XMODEM / SD card offline transfer): copy the 23 `SE.COM`
  sources (naming the three colliding HAL files `HAL_MEM.ASM`, `HAL_STOR.ASM`,
  `HAL_CON.ASM`) plus tracked `src/SE_VER.INC` and `src/BUILDSE.SUB`, then run
  `SUBMIT BUILDSE`. `SEZAS.COM` automatically resolves the offline aliases and
  `SE_VER.INC`.

### 4.1.2 Native `SEC.COM` Compilation on SC131 / RC2014 (`SECZ80` & Far RAM)

All six pipeline tools (`SEZCPP`, `SEZP1`, `SEZCG`, `SEZOPT`, `SEZAS`, `SEZLD`)
support RomWBW HBIOS Far-RAM auto-detection (`-MAUTO` default, `-MFAR`,
`-MTPA`, `-MBANKS N`, `-MMAP`) while preserving HBIOS (`0x80`), the `MD0:` RAM
drive (`< app_first`), and TPA (`>= tpa_bank`). Pre-use memory telemetry is
printed before any Far-RAM bank is accessed.

- With `GIT.COM` (100% SHA-256 bit-for-bit parity with Linux `SEC_CZ80.COM`):
  ```text
  J>GIT CLONE SE --SUBDIR src --MAX-KB 0 --FULL
  Repo URL: <repository URL>
  J>SUBMIT BUILDSEC
  J>SECNEW
  ```
  Ensure the `SECZ80` binaries (`SEZCPP`, `SEZP1`, `SEZCG`, `SEZOPT`, `SEZAS`,
  `SEZLD`), standard headers (`STDIO.H`..`STDDEF.H`), and runtime libraries
  (`CRT0.OBJ`, `SECTRM.OBJ`, `LIBC.LIB`) are available on the build drive (or
  `A:`). `src/BUILDSEC.SUB` compiles all 17 C modules through shared scratch
  files (`T.I`, `T.IR`, `T.S0`, `T.ASM`, ~90 KB peak temp space, <2 KB `.SUB`
  for CP/M 2.2 `SUBMIT.COM`) and links via `SEZLD -M -O SECNEW.COM @SECLNK.CFG`,
  preserving any installed `SEC.COM`.
- Without `GIT.COM` (offline XMODEM / SD card transfer): copy the 17 C sources
  (naming the four HAL files either `HAL_CON.C`, `HAL_KBD.C`, `HAL_MEM.C`,
  `HAL_STOR.C` or `HAL_CPM_.C`, `HAL_CP_1.C`, `HAL_CP_2.C`, `HAL_CP_3.C`),
  the 14 headers from `src/include/`, `src/BUILDSEC.SUB`, and `src/SECLNK.CFG`
  alongside the `SECZ80` tools and libraries (`CRT0.OBJ`, `SECTRM.OBJ`,
  `LIBC.LIB`), then run `SUBMIT BUILDSEC`. `SEZCPP.COM` resolves both HAL
  naming conventions and 8.3 header basenames automatically. To rebuild
  `SECTRM.OBJ` from source on CP/M, assemble `tools/secz80/sec_hal_tramp.asm`
  as `SEZAS -O SECTRM.OBJ SECTRM.ASM`.

### 4.1.3 Native `SE.COM` Plugin Builds on SC131 / RC2014 (`SEZAS` + `SEZPRL`)

All 22 official Z80 assembly `SE.COM` plugins (`.PRL` and `.OVL`) can be
assembled and packaged natively on SC131 / RC2014 RomWBW hardware using
`SEZAS.COM` (`-P` exact-length header + `-ORG 0200H`) and `SEZPRL.COM`
(the native CP/M 3 PRL/OVL packager, equivalent to `tools/mkprl.py`):

- With `GIT.COM` (100% SHA-256 bit-for-bit parity with Linux `make plugins`):
  ```text
  J>GIT CLONE SEPLG --SUBDIR plugins --MAX-KB 0 --FULL
  Repo URL: <repository URL>
  J>SUBMIT BLDPLG ROT13
  J>SUBMIT BLDPLG1
  J>SUBMIT BLDPLG2
  ```
  `cpnet_git.py` automatically materializes `ver_gen/*.inc`, `PLGVER.CFG`
  (git-derived plugin version/date/SHA stamps), and `CPNET_CR.INC` (mirrored
  from `tools/cpnet_crypto/cpnet_crypto.inc`) inside the `SUBDIR=plugins`
  mapping. `plugins/BLDPLG.SUB` builds any single plugin by name
  (`SUBMIT BLDPLG <NAME>`), while `plugins/BLDPLG1.SUB` (11 plugins) and
  `plugins/BLDPLG2.SUB` (11 plugins) batch-build all 22 official Z80 assembly
  plugins directly into the build drive using `plugins/PLGCFG.CFG`.
- Without `GIT.COM` (offline XMODEM / SD card transfer): copy the target
  `<NAME>.ASM` source(s) (plus `CPNET_CR.INC` for `GIT.ASM` / `TERM.ASM`),
  `plugins/PLGCFG.CFG`, `plugins/PLGDEF.CFG`, `plugins/PLGVER.INC`,
  `plugins/PLGVR.INC`, `plugins/PLGDAT.INC`, and `plugins/BLDPLG*.SUB`
  alongside `SEZAS.COM` and `SEZPRL.COM`, then run `SUBMIT BLDPLG <NAME>`.
  When `FILES.GIT` and `PLGVER.CFG` are absent, `SEZAS.COM` automatically
  falls back to `PLGVER.INC` / `PLGVR.INC` / `PLGDAT.INC` and `SEZPRL.COM`
  stamps headers from `PLGDEF.CFG` (`1.0.0`, `CP/M-Natv`).
- **Scope notes**:
  - Custom C plugins continue to build natively in one step via
    `SECZ80 -MPRL` / `SECZ80 -MOVL`.
  - `FATFS.PRL` (Elm-Chan FatFs, written in C and occupying `31,659 / 32,768`
    bytes, `+1,109 B` headroom) remains a Linux host build (`make plugins`,
    compiled with `z88dk`).

### 4.2 Multi-File Build & Custom Library Example

Compile two C modules with `-O2` and link with `LIBC.LIB` on CP/M:

```text
J>SECZ80 -O2 -T B: -M -O APP.COM MAIN.C UTILS.C
```

Build and inspect a custom `.LIB` archive using `SEZAR.COM`:

```text
J>SECZ80 -O2 -C -T B: MATH.C
J>SECZ80 -O2 -C -T B: STR.C
J>SEZAR R MYLIB.LIB MATH.OBJ STR.OBJ
J>SEZAR T MYLIB.LIB
J>SEZLD -O APP.COM CRT0.OBJ MAIN.OBJ MYLIB.LIB LIBC.LIB
```

### 4.3 Floating-Point & Source-Debug Build

Floating-point programs using `float`/`double`, `<math.h>`, or `%f` in
`printf` auto-link `LIBFLOAT.LIB` with zero extra flags:

```text
J>SECZ80 -O2 -G -WALL -T B: -O CALC.COM CALC.C
```

### 4.4 Building an `SE.COM` Plugin in C (`-mprl`)

```text
J>SECZ80 -O1 -MPRL -T B: -O MYPLUG.PRL MYPLUG.C
```

Includes `<se_plugin.h>` and links `CRT0_PRL.OBJ` automatically to emit a
page-relocatable `.PRL` with the 256-byte `SE.COM` plugin ABI header.

### 4.5 Direct Individual Pass Invocation

- **`SEZCPP.COM`**: `SEZCPP [-I DRV:] [-D S[=V]] [-Z180] IN.C OUT.I`
- **`SEZP1.COM`**:
  `SEZP1 -C [-Z180] [-WALL] [-WERROR] [-G] [-FSYNTAX-ONLY] [-I DRV:] IN OUT.IR`
- **`SEZCG.COM`**: `SEZCG -C [-Z180] IN.IR OUT.S0`
- **`SEZOPT.COM`**: `SEZOPT [-O2] IN.S0 OUT.ASM`
- **`SEZAS.COM`**: `SEZAS [-B] [-O OUT.OBJ] IN.ASM [OUT.OBJ]`
- **`SEZLD.COM`**:
  `SEZLD [-PRL|-MPRL|-MOVL] [-G] [-M] -O OUT CRT0.OBJ MOD1.OBJ ... LIBC.LIB`
  (supports `--gc-sections` [default] and `--no-gc-sections`)
- **`SEZAR.COM`**: `SEZAR R|T|X LIB.LIB [MOD1.OBJ ...]`

---

## 5. Headers, Runtime Libraries & Extensions

### 5.1 Predefined Macros

- `__SECZ80__`: Defined as `1` by `SEZCPP` and `SEZP1`.
- `__CPM__`: Defined as `1` on CP/M builds (or via `-D__CPM__` on host).
- `__Z180__`: Defined as `1` when `-Z180` / `-mz180` is enabled.
- `__LINE__`, `__FILE__`: Maintained by `SEZCPP` across `#include` chains
  via `#line` directives.

### 5.2 Standard & System Headers (`tools/secz80/include/`)

`LIBC.LIB` contains **92 demand-linked `.OBJ` modules** (including Z180
hardware `MLT` `__cz_mul16_z180` [`5.87x`] and `__cz_lmul_z180` [`8.34x`]
dispatched automatically under `-Z180` / `-mz180`) and `LIBFLOAT.LIB`
contains **18 demand-linked `.OBJ` modules** (with a hand-tuned Z80 assembly
core for `f32_add`, `f32_sub`, `f32_mul`, `f32_div`, `f32_cmp`, `f32_sqrt`,
and `f32_conv`, plus hardware `MLT`-accelerated `f32_mul_z180` selected
automatically under `-Z180` / `-mz180` for a `2.64x` float multiply speedup
while keeping Z80 builds free of Z180 opcodes). Integer-only programs link
zero `LIBFLOAT.LIB` bytes (`TINY.COM` = `45 B`, `HELLO.COM` = `124 B`).

- **`<stdio.h>`**: Buffered `FILE *` streams (`stdin`, `stdout`, `stderr`,
  `fopen`, `fclose`, `fflush`, `fread`, `fwrite`, `fgetc`, `fputc`, `ungetc`,
  `fgets`, `fputs`, `fseek`, `ftell`, `rewind`, `feof`, `ferror`, `clearerr`,
  `remove`, `rename`), formatted I/O (`printf`, `fprintf`, `sprintf`,
  `snprintf`, `vprintf`, `vfprintf`, `vsprintf`, `vsnprintf`, `sscanf`,
  `fscanf` with auto-linked `%f`), console helpers (`putchar`, `puts`,
  `getchar`, `print_*`).
- **`<stdlib.h>`**: Heap allocator (`malloc`, `calloc`, `realloc`, `free`,
  `sbrk`), `exit`, `atexit`, `abort`, `qsort`, `bsearch`, `abs`, `labs`,
  `atoi`, `atol`, `strtol`, `strtoul`, `rand`, `srand`, `itoa`, `utoa`,
  `ltoa`.
- **`<string.h>` & `<strings.h>`**: `strlen`, `strcpy`, `strncpy`, `strcat`,
  `strncat`, `strcmp`, `strncmp`, `strcasecmp`, `strchr`, `strrchr`,
  `strstr`, `strtok`, `memcpy`, `memmove`, `memset`, `memcmp`, `memchr`.
- **`<ctype.h>`**: 128-byte table-driven `isalpha`, `isdigit`, `isalnum`,
  `isspace`, `isupper`, `islower`, `isxdigit`, `isprint`, `ispunct`,
  `iscntrl`, `toupper`, `tolower`.
- **`<math.h>` & `<float32.h>`**: Native 32-bit IEEE-754 single-precision
  arithmetic (`f32_add`, `f32_sub`, `f32_mul`, `f32_mul_z180`, `f32_div`,
  `f32_cmp`, `f32_sqrt`, `sqrt`, `fabs`, `floor`, `ceil`, `fmod`, `ldexp`,
  `sin`, `cos`, `tan`, `atan`, `atan2`, `exp`, `log`, `log10`, `pow`, `M_PI`).
- **`<stdarg.h>` & `<setjmp.h>`**: `va_list`, `va_start`, `va_arg`,
  `va_end`; Z80 `jmp_buf`, `setjmp`, `longjmp`.
- **`<fcntl.h>`, `<unistd.h>`, `<errno.h>`**: Low-level CP/M file
  descriptors (`open`, `creat`, `close`, `read`, `write`, `lseek`, `unlink`,
  `rename`, `errno`).
- **`<stdint.h>`, `<stdbool.h>`, `<stddef.h>`, `<limits.h>`**: C99
  fixed-width types, `_Bool`/`bool`, `size_t`, `ptrdiff_t`, `offsetof`,
  type limits.
- **`<cpm.h>`, `<io.h>`, `<z180.h>`**: CP/M BDOS calls, Z80 I/O ports, Z180
  `IN0`/`OUT0`/`TST`/`OTIMR` helpers.
- **`<hbios.h>`**: RomWBW 512 KB banked memory & HBIOS services (`hb_present`,
  `hb_ver`, `hb_meminfo`, `hb_curbank`, `hb_appbanks`, `hb_peek`, `hb_poke`,
  `hb_bnkcpy`, `hb_timer`).
- **`<seplugin.h>` / `<se_plugin.h>`**: `SE.COM` C plugin ABI wrappers for
  `-mprl` / `-movl` (`SEPLUGIN.H` is CP/M `8.3` safe for native builds;
  `se_plugin.h` wraps it for host builds).

### 5.3 Z80/Z180 & C89 Language Extensions

- **Full ANSI C89 struct/union value semantics**: Supports whole-struct/union
  `LDIR` assignment (`a = b`, `a = b = c`, `(a = b).field`, ternary struct
  rvalues), pass-by-value (including odd-sized structs and indirect function
  pointer calls), return-by-value (hidden first `sret` pointer with per-frame
  disjoint temporaries supporting `f().x`, `f().v[g().i]`, `add(f(), g())`,
  self-aliasing `p = swap(&p)`, recursion, and zero-leak loops), inline nested
  named `struct`/`union` definitions, and multi-level anonymous nested
  `struct`/`union` declarations (compiles unmodified Dhrystone 2.1 `Rec_Type`).
- **`__banked` & `__far`**: Places `__banked` functions into 32 KB RomWBW
  Far-RAM banks with automatic Bank-0 `HB_BNKCALL` stubs (`>64 KB` programs)
  and reads/writes `__far` pointers across banks via `SYSBNKCPY`.
- **`__fastcall` & `__callee`**: Single 16-bit arg in `HL` (`__fastcall`)
  and callee-cleaned stack frames (`__callee`).
- **`__naked` & `#asm`..`#endasm`**: Raw Z80/Z180 assembly functions and
  inline assembly blocks preserved verbatim across `SEZOPT`.

### 5.4 C99-Lite Extensions & Modern Diagnostics (`-Wall`)

- **`-Wall` warning categories**: unused locals/parameters, implicit narrowing
  conversions, missing `return` in non-`void` functions, uninitialized local
  reads, incompatible pointer conversions, and `printf` format/argument
  mismatches (with exact `#line` file/line attribution across `#include`).
- **C99-Lite syntax**: `_Bool`/`bool` normalization, `for (int i = 0; ...)`,
  mixed declarations and statements, `//` comments, trailing `enum` comma,
  `inline`/`restrict`, `__func__`, and implicit `return 0;` in `main()`.
- **Out of scope**: 64-bit `long long`, VLAs, designated initializers,
  compound literals, `_Complex`, 64-bit `double`, and variadic macros.

---

## 6. Using `SECZ80.PRL` & `Z80DBG.PRL` Inside `SE.COM`

### 6.1 Plugin Configuration (`PLUGIN.CFG`)

Configure `SECZ80.PRL`, `Z80ASM.PRL`, and `Z80DBG.PRL` as 32 KB Far-RAM
plugins in `PLUGIN.CFG`:

```text
SLOT0=SECZ80.PRL,DYNAMIC
SLOT1=Z80ASM.PRL,DYNAMIC
SLOT2=Z80DBG.PRL,DYNAMIC
```

### 6.2 Build Report Modal, `[B]` Chain & `[O]` Open `.ASM`

Invoking `Ctrl+P` -> `SECZ80` compiles the open `.C` buffer into `<STEM>.ASM`
and displays the centered Build Report:

- `[B]`: Chain directly into `Z80ASM.PRL` to assemble `<STEM>.ASM` ->
  `<STEM>.COM` in one keypress.
- `[O]`: Open `<STEM>.ASM` directly in `SE.COM` (Host API `+119`).
- `[Enter]` / `[ESC]` / `[Q]`: Return to the `.C` buffer.

### 6.3 Scrollable Error Modal & Source-Level C Debugging (`Z80DBG.PRL`)

- On compile errors (up to 32 diagnostics), incomplete `.ASM` output is
  erased and the scrollable Error Modal allows `[Up]`/`[Down]` + `[Enter]`
  to jump straight to the offending source line.
- Programs compiled with `SECZ80 -G` produce `<PROG>.SYM` + `<PROG>.DBG`.
  Loading the program in `Z80DBG.PRL` unlocks C source-line stepping (`[N]`
  next C line, `[S]` step into), live `C LOCALS` frame inspection, and `[O]`
  jump back to the active C line in `SE.COM`.

### 6.4 About, Config Modals & `SECZ80.PRL` Subset

From the `SE.COM` splash screen, press `p` (Plugin Manager), highlight
`SECZ80`, toggle resident (`m`) if needed, then press `a` (About) or `c`
(Config: `[1] Target CPU Z80/Z180`, `[2] Stack Mode 0D000H/0006H`,
`[3] C Comments`, `[4] Strict I/O`, `[5] Warnings (-Wall)`). `SECZ80.PRL`
supports 16/32-bit types (`int`, `char`, `unsigned`, `short`, `long`, `_Bool`,
pointers, 1D arrays, `struct` including anonymous nested structs and
whole-struct `LDIR` assignment, `typedef`), ANSI C89 octal/hex/char escapes
(`\0`..`\377`, `\xHH`, `\a`, `\b`, `\f`, `\v`), `if`/`else`, `while`,
`do..while`, `for`, `switch`, `break`/`continue`/`return`, `-Wall` unused-local
and missing-`return` warnings, `#define`/`#ifdef`/`#asm`, and on-demand
built-ins. Use standalone `SECZ80.COM` for full C89 multi-file linking,
`LIBC.LIB`, `LIBFLOAT.LIB`, `-O2`, `__banked`/`__far`, or `-mprl`.

---

## 7. Automated Test Suites

Run the core differential suite via `make test-secz80`, or run individual
RomWBW emulator validation suites under `tests/`:

- Core & C89/C99: `test_secz80_phase{1..5}.py`, `test_secz80_bug_2_1_97.py`,
  `test_secz80_c99_lite.py`, `test_secz80_c89_argv.py`,
  `test_secz80_regressions.py`
- Standard Library & Float: `test_secz80_stdlib.py`,
  `test_secz80_phase3_float_diag.py`, `test_secz80_phase7c_libfloat.py`,
  `test_secz80_phase8b_z180_f32.py`
- Optimizer, Extensions & Self-Hosting: `test_secz80_phase4_opt.py`,
  `test_secz80_phase5_ext.py`, `test_secz80_phase6_sec.py`,
  `test_secz80_phase6_selfhost.py`, `test_secz80_phase7a_structs.py`,
  `test_secz80_phase7b_o2.py`, `test_secz80_phase8c_struct_abi.py`,
  `test_secz80_phase9a_z180_mul.py`, `test_secz80_phase9b_sec_parity.py`,
  `test_secz80_phase9c_prl.py`, `test_secz80_phase10_opt.py`,
  `test_secz80_dist.py`
- Physical RC2014 HIL: `tests/hil/test_secz80_phase{1..5}_hil.py`,
  `tests/hil/test_secz80_phase78_hil.py`, `tests/hil/test_secz80_phase9_hil.py`,
  `tests/hil/test_secz80_phase10_hil.py`

---

## 8. CP/M-80 Release Bundle & C Plugin Showcase (`make secz80-dist`)

Run `make secz80-dist` (invoking `tools/secz80/package_dist.py`) to assemble
a self-contained CP/M-80 release tree in `dist/secz80/cpm/` (46 strict
uppercase `8.3` files with native `CRLF` text files) plus a bootable sparse
RomWBW disk image at `dist/secz80/secz80_cpm.img`:

- **Native CP/M Toolchain**: All 8 `SEZ*.COM` binaries (CCP-audited, including
  native CP/M `-MPRL`/`-MOVL` plugin linking in `SEZLD.COM`), `CRT0.OBJ`,
  `CRT0_PRL.OBJ`, `LIBC.LIB`, `LIBFLOAT.LIB`, and all 21 CP/M `8.3` headers.
- **`SE.COM` & Plugins**: `SE.COM`, `PLUGIN.PRL`, `SECZ80.PRL`, `Z80ASM.PRL`,
  `Z80DBG.PRL`, prebuilt `CASEFLIP.PRL`, and preconfigured `PLUGIN.CFG`.
- **Samples & Docs**: `HELLO.C`, `F32DEMO.C`, `CASEFLIP.C` (C-authored
  `-mprl` plugin showcase), `SAMPLES.SUB`, `README.TXT`, and `MANIFEST.TXT`.
- Pass `--stage2-dir <dir>` to `package_dist.py` to package Stage 2
  self-hosted `SEZ*.COM` binaries instead of the default `zcc` binaries.
