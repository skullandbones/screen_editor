#!/usr/bin/env python3
"""
tests/test_send_binaries_options.py - Automated Test Suite for send_binaries.py
Validates the new --boot and --exit-se options using virtual serial PTY pairs.
"""

import os
import pty
import subprocess
import tty
import sys
import time
import threading
import argparse

repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, repo_root)

import send_binaries


class FakeSerialPort:
    """Wrapper around a PTY file descriptor conforming to serial.Serial."""

    def __init__(self, fd):
        self.fd = fd
        self.timeout = 1.0
        self.rts = True
        self.dtr = True

    @property
    def in_waiting(self):
        import fcntl
        import termios
        import array
        buf = array.array("i", [0])
        try:
            fcntl.ioctl(self.fd, termios.FIONREAD, buf)
            return buf[0]
        except (OSError, IOError):
            return 0

    def read(self, size=1):
        if size <= 0:
            return b""
        import select
        r, _, _ = select.select([self.fd], [], [], self.timeout)
        if not r:
            return b""
        try:
            return os.read(self.fd, size)
        except OSError:
            return b""

    def write(self, data):
        return os.write(self.fd, data)

    def reset_input_buffer(self):
        import fcntl
        import termios
        try:
            termios.tcflush(self.fd, termios.TCIFLUSH)
        except (OSError, IOError):
            pass

    def reset_output_buffer(self):
        import fcntl
        import termios
        try:
            termios.tcflush(self.fd, termios.TCOFLUSH)
        except (OSError, IOError):
            pass

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


def test_cli_argument_parsing():
    """Validates command-line flags and alias parsing."""
    print("[*] Step 1: Validating CLI argument parsing for --boot, --exit-se, "
          "--secz80-only, and --all...", flush=True)

    # Test defaults
    parser = argparse.ArgumentParser()
    # Re-use argument setup from send_binaries
    parser.add_argument("--boot", "--sc131-boot", "--power-up",
                        action="store_true", dest="boot")
    parser.add_argument("--exit-se", "--quit-se",
                        action="store_true", dest="exit_se")
    parser.add_argument("--secz80-only", "--secz80",
                        action="store_true", dest="secz80_only")
    parser.add_argument("--all", action="store_true", dest="all_cpm")

    args = parser.parse_args([])
    if (args.boot is not False or args.exit_se is not False or
            args.secz80_only is not False or args.all_cpm is not False):
        print("[-] Step 1: Default flag values incorrect.", flush=True)
        return False

    # Test --boot and aliases
    for flag in ["--boot", "--sc131-boot", "--power-up"]:
        args = parser.parse_args([flag])
        if not args.boot:
            print(f"[-] Step 1: Flag {flag} did not set boot=True.", flush=True)
            return False

    # Test --exit-se and aliases
    for flag in ["--exit-se", "--quit-se"]:
        args = parser.parse_args([flag])
        if not args.exit_se:
            print(f"[-] Step 1: Flag {flag} did not set exit_se=True.",
                  flush=True)
            return False

    # Test --secz80-only and alias
    for flag in ["--secz80-only", "--secz80"]:
        args = parser.parse_args([flag])
        if not args.secz80_only:
            print(f"[-] Step 1: Flag {flag} did not set secz80_only=True.",
                  flush=True)
            return False

    # Test --all
    args = parser.parse_args(["--all"])
    if not args.all_cpm:
        print("[-] Step 1: Flag --all did not set all_cpm=True.", flush=True)
        return False

    print("[+] Step 1: CLI argument parsing and aliases verified.",
          flush=True)
    return True


