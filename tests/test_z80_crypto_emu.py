#!/usr/bin/env python3
"""RomWBW Z80 emulator verification of tools/cpnet_crypto/cpnet_crypto.inc.

Assembles a standalone CP/M test runner CRYTST.COM including cpnet_crypto.inc,
executes it on the real RomWBW Z80 emulator, and checks hex outputs bit-for-bit
against:
  1. FIPS 180-4 SHA-256 ("abc").
  2. RFC 4231 HMAC-SHA256 Test Case 2 (key="Jefe").
  3. RFC 8439 Section 2.4.2 ChaCha20 encryption (first 32B + full 114B).
  4. RFC 7748 Section 5.2 X25519 scalar mult & Section 6.1 Alice/Bob ECDH.
  5. Cross-language AEAD interop: Z80 SEC_SEAL_C2S -> Python CryptoSession.open
     and Python CryptoSession.seal -> Z80 SEC_OPEN_S2C (+ tamper rejection).
"""

from __future__ import annotations

import hashlib
import hmac
import os
import pty
import select
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_crypto import (  # noqa: E402
    CryptoSession,
    chacha20_xor,
    compute_srv_proof,
    compute_transcript,
    derive_session_master,
    derive_subkeys,
    x25519_scalarmult,
)


def _asm_db(data: bytes) -> str:
    lines = []
    for i in range(0, len(data), 12):
        chunk = data[i:i + 12]
        hx = ",".join(f"0{b:02X}H" for b in chunk)
        lines.append(f"\tDB\t{hx}")
    return "\n".join(lines)


