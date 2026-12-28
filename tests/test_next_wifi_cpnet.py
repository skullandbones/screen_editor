#!/usr/bin/env python3
"""
tests/test_next_wifi_cpnet.py - End-to-End Test Suite for ZX Spectrum Next
Encrypted WiFi CP/NET (CP/NET-SEC v2.0 over listen:// TCP + FNC_SEC_BDOS).

Validates:
  Step 1: Build and binary hygiene of NEXTWIFI.COM, CPNETW.COM, GITNEXT.COM,
          and 8KB Slot 3 CPNETW.PRL (zero RomWBW HBIOS 0FFF0h calls).
  Step 2: listen:// default require_crypto enforcement (plaintext rejection).
  Step 3: X25519 keyex + full encrypted FNC_SEC_BDOS (0x30) file/dir CRUD
          over live localhost TCP with wire ciphertext confidentiality check.
  Step 4: Tampered MAC, replay sequence, and invalid session rejection.
  Step 5: Peer TCP disconnect and auto-reconnect on the same TcpListenTransport.
  Step 6: Optional 32-byte mutual-auth PSK (mismatch rejected, match succeeds).
  Step 7: Encrypted FNC_GIT_PROBE over listen:// TCP (--enable-git).
  Step 8: GITNEXT forced-crypto IO mode and token resume over listen:// TCP.
  Step 9: Stale/half-open TCP client supersede (idle, mid-RX, and mid-TX).
"""

import os
import subprocess
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_crypto import (
    CryptoSession,
    FMT_SEC_REQ,
    FMT_SEC_RESP,
    FNC_SEC_BDOS,
    FNC_SEC_KEYEX,
    SEC_PROTO_VER,
    compute_srv_proof,
    compute_transcript,
    derive_session_master,
    x25519_keypair,
    x25519_shared_secret,
)
from tests.hil.cpnet_git import (
    CAP_RESUMED,
    FNC_GIT_PROBE,
    FNC_GIT_SYNC_META,
    GIT_OK,
)
from tests.hil.cpnet_server import (
    CpnetPacket,
    CpnetSerialServer,
    FMT_EXT_REQ,
    FMT_EXT_RESP,
    FMT_REQUEST,
    FMT_RESPONSE,
    FNC_CLOSE_FILE,
    FNC_DELETE_FILE,
    FNC_EXT_CHDIR,
    FNC_EXT_GETCWD,
    FNC_EXT_LIST_DIRS,
    FNC_EXT_PROBE,
    FNC_LOGIN,
    FNC_MAKE_FILE,
    FNC_OPEN_FILE,
    FNC_READ_SEQ,
    FNC_RENAME_FILE,
    FNC_SEARCH_FIRST,
    FNC_SEARCH_NEXT,
    FNC_SELECT_DISK,
    FNC_WRITE_SEQ,
    recv_packet,
    send_packet,
)
from tests.hil.cpnet_term import (
    AUTH_MODE_ENC_PASS,
    CAP_CRYPTO_V2,
    CAP_ENABLED,
    CLOSE_FLAG_KEEP_CRYPTO,
    CpnetTermService,
    FNC_TERM_AUTH,
    FNC_TERM_CLOSE,
    FNC_TERM_IO,
    FNC_TERM_OPEN,
    FNC_TERM_PROBE,
    MAX_RX_HBIOS,
    OPEN_FLAG_RLE,
    TERM_ERR_AUTH,
    TERM_ERR_SESSION,
    TERM_OK,
    create_auth_file_entry,
)
from tests.hil.serial_driver import TcpClientSocketTransport

CLIENT_SID = 0xFF
SERVER_DID = 0x00


class RecordingTransport:
    """Wraps TcpClientSocketTransport and records all raw bytes sent/recv."""

    def __init__(self, inner: TcpClientSocketTransport) -> None:
        self._inner = inner
        self.tx_wire = bytearray()
        self.rx_wire = bytearray()

    def read_exact(self, size: int, timeout: float):
        data = self._inner.read_exact(size, timeout)
        if data:
            self.rx_wire.extend(data)
        return data

    def write_all(self, data: bytes) -> None:
        self.tx_wire.extend(data)
        self._inner.write_all(data)

    def close(self) -> None:
        self._inner.close()


def _make_fcb(name: str, ext: str = "") -> bytes:
    fcb = bytearray(36)
    fcb[1:9] = name.upper().ljust(8)[:8].encode("ascii")
    fcb[9:12] = ext.upper().ljust(3)[:3].encode("ascii")
    return bytes(fcb)


def _rpc_plain(tr, fmt: int, fnc: int, payload: bytes):
    pkt = CpnetPacket(
        fmt=fmt, did=SERVER_DID, sid=CLIENT_SID, fnc=fnc, payload=payload
    )
    if not send_packet(tr, pkt, timeout=3.0, retries=3):
        return None
    return recv_packet(tr, poll_timeout=3.0, byte_timeout=3.0)


def _do_keyex(tr, psk: bytes = None):
    """Runs CP/NET-SEC v2.0 X25519 keyex; returns (crypto, host_fp, resp)."""
    cli_priv, cli_pub = x25519_keypair()
    cli_nonce = os.urandom(16)
    cli_flags = 0x01 if psk is not None else 0x00
    req = bytes([0x00, SEC_PROTO_VER, cli_flags]) + cli_pub + cli_nonce
    resp = _rpc_plain(tr, FMT_EXT_REQ, FNC_SEC_KEYEX, req)
    if resp is None or resp.fmt != FMT_EXT_RESP or len(resp.payload) < 83:
        return None, None, resp
    if resp.payload[0] != TERM_OK:
        return None, None, resp
    sess_id = resp.payload[1]
    srv_pub = resp.payload[3:35]
    srv_nonce = resp.payload[35:51]
    host_fp = resp.payload[51:59]
    srv_proof = resp.payload[59:67]

    shared = x25519_shared_secret(cli_priv, srv_pub)
    if shared is None:
        return None, host_fp, resp
    transcript = compute_transcript(
        cli_pub, srv_pub, cli_nonce, srv_nonce, host_fp, CLIENT_SID, sess_id
    )
    k_sess = derive_session_master(shared, transcript, psk=psk)
    crypto = CryptoSession.from_master(
        sess_id=sess_id, k_sess=k_sess, host_fp=host_fp
    )
    expected_proof = compute_srv_proof(crypto.k_mac_s2c, transcript)
    if srv_proof != expected_proof:
        return None, host_fp, resp
    return crypto, host_fp, resp


