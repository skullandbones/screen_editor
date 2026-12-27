"""CP/NET-SEC v2.0 Host Cryptography (Zero External Dependencies).

Implements RFC 7748 X25519 ephemeral key agreement, RFC 8439 ChaCha20 stream
cipher, RFC 2104 HMAC-SHA256, HKDF-SHA256 session key derivation, and
Encrypt-then-MAC packet sealing/opening for DRI CP/NET FMT=0x82/0x83.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import struct
from dataclasses import dataclass
from typing import Optional, Tuple

FMT_SEC_REQ = 0x82
FMT_SEC_RESP = 0x83
FNC_SEC_KEYEX = 0x17
FNC_SEC_BDOS = 0x30

CAP_CRYPTO_V2 = 0x20
CAP_CRYPTO_REQ = 0x40
CAP_PSK_REQ = 0x80

AUTH_MODE_ENC_PASS = 0x03

SEC_PROTO_VER = 0x02
SEC_TAG_LEN = 8
SEC_HDR_OVERHEAD = 1 + 4  # sess_id (1B) + seq_u32 (4B)
SEC_MIN_PACKET = SEC_HDR_OVERHEAD + 1 + SEC_TAG_LEN

_P25519 = (1 << 255) - 19
_A24 = 121665
_X25519_BASE = bytes([9]) + bytes(31)
_CHACHA_CONST = (0x61707865, 0x3320646E, 0x79622D32, 0x6B206574)


# -----------------------------------------------------------------------------
# RFC 7748 X25519 Scalar Multiplication (Pure Python stdlib)
# -----------------------------------------------------------------------------
def _clamp_scalar(k: bytes) -> int:
    b = bytearray(k)
    b[0] &= 248
    b[31] &= 127
    b[31] |= 64
    return int.from_bytes(b, "little")


def _decode_u(u_bytes: bytes) -> int:
    b = bytearray(u_bytes)
    b[31] &= 127
    return int.from_bytes(b, "little") % _P25519


def _cswap(swap: int, x2: int, x3: int) -> Tuple[int, int]:
    if swap:
        return x3, x2
    return x2, x3


def x25519_scalarmult(scalar: bytes, u_coord: bytes) -> bytes:
    """Computes RFC 7748 X25519(scalar, u_coord) -> 32 little-endian bytes."""
    if len(scalar) != 32 or len(u_coord) != 32:
        raise ValueError("X25519 inputs must be 32 bytes")
    k = _clamp_scalar(scalar)
    x1 = _decode_u(u_coord)
    x2 = 1
    z2 = 0
    x3 = x1
    z3 = 1
    swap = 0
    p = _P25519

    for t in range(254, -1, -1):
        kt = (k >> t) & 1
        swap ^= kt
        x2, x3 = _cswap(swap, x2, x3)
        z2, z3 = _cswap(swap, z2, z3)
        swap = kt

        a = (x2 + z2) % p
        aa = (a * a) % p
        b = (x2 - z2) % p
        bb = (b * b) % p
        e = (aa - bb) % p
        c = (x3 + z3) % p
        d = (x3 - z3) % p
        da = (d * a) % p
        cb = (c * b) % p
        x3 = pow((da + cb) % p, 2, p)
        z3 = (x1 * pow((da - cb) % p, 2, p)) % p
        x2 = (aa * bb) % p
        z2 = (e * ((aa + (_A24 * e)) % p)) % p

    x2, x3 = _cswap(swap, x2, x3)
    z2, z3 = _cswap(swap, z2, z3)
    res = (x2 * pow(z2, p - 2, p)) % p
    return res.to_bytes(32, "little")


def x25519_keypair(priv: Optional[bytes] = None) -> Tuple[bytes, bytes]:
    """Generates ephemeral (priv_32B, pub_32B) X25519 keypair."""
    sk = priv if priv is not None else os.urandom(32)
    if len(sk) != 32:
        raise ValueError("X25519 private key must be 32 bytes")
    pk = x25519_scalarmult(sk, _X25519_BASE)
    return sk, pk


def x25519_shared_secret(priv: bytes, peer_pub: bytes) -> Optional[bytes]:
    """Computes X25519 shared secret; returns None on all-zero low-order pt."""
    ss = x25519_scalarmult(priv, peer_pub)
    if ss == bytes(32):
        return None
    return ss


# -----------------------------------------------------------------------------
# RFC 8439 ChaCha20 Stream Cipher (Pure Python stdlib)
# -----------------------------------------------------------------------------
def _rotl32(v: int, n: int) -> int:
    return ((v << n) | (v >> (32 - n))) & 0xFFFFFFFF


def _qround(st: list[int], a: int, b: int, c: int, d: int) -> None:
    st[a] = (st[a] + st[b]) & 0xFFFFFFFF
    st[d] = _rotl32(st[d] ^ st[a], 16)
    st[c] = (st[c] + st[d]) & 0xFFFFFFFF
    st[b] = _rotl32(st[b] ^ st[c], 12)
    st[a] = (st[a] + st[b]) & 0xFFFFFFFF
    st[d] = _rotl32(st[d] ^ st[a], 8)
    st[c] = (st[c] + st[d]) & 0xFFFFFFFF
    st[b] = _rotl32(st[b] ^ st[c], 7)


def chacha20_block(key: bytes, counter: int, nonce: bytes) -> bytes:
    """Generates one 64-byte RFC 8439 ChaCha20 keystream block."""
    if len(key) != 32 or len(nonce) != 12:
        raise ValueError("ChaCha20 requires 32B key and 12B nonce")
    k_words = struct.unpack("<8I", key)
    n_words = struct.unpack("<3I", nonce)
    init = list(_CHACHA_CONST) + list(k_words) + [
        counter & 0xFFFFFFFF, n_words[0], n_words[1], n_words[2],
    ]
    w = init[:]
    for _ in range(10):
        _qround(w, 0, 4, 8, 12)
        _qround(w, 1, 5, 9, 13)
        _qround(w, 2, 6, 10, 14)
        _qround(w, 3, 7, 11, 15)
        _qround(w, 0, 5, 10, 15)
        _qround(w, 1, 6, 11, 12)
        _qround(w, 2, 7, 8, 13)
        _qround(w, 3, 4, 9, 14)
    out = [(w[i] + init[i]) & 0xFFFFFFFF for i in range(16)]
    return struct.pack("<16I", *out)


def chacha20_xor(
    key: bytes, counter: int, nonce: bytes, data: bytes
) -> bytes:
    """Encrypts or decrypts arbitrary-length data using RFC 8439 ChaCha20."""
    out = bytearray(len(data))
    blk_ctr = counter & 0xFFFFFFFF
    for off in range(0, len(data), 64):
        ks = chacha20_block(key, blk_ctr, nonce)
        blk_ctr = (blk_ctr + 1) & 0xFFFFFFFF
        chunk = data[off:off + 64]
        for i, b in enumerate(chunk):
            out[off + i] = b ^ ks[i]
    return bytes(out)


# -----------------------------------------------------------------------------
# Transcript Hash, Key Schedule & Encrypt-then-MAC Session Context
# -----------------------------------------------------------------------------
def hmac_sha256(key: bytes, msg: bytes) -> bytes:
    """Computes 32-byte RFC 2104 HMAC-SHA256."""
    return hmac.new(key, msg, hashlib.sha256).digest()


def compute_transcript(
    cli_pub: bytes,
    srv_pub: bytes,
    cli_nonce: bytes,
    srv_nonce: bytes,
    host_fp: bytes,
    sid: int,
    sess_id: int,
) -> bytes:
    """Computes 32-byte CP/NET-SEC v2.0 handshake transcript hash T."""
    h = hashlib.sha256()
    h.update(b"CPNET-SEC-v2")
    h.update(cli_pub)
    h.update(srv_pub)
    h.update(cli_nonce)
    h.update(srv_nonce)
    h.update(host_fp)
    h.update(bytes([sid & 0xFF, sess_id & 0xFF]))
    return h.digest()


def derive_session_master(
    shared_secret: bytes,
    transcript: bytes,
    psk: Optional[bytes] = None,
) -> bytes:
    """Derives 32-byte master session key K_sess via HKDF-Extract."""
    ikm = shared_secret + (psk if psk else b"")
    return hmac_sha256(transcript, ikm)


def derive_subkeys(
    k_sess: bytes,
) -> Tuple[bytes, bytes, bytes, bytes]:
    """Derives (k_enc_c2s, k_mac_c2s, k_enc_s2c, k_mac_s2c) from K_sess."""
    k_enc_c2s = hmac_sha256(k_sess, b"c2s-enc\x01")
    k_mac_c2s = hmac_sha256(k_sess, b"c2s-mac\x01")
    k_enc_s2c = hmac_sha256(k_sess, b"s2c-enc\x01")
    k_mac_s2c = hmac_sha256(k_sess, b"s2c-mac\x01")
    return k_enc_c2s, k_mac_c2s, k_enc_s2c, k_mac_s2c


def compute_srv_proof(k_mac_s2c: bytes, transcript: bytes) -> bytes:
    """Computes 8-byte server key-confirmation proof."""
    return hmac_sha256(k_mac_s2c, b"srv-confirm" + transcript)[:8]


def build_nonce(is_c2s: bool, seq: int, sess_id: int) -> bytes:
    """Builds 12-byte ChaCha20 nonce: dir(4) || seq_u32(4) || sess_id(4)."""
    dir_b = b"C2S\x00" if is_c2s else b"S2C\x00"
    return dir_b + struct.pack("<II", seq & 0xFFFFFFFF, sess_id & 0xFF)


def build_aad(
    fmt: int, did: int, sid: int, sess_id: int, seq: int
) -> bytes:
    """Builds 8-byte associated data bound into HMAC-SHA256."""
    return struct.pack(
        "<BBBBI",
        fmt & 0xFF,
        did & 0xFF,
        sid & 0xFF,
        sess_id & 0xFF,
        seq & 0xFFFFFFFF,
    )


@dataclass
class CryptoSession:
    """Bidirectional CP/NET-SEC v2.0 AEAD state for one session."""

    sess_id: int
    k_sess: bytes
    k_enc_c2s: bytes
    k_mac_c2s: bytes
    k_enc_s2c: bytes
    k_mac_s2c: bytes
    host_fp: bytes
    tx_seq: int = 0
    rx_seq: int = 0

    @classmethod
    def from_master(
        cls,
        sess_id: int,
        k_sess: bytes,
        host_fp: bytes,
        tx_seq: int = 0,
        rx_seq: int = 0,
    ) -> "CryptoSession":
        ec, mc, es, ms = derive_subkeys(k_sess)
        return cls(
            sess_id=sess_id,
            k_sess=k_sess,
            k_enc_c2s=ec,
            k_mac_c2s=mc,
            k_enc_s2c=es,
            k_mac_s2c=ms,
            host_fp=host_fp,
            tx_seq=tx_seq,
            rx_seq=rx_seq,
        )

    def seal(
        self,
        is_c2s: bool,
        did: int,
        sid: int,
        inner_fnc: int,
        inner_payload: bytes,
    ) -> bytes:
        """Encrypts [inner_fnc || inner_payload] into FMT=0x82/0x83 body."""
        if self.tx_seq >= 0xFFFFFFFE:
            raise ValueError("Sequence counter exhausted; re-key required")
        self.tx_seq += 1
        seq = self.tx_seq
        fmt = FMT_SEC_REQ if is_c2s else FMT_SEC_RESP
        k_enc = self.k_enc_c2s if is_c2s else self.k_enc_s2c
        k_mac = self.k_mac_c2s if is_c2s else self.k_mac_s2c
        nonce = build_nonce(is_c2s, seq, self.sess_id)
        pt = bytes([inner_fnc & 0xFF]) + inner_payload
        ct = chacha20_xor(k_enc, 1, nonce, pt)
        aad = build_aad(fmt, did, sid, self.sess_id, seq)
        tag = hmac_sha256(k_mac, aad + ct)[:SEC_TAG_LEN]
        return (
            bytes([self.sess_id & 0xFF])
            + struct.pack("<I", seq)
            + ct
            + tag
        )

    def open(
        self,
        is_c2s: bool,
        did: int,
        sid: int,
        wire_payload: bytes,
    ) -> Optional[Tuple[int, bytes]]:
        """Authenticates and decrypts FMT=0x82/0x83 body (Encrypt-then-MAC)."""
        if len(wire_payload) < SEC_MIN_PACKET:
            return None
        pkt_sess = wire_payload[0]
        if pkt_sess != (self.sess_id & 0xFF):
            return None
        seq = struct.unpack_from("<I", wire_payload, 1)[0]
        if seq == 0 or seq <= self.rx_seq:
            return None
        ct = wire_payload[SEC_HDR_OVERHEAD:-SEC_TAG_LEN]
        got_tag = wire_payload[-SEC_TAG_LEN:]
        fmt = FMT_SEC_REQ if is_c2s else FMT_SEC_RESP
        k_enc = self.k_enc_c2s if is_c2s else self.k_enc_s2c
        k_mac = self.k_mac_c2s if is_c2s else self.k_mac_s2c
        aad = build_aad(fmt, did, sid, self.sess_id, seq)
        exp_tag = hmac_sha256(k_mac, aad + ct)[:SEC_TAG_LEN]
        if not hmac.compare_digest(got_tag, exp_tag):
            return None
        self.rx_seq = seq
        nonce = build_nonce(is_c2s, seq, self.sess_id)
        pt = chacha20_xor(k_enc, 1, nonce, ct)
        if not pt:
            return None
        return pt[0], pt[1:]


def load_strict_secret_file(
    path: str, expected_len: int = 32
) -> bytes:
    """Loads a 0600-enforced binary or hex secret file (e.g. PSK / host ID)."""
    st = os.stat(path)
    if st.st_mode & 0o077:
        raise PermissionError(
            f"Secret file '{path}' must not be group/world-accessible "
            f"(run: chmod 600 {path})"
        )
    with open(path, "rb") as fp:
        raw = fp.read()
    stripped = raw.strip()
    if len(stripped) == expected_len * 2:
        try:
            decoded = bytes.fromhex(stripped.decode("ascii"))
            if len(decoded) == expected_len:
                return decoded
        except (ValueError, UnicodeDecodeError):
            pass
    if len(raw) == expected_len:
        return raw
    raise ValueError(
        f"Secret file '{path}' must contain {expected_len} raw bytes or "
        f"{expected_len * 2} hex chars"
    )


def load_or_create_host_fp(host_id_file: Optional[str] = None) -> bytes:
    """Returns stable 8-byte Host ID fingerprint from seed file or random."""
    if host_id_file:
        if os.path.isfile(host_id_file):
            seed = load_strict_secret_file(host_id_file, expected_len=32)
        else:
            parent = os.path.dirname(os.path.abspath(host_id_file))
            if parent:
                os.makedirs(parent, exist_ok=True)
            seed = os.urandom(32)
            fd = os.open(
                host_id_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600
            )
            with os.fdopen(fd, "w", encoding="ascii") as fp:
                fp.write(seed.hex() + "\n")
    else:
        seed = os.urandom(32)
    return hashlib.sha256(seed).digest()[:8]


def format_host_fp(fp8: bytes) -> str:
    """Formats 8-byte Host ID fingerprint as 'XXXX-XXXX-XXXX-XXXX'."""
    hx = fp8[:8].hex().upper()
    return "-".join(hx[i:i + 4] for i in range(0, 16, 4))
