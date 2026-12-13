#!/usr/bin/env python3
"""
Unit & mocked-serial verification suite for send_binaries.py --c-tests
and CP/M user-area targeting (e.g. J1:).
"""

import os
import subprocess
import sys
import tempfile
import time
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import send_binaries as sb

EXPECTED_C_FILES = {
    "BASE64.C", "BFVM.C", "C89TEST.C", "CEXGUIDE.TXT", "CRC16.C",
    "FCOUNT.C", "FORTH.C", "HANOI.C", "HASH.C", "HEAP.C", "INLASM.C",
    "LIFE.C", "LZ77.C", "MANDEL.C", "MAZE.C", "QSORT.C",
    "ROMAN.C", "RPN.C", "SIEVE.C", "SUDOKU.C", "TICTAC.C",
}


class FakeSerial:
    """Simulated RomWBW CP/M 2.2 console + XM v12.5 serial responder."""

    def __init__(self, fail_on_file=None, prompt_style="cpm22"):
        self.tx_log = []
        self.rx_buf = bytearray()
        self.user_area = 0
        self.drive = "J"
        self.closed = False
        self.rts = False
        self.dtr = False
        self.timeout = 1.0
        self.fail_on_file = fail_on_file
        self.prompt_style = prompt_style

    def _prompt(self):
        if self.prompt_style == "zcpr" and self.user_area > 0:
            return f"\r\n{self.drive}{self.user_area}>".encode("ascii")
        return f"\r\n{self.drive}>".encode("ascii")

    @property
    def in_waiting(self):
        return len(self.rx_buf)

    def reset_input_buffer(self):
        self.rx_buf.clear()

    def reset_output_buffer(self):
        pass

    def write(self, data):
        text = data.decode("ascii", errors="replace").strip()
        if text:
            self.tx_log.append(text)
        if text.startswith("USER "):
            self.user_area = int(text.split()[1])
            self.rx_buf.extend(data + self._prompt())
        elif text.endswith(":") and len(text) == 2:
            self.drive = text[0].upper()
            self.rx_buf.extend(data + self._prompt())
        elif text.startswith("ERA "):
            self.rx_buf.extend(data + b"\r\nNO FILE" + self._prompt())
        elif "XM R " in text:
            if self.fail_on_file and self.fail_on_file in text:
                self.rx_buf.extend(
                    data + b"\r\n++ Error: simulated failure\r\n"
                    + self._prompt()
                )
            else:
                self.rx_buf.extend(
                    data
                    + b"\r\nXMODEM v12.5\r\nFile open - ready to receive\r\nC"
                )
        else:
            self.rx_buf.extend(self._prompt())
        return len(data)

    def read(self, size=1):
        out = bytes(self.rx_buf[:size])
        del self.rx_buf[:size]
        return out

    def close(self):
        self.closed = True


class FakeXModem:
    """Stub XMODEM sender that immediately succeeds and emits CP/M prompt."""

    def __init__(self, ser_ref, succeed=True):
        self.ser_ref = ser_ref
        self.succeed = succeed
        self.sent_count = 0

    def __call__(self, getc, putc, mode="xmodem1k"):
        parent = self

        class _Runner:
            def send(self, fp, retry=30, timeout=10, callback=None):
                parent.sent_count += 1
                _ = fp.read()
                parent.ser_ref.rx_buf.extend(parent.ser_ref._prompt())
                return parent.succeed

        return _Runner()


def run_step_1_discovery():
    print("[*] Step 1: Verifying C test discovery, 8:3 names, and CRLF...",
          flush=True)
    files = sb.discover_binaries(REPO_ROOT, c_tests_only=True)
    names = {os.path.basename(p) for p in files}
    git_com = os.path.abspath(os.path.join(REPO_ROOT, "GIT.COM"))
    expected = set(EXPECTED_C_FILES)
    if os.path.isfile(git_com):
        expected.add("GIT.COM")
    if names != expected:
        missing = sorted(expected - names)
        extra = sorted(names - expected)
        print(f"[-] Step 1: File set mismatch. Missing: {missing}, "
              f"Extra: {extra}. Buffer: {repr(sorted(names))}", flush=True)
        return False

    for path in files:
        bname = os.path.basename(path)
        if not sb.is_cpm_83_compliant(bname):
            print(f"[-] Step 1: Non-8:3 filename {bname}. "
                  f"Buffer: {repr(path)}", flush=True)
            return False
        if bname == "GIT.COM":
            if os.path.abspath(path) != git_com:
                print(f"[-] Step 1: GIT.COM not passed verbatim: {path}. "
                      f"Buffer: {repr(git_com)}", flush=True)
                return False
            continue
        with open(path, "rb") as fp:
            raw = fp.read()
        if b"\r\n" not in raw or b"\n" in raw.replace(b"\r\n", b""):
            print(f"[-] Step 1: Staged {bname} does not have pure CRLF. "
                  f"Buffer: {repr(raw[:120])}", flush=True)
            return False

    c_dir = os.path.join(REPO_ROOT, "examples", "c")
    for fname in sorted(os.listdir(c_dir)):
        src_p = os.path.join(c_dir, fname)
        with open(src_p, "rb") as fp:
            raw = fp.read()
        if fname.endswith(".TXT"):
            if b"\r\n" not in raw or b"\n" in raw.replace(b"\r\n", b""):
                print(f"[-] Step 1: Native CP/M guide {fname} not pure CRLF. "
                      f"Buffer: {repr(raw[:120])}", flush=True)
                return False
        elif b"\r" in raw:
            print(f"[-] Step 1: Git source {fname} contains CR byte! "
                  f"Buffer: {repr(raw[:120])}", flush=True)
            return False

    print(f"[+] Step 1: Verified {len(files)} CP/M C test/guide/GIT files "
          "(CRLF staged, LF .C sources, native CRLF .TXT).", flush=True)
    return True


