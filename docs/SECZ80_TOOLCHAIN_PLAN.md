# SECZ80 Toolchain Evolution Plan — Hi-Tech C Parity & Beyond

Phased engineering plan for advancing the **SECZ80** native CP/M-80 (Z80/Z180)
and Linux cross-compilation C toolchain (`tools/secz80/` and `SECZ80.PRL`) to
match vintage Hi-Tech C v3.09 and surpass modern Z80 C toolchains (`z88dk`,
`SDCC`, and modern Hi-Tech rebuilds) on RomWBW RC2014 / SC131 and ZX Spectrum
Next hardware.

---

## 1. Current Baseline & Bottlenecks

### 1.1 Measured Binary Footprint (CP/M CCP Boundary = `0xD000`)

#### Pre-Phase 1 Historical Baseline
| Binary / Archive | On-Disk Size | BSS Size | Runtime Top | CCP Headroom |
|---|---:|---:|---:|---:|
| `SECZ80.COM` (Driver) | 7,863 B | — | < 0xD000 | Ample |
| `SEZCPP.COM` (Preproc) | 17,883 B | — | < 0xD000 | Ample |
| `SEZCC1.COM` (C Frontend) | 44,761 B | 7,708 B | `0xCDF5` | **+523 B** |
| `SEZOPT.COM` (Optimizer) | 11,825 B | 37,762 B | `0xC2B3` | +3,405 B |
| `SEZAS.COM` (Assembler) | 19,846 B | 26,090 B | `0xB470` | +7,056 B |
| `SEZLD.COM` (Linker) | 10,479 B | 40,986 B | `0xCA09` | +1,527 B |
| `SEZAR.COM` (Archiver) | 5,906 B | — | < 0xD000 | Ample |
| `LIBC.LIB` (36 modules) | 8,386 B | — | — | Demand-linked |
| `LIBFLOAT.LIB` (IEEE-754) | 9,863 B | — | — | Demand-linked |
| `SECZ80.PRL` (SE Plugin) | 16,866 B | 5,376 B | Far 32 KB | +15,902 B |

#### Post-Phase 9 Shipped Footprint (`make secz80`, `sccz80` / Self-Hosted S2)
| Binary / Archive | On-Disk (`zcc`) | `zcc` CCP Headroom | Stage 2 Headroom |
|---|---:|---:|---:|
| `SECZ80.COM` (Driver) | 8,947 B | +36,190 B | +36,126 B |
| `SEZCPP.COM` (Preproc) | 19,457 B | +12,934 B | +12,287 B |
| `SEZP1.COM` (Pass 1 FE) | 44,051 B | +930 B | +1,049 B |
| `SEZCG.COM` (Pass 2 CG) | 48,732 B | +1,371 B | +1,362 B |
| `SEZOPT.COM` (`-O1/-O2`) | 39,710 B | +859 B | +3,157 B |
| `SEZAS.COM` (Assembler) | 26,354 B | +2,532 B | +1,304 B |
| `SEZLD.COM` (Linker) | 19,817 B | +9,048 B | +7,696 B |
| `SEZAR.COM` (Archiver) | 6,268 B | +46,037 B | +46,075 B |
| `LIBC.LIB` (92 modules) | 39,112 B | — | Demand-linked |
| `LIBFLOAT.LIB` (18 mods) | 23,856 B | — | Z80+Z180 ASM |
| `SECZ80.PRL` (SE Plugin) | 27,568 B | Far 32 KB | +8,491 B |

### 1.2 Primary Constraints

1. **`SEZCC1.COM` TPA Ceiling**: With `+523 B` of CCP/stack headroom and only
   `39 B` before the next 256-byte page alignment cliff, adding substantial
   C89/C99 features or register allocation directly into monolithic
   `SEZCC1.COM` risks CCP/stack overflow unless compiler architecture is
   restructured first.
2. **Standard Library Coverage**: `LIBC.LIB` currently provides minimal console
   I/O (`stdio.h`), `abs`/`atoi` (`stdlib.h`), and 6 memory/string routines
   (`string.h`). Porting real CP/M or portable C programs is blocked by missing
   buffered `FILE *` I/O, heap management, `<ctype.h>`, and `<stdarg.h>`.
3. **Code Density & Runtime Speed**: Pure stack-machine expression evaluation
   and unoptimized call sequences trail Hi-Tech C v3.09 (`CGEN`/`OPTIM`) and
   modern `SDCC`/`z88dk` by roughly 25–40% in size and speed on arithmetic and
   pointer-heavy loops.
4. **Open Defect**: `Bug 2.1.97` (`TODO.md`) tracks missing global/static array
   brace initializers and general `sizeof(expr)` support in `SEZCC1`.

---

## 2. Comparison Matrix: SECZ80 vs. Vintage & Modern Toolchains

| Capability | Hi-Tech v3.09 | `z88dk`/`SDCC` | SECZ80 (Phase 8) | Status |
|---|---|---|---|---|
| Native CP/M compilation | Yes | Cross-only | Yes (CCP-safe) | Done |
| Dual Linux cross-tools | No | Yes | Yes (`sez*`) | Done |
| C99-Lite syntax | No (K&R/C89) | Partial/C99 | Yes | Done |
| Global array/struct `{}` init | Yes | Yes | Yes (`SEZP1`) | Phase 1 |
| General `sizeof(expr)` | Yes | Yes | Yes (`SEZP1`) | Phase 1 |
| Buffered `FILE *` `<stdio.h>` | Yes | Yes | Yes (90 mods) | Phase 2 |
| `malloc`/`free`/`qsort` | Yes | Yes | Yes (`LIBC`) | Phase 2 |
| `<ctype.h>`, `<stdarg.h>` | Yes | Yes | Yes (`LIBC`) | Phase 2 |
| Native `float` + `-Wall` | Yes / No | Yes / Yes | Yes (auto-link) | Phase 3 |
| Register locals & leaf elision | Yes | Yes | Yes (`BC`/`IY`) | Phase 4 |
| Switch jump tables & TCO | Yes | Yes | Yes (`SEZOPT`) | Phase 4 |
| Per-function linker GC | No (per-obj) | Partial | Yes (`SEZLD`) | Phase 4 |
| Source-level C debug on CP/M | No | No | Yes (`Z80DBG`) | Phase 5 |
| First-class `__banked`/`__far` | No | Manual | Yes (RomWBW) | Phase 5 |
| Direct `-mprl` SE plugin build | No | No | Yes (`SEZLD`) | Phase 5 |
| Self-hosting `SEC.COM`/tools | Yes | N/A | Yes (3-stage) | Phase 6 |
| Whole-struct assign & nested | Yes | Yes | Yes (`LDIR`) | Phase 7A |
| Dedicated `-O2` speed mode | `-O` | `-O3` | Beats Hi-Tech | Phase 7B |
| Hand-tuned Z80 ASM `LIBFLOAT` | Yes | Yes | Bit-exact IEEE | Phase 7C |
| Z180 `MLT` float multiply | No | Partial | `2.64x` (`-Z180`) | Phase 8B |
| Struct pass/return by value | Yes | Yes | Full C89 ABI | Phase 8C |
| Z180 `MLT` 16/32b int multiply | No | Partial | `5.87x`/`8.34x` | Phase 9A |

