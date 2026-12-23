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
    FLAG_RX_RLE,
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
    MAX_RX_HBIOS,
    OPEN_FLAG_FAST_IO,
    OPEN_FLAG_RLE,
    RLE_ESC,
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
            hist_file=os.path.join(tmpdir, "proto_term.hist"),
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

            # ---- Step 5: Real Linux vi Home/End key test (TERM=xterm) ----
            if shutil.which("vi"):
                print("[*] Step 5: Testing Linux vi Home/End/Arrow keys under "
                      "TERM=xterm...", flush=True)
                vi_file = os.path.join(tmpdir, "vi_keys.txt")
                with open(vi_file, "w", encoding="utf-8") as fp:
                    fp.write("MIDDLE_TEXT\n")

                rc2 = _rpc(cli_t, FMT_EXT_REQ, FNC_TERM_CHALLENGE, b"\x00",
                           sid=0x23)
                sess2 = rc2.payload[1]
                nonce2 = rc2.payload[2:18]
                cred2 = _whiten("S3cr3tPass!", nonce2)
                pl2 = (
                    bytes([sess2, AUTH_MODE_WHITENED_PASS, 8]) + b"demouser" +
                    bytes([len(cred2)]) + cred2
                )
                ra2 = _rpc(cli_t, FMT_EXT_REQ, FNC_TERM_AUTH, pl2, sid=0x23)
                ro2 = _rpc(
                    cli_t, FMT_EXT_REQ, FNC_TERM_OPEN,
                    bytes([sess2, 80, 24, 5]) + b"xterm", sid=0x23,
                )
                if (not ra2 or ra2.payload[0] != TERM_OK or
                        not ro2 or ro2.payload[0] != TERM_OK):
                    print("[-] Step 5: xterm session setup failed.",
                          flush=True)
                    return False

                def _term_tx(data: bytes) -> None:
                    _rpc(cli_t, FMT_EXT_REQ, FNC_TERM_IO,
                         bytes([sess2, len(data)]) + data, sid=0x23)

                def _term_wait(marker: bytes, timeout: float = 5.0) -> bytes:
                    buf = bytearray()
                    dl = time.monotonic() + timeout
                    while time.monotonic() < dl:
                        r = _rpc(cli_t, FMT_EXT_REQ, FNC_TERM_IO,
                                 bytes([sess2, 0]), sid=0x23)
                        if r and r.payload[0] == TERM_OK and r.payload[2] > 0:
                            buf.extend(r.payload[3:3 + r.payload[2]])
                            if marker in buf:
                                return bytes(buf)
                        else:
                            time.sleep(0.02)
                    return bytes(buf)

                # Launch vi -u NONE -N on vi_file
                launch = f"vi -u NONE -N {vi_file}; echo VI_DONE\n".encode()
                _term_tx(launch)
                out_vi = _term_wait(b"MIDDLE_TEXT", timeout=5.0)
                if b"MIDDLE_TEXT" not in out_vi:
                    print(f"[-] Step 5: vi failed to open file. "
                          f"Buffer: {repr(out_vi[-300:])}", flush=True)
                    return False

                # Insert mode -> right x3 -> Home (\x1bOH) -> "START_" ->
                # End (\x1bOF) -> "_END" -> ESC -> :wq
                _term_tx(b"i")
                time.sleep(0.08)
                _term_tx(b"\x1bOC")
                _term_tx(b"\x1bOC")
                _term_tx(b"\x1bOC")
                time.sleep(0.08)
                _term_tx(b"\x1bOH")
                time.sleep(0.08)
                _term_tx(b"START_")
                time.sleep(0.08)
                _term_tx(b"\x1bOF")
                time.sleep(0.08)
                _term_tx(b"_END")
                time.sleep(0.08)
                _term_tx(b"\x1b")
                time.sleep(0.15)
                _term_tx(b":wq\r")
                out_done = _term_wait(b"VI_DONE", timeout=5.0)
                _rpc(cli_t, FMT_EXT_REQ, FNC_TERM_CLOSE,
                     bytes([sess2]), sid=0x23)

                with open(vi_file, "r", encoding="utf-8") as fp:
                    got_txt = fp.read()
                if b"VI_DONE" not in out_done or got_txt != (
                    "START_MIDDLE_TEXT_END\n"
                ):
                    print(f"[-] Step 5: vi Home/End corrupted file: "
                          f"got={got_txt!r} out={repr(out_done[-200:])}",
                          flush=True)
                    return False
                print("[+] Step 5: Real Linux vi Home/End/Arrow edit "
                      "verified ('START_MIDDLE_TEXT_END').", flush=True)
        finally:
            srv.stop()

        print("[*] Step 6: Verifying lossless RLE, 224B RX, and strict "
              "encrypted-login gate for Fast Plain I/O...", flush=True)
        strict_svc = CpnetTermService(
            enabled=True,
            allowed_user="demouser",
            auth_verifier=lambda u, p: u == "demouser" and p == "pass123",
            shell_cmd=["/bin/bash", "--noprofile", "--norc"],
            cwd=tmpdir,
            fail_delay_s=0.0,
            allow_insecure_auth=False,
            hist_file=os.path.join(tmpdir, "strict_term.hist"),
        )
        r_noenc = strict_svc.handle_payload(
            0x33, FNC_TERM_OPEN,
            bytes([1, 120, 40, 5]) + b"xterm"
            + bytes([OPEN_FLAG_RLE | OPEN_FLAG_FAST_IO, MAX_RX_HBIOS]),
            encrypted=False,
        )
        if r_noenc != bytes([TERM_ERR_AUTH]):
            print(f"[-] Step 6: Plaintext TERM_OPEN not rejected! "
                  f"Buffer: {repr(r_noenc)}", flush=True)
            return False

        from tests.hil.cpnet_term import _TermSession
        sess_rle = _TermSession(
            sid=0x33, session_id=7, nonce=b"\x00" * 16,
            authenticated=True, username="demouser",
            rle_enabled=True, max_rx_chunk=MAX_RX_HBIOS,
        )
        vi_raw = (
            b"".join(b"~" + b" " * 119 + b"\r\n" for _ in range(12))
            + b"FF:\xff\xff\xff\xff\xff:END"
        )
        sess_rle.rx_buf.extend(vi_raw)
        dec = bytearray()
        pkts = 0
        while True:
            wire, more, is_rle = sess_rle.read_chunk_rle(MAX_RX_HBIOS)
            pkts += 1
            if not is_rle:
                dec.extend(wire)
            else:
                i = 0
                while i < len(wire):
                    if wire[i] == RLE_ESC:
                        dec.extend(bytes([wire[i + 2]]) * wire[i + 1])
                        i += 3
                    else:
                        dec.append(wire[i])
                        i += 1
            if not more:
                break
        if bytes(dec) != vi_raw or pkts > 2:
            print(f"[-] Step 6: RLE decode mismatch or poor ratio "
                  f"(pkts={pkts}, got={len(dec)}B vs {len(vi_raw)}B).",
                  flush=True)
            return False

        strict_svc._sessions[0x33] = sess_rle
        r_enc_open = strict_svc.handle_payload(
            0x33, FNC_TERM_OPEN,
            bytes([7, 80, 24, 5]) + b"xterm"
            + bytes([OPEN_FLAG_RLE | OPEN_FLAG_FAST_IO, MAX_RX_HBIOS]),
            encrypted=True,
        )
        if r_enc_open != bytes([TERM_OK]) or not sess_rle.fast_plain_io:
            print(f"[-] Step 6: Encrypted OPEN failed to enable Fast I/O! "
                  f"Buffer: {repr(r_enc_open)}", flush=True)
            return False
        r_bad_sid = strict_svc.handle_payload(
            0x33, FNC_TERM_IO, bytes([99, 0]), encrypted=False
        )
        if r_bad_sid != bytes([TERM_ERR_AUTH]):
            print(f"[-] Step 6: Wrong sess_id accepted on Fast Plain I/O! "
                  f"Buffer: {repr(r_bad_sid)}", flush=True)
            return False
        r_fast_io = strict_svc.handle_payload(
            0x33, FNC_TERM_IO, bytes([7, 0]), encrypted=False
        )
        if not r_fast_io or r_fast_io[0] != TERM_OK:
            print(f"[-] Step 6: Authorized Fast Plain TERM_IO failed! "
                  f"Buffer: {repr(r_fast_io)}", flush=True)
            return False
        strict_svc.handle_payload(
            0x33, FNC_TERM_CLOSE, bytes([7]), encrypted=False
        )
        print(f"[+] Step 6: Lossless RLE ({len(vi_raw)}B -> {pkts} pkt), "
              "224B RX, and Fast Plain I/O auth gate verified.", flush=True)

        print("[*] Step 7: Verifying lossless PTY backpressure (>64KB burst "
              "exceeding 32KB ring buffer)...", flush=True)
        sess_bp = _TermSession(
            sid=0x34, session_id=8, nonce=b"\x00" * 16,
            authenticated=True, username="demouser",
            rle_enabled=True, max_rx_chunk=MAX_RX_HBIOS,
        )
        if not sess_bp.start_pty(
            80, 24, "xterm",
            shell_cmd=["/bin/bash", "--noprofile", "--norc"],
            cwd=tmpdir,
            hist_file=os.path.join(tmpdir, "bp_term.hist"),
        ):
            print("[-] Step 7: Failed to start PTY for backpressure test.",
                  flush=True)
            return False
        try:
            cmd_bp = (
                b"seq -f 'LINE_%05.0f_PAYLOAD_0123456789ABCDEF' 1 1800;"
                b" echo BACKPRESSURE_''PROMPT_OK\n"
            )
            sess_bp.write_input(cmd_bp)
            # Let producer fill 32KB rx_buf and block on kernel PTY write()
            time.sleep(0.4)
            got_bp = bytearray()
            dl_bp = time.monotonic() + 10.0
            while time.monotonic() < dl_bp:
                chunk, more = sess_bp.read_chunk(MAX_RX_HBIOS)
                if chunk:
                    got_bp.extend(chunk)
                    if b"BACKPRESSURE_PROMPT_OK" in got_bp:
                        break
                elif not more:
                    time.sleep(0.01)
            if (b"LINE_00001_PAYLOAD_0123456789ABCDEF" not in got_bp
                    or b"LINE_01800_PAYLOAD_0123456789ABCDEF" not in got_bp
                    or b"BACKPRESSURE_PROMPT_OK" not in got_bp):
                print(f"[-] Step 7: PTY backpressure dropped output! "
                      f"rx={len(got_bp)}B tail={repr(bytes(got_bp[-250:]))}",
                      flush=True)
                return False
        finally:
            sess_bp.close_pty()
        print(f"[+] Step 7: Lossless PTY backpressure verified "
              f"({len(got_bp)}B delivered, zero dropped tail).", flush=True)

        print("[*] Step 8: Verifying instant Ctrl+C abort and stale 32KB "
              "RX backlog flush during `cat`...", flush=True)
        big_cat = os.path.join(tmpdir, "big_cat.txt")
        with open(big_cat, "wb") as fp:
            for idx in range(1, 3001):
                fp.write(f"CATL_{idx:04d}_{'Z' * 60}\n".encode("ascii"))
        sess_cc = _TermSession(
            sid=0x35, session_id=9, nonce=b"\x00" * 16,
            authenticated=True, username="demouser",
            rle_enabled=True, max_rx_chunk=MAX_RX_HBIOS,
        )
        if not sess_cc.start_pty(
            80, 24, "xterm",
            shell_cmd=["/bin/bash", "--noprofile", "--norc"],
            cwd=tmpdir,
            hist_file=os.path.join(tmpdir, "cc_term.hist"),
        ):
            print("[-] Step 8: Failed to start PTY for Ctrl+C test.",
                  flush=True)
            return False
        try:
            sess_cc.write_input(
                f"cat {big_cat}; echo CAT_REACHED_EOF\n".encode("ascii")
            )
            # Wait until 32KB rx_buf fills completely under backpressure
            dl_fill = time.monotonic() + 5.0
            while time.monotonic() < dl_fill:
                with sess_cc.rx_lock:
                    if len(sess_cc.rx_buf) >= 32000:
                        break
                time.sleep(0.02)
            with sess_cc.rx_lock:
                q_pre = len(sess_cc.rx_buf)
            if q_pre < 16000:
                print(f"[-] Step 8: Expected full rx_buf before Ctrl+C, "
                      f"got {q_pre}B.", flush=True)
                return False

            sess_cc.write_input(b"\x03")
            sess_cc.wait_for_output(max_wait_s=0.5)
            time.sleep(0.15)
            sess_cc.write_input(b"echo AFTER_CTRLC_''OK\n")
            got_cc = bytearray()
            dl_cc = time.monotonic() + 5.0
            while time.monotonic() < dl_cc:
                chunk, more = sess_cc.read_chunk(MAX_RX_HBIOS)
                if chunk:
                    got_cc.extend(chunk)
                    if b"AFTER_CTRLC_OK" in got_cc:
                        break
                elif not more:
                    time.sleep(0.01)
            if (b"AFTER_CTRLC_OK" not in got_cc
                    or b"CAT_REACHED_EOF" in got_cc
                    or b"CATL_3000_" in got_cc
                    or len(got_cc) > 8192):
                print(f"[-] Step 8: Ctrl+C did not flush stale rx_buf or "
                      f"abort cat! pre={q_pre}B post={len(got_cc)}B "
                      f"tail={repr(bytes(got_cc[-250:]))}", flush=True)
                return False
        finally:
            sess_cc.close_pty()
        print(f"[+] Step 8: Instant Ctrl+C abort verified (flushed {q_pre}B "
              f"backlog; post-Ctrl+C output={len(got_cc)}B).", flush=True)

        print("[*] Step 9: Verifying isolated TERM.PRL HISTFILE leaves host "
              "~/.bash_history untouched...", flush=True)
        fake_home = os.path.join(tmpdir, "fake_home")
        os.makedirs(fake_home, exist_ok=True)
        host_hist = os.path.join(fake_home, ".bash_history")
        seed_hist = "./bridgeSC131.sh --enable-shell\n"
        with open(host_hist, "w", encoding="utf-8") as fp:
            fp.write(seed_hist)
        exp_term_hist = os.path.join(fake_home, ".cpnet_term_history")
        custom_hist = os.path.join(fake_home, "custom_term.hist")

        old_home = os.environ.get("HOME")
        os.environ["HOME"] = fake_home
        try:
            sess_hf = _TermSession(
                sid=0x36, session_id=10, nonce=b"\x00" * 16,
                authenticated=True, username="demouser",
                rle_enabled=True, max_rx_chunk=MAX_RX_HBIOS,
            )
            if not sess_hf.start_pty(
                80, 24, "xterm",
                shell_cmd=["/bin/bash", "--noprofile", "--norc", "-i"],
                cwd=fake_home,
            ):
                print("[-] Step 9: Failed to start default HISTFILE PTY.",
                      flush=True)
                return False
            try:
                sess_hf.write_input(
                    b'echo "HF=${HISTFILE}|CT=${CPNET_TERM}"\n'
                    b"echo TERM_ISO_''MARKER\n"
                    b"exit\n"
                )
                got_hf = bytearray()
                dl_hf = time.monotonic() + 5.0
                while time.monotonic() < dl_hf:
                    chunk, more = sess_hf.read_chunk(MAX_RX_HBIOS)
                    if chunk:
                        got_hf.extend(chunk)
                    elif sess_hf.eof:
                        break
                    elif not more:
                        time.sleep(0.02)
            finally:
                sess_hf.close_pty()

            exp_line = f"HF={exp_term_hist}|CT=1".encode("utf-8")
            with open(host_hist, "r", encoding="utf-8") as fp:
                host_after = fp.read()
            term_after = ""
            if os.path.isfile(exp_term_hist):
                with open(exp_term_hist, "r", encoding="utf-8") as fp:
                    term_after = fp.read()
            if (exp_line not in got_hf
                    or host_after != seed_hist
                    or "TERM_ISO_" not in term_after):
                print(f"[-] Step 9: Default HISTFILE isolation failed! "
                      f"host={host_after!r} term={term_after!r} "
                      f"Buffer: {repr(bytes(got_hf[-250:]))}", flush=True)
                return False

            sess_ch = _TermSession(
                sid=0x37, session_id=11, nonce=b"\x00" * 16,
                authenticated=True, username="demouser",
                rle_enabled=True, max_rx_chunk=MAX_RX_HBIOS,
            )
            if not sess_ch.start_pty(
                80, 24, "xterm",
                shell_cmd=["/bin/bash", "--noprofile", "--norc", "-i"],
                cwd=fake_home,
                hist_file=custom_hist,
            ):
                print("[-] Step 9: Failed to start custom HISTFILE PTY.",
                      flush=True)
                return False
            try:
                sess_ch.write_input(
                    b"echo CUSTOM_HIST_''MARKER\nexit\n"
                )
                dl_ch = time.monotonic() + 5.0
                while time.monotonic() < dl_ch and not sess_ch.eof:
                    sess_ch.read_chunk(MAX_RX_HBIOS)
                    time.sleep(0.02)
            finally:
                sess_ch.close_pty()

            custom_after = ""
            if os.path.isfile(custom_hist):
                with open(custom_hist, "r", encoding="utf-8") as fp:
                    custom_after = fp.read()
            with open(host_hist, "r", encoding="utf-8") as fp:
                host_after2 = fp.read()
            if ("CUSTOM_HIST_" not in custom_after
                    or host_after2 != seed_hist):
                print(f"[-] Step 9: Custom HISTFILE override failed! "
                      f"custom={custom_after!r} host={host_after2!r}",
                      flush=True)
                return False
        finally:
            if old_home is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = old_home
        print("[+] Step 9: Isolated TERM.PRL HISTFILE (~/.cpnet_term_history "
              "+ custom override) verified; host ~/.bash_history untouched.",
              flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All CP/NET-TERM Protocol tests PASSED in {elapsed:.2f}s!",
              flush=True)
        return True
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
