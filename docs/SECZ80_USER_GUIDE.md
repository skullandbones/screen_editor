# SECZ80 User Guide — Standalone C Toolchain & SE.COM Plugin

Comprehensive user guide for the **SECZ80** native CP/M-80 (Z80/Z180) C89
compiler toolchain (`SECZ80.COM` + `SEZ*.COM`) and the **`SECZ80.PRL`**
in-editor 32 KB Far RAM compiler plugin for `SE.COM` / `SEC.COM`.

---

## 1. Overview

SECZ80 provides two complementary ways to write, compile, and run C programs
on CP/M 2.2, CP/M 3.0, and RomWBW (RC2014 / SC131) hardware:

1. **Standalone Multi-Pass Toolchain (`SECZ80.COM` + `SEZ*.COM`)**:
   - Full C89 core + **C99-Lite** extensions (`int`, `char`, `short`,
     `unsigned`, 32-bit `long`, `_Bool`/`bool`, `struct`, `union`, `enum`
     with trailing comma, `typedef`, pointers, function pointers, `switch`,
     `goto`, `inline`/`restrict`, `//` comments, mixed decls/stmts,
     `for (int i = 0; ...)`, `__func__`, implicit `main()` `return 0;`,
     `__fastcall`, `__naked`, `#asm`..`#endasm`).
   - Full C89 preprocessor (`SEZCPP.COM`), peephole & branch-shortening
     optimizer (`SEZOPT.COM`), 2-pass relocating Z80/Z180 assembler
     (`SEZAS.COM`), dead-code-stripping relocating linker (`SEZLD.COM`),
     library archiver (`SEZAR.COM`), modular `LIBC.LIB` (36 modules, including
     variadic `printf` and demand-loaded CP/M `argc`/`argv`),
     RomWBW `<hbios.h>` Far-RAM API, and IEEE-754 `LIBFLOAT.LIB`.
   - Dual-target: identical source builds both native CP/M `.COM` tools
     and fast Linux host cross-tools (`sezcc`, `sezcpp`, `sezcc1`,
     `sezopt`, `sezas`, `sezld`, `sezar`).
2. **In-Editor SE.COM Plugin (`SECZ80.PRL`)**:
   - Hand-crafted Z80 assembly single-pass C89-subset compiler running in a
     32 KB Far RAM bank (`+18,944 B` headroom, zero Bank 0 TPA used).
   - Compiles the active `SE.COM` document buffer straight to `.ASM`,
     supports `[O]` Open `.ASM` directly in `SE.COM` for immediate assembly
     with `Z80ASM.PRL`, and provides a scrollable Error Modal with cursor
     Jump-to-Line.

### Standalone vs. Plugin Comparison

| Capability | `SECZ80.COM` Toolchain | `SECZ80.PRL` Plugin |
|---|---|---|
| Execution | CP/M CCP prompt or Linux | Inside `SE.COM` (`Ctrl+P`) |
| Language | C89 + C99-Lite + 32-bit `long` | C89/C99-Lite (16-bit + ptrs) |
| Preproc | Full C89 (`SEZCPP.COM`) | `#define`, `#ifdef`, `#asm` |
| Linking | Multi-file + `.LIB` | Single file + built-ins |
| Output | `.COM`, `.PRL`, `.MAP` | Zilog `.ASM` (`Z80ASM.PRL`) |
| Z180 MLT | `-Z180` / `-mz180` | Config `[1] Z180 (MLT)` |
| Speed | 4-5 passes (`A:$$$.SUB`) | Single pass (~10s RC2014) |

---

## 2. Building & Deploying to CP/M

From the repository root on the Linux host:

```bash
# Build SE.COM, SEC.COM, all 21 plugins (including SECZ80.PRL),
# GIT.COM, and the complete SECZ80/SEZ* toolchain + libraries:
make all

# Or build only the SECZ80 toolchain and libraries:
make secz80

# Or build only the SE.COM plugins (including plugins/SECZ80.PRL):
make plugins

# Remove all build and toolchain artifacts:
make clean
```

### Automated Deployment via `send_binaries.py`

Normal `send_binaries.py` transfers skip the SECZ80 toolchain so standard SE
deployments stay fast. Pass `--secz80-only` (or `--secz80`) to deploy ONLY the
complete SECZ80 C toolchain in one batch:

```bash
python3 send_binaries.py --secz80-only -p /dev/ttyUSB0 -d J:
```

This transfers:
- Standalone passes: `SECZ80.COM`, `SEZCPP.COM`, `SEZCC1.COM`, `SEZOPT.COM`,
  `SEZAS.COM`, `SEZLD.COM`, `SEZAR.COM`
