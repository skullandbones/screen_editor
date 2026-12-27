# CP/NET-GIT Design Specification (`GIT.PRL` & `GIT.COM`)

**Status**: v1.0–v1.3 & CP/NET-SEC v2.0 Encrypted Transport Verified
**Target Platforms**: RC2014 / SC131 (RomWBW CP/M 2.2, HBIOS UART 1 / CP/NET)
**Related Specifications**: `docs/CPNET_SECURITY_DESIGN.md`,
`docs/UI_UX_DESIGN.md`, `plugins/PLUGIN_ABI.md`, `plugins/term.asm`,
`tests/hil/cpnet_term.py`, `tests/hil/cpnet_server.py`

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

1. **`GIT.PRL`** (32KB Far RAM `DYNAMIC` plugin for `SE.COM`, zero Bank 0 TPA):
   - Interactive pseudo-command-line input box (`git > [ ... ]`) with command
     history and scrollable output viewport.
   - Support for editing multi-line commit messages and command text bodies
     directly in `SE.COM` via `GITMSG.TMP` and Host API `+119` (`Ctrl+E`).
   - Multi-repo switching (`Ctrl+R`), automatic buffer reload if `checkout`,
     `pull`, or `restore` modifies the open file in `SE.COM`, and mandatory
     CP/NET-SEC v2.0 encryption (`FMT=0x82/0x83`, X25519 + ChaCha20 + HMAC).
2. **`GIT.COM`** (standalone CP/M transient utility in `tools/git_cpm`):
   - Direct CCP invocation (`J> GIT STATUS`, `J> GIT COMMIT -M "msg"`,
     `J> GIT CHECKOUT DEV`, `J> GIT SYNC`, `J> GIT @SE_PROJ LOG`), `SUBMIT`
     build-script integration, mandatory CP/NET-SEC v2.0 encryption, and
     64-byte volatile Bank 0 `"GIT2"` session cache at `CCP_BASE - 64`
     (`0xCFC0..0xCFFF`, caching encrypted `K_sess` and sequence counters —
     never password or PSK). See `docs/CPNET_SECURITY_DESIGN.md` for full
     cryptographic, key-schedule, `scrypt` `0600` auth-file, and `--psk-file`
     specifications.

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
- **Non-ASCII / UTF-8 Wire Fidelity**:
  - Text normalization transforms only line endings (`LF` <-> `CRLF`) and
    trailing CP/M `0x1A` EOF padding. Non-EOL bytes (such as UTF-8 sequences
    in internet `README.md` files) pass through losslessly so round-trip
    uploads do not introduce spurious diffs against upstream commits.

### 2.4 Hybrid Filename Mapping Mode (`MAP_NAMES=1`, v1.1)
For repositories cloned from the internet (which commonly contain lowercase
names, long filenames, and nested directories), per-repo `CONFIG.GIT` supports
an opt-in on-the-fly filename mapping mode (`MAP_NAMES=1`). Existing
CP/M-native repositories default to `MAP_NAMES=0`, preserving strict uppercase
`8.3` filtering unchanged.

1. **Deterministic Uppercase `8.3` Mapping**:
   - Extract the filename stem and final extension from each eligible relative
     path (`src/long_routine.asm` -> stem `LONG_ROUTINE`, ext `ASM`).
   - Uppercase ASCII letters and replace any character outside `[A-Z0-9_$-]`
     with `_`, collapsing repeated `_` and stripping leading/trailing `_`.
   - Truncate stem to `8` characters and extension to `3` characters, matching
     `CPM_UPPER_83_RE` (`^[A-Z0-9_$-]{1,8}(\.[A-Z0-9_$-]{1,3})?$`) for full
     CP/M 2.2 CCP, BDOS, and `cpmtools` compatibility.
   - **Underscore Collision Disambiguation**: When two paths map to the same
     `8.3` name (e.g. `src/main.c` and `tests/main.c`), assign numeric
     underscore suffixes (`MAIN.C`, `MAIN_1.C`, `MAIN_2.C`, trimming stem to
     6 or 5 characters so `len(stem) <= 8`, e.g. `LONGFI_1.ASM`).
2. **Host-Persisted Mapping Table (`.git/cpnet_map.json`)**:
   - Stored inside `<repo>/.git/cpnet_map.json` (untracked inside `.git/` so
     `git status` remains clean).
   - Preserves existing `CPM83.EXT <-> relative/path` bindings across syncs,
     pulls, and branch switches so adding a new file never shuffles existing
     CP/M filenames.
   - Newly tracked paths receive deterministic slots in sorted `relative/path`
     order.
3. **Host-Only Exclusions & Large-Repo Guardrails (`MAP_NAMES=1`)**:
   - Automatically skip `.git/`, `.github/`, `.gitlab/`, `.vscode/`, `.idea/`,
     `node_modules/`, dotfiles (`.gitignore`, `.gitattributes`, `.env`),
     symlinks, and always-protected CP/M control/tool files.
   - Default per-file size ceiling: `MAX_FILE_KB=64` (configurable in
     `CONFIG.GIT`; `0` disables). Oversized binaries/assets are counted in
     `SKIPPED_COUNT` rather than synced over serial.
   - Default active file cap: `MAX_FILES=128` (`GIT.COM`) / `96` (`GIT.PRL`),
     preventing Drive `J:` exhaustion on large internet repositories. Use
     `SUBDIR=<path>` to scope large repositories to a single tree.

### 2.5 Opt-In Commit-Based Conversion Mode (`--CONVERT`, v1.1)
When a user intentionally wants a standalone CP/M-native fork rather than
upstream PR compatibility, `GIT CLONE --CONVERT` (or `--CPM-BRANCH`) runs a
one-time repository conversion after cloning:

1. Creates a dedicated local branch `cpm` (`git checkout -b cpm`), leaving the
   upstream default branch (`main`/`master`) untouched.
2. Moves eligible files via `git mv` to flattened uppercase `8.3` root names
   using the Section 2.4 deterministic underscore rules (skipping host-only
   directories and oversized files).
3. Writes `<repo>/CONFIG.GIT` with `MAP_NAMES=0`, `EOL=CRLF`, and
   `CLONE_MODE=CONVERT`, then records one commit:
   `chore(cpm): convert filenames to CP/M 8.3`.
4. Text files remain Unix `LF` in Git history by default (relying on
   on-the-fly `EOL=CRLF` transfer) unless `--CRLF-COMMIT` is also specified.
   Note: in-file `#include` / `INCLUDE` directives are not rewritten.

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
- `MAP_NAMES=0|1`: Enable on-the-fly `8.3 <-> long/path` mapping (default:
  `0` for existing repos; `1` for default `GIT CLONE`).
- `MAX_FILE_KB=<N>`: Per-file sync size ceiling in KiB when `MAP_NAMES=1`
  (default: `64`; `0` disables size filtering).
