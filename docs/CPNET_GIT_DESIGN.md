# CP/NET-GIT Design Specification (`GIT.PRL` & `GIT.COM`)

**Status**: Implemented & Verified (RC2014 & SC131 Hardware)
**Target Platforms**: RC2014 / SC131 (RomWBW CP/M 2.2, HBIOS UART 1 / CP/NET)
**Related Specifications**: `docs/UI_UX_DESIGN.md`, `plugins/PLUGIN_ABI.md`,
`plugins/term.asm`, `tests/hil/cpnet_term.py`, `tests/hil/cpnet_server.py`

---

## 1. Executive Overview

CP/NET-GIT brings real Git version control to CP/M 2.2 workspaces (such as
Drive `J:` on RC2014 and SC131 hardware) by offloading Git execution to the
connected Linux host over the existing CP/NET Port B serial link while keeping
the CP/M working tree synchronized automatically.

Native Z80 Git is impractical due to TLS, zlib packfile compression, SHA-1/256
object graphs, and TPA memory limits. Conversely, the Linux host already runs
`tests/hil/cpnet_server.py`, has full Git and SSH/HTTPS credentials, and
supports DRI user-defined CP/NET extension framing (`FMT=0x80` / `FMT=0x81`,
proven by `TERM.PRL`).

CP/NET-GIT exposes one shared host service (`cpnet_git.py`) to two CP/M
frontends:

1. **`GIT.PRL`** (16KB Far RAM `DYNAMIC` plugin for `SE.COM`):
   - Interactive pseudo-command-line input box (`git > [ ... ]`) with command
     history and scrollable output viewport.
   - Support for editing multi-line commit messages and command text bodies
     directly in `SE.COM` via `GITMSG.TMP` and Host API `+119` (`Ctrl+E`).
   - Multi-repo switching (`Ctrl+R`) and automatic buffer reload if `checkout`,
     `pull`, or `restore` modifies the currently open file in `SE.COM`.
2. **`GIT.COM`** (~3–4 KB standalone CP/M transient utility in `tools/git_cpm`):
   - Direct CCP invocation (`J> GIT STATUS`, `J> GIT COMMIT -M "msg"`,
     `J> GIT CHECKOUT DEV`, `J> GIT SYNC`, `J> GIT @SE_PROJ LOG`) and
     `SUBMIT` build-script integration.

---

## 2. Core Design Principles & Filename Eligibility

### 2.1 CP/M-First Workflow
Projects originate natively on CP/M Drive `J:` (or any user area/drive) and
are backed by standard Git repositories on the Linux host. Because the Linux
repositories are completely standard Git repos, remotes (`colossus`, GitHub),
branches, tags, merges, and diffs work unmodified on Linux.

### 2.2 Strict Uppercase `8.3` Eligibility Rule (MANDATORY)
Only files matching strict uppercase CP/M `8.3` at the repository root (or
configured `SUBDIR=`) participate in CP/M synchronization and `FILES.GIT`:

```text
^[A-Z0-9_$-]{1,8}(\.[A-Z0-9_$-]{1,3})?$
```

- **Any filename containing lowercase characters is ignored** by the CP/M sync
  layer (`Makefile`, `README.md`, `.gitignore`, `build.py`, `notes.txt`).
- **Any nested subdirectory path is ignored** unless explicitly targeted via
  `SUBDIR=` in `CONFIG.GIT`.
- **Rationale**:
  1. Eliminates Linux case-sensitivity vs. CP/M uppercase case-folding bugs.
  2. Allows Linux host tooling (`Makefile`, `README.md`, `tests/`, `.github/`)
     to coexist cleanly in the same Git repo alongside CP/M sources
     (`MAIN.ASM`, `DEFS.INC`, `BUILD.SUB`, `CONFIG.GIT`).
  3. Guarantees exact 1:1 lossless filename mapping (`J:MAIN.ASM` <->
     `MAIN.ASM`) with zero filename mangling or lookup tables.