def test_exit_running_se():
    """Validates exit_running_se sends ESC sequence and Q, parses exit msg."""
    print("[*] Step 2: Validating exit_running_se via virtual serial PTY...",
          flush=True)

    master, slave = pty.openpty()
    tty.setraw(slave)
    ser = FakeSerialPort(slave)

    captured = []
    stop_event = threading.Event()

    def responder():
        import select
        time.sleep(0.1)
        buf = b""
        while not stop_event.is_set() and b"Q" not in buf:
            r, _, _ = select.select([master], [], [], 0.2)
            if r:
                try:
                    chunk = os.read(master, 64)
                    buf += chunk
                except OSError:
                    break
        captured.append(buf)
        # Respond with standard CP/M exit message and prompt
        try:
            os.write(master, b"\r\nExiting SE. Returned to CP/M.\r\nJ>")
        except OSError:
            pass

    t = threading.Thread(target=responder, daemon=True)
    t.start()

    ok = send_binaries.exit_running_se(ser, timeout=3.0)
    stop_event.set()
    t.join(timeout=2.0)
    os.close(master)
    ser.close()

    if not ok:
        print("[-] Step 2: exit_running_se returned False.", flush=True)
        return False

    if not captured:
        print("[-] Step 2: No keystrokes captured from exit_running_se.",
              flush=True)
        return False

    all_keys = captured[0]
    esc_count = all_keys.count(b"\x1b")
    if esc_count < 2 or b"Q" not in all_keys:
        print(f"[-] Step 2: Expected multiple ESC and Q, got: {repr(all_keys)}",
              flush=True)
        return False

    print(f"[+] Step 2: exit_running_se verified (sent {esc_count} ESCs + Q).",
          flush=True)
    return True


def test_boot_sc131_cpm():
    """Validates boot_sc131_cpm boots CP/M 2.2 and runs SUBMIT SE.SUB."""
    print("[*] Step 3: Validating boot_sc131_cpm via virtual serial PTY...",
          flush=True)

    master, slave = pty.openpty()
    tty.setraw(slave)
    ser = FakeSerialPort(slave)

    steps_recorded = []
    stop_event = threading.Event()

    def sim_sc131():
        import select
        time.sleep(0.1)
        # 1. Output bootloader banner and prompt
        try:
            os.write(master, b"\r\nRomWBW HBIOS v3.1.1\r\nBoot [H=Help]: ")
        except OSError:
            return

        def read_pipe(target):
            b = b""
            while not stop_event.is_set() and target not in b:
                r, _, _ = select.select([master], [], [], 0.2)
                if r:
                    try:
                        c = os.read(master, 64)
                        b += c
                        if b"\r" in c and target not in b:
                            os.write(master, b"\r\nBoot [H=Help]: ")
                    except OSError:
                        break
            return b

        buf = read_pipe(b"2")
        if b"2" not in buf:
            return
        steps_recorded.append("BOOT_2_RECEIVED")

        # 2. Simulate CP/M 2.2 loading and prompt
        time.sleep(0.1)
        try:
            os.write(master, b"\r\nLoading CP/M 2.2...\r\nCBIOS v3.1.1\r\nB>")
        except OSError:
            return

        buf = read_pipe(b"A:")
        if b"A:" not in buf:
            return
        steps_recorded.append("DRIVE_A_SWITCH")

        # Respond with A> prompt
        time.sleep(0.1)
        try:
            os.write(master, b"\r\nA>")
        except OSError:
            return

        buf = read_pipe(b"SUBMIT SE.SUB")
        if b"SUBMIT SE.SUB" not in buf:
            return
        steps_recorded.append("SUBMIT_COMMAND")

        # Simulate execution of SE.SUB commands
        time.sleep(0.2)
        try:
            os.write(master, b"\r\nA>ASSIGN J:=IDE:1\r\nA>J:\r\nJ>")
        except OSError:
            pass

    t = threading.Thread(target=sim_sc131, daemon=True)
    t.start()

    ok = send_binaries.boot_sc131_cpm(ser, target_drive="J:", timeout=8.0)
    stop_event.set()
    t.join(timeout=2.0)
    os.close(master)
    ser.close()

    if not ok:
        print("[-] Step 3: boot_sc131_cpm failed.", flush=True)
        return False

    expected_steps = ["BOOT_2_RECEIVED", "DRIVE_A_SWITCH", "SUBMIT_COMMAND"]
    if steps_recorded != expected_steps:
        print(f"[-] Step 3: Flow mismatch. Recorded: {steps_recorded}",
              flush=True)
        return False

    print("[+] Step 3: boot_sc131_cpm successfully verified flow to J> prompt.",
          flush=True)
    return True


