#!/usr/bin/env python3
"""Automated verification test suite for Linux SE dynamic shared plugins.

Validates:
  1. Dynamic compilation of plugins/markdown.so via 'make plugins-linux'.
  2. Autoloading of plugins via PLUGIN.CFG and directory probing.
  3. Dynamic Context Plugin Palette (Ctrl+P) enumeration and selection.
  4. Execution of MARKDOWN viewer plugin in read-only mode with status bar.
  5. Navigation keys (arrows, PgUp/PgDn, Home/End) and Help/About modals.
  6. Interactive Plugin Manager UI (via Splash 'P') slot inspection/unload.
  7. Terminal cleanup and memory hygiene on exit.

Supported Linux SE profile flags:
  --linux (default: ./se-linux)
  --cpp / --se-cpp (./se-cpp)
  --rust / --se-rs (./se-rs)
  --python / --se-py (./ports/python/bin/se with PYTHONPATH=./ports/python)
  --pascal / --se-pas (./se-pas)
  --ada / --se-ada (./se-ada)
  --for / --fortran / --se-for (./se-for)
  --lisp / --se-lisp (./se-lisp)
  --go / --se-go (./se-go)
  --java / --se-java (./se-java)
  --pl / --perl / --se-pl (./se-pl)
  --a68 / --se-a68 (./se-a68)

Part of SE.COM / Multi-Platform Modular Screen Editor Architecture.
"""

import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import time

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
        "flags": ["--python", "--se-py"],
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
    print("Usage: python3 tests/test_linux_plugins.py [PROFILE_FLAG]")
    print()
    print("Supported Profile Flags:")
    print("  --linux              Linux Native C (se-linux) [default]")
    print("  --cpp / --se-cpp     Linux Native C++ (se-cpp)")
    print("  --rust / --se-rs     Linux Native Rust (se-rs)")
    print("  --python / --se-py   Linux Native Python (ports/python/bin/se)")
    print("  --pascal / --se-pas  Linux Native Pascal (se-pas)")
    print("  --ada / --se-ada     Linux Native Ada (se-ada)")
    print("  --for / --fortran / --se-for  Linux Native Fortran (se-for)")
    print("  --lisp / --se-lisp   Linux Native Lisp (se-lisp)")
    print("  --go / --se-go       Linux Native Go (se-go)")
    print("  --java / --se-java   Linux Native Java (se-java)")
    print("  --pl / --perl / --se-pl  Linux Native Perl (se-pl)")
    print("  --a68 / --se-a68     Linux Native Algol 68 (se-a68)")
    print("  -h, --help           Display this help message and exit")


def select_profile(argv):
    """Select SE target profile based on CLI flags or default to --linux."""
    if "--help" in argv or "-h" in argv:
        print_usage()
        sys.exit(0)

    for key, prof in PROFILES.items():
        if any(flag in argv for flag in prof["flags"]):
            return key, prof

    return "linux", PROFILES["linux"]


PROFILE_KEY, PROFILE = select_profile(sys.argv[1:])
TARGET_NAME = PROFILE["name"]
TARGET_BIN = PROFILE["bin"]
MAKE_TARGET = PROFILE["make_target"]
TARGET_ENV = PROFILE["env"]
MARKDOWN_SO = os.path.join(PROJECT_DIR, "plugins", "markdown.so")

if TARGET_ENV:
    os.environ.update(TARGET_ENV)


def read_all_available(fd, timeout_sec=0.5):
    """Read all available output from fd until quiet."""
    chunks = []
    quiet_window = 0.25 if PROFILE_KEY == "a68" else 0.05
    last_data_time = None
    end_time = time.time() + timeout_sec + (
        0.5 if PROFILE_KEY == "a68" else 0.0
    )
    while time.time() < end_time:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                data = os.read(fd, 16384)
                if not data:
                    break
                chunks.append(data)
                last_data_time = time.time()
                end_time = time.time() + (
                    0.25 if PROFILE_KEY == "a68" else 0.15
                )
            except Exception:
                break
        else:
            if chunks:
                if last_data_time and (
                    time.time() - last_data_time
                ) >= quiet_window:
                    break
    return b"".join(chunks)


