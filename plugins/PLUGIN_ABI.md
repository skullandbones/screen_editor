# SE.COM Plugin Architecture & Application Binary Interface (ABI) Specification
**Version 1.4 (2026-09-29)**
*Modular Far RAM Slots (4K, 8K, 16K, 32K), CP/M 3 Standard & Headless VFS ABI*

This document specifies the technical architecture, binary packaging standards,
execution lifecycles, and Application Binary Interface (ABI) for modular plugins
running under **`SE.COM`** (the CP/M full-screen editor for RomWBW / RC2014).

---

## 1. Architectural Overview

`SE.COM` implements a modular plugin architecture based on the Digital Research
CP/M 3 (CP/M Plus) **Page-Relocatable (`.PRL`)** and **Overlay (`.OVL`)** binary
format standards.

```
+-------------------------------------------------------------------------+
| RomWBW Upper Common RAM (> 0x8000)                                      |
| - Fixed resident across all bank switches                               |
| - PLUGIN_HOST_API Vector Table & Inter-Bank Trampolines                 |
| - PLUGIN_REGISTRY (16 slots x 32 bytes = 512 bytes)                     |
| - ACTIVE_LINE_BUF (1,024 bytes) & ACTIVE_LINE_LEN                       |
+-------------------------------------------------------------------------+
                                   |
         +-------------------------+-------------------------+
         |                                                   |
         v                                                   v
+------------------------------------+   +------------------------------------+
| 0x0000 .. 0x7FFF: TPA Slot (5KB)   |   | 0x0000 .. 0x7FFF: Far RAM Banks    |
| - Overlays LINE_STORAGE (5,120 B)  |   | - Borrowed on-demand (32KB Banks)  |
| - 4KB or 8KB TPA plugins <= 5,120B |   | - Dynamic page-stepped allocation  |
| - Zero extra bytes of TPA RAM      |   | - 8K/16K/32K Far: Dedicated bank   |
| - On-the-fly PRL page relocation   |   | - Direct execution via RomWBW      |
| - Relocates to high_byte(TPA_SLOT) |   |   HB_BNKCALL proxy (0xFFF9)        |
+------------------------------------+   +------------------------------------+
```

### Execution Models & Size Classes

Plugins declare their size class in header metadata (`CAPABILITIES` bits 7..6):
- **4KB Plugins (`CAP_SIZE_4K = 0x0000`, `00b`)**: Payload <= 4096 bytes.
  Can execute either in the TPA overlay slot (`CAP_TPA_EXEC`) or in Far RAM
  (`CAP_FAR_EXEC`). Multiple 4KB plugins share a single 32KB Far RAM bank,
  sub-allocated into 4KB slots (`0x0000, 0x1000, 0x2000, ...`).
- **8KB Plugins (`CAP_SIZE_8K = 0x0040`, `01b`)**: Payload <= 8192 bytes.
  - **Far Execution (`CAP_FAR_EXEC`)**: Dynamically allocated a dedicated 32KB
    Far RAM bank borrowed on-demand from `EXT_BANK_TABLE`. Always executes at
    base page `0x00` (entry point `0x0100`).
  - **TPA Overlay Execution (`CAP_TPA_EXEC`)**: Permitted when total runtime
    footprint (`PROG_SIZE + BSS_SIZE`) <= 5,120 bytes (`LINE_STORAGE` limit,
    e.g. `BEAUTIFY.PRL`). Sub-allocates exact 256B pages (`PAGE_COUNT` pages)
    in shared Far RAM banks via first-fit page stepping, leaving unused pages
    free for other modules. At run time, code is relocated and copied into the
    resident TPA overlay slot at `0xB300`.
- **16KB Plugins (`CAP_SIZE_16K = 0x0080`, `10b`)**: Payload <= 16384 bytes.
  Strictly restricted from TPA overlay execution. Dynamically allocated a
  dedicated 32KB Far RAM bank borrowed on-demand from `EXT_BANK_TABLE`. Always
  executes at base page `0x00` (entry point `0x0100`).
- **32KB Plugins (`CAP_SIZE_32K = 0x00C0`, `11b`)**: Payload <= 32768 bytes.
  Heavyweight plugins (such as FAT filesystem drivers) requiring full 32KB
  Far RAM banks. Strictly restricted from TPA overlay execution. Dynamically
  allocated a dedicated 32KB Far RAM bank borrowed on-demand. Always executes
  at base page `0x00` (entry point `0x0100`).

---

## 2. CP/M 3 Binary File Format & Header Specification

All plugins are standard Digital Research CP/M 3 binary files consisting of:
1. **256-Byte Header** (`0x0000 .. 0x00FF`)
2. **Code & Initialized Data Image** (`PROG_SIZE` bytes, origin `0x0100`)
3. **Relocation Bitmap** (`.PRL` files only, `(PROG_SIZE + 7) // 8` bytes)

### 256-Byte Header Map

| Offset | Size | Type | Name | Description |
| :---: | :---: | :---: | :--- | :--- |
| `00h` | 1 | Byte | `RESERVED` | Zero |
| `01h..02h` | 2 | Word | `PROG_SIZE` | Code + Data size in bytes |
| `03h` | 1 | Byte | `RESERVED` | Zero |
| `04h..05h` | 2 | Word | `BSS_SIZE` | Uninitialized BSS size in bytes |
| `06h` | 1 | Byte | `RESERVED` | Zero |
| `07h..08h` | 2 | Word | `LOAD_ADDR` | `0000h` for PRL; base for OVL |
| `09h` | 1 | Byte | `RESERVED` | Zero |
| `0Ah..0Bh` | 2 | Word | `BIOS_LINK` | Zero (`0000h`) |
| `0Ch..1Bh` | 16 | String | `NAME` | ASCII uppercase plugin name |
| `1Ch..1Dh` | 2 | Word | `CAPABILITIES` | Capability bitflags |
| `1Eh..1Fh` | 2 | Word | `ABI_VERSION` | Target Plugin ABI (e.g. `0x0117`) |
| `20h` | 1 | Byte | `VER_MAJOR` | Plugin semantic major version (`0..255`) |
| `21h` | 1 | Byte | `VER_MINOR` | Plugin semantic minor version (`0..255`) |
| `22h` | 1 | Byte | `VER_PATCH` | Plugin semantic patch version (`0..255`) |
| `23h` | 1 | Byte | `VER_FLAGS` | Bit 0 (`0x01`) = version valid; 1..7 = 0 |
| `24h..2Fh` | 12 | ASCII | `VER_DATE` | Null-padded ISO date (`YYYY-MM-DD`) |
| `30h..37h` | 8 | ASCII | `VER_SHA` | 7-char lowercase git SHA + NUL (`00h`) |
| `38h..FFh` | 200 | Bytes | `PADDING` | Zero-filled padding to 256B |

> Independent plugin `MAJOR.MINOR` bases are curated in `plugins/VERSIONS.TXT`
> with separate `[cpm]` and `[linux]` sections. `tools/plugin_versions.py`
> resolves each plugin's `PATCH` count (`0..255`), ISO-8601 `DATE`, 7-char git
> `SHA`, and uncommitted `+<crc4>` state automatically from git commits
> touching that plugin's source files since its `MAJOR.MINOR` anchor commit
> (including retroactive history across legacy `X.Y.Z YYYY-MM-DD` entries).
> `tools/mkprl.py` and `plugins/fat/mkfatprl.py` stamp `0x20..0x37` into
> `.PRL`/`.OVL` headers, `check_plugin.py` enforces version/date/SHA parity,
> and `--strict` fails builds when any plugin has uncommitted edits.

### Capabilities Bitflags (`1Ch..1Dh`)

```
Bit: 15..9   8    7..6   5     4     3     2     1     0
    +------+----+------+-----+-----+-----+-----+-----+-----+
    | Rsvd |VFS | SIZE |CONF |ABOUT|MODAL|MUTAT| FAR | TPA |
    +------+----+------+-----+-----+-----+-----+-----+-----+
```