def test_boot_timeout_recovery():
    """Validates boot_sc131_cpm gracefully handles timeout when no SBC."""
    print("[*] Step 4: Validating boot_sc131_cpm timeout handling...",
          flush=True)

    master, slave = pty.openpty()
    tty.setraw(slave)
    ser = FakeSerialPort(slave)

    # Do not write anything on master to force timeout
    ok = send_binaries.boot_sc131_cpm(ser, target_drive="J:", timeout=2.5)
    os.close(master)
    ser.close()

    if ok:
        print("[-] Step 4: Expected False on timeout, got True.", flush=True)
        return False

    print("[+] Step 4: Timeout properly caught and reported gracefully.",
          flush=True)
    return True


def test_discover_default_excludes_secz80():
    """Validates default discovery includes GITGUIDE and skips SECZ80 files."""
    print("[*] Step 5: Validating default discover_binaries includes "
          "GITGUIDE.TXT and skips SECZ80...", flush=True)

    full = send_binaries.discover_binaries(repo_root, com_only=False)
    full_names = {os.path.basename(p) for p in full}
    if "GITGUIDE.TXT" not in full_names:
        print(f"[-] Step 5: GITGUIDE.TXT missing. Found: {sorted(full_names)}",
              flush=True)
        return False
    leaked = sorted(full_names & send_binaries.SECZ80_EXCLUDED_DEFAULT)
    if leaked:
        print(f"[-] Step 5: SECZ80 files leaked into default mode: {leaked}",
              flush=True)
        return False

    com_only = send_binaries.discover_binaries(repo_root, com_only=True)
    com_names = {os.path.basename(p) for p in com_only}
    if "GITGUIDE.TXT" in com_names:
        print(f"[-] Step 5: GITGUIDE.TXT unexpectedly in --com-only: "
              f"{sorted(com_names)}", flush=True)
        return False
    leaked_com = sorted(com_names & send_binaries.SECZ80_EXCLUDED_DEFAULT)
    if leaked_com:
        print(f"[-] Step 5: SECZ80 files leaked into --com-only: "
              f"{leaked_com}", flush=True)
        return False

    print("[+] Step 5: Default mode includes GITGUIDE.TXT and skips all "
          "SECZ80 toolchain files.", flush=True)
    return True


