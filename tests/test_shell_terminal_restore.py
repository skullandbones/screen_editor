#!/usr/bin/env python3
"""Automated regression test: verify shell terminal restoration after SE exit.

Validates that launching SE from an interactive shell, exiting via 'q',
restores canonical terminal echo and mode so subsequent shell commands are
visible and executable, and running SE again cleanly shows the splash screen.
Complies with AGENTS.md Section 2 Rule 9.
"""

import os
import pty
import select
import sys
import time

TARGET_BIN = "./se-a68"
SUITE_NAME = "Shell Terminal Restore"


def read_until(fd, expected_bytes, timeout=3.0):
    """Read from file descriptor until expected_bytes is found or timeout."""
    buf = b""
    end_time = time.time() + timeout
    while time.time() < end_time:
        r, _, _ = select.select([fd], [], [], 0.05)
        if fd in r:
            try:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                buf += chunk
                if expected_bytes in buf:
                    return buf
            except OSError:
                break
    return buf


def read_available(fd, timeout=1.0):
    """Read all available data from file descriptor within timeout."""
    data = b""
    end_time = time.time() + timeout
    while time.time() < end_time:
        r, _, _ = select.select([fd], [], [], 0.05)
        if fd in r:
            try:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                data += chunk
            except OSError:
                break
        elif data and (time.time() - (end_time - timeout)) > 0.3:
            break
    return data