---

## 3. Phased Implementation Plan

### Phase 1 — Break `SEZCC1` TPA Wall & Close C89 (`Bug 2.1.97`) [DONE]

**Goal**: Eliminate the `+523 B` headroom bottleneck in `SEZCC1.COM` so every
subsequent compiler feature has safe headroom (`>= 4 KB` free below `0xD000`),
and close the sole remaining open C89 defect.

**Architectural Options for `SEZCC1` Headroom**:
- *Option 1A — Two-Pass Split (`SEZP1.COM` + `SEZCG.COM`)*: Mirrors Hi-Tech C
  (`P1` parser/type-checker → compact binary IR `.IR` file → `CGEN` Z80 code
  generator). Works on *every* 64 KB CP/M 2.2 system without requiring Far RAM,
  and immediately opens up >15 KB of headroom in each pass.
- *Option 1B — RomWBW Far-RAM Arena*: Keeps single `SEZCC1.COM` executable but
  stores symbol, type, struct-field, and initializer tables in HBIOS Far RAM
  banks via `SYSBNKCPY`, reclaiming ~6–7 KB of BSS. Does not help non-banked
  64 KB CP/M systems.
- *Recommended Strategy*: **Option 1A (`SEZP1` + `SEZCG`)** for universal CP/M
  compatibility and clean IR separation (which also enables Phase 4 IR
  optimizations), with optional Far-RAM symbol spilling on RomWBW for very large
  translation units.

**Concrete Deliverables**:
1. Add `#pragma output CLIB_EXIT_STACK_SIZE = 0` to `SEZ*.COM` tools where
   `atexit()` is unused, immediately reclaiming 64 B of runtime stack per tool
   and enforcing `check_ccp.py` `>= 256 B` external stack clearance across all
   7 `SEZ*.COM` binaries.
2. Refactor `tools/secz80/src/` (`cz80_stmt.c`, `cz80_expr.c`, `cz80_emit.c`)
   into `SEZP1` (front-end + typed AST/IR emitter) and `SEZCG` (Z80/Z180 code
   generator), wired cleanly in `cz80_drv.c` (`A:$$$.SUB` on CP/M, direct exec
   on Linux).
3. **Fix Bug 2.1.97**:
   - Stream global/static array and struct brace initializers (`int a[] = {}`,
     nested `{ { ... } }`, zero-padded partial initializers, `char s[] = "..."`)
     directly into `.DATA` (`DB`/`DW`/`DD`).
   - Implement full `sizeof(expr)` and `sizeof expr` using type evaluation
     without emitting runtime code.
4. Add missing ANSI C89 constructs: function-local `static` variables,
   multi-dimensional arrays (`a[R][C]`), `struct` bitfields, and nested
   `typedef` declarators.

**Verification & Exit Gate**:
- `check_ccp.py` PASS with `>= 4,096 B` headroom on both `SEZP1.COM` and
  `SEZCG.COM`.
- New `tests/test_secz80_bug_2_1_97.py` + existing `test_secz80_phase{1..5}.py`,
  `test_secz80_c99_lite.py`, and `test_secz80_regressions.py` all 100% PASS on
  both Linux host (`sezcc`) and RomWBW RC2014 emulator.

---

### Phase 2 — Hi-Tech-Grade Standard Library (`LIBC` / `LIBFLOAT`) [DONE]

**Goal**: Make real vintage CP/M C programs and portable ANSI C89 utilities
compile and run unmodified with `SECZ80`.

**Concrete Deliverables**:
1. **Low-Level CP/M File Layer (`<fcntl.h>`, `<unistd.h>`)**:
   - File descriptor table (`MAX_OPEN_FILES = 8`, `0/1/2` bound to CON:,
     `3..7` bound to CP/M 36-byte FCB + 128-byte DMA buffer).
   - `open`, `creat`, `close`, `read`, `write`, `lseek`, `unlink`, `rename`
     using BDOS 15/16/19/22/23/33/34/35 (zero ghost extents on 16 KB/32 KB
     boundaries via random-record write).
2. **Buffered `<stdio.h>`**:
   - `FILE` pool (`stdin`, `stdout`, `stderr`, plus demand-linked file streams).
   - `fopen` (`"r"`, `"w"`, `"a"`, `"rb"`, `"wb"`, `"r+"`), `fclose`, `fflush`,
     `fread`, `fwrite`, `fgetc`, `fputc`, `ungetc`, `fgets`, `fputs`, `fseek`,
     `ftell`, `rewind`, `feof`, `ferror`, `clearerr`, `remove`, `rename`.
   - Shared formatter core driving `printf`, `fprintf`, `sprintf`, `snprintf`,
     `vprintf`, `vfprintf`, `vsprintf`, `vsnprintf`, plus `sscanf`/`fscanf`.
3. **Heap & Core Utilities (`<stdlib.h>`)**:
   - Free-list allocator (`sbrk` from `_BSS_END` upward with safety guard below
     active `SP` by 512 B): `malloc`, `calloc`, `realloc`, `free`.
   - `exit`, `atexit`, `abort`, `qsort`, `bsearch`, `strtol`, `strtoul`, `atol`,
     `rand`, `srand`, `itoa`, `utoa`, `ltoa`.