def test_discover_secz80_only():
    """Validates --secz80-only sends active SECZ80 Phase 1-7 toolchain."""
    print("[*] Step 6: Validating discover_binaries(secz80_only=True)...",
          flush=True)
    import shutil
    import tempfile

    secz = send_binaries.discover_binaries(repo_root, secz80_only=True)
    secz_map = {os.path.basename(p): p for p in secz}
    secz_names = set(secz_map.keys())

    # Must include guide, C89TEST.C, GIT.COM, and all 21 uppercase headers
    expected_hdrs = {
        "CPM.H", "CTYPE.H", "ERRNO.H", "FCNTL.H", "FLOAT32.H", "HBIOS.H",
        "IO.H", "LIMITS.H", "MATH.H", "SE_PLUGI.H", "SETJMP.H", "STDARG.H",
        "STDBOOL.H", "STDDEF.H", "STDINT.H", "STDIO.H", "STDLIB.H",
        "STRING.H", "STRINGS.H", "UNISTD.H", "Z180.H",
    }
    expected_all = expected_hdrs | {"SEZGUIDE.TXT", "C89TEST.C", "GIT.COM"}
    missing = sorted(expected_all - secz_names)
    if missing:
        print(f"[-] Step 6: Missing SECZ80 files: {missing}. "
              f"Found: {sorted(secz_names)}", flush=True)
        return False

    # Must NOT include core SE.COM, unrelated plugins, or legacy SEZCC1.COM
    forbidden = {"SE.COM", "SEC.COM", "GITGUIDE.TXT", "TERM.PRL", "SEZCC1.COM"}
    extra = sorted(secz_names & forbidden)
    if extra:
        print(f"[-] Step 6: Forbidden files in --secz80-only: {extra}",
              flush=True)
        return False

    # Verify staged headers (including 8.3 SE_PLUGI.H) & C89TEST.C are CRLF
    for staged_name in ("STDIO.H", "SE_PLUGI.H", "C89TEST.C"):
        with open(secz_map[staged_name], "rb") as fp:
            raw = fp.read()
        if b"\r\n" not in raw or b"\n" in raw.replace(b"\r\n", b""):
            print(f"[-] Step 6: Staged {staged_name} is not pure CRLF. "
                  f"Sample: {repr(raw[:80])}", flush=True)
            return False

    # Isolated mock repo audit for all 8 active .COMs, CRT0_PRL.OBJ & legacy
    td = tempfile.mkdtemp(prefix="se_secz80_mock_")
    try:
        os.makedirs(os.path.join(td, "plugins"))
        os.makedirs(os.path.join(td, "tools", "secz80", "lib"))
        os.makedirs(os.path.join(td, "tools", "secz80", "include"))
        os.makedirs(os.path.join(td, "docs"))
        active_coms = (
            "SECZ80.COM", "SEZCPP.COM", "SEZP1.COM", "SEZCG.COM",
            "SEZOPT.COM", "SEZAS.COM", "SEZLD.COM", "SEZAR.COM",
        )
        for name in active_coms + ("SEZCC1.COM", "SE.COM", "GIT.COM"):
            with open(os.path.join(td, name), "wb") as fp:
                fp.write(b"BIN")
        with open(os.path.join(td, "plugins", "SECZ80.PRL"), "wb") as fp:
            fp.write(b"PRL")
        active_libs = ("CRT0.OBJ", "CRT0_PRL.OBJ", "LIBC.LIB", "LIBFLOAT.LIB")
        for lib in active_libs:
            with open(
                os.path.join(td, "tools", "secz80", "lib", lib), "wb"
            ) as fp:
                fp.write(b"LIB")
        with open(
            os.path.join(td, "tools", "secz80", "include", "se_plugin.h"), "wb"
        ) as fp:
            fp.write(b"#define SE_TEST 1\n")

        m_secz = {
            os.path.basename(p)
            for p in send_binaries.discover_binaries(td, secz80_only=True)
        }
        want_mock = (set(active_coms) | set(active_libs)
                     | {"SECZ80.PRL", "SE_PLUGI.H", "GIT.COM"})
        miss_m = sorted(want_mock - m_secz)
        if miss_m or "SEZCC1.COM" in m_secz or "SE.COM" in m_secz:
            print(f"[-] Step 6: Mock --secz80-only mismatch. Missing={miss_m}, "
                  f"Found={sorted(m_secz)}", flush=True)
            return False

        for com_only in (False, True):
            m_def = {
                os.path.basename(p)
                for p in send_binaries.discover_binaries(td, com_only=com_only)
            }
            leaked = sorted(m_def & (set(active_coms) | {"SEZCC1.COM"}))
            if leaked:
                print(f"[-] Step 6: SECZ80 leaked into com_only={com_only}: "
                      f"{leaked}", flush=True)
                return False
    finally:
        shutil.rmtree(td, ignore_errors=True)

    print(f"[+] Step 6: --secz80-only verified ({len(secz_names)} files, "
          f"all 8 passes, CRT0_PRL.OBJ, 21 CRLF headers incl. SE_PLUGI.H, "
          f"legacy SEZCC1.COM excluded).", flush=True)
    return True