### 2.3 Text vs. Binary Normalization
- **Text Files** (default when no NUL byte `0x00` is present in the first
  4,096 bytes and not marked binary in `.gitattributes`):
  - `CP/M -> Linux`: Strip trailing CP/M EOF padding (`0x1A`) and convert
    `CRLF` (`\r\n`) to Unix `LF` (`\n`).
  - `Linux -> CP/M`: Convert Unix `LF` (`\n`) to `CRLF` (`\r\n`) when
    `EOL=CRLF` is set in `CONFIG.GIT` (default).
- **Binary Files** (NUL byte detected or `.gitattributes` binary):
  - Transferred verbatim with exact byte length (padded to 128-byte CP/M
    records only on CP/M disk write).

---

## 3. Configuration & Manifest Architecture (`CONFIG.GIT` & `FILES.GIT`)

A single CP/M drive (such as `J0:`) often holds `SE.COM`, `*.PRL` plugins,
`SE.COM` example files, and one or more user projects simultaneously. To avoid
hybrid-file cross-repo pollution and eliminate manual ignore lists, CP/NET-GIT
separates version-controlled per-repo config from host-synthesized CP/M state.

### 3.1 Per-Repo `CONFIG.GIT` (Linux Source of Truth, Version-Controlled)
Each Linux Git repository contains its own single-section `CONFIG.GIT` file
(valid `8.3`, version-controlled only inside that repo):

Example in `my_z80_app/CONFIG.GIT`:
```ini
[MYPROJ]
EOL=CRLF
AUTOSYNC=1
```

Example in `screen_editor/CONFIG.GIT`:
```ini
[SE_PROJ]
SUBDIR=examples
EOL=CRLF
AUTOSYNC=1
```

Supported keys per `[TAG]` section:
- `SUBDIR=<relpath>`: Optional subdirectory inside the Linux repo mapped to
  the CP/M drive (default: repo root `.`).
- `EOL=CRLF|LF`: Line-ending conversion mode for text files (default: `CRLF`).
- `AUTOSYNC=1|0`: Enable automatic pre/post-command sync (default: `1`).

### 3.2 Hybrid `CONFIG.GIT` on CP/M Drive (Host-Synthesized)
The Linux `cpnet_git.py` service scans its configured repositories, reads each
repository's `CONFIG.GIT`, and synthesizes a merged hybrid `CONFIG.GIT` on the
CP/M drive while preserving the local `ACTIVE=<TAG>` selector:

```ini
; Auto-synthesized by CP/NET-GIT host service (do not commit hybrid copy)
ACTIVE=MYPROJ

[SE_PROJ]
SUBDIR=examples
EOL=CRLF
AUTOSYNC=1

[MYPROJ]
EOL=CRLF
AUTOSYNC=1
```

- The hybrid `CONFIG.GIT` on `J:` is **never** committed wholesale into any
  repository.
- Updating a repo refreshes only its own `[TAG]` block in the CP/M hybrid
  `CONFIG.GIT`.

### 3.3 Auto-Generated `FILES.GIT` on CP/M Drive (Host-Synthesized Allowlist)
`FILES.GIT` is generated automatically by the Linux host from `git ls-files`
for every registered repo (filtered by the strict uppercase `8.3` rule) and
grouped under matching `[TAG]` sections:

```ini
; Auto-generated by CP/NET-GIT from git ls-files (never committed)
[SE_PROJ]
HELLO.ASM
DEFS.INC

[MYPROJ]
MAIN.ASM
SPRITES.INC
BUILD.SUB
```

- **Replaces `IGNORE.GIT`**: Because sync operates strictly on the allowlist
  under the active `[TAG]`, `SE.COM`, `*.PRL`, `*.OVL`, `PLUGIN.CFG`, scratch
  files, and other repos' files are completely ignored by default.
- **Collision Detection**: While synthesizing `FILES.GIT`, the host checks for
  duplicate `8.3` filenames across active `[TAG]` sections on the same drive.
  If a collision is detected (e.g., `DEFS.INC` present in both `[SE_PROJ]` and
  `[MYPROJ]`), the host flags a collision warning and blocks destructive
  overwrites until resolved.

---

## 4. Bidirectional Incremental Synchronization

Full-drive copies over 115,200 baud UART are unnecessary. CP/NET-GIT performs
delta-only synchronization using `(filename, size, crc32)` comparison.