- `CLONE_MODE=MAP|CONVERT`: Informational record of how the repository was
  cloned (omitted for `GIT INIT` repos).
- `ALLOW_TOOLS=0|1`: Permits syncing protected CP/M workspace binaries
  (`SE.COM`, `GIT.COM`, `PLUGIN.CFG`) when invoked with `--TOOLS` (default:
  `0`; always enabled for `[CPMTOOLS]`).
- `NO_DIRS=0|1`: Restricts sync eligibility under `SUBDIR` (or repo root) to
  top-level files only, ignoring subdirectories (default: `0`).
- `MACHINES=<M1,M2,...>|ANY` (alias `MACHINE=`): Comma- or space-separated list
  of uppercase machine tags (e.g. `NEXT`, `SC131`, `RC2014`, `SC131,NEXT`, or
  `ANY`) declaring which CP/M targets may see this repository. When the Linux
  host bridge supplies `--git-machine <NAME>` (defaulted automatically to
  `NEXT` in `bridgeNextWiFi.sh`, `SC131` in `bridgeSC131.sh`, and `RC2014` in
  `bridgeRC2014.sh`, overrideable with `--machine <NAME>` or `--machine ANY`),
  `discover_all_repos()` exposes only repositories matching that machine or
  `ANY`, preventing false cross-machine filename collisions and foreign
  `GIT TRACKED` entries across shared `--git-root` trees. Repositories created
  via `GIT INIT` or `GIT CLONE` through a machine-identified bridge are
  automatically stamped with `MACHINES=<NAME>`.
- `DRIVE=<DU>|ANY` *(host-synthesized only, v1.3)*: Emitted in the CP/M hybrid
  `CONFIG.GIT` from per-worktree `<git-dir>/cpnet_bind.json` (never stored
  inside tracked Git files; see Section 3.4).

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
for every registered repo (filtered by strict `8.3` when `MAP_NAMES=0` or via
`.git/cpnet_map.json` when `MAP_NAMES=1`) and grouped under `[TAG]` sections:

```ini
; Auto-generated by CP/NET-GIT from git ls-files (never committed)
[SE_PROJ]
HELLO.ASM
DEFS.INC

[Z80LIB]
README.MD=README.md
MAIN.C=src/main.c
MAIN_1.C=tests/main.c
LONGFI_1.ASM=src/long_filename_routine.asm
```

- **Backward-Compatible Line Grammar**:
  - `NAME.EXT`: 1:1 identity entry (always used when `MAP_NAMES=0`, or when
    the host relative path already equals `NAME.EXT`).
  - `CPM83.EXT=relative/path`: Mapped entry (`MAP_NAMES=1`). CP/M clients
    (`GIT.COM` and `GIT.PRL`) parse only the left-hand `8.3` token (stopping
    at `'='`, whitespace, `CR`, `LF`, or `NUL`), incurring zero extra Z80 RAM
    per path while keeping `TYPE FILES.GIT` human-readable on CP/M.
- **Streaming Manifest Parser (v1.1)**:
  - Because mapped paths increase `FILES.GIT` size beyond 2 KB, both `GIT.COM`
    and `GIT.PRL` stream `FILES.GIT` sector-by-sector (128 B BDOS reads)
    rather than truncating at a fixed 2,048-byte `TEXT_BUF`.
- **Replaces `IGNORE.GIT`**: Because sync operates strictly on the allowlist
  under the active `[TAG]`, `SE.COM`, `*.PRL`, `*.OVL`, `PLUGIN.CFG`, scratch
  files, and other repos' files are completely ignored by default.
- **Collision Detection**: While synthesizing `FILES.GIT`, the host checks for
  duplicate `8.3` filenames (including mapped `8.3` names) across active
  `[TAG]` sections sharing the same CP/M `(drive, user)` bucket (Section 3.4).
  If a collision is detected on the same drive/user (e.g., `DEFS.INC` present
  in both `[SE_PROJ]` and `[MYPROJ]` on `J0:`), the host flags a collision
  warning and blocks destructive overwrites until resolved. Repositories bound
  to distinct `(drive, user)` areas (e.g. `J0:` vs `J1:`) never collide.

### 3.4 Drive/User-Scoped Repositories & Transparent Worktrees (v1.3)

To isolate production and development copies across CP/M drives and user areas
(e.g., production `main` on `J0:` and development `dev` on `J1:`) while
sharing a single Linux Git object store and branch namespace, CP/NET-GIT v1.3
combines **Option A drive/user scoping** with transparent host **`git
worktree`** management.

#### 3.4.1 Composite `(TAG, DRIVE)` Identity & Bindings (`cpnet_bind.json`)
- Each repository checkout is uniquely identified by the composite key
  `(TAG, DRIVE)` rather than by tag name alone. Linked Git worktrees share
  the **same logical repository tag** as their primary checkout on distinct
  CP/M drives/users (e.g., primary `[MYAPP]` on `J0:` for `main`, linked
  worktree `[MYAPP]` on `J1:` for `dev`), eliminating the need to invent
  renamed tags such as `MYAPP_DEV`.
- Each primary repository or linked worktree is bound to a canonical CP/M
  drive+user string `<A..P><0..15>:` (e.g. `J0:`, `J1:`, `K0:`). Legacy
  standalone repositories without worktrees may remain unbound (`""` / `ANY`,
  preserving v1.0–v1.2 backwards compatibility). Linked worktrees and primary
  repositories with active linked worktrees MUST remain bound to a specific
  drive/user so every `(TAG, DRIVE)` key is unambiguous.
- **Mandatory Non-Tracked Storage**: The binding is stored strictly outside
  the Git working tree at `<git-dir>/cpnet_bind.json` (resolved via
  `git rev-parse --git-dir`, so the primary checkout writes
  `.git/cpnet_bind.json` and each linked worktree writes
  `.git/worktrees/<name>/cpnet_bind.json`):
  ```json
  {
    "version": 1,
    "tag": "MYAPP",
    "drive": "J1:",
    "parent_tag": "MYAPP"
  }
  ```
- Storing bindings inside `<git-dir>` guarantees `git status` remains clean
  and merging `dev` into `main` can never overwrite `J0:`'s `DRIVE=J0:` with
  `J1:`'s `DRIVE=J1:`.
- `cpnet_git.py`'s `discover_all_repos()` scans both primary repositories
  (`.git/` directory) and linked Git worktrees (`.git` pointer file), keying
  discovered checkouts by `(tag, drive)`. `discover_repos(cur_du)` returns
  the single-drive view visible on `cur_du`, while `cpnet_map.json` lives
  under `git rev-parse --git-dir` so each worktree maintains independent
  `MAP_NAMES=1` mappings.
- Linked worktree directories under `--git-root` are derived deterministically
  from `(tag, drive)` as `<tag_lower>__<du_lower>` (e.g. `myapp__j1`, with
  numeric `_2`..`_98` fallback if a rebound directory already exists).
