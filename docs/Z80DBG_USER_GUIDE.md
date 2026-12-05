# Z80DBG.PRL — Sandboxed 64 KB Z80/Z180 Debugger User Guide

`Z80DBG.PRL` is an in-editor symbolic Z80/Z180 debugger plugin for `SE.COM`
and `SEC.COM` on RomWBW CP/M-80 systems (RC2014, SC131, and compatible Z80 /
Z180 hardware).

---

## 1. Architecture & Safety Guarantees

* **32 KB Far RAM Plugin Class (`DYNAMIC`)**: `Z80DBG.PRL` loads on demand
  into a single 32 KB Far RAM bank, keeping `SE.COM` TPA untouched.
* **Isolated 64 KB Target Sandbox**: Borrows up to 2 free 32 KB RomWBW Far
  RAM banks (`0000H..7FFFH` and `8000H..FFFFH`) via `SE.COM` Host API v1.4.0
  (`+122`..`+131`). All target execution occurs inside the borrowed banks;
  runaway target programs cannot corrupt `SE.COM`, open documents, or CP/M
  Bank 0.
* **1-Bank 32 KB Fallback**: On constrained 4-bank systems editing multi-page
  documents, `SE.COM` flushes inactive document pages to `$$$SE$$$.SWP` while
  keeping Page 0 pinned, and `Z80DBG.PRL` wraps `8000H..FFFFH` into its
  32 KB sandbox bank so C binaries setting `SP=0D000H` continue to run.
* **Host-ALU Exact Flags**: Target arithmetic, logic, shift, and `DAA`
  operations execute on the host Z80/Z180 ALU (`PUSH AF / POP HL`), ensuring
  100% bit-exact `S, Z, H, P/V, N, C` flags across all `base`, `CB`, `DD`,
  `FD`, `ED`, `DDCB`, `FDCB`, and Z180 `MLT` instructions.
* **Safe-by-Default Disk I/O**: CP/M BDOS write/delete calls (`19, 21, 22,
  23, 34`) are blocked by default (`SAFE` mode) to protect source files.

---

## 2. Installation & Configuration (`PLUGIN.CFG`)

Deploy `Z80DBG.PRL` alongside `SE.COM`, `PLUGIN.PRL`, `SECZ80.PRL`, and
`Z80ASM.PRL` (automated via `send_binaries.py`), then register it in
`PLUGIN.CFG` as a `DYNAMIC` plugin:

```text
SLOT0=SECZ80.PRL,DYNAMIC
SLOT1=Z80ASM.PRL,DYNAMIC
SLOT2=Z80DBG.PRL,DYNAMIC
```

Invoke `Z80DBG.PRL` from inside `SE.COM` by pressing `Ctrl+P`, selecting
`Z80DBG`, and pressing `Enter`. The target `<STEM>.COM` and optional
`<STEM>.SYM` or `<STEM>.MAP` are derived automatically from the open file.
If no matching `<STEM>.COM` exists (or when launching from `(Untitled)`),
an **OPEN TARGET .COM** modal prompts for `[D[U]:]FILE[.COM] [args]`
(press `ESC` to cancel cleanly back to `SE.COM`).

---

## 3. End-to-End C / Assembly Debugging Workflow

1. Open `PROG.C` in `SE.COM` and press `Ctrl+P` -> `SECZ80` to compile
   `PROG.C` to `PROG.ASM`, then press `[O]` to open `PROG.ASM`.
2. Press `Ctrl+P` -> `Z80ASM` to assemble `PROG.ASM` to `PROG.COM`, then
   press `[S]` in the build report to write `PROG.SYM`.
3. Press `Ctrl+P` -> `Z80DBG` to load `PROG.COM` and `PROG.SYM` into the
   debugger sandbox.
4. Set breakpoints (`[B] _fact`), watchpoints (`[W] _g_sum`), step
   (`[S]`/`[N]`/`[U]`), inspect registers/memory/trace (`[M]`/`[T]`/`[Tab]`),
   edit live state (`[E]`), and run (`[G]`).
5. Press `[O]` to jump back to `PROG.ASM` (or `PROG.C`) in `SE.COM`, or
   press `[Q]` to release borrowed banks and resume editing.

---

## 4. Interactive Commands & Keybindings