### 4.1 Pre-Command Sync (`CP/M -> Linux`)
Triggered automatically (when `AUTOSYNC=1`) before working-tree inspection or
staging commands (`status`, `diff`, `add`, `commit`, `stash`):

1. CP/M client reads the active `[TAG]` file list from `FILES.GIT` (plus any
   explicit uppercase `8.3` filename argument in `git add <FILE>`).
2. Client computes local `(size, crc32)` for each listed file on the current
   drive/user and exchanges the compact digest list via `GIT_HASH_LIST`.
3. Host returns only the subset of filenames whose digest differs from the
   Linux working tree (or are newly added).
4. Client streams only those modified/new files via `GIT_PUT_FILE`.
5. Host normalizes text files (`CRLF -> LF`, strip `0x1A`) and writes them into
   the target Linux working tree before invoking `git`.

### 4.2 Post-Command Sync (`Linux -> CP/M`)
Triggered automatically after tree-mutating commands (`checkout`, `switch`,
`pull`, `reset`, `restore`, `revert`, `merge`, `stash pop`, `init`):

1. Host snapshots eligible uppercase `8.3` file digests before and after
   running `git`.
2. Host reports `FLAG_MUTATED` along with three delta lists:
   - `ADDED_OR_MODIFIED`: Files to stream down via `GIT_GET_FILE`.
   - `DELETED`: Tracked files removed by Git to erase on CP/M.
   - `SKIPPED_COUNT`: Count of lowercase/nested host-only files ignored.
3. Client writes updated files to the current CP/M drive/user, erases only
   files listed in `DELETED` that belong to the active `[TAG]`, and refreshes
   `FILES.GIT` and hybrid `CONFIG.GIT` via `GIT_SYNC_META`.
4. In `GIT.PRL`, if the currently open `SE.COM` file was modified by sync,
   `GIT.PRL` sets a reload notice or prompts to reload the editor buffer.

### 4.3 Hard Safety Invariants
1. **Two-Tier Protected File Policy**:
   - **Always-Protected Control/Scratch Files**: `CONFIG.GIT`, `FILES.GIT`,
     `GITMSG.TMP`, and `GIT.$$$` are NEVER synced, added, overwritten by user
     payloads, or deleted under any mode.
   - **Protected CP/M System Tools**: `SE.COM`, `GIT.COM`, `PLUGIN.CFG`,
     `*.PRL`, and `*.OVL` are excluded from sync, addition, and deletion in
     all normal repositories. Attempting `GIT ADD <tool>` without override
     fails fast with an explicit protected-file error instead of Git's
     misleading `pathspec` error.
   - **Dedicated `CPMTOOLS` Override (`GIT.COM --TOOLS`)**: When the active
     repository tag is strictly `CPMTOOLS` (via `GIT USE CPMTOOLS` or
     `@CPMTOOLS`), passing `--TOOLS` sets `FLAG_HASH_TOOLS` (`0x04` on
     `FNC_GIT_HASH`) and `FLAG_EXEC_TOOLS` (`0x08` on `FNC_GIT_EXEC`) to
     enable binary-safe staging, committing, syncing, and fresh-drive
     checkout of CP/M system tools (`SE.COM`, `GIT.COM`, `PLUGIN.CFG`,
     `*.PRL`, `*.OVL`) without requiring Xmodem. `GIT.COM` itself is still
     never deleted by post-sync (only atomically updated via `GIT.$$$`).
2. **Collision Guard**: A repo sync MUST refuse to overwrite a file currently
   owned by another `[TAG]` in `FILES.GIT`.
3. **Atomic Write Safety**: On CP/M, download to a temporary file (`GIT.$$$`)
   and rename upon complete CRC verification before replacing the target file.
4. **Binary Record Fidelity**: Binary extensions (`.COM`, `.PRL`, `.OVL`,
   `.OBJ`, `.LIB`, `.BIN`, `.REL`, `.SYS`, `.SPR`, `.NEX`, `.DAT`) and files
   containing NUL bytes bypass `0x1A` EOF truncation and CRLF translation,
   and are padded to 128-byte CP/M sector boundaries with `0x00` bytes.

---

## 5. CP/NET-GIT Wire Protocol (`FMT=0x80` / `FMT=0x81`)