- If a linked worktree has no separate `CONFIG.GIT`, the host inherits
  `SUBDIR`, `EOL`, `AUTOSYNC`, `MAP_NAMES`, `MAX_FILE_KB`, and `CLONE_MODE`
  from the shared repository's `CONFIG.GIT` while applying the worktree's own
  `tag` and `drive` from `cpnet_bind.json`.

#### 3.4.2 Authoritative Server-Side Enforcement & Per-Drive Scoping
- **Active Drive/User Registration (`WT_SET_DU`, `sub=4`)**: `GIT.COM` and
  `GIT.PRL` query the caller's live CP/M drive (`BDOS 25` -> `A..P`) and user
  area (`BDOS 32, E=0FFH` -> `0..15`) to form `CUR_DU` (e.g. `J0:` or `J1:`).
  Immediately after session login/resume, clients register `CUR_DU` with the
  host via `FNC_GIT_WORKTREE` `sub=4` (`WT_SET_DU`), and also pass `CUR_DU`
  in `FNC_GIT_SYNC_META` (`0x21`):
  `[sess, which, off_lo, off_hi, active_tag..., NUL, cur_du..., NUL]`.
- **Authoritative Host-Side Drive Check (MANDATORY)**:
  - The host stores `cur_du` per client session (`_ClientGitState.cur_du`)
    and resolves every repo-scoped RPC — `GIT_HASH_LIST` (`0x22`),
    `GIT_PUT_FILE` (`0x23`), `GIT_GET_FILE` (`0x24`), and `GIT_EXEC`
    (`0x25`) — strictly through `_resolve_repo_for_client(sid, tag)`:
    1. Exact match `(tag, cur_du)` is permitted.
    2. Legacy unbound `(tag, "")` is permitted when not shadowed on `cur_du`.
    3. Any mismatch (wrong drive/user OR unset client drive for a bound repo)
       is hard-rejected on the server with `GIT_ERR_WRONG_DRIVE` (`0x09`) and
       a length-prefixed diagnostic message:
       ```text
       Error: [MYAPP] is bound to J0:, J1: (currently on K0:).
       ```
  - This closes both the missing/stale local `CONFIG.GIT` bypass and any
    older-client bypass: a repository bound to `J0:` cannot be accessed from
    `J1:` or `K0:` regardless of local CP/M metadata state.
- **Strictly Drive-Scoped Synthesis**:
  - `CONFIG.GIT` synthesized for `CUR_DU` emits **only** `[TAG]` sections
    eligible for `CUR_DU` (`DRIVE == CUR_DU`, plus unshadowed unbound repos),
    so `J0:`'s `CONFIG.GIT` holds one unambiguous `[MYAPP]` (`DRIVE=J0:`,
    `BRANCH=main`) and `J1:`'s `CONFIG.GIT` holds one unambiguous `[MYAPP]`
    (`DRIVE=J1:`, `BRANCH=dev`, `WORKTREE_OF=MYAPP`), with zero duplicate INI
    sections.
  - `FILES.GIT` on `CUR_DU` likewise includes **only** `[TAG]` sections bound
    to `CUR_DU` (plus unshadowed unbound repos), so `GIT TRACKED`,
    `GIT UNTRACKED`, and `GIT MODIFIED` on `J1:` never report false `MISSING`
    entries from `J0:`.
  - Cross-drive topology across all drives/users is inspected at any time via
    `GIT WORKTREE LIST` (`FNC=0x29 sub=1`).
- **No Silent Drive/User Switching (Guardrail)**:
  - Neither `GIT.COM` nor `GIT.PRL` silently calls `BDOS 14` or `BDOS 32` to
    mutate files on another drive/user behind the caller's back.
  - Client-side guards provide immediate offline rejection when local
    `CONFIG.GIT` reports a mismatched `DRIVE=`, backed by authoritative
    server-side `GIT_ERR_WRONG_DRIVE` (`0x09`) on every connected RPC.
  - Host-level topology and worktree lifecycle commands (`GIT WORKTREE LIST`,
    `GIT WORKTREE ADD ... --DRIVE J1:`, `GIT WORKTREE REMOVE <TAG> <DU>`)
    are permitted from any drive/user.

#### 3.4.3 Transparent Dev-to-Production Promotion Workflow (No Linux Login)
Because linked worktrees share one Git object database on the Linux host and
retain the same `[MYAPP]` tag across distinct CP/M user areas, CP/M users
create dev branches, test side-by-side, and merge directly into a production
drive entirely from the CP/M prompt:

```text
; 1. Bind existing production repo (branch main) to J0:
J0> GIT BIND MYAPP J0:

; 2. Create linked dev worktree of MYAPP on branch dev bound to J1:
J0> GIT WORKTREE ADD MYAPP DEV --DRIVE J1:
Worktree [MYAPP] (dev) bound to J1:.
Switch to J1: and run GIT SYNC to populate local files.

; 3. Populate and develop on J1: (J0: production stays untouched)
J0> USER 1
J1> GIT SYNC
J1> GIT STATUS               ; Auto-selects [MYAPP] on J1: (branch dev)
; ... edit, assemble, and test on J1: ...
J1> GIT ADD MAIN.ASM
J1> GIT COMMIT               ; Commits directly to shared branch dev

; 4. Review and merge dev -> main on production J0: (no remote needed)
J1> USER 0
J0> GIT DIFF MAIN..DEV
J0> GIT MERGE DEV            ; Merges dev into main & post-syncs J0:
```

Git natively prevents two worktrees from checking out the same branch
simultaneously, so `J1:` (`dev`) cannot accidentally commit directly to `main`
while `J0:` holds `main`.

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

### 4.4 Bidirectional Path Translation in Mapped Mode (`MAP_NAMES=1`)
When `MAP_NAMES=1` is active for a repository, all path translation occurs on
the Linux host (`cpnet_git.py`) while wire packets continue carrying compact
11-byte CP/M FCB names:

1. **Sync RPCs (`GIT_HASH_LIST`, `GIT_PUT_FILE`, `GIT_GET_FILE`)**:
   - The host resolves each CP/M `8.3` FCB name through `.git/cpnet_map.json`
     to its real host path under `sync_dir` (creating missing parent
     directories on `PUT` only if the mapped relative path already exists in
     the map).
   - New uppercase `8.3` files uploaded from CP/M that are absent from
     `.git/cpnet_map.json` (e.g. `GIT ADD NEWMOD.ASM`) are written at
     `sync_dir/NEWMOD.ASM` and registered as identity mappings.
