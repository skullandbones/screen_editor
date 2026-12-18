# SE.COM — Agent Instructions & Project Guidelines

Guidelines for AI assistants (Antigravity, Claude, Grok, etc.) working
within the SE (Screen Editor) codebase.

---

## 1. Commit Message Standards (MANDATORY & ENFORCED)

All commits are automatically validated by the `.githooks/commit-msg` hook.
Any non-compliant commit will be rejected by git.

### Format Structure
```text
<type>(<scope>): <summary>

Why:
- Explain rationale, background, user requirements, or bug reproduction
- Detail why this change is necessary

How:
- Detail concrete implementation changes and routines modified
- List specific files, entry points, or data structures updated

Assisted-By: Antigravity
```

### Commit Rules:
* **Subject line**: `<type>(<scope>): <summary>` where `<type>` is one of
  `feat`, `fix`, `refactor`, `perf`, `docs`, `test`, `chore`.
* **Title length**: Maximum **72 characters**.
* **Body line length**: Maximum **80 characters** strictly across all lines.
* **Mandatory Sections**: Both `Why:` and `How:` sections must be present
  with non-empty descriptive content.
* **AI Agent Attribution Trailer (MANDATORY FOR AGENT COMMITS)**:
  - All non-merge commits created by an AI agent MUST end with an
    `Assisted-By: <Agent>` trailer separated from the `How:` section by
    exactly one blank line (for Antigravity: `Assisted-By: Antigravity`).
  - Enforced automatically by `.githooks/commit-msg` on all
    `agy*_dev_branch` agent branches.
  - AI agents MUST NOT emit a `Signed-off-by:` trailer under an agent
    identity; DCO sign-offs are reserved exclusively for human contributors.
* **Git Author Identity (`user.name` & `user.email`)**:
  - `git config user.name` and `user.email` MUST reflect the actual human
    user directing and operating the AI agent.
  - Other human developers MUST NOT reuse the project maintainer's name or
    email address; each human user configures their own `user.name` and
    `user.email` while the AI agent discloses its participation via the
    `Assisted-By:` trailer.
* **Focused Sub-system Scope (MANDATORY)**:
  - Commits must be strictly scoped to a single logical sub-system or concern.
  - NEVER combine unrelated changes into one commit (e.g. do NOT bundle
    core editor assembly changes with drunken monkey test scripts, or plugin
    features with tooling documentation).
  - Use accurate conventional commit scopes (e.g. `feat(plugin)`,
    `fix(editor)`, `test(monkey)`, `docs(ui)`, `chore(tools)`).
* **Merge commits**: Standard git merge messages (starting with `Merge `)
  are exempt from `Why:` / `How:` and `Assisted-By:` requirements but must
  still respect the $\le 80$ character line width limit.

### Acceptable vs. Unacceptable Body Styles

#### Acceptable Styles:
1. **Compact Bullet List (Recommended)**:
   - Exactly one blank line between subject and `Why:`, and between `Why:`
     and `How:`.
   - Bullets immediately follow the section header without an intervening
     blank line.
   - List items are single-spaced (no blank lines between items).
   - Wrapped lines are indented with 2 spaces to align with the text.
   ```text
   test(editor): add test suite for 16KB to 32KB file sizes

   Why:
   - Validate editor loading and saving across large file sizes
     ranging from 16,384 bytes up to the maximum limit of 32,768 bytes.
   - Ensure end-to-end byte fidelity across multi-sector CP/M text files.

   How:
   - Implement tests/test_large_file_sizes.py targeting 4 sizes:
     16,384 B (16 KB min), 21,845 B, 27,306 B, and 32,768 B (32 KB max).
   - Generate valid ASCII lines ending in CRLF and inject onto CP/M disk.
   - Boot RC2014 RomWBW emulator, verify document load and line counts.
   - Test top and bottom jumps (Ctrl+G and Ctrl+T), trigger Ctrl+S save cycle.
   - Extract saved files via cpmcp and verify 100% byte fidelity.

   Assisted-By: Antigravity
   ```

2. **Prose / Numbered Implementation Style**:
   - Structured paragraphs or numbered steps explaining rationale and steps.
   - Paragraphs separated by a single blank line.
   ```text
   fix(file-io): prevent ghost extent creation when saving 32K documents

   Why:
   When saving documents whose sector count fills a directory extent exactly,
   CP/M 2.2 BDOS sequential write (Call 21) automatically advances the extent,
   allocating a new directory entry for extent 2 with 0 records and 0 blocks.
   Host extraction tools treat this as a sparse hole and append null bytes.

   How:
   1. Introduce 16-bit record counter SAVE_RECORD_NUM initialized to 0 in
      MAKE_FILE_OK and MAKE_BLK_FILE_OK.
   2. In WRITE_BYTE_TO_DMA, populate WORK_FCB random record bytes (r0, r1, r2)
      from SAVE_RECORD_NUM and invoke BDOS Call 34 (Write Random).
   3. BDOS Call 34 only allocates extents when records are actually written,
      preventing phantom extent creation upon filling extent boundaries.
   4. Verify 100% byte fidelity across all 4 large file sizes (16KB to 32KB).

   Assisted-By: Antigravity
   ```