def run_step_2_drive_parsing():
    print("[*] Step 2: Verifying CP/M drive and user-area parsing...",
          flush=True)
    cases = [
        (("J:", None, 0), ("J:", 0), "J:"),
        (("J:", None, 1), ("J:", 1), "J1:"),
        (("j1:", None, 0), ("J:", 1), "J1:"),
        (("k15", None, 0), ("K:", 15), "K15:"),
        (("J1:", 3, 0), ("J:", 3), "J3:"),
        (("J1:", 0, 1), ("J:", 0), "J:"),
    ]
    for args_in, expected, exp_fmt in cases:
        got = sb.parse_target_drive(*args_in)
        got_fmt = sb.format_cpm_dest(*got)
        if got != expected or got_fmt != exp_fmt:
            print(f"[-] Step 2: Mismatch for {args_in}: got {got}/{got_fmt}, "
                  f"expected {expected}/{exp_fmt}. Buffer: {repr(got)}",
                  flush=True)
            return False

    for bad in [("Q:", None, 0), ("J16:", None, 0), ("J:", 16, 0),
                ("J:", -1, 0), ("1:", None, 0)]:
        try:
            res = sb.parse_target_drive(*bad)
            print(f"[-] Step 2: Expected ValueError for {bad}, got {res}. "
                  f"Buffer: {repr(res)}", flush=True)
            return False
        except ValueError:
            pass

    print("[+] Step 2: Drive/user parsing and validation passed.", flush=True)
    return True


def run_step_3_cli_dry_run():
    print("[*] Step 3: Verifying CLI --c-tests, -u, -d, and conflicts...",
          flush=True)
    script = os.path.join(REPO_ROOT, "send_binaries.py")

    r1 = subprocess.run(
        [sys.executable, script, "--c-tests", "--dry-run"],
        capture_output=True, text=True, check=False,
    )
    if (r1.returncode != 0 or "Target: J1:" not in r1.stdout
            or "SIEVE.C" not in r1.stdout or "C89TEST.C" not in r1.stdout
            or "CEXGUIDE.TXT" not in r1.stdout):
        print(f"[-] Step 3: --c-tests --dry-run failed. "
              f"Buffer: {repr(r1.stdout + r1.stderr)}", flush=True)
        return False

    r2 = subprocess.run(
        [sys.executable, script, "--c-tests", "-d", "K:", "-u", "4",
         "--dry-run"],
        capture_output=True, text=True, check=False,
    )
    if r2.returncode != 0 or "Target: K4:" not in r2.stdout:
        print(f"[-] Step 3: --c-tests -d K: -u 4 failed. "
              f"Buffer: {repr(r2.stdout + r2.stderr)}", flush=True)
        return False

    for bad_pair in [
        ["--c-tests", "--com-only", "--dry-run"],
        ["--c-tests", "--secz80-only", "--dry-run"],
    ]:
        r_bad = subprocess.run(
            [sys.executable, script] + bad_pair,
            capture_output=True, text=True, check=False,
        )
        if r_bad.returncode != 2:
            print(f"[-] Step 3: Expected exit 2 for {bad_pair}, "
                  f"got {r_bad.returncode}. "
                  f"Buffer: {repr(r_bad.stdout + r_bad.stderr)}", flush=True)
            return False

    print("[+] Step 3: CLI --dry-run and mutual exclusion verified.",
          flush=True)
    return True