2. **Command Argument Translation (`GIT_EXEC`)**:
   - Before running `git <argv>`, the host translates positional path
     arguments matching a mapped `CPM83.EXT` (case-insensitively when
     `FLAG_CCP_UPPER` is set) back to their real host relative paths for
     path-taking commands (`add`, `diff`, `log`, `rm`, `restore`, `blame`,
     `show`, `mv`, and arguments after `--`).
   - Example: `J> GIT DIFF MAIN_1.C` executes `git diff tests/main.c` on the
     Linux host; `J> GIT ADD LONGFI_1.ASM` stages
     `src/long_filename_routine.asm`.
3. **Cross-Repo Collision Safety**:
   - `detect_collisions()` validates all effective CP/M `8.3` names across all
     active `[TAG]` repos (both native `8.3` and mapped `8.3` names) so a
     cloned repo can never overwrite another repo's file on Drive `J:`.

---

## 5. CP/NET-GIT Wire Protocol (`FMT=0x80` / `FMT=0x81`)

CP/NET-GIT reuses the DRI user-defined CP/NET framing proven in `TERM.PRL`
(`FMT_EXT_REQ = 0x80`, `FMT_EXT_RESP = 0x81`), allocating function codes
`0x20..0x29` so there is zero collision with CP/M BDOS (`FMT=0x00`) or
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
| `0x28` | `GIT_CLONE` | Async remote `git clone` + map/convert (v1.1) |
| `0x29` | `GIT_WORKTREE` | Manage linked worktrees & `DRIVE=` binds (v1.3) |

- **Chunk Size**: Maximum payload per packet is `112` bytes, fitting safely
  inside both 256-byte HBIOS buffers and 128-byte BDOS 67 DMA buffers.
- **Transport Dual-Support**: Identical to `TERM.PRL` — supports direct RomWBW
  HBIOS UART 1 (`TRAMP_HBIOS 0FFF0H`, zero TPA) and resident CP/NET BDOS 66/67.

### 5.2 Host Security Model (`cpnet_git.py`)
- **Mandatory Authentication & Encryption (REQUIRED)**: Authentication and
  CP/NET-SEC v2.0 end-to-end encryption (`FMT=0x82/0x83`, X25519 + ChaCha20 +
  precomputed-midstate HMAC-SHA256) are strictly mandatory by default whenever
  `--enable-git` is active (`--allow-insecure-auth` is required to permit
  legacy plaintext `FMT=0x80`). Clients authenticate via `FNC=0x11`
  (`CHALLENGE`) -> `FNC=0x12` (`AUTH`) inside the encrypted tunnel (identical
  to `TERM.PRL`; see `docs/CPNET_SECURITY_DESIGN.md`).
  to obtain a valid session token before invoking `FNC=0x21..0x29`. Any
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
- **Remote Clone Containment (`GIT_CLONE`, v1.1)**:
  - Allowlist remote URL schemes strictly to `https://`, `http://`, `ssh://`,
    and SCP-style `git@<host>:<path>` (rejecting `file://`, `ext::`, local
    filesystem paths, whitespace/control chars, and leading `-`).
  - Invoke `git clone` with `--` before the URL, `GIT_TERMINAL_PROMPT=0`,
    `GIT_LFS_SKIP_SMUDGE=1`, wall-clock timeout (default `120s`), and a
    host checkout quota (default `50 MB` / `2,000` tree entries) to prevent
    denial-of-service or disk exhaustion.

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

### 5.4 Async Remote Clone Protocol (`FNC=0x28` `GIT_CLONE`, v1.1)
Because `SER_READ_BYTE` uses a bounded serial wait (`<= 5s`) whereas an
internet `git clone` can run for 10–120 seconds, `FNC_GIT_CLONE` uses a
non-blocking start/poll pattern with chunked URL upload:

1. **`sub = 0x00` (`CLONE_URL_APPEND`)**:
   - Request: `[sess_id, 0, reset_flag, url_chunk...]` (<= 96 B per chunk,
     up to `512` B total).
   - Preserves exact mixed-case URLs longer than CP/M's 127 B command tail
     or 112 B CP/NET packet limit.
   - Response: `[GIT_OK]` (or `GIT_ERR_BAD_CMD` if > 512 B).
2. **`sub = 0x01` (`CLONE_START`)**:
   - Request: `[sess_id, 1, flags, depth, tag_len, tag..., rname_len,
     rname..., subdir_len, subdir...]`
   - `flags` bitmask:
     - `0x01` (`CLONE_MAP_NAMES`): Enable `MAP_NAMES=1` (default `1`).
     - `0x02` (`CLONE_CONVERT_BRANCH`): Create `cpm` branch and commit
       flattened `8.3` renames (`--CONVERT`, implies `MAP_NAMES=0`).
     - `0x04` (`CLONE_FULL_HISTORY`): Full clone instead of `--depth 1`.
     - `0x08` (`CLONE_CRLF_COMMIT`): Store `CRLF` in `--CONVERT` commit.
     - `0x10` (`CLONE_URL_CCP_UPPER`): URL came from CP/M CCP uppercased tail
       (host lowercases scheme + hostname before cloning).
   - `depth`: Shallow clone depth when `CLONE_FULL_HISTORY == 0` (default `1`).
   - Validates URL, tag, repo directory name, and optional `subdir`; spawns
     background worker thread and returns `[GIT_OK, job_id]` immediately.
3. **`sub = 0x02` (`CLONE_POLL`)**:
   - Request: `[sess_id, 2, job_id]`
   - Response: `[GIT_OK, state, stage, msg_len, msg_ascii...]`
     - `state`: `0 = RUNNING`, `1 = DONE_OK`, `2 = DONE_ERR`.
     - `stage`: `0 = CLONING`, `1 = MAPPING`, `2 = CONVERTING`, `3 = DONE`.
   - Client polls every ~0.5–1.0 s, printing stage status lines and checking
     console input so `ESC`/`Ctrl+C` triggers `CLONE_CANCEL`.
   - Upon `DONE_OK`, the host populates `st.out_buf` with clone summary
     (readable via `FNC_GIT_READ_OUT`), writes per-repo `CONFIG.GIT` and
     `.git/cpnet_map.json`, and the client runs `SYNC_META_FILES` followed by
     an initial pull sync into the current CP/M drive/user.
4. **`sub = 0x03` (`CLONE_CANCEL`)**:
   - Request: `[sess_id, 3, job_id]`
   - Terminates any active `git clone` subprocess, removes the incomplete
     directory under `git_root`, and returns `[GIT_OK]`.

### 5.5 Transparent Worktree & Binding Protocol (`FNC=0x29`, v1.3)

`FNC=0x29` (`GIT_WORKTREE`) allows CP/M clients (`GIT.COM` and `GIT.PRL`) to
create, list, remove, and bind linked Git worktrees without logging into the
Linux host. All sub-commands require a valid authenticated `sess` token.