CP/NET-GIT reuses the DRI user-defined CP/NET framing proven in `TERM.PRL`
(`FMT_EXT_REQ = 0x80`, `FMT_EXT_RESP = 0x81`), allocating function codes
`0x20..0x27` so there is zero collision with CP/M BDOS (`FMT=0x00`) or
`TERM.PRL` (`0x10..0x16`).

### 5.1 Function Code Table

| FNC | Name | Purpose |
| :---: | :--- | :--- |
| `0x20` | `GIT_PROBE` | Query protocol version, auth flags, repo count |
| `0x21` | `GIT_SYNC_META` | Stream synthesized `CONFIG.GIT` + `FILES.GIT` |
| `0x22` | `GIT_HASH_LIST` | Exchange `(name, size, crc32)` delta tables |
| `0x23` | `GIT_PUT_FILE` | Upload modified CP/M file in <=112B chunks |
| `0x24` | `GIT_GET_FILE` | Download updated Linux file in <=112B chunks |
| `0x25` | `GIT_EXEC` | Start `git <args>` (with optional body text) |
| `0x26` | `GIT_READ_OUT` | Poll/stream stdout/stderr + exit status |
| `0x27` | `GIT_INIT_REPO` | Create fresh Linux repo + `CONFIG.GIT` |

- **Chunk Size**: Maximum payload per packet is `112` bytes, fitting safely
  inside both 256-byte HBIOS buffers and 128-byte BDOS 67 DMA buffers.
- **Transport Dual-Support**: Identical to `TERM.PRL` — supports direct RomWBW
  HBIOS UART 1 (`TRAMP_HBIOS 0FFF0H`, zero TPA) and resident CP/NET BDOS 66/67.

### 5.2 Host Security Model (`cpnet_git.py`)
- **Mandatory Authentication (REQUIRED)**: Authentication is strictly
  mandatory whenever `--enable-git` is active. Clients MUST authenticate via
  the shared `FMT=0x80` PAM / auth-file challenge-response handshake
  (`FNC=0x11` `CHALLENGE` -> `FNC=0x12` `AUTH`, identical to `TERM.PRL`)
  to obtain a valid session token before invoking `FNC=0x21..0x27`. Any
  unauthenticated call (except `0x20` `GIT_PROBE`) is rejected with
  `GIT_ERR_AUTH` (`0x01`), and repeated failures trigger brute-force lockout.
- **No Shell Execution & Non-Interactive Guard**: Commands MUST execute via
  `subprocess.run(["git", ...], shell=False, stdin=subprocess.DEVNULL)` with
  parsed argv tokens and `GIT_EDITOR=false`, `EDITOR=false`, `VISUAL=false`,
  `GIT_TERMINAL_PROMPT=0`, and `GIT_PAGER=cat` so bare `git commit` or remote
  prompts fail immediately instead of hanging the CP/NET server.
- **Root Containment**: All repository paths resolve strictly inside
  `--git-root <dir>`; symlinks escaping root and `..` traversals are rejected.
- **Dangerous Flag Blocking**: Reject `-c` / `--config-env` overrides that
  execute arbitrary host binaries (e.g. `core.sshCommand`, `core.fsmonitor`,
  `core.pager`, `alias.*`, `credential.helper`).

### 5.3 Volatile CP/M Session Token Cache (`GIT.COM` One-Time Login)
Because `GIT.COM` is a CP/M transient `.COM` utility (`ORG 0100H`) whose TPA
memory is discarded upon exit to CCP, re-entering credentials on every command
is avoided via a volatile, zero-disk opaque token cache:

1. **Token Issuance (`FNC=0x12` `AUTH`)**:
   - Upon successful PAM or auth-file login, `CpnetTermService` generates an
     8-byte cryptographically random `token = os.urandom(8)` and returns
     `[TERM_OK, 0, token[0..7]]` (10 bytes; backward-compatible with clients
     that only inspect bytes `0..1`).
   - `GIT.COM` scrubs its plaintext `PASS_BUF` immediately after XOR whitening
     and never stores the password anywhere in CP/M RAM or on disk.