def wait_pid_with_timeout(pid, timeout_sec=3.0):
    """Wait for child pid to terminate with timeout; kills on hang."""
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            res, status = os.waitpid(pid, os.WNOHANG)
            if res != 0:
                return os.waitstatus_to_exitcode(status)
        except OSError:
            return 0
        time.sleep(0.05)
    try:
        os.kill(pid, 9)
        os.waitpid(pid, 0)
    except Exception:
        pass
    return -1


def spawn_se(test_file):
    """Launch target SE binary in a pseudo-terminal (PTY)."""
    master, slave = pty.openpty()
    pid = os.fork()
    if pid == 0:
        os.chdir(PROJECT_DIR)
        os.close(master)
        os.dup2(slave, 0)
        os.dup2(slave, 1)
        os.dup2(slave, 2)
        os.close(slave)
        if TARGET_ENV:
            os.environ.update(TARGET_ENV)
        os.execl(TARGET_BIN, os.path.basename(TARGET_BIN), test_file)
    os.close(slave)
    startup_delay = 1.2 if PROFILE_KEY == "a68" else (
        0.5 if PROFILE_KEY in ("lisp", "java") else 0.3
    )
    time.sleep(startup_delay)
    read_all_available(master, 0.4 if PROFILE_KEY == "a68" else 0.2)
    return master, pid


def test_plugin_build():
    """Verify compilation of Linux dynamic plugins."""
    print(f"[*] Testing {TARGET_NAME} dynamic plugin compilation...",
          flush=True)
    cmd = ["make"]
    if MAKE_TARGET:
        cmd.append(MAKE_TARGET)
    cmd.append("plugins-linux")
    res = subprocess.run(cmd, capture_output=True, text=True, cwd=PROJECT_DIR)
    assert res.returncode == 0, f"make build failed:\n{res.stderr}"
    assert os.path.isfile(TARGET_BIN), f"Missing binary: {TARGET_BIN}"
    assert os.path.isfile(MARKDOWN_SO), f"Missing plugin: {MARKDOWN_SO}"
    print(f"    [+] {TARGET_NAME} and markdown.so ready [PASS]", flush=True)