| Sub | Name | Request Payload (`<= 112 B`) | Response Payload |
| :---: | :--- | :--- | :--- |
| `0` | `WT_ADD` | `[sess,0,flg,src,new,br,du]` (1B len) | `[rc,mlen,msg]` |
| `1` | `WT_LIST` | `[sess, 1, off_lo, off_hi]` | `[rc,flg,tot,dat]` |
| `2` | `WT_REMOVE` | `[sess,2,flg,tlen,tag,(dlen,du)]` | `[rc,mlen,msg]` |
| `3` | `WT_BIND` | `[sess,3,tlen,tag,dlen,du,(od,old)]` | `[rc,mlen,msg]` |
| `4` | `WT_SET_DU` | `[sess, 4, dlen, du]` | `[rc,mlen,msg]` |

- **`WT_ADD` (`sub=0`)**:
  - `flags` bit 0 (`0x01`): `WT_CREATE_BRANCH` (create new branch `-b <branch>`
    from `<src_tag>`'s `HEAD`; if bit 1 `0x02` `WT_AUTO_BRANCH` is set, check
    out `<branch>` if it already exists or create it if absent).
  - `flags` bit 2 (`0x04`): `WT_CCP_UPPER` (auto-lowercase CCP-uppercased
    branch names, consistent with `GIT CHECKOUT -B`).
  - `new` (`nlen`) MUST be `0` or equal to `src_tag`; linked worktrees always
    preserve the source repository's logical tag under `(TAG, DRIVE)`.
  - `du` MUST be a valid non-empty CP/M drive/user distinct from existing
    checkouts of `src_tag`, and the primary checkout MUST already be bound to
    a drive/user.
  - Host creates `<git_root>/<src_tag.lower()>__<du_no_colon>` (with numeric
    fallback if occupied) via `git worktree add`, writes
    `<wt_git_dir>/cpnet_bind.json` with `tag = src_tag`, `drive = du`, and
    `parent_tag`, and returns `GIT_OK` (or `GIT_ERR_BAD_CMD` + human-readable
    Git stderr if the branch is already checked out in another worktree).
- **`WT_LIST` (`sub=1`)**:
  - Streams an ASCII table (chunked identically to `GIT_SYNC_META`) listing
    every `(TAG, DRIVE)` repository and linked worktree across all drives:
    `<TAG>  <DRIVE>  (<BRANCH>)  [primary | worktree]`.
- **`WT_REMOVE` (`sub=2`)**:
  - `flags` bit 0 (`0x01`): `WT_FORCE` (`--force`).
  - Optional trailing `(dlen, du)` disambiguates which drive/user's linked
    worktree of `<TAG>` to remove (defaulting to `st.cur_du` or the sole
    linked worktree of `<TAG>` when unambiguous).
  - Refuses to remove a primary repository checkout (only linked worktrees are
    removable via `WT_REMOVE`). Runs `git worktree remove [--force] <wt_dir>`
    followed by `git worktree prune`. Does not delete files on CP/M; the user
    runs `GIT UNSYNC <TAG>` on the bound drive/user if local cleanup is wanted.
- **`WT_BIND` (`sub=3`)**:
  - Validates `du` (`^[A-P]([0-9]|1[0-5]):$` or empty / `ANY` to unbind),
    optionally takes trailing `(odlen, old_du)` to target a specific checkout
    (defaulting to `st.cur_du` or primary), refuses unbinding linked worktrees
    or primaries with active worktrees to `ANY`, rejects duplicate
    `(TAG, DRIVE)` bindings and per-drive 8.3 filename collisions, and
    atomically writes `<git-dir>/cpnet_bind.json`.
- **`WT_SET_DU` (`sub=4`)**:
  - Registers the client's active CP/M `(drive, user)` string (e.g. `J0:`,
    `J1:`) in `_ClientGitState.cur_du` for authoritative server-side drive
    enforcement on `0x22..0x25` (`GIT_ERR_WRONG_DRIVE = 0x09` on mismatch).
- **Default Binding on `GIT_INIT_REPO` (`0x27`) & `GIT_CLONE` (`0x28`)**:
  - Both commands optionally accept a trailing `cur_du` / `--DRIVE <DU>`
    binding so newly initialized or cloned repos bind automatically to the
    caller's CP/M drive/user (unless `--DRIVE ANY` is specified).