#### Unacceptable Styles (Strictly Forbidden):
1. **Double-Spaced Bullets / Orphan Continuation Lines**:
   - NEVER insert blank lines between wrapped continuation lines of the same
     sentence or bullet point.
   - NEVER double-space bullet lists by inserting blank lines between every
     single bullet item.
   - NEVER place a blank line immediately after `Why:` or `How:` before the
     first bullet point.
   ```text
   [UNACCEPTABLE: broken continuation lines and double-spaced bullets]
   Why:

   - Validate editor loading, navigation, and saving across large file sizes

     ranging from 16,384 bytes up to the maximum limit of 32,768 bytes.

   - Ensure end-to-end byte fidelity across multi-sector CP/M text files.

   How:

   - Implement tests/test_large_file_sizes.py targeting 4 representative sizes:

     16,384 B (16 KB min), 21,845 B, 27,306 B, and 32,768 B (32 KB max).
   ```

2. **Uninformative Placeholders**:
   - NEVER write trivial, empty, or vague content (e.g. `Why:\n- Fix bug`,
     `How:\n- Updated code`).

3. **Exceeding 80 Characters**:
   - NEVER allow any line in the commit body to exceed 80 characters.
     Always run `python3 check_line_length.py` to audit commits before pushing.

---

## 2. Hard House Rules

1. **Line Length (MANDATORY & ENFORCED)**:
   * All files (Assembly `.asm`, C `.c`, `.h`, Python `.py`, Markdown `.md`)
     and git diffs MUST strictly maintain lines $\le 80$ characters.
   * **NEVER run inline python snippets** (`python3 -c "..."`) to check line
     lengths! Running arbitrary one-liner snippets triggers user approval
     prompts each time.
   * **ALWAYS run the project audit script instead**:
     ```bash
     python3 check_line_length.py
     ```
     or:
     ```bash
     make check-lines
     ```
     Command options:
     - `python3 check_line_length.py`: Audits added lines in git diff
       (both unstaged and staged) and latest commit.
     - `python3 check_line_length.py --diff`: Audits unstaged diff added lines.
     - `python3 check_line_length.py --staged`: Audits staged diff added lines.
     - `python3 check_line_length.py <file1> <file2>`: Audits specific files.
2. **Line Endings & Native CP/M Text Files (MANDATORY & ENFORCED)**:
   * Standard repository files (Assembly `.asm`, C `.c`/`.h`, Python `.py`,
     Markdown `.md`, shell scripts, etc.) MUST use strictly Unix `LF` (`\n`).
   * Native CP/M text files (e.g. `*.TXT`, `*.DOC`, `*.SUB`, `*.HLP`, `*.CFG`,
     `*.GIT`) MAY be stored natively with CP/M `CRLF` (`\r\n`) EOL markers
     without conversion to Linux `LF` so they can be read directly on CP/M
     using `TYPE.COM`. `.gitattributes` preserves these files verbatim via
     `-text`.
   * **Strict Uppercase `8.3` CP/M Filename Rule**: All CP/M filenames stored
     natively (any file with `CRLF` endings or an uppercase CP/M text
     extension) MUST strictly conform to uppercase `8.3` format
     (`^[A-Z0-9_$-]{1,8}(\.[A-Z0-9_$-]{1,3})?$`). Non-compliant CP/M
     filenames are rejected by `.githooks/pre-commit`.
3. **CP/M TPA Headroom**:
   * SE.COM code, data, and BSS must fit below BDOS (`0xD800` / 55,296).
   * Always verify with `python3 check_tpa.py SE.COM` or `make check-tpa`.
   * Headroom must remain positive.
4. **Plugin ABI Conformance & Loadable Plugin Discipline**:
   * All CP/M plugins (4KB, 16KB, 32KB) must pass validation via
     `python3 check_plugin.py --all` or `make check-plugins`.
   * **Git-Anchored Plugin Versioning**: `plugins/VERSIONS.TXT` stores only
     curated `MAJOR.MINOR` bases; `tools/plugin_versions.py` derives `PATCH`,
     `DATE`, and 7-char `SHA` per plugin automatically. Use
     `python3 tools/plugin_versions.py --bump <cpm|linux> <ID> <major|minor>`
     only for intentional semantic bumps, and verify built binaries with
     `python3 tools/plugin_versions.py --summary all --strict` before release.
   * **Linux SE Loadable Plugin Mandate**: Built-in plugins should be strictly
     avoided in preference to using loadable `.so` shared library plugins.
     All plugin capabilities across Linux SE variants must be implemented as
     external shared libraries adhering to `src/include/se_plugin_abi.h`.
     Hardcoding in-memory plugin logic directly into the editor core is
     strictly prohibited.
5. **Hardware & Emulator Dual Compatibility**:
   * All changes must maintain compatibility with the RomWBW RC2014 emulator
     and SC131 real hardware (Z80 / Z180).
