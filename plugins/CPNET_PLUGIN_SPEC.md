# CPNET.PRL — Design Specification (CP/NET 1.2 Serial Virtual Disk Plugin)

**Status**: Implemented & Hardware-Verified (v1.0)  
**Target Hosts**: `SE.COM` (RomWBW Z80/Z180), `SEC.COM` (CP/M C),
`SE_NEXT.COM` (optional if Char Unit 1 present)  
**Target Slot Class**: `8 KB` Far RAM PRL (`SIZE_CLASS = 1`, `DYNAMIC`
load-on-demand recommended)  
**Authoritative References**: `plugins/PLUGIN_ABI.md`, `docs/UI_UX_DESIGN.md`,
`tests/hil/cpnet_server.py`

---

## 1. Overview & Motivation

On CP/M 2.2, loading RomWBW's resident CP/NET 1.2 client (`CPN12SER.LBR`:
`NDOS.SPR` + `SNIOS.SPR`) reduces available TPA from `0xD800` to `0xC900`.
Because `SE.COM` (`BSS_END = 0xCB00`) and `SEC.COM` (`BSS_END = 0xCEFC`)
exceed `0xC900`, resident `CPNETLDR` cannot coexist with `SE.COM` or `SEC.COM`
on CP/M 2.2.

`CPNET.PRL` solves this by implementing a **clean-room CP/NET 1.2 serial
client** as an **8 KB Far RAM plugin** patterned on `plugins/nextfs.asm` and
`plugins/fat/FATFS.PRL`:
- **Zero Bank 0 TPA footprint**: Executes entirely in HBIOS Far RAM.
- **Zero Far RAM footprint when idle**: Supports `DYNAMIC` (`SLOT_STATE = 2`)
  load-on-demand and auto-unload on exit.
- **Direct HBIOS `CIO` I/O**: Talks directly to the 2nd RC2014 UART (HBIOS
  Char Unit `1`: `SIO1:` / `ASCI1:`) via `RST 08H`, requiring no `CPNETLDR`,
  `NDOS.SPR`, `SNIOS.SPR`, or post-transfer reboot.
- **Host Compatibility**: Interoperates directly with this repository's
  hardware-verified Python server (`tests/hil/cpnet_server.py`) and any
  standard DRI CP/NET 1.2 serial server.

### Clean-Room IP Policy
- `CPNET.PRL` shall be authored **from scratch** against the published DRI
  CP/NET 1.2 serial wire protocol specification and `tests/hil/cpnet_server.py`.
- No source code or disassembled object code from Digital Research binaries,
  `durgadas311/cpnet-z80`, or RomWBW's AGPLv3 tree may be copied into
  `CPNET.PRL`.

---

## 2. Plugin ABI Header & Memory Budget

`CPNET.PRL` adheres to `plugins/PLUGIN_ABI.md` and is packaged via
`plugins/build_plugins.py` + `tools/mkprl.py` using dual-origin assembly
(`ORG 0100H` and `ORG 0200H`) for full page relocation.

| Field | Value | Notes |
| :--- | :--- | :--- |
| **Plugin Name** | `CPNET` | 8.3 filename: `CPNET.PRL` |
| **Format** | `PRL` (page-relocatable) | Dual-origin `0100H`/`0200H` |
| **Size Class** | `8 KB` (`SIZE_CLASS = 1`) | Far RAM bank (`EXEC_MODE = 1`) |
| **Policy** | `DYNAMIC` (`STATE=2`) | Loads on `Ctrl+P`, unloads on `ESC` |
| **Capabilities** | `0x007E` | `READ\|MUTATE\|MODAL\|ABOUT\|CFG\|FAR` |
| **Code + Data** | `<= 5,120 B` | `>= 3,072 B` headroom in 8 KB slot |
| **BSS Budget** | `~1,024 B` | 128B rec, 36B FCB, 256B pkt, dir |

---

## 3. Safety & UART Contention Interlocks (Mandatory)

Before `CPNET.PRL` transmits or receives a single byte on UART 1, it MUST pass
all four safety guards:

### 3.1 Resident CP/NET Interlock (`BDOS Function 12`)
- Invoke CP/M BDOS Function `12` (`LD C, 12 / CALL 0005H`, *Return Version*).
- Inspect register `H`:
  - Standard CP/M 2.2 / 3.0 without CP/NET: `(H & 0x02) == 0`.
  - Resident CP/NET 1.2 or 3.0 (`NDOS` active): `(H & 0x02) != 0`
    (e.g., `HL = 0x0222` or `0x0231`).
- **Required Behavior**: If `(H & 0x02) != 0`, abort initialization without
  touching HBIOS `CIO`, display a Tier 2 modal error
  (`"CP/NET already resident in CP/M — use K: drive directly"`), and return
  cleanly to `SE.COM`.

