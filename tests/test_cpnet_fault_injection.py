#!/usr/bin/env python3
"""Headless Fault-Injection & Safety-Interlock Test Suite for CPNET.PRL.

Covers CPNET_PLUGIN_SPEC.md Section 8 Layer 2 without physical RC2014 hardware:
1. Corrupted HCS (header checksum) and CKS (body checksum) NAK retry recovery.
2. Dropped-byte / truncated-frame and silent-server bounded timeout recovery.
3. Third-party CP/NET 1.2 fallback (FNC 0x80 unsupported -> 0xFF) and binary
   verification of CPNET.PRL Guard 1 (BDOS FNC 12 BIT 1,H resident interlock).
4. Headless RomWBW emulator execution of SE.COM + DYNAMIC CPNET.PRL verifying
   Guard 2 / timeout modal refusal and zero Far RAM leak upon recovery.
"""

import collections
import hashlib
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_server import (
    ACK,
    ByteTransport,
    CpnetHostBdos,
    CpnetPacket,
    CpnetSerialServer,
    ENQ,
    FMT_REQUEST,
    FNC_EXT_PROBE,
    FNC_LOGIN,
    FNC_LOGOFF,
    FNC_OPEN_FILE,
    FNC_READ_SEQ,
    NAK,
    SOH,
    STX,
    encode_body,
    encode_header,
    filename_to_fcb_11,
    recv_packet,
    send_packet,
)


class _FaultyPipeEnd(ByteTransport):
    """In-memory byte transport with programmable byte corruption/drops."""

    def __init__(self, rx_q, tx_q, rx_cond, tx_cond):
        self._rx_q = rx_q
        self._tx_q = tx_q
        self._rx_cond = rx_cond
        self._tx_cond = tx_cond
        self.corrupt_next_soh = False
        self.corrupt_next_stx = False
        self.drop_after_n = None
        self._written = 0
        self.rx_naks = 0

    def write_all(self, data: bytes) -> None:
        buf = bytearray(data)
        if self.corrupt_next_soh and len(buf) >= 7 and buf[0] == SOH:
            buf[6] ^= 0x55  # Corrupt HCS
            self.corrupt_next_soh = False
        elif self.corrupt_next_stx and len(buf) >= 4 and buf[0] == STX:
            buf[-2] ^= 0xAA  # Corrupt CKS
            self.corrupt_next_stx = False

        if self.drop_after_n is not None:
            rem = max(0, self.drop_after_n - self._written)
            buf = buf[:rem]
            self._written += len(buf)

        if not buf:
            return
        with self._tx_cond:
            self._tx_q.extend(buf)
            self._tx_cond.notify_all()

    def read_exact(self, count: int, timeout: float) -> bytes:
        out = bytearray()
        deadline = time.monotonic() + timeout
        with self._rx_cond:
            while len(out) < count:
                while self._rx_q and len(out) < count:
                    b = self._rx_q.popleft()
                    if b == NAK:
                        self.rx_naks += 1
                    out.append(b)
                if len(out) >= count:
                    break
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                self._rx_cond.wait(rem)
        return bytes(out)

    def drain(self) -> None:
        with self._rx_cond:
            self._rx_q.clear()


def _make_faulty_pair():
    q_a, q_b = collections.deque(), collections.deque()
    c_a, c_b = threading.Condition(), threading.Condition()
    return (
        _FaultyPipeEnd(q_a, q_b, c_a, c_b),
        _FaultyPipeEnd(q_b, q_a, c_b, c_a),
    )