6. **UI/UX Design System Conformance (MANDATORY)**:
   * [`docs/UI_UX_DESIGN.md`](docs/UI_UX_DESIGN.md) is the single authoritative
     specification for all SE functionality, visual surfaces, modal prompts,
     keybindings, and UI/UX anti-patterns.
   * When touching legacy UI routines, agents must proactively audit against
     `docs/UI_UX_DESIGN.md` and remediate any non-conformance.
   * **Absolute Prohibition of Test-Driven Shortcuts & Stubbing**:
     - Agents are strictly forbidden from implementing simplified, stubbed, or
       partial UI/UX routines merely to satisfy coarse string matching or exit
       codes in automated test suites (e.g. `tests/test_linux_native.py`).
     - Passing test suite assertions does NOT grant permission to bypass the
       authoritative specifications in `docs/UI_UX_DESIGN.md`.
     - Whenever a visual surface or dialog is implemented or touched (e.g.
       Tier 1 directory browser, Tier 2 modal pop-up, or status bar), it MUST
       strictly satisfy all canonical layout metrics, mathematical vertical
       centering (`top_pad`), double horizontal rule framing, inverse-video
       prompt labels, bracketed input fields, and interaction contracts
       detailed in Sections 3, 4, 7, 8, 9, 10, 11, 14, and 15 of
       `docs/UI_UX_DESIGN.md`.
     - Prior to claiming completion or requesting merge authorization, agents
       MUST perform a line-by-line audit against the exact 1:1 character grid
       templates in `docs/UI_UX_DESIGN.md`.
7. **Prohibition of "python -c" & Mandatory Script Files (MANDATORY)**:
   * **Absolute Prohibition**: Invoking inline Python code via `python -c` or
     `python3 -c` (whether single-line or multi-line) is strictly prohibited
     under all circumstances without exception.
   * **Mandatory Script Construction**: Whenever Python execution is required
     for diagnostics, probing, test isolation, data parsing, or validation,
     agents MUST construct and save a standalone `.py` script to disk (e.g. in
     the persistent scratch directory or `tests/`) and execute it by filename:
     ```bash
     python3 /path/to/scratch/script.py
     ```
   * **Rationale**:
     - Executing standalone scripts by filename allows the user to grant command
       prefix permission once for the project (e.g. `python3 ...`).
     - In contrast, inline `-c` snippets generate unique command strings on
       every invocation, breaking command prefix matching and repeatedly
       forcing the user to manually approve interactive modal prompts.
     - Standalone scripts leave an auditable, reproducible trail for debugging.
8. **Pre-Merge Validation & Test Summaries (MANDATORY)**:
   * Agents must not merge unvalidated commits into the `master` branch.
   * All changes must undergo rigorous local validation (sanity checks,
     regression test suites, line length checks, Python security audits via
     `make check-security`, and TPA headroom audits) prior to requesting a
     merge.
   * **Mandatory Multi-Variant Build Verification (`build_all_variants.py`)**:
     - Running `python3 build_all_variants.py` (or `make build-all`) is
       STRICTLY MANDATORY prior to requesting authorization to merge to the
       `master` branch.
     - The verification script builds all 19 SE targets sequentially
       (Linux C, plugins-linux, Rust, Pascal, Ada, Algol 68, Go, Lisp,
       Perl, Fortran, C++, Java, Python, SE.COM, SEC.COM, SE_NEXT.COM,
       se-next-native, CP/M plugins, GIT.COM).
     - The script continues past individual build failures and produces an
       80-column summary table detailing the PASS / FAIL status and duration
       of each target, along with diagnostic logs for any failed builds.
     - Agents MUST run this verification script, achieve 100% PASS across
       all 19 targets, and present the summary table to the user as mandatory
       evidence before requesting authorization to merge to `master`.
     - Any build failure or regression across ANY variant strictly blocks
       merging to `master`. Commits with failing targets MUST NOT be merged.
   * **Mandatory Shell Terminal Restoration Validation**:
     - Whenever a patchset (dev branch) touches or affects one or more SE
       variants (e.g. `se-linux`, `se-py`, `se-rs`, `se-pas`, `se-ada`,
       `se-a68`, `se-go`), agents MUST execute
       `tests/test_shell_terminal_restore.py` against every affected variant
       (e.g. `python3 tests/test_shell_terminal_restore.py --<variant>`).
     - Prior to running `tests/test_shell_terminal_restore.py`, agents MUST
       perform `make clean` and a fresh build of the SE variant (e.g.
       `make clean && make <variant>`) to ensure validation runs against a
       freshly produced binary or launcher.
     - Every affected variant must pass 100% cleanly without leaving terminal
       echo disabled, leaving raw non-blocking modes active, or corrupting
       subsequent shell commands. Broken SE variants MUST NOT be merged to
       `master`.
   * **Mandatory Directory Navigation & UI Workspace Validation**:
     - Whenever a patchset touches or affects one or more SE variants, agents
       MUST execute `tests/test_directory_navigation.py` against every affected
       variant (e.g. `python3 tests/test_directory_navigation.py --<variant>`).
     - Directory navigation validation verifies that Tier 1 browser screens
       adhere strictly to vertical centering (`top_pad`), double horizontal rule
       framing, inverse-video prompt label highlighting, bracketed input box
       discipline, and subdirectory traversal (`/`, `../`). Variants failing
       `test_directory_navigation.py` MUST NOT be merged to `master`.
   * **Mandatory `GIT.COM` Pre-Merge Sanity Validation**:
     - Whenever a patchset touches `tools/git_cpm/`, `tools/cpnet_crypto/`,
       `tests/hil/cpnet_git.py`, or `tests/hil/cpnet_server.py`, agents MUST
       run `python3 tests/test_git_com_sanity.py` and achieve 100% PASS
       prior to requesting authorization to merge to `master`.
     - The sanity suite enforces fresh `GIT.COM` assembly with
       `LOCAL_STACK <= 0xCFC0` (protecting the `0xCFC0` session cache and
       `0xD000` CP/M CCP), disjoint `BULK_BUF` / `CRYPTO_BSS` layout,
       clean RomWBW CP/M 2.2 boot (`GIT VER`, `GIT ENCRYPT`, `GIT -I`
       enter/ver/exit, Option A `GIT ADD GIT.COM` guard), and the full
       CP/NET-GIT protocol suite (`tests/test_cpnet_git_proto.py`).
     - Any failure in `tests/test_git_com_sanity.py` strictly blocks
       requesting merge authorization to `master`.
   * Agents must provide a clear summary of their test results to the user
     before requesting permission to merge to `master`.
   * **Mandatory TPA Headroom Evidence**: As part of the evidence when
     requesting a merge to the `master` branch, agents MUST provide a summary
     table of the `SE.COM` headroom TPA analysis results (from running
     `python3 check_tpa.py SE.COM`) demonstrating positive headroom below
     BDOS (`0xD800`):
     ```text
     +----------------------+----------+---------+-----------+--------+
     | Environment          | BDOS Top | TPA Max | Headroom  | Status |
     +----------------------+----------+---------+-----------+--------+
     | RomWBW RC2014 CP/M  *| 0xD800   | 53.75 KB | +  4,352 B |   PASS  |
     | Standard 64K CP/M    | 0xDC00   | 54.75 KB | +  5,376 B |   PASS  |
     | Minimal 64K CP/M     | 0xD000   | 51.75 KB | +  2,304 B |   PASS  |
     | CP/M Plus (Banked)   | 0xF600   | 61.25 KB | + 12,032 B |   PASS  |
     +----------------------+----------+---------+-----------+--------+
     ```
   * **Strict Merge Authorization Scope**:
     - User authorization to merge is strictly single-use and scoped ONLY to
       the specific commits evaluated and approved at that moment.
     - NEVER assume prior user merge approval carries forward to subsequent
       bug fixes, remediation commits, or regression patches.
     - Every newly created commit MUST independently complete full validation,
       present evidence, and await fresh, explicit user approval before merge.