| Flag | Value | Description |
| :--- | :---: | :--- |
| `CAP_TPA_EXEC` | `0x0001` | Runs in TPA overlay slot (<= 5,120B limit). |
| `CAP_FAR_EXEC` | `0x0002` | Executes in Far RAM via `HB_BNKCALL`. |
| `CAP_DOC_MUTATE`| `0x0004` | Mutates document lines (re-render). |
| `CAP_MODAL_UI` | `0x0008` | Renders modal UI dialog or summary box. |
| `CAP_HAS_ABOUT`| `0x0010` | Implements modal About Screen (`ENTRY+3`).|
| `CAP_HAS_CONFIG`| `0x0020`| Implements Config Screen (`ENTRY+6`). |
| `CAP_SIZE_4K`  | `0x0000` | 4KB size class (<= 4096B payload, 00b). |
| `CAP_SIZE_8K`  | `0x0040` | 8KB size class (<= 8192B payload, 01b). |
| `CAP_SIZE_16K` | `0x0080` | 16KB size class (<= 16384B payload, 10b). |
| `CAP_SIZE_32K` | `0x00C0` | 32KB size class (<= 32768B payload, 11b). |
| `CAP_SIZE_MASK`| `0x00C0` | Mask for size class bits 7..6. |
| `CAP_HAS_VFS`  | `0x0100` | Implements Headless VFS Vector (`ENTRY+9`). |

### Relocation Bitmap (`.PRL` Only)

Following the code image is a bitstream of length `(PROG_SIZE + 7) // 8` bytes.
- Bit 7 of byte 0 corresponds to the first code byte (`ENTRY + 0`).
- Bit 0 of byte 0 corresponds to the eighth code byte (`ENTRY + 7`).
- A bit set to `1` indicates an **address high-byte** requiring relocation:
  $$\text{CodeByte} \leftarrow \text{CodeByte} + (\text{TargetPage} - 1)$$
  Where $\text{TargetPage} = \text{HighByte}(\text{LoadAddress})$.

---

## 3. Plugin Registry & Dynamic Far RAM Sub-Allocation

`SE.COM` maintains an active plugin registry in resident Common RAM
(`PLUGIN_REGISTRY`, 512 bytes). The table supports up to 16 loaded plugins
simultaneously (`PLUGIN_MAX_SLOTS = 16`), each described by a 32-byte
descriptor.

### 32-Byte Registry Entry Layout

| Field | Offset | Size | Description |
| :--- | :---: | :---: | :--- |
| `NAME` | `+0` | 12B | ASCII uppercase plugin name (<= 8 chars, NUL-padded) |
| `VER_MAJOR` | `+12` | Byte | Plugin major version (copied from header `20h`) |
| `VER_MINOR` | `+13` | Byte | Plugin minor version (copied from header `21h`) |
| `VER_PATCH` | `+14` | Byte | Plugin patch version (copied from header `22h`) |
| `VER_FLAGS` | `+15` | Byte | Version flags (`0x01` valid, from `23h`) |
| `PROG_SIZE` | `+16` | Word | Code + Data size in bytes (little-endian) |
| `LOAD_ADDR` | `+18` | Word | Load origin address (little-endian) |
| `CAPABILITIES` | `+20` | Word | 16-bit capability flags |
| `SLOT_STATE` | `+22` | Byte | `0` = Free, `1` = Loaded, `2` = Deferred |
| `EXEC_MODE` | `+23` | Byte | `0` = TPA Overlay, `1` = Far RAM |
| `FAR_BANK` | `+24` | Byte | Assigned Far RAM Bank ID (`0xFF` if deferred) |
| `BASE_PAGE` | `+25` | Byte | Base page in bank (`00h`, `10h`, etc.) |
| `SIZE_CLASS` | `+26` | Byte | `0` = 4KB, `1` = 8KB, `2` = 16KB, `3` = 32KB |
| `PAGE_COUNT` | `+27` | Byte | Allocated 256B pages (16, 32, 64, or 128) |
| `FILE_TYPE` | `+28` | Byte | `'P'` = PRL, `'O'` = OVL |
| `ABI_VERSION` | `+29` | Word | Plugin ABI version word |
| `LOAD_POLICY` | `+31` | Byte | `0` = `RESIDENT`, `1` = `DYNAMIC` |

### Dynamic Multi-Bank Allocation Algorithm

When a plugin is loaded (`LOAD_PLUGIN_BY_NAME` / `ALLOC_FAR_PLUGIN_SLOT`):
1. **Determine Page Requirement**:
   - 4KB class (`SIZE_CLASS 0`): 16 pages (4,096 bytes).
   - 8KB class (`SIZE_CLASS 1`):
     - Far execution (`CAP_FAR_EXEC`): 32 pages (8,192 bytes, dedicated bank).
     - TPA execution (`CAP_TPA_EXEC`): Exact payload pages:
       `PAGE_COUNT = (PAYLOAD_SECTORS + 3) / 2` (where payload includes code,
       data, and relocation bitmap). Sub-allocated dynamically.
   - 16KB class (`SIZE_CLASS 2`): 64 pages (16,384 bytes, dedicated bank).
   - 32KB class (`SIZE_CLASS 3`): 128 pages (32,768 bytes, dedicated bank).
2. **Sub-Allocation for 4KB Plugins & 8KB TPA Plugins**:
   - The editor scans all currently borrowed Far RAM banks recorded in
     `BORROWED_BANKS_TBL`.
   - Dynamic page-stepping tests candidate page ranges (`[C, C + E)`) across
     each borrowed bank using `IS_RANGE_FREE_IN_BANK`:
     - 4KB plugins step across 16-page slot boundaries (`C = 0, 16, 32, ...`).
     - 8KB TPA plugins step page-by-page (`C = 0, 1, 2, ..., 128 - E`) for
       an exact first-fit range.
   - If a free range of `PAGE_COUNT` pages is found, the plugin is assigned
     to that bank and base page `C`.
   - Remaining unallocated pages in that Far RAM bank remain completely free to
     accommodate other plugins.
   - If no borrowed bank has sufficient contiguous free pages, a new 32KB bank
     is borrowed via `BORROW_NEW_FAR_BANK` from RomWBW `EXT_BANK_TABLE` and base
     page `0x00` is allocated.
3. **Dedicated Bank Allocation for Far-Executing Plugins (8KB, 16KB & 32KB)**:
   - Dedicated Far plugins require dedicated 32KB banks to avoid address
     conflicts and eliminate the need for run-time code relocation.
   - The editor checks if any borrowed bank is completely free (`C=0, E=128`).
   - If not, a new 32KB bank is borrowed from `EXT_BANK_TABLE`.
   - The plugin is always placed at base page `0x00` (`LOAD_BASE_PAGE = 0`).
   - Because standard CP/M 3 `.PRL` files are assembled at origin `0100H`,
     executing at Far RAM `0x0000 + 0x0100 = 0x0100` allows the code to run
     directly with zero on-the-fly patching or relocation bias.

### Dynamic Bank Release Algorithm

When a plugin is unloaded (`UNLOAD_PLUGIN_SLOT`):
1. The 32-byte registry slot is cleared to zero and marked free.
2. The released slot's `FAR_BANK` identifier is retrieved.
3. All remaining active slots in `PLUGIN_REGISTRY` are scanned.
4. If any other active plugin still uses that Far RAM bank, the bank remains
   retained.
5. If no other active plugin uses the bank, `RELEASE_FAR_BANK` returns the
   32KB bank to RomWBW's `EXT_BANK_TABLE` and updates `BORROWED_BANKS_TBL`.
   This guarantees zero Far RAM leakage across load and unload cycles.

---

## 4. Plugin Calling Convention & Entry Jump Table

Plugins export entry points through a standard 3-entry or 4-entry jump table
located at the beginning of the code image (`base + 0x0100`):

```z80
    ORG 0100H

ENTRY:
    JP  PLUGIN_EXECUTE      ; +0: Main execution (Action 0)
    JP  PLUGIN_ABOUT        ; +3: Display About Screen (Action 1)
    JP  PLUGIN_CONFIG       ; +6: Display Configuration Screen (Action 2)
    JP  PLUGIN_VFS          ; +9: Headless VFS Operations (Action 3, Optional)
```

### Jump Table Offsets

| Offset | Action | Handler | Description | Required |
| :---: | :---: | :--- | :--- | :---: |
| `+0` | `0` | `PLUGIN_EXECUTE` | Default action | **Yes** |
| `+3` | `1` | `PLUGIN_ABOUT` | Modal About dialog | Optional |
| `+6` | `2` | `PLUGIN_CONFIG` | Interactive configuration screen | Optional |
| `+9` | `3` | `PLUGIN_VFS` | Headless VFS operations dispatcher | Optional |

If a plugin does not implement an optional action, its jump slot must contain:
```z80
    SCF                     ; Carry = 1 (Not implemented)
    RET
```
and the corresponding capability bit (`CAP_HAS_ABOUT`, `CAP_HAS_CONFIG`, or
`CAP_HAS_VFS`) must be left cleared (`0`) in the header.

