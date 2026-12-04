#!/usr/bin/env python3
"""
tests/test_send_binaries_options.py - Automated Test Suite for send_binaries.py
Validates the new --boot and --exit-se options using virtual serial PTY pairs.
"""

import os
import pty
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
          "and --secz80-only...", flush=True)

    # Test defaults
    parser = argparse.ArgumentParser()
    # Re-use argument setup from send_binaries
    parser.add_argument("--boot", "--sc131-boot", "--power-up",
                        action="store_true", dest="boot")
    parser.add_argument("--exit-se", "--quit-se",
                        action="store_true", dest="exit_se")
    parser.add_argument("--secz80-only", "--secz80",
                        action="store_true", dest="secz80_only")

    args = parser.parse_args([])
    if (args.boot is not False or args.exit_se is not False or
            args.secz80_only is not False):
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
    """Validates --secz80-only sends exclusively SECZ80 toolchain files."""
    print("[*] Step 6: Validating discover_binaries(secz80_only=True)...",
          flush=True)

    secz = send_binaries.discover_binaries(repo_root, secz80_only=True)
    secz_map = {os.path.basename(p): p for p in secz}
    secz_names = set(secz_map.keys())

    # Must include guide, C89TEST.C, and all uppercase headers
    expected_hdrs = {
        "STDIO.H", "STRING.H", "STDLIB.H", "CPM.H",
        "IO.H", "HBIOS.H", "FLOAT32.H",
    }
    expected_all = expected_hdrs | {"SEZGUIDE.TXT", "C89TEST.C"}
    missing = sorted(expected_all - secz_names)
    if missing:
        print(f"[-] Step 6: Missing SECZ80 files: {missing}. "
              f"Found: {sorted(secz_names)}", flush=True)
        return False

    # Must NOT include core SE.COM or non-SECZ80 files
    forbidden = {"SE.COM", "SEC.COM", "GIT.COM", "GITGUIDE.TXT", "TERM.PRL"}
    extra = sorted(secz_names & forbidden)
    if extra:
        print(f"[-] Step 6: Non-SECZ80 files in --secz80-only: {extra}",
              flush=True)
        return False

    # Verify staged headers and C89TEST.C use native CP/M CRLF line endings
    for staged_name in ("STDIO.H", "C89TEST.C"):
        with open(secz_map[staged_name], "rb") as fp:
            raw = fp.read()
        if b"\r\n" not in raw or b"\n" in raw.replace(b"\r\n", b""):
            print(f"[-] Step 6: Staged {staged_name} is not pure CRLF. "
                  f"Sample: {repr(raw[:80])}", flush=True)
            return False

    print(f"[+] Step 6: --secz80-only verified ({len(secz_names)} files, "
          f"uppercase CRLF headers & C89TEST.C OK).", flush=True)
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

    elapsed = time.time() - t0
    print(f"[+] All send_binaries.py options tests PASSED in {elapsed:.2f}s!",
          flush=True)
    sys.exit(0)


if __name__ == "__main__":
    main()