9. **Validation Test Script Output Standards (MANDATORY & ENFORCED)**:
   * All version-controlled automated test scripts (under `tests/`) must adhere
     to a standardized, three-tier sequential logging convention to ensure
     clear diagnostic pinpointing in automated and headless environments.
   * **Tag Prefixes**:
     - `[*]` (Asterisk): **Initiation Banner**. Logged immediately before
       actions in a step begin. Must include the step number and end with `...`:
       `[*] Step <N>: <Action or Target description>...`
     - `[+]` (Plus): **Completion / Success Tag**. Logged immediately after
       step assertions pass:
       `[+] Step <N>: <Verified Outcome description>.`
     - `[-]` (Minus): **Failure / Error Tag**. Logged upon assertion failure
       or timeout, detailing what failed and capturing diagnostic data:
       `[-] Step <N>: <Failure description>. Buffer: {repr(out[-300:])}`
   * **Sequential Step Numbering**:
     - Every distinct logical test phase must have a 1-based sequential step
       number: `Step 1:`, `Step 2:`, ..., `Step <N>:`.
     - The step number must remain identical across initiation
       (`[*] Step <N>:`), all intermediate assertions, failure logs
       (`[-] Step <N>:`), and the success log (`[+] Step <N>:`).
   * **Stream Flushing**:
     - All test logging `print()` statements must specify `flush=True` to
       prevent stdout buffering across PTYs and background tasks.
   * **Failure Diagnostic State**:
     - All failure logs must capture the terminal buffer or unexpected data
       (e.g. `Buffer: {repr(out)}` or `Buffer: {repr(out[-300:])}`) to allow
       instant root-cause analysis from log files.
   * **Suite Completion Banner**:
     - Tests must conclude with a standardized summary banner reporting elapsed
       wall-clock time:
       `[+] All <Suite Name> tests PASSED in {elapsed:.2f}s!`
   * **Line Width**:
     - All print statements and string concatenations must strictly satisfy
       the $\le 80$ characters per line limit.
   * **Acceptable Pattern**:
     ```python
     # [*] Initiation
     print("[*] Step 4: Entering Editor Mode ('e')...", flush=True)
     os.write(master, b"e")
     out_edit = read_until(master, b"^K: Editor keys", timeout=6.0)

     # [-] Failure with diagnostic context
     if b"(Untitled)" not in out_edit:
         print(f"[-] Step 4: Failed to enter editor mode. "
               f"Buffer: {repr(out_edit)}", flush=True)
         return False

     # [+] Success
     print("[+] Step 4: Entered editor mode with status bar verified.",
           flush=True)
     ```
   * **Unacceptable Patterns**:
     ```python
     # [UNACCEPTABLE: missing Step prefix, missing flush, no diagnostic buffer]
     print("[*] Entering editor mode...")
     if not ok:
         print("[-] Test failed.")
         return False
     print("[+] Editor mode OK.")

     # [UNACCEPTABLE: mismatched step numbers between start and failure logs]
     print("[*] Step 3: Launching editor...", flush=True)
     if not ok:
         print("[-] Step 4: Launch failed.", flush=True)
     ```