def step1_corrupted_hcs_and_cks_recovery() -> bool:
    print("[*] Step 1: Testing corrupted HCS and CKS NAK retry recovery...",
          flush=True)
    with tempfile.TemporaryDirectory(prefix="cpnet_fi_1_") as tmp:
        payload = b"FAULT_INJECT_SHA_CHECK_LINE\r\n" * 16
        exp_sha = hashlib.sha256(payload).hexdigest()
        with open(os.path.join(tmp, "TEST.TXT"), "wb") as fp:
            fp.write(payload)

        client, server_end = _make_faulty_pair()
        srv = CpnetSerialServer(root_dir=tmp, transport=server_end)
        srv.start()
        try:
            # Inject HCS corruption on LOGIN packet -> server NAKs -> retry OK
            client.corrupt_next_soh = True
            req_login = CpnetPacket(
                FMT_REQUEST, 0x00, 0xFF, FNC_LOGIN, b"PASSWORD"
            )
            if not send_packet(client, req_login, timeout=1.0, retries=4):
                print("[-] Step 1: LOGIN failed after HCS corruption.",
                      flush=True)
                return False
            resp = recv_packet(client, poll_timeout=1.0, byte_timeout=1.0)
            if not resp or resp.payload[0] != 0x00:
                print(f"[-] Step 1: Bad LOGIN resp. Buffer: {resp!r}",
                      flush=True)
                return False

            # Inject CKS corruption on OPEN packet -> server NAKs -> retry OK
            fcb = bytearray(36)
            fcb[1:12] = filename_to_fcb_11("TEST.TXT")
            client.corrupt_next_stx = True
            req_open = CpnetPacket(
                FMT_REQUEST, 0x00, 0xFF, FNC_OPEN_FILE, b"\x00" + bytes(fcb)
            )
            if not send_packet(client, req_open, timeout=1.0, retries=4):
                print("[-] Step 1: OPEN failed after CKS corruption.",
                      flush=True)
                return False
            resp_o = recv_packet(client, poll_timeout=1.0, byte_timeout=1.0)
            if not resp_o or resp_o.payload[0] != 0x00:
                print(f"[-] Step 1: Bad OPEN resp. Buffer: {resp_o!r}",
                      flush=True)
                return False

            if client.rx_naks < 2:
                print(f"[-] Step 1: Expected >= 2 NAKs, got {client.rx_naks}.",
                      flush=True)
                return False

            # Stream file and verify 100% SHA-256
            cur_fcb = bytearray(resp_o.payload[1:37])
            out_buf = bytearray()
            while True:
                req_r = CpnetPacket(
                    FMT_REQUEST, 0x00, 0xFF, FNC_READ_SEQ,
                    b"\x00" + bytes(cur_fcb),
                )
                if not send_packet(client, req_r, timeout=1.0):
                    print("[-] Step 1: READ_SEQ send failed.", flush=True)
                    return False
                resp_r = recv_packet(client, poll_timeout=1.0)
                if not resp_r or resp_r.payload[0] != 0x00:
                    break
                cur_fcb = bytearray(resp_r.payload[1:37])
                out_buf.extend(resp_r.payload[37:])

            got_sha = hashlib.sha256(bytes(out_buf).rstrip(b"\x1a")).hexdigest()
            if got_sha != exp_sha:
                print(f"[-] Step 1: SHA mismatch after NAK recovery "
                      f"(exp={exp_sha[:16]}, got={got_sha[:16]}).",
                      flush=True)
                return False
        finally:
            srv.stop()

    print(f"[+] Step 1: HCS & CKS fault injection recovered cleanly "
          f"({client.rx_naks} NAKs, 100% SHA-256).", flush=True)
    return True


def step2_dropped_bytes_and_silent_server() -> bool:
    print("[*] Step 2: Testing dropped-byte framing and silent-server "
          "bounded timeouts...", flush=True)
    # 2a: Silent server (no ACK to ENQ) -> bounded timeout returns False
    client, _silent = _make_faulty_pair()
    pkt = CpnetPacket(FMT_REQUEST, 0x00, 0xFF, FNC_LOGOFF, b"\x00")
    t0 = time.monotonic()
    ok = send_packet(client, pkt, timeout=0.05, retries=2)
    dt = time.monotonic() - t0
    if ok or dt > 1.0:
        print(f"[-] Step 2: Silent server failed bound check "
              f"(ok={ok}, dt={dt:.2f}s).", flush=True)
        return False

    # 2b: Truncated header (dropped bytes mid-frame) -> recv_packet emits NAK
    tx_end, rx_end = _make_faulty_pair()
    hdr = encode_header(pkt)
    body = encode_body(pkt.payload)
    # Send ENQ + partial 4-byte header (missing 3 bytes)
    def _send_truncated():
        tx_end.write_all(bytes([ENQ]))
        ack = tx_end.read_exact(1, 0.5)
        if ack == bytes([ACK]):
            tx_end.write_all(hdr[:4])
            _ = body  # Intentionally withheld

    th = threading.Thread(target=_send_truncated, daemon=True)
    th.start()
    got = recv_packet(rx_end, poll_timeout=0.3, byte_timeout=0.1)
    th.join(timeout=1.0)
    nak = tx_end.read_exact(1, 0.3)
    if got is not None or nak != bytes([NAK]):
        print(f"[-] Step 2: Truncated frame did not NAK cleanly "
              f"(got={got!r}, nak={nak!r}).", flush=True)
        return False

    print("[+] Step 2: Silent-server and truncated-frame timeouts verified.",
          flush=True)
    return True