2. **Volatile CP/M Memory Slot (`CCP_BASE - 16`)**:
   - `GIT.COM` computes `SES_ADDR = ((0x0007) - 9) * 256 + 0xF0` (`0xCFF0` on
     RomWBW where `BDOS = 0xD800` and `CCP = 0xD000`) and stores a 16-byte
     checksummed record:

   ```text
   Offset  Size  Field
   ------  ----  -----------------------------------------------------------
   +0..3    4B   ASCII magic "GITS" (47h, 49h, 54h, 53h)
   +4       1B   Host SESS_ID (1..250)
   +5..12   8B   Host-issued random opaque session token (never password)
   +13..14  2B   Reserved (00h, 00h)
   +15      1B   2's-complement 8-bit checksum (sum of bytes 0..15 == 0)
   ```

   - **Zero `SE.COM` TPA Impact**: `SE.COM` ends at `BSS_END = 0xCD00`, leaving
     752 bytes of free Bank 0 RAM below `0xCFF0`. Neither `SE.COM` nor
     `check_tpa.py` is affected (`SE.COM` retains its full `+2,816 B` headroom).
   - **Survives Warm Boots**: RomWBW `WBOOT` (`JP 0000H`, `SE.COM` exit,
     `Ctrl-C`) reloads CCP (`0xD000..0xD7FF`) and Page Zero (`0x0000..0x004F`)
     without disturbing `0xCFF0..0xCFFF`, so the session persists across
     `SE.COM`, `PIP`, `Z80ASM`, and normal CP/M commands.

3. **Session Resume, Reboot Detection & Logout (`FNC=0x20` `GIT_PROBE`)**:
   - `sub = 0x00` (`[0]`): Plain capability probe (no cached session).
   - `sub = 0x01` (`[1, sess_id, token(8), ticks_u32(4)]`): Resume probe.
     `GIT.COM` attaches its cached token and current 32-bit RomWBW HBIOS 50 Hz
     uptime counter (`BF_SYSGET / SYSGET_TIMER`, or `0` if unavailable). The
     host verifies `hmac.compare_digest(sess.token, token)`, checks idle TTL
     (`--git-session-ttl`, default `1800s`; `0` disables caching), and checks
     that `ticks_u32` has not rolled backward (`ticks_u32 < last_cpm_ticks`).
     If valid, the host sets `CAP_RESUMED` (`0x10`) in `caps` and `GIT.COM`
     skips the login prompt; otherwise `GIT.COM` wipes `0xCFF0..0xCFFF` and
     prompts for credentials.
   - `sub = 0x02` (`[2, sess_id, token(8), ticks_u32(4)]`): Sent right after a
     fresh login to bind the initial CP/M boot tick count on the host.
   - `sub = 0x03` (`[3, sess_id, token(8)]`): Sent by `GIT LOGOUT` to revoke
     the host session immediately after wiping `0xCFF0..0xCFFF`.

4. **Automatic Invalidation Guarantees**:
   - **Power cycle / cold boot**: Volatile RAM loses `"GITS"` magic.
   - **Hardware reset button / `REBOOT.COM`**: RomWBW `HB_START` resets
     `SYSGET_TIMER` to `0`, so the host detects tick rollback and revokes the
     session even when static SRAM retains `0xCFF0..0xCFFF`.
   - **Idle timeout / bridge restart**: Sessions live only in `cpnet_server.py`
     RAM and expire after `--git-session-ttl` idle seconds or bridge restart.
   - **Explicit logout**: `J> GIT LOGOUT` immediately clears CP/M RAM and
     revokes the host session.

---

## 6. `GIT.PRL` UI/UX Specification (`SE.COM` Plugin)

Conforms to `docs/UI_UX_DESIGN.md` (80x24 classic and 120x40 wide layouts).

### 6.1 Primary 80x24 Viewport Layout
```text
 [GIT] Repo:MYPROJ   Branch:main   Drive:J0:   Sync:Auto   Files:3
--------------------------------------------------------------------------------
 On branch main
 Changes not staged for commit:
   modified:   MAIN.ASM

 diff --git a/MAIN.ASM b/MAIN.ASM
 --- a/MAIN.ASM
 +++ b/MAIN.ASM
 @@ -12,4 +12,5 @@
  START:  LD HL, MSG
 +        CALL PRINT_Z
          RET



--------------------------------------------------------------------------------
 git > [ commit -m "Add PRINT_Z call"                                         ]
 [Enter] Run  [Up/Dn] Hist  [^E] Edit Body  [^R] Repo  [^K] Help  [Esc] Exit
 Sync: J0: -> Linux (1 file, 1,240 B) | Exit: 0 | 2 host-only files skipped
 | GIT.PRL        |  80x24 | CP/M  | ^K: Help        | Repo:MYPROJ            |
```