---

## 5. Register State on Entry & Exit

### Entry Register State (Actions 0, 1, 2: Interactive / Modal)

| Register | State on Entry |
| :---: | :--- |
| `IX` | Pointer to `PLUGIN_HOST_API` vector table in Upper Common RAM. |
| `IY` | Pointer to `PLUGIN_HOST_API` vector table (identical to `IX`). |
| `SP` | Valid host stack pointer in Upper Common RAM. |
| `AF`, `BC`, `DE`, `HL` | Undefined (may be used without preserving). |

### Entry Register State (Action 3: Headless VFS Dispatcher)

| Register | State on Entry |
| :---: | :--- |
| `DE` | Pointer to 16-byte `FatVfsRequest` packet in Upper Common RAM. |
| `IX` | Entry address in Far RAM (`base + 0x0109`). |
| `IY` | Pointer to `PLUGIN_HOST_API` vector table. |
| `A` | Assigned Far RAM Bank ID (used by `HB_BNKCALL`). |
| `SP` | Valid host stack pointer in Upper Common RAM. |

### Exit Register State (All Actions)

| Register | Expected Return State |
| :---: | :--- |
| `A` | **Status / Buffer Modification Code**: |
| | Actions 0..2: `0x00`=Clean, `0x01`=Line, `0x02`=Doc, `0x03`=Loaded, |
| | `0xFF`=Err (`0x03` enters Editor Mode unmodified via API `+119`). |
| | Action 3: `VFS_STAT_OK` (`0x00`), or error code (`0x01`..`0xFF`). |
| `CY` | **Carry Flag (Success/Failure)**: |
| | `CY = 0`: Successful execution. |
| | `CY = 1`: Error occurred (`A` contains error code). |
| `BC`, `DE`, `HL`, `IX`, `IY` | Scratch (do not need to be preserved). |
| `SP` | Must be restored to the entry stack position. |

### 5.1 Formal Plugin ABI Version Query & Compatibility Negotiation

To guarantee mutual compatibility across revisions and prevent broken execution:

1. **Header ABI Version Declaration (`+1Eh..+1Fh`)**:
   - `HDR_ABI_VERSION` exports the 16-bit little-endian version (e.g. `0x0117`
     for v1.1.7). A value of `0x0000` indicates a legacy baseline plugin.
   - During `LOAD_PLUGIN_BY_NAME`, `SE.COM` asserts that `HDR_ABI_VERSION`
     does not exceed `HOST_API_VERSION` (`0x0117`). Incompatible plugins are
     rejected with load error code 5 (`LPBN_ABI_ERR`).

2. **Action 2 Ping & ABI Version Query (`ENTRY + 6`)**:
   - Standard ping calls pass token in `A` (e.g. `0x55` or `0x00`).
   - The plugin returns:
     - `A` = inverted token (`~A`, e.g. `0xAA`).
     - `BC` = `PLUGIN_ABI_VERSION` (e.g. `0x0117`).
     - `CY = 0` on success.

3. **Action 3 VFS Ping Query (`VFS_CMD_PING = 11`)**:
   - Passing `req->count = 0x0000` queries the plugin's ABI version.
   - The plugin populates `req->count` with `PLUGIN_ABI_VERSION` (`0x0117`),
     sets `BC = 0x0117`, clears `CY = 0`, and returns `req->status = 0`.

4. **Host Version Verification on Entry**:
   - Plugins receiving `IX` or `IY` must inspect `(IX + 2)` (`API_VERSION`).
   - If `(IX + 2)` is lower than the minimum required version (e.g. `0x0115`
     for NextCPM USERF gate), the plugin must return immediately with
     `CY = 1` and `A = 0xFF` rather than invoking unsupported vectors.

---

## 6. Host API Specification (`PLUGIN_HOST_API`)

`SE.COM` provides a fixed-structure API vector table residing in Upper Common
RAM (`> 0x8000`), guaranteed to remain mapped across all Far RAM bank switches.

```
PLUGIN_HOST_API (+0):
+-------------------------------------------------------------------------+
| Magic: "SE" (2B) | Version: 0097h (2B) | Active Line Ptrs & Lens (8B)   |
| Viewport Metrics: Cols, Rows (4B)                                       |
| Inter-Bank Trampolines: CHECKOUT, COMMIT, PUTC, PRINT_STR, GET_KEY...   |
| Block Selection Bounds & Configuration Pointers                         |
+-------------------------------------------------------------------------+
```

### Complete Host API Field & Vector Map

| Offset | Type | Name | Description |
| :---: | :---: | :--- | :--- |
| `+0` | String | `API_MAGIC` | Constant ASCII `"SE"` (`0x53, 0x45`). |
| `+2` | Word | `API_VERSION` | Host editor version (`0x0097`). |
| `+4` | Word | `PTR_ACTIVE_LINE` | Pointer to 1KB active line buffer. |
| `+6` | Word | `PTR_LINE_LEN` | Pointer to active line length word. |
| `+8` | Word | `PTR_CUR_ROW` | Pointer to current line word (0-based). |
| `+10` | Word | `PTR_TOTAL_LINES` | Pointer to total line count word. |
| `+12` | Word | `PTR_CUR_COL` | Pointer to cursor column word. |
| `+14` | Byte | `ACTIVE_COLS` | Screen width (`80` or `120`). |
| `+15` | Byte | `ACTIVE_CONTEXT` | Screen context ID (`0`..`6`). |
| `+16` | Byte | `ACTIVE_ROWS` | Screen height (`24` or `40`). |
| `+17` | Byte | `PLUGIN_MGR_SLOT`| Manager slot (`0`..`7`, or `0xFF`). |
| `+18` | Vector | `CALL_CHECKOUT_LINE` | Checkout document line `HL` to `DE`. |
| `+21` | Vector | `CALL_COMMIT_LINE` | Commit line `HL` from `DE` (len `BC`).|
| `+24` | Vector | `CALL_PUTC` | Output character in `A` to console. |
| `+27` | Vector | `CALL_PRINT_STR` | Output '$'-string at `DE` to console. |
| `+30` | Vector | `CALL_GET_KEY` | Blocking console key input into `A`. |
| `+33` | Vector | `CALL_SET_STATUS` | Set status bar message from `DE`. |
| `+36` | Word | `PTR_BLOCK_ACTIVE` | Pointer to block selection state byte. |
| `+38` | Word | `PTR_BLOCK_START` | Pointer to block start line word. |
| `+40` | Word | `PTR_BLOCK_END` | Pointer to block end line word. |
| `+42` | Word | `PTR_TAB_WIDTH` | Pointer to tab width byte (`4` or `8`).|
| `+44` | Word | `PTR_REGISTRY` | Pointer to 512B `PLUGIN_REGISTRY` table. |
| `+46` | Vector | `CALL_CHECK_KEY` | Non-blocking key check (`Z`/`NZ`). |
| `+49` | Vector | `CALL_CLEAR_DOCUMENT`| Reset document slots & buffer. |
| `+52` | Vector | `CALL_LOCATE_RC` | Cursor to Row `H`, Col `L`. |
| `+55` | Vector | `CALL_LOAD_PLUGIN` | Load plugin (`DE` = filename). |
| `+58` | Vector | `CALL_UNLOAD_SLOT` | Unload plugin in slot `A` (`0`..`15`). |
| `+61` | Vector | `CALL_REDRAW_BASE` | Redraw host screen for context in `A`. |
| `+64` | Vector | `CALL_OPEN_PLUGIN_UI`| Interactive plugin file selector UI. |
| `+67` | Vector | `CALL_SAVE_PLUGIN_CFG`| Save 512B plugin config from `DE`. |
| `+70` | Vector | `CALL_LOAD_PLUGIN_CFG`| Load 512B plugin config to `DE`. |
| `+73` | Vector | `CALL_RENDER_STATUS_BAR`| Render bottom status bar. |
| `+76` | Vector | `CALL_TERM_HIDE_CURSOR`| Hide hardware cursor. |
| `+79` | Vector | `CALL_TERM_SHOW_CURSOR`| Show hardware cursor. |
| `+89` | Word | `PTR_WORK_FCB` | Pointer to 36B WORK_FCB in host. |
| `+91` | Vector | `CALL_BDOS` | Call BDOS (C=func, DE=param). |
| `+94` | Word | `PTR_FAR_BDOS_DMA` | Common RAM DMA buffer (128B). |
| `+96` | Word | `PTR_FAR_BDOS_FCB` | Common RAM FCB buffer (36B). |
| `+98` | Vector | `CALL_SAVE_PLUGIN_UI` | Interactive Save modal (prefill DE).|
| `+101`| Vector | `CALL_VFS_EXEC` | Dispatch VFS packet (DE=packet). |
| `+104`| Word | `PTR_DOC_IS_FAT` | Pointer to export/target IS_FAT flag.|
| `+106`| Word | `PTR_FAT_DOC_UNIT` | Pointer to target FAT_UNIT (1B). |
| `+108`| Word | `PTR_FAT_DOC_PATH` | Pointer to target FAT_PATH (128B). |
| `+110`| Vector | `CALL_OPEN_COMPARE_UI`| Compare / Debug `.COM` (`DMA[0]=1`).|
| `+113`| Vector | `CALL_SAVE_ACTIVE_FILE`| Save currently active document. |
| `+116`| Vector | `CALL_HBIOS` | Invoke RomWBW HBIOS (`0xFFF0`) Bank 0. |
| `+119`| Vector | `CALL_OPEN_FILE_TARGET`| Open file in `FAR_BDOS_DMA` (A=0). |

