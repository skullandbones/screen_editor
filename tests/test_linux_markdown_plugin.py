#!/usr/bin/env python3
"""test_linux_markdown_plugin.py - Markdown Plugin Spec Conformance for Linux.

Validates the native Linux SE MARKDOWN.SO plugin against the canonical
Markdown plugin specifications across all compatible Linux SE profiles:
  1. Build verification of target SE binary and plugins/markdown.so.
  2. Launch target SE directly with sample README.MD document.
  3. Trigger Context Plugin Menu (Ctrl+P) and verify MARKDOWN descriptor.
  4. Execute MARKDOWN plugin and verify reader mode:
     - 5-field status bar with '#' rendered screen marker (e.g. README.MD#).
     - Geometry 80x24 and platform field (Linux).
     - Heading 1, bold styling, underline link, inline code, and backticks.
  5. Test viewport navigation:
     - Down / Up arrows and Enter key line advancement.
     - Non-movement keys (j, k, space, bs) do not move view.
     - Scrolling past opening code fence with indented content.
     - Bottom / Top jumps (Ctrl+G, Ctrl+T, Ctrl+End, Ctrl+Home).
     - Column panning (End / Ctrl+E to Col 40, Home / Ctrl+A to Col 0).
     - Paging (Ctrl+V / PgDn, Ctrl+U / PgUp).
  6. Test Ctrl+K interactive help screen modal, content, and space dismissal.
  7. Test Ctrl+S save rendered text file dialog, edit box editing, and export.
  8. Exit reader mode ('q') and verify editor restored cleanly.
  9. Exit SE cleanly via Ctrl+Q to host shell.
 10. Verify saved EXPORT.TXT on disk and reopening in target SE.
 11. Verify direct Ctrl+Q exit from within Markdown reader mode.

Supported Profile Flags:
  --linux / --se-linux: Linux Native C (se-linux) [default]
  --cpp / --se-cpp:     Linux Native C++ (se-cpp)
  --rust / --se-rs:     Linux Native Rust (se-rs)
  --python / --se-py:   Linux Native Python (ports/python/bin/se)
  --pascal / --se-pas:  Linux Native Pascal (se-pas)
  --ada / --se-ada:     Linux Native Ada (se-ada)
  --for / --fortran:    Linux Native Fortran (se-for)
  --lisp / --se-lisp:   Linux Native Lisp (se-lisp)
  --go / --se-go:       Linux Native Go (se-go)
  --java / --se-java:   Linux Native Java (se-java)
  --pl / --perl:        Linux Native Perl (se-pl)
  --a68 / --se-a68:     Linux Native Algol 68 (se-a68)
  --all:                Run test suite across all profiles sequentially

Part of SE.COM / Multi-Platform Modular Screen Editor Architecture.
"""

import fcntl
import os
import pty
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import time
import tty

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)