| Key | Command | Description |
|---|---|---|
| `S` | **Step Into** | Execute 1 instruction; highlight changed regs |
| `N` | **Step Over** | Step over `CALL`, `RST`, `DJNZ`, `LDIR`/`CPIR` |
| `U` | **Step Out** | Run until `RET`/`RETI`/`RETN` (`SP > start_sp`) |
| `G` | **Go / Run** | Run until BP, WP, exit, halt, or `ESC`/`Ctrl+C` |
| `B` | **Breakpoint** | Toggle BP at symbol/hex (blank=view PC, `-`=clear) |
| `W` | **Watchpoint** | Set WP (`sym`, `a..b`, `R:addr` for RW, `-`=clear) |
| `M` | **Memory Addr** | Set Hex+ASCII Memory dump base (sym/reg/hex) |
| `E` | **Edit Live** | Patch reg (`HL=1234`, `B=15`) or mem (`_x=0064`) |
| `T` | **Trace Ring** | View 64-entry PC execution trace with disassembly |
| `J` | **Goto** | Jump Disassembly view to symbol, hex, or reg |
| `P` | **Follow PC** | Snap Disassembly view back to current `PC` |
| `L` | **Load .COM** | Open `[D[U]:]FILE[.COM] [args]` target modal |
| `A` | **Args/Target** | Set CP/M `0080H`/`005CH` args or `[D[U]:]F.COM` |
| `O` | **Open Source** | Release banks and open `<STEM>.ASM`/`.C` in `SE` |
| `R` | **Reset** | Reload target `.COM` (preserves breakpoints/WPs) |
| `Tab` | **Cycle Pane** | `80x24`: Console -> Memory -> Trace Ring |
| `Up`/`Dn` | **Scroll Dis** | Scroll Disassembly by instruction |
| `[`/`]` | **Page Lower** | Page Memory (`-128`/`+128`) or Trace (`-8`/`+8`) |
| `Q`/`^Q` | **Quit** | Release borrowed banks and return cleanly to `SE` |

---

## 5. Symbol Table Formats (`.SYM` & `.MAP`)

On load, `Z80DBG.PRL` searches for `<STEM>.SYM` first, then `<STEM>.MAP`,
loading up to 256 symbols:

* **`Z80ASM.PRL` (`.SYM`)**: `SYMBOL        = 0124H`
* **`SEZLD.COM` (`.MAP`)**: `0124 _fact` (or `0124H _fact`)
* **`z88dk-z80asm` (`.SYM`/`.MAP`)**: `SYMBOL = $0124 ; addr, ...`
  (`; const` entries are skipped automatically)

Symbols appear as inline headers (`_FACT:`) in the Disassembly pane, annotate
16-bit and relative branch operands (`CALL _FACT`, `LD HL,(_G_SUM)`,
`DJNZ LOOP_1`), and are accepted in `[B]`, `[W]`, `[M]`, `[E]`, and `[J]`.

---

## 6. Configuration Modal (Plugin Manager -> `[C]`)

Open `SE.COM` -> `[P]` Plugin Manager -> select `Z80DBG` -> `[M]` (load
resident) -> `[C]` Configure:

1. **`[1] Target CPU`**: `Z180 (MLT)` (default) enables Z180 `MLT BC/DE/HL/SP`
   (`ED 4C/5C/6C/7C`); `Z80 (Standard)` treats them as Z80 `NEG`.
2. **`[2] Disk Writes`**: `SAFE (Read-Only)` (default) blocks BDOS `19, 21,
   22, 23, 34` with `[SAFE: BDOS XX BLOCKED]`; `ALLOW (Read/Write)` proxies
   writes to CP/M.
3. **`[3] I/O Ports`**: `STUB (Safe)` (default) returns `0FFH` on `IN` and
   ignores `OUT`; `PASSTHRU (Live)` executes live Z80 `IN`/`OUT` instructions.
4. **`[4] Init Stack`**: `CCP Safe (0D000H)` (default) or `Top (0FE00H)`.

---

## 7. Display Layouts & Performance Notes

* **`80x24` Compact Mode**: Top split between Disassembly (`48` cols) and
  Registers/Flags/Stack (`28` cols) with inverse-video changed-register
  highlights; lower pane switches between Console Output, Hex+ASCII Memory,
  and 64-entry Trace Ring via `[Tab]`.
* **`120x40` Wide IDE Mode**: Displays Disassembly (`76x18`), Registers /
  8-word Stack / Active Breakpoints (`40x18`), Hex+ASCII Memory or Trace Ring
  (`76x12`), and Captured Console (`40x12`) simultaneously.
* **Execution Speed**: Continuous `[G]` execution runs at ~100–400 KHz
  effective virtual clock on 7.37–18.432 MHz Z80/Z180 hardware and polls
  `ESC`/`Ctrl+C` every 64 instructions so infinite loops remain interruptible.