def step3_third_party_fallback_and_interlock_audit() -> bool:
    print("[*] Step 3: Testing third-party CP/NET 1.2 fallback and "
          "CPNET.PRL Guard 1 binary audit...", flush=True)
    with tempfile.TemporaryDirectory(prefix="cpnet_fi_3_") as tmp:
        bdos = CpnetHostBdos(tmp)
        # Unknown FNC 0x99 must return 0xFF (same as third-party FNC 0x80)
        resp = bdos.handle_packet(
            CpnetPacket(FMT_REQUEST, 0x00, 0xFF, 0x99, b"\x00")
        )
        if resp.payload != b"\xff":
            print(f"[-] Step 3: Unknown FNC did not return 0xFF. "
                  f"Buffer: {resp.payload!r}", flush=True)
            return False

    prl_path = os.path.join(REPO_ROOT, "plugins", "CPNET.PRL")
    with open(prl_path, "rb") as fp:
        prl_bytes = fp.read()

    # Verify Guard 1 (LD C, 12 = 0E 0C; BIT 1, H = CB 4C) and refusal modal
    if b"\x0e\x0c" not in prl_bytes or b"\xcb\x4c" not in prl_bytes:
        print("[-] Step 3: Guard 1 BDOS 12 / BIT 1,H opcodes missing in "
              "CPNET.PRL.", flush=True)
        return False
    if b"CP/NET already resident" not in prl_bytes:
        print("[-] Step 3: Resident CP/NET refusal string missing in "
              "CPNET.PRL.", flush=True)
        return False
    if b"HBIOS Char Unit is not available" not in prl_bytes:
        print("[-] Step 3: Single-UART refusal string missing in CPNET.PRL.",
              flush=True)
        return False

    print("[+] Step 3: Third-party fallback and CPNET.PRL binary guards "
          "verified.", flush=True)
    return True


def _read_pty_until(fd: int, markers, timeout: float = 15.0) -> bytes:
    if isinstance(markers, (bytes, bytearray)):
        markers = [markers]
    buf = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rem = deadline - time.monotonic()
        r, _, _ = select.select([fd], [], [], min(0.2, max(0.01, rem)))
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            for m in markers:
                if m in buf:
                    return buf
    return buf


def _drain_pty(fd: int, idle_s: float = 0.25, max_s: float = 1.0) -> bytes:
    buf = b""
    deadline = time.monotonic() + max_s
    last_rx = time.monotonic()
    while time.monotonic() < deadline:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            last_rx = time.monotonic()
        elif time.monotonic() - last_rx >= idle_s:
            break
    return buf


def _extract_free_kb(buf: bytes):
    m = re.search(rb"Free:\s*(\d+)\s*KB", buf)
    return int(m.group(1)) if m else None