- In-editor plugin: `SECZ80.PRL`
- Runtime startup & archives: `CRT0.OBJ`, `LIBC.LIB`, `LIBFLOAT.LIB`
- Staged uppercase `8.3` CP/M `CRLF` headers: `STDIO.H`, `STDINT.H`,
  `STDBOOL.H`, `STDDEF.H`, `LIMITS.H`, `STRING.H`, `STDLIB.H`, `CPM.H`,
  `IO.H`, `HBIOS.H`, `FLOAT32.H`
- CP/M guide & C89 validation suite: `SEZGUIDE.TXT`, `C89TEST.C` (CRLF-staged)

To upload the curated CP/M C test and example suite (`examples/C89TEST.C` plus
the 19 programs under `examples/c/*.C`, CRLF-staged) into user area 1 (`J1:`)
while keeping `J0:` uncluttered:

```bash
python3 send_binaries.py --c-tests -p /dev/ttyUSB0 -d J:
```

Target user area defaults to `1` (`J1:`) with `--c-tests` and can be overridden
via `-u <0..15>` or drive+user notation (e.g. `-d J2:`). `send_binaries.py`
erases prior copies inside the target user area (`USER <N>` + `ERA`), invokes
`A:XM R J1:<FILE>` from `USER 0` so RomWBW resolves `A0:XM.COM`, and restores
`USER 0` upon completion or abort.

To transfer **all** CP/M-80 relevant files (core SE binaries, CP/M-80 plugins,
guides, SECZ80 toolchain, CRLF headers, C examples, and `HELLO.ASM`, excluding
ZX Spectrum Next files and `PLUGIN.CFG`) in one batch to a single destination
drive/user (default `J:`):

```bash
python3 send_binaries.py --all -p /dev/ttyUSB0 -d J:
```

### Validating C89 & `argc`/`argv` on CP/M

Compile and run the bundled `C89TEST.C` suite directly on RomWBW CP/M:

```text
J>SECZ80 -O1 -T B: -O C89TEST.COM C89TEST.C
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

On RomWBW (using RAM drive `B:` for fast temporary files):

```text
J>SECZ80 -O1 -T B: -O HELLO.COM HELLO.C
J>HELLO
Hello from SECZ80!
```

`SECZ80.COM` writes `A:$$$.SUB` and returns to CCP, which runs `SEZCC1`,
`SEZOPT`, `SEZAS`, and `SEZLD` automatically in sequence. Every pass
preserves the CP/M CCP (`SP = 0xD000`) with zero warm-boot overhead.

### Method B: Linux Host Cross-Compile (`sezcc`)

```bash
./sezcc -O1 -I tools/secz80/include -L tools/secz80/lib \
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
   `O` to open `HELLO.ASM` directly in `SE.COM`.
5. Press `Ctrl+P`, highlight `Z80ASM`, and press `Enter` to assemble
   `HELLO.ASM -> HELLO.COM` (`Errors : 0`).
6. Press `Enter`, then `Ctrl+Q` to exit `SE.COM`, and run `J>HELLO`.

---

## 4. Standalone Toolchain CLI Reference

### 4.1 `SECZ80.COM` / `sezcc` — Multi-Pass Driver

CP/M syntax:

```text
SECZ80 [options] FILE1.C [FILE2.C ...] [MOD.OBJ ...]
```

| Flag (CP/M / Linux) | Description |
|---|---|
| `-O0` / `-O1` | Disable / enable `SEZOPT` peephole & branch optimizer |
| `-CPP` | Run full C89 preprocessor (`SEZCPP`) before `SEZCC1` |
| `-D SYM` / `-D SYM=VAL` | Define preprocessor macro (implies `-CPP`) |
| `-I DRV:` / `-I dir` | Include search drive (CP/M) or directory (Linux) |
| `-T DRV:` | Temporary work drive on CP/M (recommended: `-T B:`) |
| `-Z180` / `-mz180` | Emit Z180 hardware `MLT` multiply instructions |
| `-LFLOAT` / `-lfloat` | Link IEEE-754 single-precision `LIBFLOAT.LIB` |
| `-PRL` / `-prl` | Emit CP/M 3 / `SE.COM` page-relocatable `.PRL` output |
| `-M` / `-m` | Emit `.MAP` symbol address map alongside output |
| `-E` / `-S` / `-C` | Stop after `.I` (preproc), `.ASM`, or `.OBJ` |
| `-N` | Dry run on CP/M (display queued passes without submit) |
| `-C99` / `-std=c99` | Strict C99-Lite mode (missing builtin header = error) |
| `-WERR` / `-Werror=implicit` | Treat undeclared builtin calls as hard error |
| `-WIMP` / `-Wimplicit` | Warn on undeclared builtin calls (default) |
| `-WNOIMP` / `-Wno-implicit` | Silence undeclared builtin warnings |
| `-O FILE` / `-o file` | Output filename (default: first input stem + `.COM`) |