PROFILES = {
    "linux": {
        "name": "Linux Native C (se-linux)",
        "bin": os.path.join(PROJECT_DIR, "se-linux"),
        "make_target": "se-linux",
        "env": None,
        "flags": ["--linux", "--se-linux"],
    },
    "cpp": {
        "name": "Linux Native C++ (se-cpp)",
        "bin": os.path.join(PROJECT_DIR, "se-cpp"),
        "make_target": "se-cpp",
        "env": None,
        "flags": ["--cpp", "--se-cpp"],
    },
    "rust": {
        "name": "Linux Native Rust (se-rs)",
        "bin": os.path.join(PROJECT_DIR, "se-rs"),
        "make_target": "se-rust",
        "env": None,
        "flags": ["--rust", "--se-rs"],
    },
    "python": {
        "name": "Linux Native Python (se-py)",
        "bin": os.path.join(PROJECT_DIR, "ports", "python", "bin", "se"),
        "make_target": None,
        "env": {
            "PYTHONPATH": os.path.join(PROJECT_DIR, "ports", "python")
        },
        "flags": ["--python", "--se-py", "--py"],
    },
    "pascal": {
        "name": "Linux Native Pascal (se-pas)",
        "bin": os.path.join(PROJECT_DIR, "se-pas"),
        "make_target": "se-pas",
        "env": None,
        "flags": ["--pascal", "--se-pas"],
    },
    "ada": {
        "name": "Linux Native Ada (se-ada)",
        "bin": os.path.join(PROJECT_DIR, "se-ada"),
        "make_target": "se-ada",
        "env": None,
        "flags": ["--ada", "--se-ada"],
    },
    "fortran": {
        "name": "Linux Native Fortran (se-for)",
        "bin": os.path.join(PROJECT_DIR, "se-for"),
        "make_target": "se-for",
        "env": None,
        "flags": ["--for", "--fortran", "--se-for"],
    },
    "lisp": {
        "name": "Linux Native Lisp (se-lisp)",
        "bin": os.path.join(PROJECT_DIR, "se-lisp"),
        "make_target": "se-lisp",
        "env": None,
        "flags": ["--lisp", "--se-lisp"],
    },
    "go": {
        "name": "Linux Native Go (se-go)",
        "bin": os.path.join(PROJECT_DIR, "se-go"),
        "make_target": "se-go",
        "env": None,
        "flags": ["--go", "--se-go"],
    },
    "java": {
        "name": "Linux Native Java (se-java)",
        "bin": os.path.join(PROJECT_DIR, "se-java"),
        "make_target": "se-java",
        "env": None,
        "flags": ["--java", "--se-java"],
    },
    "perl": {
        "name": "Linux Native Perl (se-pl)",
        "bin": os.path.join(PROJECT_DIR, "se-pl"),
        "make_target": "se-pl",
        "env": None,
        "flags": ["--pl", "--perl", "--se-pl"],
    },
    "a68": {
        "name": "Linux Native Algol 68 (se-a68)",
        "bin": os.path.join(PROJECT_DIR, "se-a68"),
        "make_target": "se-a68",
        "env": None,
        "flags": ["--a68", "--se-a68"],
    },
}


def print_usage():
    """Print command line usage syntax for test runner."""
    print("Usage: python3 tests/test_linux_markdown_plugin.py [PROFILE_FLAG]")
    print()
    print("Supported Profile Flags:")
    print("  --linux              Linux Native C (se-linux) [default]")
    print("  --cpp / --se-cpp     Linux Native C++ (se-cpp)")
    print("  --rust / --se-rs     Linux Native Rust (se-rs)")
    print("  --python / --se-py   Linux Native Python (ports/python/bin/se)")
    print("  --pascal / --se-pas  Linux Native Pascal (se-pas)")
    print("  --ada / --se-ada     Linux Native Ada (se-ada)")
    print("  --for / --fortran    Linux Native Fortran (se-for)")
    print("  --lisp / --se-lisp   Linux Native Lisp (se-lisp)")
    print("  --go / --se-go       Linux Native Go (se-go)")
    print("  --java / --se-java   Linux Native Java (se-java)")
    print("  --pl / --perl        Linux Native Perl (se-pl)")
    print("  --a68 / --se-a68     Linux Native Algol 68 (se-a68)")
    print("  --all                Run across all profiles sequentially")
    print("  -h, --help           Display this help message and exit")


def select_profile(argv):
    """Select SE target profile based on CLI flags or default to --linux."""
    for key, prof in PROFILES.items():
        if any(flag in argv for flag in prof["flags"]):
            return key, prof
    return "linux", PROFILES["linux"]


def set_pty_size(fd, rows=24, cols=80):
    """Set the PTY terminal window dimensions."""
    winsize = struct.pack("HHHH", rows, cols, 0, 0)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)


def read_until(master_fd, match_bytes, timeout=12.0):
    """Read from master_fd until match_bytes is found or timeout expires."""
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([master_fd], [], [], 0.03)
        if r:
            try:
                data = os.read(master_fd, 1024)
                if not data:
                    break
                buf += data
                if match_bytes in buf:
                    return True, buf
            except (BlockingIOError, OSError):
                pass
    return False, buf


def drain_all(master_fd, quiet_time=0.1):
    """Read all available bytes from master_fd until idle."""
    time.sleep(0.05)
    buf = b""
    while True:
        r, _, _ = select.select([master_fd], [], [], quiet_time)
        if not r:
            break
        try:
            chunk = os.read(master_fd, 4096)
            if not chunk:
                break
            buf += chunk
        except (BlockingIOError, OSError):
            break
    return buf


def wait_process_exit(proc, timeout=3.0):
    """Wait for child process to terminate, killing if unresponsive."""
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        return proc.wait(timeout=1.0)