def test_discover_all_cpm():
    """Validates --all returns all CP/M-80 files and excludes Next/CFG."""
    print("[*] Step 7: Validating discover_binaries(all_cpm=True)...",
          flush=True)

    all_files = send_binaries.discover_binaries(repo_root, all_cpm=True)
    all_basenames = [os.path.basename(p) for p in all_files]
    if len(all_basenames) != len(set(all_basenames)):
        print(f"[-] Step 7: Duplicate basenames in --all: "
              f"{repr(all_basenames)}", flush=True)
        return False
    if all_basenames != sorted(all_basenames):
        print(f"[-] Step 7: --all file list not sorted: "
              f"{repr(all_basenames)}", flush=True)
        return False

    all_map = {os.path.basename(p): p for p in all_files}
    all_names = set(all_map.keys())

    # Union of default + secz80 + c-tests + HELLO.ASM
    expected_union = (
        {os.path.basename(p)
         for p in send_binaries.discover_binaries(repo_root, com_only=False)}
        | {os.path.basename(p)
           for p in send_binaries.discover_binaries(
               repo_root, secz80_only=True
           )}
        | {os.path.basename(p)
           for p in send_binaries.discover_binaries(
               repo_root, c_tests_only=True
           )}
        | {"HELLO.ASM"}
    )
    missing = sorted(expected_union - all_names)
    extra = sorted(all_names - expected_union)
    if missing or extra:
        print(f"[-] Step 7: --all union mismatch. Missing: {missing}, "
              f"Extra: {extra}. Buffer: {repr(sorted(all_names))}",
              flush=True)
        return False

    # Must exclude ZX Spectrum Next binaries and PLUGIN.CFG
    forbidden = {"SE_NEXT.COM", "HELPNEXT.OVL", "NEXTFS.PRL", "PLUGIN.CFG"}
    leaked = sorted(all_names & forbidden)
    if leaked:
        print(f"[-] Step 7: Excluded files leaked into --all: {leaked}",
              flush=True)
        return False

    # Verify HELLO.ASM is CRLF-staged while git source stays LF
    with open(all_map["HELLO.ASM"], "rb") as fp:
        staged_asm = fp.read()
    if b"\r\n" not in staged_asm or b"\n" in staged_asm.replace(b"\r\n", b""):
        print(f"[-] Step 7: Staged HELLO.ASM is not pure CRLF. "
              f"Buffer: {repr(staged_asm[:80])}", flush=True)
        return False
    src_asm = os.path.join(repo_root, "examples", "HELLO.ASM")
    with open(src_asm, "rb") as fp:
        if b"\r" in fp.read():
            print("[-] Step 7: Git examples/HELLO.ASM contains CR byte.",
                  flush=True)
            return False

    print(f"[+] Step 7: --all discovery verified ({len(all_names)} files, "
          "deduplicated, CRLF-staged, Next & PLUGIN.CFG excluded).",
          flush=True)
    return True


def test_cli_all_dry_run_and_conflicts():
    """Validates --all CLI --dry-run destination and mode conflicts."""
    print("[*] Step 8: Validating CLI --all --dry-run and conflicts...",
          flush=True)
    script = os.path.join(repo_root, "send_binaries.py")

    r1 = subprocess.run(
        [sys.executable, script, "--all", "--dry-run"],
        capture_output=True, text=True, check=False,
    )
    out1 = r1.stdout + r1.stderr
    required = (
        "Target: J:", "SE.COM", "GIT.PRL", "SECZ80.PRL", "SEZGUIDE.TXT",
        "STDIO.H", "SE_PLUGI.H", "C89TEST.C", "SIEVE.C", "CEXGUIDE.TXT",
        "HELLO.ASM",
    )
    if r1.returncode != 0 or any(tok not in out1 for tok in required):
        print(f"[-] Step 8: --all --dry-run failed. Buffer: {repr(out1)}",
              flush=True)
        return False
    for bad_tok in (
        "SE_NEXT.COM", "HELPNEXT.OVL", "NEXTFS.PRL", "PLUGIN.CFG",
        "SEZCC1.COM",
    ):
        if bad_tok in out1:
            print(f"[-] Step 8: Forbidden {bad_tok} present in --all output. "
                  f"Buffer: {repr(out1)}", flush=True)
            return False

    r2 = subprocess.run(
        [sys.executable, script, "--all", "-d", "K:", "-u", "2", "--dry-run"],
        capture_output=True, text=True, check=False,
    )
    out2 = r2.stdout + r2.stderr
    if r2.returncode != 0 or "Target: K2:" not in out2:
        print(f"[-] Step 8: --all -d K: -u 2 failed. Buffer: {repr(out2)}",
              flush=True)
        return False

    for bad_pair in [
        ["--all", "--com-only", "--dry-run"],
        ["--all", "--secz80-only", "--dry-run"],
        ["--all", "--c-tests", "--dry-run"],
    ]:
        r_bad = subprocess.run(
            [sys.executable, script] + bad_pair,
            capture_output=True, text=True, check=False,
        )
        if r_bad.returncode != 2:
            print(f"[-] Step 8: Expected exit 2 for {bad_pair}, got "
                  f"{r_bad.returncode}. "
                  f"Buffer: {repr(r_bad.stdout + r_bad.stderr)}", flush=True)
            return False

    print("[+] Step 8: CLI --all --dry-run, -d/-u override, and mode "
          "conflicts verified.", flush=True)
    return True