def run_step_4_mock_user1_batch():
    print("[*] Step 4: Verifying mocked serial USER 1 -> ERA -> USER 0 -> "
          "A:XM R J1: sequence...", flush=True)
    with tempfile.TemporaryDirectory(prefix="sb_u1_") as tmp:
        f1 = os.path.join(tmp, "SIEVE.C")
        f2 = os.path.join(tmp, "LIFE.C")
        for p in (f1, f2):
            with open(p, "wb") as fp:
                fp.write(b"int main(void) { return 0; }\r\n")

        fake_ser = FakeSerial(prompt_style="zcpr")
        fake_xm = FakeXModem(fake_ser, succeed=True)

        with mock.patch.object(sb, "serial") as m_ser, \
                mock.patch.object(sb, "XMODEM", fake_xm), \
                mock.patch.object(sb.time, "sleep", lambda _s: None):
            m_ser.Serial.return_value = fake_ser
            m_ser.EIGHTBITS = 8
            m_ser.PARITY_NONE = "N"
            m_ser.STOPBITS_ONE = 1
            m_ser.SerialException = RuntimeError
            ok = sb.send_batch(
                port="/dev/null", target_drive="J:", xm_drive="A:",
                files=[f1, f2], erase=True, user_area=1, force=True,
            )

        expected_seq = [
            "J:",
            "USER 1",
            "USER 0",
            "USER 1",
            "ERA SIEVE.C",
            "USER 0",
            "A:XM R J1:SIEVE.C",
            "USER 1",
            "ERA LIFE.C",
            "USER 0",
            "A:XM R J1:LIFE.C",
        ]
        if (not ok or fake_ser.tx_log != expected_seq
                or fake_ser.user_area != 0 or not fake_ser.closed):
            print(f"[-] Step 4: Unexpected user-1 transfer sequence. "
                  f"ok={ok}, user={fake_ser.user_area}, "
                  f"Buffer: {repr(fake_ser.tx_log)}", flush=True)
            return False

    print("[+] Step 4: Verified exact USER 1 ERA + A:XM R J1: + USER 0 "
          "restore sequence.", flush=True)
    return True


def run_step_5_mock_user0_and_abort():
    print("[*] Step 5: Verifying USER 0 compatibility and abort cleanup...",
          flush=True)
    with tempfile.TemporaryDirectory(prefix="sb_u0_") as tmp:
        f1 = os.path.join(tmp, "SE.COM")
        with open(f1, "wb") as fp:
            fp.write(b"\xC9" * 128)

        fake_ser = FakeSerial()
        fake_xm = FakeXModem(fake_ser, succeed=True)
        with mock.patch.object(sb, "serial") as m_ser, \
                mock.patch.object(sb, "XMODEM", fake_xm), \
                mock.patch.object(sb.time, "sleep", lambda _s: None):
            m_ser.Serial.return_value = fake_ser
            m_ser.EIGHTBITS = 8
            m_ser.PARITY_NONE = "N"
            m_ser.STOPBITS_ONE = 1
            m_ser.SerialException = RuntimeError
            ok = sb.send_batch(
                port="/dev/null", target_drive="J:", xm_drive="A:",
                files=[f1], erase=True, user_area=0, force=True,
            )

        expected_u0 = ["J:", "USER 0", "ERA SE.COM", "A:XM R SE.COM"]
        if not ok or fake_ser.tx_log != expected_u0 or not fake_ser.closed:
            print(f"[-] Step 5: User 0 regression detected. "
                  f"Buffer: {repr(fake_ser.tx_log)}", flush=True)
            return False

        # Verify USER 0 restoration when XM errors out on user area 2
        fake_err = FakeSerial(fail_on_file="SE.COM")
        with mock.patch.object(sb, "serial") as m_ser, \
                mock.patch.object(sb, "XMODEM", fake_xm), \
                mock.patch.object(sb.time, "sleep", lambda _s: None):
            m_ser.Serial.return_value = fake_err
            m_ser.EIGHTBITS = 8
            m_ser.PARITY_NONE = "N"
            m_ser.STOPBITS_ONE = 1
            m_ser.SerialException = RuntimeError
            ok_err = sb.send_batch(
                port="/dev/null", target_drive="J:", xm_drive="A:",
                files=[f1], erase=True, user_area=2, force=True,
            )

        if ok_err or fake_err.user_area != 0 or not fake_err.closed:
            print(f"[-] Step 5: Abort cleanup failed. ok={ok_err}, "
                  f"user={fake_err.user_area}, closed={fake_err.closed}. "
                  f"Buffer: {repr(fake_err.tx_log)}", flush=True)
            return False

    print("[+] Step 5: USER 0 compatibility and abort cleanup verified.",
          flush=True)
    return True


def main():
    t0 = time.time()
    steps = [
        run_step_1_discovery,
        run_step_2_drive_parsing,
        run_step_3_cli_dry_run,
        run_step_4_mock_user1_batch,
        run_step_5_mock_user0_and_abort,
    ]
    for fn in steps:
        if not fn():
            return 1
    elapsed = time.time() - t0
    print(f"[+] All send_binaries --c-tests tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
