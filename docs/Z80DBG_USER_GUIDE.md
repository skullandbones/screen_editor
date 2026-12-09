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
  32 KB sandbox bank (while protecting `0000H..0007H` Page Zero traps against
  `8000H..8007H` wraparound writes) so C binaries setting `SP=0D000H` run.
* **Picturesque Common-RAM Native Execution & Lockstep Oracle**: Safe
  non-control-flow target instructions in `< 8000H` RAM execute natively on
  the physical Z80/Z180 CPU via a relocatable 74-byte instruction buffer and
  20-byte 4-byte prefetch stub staged inside `FAR_BDOS_DMA` (Common RAM
  `> 8000H`), adding 0 bytes to `SE.COM` or `SEC.COM`. Control-flow, BDOS
  traps, active watchpoints, I/O, and `>= 8000H` accesses route transparently
  to the software interpreter. In **`VERIFY (Lockstep)`** mode, each eligible
  instruction executes on both native silicon and software, comparing all 12
  register pairs (documented flags `F & 0D7H`) plus up to 16 touched RAM
  bytes and halting immediately (`VFY @XXXX TT N:YYYY S:ZZZZ`) on any diff.
* **Host-ALU Exact Flags**: Software-interpreted target arithmetic, logic,
  shift, and `DAA` operations execute on the host Z80/Z180 ALU (`PUSH AF /
  POP HL`), ensuring 100% bit-exact `S, Z, H, P/V, N, C` flags across all
  `base`, `CB`, `DD`, `FD`, `ED`, `DDCB`, `FDCB`, and Z180 `MLT` opcodes.
* **Safe-by-Default Disk I/O**: CP/M BDOS write/delete calls (`19, 21, 22,
  23, 34`) are blocked by default (`SAFE` mode) to protect source files.

---

## 2. Installation & Configuration (`PLUGIN.CFG`)

Deploy `Z80DBG.PRL` and `RUNCOM.PRL` alongside `SE.COM`, `PLUGIN.PRL`,
`SECZ80.PRL`, and `Z80ASM.PRL` (automated via `send_binaries.py`), then
register them in `PLUGIN.CFG` as `DYNAMIC` plugins:

```text
SLOT0=SECZ80.PRL,DYNAMIC
SLOT1=Z80ASM.PRL,DYNAMIC
SLOT2=Z80DBG.PRL,DYNAMIC
SLOT3=RUNCOM.PRL,DYNAMIC
```

Invoke `Z80DBG.PRL` from inside `SE.COM` by pressing `Ctrl+P`, selecting
`Z80DBG`, and pressing `Enter`. The target `<STEM>.COM` and optional
`<STEM>.SYM` or `<STEM>.MAP` are derived automatically from the open file.
If no matching `<STEM>.COM` exists (or when launching from `(Untitled)`),
the canonical Open File directory browser opens with title
**Select .COM file to debug** and a default `*.COM` filter
(press `ESC` to cancel cleanly back to `SE.COM`).

---

## 3. End-to-End C / Assembly Debugging Workflow

1. Open `PROG.C` in `SE.COM` and press `Ctrl+P` -> `SECZ80` to compile
   `PROG.C` to `PROG.ASM`, then press `[O]` to open `PROG.ASM`.
2. Press `Ctrl+P` -> `Z80ASM` to assemble `PROG.ASM` to `PROG.COM`. In the
   Build Report modal:
   - Press `[S]` to write `PROG.SYM`.
   - Press `[R]` (**Quick-Run**) to immediately execute `PROG.COM` inside
     `Z80DBG.PRL`'s full-screen sandboxed Console View.
   - Press `[D]` (**Debug**) to open `PROG.COM` directly in `Z80DBG.PRL`'s
     interactive debugger workspace.
3. To run any already-built `.COM` again **without rebuilding first**, press
   `Ctrl+P` -> `RUNCOM` from Editor Mode (auto-runs `<STEM>.COM` if present)
   or from the Splash Screen (opens the `*.COM` file browser and immediately
   executes the selected `.COM`).
4. Inside Quick-Run Console View
   (`[EXITED: R=Run A=Args L=Load D=Debug Q=Exit]`):
   - `[R]` reloads `<TARGET>.COM` from disk and runs it again immediately.
   - `[A]` sets CP/M command-line arguments (or switches `[D[U]:]NAME.COM`)
     and re-runs immediately.
   - `[L]` opens the `*.COM` browser to load and run another `.COM`.
   - `[D]` (or `Ctrl+]`) switches into the full Z80 debugger view (including
     after a fault, halt, or `ESC`/`Ctrl+C` break).
   - `[Q]` or `ESC` exits cleanly back to `SE.COM`.
5. For step-by-step debugging, press `Ctrl+P` -> `Z80DBG` (or `[D]` from
   `Z80ASM` / Quick-Run), set breakpoints (`[B] _fact`), watchpoints
   (`[W] _g_sum`), step (`[S]`/`[N]`/`[U]`), inspect register-pointer memory
   and trace (`[M]`/`[T]`/`[Tab]`), edit live state (`[E]`), switch to the
   full-screen Console (`[C]` / `Ctrl+]`), and run (`[R]` or `[G]`).