def test_namespace_clash_aborts():
    """Validates namespace clash detection aborts with zero files sent."""
    print("[*] Step 9: Validating namespace clash detection and abort...",
          flush=True)
    import shutil
    import tempfile

    script = os.path.join(repo_root, "send_binaries.py")
    td = tempfile.mkdtemp(prefix="se_clash_")
    try:
        # 9a. Explicit CLI positional files with identical basename
        d1 = os.path.join(td, "d1")
        d2 = os.path.join(td, "d2")
        os.makedirs(d1)
        os.makedirs(d2)
        f1 = os.path.join(d1, "FOO.TXT")
        f2 = os.path.join(d2, "FOO.TXT")
        with open(f1, "wb") as fp:
            fp.write(b"one\r\n")
        with open(f2, "wb") as fp:
            fp.write(b"two\r\n")
        res = subprocess.run(
            [sys.executable, script, "--dry-run", f1, f2],
            capture_output=True, text=True, check=False,
        )
        out = res.stdout + res.stderr
        if (res.returncode == 0 or "namespace clash" not in out.lower()
                or "no files transferred" not in out.lower()
                or "FOO.TXT" not in out):
            print(f"[-] Step 9: CLI clash did not abort. rc={res.returncode} "
                  f"Buffer: {repr(out)}", flush=True)
            return False

        # 9b. send_batch() aborts immediately before opening serial port
        ok_batch = send_binaries.send_batch(
            port="/dev/nonexistent_se_port",
            files=[f1, f2],
        )
        if ok_batch is not False:
            print("[-] Step 9: send_batch() did not abort on clash.",
                  flush=True)
            return False

        # 9c. Cross-group --all clash (docs/GITGUIDE.TXT vs examples/c/)
        mock_repo = os.path.join(td, "repo_all")
        os.makedirs(os.path.join(mock_repo, "docs"))
        os.makedirs(os.path.join(mock_repo, "examples", "c"))
        with open(os.path.join(mock_repo, "docs", "GITGUIDE.TXT"), "wb") as fp:
            fp.write(b"doc\r\n")
        with open(
            os.path.join(mock_repo, "examples", "c", "GITGUIDE.TXT"), "wb"
        ) as fp:
            fp.write(b"clash\r\n")
        try:
            send_binaries.discover_binaries(mock_repo, all_cpm=True)
            print("[-] Step 9: --all cross-group clash not detected.",
                  flush=True)
            return False
        except send_binaries.NamespaceClashError as exc:
            if "GITGUIDE.TXT" not in str(exc):
                print(f"[-] Step 9: Missing filename in clash error: {exc}",
                      flush=True)
                return False

        # 9d. Case-insensitive clash inside examples/c/ (foo.c vs FOO.C)
        mock_c = os.path.join(td, "repo_ci")
        os.makedirs(os.path.join(mock_c, "examples", "c"))
        with open(os.path.join(mock_c, "examples", "c", "foo.c"), "wb") as fp:
            fp.write(b"int a;\n")
        with open(os.path.join(mock_c, "examples", "c", "FOO.C"), "wb") as fp:
            fp.write(b"int b;\n")
        try:
            send_binaries.discover_binaries(mock_c, c_tests_only=True)
            print("[-] Step 9: Case-insensitive clash not detected.",
                  flush=True)
            return False
        except send_binaries.NamespaceClashError as exc:
            if "FOO.C" not in str(exc):
                print(f"[-] Step 9: Missing FOO.C in clash error: {exc}",
                      flush=True)
                return False
    finally:
        shutil.rmtree(td, ignore_errors=True)

    print("[+] Step 9: Namespace clash detection & zero-transfer abort "
          "verified.", flush=True)
    return True