---

## 7. Host Callback Function Details

### 1. `CHECKOUT_LINE` (`IX + 18`)
Fetches a line from the Far RAM document buffer into a designated RAM buffer.
- **Input**:
  - `HL` = Line index (`0` .. `DOC_TOTAL_LINES - 1`).
  - `DE` = Destination buffer address (must be in Common RAM `> 0x8000`).
- **Output**:
  - `BC` = Line length in bytes.
  - Line text copied to `DE`, terminated with null (`0x00`).
  - `CY = 0` on success; `CY = 1` if line index is out of bounds.

### 2. `COMMIT_LINE` (`IX + 21`)
Writes modified line text back into the Far RAM document buffer.
- **Input**:
  - `HL` = Line index (`0` .. `DOC_TOTAL_LINES - 1`).
  - `DE` = Source text buffer address (Common RAM `> 0x8000`).
  - `BC` = Line length in bytes.
- **Output**:
  - `CY = 0` on success; `CY = 1` on memory allocation failure.

### 3. `PUTC` (`IX + 24`)
Emits a single character to the console terminal.
- **Input**:
  - `A` = ASCII character code.
- **Preserves**: `BC`, `DE`, `HL`, `IX`, `IY`.

### 4. `PRINT_STR` (`IX + 27`)
Emits a string to the console terminal.
- **Input**:
  - `DE` = Pointer to string terminated with `$` (`0x24`).
- **Preserves**: `IX`, `IY`.

### 5. `GET_KEY` (`IX + 30`)
Reads a single character from the console (blocking).
- **Output**:
  - `A` = Character read.
- **Preserves**: `BC`, `DE`, `HL`, `IX`, `IY`.

### 6. `CHECK_KEY` (`IX + 46`)
Polls console for keyboard readiness without blocking.
- **Output**:
  - `Z = 1`: No character ready.
  - `NZ = 1`: Key is waiting in console buffer.
- **Preserves**: `BC`, `DE`, `HL`, `IX`, `IY`.

### 7. `SET_STATUS_MSG` (`IX + 33`)
Updates the status bar notification area with a custom message.
- **Input**:
  - `DE` = Pointer to null-terminated ASCII string (max 32 chars).
- **Preserves**: `IX`, `IY`.

### 8. `CLEAR_DOCUMENT` (`IX + 49`)
Resets the document slot allocator, sets `DOC_TOTAL_LINES` to 0, resets cursor,
clears dirty flags and line cache, preparing the host editor for streaming a
fresh document into Far RAM (e.g. via `COMMIT_LINE`).
- **Preserves**: `IX`, `IY`.

### 9. `RENDER_STATUS_BAR` (`IX + 73`)
Renders the standard host status bar on row `ACTIVE_ROWS` (geometry, format,
free memory, and position), matching the host screen layout.
- **Preserves**: `IX`, `IY`.

### 10. `CALL_HBIOS` (`IX + 116`)
Invokes the RomWBW HBIOS proxy (`0xFFF0`) safely from Bank 0 on behalf of a
Far RAM plugin (`SE.COM` and `SEC.COM`).
- **Rationale**: Calling `0xFFF0` directly from a Far RAM bank leaves a brief
  interrupt window if HBIOS returns with `EI` before Far RAM executes `DI`,
  allowing an IM1 (`0x0038`) interrupt to vector into unmapped Far RAM.
  `CALL_HBIOS` switches to `CPM_USER_BANK`, executes `CALL 0xFFF0`, runs `DI`
  before restoring `PLUGIN_FAR_BANK`, and returns cleanly with `0.0 us` Far
  RAM interrupt exposure.
- **Input**: Standard RomWBW HBIOS function registers (`B`, `C`, `DE`, `HL`).
- **Output**: HBIOS return registers (`AF`, `BC`, `DE`, `HL`).
- **Preserves**: `IX`, `IY`.

---

## 8. Plugin Authoring Guide & Template

Below is a complete, minimal template for a Z80 plugin implementing the
standard jump table with Execute, About, and Config screens:

```z80
;==============================================================================
; DEMOPLUG.ASM - Minimal SE.COM Plugin Example
;==============================================================================
    ORG 0100H

;------------------------------------------------------------------------------
; Standard 3-Entry Jump Table
;------------------------------------------------------------------------------
ENTRY:
    JP  CMD_EXECUTE         ; +0: Main Run Action
    JP  CMD_ABOUT           ; +3: Modal About Screen
    JP  CMD_CONFIG          ; +6: Interactive Config Screen

;------------------------------------------------------------------------------
; Action 0: Main Execution
;------------------------------------------------------------------------------
CMD_EXECUTE:
    ; Verify Host API Magic "SE"
    LD  A,(IX+0)
    CP  'S'
    JR  NZ,EXEC_ERR
    LD  A,(IX+1)
    CP  'E'
    JR  NZ,EXEC_ERR

    ; Example: Display status message
    LD  DE,STR_MSG_DONE
    CALL CALL_HOST_STATUS

    XOR A                   ; A = 0 (Clean, document unmodified)
    OR  A                   ; CY = 0 (Success)
    RET

EXEC_ERR:
    LD  A,0FFH
    SCF                     ; CY = 1 (Error)
    RET

;------------------------------------------------------------------------------
; Action 1: Modal About Screen
;------------------------------------------------------------------------------
CMD_ABOUT:
    LD  DE,STR_ABOUT_BOX
    CALL CALL_HOST_PRINT
    CALL CALL_HOST_GETKEY   ; Wait for user keypress

    XOR A                   ; A = 0 (Clean)
    OR  A                   ; CY = 0 (Success)
    RET

;------------------------------------------------------------------------------
; Action 2: Interactive Configuration Screen
;------------------------------------------------------------------------------
CMD_CONFIG:
    LD  DE,STR_CONFIG_BOX
    CALL CALL_HOST_PRINT
    CALL CALL_HOST_GETKEY   ; Process configuration input

    XOR A                   ; A = 0 (Clean)
    OR  A                   ; CY = 0 (Success)
    RET

;------------------------------------------------------------------------------
; Helper Wrappers for Host API (via IX)
;------------------------------------------------------------------------------
CALL_HOST_PRINT:
    PUSH IX
    POP  HL
    LD   BC,27              ; Offset +27: PRINT_STR
    ADD  HL,BC
    JP   (HL)

CALL_HOST_GETKEY:
    PUSH IX
    POP  HL
    LD   BC,30              ; Offset +30: GET_KEY
    ADD  HL,BC
    JP   (HL)

CALL_HOST_STATUS:
    PUSH IX
    POP  HL
    LD   BC,33              ; Offset +33: SET_STATUS_MSG
    ADD  HL,BC
    JP   (HL)

;------------------------------------------------------------------------------
; Strings & UI Data
;------------------------------------------------------------------------------
STR_MSG_DONE:   DB  "[Demo Plugin Executed]", 0

STR_ABOUT_BOX:
    DB  13,10,"  +------------------------------------+"
    DB  13,10,"  |        Demo Plugin for SE.COM      |"
    DB  13,10,"  +------------------------------------+"
    DB  13,10,"  | Version: v0.1.0 (2026-09-23)       |"
    DB  13,10,"  | Compatible with SE.COM >= v0.9.7   |"
    DB  13,10,"  +------------------------------------+"
    DB  13,10,"  |     Press any key to continue      |"
    DB  13,10,"  +------------------------------------+",13,10,"$"

STR_CONFIG_BOX:
    DB  13,10,"  +------------------------------------+"
    DB  13,10,"  |       Demo Plugin Configuration    |"
    DB  13,10,"  +------------------------------------+"
    DB  13,10,"  | 1. Option A : [ON]                 |"
    DB  13,10,"  | 2. Option B : [OFF]                |"
    DB  13,10,"  +------------------------------------+"
    DB  13,10,"  |     Press any key to continue      |"
    DB  13,10,"  +------------------------------------+",13,10,"$"

    END
```