- **Security & Quota Enforcement (`GIT_WORKTREE`, v1.3)**:
  - All worktree directories MUST be created as direct children of
    `--git-root` using a sanitized lowercase `<tag>__<du>` name derived
    strictly from validated `TAG_RE` and `DRIVE_DU_RE` tokens (no `/`, `\`,
    `..`, or symlink escapes).
  - Branch names MUST pass `git check-ref-format --branch` and MUST NOT begin
    with `-`.
  - Worktree creation enforces a host quota (default max `16` linked worktrees
    under `--git-root`) and executes `git worktree` with `shell=False` and
    `stdin=subprocess.DEVNULL`.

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
    `init NEWPROJ`, `clone TAG <url> [--subdir P] [--convert] [--full]`).
  - `clone` inside `GIT.PRL` preserves exact mixed-case URLs without CCP
    uppercasing, displays live async poll status in the status bar, and
    streams mapped `FILES.GIT` entries (`CPM83.EXT=rel/path`).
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
J> GIT COMMIT
J> GIT COMMIT --AMEND
J> GIT COMMIT -F MSG.TXT
J> GIT -F MSG.TXT COMMIT
J> GIT REVERT HEAD
J> GIT CHECKOUT V1_0
J> GIT @SE_PROJ PULL
J> GIT INIT MYPROJ
J> GIT CLONE Z80LIB
J> GIT CLONE Z80LIB HTTPS://GITHUB.COM/USER/Z80LIB.GIT
J> GIT CLONE -F URL.TXT Z80LIB --SUBDIR SRC --FULL
J> GIT CLONE Z80LIB --CONVERT
J> GIT REPOS
J> GIT REPOS SE_PROJ
J> GIT USE SE_PROJ
J> GIT TRACKED [TAG]
J> GIT MODIFIED [TAG]
J> GIT UNTRACKED
J> GIT UNSYNC <TAG|--ALL> [--DRY-RUN] [--YES] [--FORCE] [--OFFLINE] [--META]
J> GIT SYNC
J> GIT LOGOUT
J> GIT -I
```

- **Source Location & Build**: `tools/git_cpm/git.asm`, assembled via
  `make git-com` (`z88dk-z80asm`) to produce `GIT.COM`.
- **Target Size**: ~19 KB transient `.COM` (`ORG 0100H`, uninitialized
  scratch BSS including `CME_BUF` omitted from on-disk image; >17 KB
  CCP-safe TPA headroom below `0xD000`).
- **Built-in Commit / Tag / Revert / Merge Message Editor (v1.2)**:
  - **Triggers**: Automatically opens for `commit`, `commit --amend`,
    `tag -a <name>` (or `--annotate`), `revert <rev>`, and `merge <ref>`
    (in both `GIT -I` and single-shot CLI) whenever no message or
    editor-suppressing flag is present. Bypasses on `-m`/`--message`,
    `-F`/`--file`, `-C`/`--reuse-message`, `--fixup`, `--squash`,
    `--no-edit`, `--dry-run`, `--short`, `--porcelain`, and `-h`/`--help`
    (plus `-d`/`-l`/`-v` for `tag`, `-n`/`--no-commit`/`--abort`/
    `--continue`/`--skip`/`--quit` for `revert` while preserving `-m` as
    `--mainline`, and `--ff-only`/`--no-commit`/`--squash`/`--abort`/
    `--continue`/`--quit` for `merge`).
  - **80x24 VT100/ANSI UI (`CME_RUN_EDITOR`)**: Clears the terminal screen
    (`ESC[0m ESC[2J ESC[H`) before drawing. Uses a `48 x 80` byte
    (`3,840 B`) BSS line buffer (`CME_BUF`) with 21 scrolling text rows
    (Rows 2..22), Row 1 inverse header showing `[TAG]`, mode badge
    (`(--amend)`, `(tag)`, `(revert)`, `(merge)`), live `[>72]` warning
    whenever Line 1 exceeds 72 characters, and `Ln XX/YY Col XX`, Row 23
    divider, and Row 24 inverse key bar.
  - **Controls & Word-Wrap**: Arrow keys (`Ctrl+P`/`N`/`B`/`F`),
    `Home`/`End` (`Ctrl+A`/`E`), `PgUp`/`PgDn`, `Enter` (split line),
    `Backspace`/`Del` (`Ctrl+D`, delete or join lines), `Ctrl+K` (delete
    line), `Ctrl+L` (clear and full screen redraw), `Ctrl+R` (reload saved
    `GITMSG.TMP` draft), `Ctrl+S` (save & execute), `Ctrl+Q`/`Ctrl+C`
    (abort cleanly; standalone `ESC` and `Ctrl+X` are ignored to avoid
    accidental aborts). Body rows (`CME_ROW >= 1`, non-`#`) automatically
    word-wrap at column 72 while Line 0 stays unwrapped for `[>72]` review.
    Empty or `#`-only buffers abort without mutating Git.
  - **Context Pre-Population**: `commit --amend` fetches `HEAD`'s message
    via `FNC_GIT_EXEC` (`sub=1`, `cflags=0`, `"log -1 --format=%B"`) +
    `FNC_GIT_OUT`. `revert <rev>` fetches the standard revert template via
    `"log -1 '--format=Revert \"%s\"%n%nThis reverts commit %h.' <rev>"`.
    `merge <ref>` pre-populates Line 0 with `Merge branch '<ref>'`. For
    `commit` and `commit --amend`, `CME_APPEND_STATUS` also queries
    `"status --short"` (`sub=1`, `cflags=0`) and appends
    `# Changes (status --short):` + `#   <entry>` comment lines below the
    guidance header.
  - **Wire Reuse & Host `revert`/`merge` Handling**: Streams the edited
    buffer in 96-byte chunks via existing `FNC_GIT_EXEC` `sub=0`
    (`BODY_APPEND`) and sets `FLAG_USE_BODY` (`0x01`) with zero new CP/NET
    opcodes. Host `tests/hil/cpnet_git.py` strips `#` lines; for
    `commit`/`tag`/`merge` it passes `-F <tmp>` (stripping `-e`/`--edit`
    on `merge`); for `revert` (which has no `-F` flag in Git) it strips
    `-e`/`--edit`, runs `git revert --no-edit <args>`, and on exit 0 runs
    `git commit --amend -F <tmp>` with the cleaned message.
  - **Failure Draft Preservation & Reload (`GITMSG.TMP`)**: If body upload
    fails, `DO_GIT_EXEC` fails, or host `git` returns non-zero `EXEC_RC`,
    `CME_MAYBE_SAVE_DRAFT` strips `#` comments and trailing blanks and
    atomically writes the draft (`CRLF` + `0x1A` EOF) via `GIT.$$$` to
    protected `GITMSG.TMP`, printing `Saved draft to GITMSG.TMP (retry with
    commit -F GITMSG.TMP).`. On the next fresh `commit`, if `GITMSG.TMP`
    exists, `GIT.COM` prompts `Load saved GITMSG.TMP draft? (Y/N):` (or
    reloads on demand via `Ctrl+R`) and automatically deletes `GITMSG.TMP`
    once the reloaded draft commits with `EXEC_RC == 0`.
- **Interactive Output Pager (`GIT -I`, v1.2)**:
  - Enabled automatically in `GIT -I` interactive mode (disabled in
    single-shot CLI so `SUBMIT` scripts never block) and toggleable via
    `pager [on|off]`.
  - Tracks rendered lines and 80-column wraps in `STREAM_GIT_OUTPUT` and
    pauses before emitting line 23 with inverse
    `--More-- (Space:page Enter:line q:quit)`. Pressing `q`/`ESC`/`Ctrl+C`
    aborts remaining `FNC_GIT_OUT` RPC fetches immediately.
- **Interactive Case-Sensitive Mode (`GIT -I` / `GIT --INTERACTIVE`, v1.2)**:
  - Launches a case-sensitive REPL (`git [TAG]> `) using BDOS 6
    (`READ_LINE_EDIT`, up to 220 chars per command) with full mid-line
    editing (`Left`/`Right` arrows, `Home`/`End`, `Del`/`BS`, plus
    `Ctrl+A`/`E`/`B`/`F`/`D`), a 16-entry per-session `Up`/`Down`
    (`Ctrl+P`/`N`) command history with live draft preservation, and
    ~80ms ANSI CSI/SS3 escape-sequence disambiguation so cursor keys are
    never mistaken for standalone `ESC`.
  - Bypasses CP/M CCP uppercasing so mixed-case branch names
    (`checkout -b MyFeature`, `branch -m MAIN main`), URLs
    (`remote add origin https://...`, `clone TAG https://...`), commit
    messages, and case-sensitive flags (`-M`, `-D`, `-F`, `-f`) are
    transmitted verbatim (`FLAG_CCP_UPPER=0`, `CLONE_URL_UPPER=0`).
  - Authenticates once per session, supports built-ins (`clone`, `init`,
    `repos`, `use`, `sync`, `logout`, `help`, `exit`/`quit`) plus optional
    `@TAG` / `--tools` prefixes, and exits cleanly on a blank `Enter` (as
    well as `exit`, `quit`, `ESC`, or `Ctrl+C`).
  - When invoked directly from the CP/M CCP (non-interactive mode),
    `FLAG_CCP_UPPER` (`0x04`) auto-converts branch names to lowercase across
    `branch`, `branch -m/-M/-c/-C` (destination), `checkout -b/--orphan`,
    `switch -c/--orphan`, `init -b`, `worktree -b`, `stash branch`, and
    `push` refspecs, while still resolving existing refs case-insensitively.
- **Remote Cloning (`GIT CLONE`, v1.1)**:
  - Syntax: `GIT CLONE [-F <URLFILE>] <TAG> [URL] [options]`
  - Options: `--SUBDIR <PATH>` (scope sync to a subdirectory), `--CONVERT`
    (create `cpm` branch with committed `8.3` renames instead of on-the-fly
    mapping), `--CRLF-COMMIT` (store `CRLF` in `--CONVERT` commit), `--FULL`
    (disable default `--depth 1` shallow clone), `--NO-MAP` (keep strict
    uppercase `8.3` without mapping).
  - **Mixed-Case URL Input**: When `[URL]` is omitted (and `-F` is not used),
    `GIT.COM` prompts `Repo URL: ` using BDOS 6 (`READ_LINE_CON`), preserving
    exact mixed case and supporting URLs up to 512 bytes via `GIT_CLONE`
    `sub=0`. `-F <URLFILE>` reads the first non-empty line from a CP/M file
    edited in `SE.COM`. Inline CLI URLs set `CLONE_URL_CCP_UPPER` (`0x10`) so
    the host lowercases scheme and hostname.
  - Polls `GIT_CLONE` (`sub=2`) with progress indicators (`ESC`/`Ctrl+C`
    cancels cleanly), refreshes `CONFIG.GIT`/`FILES.GIT`, sets `ACTIVE=<TAG>`,
    and pulls mapped files onto the active drive.
- **Offline Repository Management (`REPOS` / `REPO` / `USE`)**:
  - `GIT REPOS` (or `GIT REPO`): Lists all `[TAG]` sections from local
    `CONFIG.GIT` with `* ` marking the `ACTIVE=` repository and each section's
    settings (`SUBDIR`, `EOL`, `AUTOSYNC`, `MAP_NAMES`). Runs offline without
    host login.
  - `GIT REPOS <TAG>` (or `GIT REPO <TAG>` / `GIT @<TAG> REPO`): Prints the
    selected repository's `CONFIG.GIT` settings and lists every tracked file
    under `[TAG]` in local `FILES.GIT` (including `-> relative/path` when
    mapped).
  - `GIT USE <TAG>`: Validates `[TAG]` exists in local `CONFIG.GIT` and
    atomically rewrites `ACTIVE=<TAG>` via `GIT.$$$`, preserving all sections
    and comments byte-for-byte.
  - `GIT TRACKED [TAG]` (or `GIT @<TAG> TRACKED`): Runs offline by scanning
    the local CP/M drive via BDOS 17/18 and streaming `FILES.GIT`
    sector-by-sector, listing each tracked file alongside its `[TAG]` repo
    name, on-drive verification status (`OK` / `MISSING`), optional mapped
    `(relative/path)`, and summary counts.
  - `GIT MODIFIED [TAG]` (or `GIT @<TAG> MODIFIED`): Read-only modification
    check across all `[TAG]` repositories in `FILES.GIT` (or a single
    requested `[TAG]`). Computes local CP/M CRC32 via `FNC_GIT_HASH`
    (`sub=0`) and queries the host's `git status --porcelain=v1 -z` via
    `FNC_GIT_HASH` (`sub=2`/`sub=3`), reporting every modified or staged
    tracked file with its owning `[TAG]` and state (`MODIFIED (local)`,
    `MODIFIED`, `MODIFIED (host)`, `STAGED`, `STAGED (host)`, or `STAGED+M`)
    without uploading, downloading, or deleting any files.
  - `GIT UNTRACKED [--CLEAN [--DRY-RUN] [--YES|-Y] [--TOOLS]]`: Runs offline
    by streaming all `[TAG]` sections of `FILES.GIT` and scanning the local
    CP/M drive via BDOS 17/18 to list every local file not tracked in
    `FILES.GIT` (skipping CP/NET-GIT control files and tagging protected CP/M
    tools with `[tool]`). With `--CLEAN` (also available in `GIT.PRL` as
    `untracked --clean`), deletes eligible untracked files on the local drive
    with a per-file `Y/N/Q` confirmation prompt unless `--YES` / `-Y` is
    passed (or previews with `--DRY-RUN`). Refuses to clean if `FILES.GIT` is
    missing or corrupted, always spares `GIT.COM` and control files, and
    spares `[tool]` files (`SE.COM`, `PLUGIN.CFG`, `*.PRL`, `*.OVL`) unless
    `--TOOLS` is explicitly passed.
  - **Manifest Hardening**: Both `GIT TRACKED` and `GIT UNTRACKED` strictly
    validate `FILES.GIT` syntax (rejecting NUL/control/DEL bytes, unclosed or
    invalid `[TAG]` headers, orphan lines before `[TAG]`, and malformed `8.3`
    entries) and report `Error: FILES.GIT is corrupted. Run GIT SYNC to
    repair.` rather than printing garbled rows.
  - **`GIT UNSYNC <TAG|--ALL> [options]`**: Erases local checked-out CP/M
    working copies without modifying Linux Git repositories (for clearing a
    CP/M drive before migrating to another drive and running `GIT SYNC`).
    - Pre-validates `FILES.GIT`, protects `GIT.COM`, `GITMSG.TMP`, `GIT.$$$`,
      `CONFIG.GIT`/`FILES.GIT` (unless `--ALL --META`), CP/M tools (unless
      `--TOOLS` for `CPMTOOLS`), and skips cross-repo shared files when
      unsyncing a single `<TAG>`.
    - **Option B Dirty Check (default)**: Queries the host via `FNC_GIT_HASH`
      and aborts with `[DIRTY] <FILE>` if any local CP/M file differs from
      the Linux working tree (bypass with `--FORCE` or `--OFFLINE`).
    - Supports `--DRY-RUN` (preview only), `--YES` / `-Y` (skip `Y/N` prompt),
      `--FORCE`, `--OFFLINE`, and `--META` (with `--ALL`).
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
- **Drive/User Binding & Transparent Worktree Commands (v1.3)**:
  - `GIT BIND [<TAG>] [<DU>|ANY]`: Assigns or clears `DRIVE=` for `<TAG>`
    (defaults to active repo and current CP/M drive/user) via `FNC=0x29`
    `sub=3` (`WT_BIND`), then refreshes local `CONFIG.GIT`/`FILES.GIT`.
  - `GIT WORKTREE ADD [<TAG>] <BRANCH> [--DRIVE <DU>] [-B]`: Creates a linked
    host Git worktree preserving the same logical tag `<TAG>` (defaults to
    active repo), creating or checking out `<BRANCH>`, and binding it to
    `<DU>` (defaults to caller's current drive/user). When `<DU>` matches the
    caller's current drive/user, automatically syncs `CONFIG.GIT`,
    `FILES.GIT`, and working files onto the drive; when `<DU>` targets
    another drive/user, prints a prompt to switch to `<DU>` and run
    `GIT SYNC`.
  - `GIT WORKTREE LIST`: Displays all `(TAG, DRIVE)` repos and linked
    worktrees across every drive/user with bound `DRIVE=`, current branch,
    and `[primary]` / `[worktree]` role (allowed from any drive/user).
  - `GIT WORKTREE REMOVE <TAG> [<DU>] [--FORCE]`: Removes a linked host
    worktree bound to `<DU>` (defaults to current drive/user or sole
    worktree) via `FNC=0x29` `sub=2` (refuses primary repos; preserves CP/M
    files until `GIT UNSYNC`).
  - `GIT INIT` and `GIT CLONE` accept optional `--DRIVE <DU>|ANY` (defaulting
    to the caller's current `(drive, user)`).
  - `GIT REPOS` displays repositories bound to the current drive/user from
    local `CONFIG.GIT` (with `DRIVE=`, `BRANCH=`, and `WORKTREE_OF=` fields)
    and directs users to `GIT WORKTREE LIST` for full cross-drive topology.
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

### v1.0 Foundation (Completed & Verified)
1. **Phase 1 — Host Service & Protocol Tests**:
   - Implemented `tests/hil/cpnet_git.py` and `FMT=0x80` dispatch
     (`0x20..0x27`) in `tests/hil/cpnet_server.py`.
   - Verified with `tests/test_cpnet_git_proto.py` (strict `8.3` filter,
     `CONFIG.GIT` synthesis, `FILES.GIT` generation, collision guard, delta
     sync, and command security allowlist).
2. **Phase 2 — Standalone `GIT.COM` Utility (`tools/git_cpm/`)**:
   - Implemented CP/M transient `tools/git_cpm/git.asm` (`ORG 0100H`, `make
     git-com`), volatile token cache (`0xCFF0`), `REPOS`/`USE`, `-F`, and
     `--TOOLS`.
   - Verified on RomWBW Z80 emulator and physical RC2014 hardware.
3. **Phase 3 — `GIT.PRL` Far RAM Plugin (`SE.COM`)**:
   - Implemented `plugins/git.asm` (`16K` Far RAM `DYNAMIC`, zero Bank 0 TPA).
   - Verified with `check_plugin.py --all` and RomWBW emulator tests.
4. **Phase 4 — Physical RC2014 HIL Verification**:
   - Verified `tests/hil/test_git_plugin_hil.py` and multi-hour RC2014
     hardware soak campaigns with SHA-256 byte fidelity.

### v1.1–v1.2 Clone, Mapping, Editor & Multi-Repo Tools (Completed)
5. **Phase 5 — Host Filename Mapper & `FNC_GIT_CLONE` (`0x28`)**:
   - Implemented `MAP_NAMES=1`, `MAX_FILE_KB`, `.git/cpnet_map.json`,
     `FNC_GIT_CLONE`, and `--CONVERT` in `tests/hil/cpnet_git.py` (verified
     via `tests/test_cpnet_git_clone.py`).
6. **Phase 6 — `GIT.COM` Streaming Manifest, `GIT CLONE`, Editor & Tools**:
   - Implemented streaming `FILES.GIT`, `GIT CLONE`, `GIT -I` interactive REPL
     with line editing/history/pager, built-in 80x24 commit message editor
     (`Ctrl+S` save / `Ctrl+Q` cancel), `GIT TRACKED`, `GIT MODIFIED [TAG]`,
     `GIT UNTRACKED`, `GIT UNSYNC`, and `GIT HELP` ordering.
7. **Phase 7 — `GIT.PRL` Parity (`SE.COM` 16K Far RAM Plugin)**:
   - Implemented streaming `FILES.GIT`, `GIT CLONE` status-bar polling, and
     geometry-aware `80x24`/`120x40` layouts in `plugins/git.asm`.
8. **Phase 8 — User Docs (`GITGUIDE.TXT`) & RC2014 Physical HIL Validation**:
   - Updated `docs/GITGUIDE.TXT` and verified on physical RC2014 hardware.

### v1.3 Drive/User-Scoped Repositories & Transparent Worktrees (Completed)
9. **Phase 9 — Host `(TAG, DRIVE)` Identity, Enforcement & `FNC=0x29`**:
   - Added `discover_all_repos()` keyed by `(TAG, DRIVE)` in
     `tests/hil/cpnet_git.py`, resolving `cpnet_map.json` and
     `cpnet_bind.json` via `git rev-parse --git-dir`, and scoping
     `detect_collisions()` per `DRIVE=` bucket.
   - Extended `FNC_GIT_SYNC_META` (`0x21`) with `cur_du` filtering so
     `CONFIG.GIT`, `FILES.GIT`, and `ACTIVE=` stay strictly scoped per
     drive/user with unique `[TAG]` blocks.
   - Implemented `FNC_GIT_WORKTREE` (`0x29`: `WT_ADD`, `WT_LIST`, `WT_REMOVE`,
     `WT_BIND`, `WT_SET_DU`) in `cpnet_git.py` and authoritative server-side
     drive enforcement (`GIT_ERR_WRONG_DRIVE = 0x09`) across `0x22..0x25`.
   - Verified with real multi-worktree Git protocol and security tests
     (`tests/test_cpnet_git_worktree.py`), including same-tag `J0:`/`J1:`
     dev->main merge and server-side rejection of unauthorized drives.
10. **Phase 10 — `GIT.COM` Same-Tag Worktrees, `WT_SET_DU` & `GIT BIND`**:
    - Queried `BDOS 25` + `BDOS 32` (`CUR_DU`) in `tools/git_cpm/git.asm`,
      registered `CUR_DU` via `WT_SET_DU` (`sub=4`) on login/resume, sent
      `CUR_DU` in `SYNC_META`, and handled `GIT_ERR_WRONG_DRIVE` (`0x09`).
    - Implemented `GIT BIND` and Option 1 `GIT WORKTREE ADD|LIST|REMOVE`
      (same-tag worktrees, optional `<DU>` disambiguation) and updated
      `GIT INIT`/`GIT CLONE` with `--DRIVE`.
    - Verified end-to-end on unmodified RomWBW CP/M 2.2 emulator
      (`tests/test_git_worktree_emu.py`) across `USER 0` (`C0:`), `USER 1`
      (`C1:`), and unauthorized `USER 2` (`C2:` with no `CONFIG.GIT`).
11. **Phase 11 — `GIT.PRL` Parity & `GITGUIDE.TXT` Update**:
    - Mirrored `WT_SET_DU`, `GIT_ERR_WRONG_DRIVE` handling, `CUR_DU` scoping,
      and Option 1 worktree/bind commands in `plugins/git.asm` (verified 16K
      Far RAM headroom and `tests/test_git_prl_commit_body.py`).
    - Documented the same-tag `(TAG, DRIVE)` dev-to-production worktree
      workflow in `docs/GITGUIDE.TXT` (pure CP/M `CRLF`, <= 80 cols).