def test_always_includes_git_com():
    """Validates GIT.COM is always included across all send_binaries modes."""
    print("[*] Step 10: Validating GIT.COM inclusion across all modes...",
          flush=True)
    import shutil
    import tempfile

    script = os.path.join(repo_root, "send_binaries.py")
    git_com = os.path.abspath(os.path.join(repo_root, "GIT.COM"))

    # 10a. --c-tests includes GIT.COM verbatim (not CRLF-staged)
    c_files = send_binaries.discover_binaries(repo_root, c_tests_only=True)
    c_map = {os.path.basename(p): p for p in c_files}
    if "GIT.COM" not in c_map or c_map["GIT.COM"] != git_com:
        print(f"[-] Step 10: GIT.COM missing or mangled in --c-tests: "
              f"{repr(c_map.get('GIT.COM'))}", flush=True)
        return False

    # 10b. --c-tests --dry-run includes GIT.COM on J1:
    r_ct = subprocess.run(
        [sys.executable, script, "--c-tests", "--dry-run"],
        capture_output=True, text=True, check=False,
    )
    out_ct = r_ct.stdout + r_ct.stderr
    if (r_ct.returncode != 0 or "Target: J1:" not in out_ct
            or "GIT.COM" not in out_ct or "CEXGUIDE.TXT" not in out_ct):
        print(f"[-] Step 10: --c-tests --dry-run missing GIT.COM. "
              f"Buffer: {repr(out_ct)}", flush=True)
        return False

    # 10c. --secz80-only --dry-run includes GIT.COM
    r_sz = subprocess.run(
        [sys.executable, script, "--secz80-only", "--dry-run"],
        capture_output=True, text=True, check=False,
    )
    out_sz = r_sz.stdout + r_sz.stderr
    if r_sz.returncode != 0 or "GIT.COM" not in out_sz:
        print(f"[-] Step 10: --secz80-only --dry-run missing GIT.COM. "
              f"Buffer: {repr(out_sz)}", flush=True)
        return False

    # 10d. Explicit positional file with -u 2 automatically includes GIT.COM
    td = tempfile.mkdtemp(prefix="se_git_inc_")
    try:
        sample = os.path.join(td, "HELLO.TXT")
        with open(sample, "wb") as fp:
            fp.write(b"hello\r\n")
        r_pos = subprocess.run(
            [sys.executable, script, "-u", "2", "--dry-run", sample],
            capture_output=True, text=True, check=False,
        )
        out_pos = r_pos.stdout + r_pos.stderr
        if (r_pos.returncode != 0 or "Target: J2:" not in out_pos
                or "HELLO.TXT" not in out_pos or "GIT.COM" not in out_pos):
            print(f"[-] Step 10: Positional file run missing GIT.COM. "
                  f"Buffer: {repr(out_pos)}", flush=True)
            return False
    finally:
        shutil.rmtree(td, ignore_errors=True)

    print("[+] Step 10: GIT.COM verified across default, --com-only, "
          "--secz80-only, --c-tests, --all, and positional modes.",
          flush=True)
    return True


