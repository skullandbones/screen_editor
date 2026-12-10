#!/usr/bin/env python3
"""
tests/test_send_binaries_crc32.py - Unit, PTY, and RomWBW CP/M 2.2 E2E test
suite for CRC32.COM and send_binaries.py Option A changed-only transfers.
"""

import array
import contextlib
import fcntl
import io
import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import termios
import threading
import time
import tty
import zlib

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

import send_binaries


class FakeSerialPort:
    """PTY wrapper implementing the serial.Serial methods send_binaries uses."""

    def __init__(self, fd):
        self.fd = fd
        self.timeout = 1.0
        self.rts = True
        self.dtr = True

    @property
    def in_waiting(self):
        buf = array.array("i", [0])
        try:
            fcntl.ioctl(self.fd, termios.FIONREAD, buf)
            return buf[0]
        except OSError:
            return 0

    def read(self, size=1):
        if size <= 0:
            return b""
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
        try:
            termios.tcflush(self.fd, termios.TCIFLUSH)
        except OSError:
            pass

    def reset_output_buffer(self):
        try:
            termios.tcflush(self.fd, termios.TCOFLUSH)
        except OSError:
            pass

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


class FakeXModem:
    """Deterministic XMODEM-1K sender that delivers file bytes over PTY."""

    def __init__(self, getc, putc, mode="xmodem1k"):
        self.getc = getc
        self.putc = putc
        self.mode = mode

    def send(self, stream, retry=30, timeout=10, callback=None):
        raw = stream.read()
        ch = self.getc(1, timeout=2)
        if ch != b"C":
            return False
        padded = send_binaries._pad_payload(raw, 1024, 0x1A)
        # Transmit header 'X' + 4-byte length + padded payload so mock CPM
        # stores the exact XMODEM-1K padded bytes on its virtual drive.
        hdr = f"XM1K:{len(padded)}:".encode("ascii")
        self.putc(hdr + padded)
        ack = self.getc(1, timeout=2)
        if callback:
            callback(max(1, len(padded) // 1024),
                     max(1, len(padded) // 1024), 0)
        return ack == b"\x06"


def test_crc_helpers():
    """Steps 1-2: Unit tests for padding, parsing, and diff selection."""
    print("[*] Step 1: Testing host CRC32 padding & 1-bit change detection...",
          flush=True)
    td = tempfile.mkdtemp(prefix="crc32_unit_")
    try:
        for sz in (0, 1, 127, 128, 129, 1023, 1024, 1025, 3000):
            raw = bytes(((i * 37 + 13) & 0xFF) for i in range(sz))
            p = os.path.join(td, f"F{sz}.BIN")
            with open(p, "wb") as fp:
                fp.write(raw)
            cands = send_binaries.compute_host_cpm_crcs(p)
            if sz == 0:
                if (0, 0) not in cands:
                    print(f"[-] Step 1: Empty file candidate mismatch: {cands}",
                          flush=True)
                    return False
                continue
            p1k = send_binaries._pad_payload(raw, 1024, 0x1A)
            p128 = send_binaries._pad_payload(raw, 128, 0x1A)
            p00 = send_binaries._pad_payload(raw, 128, 0x00)
            exp = {
                (len(p1k) // 128, zlib.crc32(p1k) & 0xFFFFFFFF),
                (len(p128) // 128, zlib.crc32(p128) & 0xFFFFFFFF),
                (len(p00) // 128, zlib.crc32(p00) & 0xFFFFFFFF),
            }
            if cands != exp:
                print(f"[-] Step 1: Candidate set mismatch at sz={sz}. "
                      f"Got {cands} != {exp}", flush=True)
                return False
            # Flip 1 bit -> must NOT match
            bad = bytearray(p1k)
            bad[0] ^= 0x01
            bad_t = (len(bad) // 128, zlib.crc32(bad) & 0xFFFFFFFF)
            if bad_t in cands:
                print(f"[-] Step 1: 1-bit flip collided at sz={sz}.",
                      flush=True)
                return False
        print("[+] Step 1: Host CRC32 padding & 1-bit sensitivity verified.",
              flush=True)

        print("[*] Step 2: Testing CRC32 output parser & diff selection...",
              flush=True)
        ok_miss, map_miss = send_binaries.parse_crc32_output(
            "CRC32\r\nCRC32?\r\nJ>"
        )
        if ok_miss or map_miss:
            print(f"[-] Step 2: CRC32? parsed wrongly: {(ok_miss, map_miss)}",
                  flush=True)
            return False

        ok_empty, map_empty = send_binaries.parse_crc32_output(
            "CRC32\r\nCRC32_END 0\r\nJ>"
        )
        if not ok_empty or map_empty:
            print(f"[-] Step 2: Empty drive parse failed: "
                  f"{(ok_empty, map_empty)}", flush=True)
            return False

        f_same = os.path.join(td, "SAME.COM")
        f_chg = os.path.join(td, "CHG.COM")
        f_new = os.path.join(td, "NEW.TXT")
        with open(f_same, "wb") as fp:
            fp.write(b"SAME_CONTENT" * 20)
        with open(f_chg, "wb") as fp:
            fp.write(b"NEW_VERSION_DATA" * 20)
        with open(f_new, "wb") as fp:
            fp.write(b"HELLO\r\n")

        same_1k = send_binaries._pad_payload(b"SAME_CONTENT" * 20, 1024, 0x1A)
        same_crc = zlib.crc32(same_1k) & 0xFFFFFFFF
        raw_out = (
            f"CRC32\r\n"
            f"SAME.COM {len(same_1k) // 128} {same_crc:08X}\r\n"
            f"CHG.COM 8 DEADBEEF\r\n"
            f"CRC32_END 2\r\nJ>"
        )
        ok_p, cmap = send_binaries.parse_crc32_output(raw_out)
        if not ok_p or "SAME.COM" not in cmap or "CHG.COM" not in cmap:
            print(f"[-] Step 2: Failed parsing CRC32 output: {(ok_p, cmap)}",
                  flush=True)
            return False

        to_send, skipped = send_binaries.select_changed_files(
            [f_same, f_chg, f_new], cmap
        )
        if (to_send != [(f_chg, "changed"), (f_new, "missing")]
                or skipped != [(f_same, "unchanged")]):
            print(f"[-] Step 2: Wrong selection. to_send={to_send}, "
                  f"skipped={skipped}", flush=True)
            return False
        ok_du, map_du, rep_du = send_binaries.parse_crc32_output_du(
            "CRC32\r\nCRC32_END 0 J1:\r\nJ>"
        )
        if not ok_du or map_du or rep_du != "J1:":
            print(f"[-] Step 2: DU parse failed: {(ok_du, map_du, rep_du)}",
                  flush=True)
            return False
        print("[+] Step 2: parse_crc32_output & select_changed_files verified.",
              flush=True)
        return True
    finally:
        shutil.rmtree(td, ignore_errors=True)


def run_virtual_cpm_session(disk_files, batch_kwargs, initial_user=0,
                            force_reported_du=None, stuck_prompt_user=None):
    """Runs send_batch against an in-memory PTY CP/M drive simulator."""
    master, slave = pty.openpty()
    tty.setraw(slave)
    stop_ev = threading.Event()
    xm_received = []
    crc_cmds = []
    user_cmds = []
    cur_user = [initial_user]

    def _prompt():
        if stuck_prompt_user is not None:
            return f"\r\nJ{stuck_prompt_user}>".encode("ascii")
        return b"\r\nJ>"

    def sim_cpm():
        line_buf = bytearray()
        while not stop_ev.is_set():
            r, _, _ = select.select([master], [], [], 0.05)
            if not r:
                continue
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            for b in chunk:
                if b == 0x0D:
                    cmd = line_buf.decode("ascii", errors="ignore").strip()
                    line_buf.clear()
                    up = cmd.upper()
                    if not up or up == "J:":
                        os.write(master, _prompt())
                    elif up.startswith("USER "):
                        user_cmds.append(up)
                        try:
                            cur_user[0] = int(up.split(None, 1)[1].strip())
                        except ValueError:
                            pass
                        os.write(master, _prompt())
                    elif up.startswith("ERA "):
                        fn = up.split(None, 1)[1].strip()
                        disk_files.pop(fn, None)
                        os.write(master, _prompt())
                    elif up == "CRC32" or up.startswith("CRC32 "):
                        crc_cmds.append(up)
                        if "CRC32.COM" not in disk_files:
                            os.write(master, b"\r\nCRC32?" + _prompt())
                        else:
                            toks = up.split()[1:]
                            if toks:
                                names = [t for t in toks if t in disk_files]
                            else:
                                names = sorted(disk_files.keys())
                            out_lines = [b""]
                            for nm in names:
                                blob = disk_files[nm]
                                crc = zlib.crc32(blob) & 0xFFFFFFFF
                                recs = len(blob) // 128
                                out_lines.append(
                                    f"{nm} {recs} {crc:08X}".encode("ascii")
                                )
                            du = (
                                force_reported_du
                                if force_reported_du is not None
                                else f"J{cur_user[0]}:"
                            )
                            out_lines.append(
                                f"CRC32_END {len(names)} {du}".encode("ascii")
                            )
                            os.write(
                                master,
                                b"\r\n".join(out_lines) + _prompt(),
                            )
                    elif "XM R " in up:
                        fn = up.split("XM R ", 1)[1].strip()
                        if ":" in fn:
                            fn = fn.split(":", 1)[1]
                        os.write(master, b"\r\nXM Ready\r\nC")
                        # Read XM1K:<len>:<bytes>
                        rx = bytearray()
                        t_end = time.time() + 5.0
                        need = None
                        hdr_end = None
                        while time.time() < t_end:
                            rr, _, _ = select.select([master], [], [], 0.1)
                            if rr:
                                rx.extend(os.read(master, 8192))
                                if hdr_end is None and rx.startswith(b"XM1K:"):
                                    p2 = rx.find(b":", 5)
                                    if p2 > 0:
                                        need = int(rx[5:p2].decode("ascii"))
                                        hdr_end = p2 + 1
                                if (hdr_end is not None and
                                        len(rx) >= hdr_end + need):
                                    break
                        blob = bytes(rx[hdr_end:hdr_end + need])
                        disk_files[fn] = blob
                        xm_received.append(fn)
                        os.write(master, b"\x06" + _prompt())
                    else:
                        os.write(master, _prompt())
                elif b != 0x0A:
                    line_buf.append(b)

    thr = threading.Thread(target=sim_cpm, daemon=True)
    thr.start()

    class _FakeSerialMod:
        EIGHTBITS = 8
        PARITY_NONE = "N"
        STOPBITS_ONE = 1
        SerialException = OSError

        @staticmethod
        def Serial(**_kw):
            return FakeSerialPort(slave)

    orig_serial = send_binaries.serial
    orig_xmodem = send_binaries.XMODEM
    orig_consume = send_binaries.consume_xm_banner
    cap = io.StringIO()
    try:
        send_binaries.serial = _FakeSerialMod
        send_binaries.XMODEM = FakeXModem
        send_binaries.consume_xm_banner = (
            lambda ser, duration=3.0: orig_consume(ser, duration=0.25)
        )
        with contextlib.redirect_stdout(cap):
            ok = send_binaries.send_batch(**batch_kwargs)
    finally:
        send_binaries.serial = orig_serial
        send_binaries.XMODEM = orig_xmodem
        send_binaries.consume_xm_banner = orig_consume
        stop_ev.set()
        thr.join(timeout=2.0)
        os.close(master)

    return ok, cap.getvalue(), xm_received, crc_cmds


def test_pty_changed_only_and_force():
    """Steps 3-4: Full PTY flow for bootstrap, changed-only, and --force."""
    print("[*] Step 3: Testing PTY CRC32 bootstrap & changed-only skipping...",
          flush=True)
    td = tempfile.mkdtemp(prefix="crc32_pty_")
    try:
        helper = os.path.join(td, "CRC32.COM")
        f1 = os.path.join(td, "ALPHA.COM")
        f2 = os.path.join(td, "BETA.COM")
        f3 = os.path.join(td, "GAMMA.TXT")
        with open(helper, "wb") as fp:
            fp.write(b"\xC9" * 512)
        with open(f1, "wb") as fp:
            fp.write(b"ALPHA_V1" * 100)
        with open(f2, "wb") as fp:
            fp.write(b"BETA_V1" * 100)
        with open(f3, "wb") as fp:
            fp.write(b"GAMMA_V1\r\n")

        disk = {}
        # Run 1: Start CP/M on USER 1 while targeting J0: -> must switch to
        # USER 0, confirm J0: via CRC32.COM, bootstrap helper, and send all 3
        ok1, out1, rx1, _ = run_virtual_cpm_session(
            disk,
            dict(
                port="/dev/mock", target_drive="J:", files=[f1, f2, f3],
                force=False, crc32_helper=helper,
            ),
            initial_user=1,
        )
        if (not ok1
                or rx1 != ["CRC32.COM", "ALPHA.COM", "BETA.COM", "GAMMA.TXT"]
                or "Confirmed CP/M drive/user via CRC32.COM: J0:" not in out1
                or "Files Sent         : 3" not in out1
                or "Files Not Sent     : 0" not in out1):
            print(f"[-] Step 3 (Run 1): Bootstrap failed. rx={rx1}\n"
                  f"Buffer: {repr(out1[-450:])}", flush=True)
            return False

        # Run 2: Modify only BETA.COM -> must skip ALPHA.COM & GAMMA.TXT
        with open(f2, "wb") as fp:
            fp.write(b"BETA_V2" * 100)
        ok2, out2, rx2, _ = run_virtual_cpm_session(
            disk,
            dict(
                port="/dev/mock", target_drive="J:", files=[f1, f2, f3],
                force=False, crc32_helper=helper,
            ),
        )
        if (not ok2
                or rx2 != ["BETA.COM"]
                or "Files Sent         : 1" not in out2
                or "[SENT] BETA.COM" not in out2
                or "[changed]" not in out2
                or "Files Not Sent     : 2" not in out2
                or "[SKIP] ALPHA.COM" not in out2
                or "[SKIP] GAMMA.TXT" not in out2):
            print(f"[-] Step 3 (Run 2): Changed-only mismatch. rx={rx2}\n"
                  f"Buffer: {repr(out2[-500:])}", flush=True)
            return False

        # Run 3: Zero changes -> sends 0 files, skips all 3
        ok3, out3, rx3, _ = run_virtual_cpm_session(
            disk,
            dict(
                port="/dev/mock", target_drive="J:", files=[f1, f2, f3],
                force=False, crc32_helper=helper,
            ),
        )
        if (not ok3 or rx3 != []
                or "Files Sent         : 0" not in out3
                or "Files Not Sent     : 3" not in out3):
            print(f"[-] Step 3 (Run 3): No-op run failed. rx={rx3}\n"
                  f"Buffer: {repr(out3[-400:])}", flush=True)
            return False
        print("[+] Step 3: Bootstrap, changed-only skip, and no-op runs "
              "verified.", flush=True)

        print("[*] Step 4: Testing --force override bypasses CRC32 check...",
              flush=True)
        ok4, out4, rx4, crc4 = run_virtual_cpm_session(
            disk,
            dict(
                port="/dev/mock", target_drive="J:", files=[f1, f2, f3],
                force=True, crc32_helper=helper,
            ),
        )
        if (not ok4 or crc4 != []
                or rx4 != ["ALPHA.COM", "BETA.COM", "GAMMA.TXT"]
                or "Files Sent         : 3" not in out4
                or "[forced]" not in out4
                or "Files Not Sent     : 0" not in out4):
            print(f"[-] Step 4: --force failed. rx={rx4}, crc={crc4}\n"
                  f"Buffer: {repr(out4[-400:])}", flush=True)
            return False
        print("[+] Step 4: --force override bypassed CRC32 and sent all 3.",
              flush=True)

        # Step 4b: Verify abort on BDOS J1: != J0: and stuck J1> prompt
        ok_bd, out_bd, rx_bd, _ = run_virtual_cpm_session(
            dict(disk),
            dict(
                port="/dev/mock", target_drive="J:", files=[f1, f2, f3],
                force=False, crc32_helper=helper,
            ),
            force_reported_du="J1:",
        )
        if ok_bd or rx_bd != [] or "expected J0:" not in out_bd:
            print(f"[-] Step 4: BDOS user mismatch did not abort. "
                  f"ok={ok_bd} rx={rx_bd} Buffer: {repr(out_bd[-400:])}",
                  flush=True)
            return False

        ok_pr, out_pr, rx_pr, _ = run_virtual_cpm_session(
            dict(disk),
            dict(
                port="/dev/mock", target_drive="J:", files=[f1, f2, f3],
                force=False, crc32_helper=helper,
            ),
            stuck_prompt_user=1,
        )
        if ok_pr or rx_pr != [] or "reported J1>" not in out_pr:
            print(f"[-] Step 4: Stuck J1> prompt did not abort. "
                  f"ok={ok_pr} rx={rx_pr} Buffer: {repr(out_pr[-400:])}",
                  flush=True)
            return False
        print("[+] Step 4: Drive/user mismatch aborts (BDOS J1: & prompt J1>)"
              " verified with zero transfers.", flush=True)
        return True
    finally:
        shutil.rmtree(td, ignore_errors=True)


def find_tools_root():
    for cand in (
        os.path.abspath(os.path.join(REPO_ROOT, "..", "..", "tools")),
        os.path.abspath(os.path.join(REPO_ROOT, "..", "..", "..", "tools")),
        os.path.abspath(
            os.path.join(REPO_ROOT, "..", "screen_editor", "tools")
        ),
    ):
        if os.path.isdir(os.path.join(cand, "rc2014_emu")):
            return cand
    return os.path.join(REPO_ROOT, "tools")


def read_until(fd, marker, timeout=20.0, idle_timeout=None):
    buf = bytearray()
    t0 = time.monotonic()
    t_last = t0
    while time.monotonic() - t0 < timeout:
        if (idle_timeout is not None and
                time.monotonic() - t_last >= idle_timeout):
            break
        r, _, _ = select.select([fd], [], [], 0.15)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf.extend(chunk)
            t_last = time.monotonic()
            if marker in buf:
                break
    return bytes(buf)


def type_slow(fd, data, delay=0.015):
    for b in data:
        os.write(fd, bytes([b]))
        time.sleep(delay)


def test_crc32_com_romwbw_emu():
    """Steps 5-7: Run real CRC32.COM on unmodified RomWBW CP/M 2.2 emulator."""
    tools_root = find_tools_root()
    emu = os.path.join(tools_root, "rc2014_emu", "rc2014")
    rom = os.path.join(tools_root, "romwbw_src", "Binary", "RC2014_std.rom")
    golden = os.path.join(
        tools_root, "romwbw_src", "Binary", "hd1k_combo.img"
    )
    cpmcp = os.path.join(tools_root, "romwbw_src", "Tools", "Linux", "cpmcp")
    cpmrm = os.path.join(tools_root, "romwbw_src", "Tools", "Linux", "cpmrm")
    crc_com = os.path.join(REPO_ROOT, "CRC32.COM")

    img_dir = os.path.join(REPO_ROOT, "disks")
    os.makedirs(img_dir, exist_ok=True)
    img = os.path.join(img_dir, "hd1k_combo.img")
    if not os.path.isfile(img):
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)
    if os.path.getsize(img) < 64 * 1024 * 1024:
        os.truncate(img, 64 * 1024 * 1024)

    td = tempfile.mkdtemp(prefix="crc32_emu_")
    proc = None
    master = -1
    try:
        print("[*] Step 5: Injecting CRC32.COM and fixtures onto C:...",
              flush=True)
        test_blobs = {
            "SHORT.TXT": b"Hello CP/M!\r\n",
            "EXACT128.BIN": bytes((i & 0xFF) for i in range(128)),
            "EXACT1K.BIN": bytes(((i * 7 + 3) & 0xFF) for i in range(1024)),
            "MULTI.BIN": bytes(((i * 19 + 5) & 0xFF) for i in range(3000)),
            "NOEXT": b"Extensionless CP/M file!\r\n",
        }
        host_paths = {}
        fixtures = [(crc_com, "CRC32.COM")]
        for name, blob in test_blobs.items():
            p = os.path.join(td, name)
            with open(p, "wb") as fp:
                fp.write(blob)
            host_paths[name] = p
            fixtures.append((p, name))

        for src, dst in fixtures:
            subprocess.run(
                [cpmrm, "-f", "wbw_hd1k_0", img, f"5:{dst}"],
                capture_output=True, check=False,
            )
            rc = subprocess.run(
                [cpmcp, "-f", "wbw_hd1k_0", img, src, f"5:{dst}"],
                capture_output=True, text=True, check=False,
            )
            if rc.returncode != 0:
                print(f"[-] Step 5: cpmcp {dst} failed. "
                      f"Buffer: {repr(rc.stderr)}", flush=True)
                return False
        print("[+] Step 5: Injected CRC32.COM and 5 test fixtures onto C5:.",
              flush=True)

        print("[*] Step 6: Booting RomWBW CP/M 2.2 and running CRC32.COM...",
              flush=True)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)

        out = read_until(master, b"Boot [H=Help]:", timeout=25.0)
        if b"Boot [H=Help]:" not in out:
            print(f"[-] Step 6: Boot timeout. Buffer: {repr(out[-300:])}",
                  flush=True)
            return False
        time.sleep(0.2)
        type_slow(master, b"c\r")
        out = read_until(master, b"B>", timeout=20.0)
        if b"B>" not in out:
            print(f"[-] Step 6: CP/M prompt timeout. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False
        time.sleep(0.2)
        type_slow(master, b"c:\r")
        read_until(master, b"C>", timeout=12.0)
        type_slow(master, b"USER 5\r")
        read_until(master, b"C>", timeout=12.0)

        # 6a. Targeted multi-argument invocation on C5:
        type_slow(master, b"CRC32 SHORT.TXT EXACT128.BIN NOEXT\r")
        out_t = read_until(master, b"C>", timeout=25.0)
        ok_t, map_t, du_t = send_binaries.parse_crc32_output_du(
            out_t.decode("ascii", errors="replace")
        )
        if (not ok_t or du_t != "C5:"
                or set(map_t.keys()) != {"SHORT.TXT", "EXACT128.BIN", "NOEXT"}):
            print(f"[-] Step 6: Targeted CRC32 output invalid. "
                  f"Parsed={(ok_t, du_t, map_t)} "
                  f"Buffer: {repr(out_t[-400:])}", flush=True)
            return False
        for name in ("SHORT.TXT", "EXACT128.BIN", "NOEXT"):
            cands = send_binaries.compute_host_cpm_crcs(host_paths[name])
            if map_t[name] not in cands:
                print(f"[-] Step 6: CRC32 mismatch on {name}: "
                      f"cpm={map_t[name]} host={cands}", flush=True)
                return False
        print("[+] Step 6: Targeted CRC32.COM matched host IEEE CRC32 100%.",
              flush=True)

        print("[*] Step 7: Testing wildcard (*.BIN), full scan & missing...",
              flush=True)
        type_slow(master, b"CRC32 *.BIN\r")
        out_w = read_until(master, b"C>", timeout=25.0)
        ok_w, map_w = send_binaries.parse_crc32_output(
            out_w.decode("ascii", errors="replace")
        )
        for name in ("EXACT128.BIN", "EXACT1K.BIN", "MULTI.BIN"):
            if not ok_w or name not in map_w:
                print(f"[-] Step 7: Wildcard missing {name}. "
                      f"Buffer: {repr(out_w[-400:])}", flush=True)
                return False
            cands = send_binaries.compute_host_cpm_crcs(host_paths[name])
            if map_w[name] not in cands:
                print(f"[-] Step 7: Wildcard CRC mismatch on {name}: "
                      f"cpm={map_w[name]} host={cands}", flush=True)
                return False

        # Missing file must cleanly print CRC32_END 0 C5:
        type_slow(master, b"CRC32 NOSUCH.FIL\r")
        out_z = read_until(master, b"C>", timeout=15.0)
        ok_z, map_z, du_z = send_binaries.parse_crc32_output_du(
            out_z.decode("ascii", errors="replace")
        )
        if (not ok_z or map_z or du_z != "C5:"
                or b"CRC32_END 0 C5:" not in out_z):
            print(f"[-] Step 7: Missing file did not emit CRC32_END 0 C5:. "
                  f"Buffer: {repr(out_z[-300:])}", flush=True)
            return False

        # Bare CRC32 full-drive scan on C5: must hash all 6 injected files
        type_slow(master, b"CRC32\r")
        out_all = read_until(master, b"C>", timeout=45.0, idle_timeout=15.0)
        ok_a, map_a, du_a = send_binaries.parse_crc32_output_du(
            out_all.decode("ascii", errors="replace")
        )
        if (not ok_a or du_a != "C5:" or b"CRC32_END 6 C5:" not in out_all
                or "CRC32.COM" not in map_a or "MULTI.BIN" not in map_a):
            print(f"[-] Step 7: Full scan missing files. "
                  f"Parsed={(ok_a, len(map_a))} "
                  f"Buffer: {repr(out_all[-400:])}", flush=True)
            return False
        crc_cands = send_binaries.compute_host_cpm_crcs(crc_com)
        if map_a["CRC32.COM"] not in crc_cands:
            print(f"[-] Step 7: CRC32.COM self-hash mismatch: "
                  f"cpm={map_a['CRC32.COM']} host={crc_cands}", flush=True)
            return False
        print(f"[+] Step 7: Wildcard, empty match, and full-drive scan "
              f"({len(map_a)} files) verified on RomWBW.", flush=True)
        return True
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
        if master >= 0:
            try:
                os.close(master)
            except OSError:
                pass
        shutil.rmtree(td, ignore_errors=True)


def main():
    t0 = time.monotonic()
    if not test_crc_helpers():
        return 1
    if not test_pty_changed_only_and_force():
        return 1
    if not test_crc32_com_romwbw_emu():
        return 1
    elapsed = time.monotonic() - t0
    print(f"[+] All send_binaries CRC32 tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