### 4.2 Multi-File Build & Custom Library Example

Compile two C modules and link with `LIBC.LIB` on CP/M:

```text
J>SECZ80 -O1 -T B: -M -O APP.COM MAIN.C UTILS.C
```

Build and inspect a custom `.LIB` archive using `SEZAR.COM`:

```text
J>SECZ80 -O1 -C -T B: MATH.C
J>SECZ80 -O1 -C -T B: STR.C
J>SEZAR R MYLIB.LIB MATH.OBJ STR.OBJ
J>SEZAR T MYLIB.LIB
J>SEZLD -O APP.COM CRT0.OBJ MAIN.OBJ MYLIB.LIB LIBC.LIB
```

### 4.3 Full 5-Pass Build with Macros & Floating Point

```text
J>SECZ80 -O1 -T B: -CPP -D REV=4 -LFLOAT -O CALC.COM CALC.C
```

### 4.4 Direct Individual Pass Invocation

- **`SEZCPP.COM`**: `SEZCPP [-I DRV:] [-D S[=V]] [-Z180] IN.C OUT.I`
- **`SEZCC1.COM`**:
  `SEZCC1 [-Z180] [-C] [-C99] [-W0|-W1|-W2] [-T] [-I DRV:] IN.C [OUT.ASM]`
  - `-C`: Emit relocatable `.SECTION CODE` / `.GLOBAL` / `.EXTERN` assembly.
  - `-C99` / `-W2`: Error on undeclared builtin calls; `-W1`: warn (default);
    `-W0`: disable implicit builtin warnings.
  - `-T`: Use BDOS top `(0006H)` stack instead of CCP-safe `0D000H` stack.
- **`SEZOPT.COM`**: `SEZOPT IN.ASM OUT.ASM`
- **`SEZAS.COM`**: `SEZAS [-B] [-O OUT.OBJ] IN.ASM [OUT.OBJ]`
- **`SEZLD.COM`**:
  `SEZLD [-PRL] [-M] [-O OUT.COM] CRT0.OBJ MOD1.OBJ ... LIBC.LIB`
- **`SEZAR.COM`**: `SEZAR R|T|X LIB.LIB [MOD1.OBJ ...]`

---

## 5. Headers, Runtime Libraries & Extensions

### 5.1 Predefined Macros

- `__SECZ80__`: Defined as `1` by `SEZCPP` and `SEZCC1`.
- `__Z180__`: Defined as `1` when `-Z180` / `-mz180` is enabled.
- `__LINE__`, `__FILE__`: Maintained by `SEZCPP`.

### 5.2 Standard & System Headers (`tools/secz80/include/`)

- **`<stdio.h>`**: `NULL`, `EOF`, `printf(const char *fmt, ...)` (`%c`, `%s`,
  `%d`, `%i`, `%u`, `%x`, `%X`, `%p`, `%ld`, `%li`, `%lu`, `%lx`, `%lX`, `%%`,
  `-`, `0`, width), `putchar(int c)`, `puts(const char *s)`, `getchar(void)`,
  `print_int(int n)`, `print_uint(unsigned int n)`,
  `print_hex(unsigned int n)`, `print_long(long n)`,
  `print_ulong(unsigned long n)`, `print_hex32(unsigned long n)`.
- **`<stdint.h>`**: C99 fixed-width types (`int8_t`, `uint8_t`, `int16_t`,
  `uint16_t`, `int32_t`, `uint32_t`, `intptr_t`, `uintptr_t`) and standard
  min/max macros (`INT8_MIN`..`UINTPTR_MAX`).
- **`<stdbool.h>`**: C99 boolean macros (`bool` -> `_Bool`, `true`, `false`,
  `__bool_true_false_are_defined`).
- **`<stddef.h>`**: `size_t`, `ptrdiff_t`, `NULL`, `offsetof(st, m)`.
- **`<limits.h>`**: `CHAR_BIT`, `SCHAR_*`, `UCHAR_MAX`, `CHAR_*`, `SHRT_*`,
  `USHRT_MAX`, `INT_*`, `UINT_MAX`, `LONG_*`, `ULONG_MAX`.