4. **Strings, Character Classification & Control (`<string.h>`, `<ctype.h>`,
   `<stdarg.h>`, `<setjmp.h>`, `<errno.h>`)**:
   - Hand-tuned Z80 assembly modules (one function per `.OBJ` for strict
     demand linking in `LIBC.LIB`): `strncpy`, `strcat`, `strncat`, `strncmp`,
     `strchr`, `strrchr`, `strstr`, `strtok`, `memmove`, `memchr`.
   - Compact 128-byte lookup table for `<ctype.h>`.
   - Compiler-matched `<stdarg.h>` macros (`va_list`, `va_start`, `va_arg`,
     `va_end`) and Z80 `setjmp`/`longjmp` saving `SP`, `IX`, `IY`, `BC`, and
     return address.
5. **Math Extension (`<math.h>` / `LIBFLOAT.LIB`)**:
   - Range-reduced Chebyshev / Taylor implementations of `sin`, `cos`, `tan`,
     `atan`, `atan2`, `exp`, `log`, `log10`, `pow`, `fabs`, `floor`, `ceil`,
     `fmod`, and `%f` support in an opt-in `printf_float` link variant so
     integer-only programs pay zero code-size penalty.

**Verification & Exit Gate**:
- Every new function lives in its own `.OBJ` member in `LIBC.LIB` so `HELLO.COM`
  size does not regress.
- Automated RomWBW emulator suite `tests/test_secz80_stdlib.py` verifying file
  create/write/seek/read/rename/remove, heap stress (`malloc`/`free` coalescing
  & OOM return `NULL`), `qsort`, `setjmp`/`longjmp`, `va_list`, and `<math.h>`
  accuracy.

---

### Phase 3 — Native `float` / `double` & Modern Diagnostics [DONE]

**Goal**: Match Hi-Tech C v3.09's seamless floating-point compilation while
exceeding it with modern compiler warnings.