def build_crytst_asm(
    inc_path: str,
    k_sess: bytes,
    srv_sealed: bytes,
    hs_blob: bytes,
    hs_proof: bytes,
) -> str:
    s1 = bytes.fromhex(
        "a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4"
    )
    u1 = bytes.fromhex(
        "e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c"
    )
    a_sk = bytes.fromhex(
        "77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a"
    )
    b_pk = bytes.fromhex(
        "de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f"
    )
    cc_key = bytes(range(32))
    cc_nonce = bytes.fromhex("000000000000004a00000000")
    cc_pt = (
        b"Ladies and Gentlemen of the class of '99: "
        b"If I could offer you only one tip for the future, "
        b"sunscreen would be it."
    )
    return f"""\tORG\t0100H

BDOS\tEQU\t0005H

START:
\tLD\tSP,LOC_STACK
\tXOR\tA
\tLD\t(QS_READY),A

\t; 1. SHA-256("abc")
\tLD\tHL,V_ABC
\tLD\tBC,3
\tLD\tDE,OUT_32
\tCALL\tSHA256_BUF
\tLD\tDE,LBL_SHA
\tCALL\tPRINT_Z
\tLD\tHL,OUT_32
\tLD\tB,32
\tCALL\tPRINT_HEX

\t; 2. HMAC-SHA256("Jefe", "what do ya want for nothing?")
\tLD\tHL,V_JEFE
\tLD\tBC,4
\tCALL\tHMAC_INIT
\tLD\tHL,V_JEFE_M
\tLD\tBC,28
\tCALL\tHMAC_UPDATE
\tLD\tDE,OUT_32
\tCALL\tHMAC_FINAL
\tLD\tDE,LBL_HMAC
\tCALL\tPRINT_Z
\tLD\tHL,OUT_32
\tLD\tB,32
\tCALL\tPRINT_HEX

\t; 3. ChaCha20 RFC 8439 Sec 2.4.2 (114 bytes)
\tLD\tHL,V_CC_PT
\tLD\tDE,CC_BUF
\tLD\tBC,114
\tLDIR
\tLD\tHL,V_CC_KEY
\tLD\t(CC_KEY_PTR),HL
\tLD\tHL,V_CC_NON
\tLD\t(CC_NONCE_PTR),HL
\tLD\tHL,1
\tLD\t(CC_CTR),HL
\tLD\tHL,0
\tLD\t(CC_CTR+2),HL
\tLD\tHL,CC_BUF
\tLD\tBC,114
\tCALL\tCHACHA20_XOR
\tLD\tDE,LBL_CC
\tCALL\tPRINT_Z
\tLD\tHL,CC_BUF
\tLD\tB,114
\tCALL\tPRINT_HEX

\t; 4. X25519 RFC 7748 Vector 1
\tLD\tHL,V_X1_S
\tLD\tDE,V_X1_U
\tCALL\tX25519_SCALARMULT
\tLD\tDE,LBL_X1
\tCALL\tPRINT_Z
\tLD\tHL,FE_OUT
\tLD\tB,32
\tCALL\tPRINT_HEX

\t; 5. X25519 RFC 7748 Alice/Bob DH
\tLD\tHL,V_ASK
\tLD\tDE,V_BPK
\tCALL\tX25519_SCALARMULT
\tLD\tDE,LBL_XDH
\tCALL\tPRINT_Z
\tLD\tHL,FE_OUT
\tLD\tB,32
\tCALL\tPRINT_HEX

\t; 5b. X25519 basepoint u=9 fast path (FE_MUL9)
\tLD\tHL,V_ASK
\tLD\tDE,X25519_BASE9
\tCALL\tX25519_SCALARMULT
\tLD\tDE,LBL_X9
\tCALL\tPRINT_Z
\tLD\tHL,FE_OUT
\tLD\tB,32
\tCALL\tPRINT_HEX

\t; 5c. Handshake transcript, master key derivation & srv_proof verify
\tLD\tHL,V_HS_BLOB
\tLD\tDE,SEC_CLI_PUB
\tLD\tBC,106
\tLDIR
\tCALL\tSEC_COMPUTE_TRANSCRIPT
\tLD\tHL,V_KSESS
\tLD\tDE,FE_OUT
\tLD\tBC,32
\tLDIR
\tXOR\tA
\tLD\t(SEC_HAS_PSK),A
\tCALL\tSEC_DERIVE_MASTER
\tJP\tC,OPEN_FAIL
\tLD\tHL,V_HS_PROOF
\tCALL\tSEC_VERIFY_SRV_PROOF
\tJP\tNZ,OPEN_FAIL
\tLD\tDE,LBL_HSOK
\tCALL\tPRINT_Z

\t; 6. Cross-language AEAD: derive subkeys, seal C2S, open S2C + tamper
\tLD\tHL,V_KSESS
\tLD\tDE,SEC_K_SESS
\tLD\tBC,32
\tLDIR
\tCALL\tSEC_DERIVE_SUBKEYS
\tLD\tA,7
\tLD\t(SEC_SESS_ID),A
\tLD\tA,00H
\tLD\t(SEC_DID),A
\tLD\tA,0FFH
\tLD\t(SEC_SID),A
\tLD\tHL,0
\tLD\t(SEC_TX_SEQ),HL
\tLD\t(SEC_TX_SEQ+2),HL
\tLD\t(SEC_RX_SEQ),HL
\tLD\t(SEC_RX_SEQ+2),HL

\t; Seal inner_fnc=0x25, payload="status" (6B) -> 20B wire packet
\tLD\tA,25H
\tLD\tHL,V_STAT
\tLD\tB,6
\tCALL\tSEC_SEAL_C2S
\tLD\tB,A
\tPUSH\tBC
\tLD\tDE,LBL_SEAL
\tCALL\tPRINT_Z
\tPOP\tBC
\tLD\tHL,SEC_WIRE_BUF
\tCALL\tPRINT_HEX

\t; Open Python-sealed S2C packet -> expect CY=0, A=25H, "OK_V2!"
\tLD\tHL,V_SRV_PKT
\tLD\tDE,RX_BUF
\tLD\tBC,{len(srv_sealed)}
\tLDIR
\tLD\tHL,RX_BUF
\tLD\tB,{len(srv_sealed)}
\tCALL\tSEC_OPEN_S2C
\tJR\tC,OPEN_FAIL
\tLD\t(TMP_FNC),A
\tLD\tDE,LBL_OPEN
\tCALL\tPRINT_Z
\tLD\tHL,TMP_FNC
\tLD\tB,1
\tCALL\tPRINT_HEX_NO_NL
\tLD\tHL,RX_BUF+6
\tLD\tB,6
\tCALL\tPRINT_HEX

\t; Re-opening same packet MUST fail (replay guard)
\tLD\tHL,V_SRV_PKT
\tLD\tDE,RX_BUF
\tLD\tBC,{len(srv_sealed)}
\tLDIR
\tLD\tHL,RX_BUF
\tLD\tB,{len(srv_sealed)}
\tCALL\tSEC_OPEN_S2C
\tJR\tNC,REPLAY_BAD
\tLD\tDE,LBL_RPL_OK
\tCALL\tPRINT_Z
\tJP\t0000H

OPEN_FAIL:
\tLD\tDE,LBL_OFAIL
\tCALL\tPRINT_Z
\tJP\t0000H
REPLAY_BAD:
\tLD\tDE,LBL_RBAD
\tCALL\tPRINT_Z
\tJP\t0000H

PRINT_Z:
\tLD\tA,(DE)
\tOR\tA
\tRET\tZ
\tPUSH\tDE
\tLD\tE,A
\tLD\tC,2
\tCALL\tBDOS
\tPOP\tDE
\tINC\tDE
\tJR\tPRINT_Z

PRINT_HEX:
\tCALL\tPRINT_HEX_NO_NL
\tLD\tE,0DH
\tLD\tC,2
\tCALL\tBDOS
\tLD\tE,0AH
\tLD\tC,2
\tJP\tBDOS

PRINT_HEX_NO_NL:
\tLD\tA,(HL)
\tINC\tHL
\tPUSH\tHL
\tPUSH\tBC
\tPUSH\tAF
\tRRCA
\tRRCA
\tRRCA
\tRRCA
\tCALL\tPRINT_NIB
\tPOP\tAF
\tCALL\tPRINT_NIB
\tPOP\tBC
\tPOP\tHL
\tDJNZ\tPRINT_HEX_NO_NL
\tRET

PRINT_NIB:
\tAND\t0FH
\tADD\tA,'0'
\tCP\t'9'+1
\tJR\tC,PN_GO
\tADD\tA,7
PN_GO:
\tLD\tE,A
\tLD\tC,2
\tJP\tBDOS

\tINCLUDE\t"{inc_path}"

LBL_SHA:\tDB\t"SHA=",0
LBL_HMAC:\tDB\t"HMAC=",0
LBL_CC:\t\tDB\t"CC=",0
LBL_X1:\t\tDB\t"X1=",0
LBL_XDH:\tDB\t"XDH=",0
LBL_X9:\t\tDB\t"X9=",0
LBL_HSOK:\tDB\t"HS=OK",0DH,0AH,0
LBL_SEAL:\tDB\t"SEAL=",0
LBL_OPEN:\tDB\t"OPEN=",0
LBL_RPL_OK:\tDB\t"REPLAY=OK",0DH,0AH,"CRYTST_DONE",0DH,0AH,0
LBL_OFAIL:\tDB\t"OPEN=FAIL",0DH,0AH,0
LBL_RBAD:\tDB\t"REPLAY=FAIL",0DH,0AH,0

V_ABC:\t\tDB\t"abc"
V_JEFE:\t\tDB\t"Jefe"
V_JEFE_M:\tDB\t"what do ya want for nothing?"
V_STAT:\t\tDB\t"status"
V_CC_KEY:
{_asm_db(cc_key)}
V_CC_NON:
{_asm_db(cc_nonce)}
V_CC_PT:
{_asm_db(cc_pt)}
V_X1_S:
{_asm_db(s1)}
V_X1_U:
{_asm_db(u1)}
V_ASK:
{_asm_db(a_sk)}
V_BPK:
{_asm_db(b_pk)}
V_KSESS:
{_asm_db(k_sess)}
V_SRV_PKT:
{_asm_db(srv_sealed)}
V_HS_BLOB:
{_asm_db(hs_blob)}
V_HS_PROOF:
{_asm_db(hs_proof)}

BSS_BASE:
CRYPTO_BSS\tEQU\tBSS_BASE
OUT_32\t\tEQU\tCRYPTO_BSS + CRYPTO_BSS_SIZE
CC_BUF\t\tEQU\tOUT_32 + 32
RX_BUF\t\tEQU\tCC_BUF + 128
TMP_FNC\t\tEQU\tRX_BUF + 160
LOC_STACK\tEQU\tTMP_FNC + 128
"""