### 6.2 Keybindings & Editable Command / Commit Bodies
- **Pseudo-Command-Line Input (`Row 21`)**:
  - Standard line editing (`Left`/`Right`, `Home`/`End`, `Backspace`, `Del`),
    `Up`/`Down` through an 8-entry command history ring, `Enter` to execute.
  - Supports shorthand commands (`status`, `diff`, `add MAIN.ASM`, `commit`,
    `log -n 10 --oneline`, `checkout dev`, `branch`, `push`, `pull`, `sync`,
    `init NEWPROJ`).
- **Multi-Line Commit / Command Body Editing (`Ctrl+E` via `SE.COM`)**:
  - Pressing `Ctrl+E` prepares `GITMSG.TMP` on the active CP/M drive/user
    (pre-seeded with `# Enter Git commit message` comment lines if absent)
    and invokes `SE.COM` Host API `+119` (`TRAMP_OPEN_FILE_TARGET`),
    returning `A = 3` (`EPT_DOC_LOADED`) to open `GITMSG.TMP` directly in
    `SE.COM`'s native editor.
  - After editing and saving (`Ctrl+S`), returning to `GIT.PRL` via `Ctrl+P`
    automatically detects `GITMSG.TMP` (displaying `[Body: GITMSG.TMP]` in
    the status bar), attaches its contents (stripping `#` comment lines) to
    `GIT_EXEC` (`-F`), and deletes `GITMSG.TMP` upon successful completion.
  - `GITMSG.TMP` is unconditionally excluded from repo sync and `FILES.GIT`.
- **Scrollable Output Viewport (`PgUp` / `PgDn`)**:
  - Stores up to 4 KB of command output in Far RAM BSS for scrolling through
    `git log` and `git diff` results.
- **Repo Switcher (`Ctrl+R`)**:
  - Tier-2 centered modal listing `[TAG]` entries from `CONFIG.GIT` with active
    marker (`>`). Selecting a tag updates `ACTIVE=` and refreshes status.
- **Help Modal (`Ctrl+K`)**:
  - Tier-2 centered modal documenting all keybindings and sync behavior.

### 6.3 Memory Footprint Target
- **Size Class**: `16K` Far RAM `DYNAMIC` plugin (`~5–7 KB` Z80 code +
  `~7 KB` BSS for 4 KB output scrollback, 1 KB `CONFIG.GIT`/`FILES.GIT` cache,
  512 B command history, auth/session state, and DMA transfer buffers).
- **Bank 0 TPA Impact**: `0` bytes (runs entirely in Far RAM via `SE.COM`
  trampoline).

---

## 7. `GIT.COM` Standalone CP/M Command (`tools/git_cpm/`)

For quick terminal workflows and `SUBMIT` automation outside `SE.COM`:

```text
J> GIT STATUS
J> GIT DIFF MAIN.ASM
J> GIT ADD MAIN.ASM
J> GIT COMMIT -M "Fix UART polling loop"
J> GIT COMMIT -F MSG.TXT
J> GIT -F MSG.TXT COMMIT
J> GIT CHECKOUT V1_0
J> GIT @SE_PROJ PULL
J> GIT INIT MYPROJ
J> GIT REPOS
J> GIT REPOS SE_PROJ
J> GIT USE SE_PROJ
J> GIT SYNC
J> GIT LOGOUT
```

- **Source Location & Build**: `tools/git_cpm/git.asm`, assembled via
  `make git-com` (`z88dk-z80asm`) to produce `GIT.COM`.
- **Target Size**: ~7 KB transient `.COM` (`ORG 0100H`, uninitialized scratch
  BSS omitted from on-disk image).