---

## 9. Building & Packaging Plugins

Plugins are compiled and packaged using the project's build utilities:

```bash
# 1. Dual assembly for relocation bitmap generation:
../../tools/romwbw_src/Tools/Linux/uz80as -q plugin.asm plugin_100.bin
# (Assemble identical source at ORG 0200H)
../../tools/romwbw_src/Tools/Linux/uz80as -q plugin_200.asm plugin_200.bin

# 2. Package into Digital Research CP/M 3 .PRL with capabilities:
python3 tools/mkprl.py \
    --name MYPLUGIN \
    --code-100 plugin_100.bin \
    --code-200 plugin_200.bin \
    --output MYPLUGIN.PRL \
    --has-about \
    --has-config \
    --size 16k \
    --caps 0x0077
```

---

## 10. Headless VFS Application Binary Interface (Action 3)

Heavyweight storage drivers (such as `FATFS.PRL`) export a headless Virtual
File System (VFS) interface at `ENTRY + 9` (Action 3). This enables `SE.COM`
to perform background filesystem operations (directory enumeration, file load,
file save, block insert, and block save) without lower TPA RAM consumption.

### 16-Byte `FatVfsRequest` Packet Map

| Offset | Type | Field | Description |
| :---: | :---: | :--- | :--- |
| `+0` | Byte | `cmd` | Command opcode (`VFS_CMD_*`). |
| `+1` | Byte | `unit` | HBIOS disk unit (`0`..`7`, or `0xFF` for default). |
| `+2` | Byte | `status` | Output return status code (`VFS_STAT_*`). |
| `+3` | Byte | `flags` | Option flags (`VFS_FLAG_*`). |
| `+4` | Word | `path` | Pointer to null-terminated DOS path in Upper RAM. |
| `+6` | Word | `buffer` | Pointer to data buffer in Upper RAM (`> 0x8000`). |
| `+8` | Word | `buffer_size` | Maximum capacity (in bytes or entry count). |
| `+10` | Word | `count` | Output count (entries read, lines read/written). |
| `+12` | Word | `start_line` | Range start line (0-indexed) for block save. |
| `+14` | Word | `end_line` | Range end line (inclusive) for block save. |

### VFS Command Opcodes (`cmd`)

| Code | Constant | Description |
| :---: | :--- | :--- |
| `0` | `VFS_CMD_PROBE_MOUNT` | Probe/mount filesystem on requested unit. |
| `1` | `VFS_CMD_LIST_DIR` | Enumerate directory entries into 13B records. |
| `2` | `VFS_CMD_LOAD_FILE` | Stream text file lines into host document. |
| `3` | `VFS_CMD_SAVE_FILE` | Export entire host document to text file. |
| `4` | `VFS_CMD_SAVE_RANGE` | Export line range start_line..end_line. |
| `5` | `VFS_CMD_OPEN_FILE` | Open file for sector/chunk streaming. |
| `6` | `VFS_CMD_READ_CHUNK` | Read up to buffer_size bytes into buffer. |
| `7` | `VFS_CMD_CLOSE_FILE` | Close active streaming file handle. |
| `8` | `VFS_CMD_GET_DEF_UNIT` | Query default HBIOS unit into unit field. |
| `9` | `VFS_CMD_SET_DEF_UNIT` | Set default HBIOS unit from unit field. |
| `10` | `VFS_CMD_WRITE_CHUNK` | Write buffer_size bytes from buffer. |
| `11` | `VFS_CMD_PING` | Ping headless VFS service in Far RAM. |

### VFS Return Status Codes (`status`)

| Code | Constant | Description |
| :---: | :--- | :--- |
| `0` | `VFS_STAT_OK` | Operation completed successfully. |
| `1` | `VFS_STAT_NOT_FOUND` | Specified file or directory path was not found. |
| `2` | `VFS_STAT_DISK_ERR` | Physical media error or FatFs error. |
| `3` | `VFS_STAT_BUFFER_FULL`| Output buffer capacity reached. |
| `4` | `VFS_STAT_INV_UNIT` | Specified HBIOS unit index is invalid. |
| `5` | `VFS_STAT_READ_ONLY` | Volume or file is write-protected. |
| `6` | `VFS_STAT_EOF` | End of file reached during chunk streaming. |
| `255` | `VFS_STAT_UNSUPPORTED`| Unrecognized command opcode. |

### 13-Byte Directory Record Format

When executing `VFS_CMD_LIST_DIR`, entries are written sequentially into
`buffer` as 13-byte fixed records:
- **Files**: 8 characters name (space-padded), `.` at offset 8, 3 characters
  extension (space-padded), null (`\0`) at offset 12.
- **Directories**: 8 characters name (space-padded), `/` at offset 8, 3 spaces,
  null (`\0`) at offset 12.
- **Parent Directory**: If not in the root directory, `"..      /   \0"` is
  provided for navigating up the directory tree.

---

## 11. Standalone Far RAM Modular Subsystem: Plugin Manager (`PLUGIN.PRL`)

To maximize available TPA RAM for text editing and reduce core binary footprint,
the interactive **Plugin Manager UI** and the **Context-Aware `Ctrl+P` Modal
Subsystem** are extracted from `SE.COM` into a standalone 8KB Far RAM modular
plugin: **`PLUGIN.PRL`**.

### Architecture & Capabilities

`PLUGIN.PRL` is packaged as an 8KB Far RAM modular plugin:
```bash
python3 tools/mkprl.py -n PLUGIN -o plugins/PLUGIN.PRL \
    --size 8k --far --modal --has-about --bss 128 \
    plugins/plugin_100.bin plugins/plugin_200.bin
```
- **Capabilities Word**: `0x005A`
  (`CAP_FAR_EXEC | CAP_MODAL_UI | CAP_HAS_ABOUT | CAP_SIZE_8K`).
- **Memory Allocation**: Resident in a dedicated 32KB Far RAM bank
  (`PLUGIN_MGR_BANK`), borrowed on-demand via `BORROW_PLUGIN_MGR_BANK`
  from RomWBW's `EXT_BANK_TABLE`.
- **Bank Isolation**: `PLUGIN_MGR_BANK` is strictly isolated from
  `BORROWED_BANKS_TBL` and protected by an explicit guard in
  `IS_RANGE_FREE_IN_BANK`. User plugin slots (`0`..`7`) never allocate within
  `PLUGIN_MGR_BANK`, preventing bank collisions and in-place corruption during
  concurrent plugin loading.
- **Dynamic Bank Stealing Policy**: RomWBW systems provide up to 4 application
  banks. `BORROW_NEW_FAR_BANK` allows borrowing down to 0 extra document banks
  when no document is actively being edited (`IN_EDITOR_MODE == 0`). When
  actively editing (`IN_EDITOR_MODE != 0`), Bank 0 (`EXT_BANK_TABLE[0]`) is
  strictly preserved for resident text storage.
- **Entry Jump Table**:
  - `ENTRY + 0`: Action 0 — Full-Screen Interactive Plugin Manager
    (`DO_PLUGIN_MANAGER`).
  - `ENTRY + 3`: Action 1 — Context-Aware Modal Dialog (`DO_CONTEXT_POPUP`).
  - `ENTRY + 6`: Action 2 — Modal About Dialog (`DO_PLUGIN_ABOUT`).
- **Trampoline Context Switching**: Host trampolines (`TRAMP_LOAD_PLUGIN`,
  `TRAMP_UNLOAD_SLOT`, `TRAMP_REDRAW_BASE`) preserve caller Far RAM banks
  across inter-bank transitions to guarantee re-entrant execution between
  `PLUGIN.PRL` and user plugin slots.

---

## 12. ZX Spectrum Next NextCPM MMU Plugin Architecture (SE_NEXT.COM)

Under CP/M Plus on the ZX Spectrum Next (NextCPM), `SE_NEXT.COM` utilizes the
Z80N hardware Memory Management Unit (MMU) instead of RomWBW HBIOS bank calls.
NextCPM operates in Mode 1 (NextReg `0x03 = 1`), dividing the 64KB Z80 address
space into eight 8KB memory slots configured by NextRegs `0x50` through `0x57`.