**Concrete Deliverables**:
1. **Native `float` Type (`SEZP1` + `SEZCG`)**:
   - Parse `float` and `double` (aliased to 32-bit IEEE-754 single precision,
     matching Hi-Tech C's compact CP/M default), floating-point literals
     (`1.5`, `1e-3f`), implicit `int`/`long` ↔ `float` promotions, and unary/
     binary/comparison operators lowered directly to `LIBFLOAT.LIB` calls.
   - Auto-link `LIBFLOAT.LIB` in `SECZ80.COM` whenever float symbols are
     referenced (no manual `-lfloat` flag required).
2. **Modern Compiler Diagnostics (`-Wall`, `-Werror`, `-fsyntax-only`)**:
   - Track exact file/line/column across `#include` chains in `SEZCPP` (`#line`
     directives).
   - Emit structured warnings: unused locals/parameters, implicit narrowing
     (`long` → `char`), missing non-`void` `return`, uninitialized local reads,
     incompatible pointer types, and `printf` format-specifier mismatches.
   - Export diagnostics in a format consumable by `SE.COM` Error Modals.

**Verification & Exit Gate**:
- Standard ANSI C floating-point benchmarks (e.g., Whetstone / trig table
  generator) compile unmodified with `SECZ80` and match host `gcc` output
  within IEEE-754 single-precision ULP tolerances.
- Negative diagnostic test suite verifying `-Wall` / `-Werror` precision.

---

### Phase 4 — Register Codegen, Optimizer & LTO Linker [DONE]

**Goal**: Match or exceed vintage Hi-Tech C v3.09 (`OPTIM`) and approach modern
`SDCC`/`z88dk` code density and Z80/Z180 runtime performance.

**Concrete Deliverables**:
1. **Calling Convention & Register Allocation (`SEZCG`)**:
   - Allocate up to 1–2 hot `register` / loop-counter locals in `BC` (and `IY`
     when not reserved by HBIOS) across basic blocks.
   - Leaf-function frame elision: skip `IX` frame setup when a function has no
     stack locals or nested calls.
   - Support `__fastcall` (single arg in `HL` / `DEHL`) and `__callee`
     (callee cleans stack) across `LIBC.LIB` hot routines.
   - True 8-bit expression paths (`A`/`E`/`L`) for `uint8_t`/`char`/`bool`
     operations to avoid 16-bit promotion overhead.
2. **Intermediate & Peephole Optimizations (`SEZOPT`)**:
   - Strength reduction: power-of-two `*`/`/`/`%` → shifts/masks; small constant
     multiplies (`*3`, `*5`, `*6`, `*10`, `*128`) → shift-and-add chains.
   - Dense `switch` jump-table emission (`>= 4` dense cases) instead of linear
     `CP`/`SBC HL,DE` cascades.
   - Tail-call optimization (`CALL fn; ...; RET` → `JP fn`), dead-store and
     redundant `PUSH HL / POP DE` elimination, and common-tail cross-jumping.
   - Z180 mode (`-Z180`): leverage `MLT`, `TST`, `OTIM`, and `IN0`/`OUT0`
     beyond 16-bit multiply.
3. **Section-Level Linker Garbage Collection (`SEZAS` + `SEZLD`)**:
   - Allow per-function sub-sections in `.OBJ` format so `SEZLD` strips
     unreferenced helper functions inside multi-function source files
     (`--gc-sections`).
   - Emit sorted `.MAP` size breakdown per symbol and per section.

**Verification & Exit Gate**:
- Track binary size and Z80 T-state / wall-clock benchmark suite
  (`Dhrystone`, `Sieve`, `C89TEST.C`, `SEC.COM` modules) before vs. after
  Phase 4, targeting `>= 20%` code-size reduction and `>= 30%` speedup over
  Phase 1 baseline, with side-by-side comparison against Hi-Tech C v3.09 and
  `z88dk` `sccz80`.

---

### Phase 5 — Far-RAM Banking, C Debugging & Native `-mprl` Plugins [DONE]

**Goal**: Leverage `SE.COM`, RomWBW Far RAM, and `Z80DBG.PRL` to deliver an
integrated native Z80 C development environment unavailable elsewhere.

**Concrete Deliverables**:
1. **First-Class Far-RAM Banking in C (`__banked`, `__far`)**:
   - `__banked` function qualifier: `SEZLD` assigns banked functions into
     32 KB RomWBW Far RAM banks (or ZX Next 8 KB pages) and auto-generates
     compact Bank-0 call stubs invoking HBIOS `HB_BNKCALL` (`0xFFF9`).
   - `__far` pointer qualifier: transparent read/write via `SYSBNKCPY`
     (`0xF4`/`0xF5`) so C applications can address up to 448 KB of RomWBW RAM
     without hand-written bank trampolines.
2. **On-Hardware Source-Level C Debugging (`SEZLD` → `Z80DBG.PRL` → `SE.COM`)**:
   - Emit compact `<PROG>.DBG` metadata alongside `<PROG>.SYM`: PC-to-`(file,
     line)` table plus function frame local/parameter `(name, type, IX-offset)`
     descriptors.
   - Extend `Z80DBG.PRL` to support C-line stepping (`[N]` next C line, `[S]`
     step into C call), C variable watch inspection, and one-key jump back to
     the active C line in `SE.COM`.
3. **Native SE Plugin Build Target (`-mprl` / `-movl`)**:
   - Add `-mprl` / `-movl` output modes to `SEZLD` (generating page-relocation
     bitmaps and SE 256-byte plugin ABI headers directly), allowing `SE.COM`
     plugins to be written and compiled in C natively on CP/M.
4. **Upgraded In-Editor `SECZ80.PRL` Sync**:
   - Backport high-value ergonomics (`struct`, `switch`, `typedef`, `long`,
     and `-Wall` warnings) into `SECZ80.PRL` (which still has `+15,902 B` of
     32 KB Far RAM headroom) and add optional one-key `[B]` Build+Assemble
     chaining (`SECZ80.PRL` → `Z80ASM.PRL`) inside `SE.COM`.

**Verification & Exit Gate**:
- RomWBW emulator + physical RC2014 HIL tests covering:
  - A >64 KB multi-bank C program using `__banked` / `__far`.
  - Live C source-line stepping and variable inspection in `Z80DBG.PRL`.
  - A native C-authored `.PRL` plugin built with `SECZ80 -mprl` and executed
    inside `SE.COM`.

---

### Phase 6 — Self-Hosting (`SEC.COM` & `SECZ80` Toolchain) [DONE]

**Goal**: Prove production-grade compiler correctness and code density by
compiling real, large project codebases with `SECZ80` itself.

**Concrete Deliverables**:
1. **Compile `SEC.COM` with `SECZ80` (Phase 6.1 — Done)**:
   - Target `make sec-secz80` (`tools/secz80/build_sec_secz80.py`) produces a
     CCP-safe `SECCZ.COM` (`50,653 B`, Far-RAM trampolines `>= 0x8000`)
     verified by `tests/test_secz80_phase6_sec.py` (splash, HBIOS paging,
     edit/Help/Goto/Find/Save, CLI reload, live `ROT13.PRL` execution).
2. **Full 3-Stage Self-Hosting Bootstrap (Phase 6.2 — Done)**:
   - `tools/secz80/bootstrap_secz80.py` and
     `tests/test_secz80_phase6_selfhost.py` cross-compile all 8 CP/M binaries
     (`SEZAR`, `SECZ80`, `SEZCPP`, `SEZAS`, `SEZLD`, `SEZOPT`, `SEZP1`,
     `SEZCG`) into Stage 1, rebuild all 8 natively on RomWBW CP/M into
     Stage 2, rebuild all 8 again with Stage 2 into Stage 3, and assert
     **100% SHA-256 byte-for-byte Stage 2 == Stage 3 reproducibility** with
     all 8 tools exceeding `+1,000 B` stack headroom (`>= +512 B` gate on
     `SEZP1.COM`, `>= +256 B` gate on all other tools).

---

### Phase 7 — Performance & ANSI C89 Completeness [DONE]

**Goal**: Close remaining ANSI C89 struct gaps (unmodified Dhrystone 2.1) and
beat Modern Hi-Tech C v3.09 (`-O`) across both integer and floating-point Z80
benchmarks while keeping `-O1`/`-Os` compact for CP/M self-hosting.

**Concrete Deliverables**:
1. **Phase 7A — Whole-Struct Assignment & Nested/Anonymous Structs**:
   - Added `IR_STRUCT_COPY` (`LDIR` emission in `SEZCG` with BC-spill safety),
     compact `FieldDef.owner` flat table (`MAX_STRUCTS = 16`, `MAX_FIELDS = 48`)
     supporting arbitrary inline named and multi-level anonymous nested
     `struct`/`union` declarations, chained `a = b = c`, `(a = b).x`, ternary
     struct rvalues, and local struct copy-initialization.
   - Verified by `tests/test_secz80_phase7a_structs.py` (100% native parity).
2. **Phase 7B — Dedicated `-O2` Speed Mode & 8-Bit `__cz_mul16` Fast Path**:
   - Added 8-bit `DJNZ` fast path (`__cz_mul8`, 46 B total) to
     `tools/secz80/lib/rt_mul16.asm`.
   - Refactored `czopt_main.c` (`+1,107 B` `zcc` / `+3,340 B` Stage 2 CCP
     headroom) and added `-O2` passes (preserving bit-identical `-O1`/`-Os`):
     inline `(IX+d)` local loads/stores, inline `__cz_scmp_k` + single-branch
     signed `<=`/`>`, `LD (HL), imm8` / `LD (IY+0..1), imm16`,
     `PUSH BC / CALL <rt> / POP BC`, array-base fold, and `for`-loop step-block
     rotation. Wired `-O2`/`-Os` in `cz80_drv.c`.
   - Verified by `tests/test_secz80_phase7b_o2.py` (100% native parity).
3. **Phase 7C — Hand-Tuned Z80/Z180 Assembly `LIBFLOAT.LIB` Core**:
   - Rewrote `f32_add`/`f32_sub` (`494 B`), `f32_mul` (`388 B`, power-of-2 &
     zero-byte fast paths), `f32_div` (`370 B`), `f32_sqrt` (`304 B`, exact
     25-bit digit-by-digit binary sqrt), `f32_cmp` (`84 B`), and `f32_conv`
     (`231 B`) in strictly Z80/Z180-portable assembly with IEEE-754
     round-to-nearest-even (`1,871 B` total vs. `~5,700 B` prior C).
   - Verified by `tests/test_secz80_phase7c_libfloat.py` (64/64 bit-exact
     hex checks vs. `gcc -lm`, 100% native parity) and
     `tests/test_secz80_phase3_float_diag.py` (Whetstone + trig tables).

#### Measured Exact 7.3728 MHz RomWBW Benchmarks (Runtime & Binary Size)

Measured wall-clock `START -> END` runtime on RomWBW RC2014 at exact 7.3728 MHz
(`rc2014` without `-f`) with verified identical checksums:

| Bench | CZ `-O1` | **CZ P7 `-O2`** | Hi-Tech `-O` | `sccz80` `-O3` | vs. HT |
|---|---:|---:|---:|---:|---|
| `sieve` | 39.227s | **12.842s** | 16.964s | 28.042s | 24% faster |
| `matmul` | 5.714s | **2.897s** | 4.217s | 3.627s | 31% faster |
| `ctrl` | 6.696s | **5.317s** | 12.140s | 5.865s | 56% faster |
| `dhry` | 9.973s | **6.013s** | 8.293s | 7.355s | 28% faster |
| `dhry_unmod` | — | **6.007s** | 8.293s | 7.355s | 28% faster |
| `f32` | 24.056s | **1.261s** | 2.082s | 0.902s | 39% faster |
| **Total (5)** | 85.666s | **28.330s** | 43.696s | 45.791s | 35% faster |

| Bench | CZ `-O1` | **CZ P7 `-O2`** | Hi-Tech | `sccz80` | vs. HT |
|---|---:|---:|---:|---:|---|
| `sieve` | 2,194 | **2,070** | 8,820 | 15,751 | 4.3x smaller |
| `matmul` | 2,593 | **2,528** | 9,292 | 9,455 | 3.7x smaller |
| `ctrl` | 3,524 | **3,499** | 10,029 | 9,123 | 2.9x smaller |
| `dhry` | 3,787 | **3,946** | 10,387 | 14,364 | 2.6x smaller |
| `dhry_unmod` | — | **3,927** | 10,387 | 14,364 | 2.6x smaller |
| `f32` | 7,002 | **4,887** | 12,821 | 10,669 | 2.6x smaller |

---

### Phase 8 — Headroom Reclamation, Z180 Float `MLT` & Struct Value ABI [DONE]

**Goal**: Reclaim comfortable CCP headroom in `SEZCG.COM`, accelerate `-Z180`
floating-point multiplication with hardware `MLT`, and complete ANSI C89
aggregate value semantics (struct/union pass-by-value and return-by-value).

**Concrete Deliverables**:
1. **Phase 8A — `SEZCG.COM` Table-Driven IR Decoder**:
   - Replaced duplicated 50-case `skip_ir_op()` and `buffer_one_op()` switches
     in `tools/secz80/src/czcg_main.c` with a compact 75-byte `s_ir_fmt[0x4B]`
     payload format table.
   - Reclaimed `+1,239 B` on `zcc` `SEZCG.COM` (`+396 B -> +1,635 B`) and
     `+791 B` on Stage 2 `SEZCG.COM` (`+1,009 B -> +1,800 B`), maintaining
     `+1,524 B` (`zcc`) / `+1,551 B` (Stage 2) even after Phases 8B and 8C.
2. **Phase 8B — `-Z180` Hardware `MLT` IEEE-754 Multiply (`f32_mul_z180`)**:
   - Added `tools/secz80/libfloat/f32_mulz.c` (`434 B` code, `10 B` BSS) using
     9 hardware `MLT` instructions with exact guard/round/sticky tracking and
     IEEE-754 round-to-nearest-even parity against `f32_mul`.
   - Dispatched float `*` in `SEZCG` to `_f32_mul_z180` (`RT3_FMULZ`) when
     `IR_FLG_Z180` is set and `_f32_mul` otherwise (zero Z180 opcodes ever
     linked into pure Z80 programs via demand-linked `LIBFLOAT.LIB`, 18 mods).
   - Measured cycle-accurate Z180 T-states (`z88dk-ticks -mz180`, steady-state
     `pi * e` minus call/loop baseline):
     - Software Z80 `f32_mul` on Z180: `3,602.4 T/mul`
     - Hardware `MLT` `f32_mul_z180` on Z180: **`1,363.4 T/mul`** (**`2.64x`
       faster**, saving `2,239.0 T/mul`).
   - Verified by `tests/test_secz80_phase8b_z180_f32.py` (100/100 bit-exact
     IEEE-754 vectors across Z80/Z180, `>= 2.0x` speedup gate, and 100%
     byte-for-byte native CP/M `SECZ80 -Z180 -O2` parity).
3. **Phase 8C — ANSI C89 Struct/Union Pass-by-Value & Return-by-Value**:
   - Added `IR_PUSH_STRUCT` (`0x3B`) and `IR_SRET_ADDR` (`0x3C`) in
     `cz80_ir.h` and `czcg_main.c`.
   - Implemented struct/union pass-by-value (`parse_call`,
     `parse_indirect_call`, `parse_func_def` with cached `s_psizes[]`) and
     odd-byte stack cleanup (`INC SP`) in `emit_clean_stack` /
     `emit_func_epilogue`.
   - Implemented hidden first `sret` pointer return-by-value with a dedicated
     per-function `s_sret_sz` frame arena below `IX` (`adj_ix_off()`),
     expression-depth-scoped `s_sret_cur` reuse, and expanded `IR_ADDR_LOC` /
     `find_or_add_slot` overlap guards for mutated struct/union parameters —
     guaranteeing zero aliasing (`p = swap(&p)`), safe nested/chained rvalue
     calls (`add(make(), make())`, `f().v[g().x]`), full recursion, and zero
     stack growth in loops.
   - Verified by `tests/test_secz80_phase8c_struct_abi.py` (17 checks across
     `-O0`/`-O1`/`-O2` vs. `gcc -std=c89` and 100% byte-for-byte native CP/M
     parity, `NAT8C.COM = 5,421 B`).
4. **Post-Phase 8 `SEZP1` Compaction & 3-Stage Self-Hosting Verification**:
   - Compacted `czp1_expr.c`, `czp1_lex.c`, `czp1_stmt.c`, and `cz80_p1.h`
     (lifting `SEZP1.COM` from `+442 B -> +1,098 B` `zcc` and
     `+588 B -> +1,219 B` Stage 2, and freeing `25` CP/M symbol slots in
     `czp1_stmt.c`: `191/192 -> 166/192`).
   - Re-verified full 3-stage self-hosting via
     `tests/test_secz80_phase6_selfhost.py` (`2,674.83s`): 100% SHA-256
     Stage 2 == Stage 3 identity across all 8 tools, with every self-hosted
     binary exceeding `+1,200 B` CCP headroom.

---

### Phase 9A — `-Z180` Hardware `MLT` Integer Multiply & Peepholes [DONE]

**Goal**: Accelerate general variable 16-bit (`int * int`) and 32-bit
(`long * long`) multiplication under `-Z180` / `-mz180` using Z180 hardware
`MLT` while keeping pure Z80 binaries 100% free of Z180 opcodes.

**Concrete Deliverables**:
1. **Demand-Linked Z180 Hardware `MLT` Runtime Helpers (`LIBC.LIB`, 92 mods)**:
   - Added `tools/secz80/lib/rt_mulz.asm` (`__cz_mul16_z180`: `15 B` code,
     `0 B` BSS, 3 hardware `MLT` instructions, `92` Z180 T-states).
   - Added `tools/secz80/lib/rt_lmulz.asm` (`__cz_lmul_z180`: `129 B` code,
     `0 B` new BSS, 10 hardware `MLT` instructions, matching `__cz_lmul` ABI).
2. **`SEZCG` & `SEZOPT` Z180 Dispatch and Peepholes**:
   - Wired `IR_FLG_Z180` dispatch in `tools/secz80/src/czcg_main.c` via
     `s_rt_z180` (`__cz_mul16_z180` and `__cz_lmul_z180`) so pure `-mz80`
     builds remain bit-identical with zero Z180 opcodes.
   - Extended `tools/secz80/src/czopt_main.c` Rule 8 (constant multiply
     strength reduction), `is_reg_rt_call` (`-O2` `PUSH BC / CALL
     __cz_mul16_z180 / POP BC`), and Rule 15b (eliminating redundant `LD A, r`
     reloads after non-destructive Z180 `TST`).
3. **Measured Cycle-Accurate Z180 Benchmarks (`z88dk-ticks -mz180`)**:
   - 16-bit `int * int`: `916.0 T` -> **`156.0 T/mul`** (**`5.87x` faster**).
   - 32-bit `long * long`: `6,849.8 T` -> **`821.8 T/mul`** (**`8.34x`
     faster**).
   - 16-element dot-product kernel (`-O2`, live `BC` loop counter):
     `418,496 T` -> **`172,145 T`** (**`2.43x` faster** end-to-end).
   - Verified by `tests/test_secz80_phase9a_z180_mul.py` (64 16-bit + 64
     32-bit bit-exact vectors across Z80/Z180 and 100% byte-for-byte native
     CP/M `SECZ80 -Z180 -O2` parity).

---

### Phase 9B — Full `SEC.COM` Regression & Benchmark Parity [DONE]

**Goal**: Validate `SECCZ.COM` (`SEC.COM` built with `SECZ80`) against the full
`SEC.COM` RomWBW component suite, fix any latent compiler defects uncovered on
the 17-TU ~50 KB interactive editor, and benchmark footprint and 7.3728 MHz
responsiveness against `z88dk` `sccz80`.

**Concrete Deliverables**:
1. **ANSI C89 Octal & Single-Char Escape Fix (`SEZP1`)**:
   - Running the 15 functional `SEC.COM` RomWBW component suites uncovered a
     defect in `tools/secz80/src/czp1_lex.c` (`read_escape()`), where `\0`
     terminated immediately as NUL and truncated `"\033["` ANSI sequences in
     `src/hal/cpm/hal_cpm_console.c`.
   - Implemented full ANSI C89 1–3 digit octal escape parsing (`\0`..`\377`)
     plus `\a`, `\b`, `\f`, and `\v` (`SEZP1.COM` `+930 B` `zcc` headroom).
2. **Multi-Profile `build_sec_secz80.py` (`-O0`/`-O1`/`-O2`, `--opt-hot`,
   `--z180`)**:
   - Added `-O 0|1|2`, `--z180`, and `--opt-hot` (compiling hot core TUs
     `buffer.c`, `memory.c`, `editor.c`, `search.c`, `hal_cpm_console.c` at
     `-O2` and cold UI TUs at `-O1` to stay cleanly below `0xD000`).
3. **Measured `SEC.COM` Parity & Exact 7.3728 MHz RomWBW Benchmarks**:
   - Verified 100% byte-for-byte ANSI terminal stream parity across all 8
     screens (Splash, About, Help, Config, File Browser, Open `30.TXT`,
     Goto Line, Find) plus saved file output via
     `tests/test_secz80_phase9b_sec_parity.py`:

| Profile | On-Disk | vs. `z88dk` | CCP Margin | 7.37 MHz |
|---|---:|---|---:|---:|
| `z88dk` `SEC.COM` | `51,080 B` | baseline | `+336 B` | `20.87s` |
| `SECCZ` (`-O1`) | **`50,637 B`** | `-443 B` | **`+620 B`** | `21.79s` |
| `SECCZ --opt-hot` | **50,880 B** | -200 B | **+377 B** | 21.70s |
| `SECCZ --opt-hot --z180` | **50,867 B** | -213 B | **+390 B** | Z180 `MLT` |

---

### Phase 9C — Sync Phase 7/8/9 Features into `SECZ80.PRL` [DONE]

**Goal**: Bring the in-editor Z80 assembly compiler plugin (`SECZ80.PRL`, 32 KB
Far-RAM class) up to date with the ANSI C89 escape, struct, and `-Wall`
diagnostic improvements shipped in Phases 7–9B while keeping ample Far-RAM
headroom.

**Concrete Deliverables**:
1. **ANSI C89 Octal, Hex & Single-Char Escapes (`READ_ESC`)**:
   - Extended `READ_ESC` in `plugins/secz80.asm` to parse 1–3 digit octal
     escapes (`\0`..`\377`), hex escapes (`\xHH` / `\XHH`), and `\a`, `\b`,
     `\f`, `\v` in both string and character literals using `UNGOT_CH`
     lookahead pushback while preserving `BC`/`DE`/`HL`.
2. **Anonymous Nested `struct` Promotion (`PARSE_STRUCT_SPEC`)**:
   - Promoted fields of unnamed nested `struct { ... };` definitions into the
     enclosing `struct` with adjusted offsets (including multi-level nesting)
     and guarded `STRUCT_FIND` against empty tag names.
3. **Whole-Struct Assignment via Z80 `LDIR` (`PARSE_ASSIGN` & Local Init)**:
   - Added `LV_STID` save/restore and Z80 `LDIR` whole-struct copies for
     local/global/nested-member/pointer-deref assignments (`b = a`,
     `b2.inner = b1.inner`, `*ptr = a`, `a = *ptr`), chained assignments
     (`c = b = a`), and local struct initializers (`struct Pt d = a;`), plus
     `EMIT_LOAD_LV` indirect struct address preservation.
4. **Missing-`return` Warning Under `-Wall` (`CFG_WARN`)**:
   - Tracked `void` vs. non-`void` function return types (`DECL_IS_VOID` /
     `FUNC_IS_VOID`, cleared on `void *`) and `SAW_RETURN`, incrementing
     `WARN_COUNT` when a non-`void`, non-`main` function lacks a value
     `return` under Config `[5] Warnings: ON (-Wall)`.
5. **Footprint & Automated Verification**:
   - `SECZ80.PRL` code+data: **`24,277 B`** (`+579 B` delta, **`+8,491 B`**
     code headroom, `6,784 B` BSS, `2,438` relocations, 23/23 plugins PASS).
   - Verified end-to-end on RomWBW via `tests/test_secz80_phase9c_prl.py`,
     `tests/test_secz80_phase5.py`, and `tests/test_secz80_c99_lite.py`.
   - Verified live on physical Z80 RC2014 silicon (`Drive J:`, `115200` baud)
     via `tests/hil/test_secz80_phase9_hil.py` (`194.01s`: `HIL9A.COM` Z80 `-O2`
     multiply & `SEZP1` C89 escapes, `SECCZ.COM --opt-hot` interactive UI &
     save in `42.98s`, `SECZ80.PRL` `P9C.C -> P9C.COM` build & run in `76.69s`,
     and `-Wall` `Warn : 1 / Err : 0`; `--z180` ready for SC131 Z180 HIL).
   - Post-Phase 9 full 3-stage RomWBW self-hosting re-verification passed via
     `tests/test_secz80_phase6_selfhost.py` in `2,553.44s` with 8/8 bit-exact
     Stage 2 == Stage 3 SHA-256 identity (`SEZP1.COM` `+1,049 B`, `SEZCG.COM`
     `+1,362 B`, `SEZOPT.COM` `+3,157 B`, `SEZAS.COM` `+1,304 B`, `SEZLD.COM`
     `+7,696 B`, `SEZCPP.COM` `+12,287 B`, `SECZ80.COM` `+36,126 B`,
     `SEZAR.COM` `+46,075 B`).

---

### Phase 10 — Codegen & Optimizer Polish (Hi-Tech C Gap Closure) [DONE]

**Goal**: Close remaining Z80 codegen and `-O2` optimizer gaps against Modern
Hi-Tech C v3.09 (`-O`) and `z88dk` `sccz80` (`-O3`) while preserving
`>= 256 B` CP/M CCP headroom on `SEZCG.COM` and `SEZOPT.COM`.

**Concrete Deliverables**:
1. **Factored Shift-Add Constant Multiply (`SEZCG`)**:
   - Extended `can_inline_mul_const()` and `emit_mul_hl_const()` in
     `tools/secz80/src/czcg_main.c` to factor trailing powers of 2 and emit
     shift-add sequences for odd bases `{1, 3, 5, 7, 9, 11, 13, 15}` (inlining
     `*11`, `*13`, `*14`, `*15`, `*20`, `*24`, `*40`, `*48`, `*80`, `*120`,
     `*128`, `*256` without `__cz_mul16` on Z80 while keeping 2-`MLT` under
     `-Z180` for non-trivial `k <= 255`).
2. **Dual `IY`+`BC` Register Allocation Across 32-Bit `long` Functions**:
   - Lifted the `f_no_bc` exclusion for `IR_PUSH32`, `IR_POP32`, `IR_WIDEN32`,
     and in-range (`-120..120`) 32-bit local loads/stores in `czcg_main.c`,
     wrapped 32-bit integer binops with flag-preserving `BC` spill/reload, and
     raised `bc_clobs <= 4` — allocating both `IY` and `BC` in mixed 16/32-bit
     loops (`sieve`, `matmul` checksum).
3. **Universal Single-Branch `<=`/`>` Constant Compare Folding (`SEZCG`)**:
   - Folded 16-bit signed (`k != 32767`) and unsigned (`k != 65535`) `<=`/`>`
     into single-branch `<`/`>=` `(k + 1)` directly inside `emit_binop_const()`
     (benefiting `-O0`, `-O1`, and `-O2`) and removed the superseded 40-line
     `-O2`-only fold from `SEZOPT`.
4. **Targeted `-O2` Peepholes & Live-`DE` Liveness Guard (`SEZOPT`)**:
   - Added `LD (IX+d), lo / LD (IX+d+1), hi` immediate local stores, direct
     `DE` loads (`PUSH IY / POP DE`, `LD D, B / LD E, C`, `LD E, (IX+d) /
     LD D, (IX+d+1)`), `EX DE, HL / PUSH HL -> PUSH DE`, merged pointer
     immediate stores (`LD (HL), lo / INC HL / LD (HL), hi` and `(IY+0..1)`),
     and `EX DE, HL / LD (HL), E / INC HL / LD (HL), D` indirect stores in
     `tools/secz80/src/czopt_main.c`.
   - Added an `is_hl_dead(i + 2)` guard on `LD HL, sym_or_imm / EX DE, HL ->
     LD DE, sym_or_imm` preventing corruption when `DE` holds a live pointer.
5. **Footprint, CCP Headroom, Benchmarks & 3-Stage Self-Hosting**:
   - Compacted `insn_max_bytes()` (table-driven `sw_list()` prefix matcher)
     and unified the `EX DE, HL` / `LD HL, imm` guard in `opt_peephole()`
     inside `czopt_main.c`, reclaiming `+1,166 B` with 100% bit-exact output
     parity across all `-O1`/`-O2` benchmarks.
   - `SEZCG.COM`: `+1,081 B` CCP headroom (`49,022 B`); `SEZOPT.COM`:
     `+1,459 B` CCP headroom (`39,110 B`).
   - `SECCZ.COM` shrunk across all profiles: `-O1` `50,508 B` (`-129 B`,
     `+749 B` CCP), `--opt-hot` `50,736 B` (`-144 B`, `+521 B` CCP),
     `--opt-hot --z180` `50,742 B` (`-125 B`, `+515 B` CCP).
   - Post-Phase 10 full 3-stage RomWBW self-hosting bootstrap passed via
     `tests/test_secz80_phase6_selfhost.py` in `2,323.39s` with 8/8 bit-exact
     Stage 2 == Stage 3 SHA-256 identity (`SEZP1.COM` `+1,092 B`, `SEZAS.COM`
     `+1,193 B`, `SEZCG.COM` `+1,194 B`, `SEZOPT.COM` `+3,848 B`, `SEZLD.COM`
     `+7,554 B`, `SEZCPP.COM` `+12,323 B`, `SECZ80.COM` `+36,145 B`,
     `SEZAR.COM` `+46,083 B`).
   - Verified via `tests/test_secz80_phase10_opt.py` (100% native parity) and
     same-session exact 7.3728 MHz RomWBW A/B timing (`rc2014` without `-f`):

| Bench | P7 `-O2` | **P10 `-O2`** | Hi-Tech `-O` | `sccz80` `-O3` | vs. HT |
|---|---:|---:|---:|---:|---|
| `sieve` | 12.816s | **9.541s** | 14.355s | 24.391s | 33.5% faster |
| `matmul` | 2.936s | **2.843s** | 4.079s | 3.559s | 30.3% faster |
| `ctrl` | 5.328s | **5.387s** | 11.843s | 5.825s | 54.5% faster |
| `dhry` | 6.046s | **5.971s** | 8.089s | 7.291s | 26.2% faster |
| `dhry_unmod` | — | **5.966s** | 8.089s | 7.291s | 26.2% faster |
| `f32` | — | **1.312s** | 2.051s | 0.827s | 36.0% faster |
| **Total (5)** | — | **25.054s** | 40.417s | 41.893s | **38.0% faster** |

| Bench | CZ P7 `-O2` | **CZ P10 `-O2`** | Hi-Tech | `sccz80` | vs. HT |
|---|---:|---:|---:|---:|---|
| `sieve` | 2,070 B | **2,061 B** | 8,820 B | 15,751 B | 4.3x smaller |
| `matmul` | 2,533 B | **2,523 B** | 9,292 B | 9,455 B | 3.7x smaller |
| `ctrl` | 3,504 B | **3,490 B** | 10,029 B | 9,123 B | 2.9x smaller |
| `dhry` | 3,951 B | **3,887 B** | 10,387 B | 14,364 B | 2.7x smaller |
| `dhry_unmod` | 3,927 B | **3,869 B** | 10,387 B | 14,364 B | 2.7x smaller |
| `f32` | 4,887 B | **4,883 B** | 12,821 B | 10,669 B | 2.6x smaller |

   - Verified live on physical Z80 RC2014 silicon (`Drive J:`, `115200` baud)
     via `tests/hil/test_secz80_phase10_hil.py`: native silicon `SECZ80 -O2`
     compiled `HIL10.C -> NAT10.COM` in `218.02s` with exact host parity
     (`11 mods, C:3029 D:53 B:227`), verified both `P10H.COM` and `NAT10.COM`,
     and measured millisecond-accurate physical Z80 silicon runtimes:

| Bench (Z80 Silicon) | **CZ P10 `-O2`** | Hi-Tech `-O` | Speedup | Size Ratio |
|---|---:|---:|---:|---:|
| `sieve` | **8.719s** | 13.488s | **35.4% faster** | 4.3x smaller |
| `matmul` | **2.612s** | 3.707s | **29.5% faster** | 3.7x smaller |
| `ctrl` | **4.819s** | 11.052s | **56.4% faster** | 2.9x smaller |
| `dhry` | **5.374s** | 7.550s | **28.8% faster** | 2.7x smaller |
| `f32` | **1.134s** | 1.782s | **36.4% faster** | 2.6x smaller |
| **Total (5)** | **22.659s** | 37.581s | **39.7% faster** | **1.66x** |

---

## 4. Cross-Cutting Engineering Guardrails

Every phase MUST maintain conformance with `AGENTS.md`:

- **CCP & Stack Safety**: Every native CP/M `.COM` tool must pass
  `python3 check_ccp.py <TOOL>.COM` with `BSS_END <= 0xD000` and
  `>= 256 B` stack clearance below `REGISTER_SP`.
- **Dual Host/Target Parity**: Every compiler/library feature must build and
  pass identically under both Linux `sez*` cross-tools and native CP/M
  `SEZ*.COM` tools.
- **Demand-Linking Discipline**: `LIBC.LIB` and `LIBFLOAT.LIB` remain strictly
  modular (one routine per `.OBJ`) so small CP/M programs stay compact.
- **Automated Regression Coverage**: Every phase adds deterministic RomWBW
  emulator tests under `tests/` (following `AGENTS.md` Rule 9 logging) and
  passes `python3 build_all_variants.py` (19/19 PASS), `make check-lines`,
  `make check-security`, and `make check-repo-security`.