def _rpc_sec_bdos(tr, crypto: CryptoSession, bdos_fnc: int, payload: bytes):
    """Sends encrypted FNC_SEC_BDOS (0x30) and returns decrypted reply."""
    inner = bytes([bdos_fnc]) + payload
    wire = crypto.seal(True, SERVER_DID, CLIENT_SID, FNC_SEC_BDOS, inner)
    pkt = CpnetPacket(
        fmt=FMT_SEC_REQ, did=SERVER_DID, sid=CLIENT_SID, fnc=0, payload=wire
    )
    if not send_packet(tr, pkt, timeout=3.0, retries=3):
        return None
    resp = recv_packet(tr, poll_timeout=3.0, byte_timeout=3.0)
    if resp is None or resp.fmt != FMT_SEC_RESP:
        return None
    opened = crypto.open(False, CLIENT_SID, SERVER_DID, resp.payload)
    if opened is None:
        return None
    inner_fnc, inner_pl = opened
    if inner_fnc != FNC_SEC_BDOS:
        return None
    return inner_pl


def step1_build_and_hygiene() -> bool:
    print("[*] Step 1: Building and auditing Next WiFi binaries...", flush=True)
    res = subprocess.run(
        ["make", "next-wifi"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        print(
            f"[-] Step 1: 'make next-wifi' failed. "
            f"Buffer: {repr((res.stdout + res.stderr)[-300:])}",
            flush=True,
        )
        return False

    res_chk = subprocess.run(
        [sys.executable, "check_plugin.py", "plugins/CPNETW.PRL"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if res_chk.returncode != 0:
        print(
            f"[-] Step 1: check_plugin.py failed for CPNETW.PRL. "
            f"Buffer: {repr((res_chk.stdout + res_chk.stderr)[-300:])}",
            flush=True,
        )
        return False

    # Verify zero CALL 0FFF0H (CD F0 FF) HBIOS calls in NextCPM binaries
    hbios_call = b"\xcd\xf0\xff"
    for rel in (
        "NEXTWIFI.COM",
        "CPNETW.COM",
        "GITNEXT.COM",
        "plugins/CPNETW.PRL",
    ):
        path = os.path.join(REPO_ROOT, rel)
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing artifact {rel}.", flush=True)
            return False
        with open(path, "rb") as fp:
            blob = fp.read()
        if hbios_call in blob:
            print(
                f"[-] Step 1: Found forbidden RomWBW HBIOS CALL 0FFF0H "
                f"in {rel}.",
                flush=True,
            )
            return False
        if rel == "GITNEXT.COM":
            for ui_marker in (b"\x1bf\x00", b"\x1be\x00"):
                if ui_marker not in blob:
                    print(
                        f"[-] Step 1: GITNEXT.COM missing NextCPM cursor "
                        f"marker {ui_marker!r}.",
                        flush=True,
                    )
                    return False
            for bad_esc in (b"\x1b[?25l", b"\x1b[?25h"):
                if bad_esc in blob:
                    print(
                        f"[-] Step 1: GITNEXT.COM must use NextCPM ESC f/e, "
                        f"not unsupported DEC {bad_esc!r}.",
                        flush=True,
                    )
                    return False
        if rel == "NEXTWIFI.COM":
            for marker in (b"AT+UART_CUR=", b"230400", b"460800", b"921600"):
                if marker not in blob:
                    print(
                        f"[-] Step 1: NEXTWIFI.COM missing high-baud marker "
                        f"{marker!r}.",
                        flush=True,
                    )
                    return False
            if b"AT+UART_DEF" in blob:
                print(
                    "[-] Step 1: NEXTWIFI.COM must not contain AT+UART_DEF.",
                    flush=True,
                )
                return False
            # Verify NextCPM ESC f/e cursor control, spinner & KEX countdown
            ui_markers = (b"\x1bf\x00", b"\x1be\x00", b"|/-\\", b"done\x00")
            for ui_marker in ui_markers:
                if ui_marker not in blob:
                    print(
                        f"[-] Step 1: NEXTWIFI.COM missing spinner/cursor "
                        f"marker {ui_marker!r}.",
                        flush=True,
                    )
                    return False
            for bad_esc in (b"\x1b[?25l", b"\x1b[?25h"):
                if bad_esc in blob:
                    print(
                        f"[-] Step 1: NEXTWIFI.COM must use NextCPM ESC f/e, "
                        f"not unsupported DEC {bad_esc!r}.",
                        flush=True,
                    )
                    return False
            # Guard against checking CY after X25519_SCALARMULT (FE_CANON
            # returns CY=1 whenever key MSB < 0x7F, ~99.2% of valid keys).
            src_nw = os.path.join(
                REPO_ROOT, "tools", "next_wifi", "nextwifi.asm"
            )
            with open(src_nw, "r", encoding="ascii", errors="ignore") as sfp:
                nw_lines = sfp.readlines()
            for idx, ln in enumerate(nw_lines):
                if "CALL" in ln and "X25519_SCALARMULT" in ln:
                    nxt = nw_lines[idx + 1].strip().upper()
                    if nxt.startswith(("JP\tC,", "JP C,", "JR\tC,", "JR C,")):
                        print(
                            f"[-] Step 1: Forbidden carry branch after "
                            f"X25519_SCALARMULT at line {idx + 2}: {nxt!r}",
                            flush=True,
                        )
                        return False
            fast_tbl = bytes([
                122, 124, 128, 130, 135, 139, 143, 117,
                61, 62, 64, 65, 67, 69, 72, 59,
                30, 31, 32, 33, 34, 35, 36, 29,
            ])
            if fast_tbl not in blob:
                print(
                    "[-] Step 1: NEXTWIFI.COM missing high-baud prescaler "
                    "table.",
                    flush=True,
                )
                return False
        if rel == "GITNEXT.COM":
            for marker in (b"--ALLOW-TOOLS", b"--NO-DIRS", b"ALLOW_TOOLS=1"):
                if marker not in blob:
                    print(
                        f"[-] Step 1: GITNEXT.COM missing tools marker "
                        f"{marker!r}.",
                        flush=True,
                    )
                    return False
            # Verify NextCPM ULA keyboard matrix translation for GITNEXT -I
            # command history (Up/Down/Left/Right) and commit editor keys.
            ula_probes = (
                b"\x01\xfe\xfb\xed\x78",  # LD BC,0FBFEH ; IN A,(C) ('E'/Up)
                b"\x01\xfe\xfe\xed\x78",  # LD BC,0FEFEH ; IN A,(C) ('X'/Dn)
                b"\x01\xfe\xfd\xed\x78",  # LD BC,0FDFEH ; IN A,(C) ('A'/Lt)
                b"\x01\xfe\xef\xed\x78",  # LD BC,0EFFEH ; IN A,(C) ('6'/'7')
            )
            for probe in ula_probes:
                if probe not in blob:
                    print(
                        f"[-] Step 1: GITNEXT.COM missing NextCPM ULA key "
                        f"probe {probe.hex()}.",
                        flush=True,
                    )
                    return False
            # Verify LOCAL_STACK (LD SP,LOCAL_STACK at offset 4) <= 0xCFC0
            if len(blob) >= 7 and blob[4] == 0x31:
                gn_stack = blob[5] | (blob[6] << 8)
                if gn_stack > 0xCFC0:
                    print(
                        f"[-] Step 1: GITNEXT.COM LOCAL_STACK "
                        f"0x{gn_stack:04X} exceeds 0xCFC0.",
                        flush=True,
                    )
                    return False

    print(
        "[+] Step 1: NEXTWIFI.COM, CPNETW.COM, GITNEXT.COM, and 8KB "
        "CPNETW.PRL built with zero HBIOS calls.",
        flush=True,
    )
    return True


def step2_plaintext_rejected(srv: CpnetSerialServer) -> bool:
    print(
        "[*] Step 2: Verifying listen:// rejects plaintext BDOS/EXT...",
        flush=True,
    )
    if not srv.require_crypto:
        print(
            "[-] Step 2: Server did not default require_crypto=True for "
            "listen://.",
            flush=True,
        )
        return False

    tr = TcpClientSocketTransport("127.0.0.1", srv.listen_port, timeout=3.0)
    try:
        # Plaintext FMT=0x00 FNC_LOGIN must be rejected with 0xFF
        r1 = _rpc_plain(tr, FMT_REQUEST, FNC_LOGIN, b"PASSWORD")
        if r1 is None or r1.fmt != FMT_RESPONSE or r1.payload != b"\xff":
            print(
                f"[-] Step 2: Plaintext FNC_LOGIN was not rejected. "
                f"Buffer: {repr(r1)}",
                flush=True,
            )
            return False

        # Plaintext FMT=0x00 FNC_OPEN must be rejected with 0xFF
        r2 = _rpc_plain(
            tr, FMT_REQUEST, FNC_OPEN_FILE, b"\x00" + _make_fcb("README", "TXT")
        )
        if r2 is None or r2.fmt != FMT_RESPONSE or r2.payload != b"\xff":
            print(
                f"[-] Step 2: Plaintext FNC_OPEN was not rejected. "
                f"Buffer: {repr(r2)}",
                flush=True,
            )
            return False

        # Plaintext FMT=0x80 FNC_TERM_OPEN must be rejected with TERM_ERR_AUTH
        r3 = _rpc_plain(tr, FMT_EXT_REQ, FNC_TERM_OPEN, b"\x01" + b"\x00" * 8)
        if (
            r3 is None
            or r3.fmt != FMT_EXT_RESP
            or r3.payload != bytes([TERM_ERR_AUTH])
        ):
            print(
                f"[-] Step 2: Plaintext FNC_TERM_OPEN was not rejected. "
                f"Buffer: {repr(r3)}",
                flush=True,
            )
            return False
    finally:
        tr.close()

    print(
        "[+] Step 2: Plaintext FMT=0x00 BDOS and FMT=0x80 RPCs rejected.",
        flush=True,
    )
    return True


def step3_encrypted_bdos_crud(
    srv: CpnetSerialServer, root_dir: str
) -> bool:
    print(
        "[*] Step 3: Testing X25519 + encrypted FNC_SEC_BDOS file CRUD...",
        flush=True,
    )
    sub_dir = os.path.join(root_dir, "SUB1")
    os.makedirs(sub_dir, exist_ok=True)
    secret_text = b"NEXT_WIFI_SECRET_PAYLOAD_999\r\nLINE_TWO_OK\r\n"

    raw_tr = TcpClientSocketTransport("127.0.0.1", srv.listen_port, timeout=3.0)
    tr = RecordingTransport(raw_tr)
    try:
        crypto, host_fp, kresp = _do_keyex(tr)
        if crypto is None:
            print(
                f"[-] Step 3: X25519 keyex failed. Buffer: {repr(kresp)}",
                flush=True,
            )
            return False

        # LOGIN + SELDSK + EXT_PROBE + EXT_GETCWD + EXT_LIST_DIRS
        r_login = _rpc_sec_bdos(tr, crypto, FNC_LOGIN, b"PASSWORD")
        if r_login != b"\x00":
            print(
                f"[-] Step 3: Encrypted LOGIN failed. Buffer: {repr(r_login)}",
                flush=True,
            )
            return False

        r_sel = _rpc_sec_bdos(tr, crypto, FNC_SELECT_DISK, b"\x00")
        if r_sel != b"\x00":
            print(
                f"[-] Step 3: Encrypted SELDSK failed. Buffer: {repr(r_sel)}",
                flush=True,
            )
            return False

        r_probe = _rpc_sec_bdos(tr, crypto, FNC_EXT_PROBE, b"\x00")
        if not r_probe or r_probe[0] != 0:
            print(
                f"[-] Step 3: EXT_PROBE failed. Buffer: {repr(r_probe)}",
                flush=True,
            )
            return False

        r_dirs = _rpc_sec_bdos(tr, crypto, FNC_EXT_LIST_DIRS, b"\x00")
        if not r_dirs or r_dirs[0] != 0 or r_dirs[1] < 1:
            print(
                f"[-] Step 3: EXT_LIST_DIRS failed. Buffer: {repr(r_dirs)}",
                flush=True,
            )
            return False
        if b"SUB1       " not in r_dirs[2:]:
            print(
                f"[-] Step 3: SUB1 missing in LIST_DIRS. "
                f"Buffer: {repr(r_dirs)}",
                flush=True,
            )
            return False

        # CHDIR into SUB1 and verify GETCWD == "/SUB1"
        r_cd = _rpc_sec_bdos(tr, crypto, FNC_EXT_CHDIR, b"SUB1\x00")
        r_pwd = _rpc_sec_bdos(tr, crypto, FNC_EXT_GETCWD, b"\x00")
        if r_cd != b"\x00" or r_pwd != b"\x00/SUB1\x00":
            print(
                f"[-] Step 3: CHDIR/GETCWD failed. "
                f"Buffer: {repr((r_cd, r_pwd))}",
                flush=True,
            )
            return False

        # MAKE + WRITESEQ + CLOSE SECRET.TXT inside SUB1
        fcb = _make_fcb("SECRET", "TXT")
        r_mk = _rpc_sec_bdos(tr, crypto, FNC_MAKE_FILE, b"\x00" + fcb)
        if not r_mk or r_mk[0] != 0 or len(r_mk) < 37:
            print(
                f"[-] Step 3: Encrypted MAKE failed. Buffer: {repr(r_mk)}",
                flush=True,
            )
            return False
        cur_fcb = r_mk[1:37]
        rec = secret_text.ljust(128, b"\x1a")
        r_wr = _rpc_sec_bdos(tr, crypto, FNC_WRITE_SEQ, b"\x00" + cur_fcb + rec)
        if not r_wr or r_wr[0] != 0:
            print(
                f"[-] Step 3: Encrypted WRITESEQ failed. Buffer: {repr(r_wr)}",
                flush=True,
            )
            return False
        cur_fcb = r_wr[1:37]
        r_cl = _rpc_sec_bdos(tr, crypto, FNC_CLOSE_FILE, b"\x00" + cur_fcb)
        if not r_cl or r_cl[0] != 0:
            print(
                f"[-] Step 3: Encrypted CLOSE failed. Buffer: {repr(r_cl)}",
                flush=True,
            )
            return False

        # Verify wire confidentiality: plaintext secret MUST NEVER appear!
        if b"NEXT_WIFI_SECRET" in tr.tx_wire:
            print(
                "[-] Step 3: Plaintext payload leaked on TX wire!",
                flush=True,
            )
            return False

        # OPEN + READSEQ + CLOSE SECRET.TXT
        r_op = _rpc_sec_bdos(tr, crypto, FNC_OPEN_FILE, b"\x00" + fcb)
        if not r_op or r_op[0] != 0:
            print(
                f"[-] Step 3: Encrypted OPEN failed. Buffer: {repr(r_op)}",
                flush=True,
            )
            return False
        r_rd = _rpc_sec_bdos(tr, crypto, FNC_READ_SEQ, b"\x00" + r_op[1:37])
        if not r_rd or r_rd[0] != 0 or len(r_rd) < 165:
            print(
                f"[-] Step 3: Encrypted READSEQ failed. Buffer: {repr(r_rd)}",
                flush=True,
            )
            return False
        got_rec = r_rd[37:165]
        if not got_rec.startswith(secret_text):
            print(
                f"[-] Step 3: Decrypted content mismatch. "
                f"Buffer: {repr(got_rec[:64])}",
                flush=True,
            )
            return False
        if b"NEXT_WIFI_SECRET" in tr.rx_wire:
            print(
                "[-] Step 3: Plaintext payload leaked on RX wire!",
                flush=True,
            )
            return False
        _rpc_sec_bdos(tr, crypto, FNC_CLOSE_FILE, b"\x00" + r_rd[1:37])

        # SFIRST / SNEXT + RENAME + DELETE
        wild = _make_fcb("????????", "???")
        r_sf = _rpc_sec_bdos(
            tr, crypto, FNC_SEARCH_FIRST, b"\x00\x00" + wild
        )
        if not r_sf or r_sf[0] != 0 or b"SECRET  TXT" not in r_sf:
            print(
                f"[-] Step 3: Encrypted SFIRST failed. Buffer: {repr(r_sf)}",
                flush=True,
            )
            return False
        r_sn = _rpc_sec_bdos(tr, crypto, FNC_SEARCH_NEXT, b"\x00")
        if not r_sn or r_sn[0] != 0xFF:
            print(
                f"[-] Step 3: Encrypted SNEXT expected EOF. "
                f"Buffer: {repr(r_sn)}",
                flush=True,
            )
            return False

        ren_fcb = bytearray(_make_fcb("SECRET", "TXT"))
        ren_fcb[17:28] = b"RENAMED TXT"
        r_rn = _rpc_sec_bdos(
            tr, crypto, FNC_RENAME_FILE, b"\x00" + bytes(ren_fcb)
        )
        if r_rn != b"\x00":
            print(
                f"[-] Step 3: Encrypted RENAME failed. Buffer: {repr(r_rn)}",
                flush=True,
            )
            return False

        r_dl = _rpc_sec_bdos(
            tr, crypto, FNC_DELETE_FILE, b"\x00" + _make_fcb("RENAMED", "TXT")
        )
        if r_dl != b"\x00":
            print(
                f"[-] Step 3: Encrypted DELETE failed. Buffer: {repr(r_dl)}",
                flush=True,
            )
            return False

        # Return to root "/"
        _rpc_sec_bdos(tr, crypto, FNC_EXT_CHDIR, b"/\x00")
    finally:
        tr.close()

    print(
        f"[+] Step 3: Encrypted FNC_SEC_BDOS CRUD verified over TCP "
        f"(Host ID: {host_fp.hex().upper()}, 0B plaintext leaked).",
        flush=True,
    )
    return True


def step4_tamper_and_replay_rejected(srv: CpnetSerialServer) -> bool:
    print(
        "[*] Step 4: Verifying tampered MAC and replay rejection...",
        flush=True,
    )
    tr = TcpClientSocketTransport("127.0.0.1", srv.listen_port, timeout=3.0)
    try:
        crypto, _, kresp = _do_keyex(tr)
        if crypto is None:
            print(
                f"[-] Step 4: Keyex failed. Buffer: {repr(kresp)}",
                flush=True,
            )
            return False

        # Seal valid packet seq=1 and send once (must succeed)
        wire1 = crypto.seal(
            True,
            SERVER_DID,
            CLIENT_SID,
            FNC_SEC_BDOS,
            bytes([FNC_EXT_GETCWD, 0]),
        )
        r_ok = _rpc_plain(tr, FMT_SEC_REQ, 0, wire1)
        if r_ok is None or r_ok.fmt != FMT_SEC_RESP:
            print(
                f"[-] Step 4: Baseline encrypted packet failed. "
                f"Buffer: {repr(r_ok)}",
                flush=True,
            )
            return False
        if crypto.open(False, CLIENT_SID, SERVER_DID, r_ok.payload) is None:
            print("[-] Step 4: Baseline response open failed.", flush=True)
            return False

        # Replay exact same wire1 (seq=1 <= last_rx_seq=1) -> must reject
        r_rep = _rpc_plain(tr, FMT_SEC_REQ, 0, wire1)
        if (
            r_rep is None
            or r_rep.fmt != FMT_EXT_RESP
            or r_rep.payload != bytes([TERM_ERR_AUTH])
        ):
            print(
                f"[-] Step 4: Replayed packet was not rejected. "
                f"Buffer: {repr(r_rep)}",
                flush=True,
            )
            return False

        # Tamper 1 bit of MAC tag on fresh seq=2 -> must reject
        wire2 = bytearray(
            crypto.seal(
                True,
                SERVER_DID,
                CLIENT_SID,
                FNC_SEC_BDOS,
                bytes([FNC_EXT_GETCWD, 0]),
            )
        )
        wire2[-1] ^= 0x01
        r_tam = _rpc_plain(tr, FMT_SEC_REQ, 0, bytes(wire2))
        if (
            r_tam is None
            or r_tam.fmt != FMT_EXT_RESP
            or r_tam.payload != bytes([TERM_ERR_AUTH])
        ):
            print(
                f"[-] Step 4: Tampered MAC packet was not rejected. "
                f"Buffer: {repr(r_tam)}",
                flush=True,
            )
            return False
    finally:
        tr.close()

    print(
        "[+] Step 4: Replayed sequence and tampered MAC strictly rejected.",
        flush=True,
    )
    return True


def step5_reconnect_same_listener(srv: CpnetSerialServer) -> bool:
    print(
        "[*] Step 5: Testing TCP disconnect + reconnect on same listener...",
        flush=True,
    )
    for cycle in (1, 2):
        tr = TcpClientSocketTransport(
            "127.0.0.1", srv.listen_port, timeout=3.0
        )
        try:
            crypto, _, kresp = _do_keyex(tr)
            if crypto is None:
                print(
                    f"[-] Step 5: Cycle {cycle} keyex failed. "
                    f"Buffer: {repr(kresp)}",
                    flush=True,
                )
                return False
            r_pwd = _rpc_sec_bdos(tr, crypto, FNC_EXT_GETCWD, b"\x00")
            if r_pwd != b"\x00/\x00":
                print(
                    f"[-] Step 5: Cycle {cycle} GETCWD failed. "
                    f"Buffer: {repr(r_pwd)}",
                    flush=True,
                )
                return False
        finally:
            tr.close()
        time.sleep(0.05)

    print(
        "[+] Step 5: Server auto-accepted fresh TCP sessions across cycles.",
        flush=True,
    )
    return True


def step6_mutual_psk(tmp_dir: str) -> bool:
    print(
        "[*] Step 6: Testing optional 32-byte mutual-auth PSK over TCP...",
        flush=True,
    )
    psk_bytes = bytes(range(32))
    wrong_psk = bytes([0xAA] * 32)
    psk_path = os.path.join(tmp_dir, "wifi.psk")
    with open(psk_path, "w", encoding="ascii") as fp:
        fp.write(psk_bytes.hex() + "\n")
    os.chmod(psk_path, 0o600)

    root_psk = os.path.join(tmp_dir, "root_psk")
    os.makedirs(root_psk, exist_ok=True)
    host_id = os.path.join(tmp_dir, "host_psk.id")

    with CpnetSerialServer(
        root_dir=root_psk,
        endpoint="listen://127.0.0.1:0",
        psk_file=psk_path,
        host_id_file=host_id,
    ) as srv_psk:
        # Wrong PSK must fail srv_proof verification
        tr_bad = TcpClientSocketTransport(
            "127.0.0.1", srv_psk.listen_port, timeout=3.0
        )
        try:
            c_bad, _, _ = _do_keyex(tr_bad, psk=wrong_psk)
            if c_bad is not None:
                print(
                    "[-] Step 6: Wrong PSK unexpectedly passed srv_proof!",
                    flush=True,
                )
                return False
        finally:
            tr_bad.close()

        # Matching PSK must pass srv_proof and serve encrypted BDOS
        tr_ok = TcpClientSocketTransport(
            "127.0.0.1", srv_psk.listen_port, timeout=3.0
        )
        try:
            c_ok, _, kresp = _do_keyex(tr_ok, psk=psk_bytes)
            if c_ok is None:
                print(
                    f"[-] Step 6: Matching PSK keyex failed. "
                    f"Buffer: {repr(kresp)}",
                    flush=True,
                )
                return False
            r_pwd = _rpc_sec_bdos(tr_ok, c_ok, FNC_EXT_GETCWD, b"\x00")
            if r_pwd != b"\x00/\x00":
                print(
                    f"[-] Step 6: PSK-authenticated GETCWD failed. "
                    f"Buffer: {repr(r_pwd)}",
                    flush=True,
                )
                return False
        finally:
            tr_ok.close()

    print(
        "[+] Step 6: Wrong PSK rejected; matching PSK succeeded cleanly.",
        flush=True,
    )
    return True


def step7_git_probe_over_wifi(tmp_dir: str) -> bool:
    print(
        "[*] Step 7: Verifying GITNEXT probe flow over listen:// TCP...",
        flush=True,
    )
    root_git = os.path.join(tmp_dir, "root_git")
    os.makedirs(root_git, exist_ok=True)
    host_id = os.path.join(tmp_dir, "host_git.id")

    with CpnetSerialServer(
        root_dir=root_git,
        endpoint="listen://127.0.0.1:0",
        enable_git=True,
        git_root=root_git,
        host_id_file=host_id,
    ) as srv_git:
        tr = TcpClientSocketTransport(
            "127.0.0.1", srv_git.listen_port, timeout=3.0
        )
        try:
            # Initial plaintext FNC_GIT_PROBE sub=0 (capabilities discovery)
            r_pr = _rpc_plain(tr, FMT_EXT_REQ, FNC_GIT_PROBE, b"\x00")
            if (
                r_pr is None
                or r_pr.fmt != FMT_EXT_RESP
                or len(r_pr.payload) < 6
                or r_pr.payload[0] != 0
                or r_pr.payload[1:3] != b"GT"
            ):
                print(
                    f"[-] Step 7: FNC_GIT_PROBE failed. Buffer: {repr(r_pr)}",
                    flush=True,
                )
                return False
            caps = r_pr.payload[5]
            if (caps & 0x61) != 0x61:
                print(
                    f"[-] Step 7: Expected CAP_ENABLED|CRYPTO_V2|CRYPTO_REQ "
                    f"(0x61), got 0x{caps:02X}.",
                    flush=True,
                )
                return False
        finally:
            tr.close()

    print(
        "[+] Step 7: GITNEXT capability probe verified over listen:// TCP.",
        flush=True,
    )
    return True


def _rpc_sec_ext(tr, crypto: CryptoSession, inner_fnc: int, payload: bytes):
    """Sends encrypted FMT=0x82 request for any inner_fnc and opens reply."""
    wire = crypto.seal(True, SERVER_DID, CLIENT_SID, inner_fnc, payload)
    pkt = CpnetPacket(
        fmt=FMT_SEC_REQ, did=SERVER_DID, sid=CLIENT_SID, fnc=0, payload=wire
    )
    if not send_packet(tr, pkt, timeout=3.0, retries=3):
        return None
    resp = recv_packet(tr, poll_timeout=3.0, byte_timeout=3.0)
    if resp is None or resp.fmt != FMT_SEC_RESP:
        return None
    opened = crypto.open(False, CLIENT_SID, SERVER_DID, resp.payload)
    if opened is None or opened[0] != inner_fnc:
        return None
    return opened[1]


def step8_gitnext_io_mode_and_resume(tmp_dir: str) -> bool:
    print(
        "[*] Step 8: Verifying GITNEXT forced-crypto IO mode & token resume...",
        flush=True,
    )
    root_g = os.path.join(tmp_dir, "root_git_enc")
    os.makedirs(root_g, exist_ok=True)
    host_id = os.path.join(tmp_dir, "host_git_enc.id")
    auth_file = os.path.join(tmp_dir, "git_wifi.auth")
    with open(auth_file, "w", encoding="utf-8") as fp:
        fp.write(create_auth_file_entry("nextuser", "NextPass99!"))
    os.chmod(auth_file, 0o600)

    with CpnetSerialServer(
        root_dir=root_g,
        endpoint="listen://127.0.0.1:0",
        enable_git=True,
        git_root=root_g,
        shell_user="nextuser",
        shell_auth_file=auth_file,
        host_id_file=host_id,
    ) as srv_g:
        tr = TcpClientSocketTransport(
            "127.0.0.1", srv_g.listen_port, timeout=3.0
        )
        try:
            crypto, _, kresp = _do_keyex(tr)
            if crypto is None:
                print(
                    f"[-] Step 8: Keyex failed. Buffer: {repr(kresp)}",
                    flush=True,
                )
                return False

            # Encrypted AUTH_MODE_ENC_PASS login
            u = b"nextuser"
            p = b"NextPass99!"
            auth_pl = (
                bytes([crypto.sess_id, AUTH_MODE_ENC_PASS, len(u)])
                + u
                + bytes([len(p)])
                + p
            )
            r_auth = _rpc_sec_ext(tr, crypto, FNC_TERM_AUTH, auth_pl)
            if not r_auth or r_auth[0] != TERM_OK or len(r_auth) < 10:
                print(
                    f"[-] Step 8: Encrypted auth failed. "
                    f"Buffer: {repr(r_auth)}",
                    flush=True,
                )
                return False
            token = r_auth[2:10]

            # Client asks for fast-plain (0); listen:// MUST force enc=1!
            r_io = _rpc_sec_ext(
                tr, crypto, FNC_GIT_PROBE, bytes([4, crypto.sess_id, 0])
            )
            if r_io != bytes([GIT_OK, 1]):
                print(
                    f"[-] Step 8: Expected forced enc=1 reply [0, 1], "
                    f"got {repr(r_io)}",
                    flush=True,
                )
                return False

            # Encrypted FNC_GIT_SYNC_META must succeed (no bogus GIT_ERR_AUTH!)
            r_meta = _rpc_sec_ext(
                tr,
                crypto,
                FNC_GIT_SYNC_META,
                bytes([crypto.sess_id, 0, 0, 0]),
            )
            if not r_meta or r_meta[0] != GIT_OK:
                print(
                    f"[-] Step 8: Encrypted FNC_GIT_SYNC_META failed. "
                    f"Buffer: {repr(r_meta)}",
                    flush=True,
                )
                return False

            # Bind ticks=0 (sub=2) and resume twice with ticks=0 (sub=1)
            r_bind = _rpc_sec_ext(
                tr,
                crypto,
                FNC_GIT_PROBE,
                bytes([2, crypto.sess_id]) + token + b"\x00\x00\x00\x00",
            )
            if r_bind != bytes([GIT_OK]):
                print(
                    f"[-] Step 8: BIND_TICKS failed. Buffer: {repr(r_bind)}",
                    flush=True,
                )
                return False

            for attempt in (1, 2):
                r_res = _rpc_sec_ext(
                    tr,
                    crypto,
                    FNC_GIT_PROBE,
                    bytes([1, crypto.sess_id]) + token + b"\x00\x00\x00\x00",
                )
                if (
                    not r_res
                    or len(r_res) < 6
                    or r_res[0] != GIT_OK
                    or not (r_res[5] & CAP_RESUMED)
                ):
                    print(
                        f"[-] Step 8: Resume attempt {attempt} expired. "
                        f"Buffer: {repr(r_res)}",
                        flush=True,
                    )
                    return False
        finally:
            tr.close()

    print(
        "[+] Step 8: GITNEXT forced-crypto IO mode and token resume verified.",
        flush=True,
    )
    return True


def step9_stale_half_open_supersede(tmp_dir: str) -> bool:
    print(
        "[*] Step 9: Testing half-open zombie TCP supersede without restart...",
        flush=True,
    )
    root_s = os.path.join(tmp_dir, "root_supersede")
    os.makedirs(root_s, exist_ok=True)
    host_id = os.path.join(tmp_dir, "host_supersede.id")

    with CpnetSerialServer(
        root_dir=root_s,
        endpoint="listen://127.0.0.1:0",
        host_id_file=host_id,
    ) as srv_s:
        port = srv_s.listen_port
        tr1 = TcpClientSocketTransport("127.0.0.1", port, timeout=3.0)
        tr2 = None
        tr3 = None
        tr4 = None
        try:
            # 9a: Client 1 completes keyex + GETCWD, then stays silently open
            c1, _, kr1 = _do_keyex(tr1)
            if c1 is None:
                print(
                    f"[-] Step 9: Initial tr1 keyex failed. "
                    f"Buffer: {repr(kr1)}",
                    flush=True,
                )
                return False
            r1 = _rpc_sec_bdos(tr1, c1, FNC_EXT_GETCWD, b"\x00")
            if r1 != b"\x00/\x00":
                print(
                    f"[-] Step 9: Initial tr1 GETCWD failed. "
                    f"Buffer: {repr(r1)}",
                    flush=True,
                )
                return False

            # Client 2 connects while tr1 is still open (half-open zombie)
            tr2 = TcpClientSocketTransport("127.0.0.1", port, timeout=3.0)
            c2, _, kr2 = _do_keyex(tr2)
            if c2 is None:
                print(
                    f"[-] Step 9: Superseding tr2 keyex failed. "
                    f"Buffer: {repr(kr2)}",
                    flush=True,
                )
                return False
            r2 = _rpc_sec_bdos(tr2, c2, FNC_EXT_GETCWD, b"\x00")
            if r2 != b"\x00/\x00":
                print(
                    f"[-] Step 9: Superseding tr2 GETCWD failed. "
                    f"Buffer: {repr(r2)}",
                    flush=True,
                )
                return False

            # 9b: Stall tr2 mid-header (ENQ -> ACK -> truncated 2-byte header)
            tr2.write_all(b"\x05")
            ack2 = tr2.read_exact(1, 2.0)
            if ack2 != b"\x06":
                print(
                    f"[-] Step 9: Expected ACK on tr2 ENQ. "
                    f"Buffer: {repr(ack2)}",
                    flush=True,
                )
                return False
            tr2.write_all(b"\x01\x80")
            time.sleep(0.05)

            # Client 3 supersedes mid-RX tr2; must see ACK (zero leaked NAK)
            tr3 = RecordingTransport(
                TcpClientSocketTransport("127.0.0.1", port, timeout=3.0)
            )
            c3, _, kr3 = _do_keyex(tr3)
            if c3 is None:
                print(
                    f"[-] Step 9: Mid-RX supersede tr3 keyex failed. "
                    f"Buffer: {repr((kr3, bytes(tr3.rx_wire[:16])))}",
                    flush=True,
                )
                return False
            if tr3.rx_wire[:1] != b"\x06":
                print(
                    f"[-] Step 9: Leaked byte before ACK on tr3. "
                    f"Buffer: {repr(bytes(tr3.rx_wire[:16]))}",
                    flush=True,
                )
                return False
            r3 = _rpc_sec_bdos(tr3, c3, FNC_EXT_GETCWD, b"\x00")
            if r3 != b"\x00/\x00":
                print(
                    f"[-] Step 9: Mid-RX supersede tr3 GETCWD failed. "
                    f"Buffer: {repr(r3)}",
                    flush=True,
                )
                return False

            # 9c: Stall tr3 mid-TX (send request, never ACK server response)
            wire3 = c3.seal(
                True,
                SERVER_DID,
                CLIENT_SID,
                FNC_SEC_BDOS,
                bytes([FNC_EXT_GETCWD, 0]),
            )
            stall_pkt = CpnetPacket(
                fmt=FMT_SEC_REQ,
                did=SERVER_DID,
                sid=CLIENT_SID,
                fnc=0,
                payload=wire3,
            )
            if not send_packet(tr3, stall_pkt, timeout=3.0, retries=3):
                print(
                    "[-] Step 9: Failed to submit mid-TX stall packet on tr3.",
                    flush=True,
                )
                return False
            time.sleep(0.08)

            # Client 4 supersedes mid-TX tr3; must not receive tr3's response
            tr4 = RecordingTransport(
                TcpClientSocketTransport("127.0.0.1", port, timeout=3.0)
            )
            c4, _, kr4 = _do_keyex(tr4)
            if c4 is None:
                print(
                    f"[-] Step 9: Mid-TX supersede tr4 keyex failed. "
                    f"Buffer: {repr((kr4, bytes(tr4.rx_wire[:16])))}",
                    flush=True,
                )
                return False
            if tr4.rx_wire[:1] != b"\x06":
                print(
                    f"[-] Step 9: Cross-client TX leaked onto tr4. "
                    f"Buffer: {repr(bytes(tr4.rx_wire[:16]))}",
                    flush=True,
                )
                return False
            r4 = _rpc_sec_bdos(tr4, c4, FNC_EXT_GETCWD, b"\x00")
            if r4 != b"\x00/\x00":
                print(
                    f"[-] Step 9: Mid-TX supersede tr4 GETCWD failed. "
                    f"Buffer: {repr(r4)}",
                    flush=True,
                )
                return False
        finally:
            for sock_tr in (tr4, tr3, tr2, tr1):
                if sock_tr is not None:
                    sock_tr.close()

    print(
        "[+] Step 9: Stale/half-open idle, mid-RX, and mid-TX clients "
        "superseded cleanly without bridge restart.",
        flush=True,
    )
    return True


def _rpc_sec_term(tr, crypto: CryptoSession, fnc: int, payload: bytes):
    """Sends encrypted FMT=0x82 TERM RPC and returns decrypted reply."""
    wire = crypto.seal(True, SERVER_DID, CLIENT_SID, fnc, payload)
    pkt = CpnetPacket(
        fmt=FMT_SEC_REQ, did=SERVER_DID, sid=CLIENT_SID, fnc=0, payload=wire
    )
    if not send_packet(tr, pkt, timeout=3.0, retries=3):
        return None
    resp = recv_packet(tr, poll_timeout=3.0, byte_timeout=3.0)
    if resp is None or resp.fmt != FMT_SEC_RESP:
        return None
    opened = crypto.open(False, CLIENT_SID, SERVER_DID, resp.payload)
    if opened is None:
        return None
    inner_fnc, inner_pl = opened
    if inner_fnc != fnc:
        return None
    return inner_pl


def step10_encrypted_term_keep_crypto(tmp_dir: str) -> bool:
    print(
        "[*] Step 10: Verifying NextCPM TERM.PRL encrypted PTY & "
        "CLOSE_FLAG_KEEP_CRYPTO over listen:// TCP...",
        flush=True,
    )
    disk_dir = os.path.join(tmp_dir, "term_disk")
    os.makedirs(disk_dir, exist_ok=True)
    auth_path = os.path.join(tmp_dir, "term_auth")
    with open(auth_path, "w", encoding="utf-8") as fp:
        fp.write(create_auth_file_entry("nextusr", "NextPass99!"))
    os.chmod(auth_path, 0o600)
    term_svc = CpnetTermService(
        enabled=True,
        allowed_user="nextusr",
        auth_file=auth_path,
        shell_cmd=["/bin/bash", "--noprofile", "--norc"],
        cwd=disk_dir,
        fail_delay_s=0.0,
        host_id_file=os.path.join(tmp_dir, "term_host.id"),
        hist_file=os.path.join(tmp_dir, "term.hist"),
    )
    with CpnetSerialServer(
        root_dir=disk_dir,
        endpoint="listen://127.0.0.1:0",
        term_service=term_svc,
    ) as srv:
        port = srv.listen_port
        tr = RecordingTransport(
            TcpClientSocketTransport("127.0.0.1", port, timeout=4.0)
        )
        try:
            # 1. NEXTWIFI CONNECT X25519 keyex
            crypto, _, _ = _do_keyex(tr)
            if crypto is None:
                print("[-] Step 10: X25519 keyex failed. Buffer: ''",
                      flush=True)
                return False
            sid = crypto.sess_id

            # 2. Encrypted TERM_PROBE reusing NEXTWIFI session
            pr = _rpc_sec_term(tr, crypto, FNC_TERM_PROBE, b"TM\x01\x00")
            want = CAP_ENABLED | CAP_CRYPTO_V2
            if (
                not pr
                or len(pr) < 6
                or pr[:3] != b"\x00TM"
                or (pr[5] & want) != want
            ):
                print(
                    f"[-] Step 10: Encrypted TERM_PROBE failed. "
                    f"Buffer: {repr(pr)}",
                    flush=True,
                )
                return False

            # 3. Encrypted TERM_AUTH (AUTH_MODE_ENC_PASS = 0x03)
            user_b = b"nextusr"
            pass_b = b"NextPass99!"
            auth_pl = (
                bytes([sid, AUTH_MODE_ENC_PASS, len(user_b)])
                + user_b
                + bytes([len(pass_b)])
                + pass_b
            )
            ar = _rpc_sec_term(tr, crypto, FNC_TERM_AUTH, auth_pl)
            if not ar or ar[0] != TERM_OK or len(ar) < 10:
                print(
                    f"[-] Step 10: Encrypted TERM_AUTH failed. "
                    f"Buffer: {repr(ar)}",
                    flush=True,
                )
                return False

            # 4. Encrypted TERM_OPEN + TERM_IO BASH round-trip
            open_pl = (
                bytes([sid, 80, 24, 5])
                + b"xterm"
                + bytes([OPEN_FLAG_RLE, MAX_RX_HBIOS])
            )
            op = _rpc_sec_term(tr, crypto, FNC_TERM_OPEN, open_pl)
            if op != bytes([TERM_OK]):
                print(
                    f"[-] Step 10: Encrypted TERM_OPEN failed. "
                    f"Buffer: {repr(op)}",
                    flush=True,
                )
                return False

            cmd = b"echo NEXTCPM_TERM_OK\n"
            collected = bytearray()
            io_r = _rpc_sec_term(
                tr, crypto, FNC_TERM_IO, bytes([sid, len(cmd)]) + cmd
            )
            if io_r and len(io_r) >= 3 and io_r[0] == TERM_OK:
                collected.extend(io_r[3:3 + io_r[2]])
            deadline = time.monotonic() + 5.0
            while (
                time.monotonic() < deadline
                and b"NEXTCPM_TERM_OK" not in collected
            ):
                io_r = _rpc_sec_term(tr, crypto, FNC_TERM_IO, bytes([sid, 0]))
                if not io_r or len(io_r) < 3 or io_r[0] != TERM_OK:
                    break
                collected.extend(io_r[3:3 + io_r[2]])
                if io_r[2] == 0:
                    time.sleep(0.05)
            if b"NEXTCPM_TERM_OK" not in collected:
                print(
                    f"[-] Step 10: PTY echo missing. "
                    f"Buffer: {repr(bytes(collected[-200:]))}",
                    flush=True,
                )
                return False

            # 5. Encrypted TERM_CLOSE with CLOSE_FLAG_KEEP_CRYPTO (0x01)
            cl = _rpc_sec_term(
                tr, crypto, FNC_TERM_CLOSE, bytes([sid, CLOSE_FLAG_KEEP_CRYPTO])
            )
            if cl != bytes([TERM_OK]):
                print(
                    f"[-] Step 10: KEEP_CRYPTO close failed. "
                    f"Buffer: {repr(cl)}",
                    flush=True,
                )
                return False

            # 6. Shell auth must be revoked (unauthed TERM_OPEN rejected)
            op2 = _rpc_sec_term(tr, crypto, FNC_TERM_OPEN, open_pl)
            if op2 != bytes([TERM_ERR_SESSION]):
                print(
                    f"[-] Step 10: Auth not revoked on KEEP_CRYPTO close. "
                    f"Buffer: {repr(op2)}",
                    flush=True,
                )
                return False

            # 7. Crypto tunnel MUST remain alive for CPNETW (FNC_SEC_BDOS)
            bd = _rpc_sec_bdos(tr, crypto, FNC_LOGIN, b"PASSWORD")
            if bd != b"\x00":
                print(
                    f"[-] Step 10: CPNETW BDOS failed after TERM close. "
                    f"Buffer: {repr(bd)}",
                    flush=True,
                )
                return False

            # 8. Re-login on same CryptoSession succeeds without re-keyex
            ar2 = _rpc_sec_term(tr, crypto, FNC_TERM_AUTH, auth_pl)
            if not ar2 or ar2[0] != TERM_OK:
                print(
                    f"[-] Step 10: Re-auth on kept crypto failed. "
                    f"Buffer: {repr(ar2)}",
                    flush=True,
                )
                return False

            # 9. Legacy 1-byte TERM_CLOSE destroys crypto session completely
            cl_all = _rpc_sec_term(tr, crypto, FNC_TERM_CLOSE, bytes([sid]))
            if cl_all != bytes([TERM_OK]):
                print(
                    f"[-] Step 10: Legacy 1-byte close failed. "
                    f"Buffer: {repr(cl_all)}",
                    flush=True,
                )
                return False
            after = _rpc_sec_term(tr, crypto, FNC_TERM_PROBE, b"TM\x01\x00")
            if after is not None:
                print(
                    f"[-] Step 10: Session survived legacy 1-byte close! "
                    f"Buffer: {repr(after)}",
                    flush=True,
                )
                return False
        finally:
            tr.close()

    print(
        "[+] Step 10: NextCPM TERM.PRL encrypted PTY, CLOSE_FLAG_KEEP_CRYPTO "
        "auth revocation, CPNETW continuity, and legacy close verified.",
        flush=True,
    )
    return True


def main() -> int:
    t0 = time.monotonic()
    if not step1_build_and_hygiene():
        return 1

    with tempfile.TemporaryDirectory(prefix="next_wifi_cpnet_") as tmp_dir:
        root_dir = os.path.join(tmp_dir, "disk")
        os.makedirs(root_dir, exist_ok=True)
        host_id = os.path.join(tmp_dir, "host.id")

        with CpnetSerialServer(
            root_dir=root_dir,
            endpoint="listen://127.0.0.1:0",
            host_id_file=host_id,
        ) as srv:
            if not step2_plaintext_rejected(srv):
                return 1
            if not step3_encrypted_bdos_crud(srv, root_dir):
                return 1
            if not step4_tamper_and_replay_rejected(srv):
                return 1
            if not step5_reconnect_same_listener(srv):
                return 1

        if not step6_mutual_psk(tmp_dir):
            return 1
        if not step7_git_probe_over_wifi(tmp_dir):
            return 1
        if not step8_gitnext_io_mode_and_resume(tmp_dir):
            return 1
        if not step9_stale_half_open_supersede(tmp_dir):
            return 1
        if not step10_encrypted_term_keep_crypto(tmp_dir):
            return 1

    elapsed = time.monotonic() - t0
    print(
        f"[+] All Next WiFi CP/NET-SEC v2.0 tests PASSED in {elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