### 12.1 NextCPM Memory Map & MMU Slots

```text
+------+----------------+---------+----------+---------------------------------+
| Slot | Address Range  | NextReg | Mode 1   | Contents / Allocation Role      |
+------+----------------+---------+----------+---------------------------------+
|  0   | 0x0000..0x1FFF |  0x50   | Fixed    | CP/M Page 8: TPA Origin (0x100) |
|      |                |         | (Page 8) | HAL low vectors, relocator      |
+------+----------------+---------+----------+---------------------------------+
|  1   | 0x2000..0x3FFF |  0x51   | Fixed    | CP/M Page 9: Local TPA RAM      |
|      |                |         | (Page 9) | Core editor code (non-pageable) |
+------+----------------+---------+----------+---------------------------------+
|  2   | 0x4000..0x5FFF |  0x52   | Pageable | CP/M Page 10: Local TPA RAM     |
|      |                |         | (Page 10)| Text engine routines            |
+------+----------------+---------+----------+---------------------------------+
|  3   | 0x6000..0x7FFF |  0x53   | Pageable | Safe Far RAM Plugin Window      |
|      |                |         | (Page 11)| Normal: Page 11 (Browser/Plugin)|
|      |                |         | (Paged)  | Exec: Far RAM Page (0x6100 base)|
+------+----------------+---------+----------+---------------------------------+
|  4   | 0x8000..0x9FFF |  0x54   | Pageable | CP/M Page 12: Local TPA RAM     |
|      |                |         | (Page 12)| Editor state & search tables    |
+------+----------------+---------+----------+---------------------------------+
|  5   | 0xA000..0xBFFF |  0x55   | Pageable | CP/M Page 13: Local TPA RAM     |
|      |                |         | (Page 13)| LOCAL_STACK, Host API vectors   |
+------+----------------+---------+----------+---------------------------------+
|  6   | 0xC000..0xDFFF |  0x56   | Pageable | Common Page 6: Common RAM       |
|      |                |         | (Page 6) | LINE_STORAGE (0xBA00..0xCE00)   |
+------+----------------+---------+----------+---------------------------------+
|  7   | 0xE000..0xFFFF |  0x57   | Pageable | Common Page 7: CP/M BIOS / BDOS |
|      |                |         | (Page 7) | System vectors, USERF call gate |
+------+----------------+---------+----------+---------------------------------+
```

### 12.2 Port `0x1FFD` Unlock & Dual-Mode MMU Banking

1. **+3 All-RAM Override Unlock**:
   NextCPM executes CP/M TPA Bank 1 in Spectrum `+3` All-RAM mode
   (`Port 0x1FFD = 0x01`), which maps 8KB pages `0x00..0x07` across Slots
   `0..7` and overrides NextRegs `0x50..0x57`. Clearing `Port 0x1FFD` to `0x00`
   from resident Slot 5 (`>= 0xA000`, fixed Bank 2 page `0x05`) unlocks
   NextRegs `0x50..0x57` so all four low slots (`0x0000..0x7FFF`) become fully
   pageable while Slot 5 (`LOCAL_STACK` and Host API trampolines) and Common
   Slots `6..7` (`0x06`, `0x07`) remain intact. Writing `Port 0x1FFD = 0x01`
   restores CP/M TPA Bank 1 in a single `OUT` instruction.
2. **Interrupt Discipline (`DI`)**:
   All Far RAM execution runs with interrupts disabled (`DI`) so NextCPM's
   50 Hz IM1 ISR cannot restore Bank 1 pages over an active Far RAM plugin.
   Host API trampolines (`NEXT_BNKSEL`) restore TPA Bank 1 and enable `EI`
   before entering host routines, BDOS, or BIOS, then re-disable interrupts
   and remap the active plugin before returning.
3. **Dual-Mode Dispatch**:
   - **4K / 8K Far Plugins** (`CAP_SIZE_4K` / `CAP_SIZE_8K`, bit 7 of
     `HDR_CAPABILITIES_LO == 0` or sub-allocated): relocated at load time to
     Slot 3 (`0x6100..0x7FFF`) via `NEXT_RELOCATE_FAR_PRL` while Slots `0..2`
     remain mapped to TPA pages `0x00..0x02`.
   - **16K / 32K Far Plugins** (`CAP_SIZE_16K` / `CAP_SIZE_32K`, `BASE_PAGE=0`
     and bit 7 of `HDR_CAPABILITIES_LO == 1`, e.g. `FILEMGR.PRL`): loaded
     un-relocated across all four 8KB pages of their dedicated Far RAM bank
     and mapped into Slots `0..3` (`0x0000..0x7FFF`) via
     `NEXT_MAP_SLOTS03_BANK_A` to execute natively at `0x0100..0x7FFF`.

### 12.3 Far RAM Plugin Execution (`NEXT_BNKCALL`)

When invoking a Far RAM plugin on `SE_NEXT.COM`:
1. **Nested State Preservation**:
   `NEXT_BNKCALL` pushes the active 2-byte banking state
   `(NEXT_CURRENT_SLOT3_FAR_PAGE, NEXT_ACTIVE_IS_32K)` (stored in Slot 5
   Common RAM) onto `LOCAL_STACK`, enabling nested calls such as 32K
   `FILEMGR.PRL` -> `TRAMP_VFS_EXEC` -> 8K `NEXTFS.PRL`.
2. **Physical Page & Mode Detection**:
   Computes the entry 8KB page
   `NEXT_FAR_RAM_BASE + (A * 4) + (H >> 5)` and maps it into Slot 3 to inspect
   `HDR_CAPABILITIES_LO` (`0x601C`) when `H == 0x01`:
   - Bit 7 clear (4K/8K): records `NEXT_CURRENT_SLOT3_FAR_PAGE` with
     `NEXT_ACTIVE_IS_32K = 0` and adjusts entry `HL` into Slot 3 (`0x6100`).
   - Bit 7 set (16K/32K): sets `NEXT_ACTIVE_IS_32K = 1`, maps all four 8KB
     pages of Bank `A` into Slots `0..3` (`NEXT_MAP_SLOTS03_BANK_A`), and
     invokes `HL = IX` (`0x0100 + action * 3`) natively.
3. **Context Restoration**:
   Upon completion, `NEXT_BNKCALL` pops the outer banking state, restores TPA
   Bank 1 via `Port 0x1FFD = 0x01`, enables `EI`, and preserves `AF/BC/DE/HL`.

### 12.4 Resident Slot 0 Relocation (`NEXT_RELOCATE_FAR_PRL`)

For 4K/8K Far-only `.PRL` plugins, because `LOAD_PLUGIN_BY_NAME` executes in
Slot 3, relocation is delegated to `NEXT_RELOCATE_FAR_PRL` in Slot 0:
- Executes from resident Slot 0 (Page 0), unaffected by Slot 3 mapping.
- Maps the plugin Far RAM page into Slot 3 via `NEXT_MAP_SLOT3_PAGE_A`.
- Applies the CP/M 3 PRL relocation bitmask with bias `0x60` to `0x6100`.
- Restores TPA Bank 1 before returning to `plugin_mgr.asm`.
16K/32K Far plugins (`LOAD_SIZE_CLASS >= 2`) skip both trailing bitmap loading
and relocation, running directly from `0x0100` in Slots `0..3`.

### 12.5 NextCPM BIOS USERF Inter-Mode Call Gate

Plugins accessing native NextZXOS filesystems (such as `NEXTFS.PRL`) invoke
NextCPM BIOS Function 30 (USERF subfunction `C=1`) via `TRAMP_NEXTCPM_USERF`:
- **Register Protocol**: NextZXOS syscall registers (`AF, BC, DE, HL`) are
  passed via alternate register sets (`AF', BC', DE', HL'`), with primary
  register `C = 1`.
- **Interrupt Requirement (`EI`)**: Calls to NextZXOS kernel services must
  execute with interrupts enabled (`EI`). Low-level NextZXOS SD card SPI
  drivers rely on 50 Hz timer interrupts to service transfer completion;
  disabling interrupts causes an indefinite spin-wait loop.
- **Dual-Mode Far RAM Restoration**: Because NextCPM BIOS restores default
  CP/M pages upon return, `TRAMP_NEXTCPM_USERF` disables interrupts (`DI`) and
  restores either Slots `0..3` (when `NEXT_ACTIVE_IS_32K == 1`) or Slot 3
  (`NEXT_CURRENT_SLOT3_FAR_PAGE`) before returning to the plugin caller.



