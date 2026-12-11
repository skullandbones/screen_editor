#!/usr/bin/env python3
"""RFC test-vector and AEAD security tests for CP/NET-SEC v2.0 host crypto.

Validates:
  1. RFC 7748 Section 6.1 X25519 test vectors (scalar mult, Alice/Bob ECDH,
     low-order all-zero shared secret rejection).
  2. RFC 8439 Section 2.3.2 & 2.4.2 ChaCha20 block & encryption test vectors.
  3. CP/NET-SEC v2.0 transcript hash, HKDF-SHA256 subkeys, PSK mismatch
     rejection, and server key-confirmation proof.
  4. Encrypt-then-MAC FMT=0x82/0x83 seal/open, bit-flip tamper rejection,
     sequence replay rejection, AAD header spoofing rejection, and direction
     confusion rejection.
  5. Strict 0600 permission enforcement on PSK and host identity files.
"""

from __future__ import annotations

import os
import stat
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_crypto import (  # noqa: E402
    AUTH_MODE_ENC_PASS,
    CAP_CRYPTO_REQ,
    CAP_CRYPTO_V2,
    CAP_PSK_REQ,
    CryptoSession,
    FNC_SEC_KEYEX,
    FMT_SEC_REQ,
    FMT_SEC_RESP,
    SEC_PROTO_VER,
    chacha20_block,
    chacha20_xor,
    compute_srv_proof,
    compute_transcript,
    derive_session_master,
    format_host_fp,
    hmac_sha256,
    load_or_create_host_fp,
    load_strict_secret_file,
    x25519_keypair,
    x25519_scalarmult,
    x25519_shared_secret,
)
from tests.hil.cpnet_git import (  # noqa: E402
    CAP_RESUMED,
    CpnetGitService,
    FNC_GIT_INIT_REPO,
    FNC_GIT_PROBE,
    FNC_GIT_SYNC_META,
    GIT_ERR_AUTH,
    GIT_OK,
)
from tests.hil.cpnet_term import (  # noqa: E402
    AUTH_MODE_SHA256_CHAL,
    AUTH_MODE_WHITENED_PASS,
    CpnetTermService,
    FNC_TERM_AUTH,
    FNC_TERM_CHALLENGE,
    FNC_TERM_OPEN,
    TERM_ERR_AUTH,
    TERM_OK,
    create_auth_file_entry,
)