10. **Workspace-Isolated Disk Image Architecture (MANDATORY & ENFORCED)**:
    * **Vendor Golden Base Immutability**:
      - The vendor RomWBW disk image at
        `tools/romwbw_src/Binary/hd1k_combo.img` is strictly immutable and
        read-only (`chmod 444`).
      - Under NO circumstances may any agent, build script, test harness, or
        tool write to, modify, truncate, or inject files into this vendor
        image.
      - Mutating the vendor golden image contaminates other workspaces and
        destroys cross-workspace build reproducibility.
    * **Workspace-Local Disk Images**:
      - Every agent workspace must maintain its own dedicated disk image at
        `<workspace>/disks/hd1k_combo.img`.
      - The `disks/` directory and `*.img` files are ignored by git
        (`.gitignore`) to prevent repository bloat while providing full local
        isolation.
    * **Sparse Initialization & Copy-on-Write**:
      - The local image is initialized on demand from the vendor golden base
        using sparse allocation:
        ```bash
        cp --sparse=always $(GOLDEN_IMAGE) $(IMAGE)
        chmod 644 $(IMAGE)
        ```
      - This creates a zero-overhead, copy-on-write sparse file (~50 MB
        allocated blocks) in milliseconds without duplicating storage.
    * **Build System & Test Harness Conformance**:
      - `Makefile` defaults to `IMAGE ?= disks/hd1k_combo.img` with automatic
        sparse creation via the `$(IMAGE)` dependency rule and `init-image`.
      - `make clean-image` removes the workspace `disks/` directory to allow
        clean re-initialization.
      - All automated test scripts (under `tests/`) must resolve `img_file`
        to `os.path.join(repo_root, "disks", "hd1k_combo.img")` and
        auto-initialize via `cp --sparse=always` if not already present.
      - Test scripts and emulators must never point to the vendor golden
        image for read-write execution.