---

## 13. 64-Bit Linux Shared Object (.so) Plugin Architecture

### 13.1 Preference for Loadable .so Plugins Over Built-in Plugins
On all 64-bit Linux SE variants (C `se-linux`, C++ `se-cpp`, Rust `se-rs`,
Python `se-py`, Pascal `se-pas`, Ada `se-ada`, Algol 68 `se-a68`, Go `se-go`,
Fortran `se-for`, Perl `se-pl`, Common Lisp `se-lisp`, Java `se-java`),
built-in plugins (hardcoded in-memory plugin logic linked into the editor core)
should be strictly avoided in preference to using loadable `.so` shared
library plugins.

All plugin functionality must be packaged as external shared libraries
adhering to the canonical 64-bit System V C ABI specification defined in
`src/include/se_plugin_abi.h`.

### 13.2 Canonical Plugin Descriptor Contract (`se_plugin_desc_t`)
Every compliant `.so` plugin must export a single public symbol:
```c
const se_plugin_desc_t *se_plugin_get_descriptor(void);
```
The descriptor provides:
- `uint32_t magic`: `0x4C504553` (`"SEPL"` in little-endian format).
- `uint16_t abi_version`: `0x0117` (SE Plugin ABI Version 1.17).
- `uint16_t capabilities`: Bitmask combining capability flags
  (`SE_CAP_DOC_MUTATE`, `SE_CAP_LINE_MUTATE`, `SE_CAP_MODAL_UI`,
  `SE_CAP_HAS_ABOUT`, `SE_CAP_HAS_CONFIG`, `SE_CAP_HAS_VFS`).
- `char name[16]`: Null-terminated ASCII plugin name (e.g. `"WORDCNT"`).
- `char description[48]`: Null-terminated brief description.
- Action entry points: `execute`, `about`, `config`, `vfs_dispatch`.

Each `.so` plugin declares its auto-resolved version and git metadata via
`SE_PLUGIN_DECLARE_VERSION_META(...)` from `src/include/se_plugin_abi.h` (zero
ABI break; `SE_PLUGIN_ABI_VERSION` remains `0x0117`), sourced from the
`[linux]` section of `plugins/VERSIONS.TXT` via generated per-plugin headers
(`plugins/ver_gen/ver_linux_<name>.h`, plus `plugins/plugin_versions.h`):
```c
SE_PLUGIN_DECLARE_VERSION_META(SE_LNX_PLUG_VER_WORDCNT_STR,
                               SE_LNX_PLUG_VER_WORDCNT_META)
```
This macro:
- Embeds the NUL-terminated semver string (e.g. `"0.1.2\0"`) into read-only ELF
  section `.se_version` (`SE_PLUGIN_VER_SECTION`) for static inspection and
  exports `const char *se_plugin_get_version(void)` returning that exact string.
- Embeds the NUL-terminated git provenance string
  `"<sha> <YYYY-MM-DD>[ +<crc4>]\0"` into read-only ELF section
  `.se_version_meta` (`SE_PLUGIN_VER_META_SEC`) for offline verification by
  `tools/plugin_versions.py --summary linux [--strict]`.

Hosts resolve `se_plugin_get_version` via `dlsym()` and display `"--"` when
absent on legacy `.so` binaries. Static tooling falls back to `objdump`
disassembly (x86-64 `lea` and AArch64 `adrp`/`add`/`adr`) on legacy `.so`
binaries lacking `.se_version`.

### 13.3 Dynamic Autoloading & Slot Disciplines
Host implementations initialize all 8 plugin slots to inactive (`active = 0`,
`is_builtin = 0`). During startup, `plugin_autoload_mgr()` inspects
`PLUGIN.CFG` (probing `plugins/PLUGIN.CFG` followed by `./PLUGIN.CFG`):
- **Missing `PLUGIN.CFG`**: If `PLUGIN.CFG` is not found, no plugins are loaded
  (all 8 slots remain inactive and empty, matching CP/M-80 behavior).
- **Present `PLUGIN.CFG`**: ONLY plugins explicitly configured via `SLOT0=`..
  `SLOT7=` are resolved across the active `SEARCH_PATH` and loaded into their
  assigned slots. Unassigned slots remain strictly empty.
- **Auto-Probe**: Defaulting to disabled (`0`), `AUTO_PROBE=1` may be
  explicitly declared in `PLUGIN.CFG` to allow unoccupied slots among 0..3 to
  fall back to probing canonical default plugins (`wordcnt.so`, `rot13.so`,
  `beautify.so`, `markdown.so`).

### 13.4 Linux Native Plugin Configuration File (`PLUGIN.CFG`) Specification
All 12 Linux SE variants share a unified, human-readable configuration file
(`PLUGIN.CFG`) with full functional parity to the CP/M-80 persistence model:

1. **Discovery Hierarchy**:
   - Host examines `plugins/PLUGIN.CFG` first.
   - If not found, host falls back to `./PLUGIN.CFG`.
   - On save, `plugins/PLUGIN.CFG` is written if directory `plugins/` exists;
     otherwise `./PLUGIN.CFG` is created.

2. **Configuration Directives**:
   - `SEARCH_PATH`: Colon-separated list of directories searched for `.so`
     files (e.g. `SEARCH_PATH=plugins:/usr/local/lib/se/plugins:.`).
     If set to `default` or omitted, defaults to `plugins:./plugins:.`.
   - `AUTO_PROBE`: Integer (`1` or `0`). When enabled (`1`), unoccupied slots
     fall back to probing canonical plugins (`wordcnt.so`, `rot13.so`,
     `beautify.so`, `markdown.so`, `asmconv.so`). Defaults to `0` (disabled)
     to enforce strict configuration loading.
   - `SLOT0`..`SLOT7`: Assigned shared library filename or path for slots 0..7.
     Empty assignment indicates a free slot.

3. **Search Path Resolution Algorithm**:
   - If a path contains `/` (absolute or relative, e.g. `./rot13.so`), probe
     directly via `access(path, R_OK)`.
   - Otherwise, iterate each directory in `SEARCH_PATH` in order:
     probe `<dir>/<name>`, `<dir>/<name>.so`, and `<dir>/<lower(name)>.so`.
   - For backward compatibility with CP/M `PLUGIN.CFG` files, `.PRL` and
     `.OVL` extensions are automatically mapped to `<lower(name)>.so`.

4. **Interactive Plugin Manager Editing (`[P]` Workspace)**:
   - Keystroke `S` / `s`: Serializes the current active configuration to
     `PLUGIN.CFG` and presents the centered Tier 2 modal pop-up
     `Save Plugin Configuration` (`[Saved to PLUGIN.CFG]`).
   - Keystroke `P` / `p`: Opens modal prompt to edit the runtime `SEARCH_PATH`.

### 13.5 Assembler Dialect Converter Plugin (`ASMCONV.PRL` / `asmconv.so`)
- **Size Class**: 8KB Far RAM Slot (`CAP_SIZE_8K`, `01b`) with TPA overlay
  compatibility (< 5,120 bytes runtime footprint).
- **Capabilities**: `0x005E` (`SE_CAP_FAR_RAM | SE_CAP_MODAL_UI |`
  `SE_CAP_DOC_MUTATE | SE_CAP_HAS_ABOUT`).
- **Features**: Token heuristic dialect auto-detection (M80, z88dk, sjasmplus,
  DRI MAC), mixed-dialect anomaly detection, whole-file batch harmonization
  (`[H]`), and step-through resolution with live `[Tab]` flip/toggle.

---

## 14. Provider-Routed CP/NET Headless VFS Interface (`CPNET.PRL` Action 4)

To allow `FILEMGR.PRL` (whether `DYNAMIC` or `RESIDENT`) to optionally browse
and bidirectionally copy files with `CPNET.PRL`, `SE.COM`'s `TRAMP_VFS_EXEC`
(`Host API +101`) supports provider routing via `VFS_REQ_FLAGS` (`+3`):

- **`VFS_REQ_FLAGS` bit 7 (`0x80`, `VFS_FLAG_CPNET`)**:
  - `0`: Routes `VFS_EXEC_REQUEST` to the FAT / NextFS VFS driver (`ENTRY + 9`).
  - `1`: Routes `VFS_EXEC_REQUEST` to `CPNET.PRL` (`ENTRY + 12`, Action 4).
  - Low bits (`0x01` = `VFS_CMD_OPEN_FILE` write mode,
    `0x02` = `VFS_CMD_LIST_DIR` wildcard filter) remain reserved for
    per-command options.
