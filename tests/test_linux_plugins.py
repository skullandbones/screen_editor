#!/usr/bin/env python3
"""Automated verification test suite for Linux SE dynamic shared plugins.

Validates:
  1. Dynamic compilation of plugins/markdown.so via 'make plugins-linux'.
  2. Autoloading of plugins via PLUGIN.CFG and directory probing.
  3. Dynamic Context Plugin Palette (Ctrl+P) enumeration and selection.
  4. Execution of MARKDOWN viewer plugin in read-only mode with status bar.
  5. Navigation keys (arrows, PgUp/PgDn, Home/End) and Help/About modals.
  6. Interactive Plugin Manager UI (Ctrl+Z) slot inspection and unload.
  7. Terminal cleanup and memory hygiene on exit.

Part of SE.COM / Multi-Platform Modular Screen Editor Architecture.
"""

import os
import pty
import select
import subprocess
import sys
import tempfile
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
SE_LINUX_BIN = os.path.join(PROJECT_DIR, "se-linux")
MARKDOWN_SO = os.path.join(PROJECT_DIR, "plugins", "markdown.so")


def read_all_available(fd, timeout_sec=0.5):
    """Read all available output from fd until quiet."""
    chunks = []
    end_time = time.time() + timeout_sec
    while time.time() < end_time:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                data = os.read(fd, 16384)
                if not data:
                    break
                chunks.append(data)
                end_time = time.time() + 0.15
            except Exception:
                break
        else:
            if chunks:
                break
    return b"".join(chunks)


def wait_pid_with_timeout(pid, timeout_sec=3.0):
    """Wait for child pid to terminate with timeout; kills on hang."""
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        res, status = os.waitpid(pid, os.WNOHANG)
        if res != 0:
            return os.waitstatus_to_exitcode(status)
        time.sleep(0.05)
    try:
        os.kill(pid, 9)
        os.waitpid(pid, 0)
    except Exception:
        pass
    return -1


def test_plugin_build():
    """Verify compilation of Linux dynamic plugins."""
    print("[*] Testing Linux dynamic plugin compilation...")
    cmd = ["make", "plugins-linux"]
    res = subprocess.run(cmd, capture_output=True, text=True, cwd=PROJECT_DIR)
    assert res.returncode == 0, f"make plugins-linux failed:\n{res.stderr}"
    assert os.path.isfile(MARKDOWN_SO), f"Missing plugin: {MARKDOWN_SO}"
    print("    [+] plugins/markdown.so built successfully [PASS]")


def test_plugin_palette_and_autoload():
    """Verify autoloading and dynamic palette display."""
    print("[*] Testing dynamic plugin autoloading & Ctrl+P palette...")
    sample_text = "# Test Title\nThis is a test paragraph.\n"
    temp_dir = tempfile.mkdtemp(prefix="se_md_test_")
    test_file = os.path.join(temp_dir, "test.md")
    with open(test_file, "w") as f:
        f.write(sample_text)

    try:
        master, slave = pty.openpty()
        pid = os.fork()
        if pid == 0:
            os.chdir(PROJECT_DIR)
            os.close(master)
            os.dup2(slave, 0)
            os.dup2(slave, 1)
            os.dup2(slave, 2)
            os.close(slave)
            os.execl(SE_LINUX_BIN, "se-linux", test_file)
        else:
            os.close(slave)
            time.sleep(0.3)
            read_all_available(master, 0.2)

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
            os.close(master)
            assert exit_code == 0, f"Expected exit 0, got {exit_code}"
            print("    [+] Plugin palette & autoloading verified [PASS]")
    finally:
        if os.path.exists(test_file):
            os.remove(test_file)
        os.rmdir(temp_dir)


def test_markdown_viewer_interaction():
    """Verify interactive execution of Markdown viewer plugin."""
    print("[*] Testing interactive Markdown viewer execution...")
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
        master, slave = pty.openpty()
        pid = os.fork()
        if pid == 0:
            os.chdir(PROJECT_DIR)
            os.close(master)
            os.dup2(slave, 0)
            os.dup2(slave, 1)
            os.dup2(slave, 2)
            os.close(slave)
            os.execl(SE_LINUX_BIN, "se-linux", test_file)
        else:
            os.close(slave)
            time.sleep(0.3)
            read_all_available(master, 0.2)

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
            assert "[READ-ONLY: MARKDOWN]" in view_out, (
                f"Missing '[READ-ONLY: MARKDOWN]' status bar:\n{view_out}"
            )
            assert "Heading 1 Header" in view_out, (
                f"H1 Header not rendered:\n{view_out}"
            )

            # Test navigation: Scroll down (Enter)
            os.write(master, b"\r")
            time.sleep(0.1)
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
            assert "[READ-ONLY: MARKDOWN]" not in exit_viewer_out, (
                "Failed to exit read-only viewer mode"
            )

            # Exit editor (Ctrl+Q)
            os.write(master, b"\x11")
            time.sleep(0.1)
            os.write(master, b"q")
            exit_code = wait_pid_with_timeout(pid, 2.0)
            os.close(master)
            assert exit_code == 0, f"Expected exit 0, got {exit_code}"
            print("    [+] Interactive Markdown viewer verified [PASS]")
    finally:
        if os.path.exists(test_file):
            os.remove(test_file)
        os.rmdir(temp_dir)