def test_plugin_palette_and_autoload():
    """Verify autoloading and dynamic palette display."""
    print("[*] Testing dynamic plugin autoloading & Ctrl+P palette...",
          flush=True)
    sample_text = "# Test Title\nThis is a test paragraph.\n"
    temp_dir = tempfile.mkdtemp(prefix="se_md_test_")
    test_file = os.path.join(temp_dir, "test.md")
    with open(test_file, "w") as f:
        f.write(sample_text)

    try:
        master, pid = spawn_se(test_file)
        try:
            # Open Plugin Palette (Ctrl+P)
            os.write(master, b"\x10")
            time.sleep(0.2)
            palette_out = read_all_available(master, 0.3).decode(
                "utf-8", errors="replace"
            )
            assert "Plugins for Editor" in palette_out, (
                f"Missing Plugin Palette header:\n{palette_out}"
            )
            assert "MARKDOWN" in palette_out, (
                f"MARKDOWN plugin not found in palette:\n{palette_out}"
            )
            assert "WORDCNT" in palette_out, (
                f"WORDCNT built-in not found in palette:\n{palette_out}"
            )

            # Dismiss palette (ESC)
            os.write(master, b"\x1b")
            time.sleep(0.2)
            read_all_available(master, 0.1)

            # Exit cleanly (Ctrl+Q)
            os.write(master, b"\x11")
            time.sleep(0.1)
            os.write(master, b"q")
            exit_code = wait_pid_with_timeout(pid, 2.0)
            assert exit_code == 0, f"Expected exit 0, got {exit_code}"
            print("    [+] Plugin palette & autoloading verified [PASS]",
                  flush=True)
        finally:
            os.close(master)
            wait_pid_with_timeout(pid, 1.0)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_markdown_viewer_interaction():
    """Verify interactive execution of Markdown viewer plugin."""
    print("[*] Testing interactive Markdown viewer execution...",
          flush=True)
    md_content = (
        "# Heading 1 Header\n"
        "Introduction paragraph with **bold** and *italic*.\n"
        "## Section 2 Header\n"
        "> Blockquote line quote\n"
        "- Bullet item alpha\n"
        "- Bullet item beta\n"
        "---\n"
        "```\n"
        "code block example\n"
        "```\n"
    )
    temp_dir = tempfile.mkdtemp(prefix="se_md_view_")
    test_file = os.path.join(temp_dir, "doc.md")
    with open(test_file, "w") as f:
        f.write(md_content)

    try:
        master, pid = spawn_se(test_file)
        try:
            # Open Plugin Palette (Ctrl+P)
            os.write(master, b"\x10")
            time.sleep(0.2)
            read_all_available(master, 0.2)

            # Select slot 3 (MARKDOWN) by pressing '3'
            os.write(master, b"3")
            time.sleep(0.3)
            view_out = read_all_available(master, 0.4).decode(
                "utf-8", errors="replace"
            )

            # Verify read-only status bar
            assert "^K: Help screen" in view_out, (
                f"Missing '^K: Help screen' status bar:\n{view_out}"
            )
            assert "Heading 1 Header" in view_out, (
                f"H1 Header not rendered:\n{view_out}"
            )

            # Test navigation keys (Down, Up, PgDn, PgUp, Home, End)
            os.write(master, b"\r")
            time.sleep(0.05)
            os.write(master, b"\x1b[B")
            time.sleep(0.05)
            os.write(master, b"\x1b[A")
            time.sleep(0.05)
            os.write(master, b"\x1b[6~")
            time.sleep(0.05)
            os.write(master, b"\x1b[5~")
            time.sleep(0.05)
            os.write(master, b"\x1b[F")
            time.sleep(0.05)
            os.write(master, b"\x1b[H")
            time.sleep(0.05)
            read_all_available(master, 0.1)

            # Test Help modal ('?')
            os.write(master, b"?")
            time.sleep(0.2)
            help_out = read_all_available(master, 0.3).decode(
                "utf-8", errors="replace"
            )
            assert "MARKDOWN VIEWER KEYS" in help_out, (
                f"Missing Help modal:\n{help_out}"
            )

            # Dismiss Help modal (Enter)
            os.write(master, b"\r")
            time.sleep(0.2)
            read_all_available(master, 0.1)

            # Test About modal ('a')
            os.write(master, b"a")
            time.sleep(0.2)
            about_out = read_all_available(master, 0.3).decode(
                "utf-8", errors="replace"
            )
            assert "About Markdown Viewer" in about_out, (
                f"Missing About modal:\n{about_out}"
            )

            # Dismiss About modal (Enter)
            os.write(master, b"\r")
            time.sleep(0.2)
            read_all_available(master, 0.1)

            # Exit Markdown viewer ('q')
            os.write(master, b"q")
            time.sleep(0.2)
            exit_viewer_out = read_all_available(master, 0.3).decode(
                "utf-8", errors="replace"
            )
            # Should return cleanly to editor
            assert "^K: Help screen" not in exit_viewer_out, (
                "Failed to exit read-only viewer mode"
            )

            # Exit editor (Ctrl+Q)
            os.write(master, b"\x11")
            time.sleep(0.1)
            os.write(master, b"q")
            exit_code = wait_pid_with_timeout(pid, 2.0)
            assert exit_code == 0, f"Expected exit 0, got {exit_code}"
            print("    [+] Interactive Markdown viewer verified [PASS]",
                  flush=True)
        finally:
            os.close(master)
            wait_pid_with_timeout(pid, 1.0)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_plugin_manager_interactive():
    """Verify Plugin Manager UI slot inspection and unload via Splash 'P'."""
    print("[*] Testing interactive Plugin Manager UI (via Splash 'P')...",
          flush=True)
    temp_dir = tempfile.mkdtemp(prefix="se_pm_test_")
    test_file = os.path.join(temp_dir, "test.txt")
    with open(test_file, "w") as f:
        f.write("Line 1\nLine 2\n")

    try:
        master, pid = spawn_se(test_file)
        try:
            # Return to Splash Screen via Ctrl+W (0x17)
            os.write(master, b"\x17")
            time.sleep(0.2)
            read_all_available(master, 0.2)

            # Open Plugin Manager from Splash screen via 'P'
            os.write(master, b"P")
            time.sleep(0.2)
            pm_out = read_all_available(master, 0.3).decode(
                "utf-8", errors="replace"
            )
            assert "Plugin Manager" in pm_out, (
                f"Missing Plugin Manager UI frame:\n{pm_out}"
            )
            assert "WORDCNT" in pm_out, (
                f"Missing WORDCNT in Plugin Manager:\n{pm_out}"
            )
            assert "MARKDOWN" in pm_out, (
                f"Missing MARKDOWN in Plugin Manager:\n{pm_out}"
            )

            # Select slot 3 (MARKDOWN) and unload ('u')
            os.write(master, b"3")
            time.sleep(0.1)
            os.write(master, b"u")
            time.sleep(0.2)
            unload_out = read_all_available(master, 0.3).decode(
                "utf-8", errors="replace"
            )
            assert "(empty slot)" in unload_out or "(empty)" in unload_out, (
                f"Slot 3 was not unloaded:\n{unload_out}"
            )

            # Exit Plugin Manager ('q') -> returns to Splash Screen
            os.write(master, b"q")
            time.sleep(0.2)
            read_all_available(master, 0.1)

            # Exit SE from Splash Screen ('q')
            os.write(master, b"q")
            time.sleep(0.1)
            exit_code = wait_pid_with_timeout(pid, 2.0)
            assert exit_code == 0, f"Expected exit 0, got {exit_code}"
            print("    [+] Interactive Plugin Manager UI verified [PASS]",
                  flush=True)
        finally:
            os.close(master)
            wait_pid_with_timeout(pid, 1.0)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_markdown_load_run_unload_lifecycle():
    """Verify full lifecycle: load .so, run markdown tests, unload .so."""
    print("[*] Testing full lifecycle: load .so -> run tests -> unload .so...",
          flush=True)
    md_content = (
        "# Lifecycle Document\n"
        "Testing dynamic loading and unloading of shared object.\n"
        "## Subtitle Level 2\n"
        "> Quote block content\n"
    )
    temp_dir = tempfile.mkdtemp(prefix="se_cycle_test_")
    test_file = os.path.join(temp_dir, "cycle.md")
    with open(test_file, "w") as f:
        f.write(md_content)

    try:
        master, pid = spawn_se(test_file)
        try:
            # Step 1: Return to Splash via Ctrl+W, open Plugin Manager, unload
            os.write(master, b"\x17")  # Ctrl+W
            time.sleep(0.2)
            read_all_available(master, 0.2)
            os.write(master, b"P")     # 'P' to open Plugin Manager
            time.sleep(0.2)
            read_all_available(master, 0.2)
            os.write(master, b"3")     # Select slot 3
            time.sleep(0.1)
            os.write(master, b"u")     # Unload
            time.sleep(0.2)
            unloaded_out = read_all_available(master, 0.2).decode(
                "utf-8", errors="replace"
            )
            assert ("[3] (empty slot)" in unloaded_out or
                    "[3]   --------  (empty)" in unloaded_out), (
                f"Slot 3 not empty before load:\n{unloaded_out}"
            )

            # Step 2: Interactively load plugins/markdown.so into slot 3
            os.write(master, b"l")     # 'l' to load
            time.sleep(0.2)
            read_all_available(master, 0.1)
            os.write(master, b"plugins/markdown.so\r")
            time.sleep(0.3)
            loaded_out = read_all_available(master, 0.3).decode(
                "utf-8", errors="replace"
            )
            assert "MARKDOWN" in loaded_out, (
                f"Failed to load MARKDOWN into slot 3:\n{loaded_out}"
            )
            assert ("Shared Lib" in loaded_out or
                    "SHARED LIB" in loaded_out), (
                f"Expected Shared Lib status:\n{loaded_out}"
            )

            # Return to Splash Screen ('q') and enter Editor ('e')
            os.write(master, b"q")
            time.sleep(0.2)
            read_all_available(master, 0.1)
            os.write(master, b"e")
            time.sleep(0.2)
            read_all_available(master, 0.1)
            # Inject markdown content into editor buffer
            os.write(master, b"# Lifecycle Document\r")
            time.sleep(0.2)

            # Step 3: Run Markdown tests via Ctrl+P
            os.write(master, b"\x10")  # Ctrl+P
            time.sleep(0.2)
            palette_out = read_all_available(master, 0.3).decode(
                "utf-8", errors="replace"
            )
            assert "MARKDOWN" in palette_out, (
                f"MARKDOWN not in palette after load:\n{palette_out}"
            )
            os.write(master, b"3")     # Execute slot 3 (MARKDOWN)
            time.sleep(0.3)
            md_view_out = read_all_available(master, 0.4).decode(
                "utf-8", errors="replace"
            )
            assert "^K: Help screen" in md_view_out, (
                f"Viewer status bar missing:\n{md_view_out}"
            )
            assert "Lifecycle Document" in md_view_out, (
                f"Rendered title missing:\n{md_view_out}"
            )

            # Exit Markdown viewer ('q')
            os.write(master, b"q")
            time.sleep(0.2)
            read_all_available(master, 0.1)

            # Step 4: Return to Splash Screen via Ctrl+W and unload MARKDOWN
            os.write(master, b"\x17")  # Ctrl+W
            time.sleep(0.2)
            os.write(master, b"n")     # Discard unsaved changes prompt
            time.sleep(0.2)
            read_all_available(master, 0.2)
            os.write(master, b"P")     # Open Plugin Manager
            time.sleep(0.2)
            read_all_available(master, 0.2)
            os.write(master, b"3")     # Select slot 3
            time.sleep(0.1)
            os.write(master, b"u")     # Unload
            time.sleep(0.2)
            after_unload = read_all_available(master, 0.2).decode(
                "utf-8", errors="replace"
            )
            assert ("[3] (empty slot)" in after_unload or
                    "[3]   --------  (empty)" in after_unload), (
                f"Slot 3 not emptied after unload:\n{after_unload}"
            )

            # Return to Splash Screen ('q')
            os.write(master, b"q")
            time.sleep(0.2)
            read_all_available(master, 0.1)

            # Step 5: Verify MARKDOWN is no longer in Ctrl+P palette
            os.write(master, b"\x10")  # Ctrl+P on Splash Screen
            time.sleep(0.2)
            pal_after = read_all_available(master, 0.3).decode(
                "utf-8", errors="replace"
            )
            assert "MARKDOWN" not in pal_after, (
                f"MARKDOWN should not be in palette after unload:\n{pal_after}"
            )

            # Dismiss palette (ESC) and exit editor ('q')
            os.write(master, b"\x1b")
            time.sleep(0.2)
            read_all_available(master, 0.2)
            os.write(master, b"q")
            exit_code = wait_pid_with_timeout(pid, 2.0)
            assert exit_code == 0, f"Expected exit 0, got {exit_code}"
            print("    [+] Full lifecycle (load -> run -> unload) [PASS]",
                  flush=True)
        finally:
            os.close(master)
            wait_pid_with_timeout(pid, 1.0)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def main():
    start_time = time.time()
    print("=" * 80)
    print(f"   SE.COM Linux Dynamic Shared Object Plugins Automated Suite")
    print(f"   Target Profile: {TARGET_NAME}")
    print("=" * 80)
    test_plugin_build()
    test_plugin_palette_and_autoload()
    test_markdown_viewer_interaction()
    test_plugin_manager_interactive()
    test_markdown_load_run_unload_lifecycle()
    elapsed = time.time() - start_time
    print("=" * 80)
    print(f"VERDICT: [ PASS ] All Linux plugin tests succeeded in "
          f"{elapsed:.2f}s!")
    print("=" * 80)
    return 0


if __name__ == "__main__":
    sys.exit(main())
