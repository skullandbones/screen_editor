# SECZ80 Toolchain Evolution Plan — Hi-Tech C Parity & Beyond

Phased engineering plan for advancing the **SECZ80** native CP/M-80 (Z80/Z180)
and Linux cross-compilation C toolchain (`tools/secz80/` and `SECZ80.PRL`) to
match vintage Hi-Tech C v3.09 and surpass modern Z80 C toolchains (`z88dk`,
`SDCC`, and modern Hi-Tech rebuilds) on RomWBW RC2014 / SC131 and ZX Spectrum
Next hardware.

---

## 1. Current Baseline & Bottlenecks

### 1.1 Measured Binary Footprint (CP/M CCP Boundary = `0xD000`)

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

| Capability | Hi-Tech v3.09 | `z88dk`/`SDCC` | SECZ80 Now | Phase |
|---|---|---|---|---|
| Native CP/M compilation | Yes | Cross-only | Yes (CCP-safe) | Preserved |
| Dual Linux cross-tools | No | Yes | Yes (`sez*`) | Preserved |
| C99-Lite syntax | No (K&R/C89) | Partial/C99 | Yes | Phase 1–2 |
| Global array/struct `{}` init | Yes | Yes | Bug 2.1.97 | **Phase 1** |
| General `sizeof(expr)` | Yes | Yes | Bug 2.1.97 | **Phase 1** |
| Buffered `FILE *` `<stdio.h>` | Yes | Yes | Console only | **Phase 2** |
| `malloc`/`free`/`qsort` | Yes | Yes | No | **Phase 2** |
| `<ctype.h>`, `<stdarg.h>` | Yes | Yes | No | **Phase 2** |
| Native `float` expressions | Yes (`LIBF`) | Yes | `f32_t` API | **Phase 3** |
| Register locals & leaf elision | Yes | Yes | Stack locals | **Phase 4** |
| Switch jump tables & TCO | Yes | Yes | Linear chains | **Phase 4** |
| Per-function linker GC | No (per-obj) | Partial | Per-obj | **Phase 4** |
| Source-level C debug on CP/M | No | No | Asm `.SYM` | **Phase 5** |
| First-class `__banked`/`__far` | No | Manual | `<hbios.h>` | **Phase 5** |
| Direct `-mprl` SE plugin build | No | No | External `mkprl` | **Phase 5** |
| Self-hosting `SEC.COM`/tools | Yes | N/A | Not yet | **Phase 6** |

---

## 3. Phased Implementation Plan

### Phase 1 — Break the `SEZCC1` TPA Wall & Close C89 Compliance (`Bug 2.1.97`)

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

### Phase 2 — Full Hi-Tech-Grade C Standard Library (`LIBC.LIB` & `LIBMATH.LIB`)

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

### Phase 3 — Native `float` / `double` Language Integration & Diagnostics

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

### Phase 4 — Register-Allocating Codegen, Advanced Optimizer & LTO Linker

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

### Phase 5 — Capabilities Exceeding Vintage Hi-Tech C & Modern Cross-Toolchains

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

### Phase 6 — Self-Hosting Milestone (`SEC.COM` & `SECZ80` Compiled by `SECZ80`)

**Goal**: Prove production-grade compiler correctness and code density by
compiling real, large project codebases with `SECZ80` itself.

**Concrete Deliverables**:
1. **Compile `SEC.COM` with `SECZ80`**:
   - Target `make sec-secz80` producing a CCP-safe (`BSS_END <= 0xD000`,
     `>= 256 B` stack headroom) `SEC.COM` binary compiled by `sezcc` instead of
     `z88dk` `sccz80`.
   - Pass `tests/test_sanity.py --sec`, `tests/test_ccp_stack_preservation.py`,
     and `tests/run_all_sec_tests.py`.
2. **Full Bootstrap Self-Hosting (`Stage 1 → Stage 2 → Stage 3`)**:
   - Build `SEZP1.COM`, `SEZCG.COM`, `SEZOPT.COM`, `SEZAS.COM`, `SEZLD.COM`,
     `SEZCPP.COM`, and `SECZ80.COM` using `sezcc` (Stage 1), rebuild them with
     Stage 1 (Stage 2), rebuild again (Stage 3), and assert **100% byte-for-byte
     Stage 2 == Stage 3 reproducibility** on both Linux and RomWBW CP/M.

**Verification & Exit Gate**:
- Zero-diff Stage 2 vs. Stage 3 SHA-256 verification across all 7 toolchain
  binaries.
- `SEC.COM` built with `SECZ80` passes all CP/M sanity, CCP stack, and TPA
  headroom checks.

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