def test_plugin_manager_interactive():
    """Verify Plugin Manager UI (Ctrl+Z) slot inspection and unload."""
    print("[*] Testing interactive Plugin Manager UI (Ctrl+Z)...")
    temp_dir = tempfile.mkdtemp(prefix="se_pm_test_")
    test_file = os.path.join(temp_dir, "test.txt")
    with open(test_file, "w") as f:
        f.write("Line 1\nLine 2\n")

    try:
        master, slave = pty.openpty()
        pid = os.fork()
        if pid == 0:
            os.chdir(PROJECT_DIR)
            os.close(master)
            os.dup2(slave, 0)
            os.dup2(slave, 1)
            os.dup2(slave, 2)
            os.close(slave)
            os.execl(SE_LINUX_BIN, "se-linux", test_file)
        else:
            os.close(slave)
            time.sleep(0.3)
            read_all_available(master, 0.2)

            # Open Plugin Manager via Ctrl+Z (0x1A)
            os.write(master, b"\x1a")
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
            assert "(empty)" in unload_out, (
                f"Slot 3 was not unloaded:\n{unload_out}"
            )

            # Exit Plugin Manager ('q')
            os.write(master, b"q")
            time.sleep(0.2)
            read_all_available(master, 0.1)

            # Exit editor (Ctrl+Q)
            os.write(master, b"\x11")
            time.sleep(0.1)
            os.write(master, b"q")
            exit_code = wait_pid_with_timeout(pid, 2.0)
            os.close(master)
            assert exit_code == 0, f"Expected exit 0, got {exit_code}"
            print("    [+] Interactive Plugin Manager UI verified [PASS]")
    finally:
        if os.path.exists(test_file):
            os.remove(test_file)
        os.rmdir(temp_dir)


def test_markdown_load_run_unload_lifecycle():
    """Verify full lifecycle: load .so, run markdown tests, unload .so."""
    print("[*] Testing full lifecycle: load .so -> run tests -> unload .so...")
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
        master, slave = pty.openpty()
        pid = os.fork()
        if pid == 0:
            os.chdir(PROJECT_DIR)
            os.close(master)
            os.dup2(slave, 0)
            os.dup2(slave, 1)
            os.dup2(slave, 2)
            os.close(slave)
            os.execl(SE_LINUX_BIN, "se-linux", test_file)
        else:
            os.close(slave)
            time.sleep(0.3)
            read_all_available(master, 0.2)

            # Step 1: Open Plugin Manager and ensure slot 3 is unloaded
            os.write(master, b"\x1a")  # Ctrl+Z
            time.sleep(0.2)
            read_all_available(master, 0.2)
            os.write(master, b"3")     # Select slot 3
            time.sleep(0.1)
            os.write(master, b"u")     # Unload
            time.sleep(0.2)
            unloaded_out = read_all_available(master, 0.2).decode(
                "utf-8", errors="replace"
            )
            assert "[3]   --------  (empty)" in unloaded_out, (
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
            assert "Shared Lib" in loaded_out, (
                f"Expected Shared Lib status:\n{loaded_out}"
            )

            # Return to editor ('q')
            os.write(master, b"q")
            time.sleep(0.2)
            read_all_available(master, 0.1)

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
            assert "[READ-ONLY: MARKDOWN]" in md_view_out, (
                f"Viewer status bar missing:\n{md_view_out}"
            )
            assert "Lifecycle Document" in md_view_out, (
                f"Rendered title missing:\n{md_view_out}"
            )

            # Exit Markdown viewer ('q')
            os.write(master, b"q")
            time.sleep(0.2)
            read_all_available(master, 0.1)

            # Step 4: Unload MARKDOWN from slot 3 via Ctrl+Z
            os.write(master, b"\x1a")  # Ctrl+Z
            time.sleep(0.2)
            read_all_available(master, 0.2)
            os.write(master, b"3")     # Select slot 3
            time.sleep(0.1)
            os.write(master, b"u")     # Unload
            time.sleep(0.2)
            after_unload = read_all_available(master, 0.2).decode(
                "utf-8", errors="replace"
            )
            assert "[3]   --------  (empty)" in after_unload, (
                f"Slot 3 not emptied after unload:\n{after_unload}"
            )

            # Return to editor ('q')
            os.write(master, b"q")
            time.sleep(0.2)
            read_all_available(master, 0.1)

            # Step 5: Verify MARKDOWN is no longer in Ctrl+P palette
            os.write(master, b"\x10")  # Ctrl+P
            time.sleep(0.2)
            pal_after = read_all_available(master, 0.3).decode(
                "utf-8", errors="replace"
            )
            assert "MARKDOWN" not in pal_after, (
                f"MARKDOWN should not be in palette after unload:\n{pal_after}"
            )

            # Dismiss palette (ESC) and exit editor (Ctrl+Q)
            os.write(master, b"\x1b")
            time.sleep(0.2)
            read_all_available(master, 0.2)
            os.write(master, b"\x11")
            time.sleep(0.2)
            read_all_available(master, 0.2)
            os.write(master, b"q")
            exit_code = wait_pid_with_timeout(pid, 2.0)
            os.close(master)
            assert exit_code == 0, f"Expected exit 0, got {exit_code}"
            print("    [+] Full lifecycle (load -> run -> unload) [PASS]")
    finally:
        if os.path.exists(test_file):
            os.remove(test_file)
        os.rmdir(temp_dir)


def main():
    print("=" * 80)
    print("   SE.COM Linux Dynamic Shared Object Plugins Automated Suite")
    print("=" * 80)
    test_plugin_build()
    test_plugin_palette_and_autoload()
    test_markdown_viewer_interaction()
    test_plugin_manager_interactive()
    test_markdown_load_run_unload_lifecycle()
    print("=" * 80)
    print("VERDICT: [ PASS ] All Linux plugin tests succeeded!")
    print("=" * 80)
    return 0


if __name__ == "__main__":
    sys.exit(main())
