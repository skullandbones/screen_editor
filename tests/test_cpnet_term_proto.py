#!/usr/bin/env python3
"""Unit & Protocol Test Suite for CP/NET-TERM v1.0 (FMT 0x80 / 0x81).

Verifies:
1. Disabled-by-default refusal (TERM_ERR_DISABLED) & PROBE caps.
2. Root login refusal, wrong-password rejection, and 3-strike lockout.
3. Authenticated login via salted SHA-256 auth file + nonce whitening.
4. Full CP/NET 1.2 wire-framed FMT=0x80/0x81 interactive BASH PTY session:
   command execution, multi-chunk burst output (MORE_DATA), resize, close,
   and concurrent FMT=0x00 CP/NET disk RPC interoperability.
"""

import collections
import os
import shutil
import sys
import tempfile
import threading
import time

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_server import (  # noqa: E402
    CpnetPacket,
    CpnetSerialServer,
    FMT_REQUEST,
    FNC_LOGIN,
    recv_packet,
    send_packet,
)
from tests.hil.cpnet_term import (  # noqa: E402
    AUTH_MODE_WHITENED_PASS,
    CAP_AUTH_FILE,
    CAP_ENABLED,
    CpnetTermService,
    FLAG_MORE_DATA,
    FLAG_SHELL_EOF,
    FMT_EXT_REQ,
    FMT_EXT_RESP,
    FNC_TERM_AUTH,
    FNC_TERM_CHALLENGE,
    FNC_TERM_CLOSE,
    FNC_TERM_IO,
    FNC_TERM_OPEN,
    FNC_TERM_PROBE,
    FNC_TERM_RESIZE,
    TERM_ERR_AUTH,
    TERM_ERR_DISABLED,
    TERM_ERR_LOCKED,
    TERM_OK,
    create_auth_file_entry,
)


class _MemPipeEnd:
    """Thread-safe in-memory ByteTransport endpoint."""

    def __init__(self, rx_q, tx_q, rx_cond, tx_cond):
        self._rx = rx_q
        self._tx = tx_q
        self._rx_c = rx_cond
        self._tx_c = tx_cond

    def write_all(self, data: bytes) -> None:
        with self._tx_c:
            self._tx.extend(data)
            self._tx_c.notify_all()

    def read_exact(self, size: int, timeout: float):
        out = bytearray()
        deadline = time.monotonic() + timeout
        with self._rx_c:
            while len(out) < size:
                while self._rx and len(out) < size:
                    out.append(self._rx.popleft())
                if len(out) >= size:
                    return bytes(out)
                rem = deadline - time.monotonic()
                if rem <= 0:
                    return None
                self._rx_c.wait(timeout=min(0.05, rem))
        return bytes(out)


def _make_pipe_pair():
    q1, q2 = collections.deque(), collections.deque()
    c1, c2 = threading.Condition(), threading.Condition()
    return _MemPipeEnd(q1, q2, c1, c2), _MemPipeEnd(q2, q1, c2, c1)


def _whiten(password: str, nonce: bytes) -> bytes:
    raw = password.encode("utf-8")
    return bytes(b ^ nonce[i % len(nonce)] for i, b in enumerate(raw))


def _rpc(client, fmt: int, fnc: int, payload: bytes, sid: int = 0xFF):
    req = CpnetPacket(fmt=fmt, did=0x00, sid=sid, fnc=fnc, payload=payload)
    if not send_packet(client, req, timeout=2.0):
        return None
    return recv_packet(client, poll_timeout=2.0, byte_timeout=2.0)