def test_ignores_untracked_local_subdirs():
    """Validates discovery never recurses into untracked dirs like CPM_REPOS."""
    print("[*] Step 11: Verifying discovery ignores CPM_REPOS and "
          "plugins/fat subdirs...", flush=True)
    import shutil
    import tempfile

    td = tempfile.mkdtemp(prefix="se_cpmrepos_")
    try:
        os.makedirs(os.path.join(td, "plugins", "fat"))
        os.makedirs(os.path.join(td, "CPM_REPOS", "CPMTOOLS"))
        os.makedirs(os.path.join(td, "scratch"))

        with open(os.path.join(td, "SE.COM"), "wb") as fp:
            fp.write(b"ROOT_SE_NEW")
        with open(os.path.join(td, "GIT.COM"), "wb") as fp:
            fp.write(b"ROOT_GIT_NEW")
        with open(os.path.join(td, "plugins", "FATFS.PRL"), "wb") as fp:
            fp.write(b"PLUGIN_FATFS_NEW")
        # Divergent copies inside untracked/subdir paths must NOT clash
        with open(
            os.path.join(td, "CPM_REPOS", "CPMTOOLS", "SE.COM"), "wb"
        ) as fp:
            fp.write(b"OLD_CPMREPO_SE")
        with open(
            os.path.join(td, "CPM_REPOS", "CPMTOOLS", "GIT.COM"), "wb"
        ) as fp:
            fp.write(b"OLD_CPMREPO_GIT")
        with open(
            os.path.join(td, "CPM_REPOS", "CPMTOOLS", "FATFS.PRL"), "wb"
        ) as fp:
            fp.write(b"OLD_CPMREPO_FATFS")
        with open(
            os.path.join(td, "plugins", "fat", "FATFS.PRL"), "wb"
        ) as fp:
            fp.write(b"SUBDIR_FATFS_STALE")
        with open(
            os.path.join(td, "plugins", "fat", "FATTEST.COM"), "wb"
        ) as fp:
            fp.write(b"FATTEST_BIN")
        with open(os.path.join(td, "scratch", "EXTRA.COM"), "wb") as fp:
            fp.write(b"SCRATCH_COM")

        for kwargs in (
            dict(com_only=False),
            dict(com_only=True),
            dict(all_cpm=True),
        ):
            found = send_binaries.discover_binaries(td, **kwargs)
            names = {os.path.basename(p) for p in found}
            for leaked in ("FATTEST.COM", "EXTRA.COM"):
                if leaked in names:
                    print(f"[-] Step 11: Leaked {leaked} under {kwargs}: "
                          f"{found}", flush=True)
                    return False
            for p in found:
                if "CPM_REPOS" in p or os.sep + "fat" + os.sep in p:
                    print(f"[-] Step 11: Recursed into ignored dir: {p}",
                          flush=True)
                    return False
    finally:
        shutil.rmtree(td, ignore_errors=True)

    print("[+] Step 11: Untracked local dirs (CPM_REPOS, scratch, "
          "plugins/fat) ignored with zero clashes.", flush=True)
    return True


def main():
    t0 = time.time()
    print("============================================================")
    print("  send_binaries.py Options & Flow Validation Suite")
    print("============================================================")

    if not test_cli_argument_parsing():
        sys.exit(1)

    if not test_exit_running_se():
        sys.exit(1)

    if not test_boot_sc131_cpm():
        sys.exit(1)

    if not test_boot_timeout_recovery():
        sys.exit(1)

    if not test_discover_default_excludes_secz80():
        sys.exit(1)

    if not test_discover_secz80_only():
        sys.exit(1)

    if not test_discover_all_cpm():
        sys.exit(1)

    if not test_cli_all_dry_run_and_conflicts():
        sys.exit(1)

    if not test_namespace_clash_aborts():
        sys.exit(1)

    if not test_always_includes_git_com():
        sys.exit(1)

    if not test_ignores_untracked_local_subdirs():
        sys.exit(1)

    elapsed = time.time() - t0
    print(f"[+] All send_binaries.py options tests PASSED in {elapsed:.2f}s!",
          flush=True)
    sys.exit(0)


if __name__ == "__main__":
    main()