def step4_emulator_single_uart_refusal() -> bool:
    print("[*] Step 4: Testing CPNET.PRL Guard 2 / timeout refusal on "
          "headless RomWBW emulator...", flush=True)
    workspace_root = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
    if not os.path.isdir(os.path.join(workspace_root, "tools")):
        workspace_root = os.path.abspath(
            os.path.join(REPO_ROOT, "..", "screen_editor")
        )
    img_dir = os.path.join(REPO_ROOT, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    golden_img = os.path.join(
        workspace_root, "tools", "romwbw_src", "Binary", "hd1k_combo.img"
    )
    emu_bin = os.path.join(workspace_root, "tools", "rc2014_emu", "rc2014")
    rom_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Binary", "RC2014_std.rom"
    )
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )

    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmpdir = tempfile.mkdtemp(prefix="se_cpnet_fi_")
    try:
        cfg_path = os.path.join(tmpdir, "PLUGIN.CFG")
        cfg_data = (
            b"SLOT0=CPNET.PRL,DYNAMIC\r\n"
            b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
            b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
        )
        cfg_data += b"\x1a" * (256 - len(cfg_data))
        with open(cfg_path, "wb") as fp:
            fp.write(cfg_data)

        for src, dst in (
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "CPNET.PRL"), "CPNET.PRL"),
            (cfg_path, "PLUGIN.CFG"),
        ):
            subprocess.run(
                [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{dst}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            res = subprocess.run(
                [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, src, f"0:{dst}"],
                capture_output=True,
            )
            if res.returncode != 0:
                print(f"[-] Step 4: cpmcp failed for {dst}.", flush=True)
                return False

        master, slave = os.openpty()
        tty.setraw(slave)
        os.set_blocking(master, False)
        proc = subprocess.Popen(
            [emu_bin, "-b", "-r", rom_bin, "-1", "-S", img_file],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            out = _read_pty_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out:
                print(f"[-] Step 4: Boot prompt timeout. "
                      f"Buffer: {repr(out[-250:])}", flush=True)
                return False
            time.sleep(0.3)
            os.write(master, b"c\r")
            out_b = _read_pty_until(master, b"B>", timeout=20.0)
            if b"B>" not in out_b:
                print(f"[-] Step 4: CP/M B> prompt timeout. "
                      f"Buffer: {repr(out_b[-250:])}", flush=True)
                return False
            time.sleep(0.3)
            os.write(master, b"c:\r")
            out_c = _read_pty_until(master, b"C>", timeout=12.0)
            if b"C>" not in out_c:
                print(f"[-] Step 4: Drive C> prompt timeout. "
                      f"Buffer: {repr(out_c[-250:])}", flush=True)
                return False
            time.sleep(0.3)
            _drain_pty(master, 0.15, 0.4)

            os.write(master, b"SE\r")
            out_sp = _read_pty_until(master, b"Free:", timeout=20.0)
            out_sp += _drain_pty(master, 0.25, 0.6)
            base_kb = _extract_free_kb(out_sp)
            if base_kb is None:
                print(f"[-] Step 4: Splash Free KB missing. "
                      f"Buffer: {repr(out_sp[-250:])}", flush=True)
                return False

            os.write(master, b"e")
            _read_pty_until(master, b"^K:", timeout=10.0)
            _drain_pty(master, 0.15, 0.4)

            # Ctrl+P -> CPNET -> Enter (single-UART ROM triggers Guard 2)
            os.write(master, b"\x10")
            _read_pty_until(master, b"CPNET", timeout=10.0)
            _drain_pty(master, 0.15, 0.3)
            os.write(master, b"\r")
            out_mod = _read_pty_until(
                master,
                [b"not available", b"unreachable"],
                timeout=20.0,
            )
            if (b"not available" not in out_mod
                    and b"unreachable" not in out_mod):
                print(f"[-] Step 4: Refusal/timeout modal missing. "
                      f"Buffer: {repr(out_mod[-300:])}", flush=True)
                return False
            reason = (
                "Guard 2 single-UART refusal"
                if b"not available" in out_mod
                else "timeout refusal"
            )
            _drain_pty(master, 0.15, 0.3)
            os.write(master, b"\r")
            out_rec = _read_pty_until(master, b"^K:", timeout=10.0)
            if b"^K:" not in out_rec:
                print(f"[-] Step 4: Failed returning to editor. "
                      f"Buffer: {repr(out_rec[-250:])}", flush=True)
                return False
            _drain_pty(master, 0.15, 0.3)

            # Verify DYNAMIC Far RAM reclaimed via Ctrl+O Free KB
            os.write(master, b"\x0f")
            out_fo = _read_pty_until(master, b"Free:", timeout=10.0)
            out_fo += _drain_pty(master, 0.2, 0.5)
            post_kb = _extract_free_kb(out_fo)
            if post_kb is None or post_kb < base_kb - 1:
                print(f"[-] Step 4: Far RAM leaked "
                      f"(base={base_kb} KB, post={post_kb} KB).", flush=True)
                return False

            print(f"[+] Step 4: Headless emulator {reason} passed cleanly "
                  f"(Free: {post_kb}/{base_kb} KB).", flush=True)
            return True
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                proc.kill()
            os.close(master)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def main() -> int:
    t0 = time.monotonic()
    for fn in (
        step1_corrupted_hcs_and_cks_recovery,
        step2_dropped_bytes_and_silent_server,
        step3_third_party_fallback_and_interlock_audit,
        step4_emulator_single_uart_refusal,
    ):
        if not fn():
            return 1
    elapsed = time.monotonic() - t0
    print(f"[+] All CPNET.PRL Fault-Injection tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