- **`<string.h>`**: `strlen`, `strcpy`, `strcmp`, `memcpy`, `memset`,
  `memcmp`.
- **`<stdlib.h>`**: `abs(int n)`, `atoi(const char *s)`.
- **`<cpm.h>`**: `bdos(int fn, unsigned int de)`, `bdos_a(int fn, int de)`,
  `cpm_version(void)`, `cpm_exit(void)`.
- **`<io.h>`**: `inp(unsigned int port)`, `outp(unsigned int port, int val)`.
- **`<hbios.h>`** (RomWBW 512 KB banked memory & HBIOS services):
  - `hb_present(void)`, `hb_ver(void)`, `hb_meminfo(void)`,
    `hb_curbank(void)`, `hb_appbanks(void)`, `hb_timer(void)`.
  - `hb_peek(unsigned int bank, unsigned int addr)`
  - `hb_poke(unsigned int bank, unsigned int addr, int val)`
  - `hb_bnkcpy(unsigned int dst_bnk, unsigned int dst_addr,
    unsigned int src_bnk, unsigned int src_addr, unsigned int len)`
  - Helper macros: `HB_VER_MAJ(v)`, `HB_VER_MIN(v)`, `HB_RAM_BANKS(m)`,
    `HB_APP_FIRST(a)`, `HB_APP_COUNT(a)`.
- **`<float32.h>`** (requires `-LFLOAT` / `-lfloat`):
  - Type: `f32_t` (IEEE-754 single-precision stored in 32-bit `unsigned long`).
  - Constants: `F32_ZERO`, `F32_ONE`, `F32_TWO`, `F32_PI`.
  - Functions: `f32_from_int`, `f32_to_int`, `f32_add`, `f32_sub`,
    `f32_mul`, `f32_div`, `f32_sqrt`, `f32_cmp`, `f32_print(x, decimals)`.

### 5.3 Z80 Language Extensions

- **`__fastcall`**: Passes a single 16-bit argument in `HL` (no stack push).
- **`__naked`**: Omits function prologue/epilogue for raw Z80 assembly stubs.
- **Inline assembly**:
  ```c
  #asm
      DI
      HALT
  #endasm
  ```

### 5.4 C99-Lite Language Extensions & Missing-Header Diagnostics

- **Standard C99 headers**: `<stdint.h>`, `<stdbool.h>`, `<stddef.h>`, and
  `<limits.h>` are provided alongside `<stdio.h>` (which defines `NULL`/`EOF`).
- **Missing-header diagnostics**:
  - Calling non-builtin library functions such as `printf()` without
    `#include <stdio.h>` is always a compile error (`Error: undef fn: printf`).
  - Calling built-in functions (`puts`, `putchar`, `getchar`, `bdos`, `inp`,
    `outp`, `print_*`) without their header emits `Warning: implicit decl` by
    default (`-Wimplicit`), becomes a hard error under `-std=c99` / `-C99` or
    `-Werror=implicit` / `-WERR`, and can be silenced with `-Wno-implicit` /
    `-WNOIMP`.
- **`_Bool` / `bool` normalization**: Converting any non-zero 8/16/32-bit
  value to `_Bool` normalizes it to `1` (`0` remains `0`).
- **Loop-scoped declarations**: `for (int i = 0; i < n; i++)` scopes loop
  variables to the `for` statement and cleans up stack frames on exit/`break`.
- **Mixed declarations & statements**: Local variable declarations may appear
  anywhere inside `{ ... }` compound blocks.
- **Additional C99-Lite syntax**: `//` single-line comments, trailing comma in
  `enum { A, B, };`, `inline` and `restrict` qualifiers, `__func__` predefined
  string identifier (with `sizeof(__func__)`), and implicit `return 0;` at the
  closing brace of `main()`.
- **Explicitly out of scope**: 64-bit `long long`, VLAs, designated
  initializers, compound literals, `_Complex`, 64-bit `double`, and variadic
  macros remain outside the 8-bit Z80 CCP budget.

---

## 6. Using `SECZ80.PRL` Inside `SE.COM`

### 6.1 Plugin Configuration (`PLUGIN.CFG`)

`SECZ80.PRL` is a 32 KB Far RAM plugin (`Caps: 0x00FA`). Configure it as
`DYNAMIC` alongside `Z80ASM.PRL` in `PLUGIN.CFG` on the working drive:

```text
SLOT0=SECZ80.PRL,DYNAMIC
SLOT1=Z80ASM.PRL,DYNAMIC
```