def run_tests() -> bool:
    t0 = time.monotonic()

    # ---- Step 1: RFC 7748 Section 6.1 X25519 test vectors ----
    print("[*] Step 1: Verifying RFC 7748 X25519 test vectors...", flush=True)
    # Vector 1 (RFC 7748 Section 5.2)
    s1 = bytes.fromhex(
        "a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4"
    )
    u1 = bytes.fromhex(
        "e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c"
    )
    e1 = bytes.fromhex(
        "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552"
    )
    g1 = x25519_scalarmult(s1, u1)
    if g1 != e1:
        print(f"[-] Step 1: RFC 7748 vector 1 mismatch. Buffer: {g1.hex()}",
              flush=True)
        return False

    # Vector 2 (RFC 7748 Section 5.2)
    s2 = bytes.fromhex(
        "4b66e9d4d1b4673c5ad22691957d6af5c11b6421e0ea01d42ca4169e7918ba0d"
    )
    u2 = bytes.fromhex(
        "e5210f12786811d3f4b7959d0538ae2c31dbe7106fc03c3efc4cd549c715a493"
    )
    e2 = bytes.fromhex(
        "95cbde9476e8907d7aade45cb4b873f88b595a68799fa152e6f8f7647aac7957"
    )
    g2 = x25519_scalarmult(s2, u2)
    if g2 != e2:
        print(f"[-] Step 1: RFC 7748 vector 2 mismatch. Buffer: {g2.hex()}",
              flush=True)
        return False

    # Alice & Bob Diffie-Hellman (RFC 7748 Section 6.1)
    a_sk = bytes.fromhex(
        "77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a"
    )
    a_pk_exp = bytes.fromhex(
        "8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a"
    )
    b_sk = bytes.fromhex(
        "5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb"
    )
    b_pk_exp = bytes.fromhex(
        "de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f"
    )
    ss_exp = bytes.fromhex(
        "4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742"
    )
    _, a_pk = x25519_keypair(a_sk)
    _, b_pk = x25519_keypair(b_sk)
    ss_a = x25519_shared_secret(a_sk, b_pk)
    ss_b = x25519_shared_secret(b_sk, a_pk)
    if a_pk != a_pk_exp or b_pk != b_pk_exp or ss_a != ss_exp or ss_b != ss_exp:
        print(f"[-] Step 1: RFC 7748 DH mismatch. Buffer: {repr((a_pk, b_pk))}",
              flush=True)
        return False

    # Low-order point (all-zero) MUST return None
    if x25519_shared_secret(a_sk, bytes(32)) is not None:
        print("[-] Step 1: Low-order point not rejected!", flush=True)
        return False
    print("[+] Step 1: RFC 7748 X25519 vectors & low-order rejection OK.",
          flush=True)

    # ---- Step 2: RFC 8439 ChaCha20 test vectors ----
    print("[*] Step 2: Verifying RFC 8439 ChaCha20 test vectors...",
          flush=True)
    cc_key = bytes(range(32))
    cc_nonce1 = bytes.fromhex("000000090000004a00000000")
    blk = chacha20_block(cc_key, 1, cc_nonce1)
    blk_exp = bytes.fromhex(
        "10f1e7e4d13b5915500fdd1fa32071c4"
        "c7d1f4c733c068030422aa9ac3d46c4e"
        "d2826446079faa0914c2d705d98b02a2"
        "b5129cd1de164eb9cbd083e8a2503c4e"
    )
    if blk != blk_exp:
        print(f"[-] Step 2: RFC 8439 block mismatch. Buffer: {blk.hex()}",
              flush=True)
        return False

    cc_nonce2 = bytes.fromhex("000000000000004a00000000")
    pt = (
        b"Ladies and Gentlemen of the class of '99: "
        b"If I could offer you only one tip for the future, "
        b"sunscreen would be it."
    )
    ct_exp = bytes.fromhex(
        "6e2e359a2568f98041ba0728dd0d6981"
        "e97e7aec1d4360c20a27afccfd9fae0b"
        "f91b65c5524733ab8f593dabcd62b357"
        "1639d624e65152ab8f530c359f0861d8"
        "07ca0dbf500d6a6156a38e088a22b65e"
        "52bc514d16ccf806818ce91ab7793736"
        "5af90bbf74a35be6b40b8eedf2785e42"
        "874d"
    )
    ct = chacha20_xor(cc_key, 1, cc_nonce2, pt)
    if ct != ct_exp or chacha20_xor(cc_key, 1, cc_nonce2, ct) != pt:
        print(f"[-] Step 2: RFC 8439 encryption mismatch. Buffer: {ct.hex()}",
              flush=True)
        return False
    print("[+] Step 2: RFC 8439 ChaCha20 block & stream vectors OK.",
          flush=True)

    # ---- Step 3: Handshake transcript, HKDF subkeys & PSK check ----
    print("[*] Step 3: Verifying transcript, HKDF subkeys & PSK binding...",
          flush=True)
    c_sk, c_pk = x25519_keypair()
    s_sk, s_pk = x25519_keypair()
    c_n = os.urandom(16)
    s_n = os.urandom(16)
    fp = load_or_create_host_fp()
    psk = os.urandom(32)
    t = compute_transcript(c_pk, s_pk, c_n, s_n, fp, 0xFF, 7)
    ss1 = x25519_shared_secret(c_sk, s_pk)
    ss2 = x25519_shared_secret(s_sk, c_pk)
    assert ss1 is not None and ss1 == ss2
    k_c = derive_session_master(ss1, t, psk=psk)
    k_s = derive_session_master(ss2, t, psk=psk)
    k_bad = derive_session_master(ss1, t, psk=os.urandom(32))
    if k_c != k_s or k_c == k_bad:
        print("[-] Step 3: Session key derivation mismatch!", flush=True)
        return False
    cli = CryptoSession.from_master(7, k_c, fp)
    srv = CryptoSession.from_master(7, k_s, fp)
    bad = CryptoSession.from_master(7, k_bad, fp)
    p_srv = compute_srv_proof(srv.k_mac_s2c, t)
    p_cli = compute_srv_proof(cli.k_mac_s2c, t)
    p_bad = compute_srv_proof(bad.k_mac_s2c, t)
    if p_srv != p_cli or p_srv == p_bad or len(format_host_fp(fp)) != 19:
        print("[-] Step 3: Server key confirmation proof mismatch!", flush=True)
        return False
    print("[+] Step 3: Transcript, HKDF, PSK binding, and proof OK.",
          flush=True)

    # ---- Step 4: Encrypt-then-MAC seal/open, tamper & replay defense ----
    print("[*] Step 4: Testing AEAD seal/open, tamper, replay & AAD checks...",
          flush=True)
    wire1 = cli.seal(True, 0x00, 0xFF, 0x25, b"\x07\x01status")
    opened = srv.open(True, 0x00, 0xFF, wire1)
    if opened != (0x25, b"\x07\x01status"):
        print(f"[-] Step 4: Valid seal/open failed. Buffer: {repr(opened)}",
              flush=True)
        return False
    # Replay of wire1 MUST fail
    if srv.open(True, 0x00, 0xFF, wire1) is not None:
        print("[-] Step 4: Replay attack was NOT blocked!", flush=True)
        return False
    # Seal packet 2 and test tampering on ciphertext, tag, and AAD
    wire2 = cli.seal(True, 0x00, 0xFF, 0x25, b"\x07\x01diff")
    tampered_ct = bytearray(wire2)
    tampered_ct[6] ^= 0x01
    tampered_tag = bytearray(wire2)
    tampered_tag[-1] ^= 0x80
    if srv.open(True, 0x00, 0xFF, bytes(tampered_ct)) is not None:
        print("[-] Step 4: Ciphertext tamper was NOT rejected!", flush=True)
        return False
    if srv.open(True, 0x00, 0xFF, bytes(tampered_tag)) is not None:
        print("[-] Step 4: MAC tag tamper was NOT rejected!", flush=True)
        return False
    if srv.open(True, 0x00, 0xFE, wire2) is not None:
        print("[-] Step 4: SID AAD spoof was NOT rejected!", flush=True)
        return False
    if srv.open(False, 0x00, 0xFF, wire2) is not None:
        print("[-] Step 4: Direction confusion was NOT rejected!", flush=True)
        return False
    # Genuine wire2 must still open (rx_seq must not advance on failed MAC!)
    if srv.open(True, 0x00, 0xFF, wire2) != (0x25, b"\x07\x01diff"):
        print("[-] Step 4: Valid packet 2 rejected after tamper probe!",
              flush=True)
        return False
    # Server -> Client direction
    resp_w = srv.seal(False, 0xFF, 0x00, 0x25, b"\x00\x00ok")
    if cli.open(False, 0xFF, 0x00, resp_w) != (0x25, b"\x00\x00ok"):
        print("[-] Step 4: Server->Client AEAD roundtrip failed!", flush=True)
        return False
    print("[+] Step 4: AEAD seal/open, tamper, replay, and AAD guards OK.",
          flush=True)

    # ---- Step 5: Strict 0600 secret file permission enforcement ----
    print("[*] Step 5: Testing 0600 secret file enforcement...", flush=True)
    with tempfile.TemporaryDirectory(prefix="cpnet_sec_") as tmp:
        fp_path = os.path.join(tmp, "host.id")
        fp_a = load_or_create_host_fp(fp_path)
        fp_b = load_or_create_host_fp(fp_path)
        mode = stat.S_IMODE(os.stat(fp_path).st_mode)
        if fp_a != fp_b or mode != 0o600:
            print(f"[-] Step 5: Host ID persistence/mode failed: {oct(mode)}",
                  flush=True)
            return False
        os.chmod(fp_path, 0o644)
        rejected = False
        try:
            load_strict_secret_file(fp_path)
        except PermissionError:
            rejected = True
        if not rejected:
            print("[-] Step 5: World-readable secret file was NOT rejected!",
                  flush=True)
            return False
    print("[+] Step 5: Strict 0600 secret file enforcement verified.",
          flush=True)

    # ---- Step 6: Hard rejection of legacy plaintext auth by default ----
    print("[*] Step 6: Verifying strict default rejection of legacy "
          "plaintext auth...", flush=True)
    with tempfile.TemporaryDirectory(prefix="cpnet_srv_sec_") as tmp:
        auth_p = os.path.join(tmp, "auth.txt")
        with open(auth_p, "w", encoding="utf-8") as fp:
            fp.write(create_auth_file_entry("alice", "S3cr3tPass!"))
        os.chmod(auth_p, 0o600)
        term = CpnetTermService(
            enabled=True,
            allowed_user="alice",
            auth_file=auth_p,
            fail_delay_s=0.0,
            allow_ext_auth=True,
        )
        git = CpnetGitService(
            enabled=True, git_root=tmp, term_service=term
        )
        sid = 0xFF
        r_probe = git.handle_payload(sid, FNC_GIT_PROBE, bytes([0]))
        if not (r_probe[5] & CAP_CRYPTO_V2) or not (
            r_probe[5] & CAP_CRYPTO_REQ
        ):
            print(f"[-] Step 6: Missing crypto caps: 0x{r_probe[5]:02X}",
                  flush=True)
            return False
        r_ch = term.handle_payload(sid, FNC_TERM_CHALLENGE, bytes([0]))
        r_op = term.handle_payload(sid, FNC_TERM_OPEN, bytes([1, 80, 24, 0]))
        r_gm = git.handle_payload(sid, FNC_GIT_SYNC_META, bytes([1, 0, 0, 0]))
        if (
            r_ch[0] != TERM_ERR_AUTH
            or r_op[0] != TERM_ERR_AUTH
            or r_gm[0] != GIT_ERR_AUTH
        ):
            print(f"[-] Step 6: Plaintext calls not blocked: "
                  f"{repr((r_ch, r_op, r_gm))}", flush=True)
            return False
        print("[+] Step 6: Legacy plaintext challenge/open/git hard-rejected.",
              flush=True)

        # ---- Step 7: Full X25519 + scrypt + FMT=0x82/0x83 GIT flow ----
        print("[*] Step 7: Testing X25519 keyex, scrypt auth, encrypted "
              "GIT RPCs & resume...", flush=True)
        # Verify insecure 0644 auth file is refused
        os.chmod(auth_p, 0o644)
        c_sk, c_pk = x25519_keypair()
        c_n = os.urandom(16)
        kx_req = bytes([0, SEC_PROTO_VER, 0]) + c_pk + c_n
        kx_rsp = term.handle_payload(sid, FNC_SEC_KEYEX, kx_req)
        if kx_rsp[0] != TERM_OK or len(kx_rsp) != 83:
            print(f"[-] Step 7: Keyex failed: {repr(kx_rsp)}", flush=True)
            return False
        sess_id = kx_rsp[1]
        s_pk = kx_rsp[3:35]
        s_n = kx_rsp[35:51]
        h_fp = kx_rsp[51:59]
        s_prf = kx_rsp[59:67]
        ss = x25519_shared_secret(c_sk, s_pk)
        assert ss is not None
        tr = compute_transcript(c_pk, s_pk, c_n, s_n, h_fp, sid, sess_id)
        k_m = derive_session_master(ss, tr)
        cli_s = CryptoSession.from_master(sess_id, k_m, h_fp)
        if compute_srv_proof(cli_s.k_mac_s2c, tr) != s_prf:
            print("[-] Step 7: Server proof verification failed!", flush=True)
            return False

        # Auth over FMT=0x82 fails while auth_p is 0644
        u_b = b"alice"
        p_b = b"S3cr3tPass!"
        auth_inner = (
            bytes([sess_id, AUTH_MODE_ENC_PASS, len(u_b)])
            + u_b
            + bytes([len(p_b)])
            + p_b
        )
        wire_a1 = cli_s.seal(True, 0, sid, FNC_TERM_AUTH, auth_inner)
        op1 = term.open_secure_packet(sid, 0, wire_a1)
        assert op1 is not None
        r_a1 = term.handle_payload(sid, op1[1], op1[2], encrypted=True)
        if r_a1[0] != TERM_ERR_AUTH:
            print(f"[-] Step 7: 0644 auth file was NOT rejected: {r_a1!r}",
                  flush=True)
            return False

        # Fix perms to 0600 -> encrypted scrypt auth succeeds
        os.chmod(auth_p, 0o600)
        wire_a2 = cli_s.seal(True, 0, sid, FNC_TERM_AUTH, auth_inner)
        op2 = term.open_secure_packet(sid, 0, wire_a2)
        assert op2 is not None
        r_a2 = term.handle_payload(sid, op2[1], op2[2], encrypted=True)
        if r_a2[0] != TERM_OK or len(r_a2) != 10:
            print(f"[-] Step 7: Encrypted scrypt auth failed: {r_a2!r}",
                  flush=True)
            return False
        tok8 = r_a2[2:10]
        # Verify plaintext FMT=0x80 AUTH_MODE_ENC_PASS is rejected
        r_plain_ep = term.handle_payload(
            sid, FNC_TERM_AUTH, auth_inner, encrypted=False
        )
        if r_plain_ep[0] != TERM_ERR_AUTH:
            print("[-] Step 7: Plaintext ENC_PASS was NOT rejected!",
                  flush=True)
            return False

        # Encrypted GIT_INIT_REPO -> encrypted GIT_PROBE sub=1 resume -> logout
        init_pl = bytes([sess_id, 4]) + b"DEMO" + bytes([4]) + b"demo"
        w_init = cli_s.seal(True, 0, sid, FNC_GIT_INIT_REPO, init_pl)
        op_i = term.open_secure_packet(sid, 0, w_init)
        assert op_i is not None
        r_i = git.handle_payload(sid, op_i[1], op_i[2], encrypted=True)
        if r_i != bytes([GIT_OK]):
            print(f"[-] Step 7: Encrypted GIT_INIT failed: {r_i!r}",
                  flush=True)
            return False

        # Plaintext resume probe MUST NOT set CAP_RESUMED
        res_pl = bytes([1, sess_id]) + tok8 + (1000).to_bytes(4, "little")
        r_pr_plain = git.handle_payload(
            sid, FNC_GIT_PROBE, res_pl, encrypted=False
        )
        if r_pr_plain[5] & CAP_RESUMED:
            print("[-] Step 7: Plaintext session resume was NOT blocked!",
                  flush=True)
            return False
        # Encrypted resume probe MUST set CAP_RESUMED
        w_res = cli_s.seal(True, 0, sid, FNC_GIT_PROBE, res_pl)
        op_r = term.open_secure_packet(sid, 0, w_res)
        assert op_r is not None
        r_pr_enc = git.handle_payload(sid, op_r[1], op_r[2], encrypted=True)
        if not (r_pr_enc[5] & CAP_RESUMED):
            print(f"[-] Step 7: Encrypted resume failed: {r_pr_enc!r}",
                  flush=True)
            return False
        print("[+] Step 7: X25519 + scrypt + encrypted GIT RPCs & resume OK.",
              flush=True)

        # ---- Step 8: Optional PSK mutual auth & SHA256_CHAL mode ----
        print("[*] Step 8: Testing PSK mutual auth & SHA256_CHAL (0x02)...",
              flush=True)
        import hashlib
        salt16 = os.urandom(16)
        dig32 = hashlib.sha256(salt16 + b"ChalPass!").digest()
        sha_auth = os.path.join(tmp, "sha_auth.txt")
        with open(sha_auth, "w", encoding="utf-8") as fp:
            fp.write(f"alice:{salt16.hex()}:{dig32.hex()}\n")
        os.chmod(sha_auth, 0o600)
        psk32 = os.urandom(32)
        term_psk = CpnetTermService(
            enabled=True,
            allowed_user="alice",
            auth_file=sha_auth,
            fail_delay_s=0.0,
            psk=psk32,
        )
        if not (term_psk._caps_byte() & CAP_PSK_REQ):
            print("[-] Step 8: Missing CAP_PSK_REQ bit!", flush=True)
            return False
        c2_sk, c2_pk = x25519_keypair()
        c2_n = os.urandom(16)
        kx2 = term_psk.handle_payload(
            sid, FNC_SEC_KEYEX, bytes([0, SEC_PROTO_VER, 1]) + c2_pk + c2_n
        )
        sid2 = kx2[1]
        s2_flags = kx2[2]
        s2_pk = kx2[3:35]
        s2_n = kx2[35:51]
        h2_fp = kx2[51:59]
        s2_prf = kx2[59:67]
        u2_salt = kx2[67:83]
        if not (s2_flags & 0x03) or u2_salt != salt16:
            print(f"[-] Step 8: PSK/SHA256_CHAL flags mismatch: {s2_flags}",
                  flush=True)
            return False
        ss2 = x25519_shared_secret(c2_sk, s2_pk)
        assert ss2 is not None
        tr2 = compute_transcript(c2_pk, s2_pk, c2_n, s2_n, h2_fp, sid, sid2)
        # Wrong PSK must fail srv_proof
        k_wrong = derive_session_master(ss2, tr2, psk=os.urandom(32))
        if compute_srv_proof(
            CryptoSession.from_master(sid2, k_wrong, h2_fp).k_mac_s2c, tr2
        ) == s2_prf:
            print("[-] Step 8: Wrong PSK matched srv_proof!", flush=True)
            return False
        # Matching PSK + zero-plaintext AUTH_MODE_SHA256_CHAL succeeds
        k_good = derive_session_master(ss2, tr2, psk=psk32)
        cli2 = CryptoSession.from_master(sid2, k_good, h2_fp)
        if compute_srv_proof(cli2.k_mac_s2c, tr2) != s2_prf:
            print("[-] Step 8: Valid PSK failed srv_proof!", flush=True)
            return False
        chal_mac = hmac_sha256(
            hashlib.sha256(u2_salt + b"ChalPass!").digest(),
            s2_n + bytes([sid, sid2]),
        )
        chal_pl = (
            bytes([sid2, AUTH_MODE_SHA256_CHAL, 5])
            + b"alice"
            + bytes([32])
            + chal_mac
        )
        w_ch = cli2.seal(True, 0, sid, FNC_TERM_AUTH, chal_pl)
        op_c = term_psk.open_secure_packet(sid, 0, w_ch)
        assert op_c is not None
        r_c = term_psk.handle_payload(sid, op_c[1], op_c[2], encrypted=True)
        if r_c[0] != TERM_OK:
            print(f"[-] Step 8: SHA256_CHAL auth failed: {r_c!r}", flush=True)
            return False
        print("[+] Step 8: PSK mutual auth and SHA256_CHAL (0x02) verified.",
              flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All CP/NET-SEC v2.0 Crypto tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