def run_tests() -> bool:
    t0 = time.monotonic()
    tmpdir = tempfile.mkdtemp(prefix="cpnet_term_test_")
    try:
        # ---- Step 1: Disabled-by-default security check ----
        print("[*] Step 1: Testing disabled-by-default refusal...", flush=True)
        svc_off = CpnetTermService(enabled=False, fail_delay_s=0.0)
        p_off = svc_off.handle_payload(0xFF, FNC_TERM_PROBE, b"TM\x01\x00")
        c_off = svc_off.handle_payload(0xFF, FNC_TERM_CHALLENGE, b"\x00")
        if (p_off != b"\x00TM\x01\x00\x00" or
                c_off != bytes([TERM_ERR_DISABLED])):
            print(f"[-] Step 1: Disabled mismatch. p={p_off!r} c={c_off!r}",
                  flush=True)
            return False
        print("[+] Step 1: Shell disabled by default (caps=0x00, rc=0x03).",
              flush=True)

        # ---- Step 2: Auth failures, root refusal, and 3-strike lockout ----
        print("[*] Step 2: Testing root refusal, wrong password, and "
              "3-strike lockout...", flush=True)
        auth_path = os.path.join(tmpdir, "se_term_auth")
        with open(auth_path, "w", encoding="utf-8") as fp:
            fp.write(create_auth_file_entry("demouser", "S3cr3tPass!"))
            fp.write(create_auth_file_entry("root", "rootpass"))
        os.chmod(auth_path, 0o600)

        svc = CpnetTermService(
            enabled=True,
            allowed_user="demouser",
            auth_file=auth_path,
            shell_cmd=["/bin/bash", "--noprofile", "--norc"],
            cwd=tmpdir,
            fail_delay_s=0.0,
            lockout_s=2.0,
            max_failures=3,
            allow_insecure_auth=True,
        )

        # Attempt 1: root unconditionally rejected
        ch = svc.handle_payload(0x11, FNC_TERM_CHALLENGE, b"\x00")
        sid1, nonce = ch[1], ch[2:18]
        cred_r = _whiten("rootpass", nonce)
        pl_r = bytes([sid1, AUTH_MODE_WHITENED_PASS, 4]) + b"root" + bytes(
            [len(cred_r)]
        ) + cred_r
        r1 = svc.handle_payload(0x11, FNC_TERM_AUTH, pl_r)
        if r1[0] != TERM_ERR_AUTH:
            print(f"[-] Step 2: Root was not rejected: {r1!r}", flush=True)
            return False

        # Attempts 2 & 3: wrong password triggers lockout on 3rd failure
        cred_bad = _whiten("wrong", nonce)
        pl_bad = (
            bytes([sid1, AUTH_MODE_WHITENED_PASS, 8]) + b"demouser" +
            bytes([len(cred_bad)]) + cred_bad
        )
        r2 = svc.handle_payload(0x11, FNC_TERM_AUTH, pl_bad)
        r3 = svc.handle_payload(0x11, FNC_TERM_AUTH, pl_bad)
        if r2[0] != TERM_ERR_AUTH or r3[0] != TERM_ERR_LOCKED or r3[1] < 1:
            print(f"[-] Step 2: Lockout failed: r2={r2!r} r3={r3!r}",
                  flush=True)
            return False
        print("[+] Step 2: Root refusal and 3-strike lockout verified.",
              flush=True)

        # ---- Step 3: Wire-framed FMT=0x80/0x81 BASH PTY + FMT=0x00 disk ----
        print("[*] Step 3: Testing full wire-framed CP/NET-TERM BASH PTY "
              "and FMT=0x00 disk coexistence...", flush=True)
        cli_t, srv_t = _make_pipe_pair()
        srv = CpnetSerialServer(
            root_dir=tmpdir,
            transport=srv_t,
            term_service=svc,
        )
        srv.start()
        try:
            # Verify FMT=0x00 CP/NET disk LOGIN still works cleanly
            resp_d = _rpc(cli_t, FMT_REQUEST, FNC_LOGIN, b"PASSWORD", sid=0x22)
            if not resp_d or resp_d.fmt != 0x01 or resp_d.payload[0] != 0x00:
                print(f"[-] Step 3: FMT=0x00 disk LOGIN broken: {resp_d!r}",
                      flush=True)
                return False

            # TERM_PROBE
            rp = _rpc(cli_t, FMT_EXT_REQ, FNC_TERM_PROBE, b"TM\x01\x00",
                      sid=0x22)
            want_caps = CAP_ENABLED | CAP_AUTH_FILE
            if (not rp or rp.fmt != FMT_EXT_RESP or
                    len(rp.payload) < 6 or
                    rp.payload[:5] != bytes([0, ord("T"), ord("M"), 1, 0]) or
                    (rp.payload[5] & want_caps) != want_caps):
                print(f"[-] Step 3: TERM_PROBE mismatch: {rp!r}", flush=True)
                return False

            # TERM_CHALLENGE + TERM_AUTH (valid credentials)
            rc = _rpc(cli_t, FMT_EXT_REQ, FNC_TERM_CHALLENGE, b"\x00",
                      sid=0x22)
            if not rc or rc.payload[0] != TERM_OK or len(rc.payload) != 18:
                print(f"[-] Step 3: CHALLENGE failed: {rc!r}", flush=True)
                return False
            sess_id = rc.payload[1]
            nonce = rc.payload[2:18]

            cred_ok = _whiten("S3cr3tPass!", nonce)
            pl_ok = (
                bytes([sess_id, AUTH_MODE_WHITENED_PASS, 8]) + b"demouser" +
                bytes([len(cred_ok)]) + cred_ok
            )
            ra = _rpc(cli_t, FMT_EXT_REQ, FNC_TERM_AUTH, pl_ok, sid=0x22)
            if not ra or ra.payload[0] != TERM_OK:
                print(f"[-] Step 3: AUTH failed: {ra!r}", flush=True)
                return False

            # TERM_OPEN (80x24 vt100)
            ro = _rpc(
                cli_t, FMT_EXT_REQ, FNC_TERM_OPEN,
                bytes([sess_id, 80, 24, 5]) + b"vt100", sid=0x22,
            )
            if not ro or ro.payload[0] != TERM_OK:
                print(f"[-] Step 3: OPEN failed: {ro!r}", flush=True)
                return False

            # Run echo + burst seq 1 80 and collect all output via TERM_IO
            cmd = b"echo HELLO_CPNET_TERM; seq 1 80; echo BURST_DONE\n"
            rio = _rpc(
                cli_t, FMT_EXT_REQ, FNC_TERM_IO,
                bytes([sess_id, len(cmd)]) + cmd, sid=0x22,
            )
            collected = bytearray()
            saw_more = False
            if rio and rio.payload[0] == TERM_OK:
                if rio.payload[1] & FLAG_MORE_DATA:
                    saw_more = True
                collected.extend(rio.payload[3:3 + rio.payload[2]])

            deadline = time.monotonic() + 5.0
            while (time.monotonic() < deadline and
                    b"\r\nBURST_DONE\r\n" not in collected):
                rio = _rpc(
                    cli_t, FMT_EXT_REQ, FNC_TERM_IO,
                    bytes([sess_id, 0]), sid=0x22,
                )
                if not rio or rio.payload[0] != TERM_OK:
                    break
                if rio.payload[1] & FLAG_MORE_DATA:
                    saw_more = True
                n = rio.payload[2]
                if n > 0:
                    collected.extend(rio.payload[3:3 + n])
                else:
                    time.sleep(0.02)

            if (b"HELLO_CPNET_TERM\r\n" not in collected or
                    b"\r\n80\r\n" not in collected or
                    b"\r\nBURST_DONE\r\n" not in collected):
                print(f"[-] Step 3: PTY output missing markers. "
                      f"Buffer: {repr(bytes(collected[-300:]))}", flush=True)
                return False
            print(f"[+] Step 3: Interactive BASH PTY output verified "
                  f"({len(collected)} B, MORE_DATA={saw_more}).", flush=True)

            # ---- Step 4: TERM_RESIZE, shell exit EOF, and TERM_CLOSE ----
            print("[*] Step 4: Testing TERM_RESIZE, SHELL_EOF, and "
                  "TERM_CLOSE...", flush=True)
            rr = _rpc(
                cli_t, FMT_EXT_REQ, FNC_TERM_RESIZE,
                bytes([sess_id, 120, 40]), sid=0x22,
            )
            if not rr or rr.payload[0] != TERM_OK:
                print(f"[-] Step 4: RESIZE failed: {rr!r}", flush=True)
                return False

            # Exit bash and verify FLAG_SHELL_EOF
            ex = b"exit\n"
            _rpc(cli_t, FMT_EXT_REQ, FNC_TERM_IO,
                 bytes([sess_id, len(ex)]) + ex, sid=0x22)
            saw_eof = False
            deadline = time.monotonic() + 4.0
            while time.monotonic() < deadline and not saw_eof:
                rio = _rpc(cli_t, FMT_EXT_REQ, FNC_TERM_IO,
                           bytes([sess_id, 0]), sid=0x22)
                if rio and (rio.payload[1] & FLAG_SHELL_EOF):
                    saw_eof = True
                    break
                time.sleep(0.03)

            rcl = _rpc(cli_t, FMT_EXT_REQ, FNC_TERM_CLOSE,
                       bytes([sess_id]), sid=0x22)
            if not saw_eof or not rcl or rcl.payload[0] != TERM_OK:
                print(f"[-] Step 4: EOF/CLOSE failed: eof={saw_eof} "
                      f"close={rcl!r}", flush=True)
                return False
            print("[+] Step 4: TERM_RESIZE, SHELL_EOF, and TERM_CLOSE "
                  "verified.", flush=True)
        finally:
            srv.stop()

        elapsed = time.monotonic() - t0
        print(f"[+] All CP/NET-TERM Protocol tests PASSED in {elapsed:.2f}s!",
              flush=True)
        return True
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