### 3.2 HBIOS Character Unit Presence & Console-Unit Guard
- Query RomWBW HBIOS `SYSGET` (`BF_SYSGET = 0xF8`, `C = BF_SYSGET_CIOCNT` =
  `0x10`) via `RST 08H` to obtain the number of configured character devices.
- Verify `configured_unit < CIOCNT` (default `configured_unit = 1`).
  If absent (e.g. single-UART hardware or emulator), display a Tier 2 modal
  error (`"HBIOS Char Unit 1 not available"`) and exit cleanly.
- Query active console unit (`BF_SYSGET_CONUNIT` or `0` fallback) and reject
  `configured_unit == console_unit` both at startup and in `[C] Config` so
  binary CP/NET frames can never be sent to the interactive VT100 console.

### 3.3 Bounded RX FIFO Drain on Entry
- Prior to sending the initial `ENQ`, poll `CIOIST` (`B = 0x02`, `C = unit`)
  and discard stale RX bytes via `CIOIN` (`B = 0x00`, `C = unit`).
- Cap the drain loop at **256 bytes** so a floating or noisy RX line cannot
  cause an infinite loop.

### 3.4 Non-Blocking Timeouts & Interactive `ESC` Abort
- `CPNET.PRL` MUST NEVER call blocking `CIOIN` (`B = 0x00`) without first
  confirming byte readiness via `CIOIST` (`B = 0x02`, `A != 0`).
- Every serial wait loop uses a bounded timeout (~2.0 seconds per byte/ACK)
  AND polls console input status (`CONIST`) so pressing `ESC` immediately
  aborts a stalled link and returns cleanly to the browser or editor.

---

## 4. HBIOS Serial Layer & CP/NET 1.2 Wire Protocol

### 4.1 RomWBW HBIOS `CIO` Calls (via Bank 0 `TRAMP_HBIOS` `+116`)
To eliminate the Far RAM IM1 (`0038H`) interrupt exposure window when HBIOS
returns with `EI`, `CPNET.PRL` routes all HBIOS calls through Host API `+116`
(`TRAMP_HBIOS` in `SE.COM` and `SEC.COM`), which executes `CALL 0FFF0H` in
Bank 0 and restores `DI` before switching back to `PLUGIN_FAR_BANK`.

| Operation | Registers In | Registers Out |
| :--- | :--- | :--- |
| `CIOIN` (Read byte) | `B = 0x00`, `C = unit` | `A = status`, `E = byte` |
| `CIOOUT` (Write byte) | `B = 0x01`, `C = unit`, `E = byte` | `A = status` |
| `CIOIST` (RX count) | `B = 0x02`, `C = unit` | `A = count` (`0` = empty) |
| `CIOOST` (TX ready) | `B = 0x03`, `C = unit` | `A = status` (`!= 0` ready) |

### 4.2 DRI CP/NET 1.2 Packet Framing
Control bytes: `SOH=01H`, `STX=02H`, `ETX=03H`, `EOT=04H`, `ENQ=05H`,
`ACK=06H`, `NAK=15H`.

1. **Client -> Server Request (`send_packet`)**:
   - Send `ENQ` -> wait for `ACK` (up to 5 retries).
   - Send `SOH`, `FMT (00H)`, `DID (server_id)`, `SID (client_id)`, `FNC`,
     `SIZ (len - 1)`, `HCS` -> wait for `ACK`.
     - `HCS = (-(SOH + FMT + DID + SID + FNC + SIZ)) & 0xFF`.
   - Send `STX`, `PAYLOAD[0..SIZ]`, `ETX`, `CKS`, `EOT` -> wait for `ACK`.
     - `CKS = (-(STX + sum(PAYLOAD) + ETX)) & 0xFF`.
2. **Server -> Client Response (`recv_packet`)**:
   - Wait for `ENQ` -> reply `ACK`.
   - Receive 7-byte header (`SOH..HCS`), verify `(sum(hdr) & 0xFF) == 0`;
     reply `ACK` on valid or `NAK` on mismatch.
   - Receive `STX` + `(SIZ + 1)` payload bytes + `ETX` + `CKS` + `EOT`, verify
     `((STX + sum(payload) + ETX + CKS) & 0xFF) == 0`; reply `ACK` or `NAK`.