- **Offline Repository Management (`REPOS` / `REPO` / `USE`)**:
  - `GIT REPOS` (or `GIT REPO`): Lists all `[TAG]` sections from local
    `CONFIG.GIT` with `* ` marking the `ACTIVE=` repository and each section's
    settings (`SUBDIR`, `EOL`, `AUTOSYNC`). Runs offline without host login.
  - `GIT REPOS <TAG>` (or `GIT REPO <TAG>` / `GIT @<TAG> REPO`): Prints the
    selected repository's `CONFIG.GIT` settings and lists every tracked file
    under `[TAG]` in local `FILES.GIT`.
  - `GIT USE <TAG>`: Validates `[TAG]` exists in local `CONFIG.GIT` and
    atomically rewrites `ACTIVE=<TAG>` via `GIT.$$$`, preserving all sections
    and comments byte-for-byte.
- **Authentication & Volatile Token Cache**: Prompts once per CP/M boot for
  Linux username/password (masked `*` echo, immediately scrubbed), caches the
  16-byte volatile opaque session record at `CCP_BASE - 16` (`0xCFF0` on
  RomWBW; Section 5.3), and automatically re-prompts after reboot, idle TTL
  expiry (`--git-session-ttl`), bridge restart, or `GIT LOGOUT`.
- **Commit/Tag Message File (`-F <FILE>`)**: For `COMMIT`, `TAG`, or leading
  `-F` invocations, `GIT.COM` verifies `<FILE>` (with optional drive prefix
  such as `J:MSG.TXT`) on CP/M before login, streams it via `GIT_EXEC`
  (`sub=0`, stopping cleanly at `0x1A` or NUL), sets `FLAG_USE_BODY` (`0x01`)
  to preserve exact mixed-case text authored in `SE.COM`, and leaves the local
  file intact. Other commands (`PUSH -F`, `RM -F`, `CHECKOUT -F`) pass `-f`
  through unmodified as `--force`.
- **Behavior**: Reads `CONFIG.GIT` and `FILES.GIT` from the active CP/M
  drive/user, runs the same pre-sync -> `GIT_EXEC` -> stream output ->
  post-sync cycle over `FMT=0x80`, and returns cleanly to the CP/M CCP.

---

## 8. Future Extension: Optional CF/SD Card FAT32 (`U4:`) Mode

Phase 1 targets flat uppercase `8.3` CP/M drives (`J0:`, `J1:`, `K0:`) where
sync is fast, deterministic, and directly usable by CP/M assemblers and tools.

In a future Phase 2, `CONFIG.GIT` can optionally support `TARGET=VFS:U4` to
sync a repository's working tree (including subdirectories) onto the RC2014
CF/SD card FAT32 volume via `RESIDENT` `FATFS.PRL`, while still keeping `.git/`
and Git execution on the Linux host.

---

## 9. Phased Implementation & Verification Plan

1. **Phase 1 — Host Service & Protocol Tests**:
   - Implement `tests/hil/cpnet_git.py` and `FMT=0x80` dispatch (`0x20..0x27`)
     in `tests/hil/cpnet_server.py`.
   - Verify with `tests/test_cpnet_git_proto.py` (strict `8.3` filter,
     `CONFIG.GIT` synthesis, `FILES.GIT` generation, collision guard, delta
     sync, and command security allowlist).
2. **Phase 2 — Standalone `GIT.COM` Utility (`tools/git_cpm/`)**:
   - Implement ~3–4 KB CP/M transient `tools/git_cpm/git.asm` (`ORG 0100H`)
     and add `make git-com` build target.
   - Verify on RomWBW Z80 emulator (mandatory auth, `init`, `add`, `commit`,
     `checkout`, `sync`, byte-for-byte fidelity).
3. **Phase 3 — `GIT.PRL` Far RAM Plugin (`SE.COM`)**:
   - Implement `plugins/git.asm` (`16K` Far RAM `DYNAMIC`) and register in
     `plugins/build_plugins.py`.
   - Verify with `check_plugin.py --all` and RomWBW emulator UI/modal/sync
     tests.
4. **Phase 4 — Physical RC2014 HIL Verification**:
   - Add `tests/hil/test_git_plugin_hil.py` exercising end-to-end `init`,
     editing in `SE.COM`, `commit`, branch `checkout`, auto-sync to Drive `J:`,
     and SHA-256 verification on physical RC2014 hardware.