def build_binaries(repo_root, make_target, target_name):
    """Ensure target binary and plugins/markdown.so are compiled."""
    print(f"[*] Building {target_name} and plugins-linux...", flush=True)
    cmd = ["make"]
    if make_target:
        cmd.append(make_target)
    cmd.append("plugins-linux")
    res = subprocess.run(
        cmd,
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        print(f"[-] Compilation failed:\n{res.stderr}", flush=True)
        return False
    return True


def run_conformance_suite(profile_key, profile):
    t_start = time.time()
    script_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(script_dir)
    target_name = profile["name"]
    se_bin = profile["bin"]
    make_target = profile["make_target"]
    md_so = os.path.join(repo_root, "plugins", "markdown.so")

    proc_env = os.environ.copy()
    if profile.get("env"):
        proc_env.update(profile["env"])

    timeout_mult = 1.5 if profile_key in ("a68", "java") else 1.0

    if not build_binaries(repo_root, make_target, target_name):
        return 1

    temp_dir = tempfile.mkdtemp(prefix="se_md_conf_")
    readme_path = os.path.join(temp_dir, "README.MD")
    saved_txt_path = os.path.join(temp_dir, "EXPORT.TXT")

    readme_lines = [
        b"# Sample Project Title\r\n",
        b"## Introduction\r\n",
        b"This markdown is rendered in **SE** screen editor.\r\n",
        (b"See [docs/HARDWARE_COMPATIBILITY.md]"
         b"(docs/HARDWARE_COMPATIBILITY.md).\r\n"),
        (b"## Specifying the Tools Location "
         b"(`TOOLS_DIR` / `TOOL_DIR`)\r\n"),
        b"#### 1. System Package Prerequisites (Debian / Ubuntu)\r\n",
        (b"  v3.6.0 and later. Interfaces directly with standardized "
         b"HBIOS `RST 08H`\r\n"),
        b"  protection. See\r\n",
        b"---\r\n",
        b"- First item\r\n",
        b"> Blockquote sample text\r\n",
        b"```\r\n",
        b"LD A, 42\r\n",
        b"RET\r\n",
        b"```\r\n",
    ]
    for i in range(16, 32):
        readme_lines.append(f"Paragraph line {i} content text.\r\n".encode())
    readme_lines.extend([
        b"| Option | Description |\r\n",
        b"|---|---|\r\n",
        (b"| --tools-dir <dir> | Retro tools path "
         b"(or TOOLS_DIR environment var). |\r\n"),
        (b"| --steps <N> | Number of random chaos actions "
         b"to send (default: 100). |\r\n"),
    ])

    with open(readme_path, "wb") as f:
        f.writelines(readme_lines)

    # Prepare plugins directory in temporary working area
    os.makedirs(os.path.join(temp_dir, "plugins"), exist_ok=True)
    shutil.copy(md_so, os.path.join(temp_dir, "plugins", "markdown.so"))
    with open(os.path.join(temp_dir, "plugins", "PLUGIN.CFG"), "w") as cfg:
        cfg.write("3,plugins/markdown.so,1\n")
        cfg.write("SLOT3=plugins/markdown.so\n")

    master, slave = pty.openpty()
    tty.setraw(slave)
    set_pty_size(slave, rows=24, cols=80)
    os.set_blocking(master, False)

    proc = subprocess.Popen(
        [se_bin, "README.MD"],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        cwd=temp_dir,
        env=proc_env,
        close_fds=True,
    )
    os.close(slave)

    try:
        # Step 2: Verify README.MD loaded into editor mode
        print(f"[*] Step 2: Launching {target_name} with README.MD...",
              flush=True)
        ok, out = read_until(master, b"^K: Editor keys",
                             timeout=12.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 2: Failed to open README.MD in editor. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 2: README.MD loaded into editor mode.", flush=True)

        # Step 3: Trigger Context Plugin Menu (Ctrl+P)
        print("[*] Step 3: Triggering Context Plugin Menu (Ctrl+P)...",
              flush=True)
        time.sleep(0.3)
        os.write(master, b"\x10")
        ok, out = read_until(master, b"MARKDOWN", timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 3: MARKDOWN option missing in menu. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 3: Context Plugin Menu shows MARKDOWN.", flush=True)

        # Step 4: Execute MARKDOWN plugin and verify reader mode
        print("[*] Step 4: Executing MARKDOWN plugin ('3')...", flush=True)
        time.sleep(0.3)
        os.write(master, b"3\r")
        ok, out = read_until(master, b"README.MD#",
                             timeout=10.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 4: Markdown reader mode not active. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"80x24" not in out:
            print(f"[-] Step 4: Geometry 80x24 missing in status bar. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"README.MD#" not in out:
            print(f"[-] Step 4: Rendered '#' marker missing in filename. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Linux" not in out:
            print(f"[-] Step 4: Platform format field missing in status bar. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Line    1/35   Col 0" not in out:
            print(f"[-] Step 4: Line/Col field missing in status bar. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Sample Project Title" not in out:
            print(f"[-] Step 4: Rendered title missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[1mSE\x1b[0m" not in out:
            print(f"[-] Step 4: Bold **SE** not rendered with ANSI bold. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"**SE**" in out:
            print(f"[-] Step 4: Literal ** markers not stripped. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[4mdocs/HARDWARE_COMPATIBILITY.md\x1b[0m" not in out:
            print(f"[-] Step 4: Link anchor text not underlined. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"[docs/HARDWARE_COMPATIBILITY.md]" in out:
            print(f"[-] Step 4: Link brackets not stripped. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"1. System Package Prerequisites" not in out:
            print(f"[-] Step 4: H4 heading text missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"# 1. System Package" in out:
            print(f"[-] Step 4: H4 leading hash not stripped. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Specifying the Tools Location (" not in out:
            print(f"[-] Step 4: H2 tools heading missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7mTOOLS_DIR\x1b[0m\x1b[1;4m" not in out:
            print(f"[-] Step 4: TOOLS_DIR inverse/underline missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7mTOOL_DIR\x1b[0m\x1b[1;4m" not in out:
            print(f"[-] Step 4: TOOL_DIR inverse/underline missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"DIR`)" in out:
            print(f"[-] Step 4: Literal backtick left before paren. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"HBIOS \x1b[7mRST 08H\x1b[0m" not in out:
            print(f"[-] Step 4: Indented line backticks not rendered. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"protection. See" not in out:
            print(f"[-] Step 4: Indented line truncated at end. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 4: MARKDOWN reader mode and status bar verified.",
              flush=True)

        # Step 5: Test navigation (Down, Up, Page/File jumps, Home/End)
        print("[*] Step 5: Testing viewport navigation in reader mode...",
              flush=True)
        time.sleep(0.3)
        os.write(master, b"\x1b[B")     # Down arrow
        ok, out = read_until(master, b"Line    2/35",
                             timeout=6.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: Down arrow failed to advance line. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b"\x1b[A")     # Up arrow
        ok, out = read_until(master, b"Line    1/35",
                             timeout=6.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: Up arrow failed to return to line 1. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Test Enter key to scroll down
        time.sleep(0.3)
        os.write(master, b"\r")         # Enter = scroll down 1 line
        ok, out = read_until(master, b"Line    2/35",
                             timeout=6.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: Enter key failed to advance line. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Verify extra keys j, k, space, backspace do not cause moves
        time.sleep(0.2)
        os.write(master, b"j")
        time.sleep(0.2)
        os.write(master, b"k")
        time.sleep(0.2)
        os.write(master, b" ")
        time.sleep(0.2)
        os.write(master, b"\x08")
        time.sleep(0.3)
        drain_all(master, quiet_time=0.2)
        os.write(master, b"\x1b[A")     # Up arrow back to line 1
        ok, out = read_until(master, b"Line    1/35",
                             timeout=6.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: Extra keys caused unexpected move. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Test scrolling past opening code fence (line 12) via Down Arrow
        for _ in range(12):
            os.write(master, b"\x1b[B")
            time.sleep(0.04)
        ok, out = read_until(master, b"Line   13/35",
                             timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: Failed to scroll to line 13. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"  LD A, 42" not in out:
            print(f"[-] Step 5: Code block content not indented. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"--- [code block] ---" not in out:
            print(f"[-] Step 5: Closing code fence missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Paragraph line 16 content text." not in out:
            print(f"[-] Step 5: Post-fence paragraph missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"  Paragraph line 16" in out:
            print(f"[-] Step 5: Post-fence text wrongly indented. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Test Ctrl+End (bottom of file) and Ctrl+Home (top of file)
        time.sleep(0.3)
        os.write(master, b"\x07")       # Ctrl+G (jump to bottom)
        ok, out = read_until(master, b"Line   14/35",
                             timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: Ctrl+G bottom jump failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b"\x14")       # Ctrl+T (jump to top)
        ok, out = read_until(master, b"Line    1/35",
                             timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: Ctrl+T top jump failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Test ANSI Ctrl+Home / Ctrl+End sequences
        time.sleep(0.3)
        os.write(master, b"\x1b[1;5F")  # Ctrl+End
        ok, out = read_until(master, b"Line   14/35",
                             timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: ESC [ 1 ; 5 F Ctrl+End jump failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b"\x1b[1;5H")  # Ctrl+Home
        ok, out = read_until(master, b"Line    1/35",
                             timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: ESC [ 1 ; 5 H Ctrl+Home jump failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Test Column Panning (End to Col 40, Home to Col 0)
        time.sleep(0.3)
        os.write(master, b"\x1b[F")     # End
        ok, out = read_until(master, b"Col 40  |", timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: End key pan to Col 40 failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b"\x1b[H")     # Home
        ok, out = read_until(master, b"Col 0   |", timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: Home key pan to Col 0 failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Test WordStar Ctrl+E (Col 40) and Ctrl+A (Col 0)
        time.sleep(0.3)
        os.write(master, b"\x05")       # Ctrl+E
        ok, out = read_until(master, b"Col 40  |", timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: Ctrl+E pan to Col 40 failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b"\x01")       # Ctrl+A
        ok, out = read_until(master, b"Col 0   |", timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: Ctrl+A pan to Col 0 failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Test Paging (PgDn / Ctrl+V, PgUp / Ctrl+U)
        time.sleep(0.3)
        os.write(master, b"\x1b[6~")    # PgDn
        ok, out = read_until(master, b"Line   14/35",
                             timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: PgDn page advance failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b"\x1b[5~")    # PgUp
        ok, out = read_until(master, b"Line    1/35",
                             timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: PgUp page return failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        time.sleep(0.3)
        os.write(master, b"\x16")       # Ctrl+V
        ok, out = read_until(master, b"Line   14/35",
                             timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: Ctrl+V page advance failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b"\x15")       # Ctrl+U
        ok, out = read_until(master, b"Line    1/35",
                             timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 5: Ctrl+U page return failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        drain_all(master)
        print("[+] Step 5: Viewport navigation verified.", flush=True)

        # Step 6: Test Ctrl+K Help Screen Modal
        print("[*] Step 6: Testing Ctrl+K Help screen...", flush=True)
        time.sleep(0.3)
        os.write(master, b"\x0b")       # Ctrl+K
        ok, out = read_until(master, b"Press any key to continue",
                             timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 6: Help modal footer missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"MARKDOWN VIEWER KEYS" not in out:
            print(f"[-] Step 6: Help modal title missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Ctrl+U / PgUp" not in out or b"Ctrl+V / PgDn" not in out:
            print(f"[-] Step 6: Page keys missing in help. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Ctrl+A / Home" not in out or b"Ctrl+E / End" not in out:
            print(f"[-] Step 6: Line keys missing in help. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Ctrl+T / ^Home" not in out or b"Ctrl+G / ^End" not in out:
            print(f"[-] Step 6: File jump keys missing in help. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b" ")          # Dismiss help screen with space
        ok, out = read_until(master, b"Col 0   |", timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 6: Failed to restore viewer after help. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 6: Ctrl+K Help screen verified.", flush=True)

        # Step 7: Test Ctrl+S Save Rendered Screen & Edit Box Editing
        print("[*] Step 7: Testing Ctrl+S Save rendered text & edit box...",
              flush=True)
        time.sleep(0.3)
        os.write(master, b"\x13")       # Ctrl+S
        ok, out = read_until(master, b"SAVE FILE (DIRECTORY",
                             timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 7: Save File screen not displayed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"README.TXT" in out:
            ok_fn, out_fn = True, out
        else:
            ok_fn, out_fn = read_until(master, b"README.TXT",
                                       timeout=8.0 * timeout_mult)
        if not ok_fn:
            print(f"[-] Step 7: Default save filename missing. "
                  f"Buffer: {repr(out_fn[-300:])}", flush=True)
            return 1
        drain_all(master, quiet_time=0.2)
        time.sleep(0.3)
        # Edit filename in the edit box by backspacing and typing EXPORT.TXT
        for _ in range(16):
            os.write(master, b"\x08")
            time.sleep(0.02)
        time.sleep(0.2)
        os.write(master, b"EXPORT.TXT\r")
        ok, out = read_until(master, b"^K: Help screen",
                             timeout=12.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 7: Viewer not restored after save. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Col 0   |" not in out:
            ok, out2 = read_until(master, b"Col 0   |",
                                  timeout=8.0 * timeout_mult)
            if not ok:
                print(f"[-] Step 7: Status bar missing after save. "
                      f"Buffer: {repr(out2[-300:])}", flush=True)
                return 1
        time.sleep(0.3)
        drain_all(master, quiet_time=0.2)
        print("[+] Step 7: Rendered text saved to EXPORT.TXT.", flush=True)

        # Step 8: Toggle Exit via 'q' back to normal editor
        print("[*] Step 8: Exiting reader mode via 'q'...", flush=True)
        time.sleep(0.3)
        os.write(master, b"q")
        ok, out = read_until(master, b"^K: Editor keys",
                             timeout=8.0 * timeout_mult)
        if not ok:
            print(f"[-] Step 8: Failed to restore normal editor mode. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 8: Normal editor mode restored cleanly.", flush=True)

        # Step 9: Clean exit from SE via Ctrl+Q
        print(f"[*] Step 9: Exiting {target_name} cleanly via Ctrl+Q...",
              flush=True)
        time.sleep(0.3)
        os.write(master, b"\x11")       # Ctrl+Q directly exits
        time.sleep(0.1)
        os.write(master, b"q")          # In case of save prompt
        exit_code = wait_process_exit(proc, timeout=4.0)
        os.close(master)
        if exit_code != 0:
            print(f"[-] Step 9: Expected clean exit code 0, got {exit_code}",
                  flush=True)
            return 1
        print("[+] Step 9: Clean editor exit verified.", flush=True)

        # Step 10: Verify saved EXPORT.TXT on disk and in target SE
        print("[*] Step 10: Verifying saved EXPORT.TXT content on disk...",
              flush=True)
        if not os.path.isfile(saved_txt_path):
            print(f"[-] Step 10: Saved file missing: {saved_txt_path}",
                  flush=True)
            return 1
        with open(saved_txt_path, "rb") as sf:
            saved_bytes = sf.read()

        if b"Sample Project Title" not in saved_bytes:
            print("[-] Step 10: Saved file missing title.", flush=True)
            return 1
        if b"\x1b[1mSE\x1b[0m" not in saved_bytes:
            print("[-] Step 10: Saved file missing ANSI bold.", flush=True)
            return 1
        if b"\x1b[4mdocs/HARDWARE_COMPATIBILITY.md\x1b[0m" not in saved_bytes:
            print("[-] Step 10: Saved file missing ANSI link.", flush=True)
            return 1
        if b"+----------------------------+" not in saved_bytes:
            print("[-] Step 10: Saved file missing table divider.", flush=True)
            return 1
        if b"| --tools-dir <dir>" not in saved_bytes:
            print("[-] Step 10: Saved file missing table cell.", flush=True)
            return 1
        print("[+] Step 10: EXPORT.TXT on disk verified with formatting.",
              flush=True)

        print(f"[*] Step 10: Re-opening EXPORT.TXT in {target_name}...",
              flush=True)
        m2, s2 = pty.openpty()
        tty.setraw(s2)
        set_pty_size(s2, rows=24, cols=80)
        os.set_blocking(m2, False)

        proc2 = subprocess.Popen(
            [se_bin, "EXPORT.TXT"],
            stdin=s2,
            stdout=s2,
            stderr=s2,
            cwd=temp_dir,
            env=proc_env,
            close_fds=True,
        )
        os.close(s2)

        ok, out = read_until(m2, b"^K: Editor keys",
                             timeout=10.0 * timeout_mult)
        if not ok:
            print("[-] Step 10: Failed to open EXPORT.TXT in editor.",
                  flush=True)
            proc2.kill()
            os.close(m2)
            return 1
        if b"Sample Project Title" not in out:
            ok_txt, out_txt = read_until(m2, b"Sample Project Title",
                                         timeout=8.0 * timeout_mult)
            if not ok_txt:
                print("[-] Step 10: EXPORT.TXT content missing in editor.",
                      flush=True)
                proc2.kill()
                os.close(m2)
                return 1
            out = out + out_txt

        # Verify that non-printable escape bytes are not sanitized to dots
        if b".[1m" in out or b".[4m" in out or b".[0m" in out:
            print(f"[-] Step 10: Character sanitization defect: raw escape "
                  f"sequences rendered as literal dots. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            proc2.kill()
            os.close(m2)
            return 1
        if b"\x1b[1mSE\x1b[0m" not in out:
            ok_fmt, out_fmt = read_until(m2, b"\x1b[1mSE\x1b[0m",
                                         timeout=4.0 * timeout_mult)
            if not ok_fmt:
                print(f"[-] Step 10: Formatted text passthrough missing. "
                      f"Buffer: {repr((out + out_fmt)[-300:])}", flush=True)
                proc2.kill()
                os.close(m2)
                return 1
        time.sleep(0.3)
        os.write(m2, b"\x11")           # Ctrl+Q exit
        time.sleep(0.1)
        os.write(m2, b"q")
        ec2 = wait_process_exit(proc2, timeout=4.0)
        os.close(m2)
        if ec2 != 0:
            print(f"[-] Step 10: Exit code {ec2} on closing EXPORT.TXT",
                  flush=True)
            return 1
        print(f"[+] Step 10: Reopening EXPORT.TXT in {target_name} verified.",
              flush=True)

        # Step 11: Verify direct Ctrl+Q exit from within Markdown reader mode
        print("[*] Step 11: Testing direct Ctrl+Q exit from Markdown mode...",
              flush=True)
        m3, s3 = pty.openpty()
        tty.setraw(s3)
        set_pty_size(s3, rows=24, cols=80)
        os.set_blocking(m3, False)

        proc3 = subprocess.Popen(
            [se_bin, "README.MD"],
            stdin=s3,
            stdout=s3,
            stderr=s3,
            cwd=temp_dir,
            env=proc_env,
            close_fds=True,
        )
        os.close(s3)

        ok, _ = read_until(m3, b"^K: Editor keys",
                           timeout=10.0 * timeout_mult)
        if not ok:
            print("[-] Step 11: Failed to open README.MD.", flush=True)
            proc3.kill()
            os.close(m3)
            return 1
        drain_all(m3)
        time.sleep(0.3)
        os.write(m3, b"\x10")           # Ctrl+P
        ok, _ = read_until(m3, b"MARKDOWN", timeout=8.0 * timeout_mult)
        if not ok:
            print("[-] Step 11: Palette missing MARKDOWN.", flush=True)
            proc3.kill()
            os.close(m3)
            return 1
        drain_all(m3)
        time.sleep(0.3)
        os.write(m3, b"3\r")            # Option 3: MARKDOWN
        ok, _ = read_until(m3, b"README.MD#", timeout=10.0 * timeout_mult)
        if not ok:
            print("[-] Step 11: Failed to enter Markdown mode.", flush=True)
            proc3.kill()
            os.close(m3)
            return 1
        drain_all(m3)
        time.sleep(0.3)
        os.write(m3, b"\x11")           # Ctrl+Q directly from Markdown mode
        time.sleep(0.1)
        os.write(m3, b"q")
        ec3 = wait_process_exit(proc3, timeout=4.0)
        os.close(m3)
        if ec3 != 0:
            print(f"[-] Step 11: Expected exit code 0, got {ec3}", flush=True)
            return 1
        print("[+] Step 11: Direct Ctrl+Q exit from Markdown mode verified.",
              flush=True)

        elapsed = time.time() - t_start
        print(f"[+] All {target_name} Markdown Conformance tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def main():
    argv = sys.argv[1:]
    if "--help" in argv or "-h" in argv:
        print_usage()
        return 0

    if "--all" in argv:
        failed = []
        for key, prof in PROFILES.items():
            print(f"\n{'='*72}\n  Running Markdown Conformance for "
                  f"{prof['name']}\n{'='*72}", flush=True)
            rc = run_conformance_suite(key, prof)
            if rc != 0:
                failed.append(prof["name"])
        if failed:
            print(f"\n[-] FAILURES detected in {len(failed)} profiles: "
                  f"{', '.join(failed)}", flush=True)
            return 1
        print("\n[+] All Linux SE profiles passed Markdown Conformance!",
              flush=True)
        return 0

    key, prof = select_profile(argv)
    return run_conformance_suite(key, prof)


if __name__ == "__main__":
    sys.exit(main())