### 4.3 Supported CP/NET BDOS Functions
| FNC | Operation | Request Payload | Response Payload |
| :-: | :--- | :--- | :--- |
| `64` | `LOGIN` | `8B` password (`"PASSWORD"`) | `1B` status (`00H` = OK) |
| `65` | `LOGOFF` | `1B` (`00H`) | `1B` status (`00H`) |
| `14` | `SELECT_DISK` | `1B` drive (`00H` = `A:`) | `1B` status (`00H`) |
| `15` | `OPEN_FILE` | `1B user` + `36B FCB` | `1B rc` + `36B FCB` |
| `16` | `CLOSE_FILE` | `1B user` + `36B FCB` | `1B rc` + `36B FCB` |
| `17` | `SEARCH_FIRST` | `1B dsk`+`1B usr`+`36B FCB` | `1B rc` + `32B dir` |
| `18` | `SEARCH_NEXT` | `1B` (`00H`) | `1B rc` + `32B dirent` |
| `19` | `DELETE_FILE` | `1B user` + `36B FCB` | `1B rc` |
| `20` | `READ_SEQ` | `1B user` + `36B FCB` | `1B rc` + `36B FCB` + `128B` |
| `21` | `WRITE_SEQ` | `1B user` + `36B FCB` + `128B` | `1B rc` + `36B FCB` |
| `22` | `MAKE_FILE` | `1B user` + `36B FCB` | `1B rc` + `36B FCB` |
| `23` | `RENAME_FILE` | `1B user` + `36B FCB` (old+new) | `1B rc` |

---

## 5. Editor Buffer Transfer Semantics

### 5.1 Open Host File into `SE.COM` (`[Enter]` on File Entry)
1. If active document is modified (`DIRTY != 0`), prompt via Tier 2 modal
   (`Discard unsaved changes? [Y]es [N]o`).
2. Call `FNC 15` (`OPEN_FILE`) on selected 8.3 filename.
3. Call Host API `CLEAR_DOC` and set active filename metadata.
4. Loop `FNC 20` (`READ_SEQ`):
   - Stream 128-byte records, splitting lines on `CR`/`LF` (tolerating both
     `CRLF` and Unix `LF`), terminating on `0x1A` (CP/M EOF) or `rc != 0`.
   - Append each line via Host API `INSERT_LINE`.
   - Abort cleanly if `SE.COM` reports out-of-memory (display Tier 2 warning).
5. Close cleanly, send `FNC 65` (`LOGOFF`), and return to `SE.COM` editor view.

### 5.2 Save Active `SE.COM` Document to Host (`[S]` Save As)
1. Prompt for 8.3 target filename via Tier 2 modal input (pre-filled with
   current document name if valid 8.3).
2. Issue `FNC 19` (`DELETE_FILE`, ignore `FFH`) followed by `FNC 22`
   (`MAKE_FILE`).
3. Iterate lines `0..N-1` via Host API `READ_LINE`:
   - Pack line bytes + `\r\n` into 128-byte record buffer; flush each full
     record via `FNC 21` (`WRITE_SEQ`).
4. Pad final partial record with `0x1A` (`CPM_EOF_PAD`), flush via `FNC 21`,
   and finalize via `FNC 16` (`CLOSE_FILE`).
5. Display confirmation modal (`Saved CPNET:<FILENAME>`).

### 5.3 Virtual Namespace Convention (`CPNET:` vs. CP/M Drive Letters)
- `CPNET.PRL` MUST represent remote files using the explicit virtual prefix
  **`CPNET:`** (e.g., `CPNET:DOCA.TXT`, matching `FATFS.PRL`'s `FAT:`
  convention) rather than assigning a CP/M drive letter such as `K:` or `L:`.
- **Rationale**:
  1. `CPNET.PRL` does not hook CP/M BDOS (`0x0005`); displaying a CP/M drive
     letter (`K:`/`L:`) would falsely imply the drive is accessible from the
     CP/M shell prompt (`J>DIR L:`) and risks colliding with RomWBW `ASSIGN`
     drive mappings (`A:`..`P:`).
  2. A distinct drive letter does not isolate UART 1 hardware; preventing
     contention with resident `CPN12SER.LBR` is strictly enforced by the
     `BDOS Function 12` (`H & 0x02`) interlock in Section 3.1.
- CP/M drive letters (`A:`..`P:`, including `K:` for `CPN12SER.LBR`) remain
  exclusively reserved for real CP/M BDOS drives.

---

## 6. UI/UX Specification (`docs/UI_UX_DESIGN.md` Conformance)

`CPNET.PRL` strictly follows Tier 1 (full-screen centered workspace, `~` left
gutter, persistent Row 24 status bar) and Tier 2 (centered bordered modals).

### 6.1 Exact 80x24 Tier 1 Browser Layout (1:1 Grid)
```text
~
~
~
~                SE - CP/NET 1.2 Virtual Disk Browser (UART 1)
~
~    Link: [HBIOS Unit 1]    Volume: [CPNET: 00h/A:]    Files: [12]
~
~   ========================================================================
~   > DOCA.TXT          4 KB   |  OTHER.TXT         2 KB   |  NOTES.MD   1 KB
~     SE.COM           46 KB   |  PLUGIN.PRL        8 KB   |  ROT13.PRL  1 KB
~     BEAUTIFY.PRL      5 KB   |  DIFF.PRL         28 KB   |  README.TXT 4 KB
~     TEST1.ASM         2 KB   |  TEST2.ASM         3 KB   |  CONFIG.CFG 1 KB
~   ========================================================================
~
~   [Arrows]=Select  [Enter]=Open  [S]=Save  [D]=Del  [R]=Ren  [ESC]=Exit
~
~
~
~
 | (Untitled)     |  80x24 | CP/M  | Free: 96 KB     | Line    1/1    Col 0   |
```