def run_test():
    start_time = time.time()
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bin_path = os.path.join(repo_root, TARGET_BIN)
    if not os.path.exists(bin_path):
        print(f"[-] Error: Target binary not found: {bin_path}", flush=True)
        return False

    master, slave = pty.openpty()
    pid = os.fork()

    if pid == 0:
        os.close(master)
        os.dup2(slave, 0)
        os.dup2(slave, 1)
        os.dup2(slave, 2)
        os.close(slave)
        os.chdir(repo_root)
        os.environ["TERM"] = "xterm-256color"
        os.execl("/bin/bash", "bash", "--norc", "--noprofile", "-i")

    os.close(slave)

    try:
        # [*] Step 1: Initialize interactive shell session
        print("[*] Step 1: Initializing interactive shell session...",
              flush=True)
        init_out = read_available(master, 1.5).decode("utf-8",
                                                     errors="replace")
        if "$" not in init_out and "#" not in init_out:
            print(f"[-] Step 1: Shell prompt not detected. "
                  f"Buffer: {repr(init_out[-300:])}", flush=True)
            return False
        print("[+] Step 1: Shell prompt initialized successfully.",
              flush=True)

        # [*] Step 2: Launch SE from interactive shell
        print("[*] Step 2: Launching SE from shell prompt...", flush=True)
        os.write(master, f"{TARGET_BIN}\n".encode("utf-8"))
        splash_out = read_until(master, b"SE - Screen Editor",
                                4.0).decode("utf-8", errors="replace")
        if "SE - Screen Editor" not in splash_out:
            print(f"[-] Step 2: Splash screen failed to display. "
                  f"Buffer: {repr(splash_out[-300:])}", flush=True)
            return False
        # Drain remaining splash screen display output before interacting
        read_available(master, 0.4)
        print("[+] Step 2: SE splash screen displayed successfully.",
              flush=True)

        # [*] Step 3: Exit SE via 'q' back to shell prompt
        print("[*] Step 3: Exiting SE via 'q' back to shell prompt...",
              flush=True)
        os.write(master, b"q")
        exit_out = read_until(master, b"Exiting SE. Returned to OS prompt.",
                              4.0).decode("utf-8", errors="replace")
        if "Exiting SE. Returned to OS prompt." not in exit_out:
            print(f"[-] Step 3: Clean exit banner missing. "
                  f"Buffer: {repr(exit_out[-300:])}", flush=True)
            return False
        # Check that screen is cleared upon exit via ANSI ED sequence (ESC[2J)
        if "\x1b[2J" not in exit_out and "\033[2J" not in exit_out:
            print(f"[-] Step 3: Screen clear sequence ESC[2J missing on exit. "
                  f"Buffer: {repr(exit_out[-300:])}", flush=True)
            return False
        # Allow shell prompt to re-appear
        prompt_out = read_available(master, 1.0).decode("utf-8",
                                                        errors="replace")
        print("[+] Step 3: SE cleared screen and exited cleanly to shell "
              "prompt.", flush=True)

        # [*] Step 4: Verify shell typing is visible (terminal echo restored)
        token = "SHELL_ECHO_RESTORED_OK"
        print("[*] Step 4: Verifying shell typing visibility "
              "(echo restored)...", flush=True)
        os.write(master, f"echo {token}\n".encode("utf-8"))
        cmd_out = read_available(master, 1.5).decode("utf-8", errors="replace")

        # Echo check: typed command string MUST appear in the terminal output
        if f"echo {token}" not in cmd_out:
            print(f"[-] Step 4: Shell echo is disabled (typing invisible). "
                  f"Buffer: {repr(cmd_out[-300:])}", flush=True)
            return False
        if token not in cmd_out:
            print(f"[-] Step 4: Shell command failed to execute. "
                  f"Buffer: {repr(cmd_out[-300:])}", flush=True)
            return False
        print("[+] Step 4: Shell echo verified active and typing is visible.",
              flush=True)

        # [*] Step 5: Verify terminal cooked mode via stty audit
        print("[*] Step 5: Auditing terminal attributes via stty...",
              flush=True)
        os.write(master, b"stty -a\n")
        stty_out = read_available(master, 1.5).decode("utf-8", errors="replace")
        import re
        if re.search(r"\b-echo\b", stty_out):
            print(f"[-] Step 5: Terminal left in -echo state. "
                  f"Buffer: {repr(stty_out[-300:])}", flush=True)
            return False
        if "min = 0; time = 1" in stty_out:
            print(f"[-] Step 5: Terminal left in non-blocking raw read state. "
                  f"Buffer: {repr(stty_out[-300:])}", flush=True)
            return False
        print("[+] Step 5: Terminal attributes verified canonical and cooked.",
              flush=True)

        # [*] Step 6: Launch SE second time and verify splash screen
        print("[*] Step 6: Launching SE second time from restored shell...",
              flush=True)
        os.write(master, f"{TARGET_BIN}\n".encode("utf-8"))
        second_out = read_until(master, b"SE - Screen Editor",
                                4.0).decode("utf-8", errors="replace")
        if "DIRECTORY" in second_out:
            print(f"[-] Step 6: Unexpected directory browser workspace shown. "
                  f"Buffer: {repr(second_out[-300:])}", flush=True)
            return False
        if "SE - Screen Editor" not in second_out:
            print(f"[-] Step 6: Splash screen not displayed on second run. "
                  f"Buffer: {repr(second_out[-300:])}", flush=True)
            return False
        # Drain remaining splash screen display output before interacting
        read_available(master, 0.4)
        print("[+] Step 6: Second launch displayed splash screen cleanly.",
              flush=True)

        # [*] Step 7: Clean termination of second run and shell
        print("[*] Step 7: Terminating second session...", flush=True)
        os.write(master, b"q")
        second_exit = read_until(master, b"Exiting SE. Returned to OS prompt.",
                                 4.0).decode("utf-8", errors="replace")
        if "Exiting SE. Returned to OS prompt." not in second_exit:
            print(f"[-] Step 7: Clean exit banner missing on second exit. "
                  f"Buffer: {repr(second_exit[-300:])}", flush=True)
            return False
        if "\x1b[2J" not in second_exit and "\033[2J" not in second_exit:
            print(f"[-] Step 7: Screen clear sequence ESC[2J missing on exit. "
                  f"Buffer: {repr(second_exit[-300:])}", flush=True)
            return False
        read_available(master, 0.5)
        os.write(master, b"exit\n")
        time.sleep(0.3)
        print("[+] Step 7: Shell session concluded.", flush=True)

    finally:
        os.close(master)
        try:
            os.kill(pid, 9)
            os.waitpid(pid, 0)
        except OSError:
            pass

    elapsed = time.time() - start_time
    print(f"[+] All {SUITE_NAME} tests PASSED in {elapsed:.2f}s!", flush=True)
    return True


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1].startswith("--"):
        arg = sys.argv[1]
        if arg == "--a68":
            TARGET_BIN = "./se-a68"
        elif arg == "--linux":
            TARGET_BIN = "./se-linux"
        elif arg == "--ada":
            TARGET_BIN = "./se-ada"
        elif arg == "--pascal":
            TARGET_BIN = "./se-pas"
        elif arg == "--rust":
            TARGET_BIN = "./se-rs"
        elif arg == "--go":
            TARGET_BIN = "./se-go"
        elif arg in ("--lisp", "--se-lisp"):
            TARGET_BIN = "./se-lisp"
        elif arg in ("--pl", "--se-pl", "--perl"):
            TARGET_BIN = "./se-pl"
        elif arg in ("--for", "--se-for", "--fortran"):
            TARGET_BIN = "./se-for"
        elif arg in ("--cpp", "--se-cpp"):
            TARGET_BIN = "./se-cpp"
        elif arg in ("--java", "--se-java"):
            TARGET_BIN = "./se-java"
        elif arg == "--python":
            TARGET_BIN = "./ports/python/bin/se"

    success = run_test()
    sys.exit(0 if success else 1)