6. Press `[O]` to jump back to `PROG.ASM` (or `PROG.C`) in `SE.COM`, or
   press `[Q]` to release borrowed banks and resume editing.

---

## 4. Interactive Commands & Keybindings

| Key | Command | Description |
|---|---|---|
| `S` | **Step Into** | Execute 1 op (atomic CISC; highlights regs/flags) |
| `N` | **Step Over** | Step over `CALL`, `RST`, `DJNZ` |
| `U` | **Step Out** | Run until `RET`/`RETI`/`RETN` (`SP > start_sp`) |
| `K` | **Run Cursor** | Run until `PC` reaches Disassembly cursor |
| `R`/`G` | **Run / Go** | Run (auto-reloads if exited; `^]`/`ESC`/`^C` stops) |
| `C`/`^]` | **Console** | Toggle full-screen Console <-> Debug View |
| `B` | **Breakpoint** | Toggle BP (`addr`/`sym`, `addr,N` pass, `-`=clear) |
| `W` | **Watchpoint** | Set WP (`sym`, `a..b`, `R:addr` for RW, `-`=clear) |
| `M` | **Memory Addr** | Set custom `M` row address in Register Memory pane |
| `F` | **Find RAM** | Search forward for hex (`ED B0`) or `"ASCII"` |
| `E` | **Edit Live** | Patch reg (`HL=1234`, `B=15`) or mem (`_x=0064`) |
| `T` | **Trace Ring** | View 64-entry PC execution trace with disassembly |
| `J` | **Goto** | Jump Disassembly view to symbol, hex, or reg |
| `P` | **Follow PC** | Snap Disassembly view back to current `PC` |
| `V` | **Exec Mode** | Cycle `NATIVE` (`[NAT]`) -> `VERIFY` -> `SIM` |
| `L` | **Load .COM** | Open `Select .COM file to debug` (`*.COM`) browser |
| `A` | **Args/Target** | Set CP/M `0080H`/`005CH` args or `[D[U]:]F.COM` |
| `O` | **Open Source** | Release banks and open `<STEM>.ASM`/`.C` in `SE` |
| `X` / `^R` | **Reset** | Reload target `.COM` (preserves breakpoints/WPs) |
| `Tab` | **Cycle Pane** | `80x24`: Reg Pointer Memory <-> Trace Ring |
| `Up`/`Dn` | **Scroll Dis** | Scroll Disassembly by instruction |
| `[`/`]` | **Page Lower** | Page `M` addr (`-16`/`+16`) or Trace (`-8`/`+8`) |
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
5. **`[5] Run->Console`**: `AUTO (Full Screen)` (default) switches to the
   full-geometry Console on `[R]`/`[G]` Run and returns automatically to Debug
   View on breakpoint, watchpoint, halt, or `Ctrl+]`; `STAY (Debug View)`
   keeps Debug View visible until manually toggled via `[C]` or `Ctrl+]`.
6. **`[6] Exec Engine`**: `NATIVE (Hybrid)` (default on RomWBW) executes safe
   `< 8000H` target ops natively in Common RAM; `SIM (Safe)` uses software
   interpretation only; `VERIFY (Lockstep)` executes both engines per step and
   halts on any register or memory mismatch. Press `[V]` inside the workspace
   to cycle modes live (displayed as `[NAT]`, `[VFY]`, or `[SIM]` in the
   Registers pane header).

---

## 7. Display Layouts & Performance Notes

* **`80x24` Compact Mode**: Top split between Disassembly (`48` cols) and
  Registers/Flags/Stack (`28` cols, with `[NAT]`/`[VFY]`/`[SIM]` mode badge
  and inverse-video changed-register highlights); lower pane displays 16-byte
  Hex+ASCII memory dumps pointed to by `PC`, `SP`, `HL`, `DE`, `BC`, `IX`,
  `IY`, plus the custom `[M]` address (`M`), and toggles with the 64-entry
  Trace Ring via `[Tab]`.
* **`120x40` Wide IDE Mode**: Displays Disassembly (`76x18`), Registers /
  8-word Stack / Active Breakpoints (`40x18`, with `[NAT]`/`[VFY]`/`[SIM]`
  badge), 12-row Register-Pointer Memory Dump (`PC..IY`, `BC'`, `DE'`, `HL'`,
  `M`, `M+`; `76x12`), and live PC Trace Ring (`40x12`) simultaneously.
* **Full-Geometry Console (`[C]` / `Ctrl+]`)**: Uses the full active screen
  geometry (`80x24` or `120x40`) for live target console I/O with zero border
  chrome; press `Ctrl+]` (`0x1D`) at any time (even during blocking console
  input or after program exit) to toggle back to Debug View.
* **Execution Speed**: Continuous `[R]`/`[G]` execution in `NATIVE (Hybrid)`
  accelerates bounded `< 8000H` block transfers (`LDIR`/`LDDR`/`CPIR`/`CPDR`)
  directly on host Z80/Z180 silicon and prefetches up to 4 instruction bytes
  per bank switch, while polling `Ctrl+]`/`ESC`/`Ctrl+C` every 64 instructions
  so infinite loops remain interruptible.