### 6.2 Build Report Modal & `[O]` Open `.ASM`

Invoking `Ctrl+P` -> `SECZ80` compiles the current editor buffer into
`<STEM>.ASM` on the active drive and displays the centered Build Report:

- `[Enter]` / `[ESC]` / `[Q]`: Return to the `.C` source file in `SE.COM`.
- `[O]`: Open the freshly generated `<STEM>.ASM` directly in `SE.COM` via
  Host API `+119`, ready for immediate `Ctrl+P` -> `Z80ASM` assembly into
  `<STEM>.COM`.

### 6.3 Scrollable Error Modal & Jump-to-Line

If compilation encounters errors (up to 32 diagnostics recorded):

- Incomplete `.ASM` output is automatically erased so stale code cannot be
  assembled by mistake.
- The `SECZ80 C COMPILER - N ERROR(S)` modal lists `Line NNNN: <message>`.
- Use `[Up]`/`[Down]` (or `k`/`j`) to select an error and press `[Enter]`
  to jump the `SE.COM` cursor straight to the offending line.

### 6.4 About & Config Modals (Plugin Manager)

From the `SE.COM` splash screen, press `p` to open the Plugin Manager:

1. Highlight `SECZ80`. If loaded as `DYNAMIC`, press `m` once to toggle it
   into resident `FAR (32KB)` mode so `About` and `Config` actions are
   available.
2. Press `a` to open `ABOUT SECZ80.PRL`.
3. Press `c` to open `SECZ80 COMPILER CONFIGURATION`:
   - `[1] Target CPU`: `Z80 (Generic)` or `Z180 (MLT)`
   - `[2] Stack Mode`: `CCP Safe (0D000H)` or `BDOS Top (0006H)`
   - `[3] C Comments`: `OFF` or `ON (Source Lines)`
   - `[4] Strict I/O`: `OFF` or `ON (Require <stdio.h>)` — when `ON`, calling
     `printf`, `puts`, `putchar`, `getchar`, or `print_*` without
     `#include <stdio.h>` reports `Missing #include <stdio.h>` in the Error
     Modal.

### 6.5 `SECZ80.PRL` Supported Subset & Limits

- **Types**: `int`, `char`, `unsigned`, `signed`, `short`, `void`, `_Bool`,
  `bool`, `int8_t`, `uint8_t`, `int16_t`, `uint16_t`, `size_t`, `const`,
  `volatile`, `inline`, `restrict`, pointers (`*`), 1D global/local arrays
  (`arr[N]`), string & character literals.
- **Control flow**: `if`/`else`, `while`, `for` (including C99
  `for (int i = 0; ...)` loop-scoped declarations), mixed declarations and
  statements in blocks, `break`, `continue`, `return`, implicit `return 0;`
  at end of `main()`, recursive function calls.
- **Operators**: `+`, `-`, `*`, `/`, `%`, `&`, `|`, `^`, `~`, `!`, `<<`,
  `>>`, `&&`, `||`, `?:`, `==`, `!=`, `<`, `<=`, `>`, `>=`, `++`, `--`, `=`,
  `+=`, `-=`, unary `-`, `*`, `&`.
- **Preprocessor**: `#define NAME VALUE`, `#include <stdio.h>` /
  `<stdbool.h>` / `<stddef.h>` (tracks `<stdio.h>` for Strict I/O and defines
  `NULL`, `true`, `false`), `#ifdef`, `#ifndef`, `#else`, `#endif`,
  `#asm`..`#endasm`, `//` and `/* ... */` comments.
- **Built-ins (emitted on demand)**: `putchar`, `puts`, `getchar`,
  `print_int`, `print_uint`, `print_hex`, `bdos`, `inp`, `outp`.
- **Far RAM table capacities**: 64 global/function symbols, 24 locals per
  function, 32 macros, 32 string literals (1,024 B pool), 32 diagnostics.
- For programs needing `struct`/`union`, 32-bit `long`, `switch`,
  `#include`, multi-file linking, or `LIBFLOAT.LIB`, compile from the CP/M
  prompt with standalone `SECZ80.COM`.

---

## 7. Automated Test Suites

Run all 5 RomWBW emulator suites from the repository root:

```bash
make test-secz80
```

Individual emulator and physical RC2014 HIL suites:

- Emulator: `tests/test_secz80_phase{1..5}.py`, `tests/test_secz80_c99_lite.py`
- Physical RC2014 HIL: `tests/hil/test_secz80_phase{1..5}_hil.py`