11. **Prohibition of First-Person Speech (MANDATORY & ENFORCED)**:
    * Agents must NEVER use first-person speech or pronouns such as "I",
      "me", "my", "mine", "myself", "we", "us", "our", or "ours".
    * All communications with the user, progress updates, status reports,
      commit messages, test logs, code comments, and documentation must be
      phrased strictly in objective, third-person, passive, or imperative voice
      (e.g., "The test suite passed", "SEC.COM has been verified", "Applying
      patch to buffer.c", "The merge completed successfully").
    * **Rationale**:
      - Enforces professional, impersonal, and objective engineering standards
        across all agent interactions, commits, and logs.
      - Keeps conversation logs concise, factual, and free of anthropomorphic
        affectations or subjective framing.

12. **Specification Fidelity & Ambiguity Resolution (MANDATORY)**:
    * **Prohibition of Guessing & Improvised Assumptions**:
      - Agents must NEVER guess, assume, or improvise implementation details
        when working from specification documents (e.g. `docs/UI_UX_DESIGN.md`,
        `docs/ARCHITECTURE.md`, `plugins/PLUGIN_ABI.md`, or test requirements).
      - Implementing unverified assumptions introduces cross-port divergence,
        violates memory or platform constraints, and creates technical debt.
    * **Mandatory Clarification Gate**:
      - Whenever a specification is silent, incomplete, ambiguous, or contains
        conflicting requirements, agents MUST pause implementation and request
        explicit clarification from the user before writing or modifying code.
      - Examples requiring clarification include:
        * Missing error-handling policies or recovery behaviors.
        * Unspecified boundary limits, buffer sizes, or overflow semantics.
        * Ambiguous keyboard shortcuts, screen layouts, or prompt phrasing.
        * Unclear register conventions, calling contracts, or ABI definitions.
        * Conflicting statements across different specification documents.
    * **Structured Inquiry Standards**:
      - Clarification requests must be concise, concrete, and actionable:
        1. Pinpoint the exact ambiguity, conflict, or omitted detail.
        2. Identify the affected files, routines, or subsystem components.
        3. Explain the technical trade-offs or architectural implications.
        4. Present viable options (e.g. Option A vs. Option B) to assist
           decision-making.
    * **Specification Update Upon Clarification**:
      - Once the user resolves an ambiguity, agents must immediately update
        the authoritative specification document to record the clarification,
        ensuring all other agent workspaces remain aligned.

13. **Python Security & Backdoor Prevention (MANDATORY & ENFORCED)**:
    * **Mandatory Static Security Audit (`check_py_security.py`)**:
      - Every Python script added or modified in the repository MUST pass
        the zero-dependency AST and Unicode BiDi security scanner before
        commit and prior to requesting merge to `master`:
        ```bash
        python3 check_py_security.py
        ```
        or:
        ```bash
        make check-security
        ```
      - Command options:
        * `python3 check_py_security.py`: Audits all tracked `.py` files.
        * `python3 check_py_security.py --staged`: Audits staged git index
          blobs (enforced automatically by `.githooks/pre-commit`).
        * `python3 check_py_security.py --diff`: Audits modified/new `.py`
          files in the working tree.
        * `python3 check_py_security.py --summary`: Includes allowlisted
          capability entries in the audit report.
      - Enforced rule classes (`PYSEC-000` through `PYSEC-011`):
        * `PYSEC-000`: Unparseable Python syntax preventing static audit.
        * `PYSEC-001`: Unicode Trojan Source / BiDi override controls
          (strictly prohibited; never allowlistable).
        * `PYSEC-002`: Dynamic execution (`eval`, `exec`, `compile`,
          `__import__`, dynamic `importlib.import_module`, `getattr` on
          `builtins`).
        * `PYSEC-003`: Unsafe deserialization (`pickle`, `marshal`, `shelve`,
          `yaml.load` without `SafeLoader`).
        * `PYSEC-004`: Network modules and listeners (`socket`, `urllib`,
          `http.client`, `requests`, `paramiko`, `asyncio` network calls).
        * `PYSEC-005`: Shell execution (`os.system`, `os.popen`, `pty.spawn`,
          `subprocess(..., shell=True)`).
        * `PYSEC-006`: Restricted network/admin binaries (`curl`, `wget`,
          `nc`, `ssh`, `sudo`, `crontab`, `systemctl`) and inline
          `python -c` in `subprocess`.
        * `PYSEC-007`: Native FFI imports (`ctypes`, `cffi`).
        * `PYSEC-008`: Sensitive host path literals (`.ssh`,
          `authorized_keys`, `id_rsa`, `/etc/shadow`, `.bashrc`, `/dev/tcp/`,
          `.gnupg`, `.aws`, `.git/hooks`).
        * `PYSEC-009`: Obfuscation payloads (large `base64` blobs or combined
          decode imports with dynamic execution).
        * `PYSEC-010`: Privilege escalation (`os.setuid`, `os.chroot`, SUID
          `chmod`).
        * `PYSEC-011`: Direct process replacement (`os.exec*`, `os.spawn*`).
    * **Human-Reviewed Capability Policy & SHA-256 Pinning**:
      - `security_policy.json` records the exact, human-reviewed per-file
        capability policy for legitimate repo tools (e.g. local ZEsarUX
        ZRCP loopback sockets, `pty.fork()` test harnesses, `.so`/PAM FFI).
      - Every entry in `security_policy.json` MUST be pinned to the exact
        reviewed file content via `"sha256"`. Modifying even a single byte of
        a pinned file automatically invalidates the pin and reverts findings
        to a hard **BLOCK** (`SHA-256 pin mismatch`) until re-reviewed.
      - Entries marked `"severity": "warn"` emit visible `[!] WARNING:`
        lines on every audit run while passing only for the exact pinned
        SHA-256 digest.
      - Agents are STRICTLY FORBIDDEN from silently adding entries, updating
        `"sha256"` hashes in `security_policy.json`, weakening rules in
        `check_py_security.py`, or bypassing `.githooks/pre-commit` (e.g.
        via `git commit --no-verify`). Any policy addition, pin refresh, or
        rule change MUST be explicitly justified and approved by the user.
      - `.githooks/pre-receive.colossus.sample` provides a server-side push
        gate template backed by an admin-owned copy of `check_py_security.py`
        and `security_policy.json` outside the repository.
    * **Defense-in-Depth Runtime Containment (`tools/py_sandbox_run.py`)**:
      - When validating newly authored or untrusted Python scripts, execute
        them through the runtime sandbox launcher:
        ```bash
        python3 tools/py_sandbox_run.py <script.py> [args...]
        ```
      - The sandbox layers static AST preflight, optional Linux kernel
        network namespace isolation (`bwrap --unshare-net` / `unshare -rn`),
        and Python 3 `sys.addaudithook()` enforcement blocking runtime
        network calls, `os.system()`, `ctypes.dlopen()`, dangerous
        subprocesses, sensitive host paths, and writes outside the workspace
        or system temp directory.
    * **Security Suite Regression Gate**:
      - Any change to security tooling or policies MUST pass
        `python3 tests/test_py_security.py` in addition to
        `make check-security` before merge authorization is requested.

---

## 3. Prohibited Linux Commands (STRICTLY FORBIDDEN)

To safeguard user data, repository integrity, and the host operating system,
agents are strictly forbidden from executing certain destructive or high-risk
Linux commands. Any attempt to use these commands is a critical violation.

### 1. Destructive File Deletion (`rm`)
* **Prohibited**:
  - `rm -rf *`, `rm -rf *.*`, `rm -rf ./*`, `rm -rf /`, `rm -rf ~`: Wildcard
    or root/home recursive wipes.
  - `rm -rf <dir>` without explicit user confirmation.
  - `rm` without a specific, unambiguous filename or path (e.g. `rm -f ./-`
    or `rm -f -` where the target resembles a flag or stdin).
  - Blind batch deletions using globbing (e.g. `rm *.asm`, `rm *.py`).
* **Permitted**:
  - `rm <exact_single_filename>` for specific build artifacts or temporary files
    known to be safe to delete (or use `make clean`).
  - Target explicit files: `rm -f /full/path/to/specific_file.tmp`.

### 2. Destructive Git Commands
* **Prohibited**:
  - `git clean -fd` or `git clean -fdx`: Permanently destroys untracked files
    and work-in-progress.
  - `git reset --hard` (unless explicitly instructed by the user).
  - `git checkout .`, `git checkout -- .`, `git restore .`: Wipes unstaged
    edits across the entire repository.
  - `git push --force`, `git push -f`, or `git push --delete` on protected
    branches (`master`, `agy*_dev_branch`).
  - `git branch -D` on branches containing unmerged work.
* **Permitted**:
  - Scoped restores of individual files: `git restore <specific_file>`.
  - Staging/unstaging: `git add`, `git restore --staged <specific_file>`.
  - Inspecting status: `git status`, `git diff`, `git log`.

### 3. Raw Disk & Filesystem Modification
* **Prohibited**:
  - Direct in-place mutation, overwriting, truncation, or injection into the
    vendor RomWBW disk image (`tools/romwbw_src/Binary/hd1k_combo.img`). All
    disk modifications must strictly target workspace-local
    `disks/hd1k_combo.img`.
  - `dd` targeting block devices (e.g. `dd if=... of=/dev/sd*`, `/dev/nvme*`,
    `/dev/loop*`).
  - `mkfs`, `fdisk`, `parted`, `gparted`, `sfdisk`, `mkswap`.
  - `mount`, `umount` (unless operating within a sandboxed virtual image).
* **Permitted**:
  - Modifying workspace-isolated disk images inside `disks/`
    (e.g. `disks/hd1k_combo.img`) via `cpmtools` or virtual emulators.

### 4. Privilege Escalation & `sudo` Commands (STRICTLY FORBIDDEN)
* **Prohibited**:
  - `sudo` (any invocation, e.g. `sudo <cmd>`, `sudo -n`, `sudo su`, etc.).
    Executing any command with `sudo` is strictly prohibited.
  - `su`, `pkexec`, `doas`, or any privilege escalation mechanism.
  - Modifying `/etc`, `/usr`, `/var`, `/boot`, `/lib`, or system directories.
  - Modifying system services or firewall rules (`systemctl`, `ufw`,
    `iptables`).
  - Recursive permission changes on wide directories (`chmod -R 777 /`,
    `chown -R ... /`).
  - `shutdown`, `reboot`, `poweroff`, `init`.
  - `killall`, `kill -9 -1`, or terminating processes outside the agent task.
* **Rationale**:
  - Agents operate with standard unprivileged user permissions. Privilege
    escalation can corrupt host OS configuration, bypass isolation, or hang
    waiting on interactive password prompts in non-interactive subshells.

### 5. Blind Network & Execution Piping
* **Prohibited**:
  - Pipe-to-shell patterns: `curl ... | bash`, `wget ... | sh`, `fetch | zsh`.
  - Installing system-wide packages (`apt-get install`, `rpm`, `dnf`, `pacman`).
  - Executing untrusted remote scripts or downloading unverified binaries.

### 6. Absolute Prohibition of "python -c" & Use of Python Scripts
* **Prohibited**:
  - `python -c "..."`, `python3 -c "..."`, or any variant of inline Python
    command-line evaluation strings (both single-line and multi-line).
  - Arbitrary Python evaluation one-liners embedded in shell commands or
    command chains.
* **Required**:
  - Standalone Python scripts MUST always be constructed and executed instead
    of inline `-c` snippets.
  - Always write a persistent script to disk (in the scratch directory or
    `tests/`) and execute it by filename:
    ```bash
    python3 tests/scratch_probe.py
    ```
  - For line length checks, always use the audited repository scripts:
    `python3 check_line_length.py` or `make check-lines`.
  - For TPA and plugin checks, use `python3 check_tpa.py` and
    `python3 check_plugin.py`.
* **Rationale**:
  - Constructing and executing scripts by filename allows the user to grant
    the agent permission to run Python scripts by name only once for the project
    (command prefix auto-approval).
  - In contrast, `python -c` inline code snippets create unique command strings
    on every invocation, which breaks tool approval prefix matching and
    repeatedly forces the user to manually review and approve modal prompts.

---

## 4. Multi-Agent Workspace Architecture & On-boarding

To allow multiple autonomous agents (e.g. `agy1` through `agy17`) to work
concurrently without colliding, the project uses isolated git worktrees
and dedicated development branches.

### Repository & Worktree Topology
- **Master Worktree (Main Clone)**:
  `projects/experiment/src/screen_editor`
  Dedicated solely to the `master` branch. Agents must never perform active
  feature development directly inside this directory.
- **Agent Worktrees & Subsystem Responsibilities**:
  `projects/experiment/src/se.com_dev/agy<N>_dev`
  Each agent operates within its own dedicated directory checked out to its
  corresponding dev branch (`agy<N>_dev_branch`). Specific subsystem
  responsibilities are assigned as follows:
  - `agy1` -> NEXT variants (`SE_NEXT.COM`, `SE.NEX`, `.se`, `dot_se`)
  - `agy2` -> Linux C (`se-linux`, native POSIX C profile)
  - `agy3` -> Linux Python (`se-py`, Python 3 native profile)
  - `agy4` -> SEC.COM C CP/M-80 (CP/M 2.2 C profile)
  - `agy5` -> SE.COM Z80 assembly CP/M-80 (core assembly, memory, paging)
  - `agy6` -> UI_UX_DESIGN.md and docs (design specification & documentation)
  - `agy7` -> Linux Rust (`se-rs`, native Rust profile)
  - `agy8` -> Linux Pascal (`se-pas`, Free Pascal native profile)
  - `agy9` -> Linux ADA (`se-ada`, GNAT Ada native profile)
  - `agy10` -> Linux Algol-68 (`se-a68`, Algol 68 native profile)
  - `agy11` -> SE.CMD CP/M-86 (16-bit CP/M-86 x86 assembly profile)
  - `agy12` -> Linux Go (`se-go`, native Go profile)
  - `agy13` -> Linux LISP (`se-lisp`, Common Lisp / Scheme native profile)
  - `agy14` -> Linux Perl (`se-pl`, Perl 5 native profile)
  - `agy15` -> Linux Fortran (`se-for`, Fortran 95/2003 native profile)
  - `agy16` -> Linux C++ (`se-cpp`, native C++20 profile)
  - `agy17` -> Linux Java (`se-java`, OpenJDK/JVM native profile)
- **Workspace-Isolated Storage**:
  `src/se.com_dev/agy<N>_dev/disks/`
  Each agent operates on its own isolated disk image (`disks/hd1k_combo.img`)
  sparsely cloned from `tools/romwbw_src/Binary/hd1k_combo.img`. No agent may
  ever touch another workspace's `disks/` or the shared RomWBW vendor image.

### Agent On-boarding Procedure (e.g. for `agy3`)
When initializing a new agent instance (e.g. `agy3`):
1. **Create the dedicated worktree and branch**:
   From the main repo (`projects/experiment/src/screen_editor`):
   ```bash
   git worktree add ../se.com_dev/agy3_dev -b agy3_dev_branch master
   ```
2. **Switch to agent workspace**:
   Ensure all file edits, builds, and test commands are executed strictly
   within `projects/experiment/src/se.com_dev/agy3_dev`.
3. **Configure local git hooks & human operator identity**:
   ```bash
   git config core.hooksPath .githooks
   git config user.name "<Human User Name>"
   git config user.email "<human.user@example.com>"
   ```
   *(Set `user.name` and `user.email` to the actual human user operating the
   AI agent; never reuse another developer's or maintainer's identity.)*
4. **Publish initial branch to remote**:
   ```bash
   git push -u colossus agy3_dev_branch
   ```
5. **Initialize workspace-isolated disk image**:
   ```bash
   make init-image
   ```

### Daily Agent Workflow & Synchronization
1. **Always verify identity & branch**:
   Run `git status` at startup to confirm working tree is clean and on the
   correct `agy<N>_dev_branch`.
2. **Syncing latest changes from master**:
   Fetch from colossus and merge master into the agent's dev branch:
   ```bash
   git fetch colossus
   git merge colossus/master
   ```
3. **Promoting changes to master**:
   - **Mandatory Pre-Merge Validation**: Agents must not merge unvalidated
     commits. All changes must be fully built, tested, and verified.
   - **Mandatory Multi-Variant Build Verification (`build_all_variants.py`)**:
     Agents MUST execute `python3 build_all_variants.py` (or `make build-all`)
     prior to requesting authorization to merge to `master`. All 19 SE targets
     must achieve 100% PASS status. A build failure or regression across any
     variant strictly blocks merging to `master`. The full summary table from
     `build_all_variants.py` must be presented to the user as evidence.
   - **Mandatory Terminal Restoration Audit**: Run
     `python3 tests/test_shell_terminal_restore.py --<variant>` for all SE
     variants touched by the branch. Broken terminal handling strictly blocks
     merging to `master`.
   - **Mandatory Directory Navigation Audit**: Run
     `python3 tests/test_directory_navigation.py --<variant>` for all SE
     variants touched by the branch. Directory navigation failures strictly
     block merging to `master`.
   - **Mandatory Test Results Summary**: Agents must provide a comprehensive
     summary of test results to the user before requesting approval to merge
     into `master`.
   - **Mandatory TPA Headroom Evidence**: Agents MUST provide a summary table
     of the `SE.COM` headroom TPA result (from `python3 check_tpa.py SE.COM`)
     verifying positive headroom below BDOS (`0xD800`) as part of the
     evidence provided when requesting permission to merge to `master`.
   - **Explicit User Approval Required**: Only when explicitly requested and
     approved by the user:
     - Commit all work cleanly to `agy<N>_dev_branch`.
     - Merge `agy<N>_dev_branch` into `master` (in `src/screen_editor`).
     - Push both `master` and `agy<N>_dev_branch` to `colossus`.
     - **Zero Carry-Forward Policy**: User approval applies strictly to the
       exact commit hash(es) presented. Any subsequent commit created to fix
       bugs, regressions, formatting, or test failures revokes merge eligibility
       until a new test summary and TPA table are reviewed and approved.
     - **No Autonomous Merging**: Agents must STOP after presenting evidence
       and wait for explicit user instruction before touching the `master`
       branch or pushing to `colossus/master`.

---

## 5. Protected Branches (ENFORCED ON COLOSSUS & LOCAL HOOKS)

The following branches are strictly protected from deletion, history
rewriting (force pushes), and rogue direct commits:
* `master`
* `agy*_dev_branch` (e.g. `agy1_dev_branch`, `agy2_dev_branch`, ...,
  `agy17_dev_branch`)

Enforced by:
1. Server-side `pre-receive` hook on Colossus (`/git_repos/screen_editor.git`).
2. Client-side `pre-push` hook (`.githooks/pre-push`).
3. Local commit protection hooks (`.githooks/pre-commit` and
   `.githooks/commit-msg`):
   - Prohibit writing direct commits to the head of the local `master` branch.
   - Merging feature/dev branches into `master` (fast-forward or merge commit)
     is permitted.

All updates to these branches must be fast-forward or standard merge commits.
Never attempt `git push --force` or `git push --delete` on these branches.

---

## 6. Porting SE.COM

All AI agents and developers implementing, maintaining, or extending ported
variants of the Screen Editor (such as the Linux C profile `se-linux`, Python
port `se-py`, Rust native `se-rs`, CP/M-86 `SE.CMD`, or ZX Spectrum Next
targets) must conform strictly to the canonical Look and Feel, functional
behavior, keybinding matrix, and testing requirements defined in:

- **Authoritative Specification Document**:
  [`docs/UI_UX_DESIGN.md`](docs/UI_UX_DESIGN.md).