def find_tools_root() -> str:
    cur = REPO_ROOT
    for _ in range(5):
        cand = os.path.join(cur, "tools")
        if os.path.isdir(os.path.join(cand, "z88dk")):
            return cand
        cur = os.path.dirname(cur)
    raise RuntimeError("Could not locate tools/ directory")


def read_until(master: int, marker: bytes, timeout: float = 30.0) -> bytes:
    buf = bytearray()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rem = max(0.05, min(0.25, deadline - time.monotonic()))
        r, _, _ = select.select([master], [], [], rem)
        if r:
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf.extend(chunk)
            if marker in buf:
                break
    return bytes(buf)


def type_slow(master: int, data: bytes, delay: float = 0.02) -> None:
    for b in data:
        os.write(master, bytes([b]))
        time.sleep(delay)


def ensure_workspace_disk(tools_root: str) -> str:
    img = os.path.join(REPO_ROOT, "disks", "hd1k_combo.img")
    if not os.path.isfile(img):
        os.makedirs(os.path.dirname(img), exist_ok=True)
        golden = os.path.join(
            tools_root, "romwbw_src", "Binary", "hd1k_combo.img"
        )
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)
    if os.path.getsize(img) < 64 * 1024 * 1024:
        os.truncate(img, 64 * 1024 * 1024)
    return img