### 6.2 Keybindings
| Key | Action |
| :--- | :--- |
| `Up`/`Down`/`Left`/`Right` | Navigate file grid |
| `Enter` | Open selected host file into `SE.COM` |
| `S` / `s` | Save active `SE.COM` document to host (`Save As` modal) |
| `D` / `d` | Delete selected host file (with `[Y]es / [N]o` confirm) |
| `R` / `r` | Rename selected host file (Tier 2 prompt) |
| `F5` / `L` | Refresh directory listing (`FNC 17`/`18`) |
| `ESC` | Send `LOGOFF` (`FNC 65`) and return to `SE.COM` |

### 6.3 Plugin Manager Actions (`ABOUT` & `CONFIG`)
- **Action 1 (`[A] About`)**: Centered Tier 2 modal displaying version,
  clean-room CP/NET 1.2 protocol notice, and HBIOS `CIO` driver info.
- **Action 2 (`[C] Config`)**: Centered Tier 2 modal allowing selection of:
  - **HBIOS Char Unit**: `1..7` (console unit excluded).
  - **Server ID (`DID`)**: `00h..FEh` (default `00h`).
  - **Client ID (`SID`)**: `01h..FFh` (default `FFh`).
  - **Handshake Timeout**: `1..5` seconds (default `2s`).

---

## 7. Build & Packaging Integration

1. Source file: `plugins/cpnet.asm` (single clean Z80 assembly module,
   modeled on `plugins/nextfs.asm`, strictly `<= 80` chars/line, Unix LF).
2. Add `CPNET.PRL` target to `plugins/build_plugins.py` (`--prl --far --8k`,
   dual-origin `0100H` / `0200H` via `z88dk-z80asm` + `tools/mkprl.py`).
3. Validate with `python3 check_plugin.py --all` and `python3 check_tpa.py`.

---

## 8. Four-Layer Verification Plan

1. **Layer 1 — Protocol & Dual-Server Oracle**:
   - Verify packet trace compatibility against `tests/hil/cpnet_server.py`
     (already proven against RomWBW `CPN12SER.LBR`) and optionally against
     an independent external CP/NET 1.2 server.
2. **Layer 2 — Edge-Case & Fault-Injection Tests**:
   - Boundary file sizes (`0 B`, `1 B`, `128 B`, `129 B`, `16 KB`, `32 KB`),
     empty directory, >32 files, corrupted `HCS`/`CKS` (`NAK` retry),
     dropped bytes, disconnected server, and `ESC` abort.
   - Verify resident-CP/NET interlock (`BDOS FNC 12` `H = 0x02`) and
     single-UART (`CIOCNT == 1`) refusal modals.
3. **Layer 3 — ABI, TPA & Dynamic Lifecycle**:
   - `check_plugin.py --all` PASS, `check_tpa.py SE.COM` (`+3,328 B`
     unchanged), `build_all_variants.py` 18/18 PASS.
   - Verify `DYNAMIC` load/unload reclaims Far RAM back to `Free: 96 KB`.
4. **Layer 4 — Physical RC2014 HIL Verification (PASSED)**:
   - `tests/hil/test_cpnet_plugin_hil.py`: 38/38 zero-NAK packets on `SE.COM`.
   - `tests/hil/test_cpnet_large_file_hil.py`: 24,576 B (512 lines, Extent 0
     -> Extent 1) Open/Edit/Save on `SE.COM` (403 packets, 100% SHA-256).
   - `tests/hil/test_cpnet_full_verification_hil.py`: Boundary files (0 B,
     1 B, 128 B, 129 B), Rename/Delete, `DYNAMIC` Far RAM reclamation,
     server-disconnect timeout recovery, and `SEC.COM` round-trip (100%
     SHA-256).

---

## 9. Future Extensions (Post-v1.0)

- **Linux Subdirectories & Long Filenames**: Add optional capability probe
  (`FNC >= 0x80`) negotiated between `CPNET.PRL` and `cpnet_server.py` while
  falling back seamlessly to standard 8.3 CP/NET 1.2 on third-party servers.
- **Direct `Ctrl+S` Save-Back**: Extend `SE.COM`'s `DOC_FAT_PATH` VFS hook
  with a `CPNET:` prefix so `Ctrl+S` saves directly back to the host server.