- **RESIDENT Slot Enforcement**:
  - If `CPNET.PRL` is absent from `PLUGIN_REGISTRY`: returns
    `VFS_REQ_STATUS = 0xFE` (`VFS_STAT_NOT_INSTALLED`), `CY = 1`.
  - If `CPNET.PRL` is configured as `DYNAMIC` (not loaded in its own Far RAM
    bank, or shares the caller's bank): returns `VFS_REQ_STATUS = 0xFD`
    (`VFS_STAT_NEED_RESIDENT`), `CY = 1`. `FILEMGR.PRL` displays a centered
    Tier 2 modal instructing the user to set `CPNET.PRL` to `RESIDENT`.
- **Supported `CPNET.PRL` Action 4 VFS Opcodes**:
  - `1` (`VFS_CMD_LIST_DIR`), `5` (`VFS_CMD_OPEN_FILE`),
    `6` (`VFS_CMD_READ_CHUNK`), `7` (`VFS_CMD_CLOSE_FILE`),
    `8` (`VFS_CMD_GET_DEF_UNIT`), `9` (`VFS_CMD_CREATE_FILE`),
    `10` (`VFS_CMD_WRITE_CHUNK`), `11` (`VFS_CMD_DELETE_FILE`),
    `12` (`VFS_CMD_RENAME_FILE`).

---

## 15. Authenticated Remote BASH Terminal (`CP/NET-TERM v1.0` / `TERM.PRL`)

`TERM.PRL` (8KB `DYNAMIC` Far RAM plugin, `Caps = 0x007A`, zero Bank 0 TPA)
provides an authenticated interactive VT100 remote BASH terminal over the
existing CP/NET 1.2 serial link (`HBIOS UART 1` or resident `BDOS 66/67`).

### 15.1 DRI-Compliant Extension Framing (`FMT = 0x80` / `0x81`)
- To avoid any collision with CP/M 2.2 or MP/M II BDOS functions under
  `FMT = 0x00`, `CP/NET-TERM v1.0` uses the DRI-reserved user-defined format
  bytes:
  - Request: `FMT = 0x80` (`FMT_EXT_REQ`)
  - Response: `FMT = 0x81` (`FMT_EXT_RESP`)
- Wire framing reuses standard DRI CP/NET 1.2 framing
  (`ENQ/ACK/SOH..HCS/STX..ETX/CKS/EOT`) and coexists cleanly with concurrent
  `FMT = 0x00` virtual disk traffic.

### 15.2 Function Codes (`FNC = 0x10..0x16`)
| `FNC` | Name | Request Payload | Response Payload |
| :---: | :--- | :--- | :--- |
| `0x10` | `TERM_PROBE` | `'T','M',1,0` | `[rc,'T','M',1,0,caps,auth]` |
| `0x11` | `TERM_CHAL` | `[0x00]` | `[rc,sess,nonce(16B)]` |
| `0x12` | `TERM_AUTH` | `[sess,mode,ul,u,pl,wp]` | `[rc]` |
| `0x13` | `TERM_OPEN` | `[sess,cols,rows,tl,t]` | `[rc]` |
| `0x14` | `TERM_IO` | `[sess,tx_len,tx...]` | `[rc,flags,rx_len,rx...]` |
| `0x15` | `TERM_RESIZE` | `[sess,cols,rows]` | `[rc]` |
| `0x16` | `TERM_CLOSE` | `[sess]` | `[rc]` |

- `caps` bit 0 (`0x01`): remote shell enabled (`--enable-shell` opt-in).
- `mode = 0x01`: nonce-whitened password (`pass[i] ^ nonce[i % 16]`). Plaintext
  password buffers in `TERM.PRL` BSS are zeroed immediately after transmission.
- `flags` bit 0 (`0x01`): `FLAG_MORE_DATA`; bit 1 (`0x02`): `FLAG_SHELL_EOF`.
- `MAX_RX_CHUNK = 112` bytes, fitting safely within both 256B HBIOS buffers and
  the 128B Common RAM `FAR_BDOS_DMA` buffer used by `BDOS 66/67`.

### 15.3 Host Security Controls (`bridgeSC131.sh` / `bridgeRC2014.sh`)
- Disabled by default (`TERM_PROBE` returns `caps = 0x00`, `TERM_ERR_DISABLED`).
- Enabling `--enable-shell` on `bridgeSC131.sh` or `bridgeRC2014.sh`
  automatically binds the TCP bridge to `127.0.0.1` instead of `0.0.0.0`.
- Authenticates against Linux PAM (`libpam.so.0`, default) or a salted SHA-256
  auth file (`--shell-auth-file`), unconditionally refuses `root` (UID 0), and
  enforces per-SID 3-strike exponential lockout.

---

## 16. Authenticated CP/NET-GIT Client (`CP/NET-GIT v1.0` / `GIT.PRL`)

`GIT.PRL` (16KB `DYNAMIC` Far RAM plugin, `Caps = 0x00BA`, zero Bank 0 TPA)
and standalone `GIT.COM` (`tools/git_cpm/git.asm`) offload real Git repository
operations to the Linux CP/NET host while keeping CP/M workspace files
synchronized with IEEE CRC32 delta verification.

### 16.1 Function Codes (`FMT = 0x80` / `0x81`, `FNC = 0x20..0x27`)
| `FNC` | Name | Request Payload | Response Payload |
| :---: | :--- | :--- | :--- |
| `0x20` | `GIT_PROBE` | `[0x00]` | `[rc,'G','T',1,0,caps,nrepos]` |
| `0x21` | `GIT_META` | `[sess,which,off16,tag]` | `[rc,flags,tot16,chunk...]` |
| `0x22` | `GIT_HASH` | `[sess,sub,...]` | `[rc,up,dn,del,f0,f1]` / item |
| `0x23` | `GIT_PUT` | `[sess,sub,...]` | `[rc]` (0=start,1=data,2=end) |
| `0x24` | `GIT_GET` | `[sess,sub,...]` | `[rc,sz32,crc32]` / chunk |
| `0x25` | `GIT_EXEC` | `[sess,sub,...]` | `[rc,exit,flags,blen,br...]` |
| `0x26` | `GIT_OUT` | `[sess,off16]` | `[rc,flags,tot16,chunk...]` |
| `0x27` | `GIT_INIT` | `[sess,tl,tag,rl,repo]` | `[rc]` |

- **Mandatory Authentication**: `FNC = 0x21..0x27` require an authenticated
  session established via shared `FNC = 0x11` (`TERM_CHAL`) and `FNC = 0x12`
  (`TERM_AUTH`, nonce-whitened). Unauthenticated requests return `0x01`.
- **Upper-Only `8.3` Eligibility**: Only flat uppercase CP/M `8.3` files
  (`^[A-Z0-9_$-]{1,8}(\.[A-Z0-9_$-]{1,3})?$`) are synchronized; lowercase
  filenames and subdirectories remain Linux-only.
- **Native `SE.COM` Commit Editor**: `GIT.PRL` creates/opens `GITMSG.TMP` via
  Host API `+119` (`TRAMP_OPEN_FILE_TARGET`, returning `A = 3`). On re-entry,
  `GITMSG.TMP` is streamed via `FNC = 0x25 (sub = 0)`, stripped of `#` comment
  lines, attached with `-F`, and auto-deleted on exit code `0`.
- **Atomic Sync & Protection**: Downloads write to `GIT.$$$`, verify IEEE
  CRC32 before renaming, and never erase `.PRL`, `.OVL`, `.GIT`, or `.TMP`.
- **Host Bridge Integration (`bridgeSC131.sh` & `bridgeRC2014.sh`)**:
  - `bridgeSC131.sh` defaults to `/dev/ttyUSB0` (`:7003`, RTS/CTS) and
    `/dev/ttyUSB1` (`:7004`, `--no-rtscts` for Z180 `ASCI1`).
  - `bridgeRC2014.sh` defaults to `/dev/ttyACM0` (`:7001`, RTS/CTS) and
    `/dev/ttyACM1` (`:7002`, RTS/CTS for Z80 `SIO1`; `--no-cpnet` for raw HIL).
  - Both scripts accept `--enable-git`, `--git-root <dir>`, `--enable-shell`,
    `--shell-user`, and `--shell-auth-file`, automatically binding the TCP
    bridge to `127.0.0.1` whenever Git or Shell is enabled.