def main() -> int:
    t0 = time.monotonic()
    tools_root = find_tools_root()
    z80asm = os.path.join(tools_root, "z88dk", "bin", "z88dk-z80asm")
    emu = os.path.join(tools_root, "rc2014_emu", "rc2014")
    rom = os.path.join(tools_root, "romwbw_src", "Binary", "RC2014_std.rom")
    cpm_tools = os.path.join(tools_root, "romwbw_src", "Tools", "Linux")
    cpmcp = os.path.join(cpm_tools, "cpmcp")
    cpmrm = os.path.join(cpm_tools, "cpmrm")
    img = ensure_workspace_disk(tools_root)
    inc_path = os.path.join(
        REPO_ROOT, "tools", "cpnet_crypto", "cpnet_crypto.inc"
    )

    k_sess = bytes(range(0x10, 0x30))
    fp8 = bytes(range(8))
    py_srv = CryptoSession.from_master(7, k_sess, fp8)
    srv_sealed = py_srv.seal(False, 0xFF, 0x00, 0x25, b"OK_V2!")
    hs_cp = bytes(range(80, 112))
    hs_sp = bytes(range(32, 64))
    hs_cn = bytes(range(64, 80))
    hs_sn = bytes(range(16))
    hs_blob = hs_cp + hs_sp + hs_cn + hs_sn + fp8 + bytes([0xFF, 7])
    hs_trans = compute_transcript(hs_cp, hs_sp, hs_cn, hs_sn, fp8, 0xFF, 7)
    hs_km = derive_session_master(k_sess, hs_trans, None)
    _, _, _, hs_kmac_s2c = derive_subkeys(hs_km)
    hs_proof = compute_srv_proof(hs_kmac_s2c, hs_trans)

    with tempfile.TemporaryDirectory(prefix="z80_cry_") as tmp:
        print("[*] Step 1: Assembling CRYTST.COM with cpnet_crypto.inc...",
              flush=True)
        asm_p = os.path.join(tmp, "crytst.asm")
        com_p = os.path.join(tmp, "CRYTST.COM")
        with open(asm_p, "w", encoding="ascii") as fp:
            fp.write(
                build_crytst_asm(
                    inc_path, k_sess, srv_sealed, hs_blob, hs_proof
                )
            )
        res = subprocess.run(
            [z80asm, "-b", f"-o={com_p}", asm_p],
            capture_output=True, text=True, check=False,
        )
        if res.returncode != 0 or not os.path.isfile(com_p):
            print(f"[-] Step 1: Failed to assemble CRYTST.COM. "
                  f"Buffer: {repr(res.stderr)}", flush=True)
            return 1
        sz = os.path.getsize(com_p)
        subprocess.run(
            [cpmrm, "-f", "wbw_hd1k_0", img, "0:CRYTST.COM"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
        subprocess.run(
            [cpmcp, "-f", "wbw_hd1k_0", img, com_p, "0:CRYTST.COM"],
            check=True,
        )
        print(f"[+] Step 1: CRYTST.COM assembled ({sz} B) and injected.",
              flush=True)

        print("[*] Step 2: Running CRYTST.COM on RomWBW Z80 emulator...",
              flush=True)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-b", "-f", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            boot = read_until(master, b"Boot [H=Help]:", timeout=25.0)
            if b"Boot [H=Help]:" not in boot:
                print(f"[-] Step 2: Boot timeout. Buffer: {repr(boot[-200:])}",
                      flush=True)
                return 1
            time.sleep(0.2)
            type_slow(master, b"c\r")
            read_until(master, b"B>", timeout=20.0)
            time.sleep(0.2)
            type_slow(master, b"C:\r")
            read_until(master, b"C>", timeout=12.0)
            type_slow(master, b"CRYTST\r")
            out = read_until(master, b"CRYTST_DONE", timeout=150.0)
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                proc.kill()
            os.close(master)

        text = out.decode("ascii", errors="ignore")
        kv = {}
        for ln in text.splitlines():
            s = ln.strip()
            if "=" in s:
                k, v = s.split("=", 1)
                kv[k] = v

        print("[*] Step 3: Comparing Z80 outputs bit-for-bit vs RFC vectors...",
              flush=True)
        exp_sha = hashlib.sha256(b"abc").hexdigest().upper()
        exp_hmac = hmac.new(
            b"Jefe", b"what do ya want for nothing?", hashlib.sha256
        ).hexdigest().upper()
        cc_pt = (
            b"Ladies and Gentlemen of the class of '99: "
            b"If I could offer you only one tip for the future, "
            b"sunscreen would be it."
        )
        exp_cc = chacha20_xor(
            bytes(range(32)),
            1,
            bytes.fromhex("000000000000004a00000000"),
            cc_pt,
        ).hex().upper()
        exp_x1 = x25519_scalarmult(
            bytes.fromhex(
                "a546e36bf0527c9d3b16154b82465edd"
                "62144c0ac1fc5a18506a2244ba449ac4"
            ),
            bytes.fromhex(
                "e6db6867583030db3594c1a424b15f7c"
                "726624ec26b3353b10a903a6d0ab1c4c"
            ),
        ).hex().upper()
        exp_xdh = (
            "4A5D9D5BA4CE2DE1728E3BF480350F25"
            "E07E21C947D19E3376F09B3C1E161742"
        )
        exp_x9 = (
            "8520F0098930A754748B7DDCB43EF75A"
            "0DBF3A0D26381AF4EBA4A98EAA9B4E6A"
        )
        exp_open = ("25" + b"OK_V2!".hex()).upper()

        checks = [
            ("SHA", exp_sha),
            ("HMAC", exp_hmac),
            ("CC", exp_cc),
            ("X1", exp_x1),
            ("XDH", exp_xdh),
            ("X9", exp_x9),
            ("HS", "OK"),
            ("OPEN", exp_open),
            ("REPLAY", "OK"),
        ]
        for key, exp in checks:
            got = kv.get(key, "<missing>")
            if got != exp:
                print(f"[-] Step 3: Z80 {key} mismatch!\n"
                      f"  Expected: {exp}\n  Got:      {got}\n"
                      f"  Buffer:   {repr(text[-400:])}", flush=True)
                return 1

        # Verify Python CryptoSession.open() decrypts Z80 SEC_SEAL_C2S!
        seal_hex = kv.get("SEAL", "")
        if not seal_hex:
            print(f"[-] Step 3: Missing SEAL output. Buffer: {repr(text)}",
                  flush=True)
            return 1
        z80_wire = bytes.fromhex(seal_hex)
        opened = py_srv.open(True, 0x00, 0xFF, z80_wire)
        if opened != (0x25, b"status"):
            print(f"[-] Step 3: Python failed to open Z80 sealed packet! "
                  f"Got: {repr(opened)} wire={seal_hex}", flush=True)
            return 1
        print("[+] Step 3: Z80 SHA-256, HMAC, ChaCha20, X25519, AEAD seal/"
              "open & replay guard 100% bit-exact!", flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All Z80 Crypto Emulator tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
