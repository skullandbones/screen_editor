# CP/NET-SEC v2.0 — End-to-End Authenticated Encryption Architecture

Authoritative cryptographic specification for all DRI CP/NET Extension Format
clients (`GIT.COM`, `GIT.PRL`, `TERM.PRL`) and host services
(`tests/hil/cpnet_server.py`, `tests/hil/cpnet_term.py`,
`tests/hil/cpnet_git.py`, `tools/hil_serial_bridge.py`).

---

## 1. Threat Model & Security Goals

CP/NET-SEC v2.0 eliminates credential theft, eavesdropping, packet forgery,
session hijacking, and replay attacks across the CP/NET 1.2 serial/TCP link:

1. **Forward Secrecy**: Ephemeral **X25519 (RFC 7748)** Diffie-Hellman key
   agreement per login session. Compromising CP/M media or host credentials
   later cannot decrypt previously captured traffic.
2. **Confidentiality & Integrity (Encrypt-then-MAC)**: Every post-keyex packet
   (including login credentials, Git commands, file transfers, and remote shell
   I/O) travels inside **`FMT=0x82` / `FMT=0x83`** encrypted with **ChaCha20
   (RFC 8439)** and authenticated with **HMAC-SHA256 (RFC 2104)** truncated to
   8 bytes (64-bit tag per packet) over header metadata, sequence counter, and
   ciphertext.
3. **Replay & Reordering Protection**: Strictly monotonic 32-bit unsigned
   sequence counters (`tx_seq`, `rx_seq`, starting at 1) per direction bound
   into both the ChaCha20 96-bit nonce and the HMAC-SHA256 input.
4. **MITM Resistance (TOFU + Optional PSK)**:
   - The host derives an 8-byte **Host ID Fingerprint** (`SHA256(host_id)[:8]`)
     from a persistent 32-byte host identity file (`--host-id-file`), binds it
     into the handshake transcript, and displays it on CP/M (`XXXX-XXXX-XXXX-
     XXXX`) for Trust-On-First-Use (TOFU) verification.
   - Optional **Pre-Shared Key (`--psk-file`)** mixes a 32-byte shared secret
     into HKDF-SHA256 key derivation (`CAP_PSK_REQ = 0x80`), providing
     cryptographic mutual authentication with immediate key-confirmation check
     (`srv_proof`).
5. **Zero Plaintext Fallback by Default**:
   - `cpnet_server.py` hard-rejects legacy `AUTH_MODE_WHITENED_PASS` (`0x01`)
     and plaintext `FMT=0x80` calls to `0x12..0x16` / `0x21..0x29` unless
     explicitly launched with `--allow-insecure-auth`.
   - Linux PAM remains permitted strictly inside the encrypted `FMT=0x82`
     tunnel; `--shell-auth-file` uses `scrypt` (`n=16384, r=8, p=1, dklen=32`)
     and enforces `0600` file permissions (refusing group/world-readable files).
6. **Hardware Entropy & RAM Hygiene**:
   - CP/M clients harvest real hardware entropy (Z80 `R` refresh register,
     16-bit inter-keystroke busy-wait timing counters, and RomWBW 50 Hz
     `SYSGET_TIMER`) into a SHA-256 entropy pool before generating ephemeral
     X25519 private scalars.
   - `PASS_BUF`, `PKT_BUF`, ephemeral `cli_priv`, and `shared_secret` are
     scrubbed unconditionally on every exit path (success, failure, timeout,
     and ESC abort).
7. **Localhost Bridge Default**:
   - `tools/hil_serial_bridge.py` defaults to `--host 127.0.0.1` instead of
     `0.0.0.0`, preventing unencrypted LAN exposure of Port A (`:7001`) and
     Port B (`:7002`) unless explicitly overridden.

---

## 2. Wire Protocol Specification

### 2.1 CP/NET Format & Function Codes

| Code | Name | Direction | Protection |
| :---: | :--- | :--- | :--- |
| `0x80` | `FMT_EXT_REQ` | C->H | Plain (`0x10`,`0x11`,`0x17`,`0x20`) |
| `0x81` | `FMT_EXT_RESP` | H->C | Plain (`0x10`,`0x11`,`0x17`,`0x20`) |
| `0x82` | `FMT_SEC_REQ` | C->H | AEAD (`0x12..0x16`, `0x20..0x29`) |
| `0x83` | `FMT_SEC_RESP` | H->C | AEAD (`0x12..0x16`, `0x20..0x29`) |
| `0x17` | `FNC_SEC_KEYEX` | Init | X25519 keyex (`FMT=0x80/0x81`) |

### 2.2 Capability Bits (`FNC_TERM_PROBE` `0x10` & `FNC_GIT_PROBE` `0x20`)

| Bit | Constant | Meaning |
| :---: | :--- | :--- |
| `0x01` | `CAP_ENABLED` | Service enabled |
| `0x02` | `CAP_PAM` | Linux PAM backend available |
| `0x04` | `CAP_AUTH_FILE` | Dedicated `--shell-auth-file` active |
| `0x08` | `CAP_AUTH_MANDATORY` | Mandatory auth required (GIT) |
| `0x10` | `CAP_RESUMED` | Volatile session resumed cleanly |
| `0x20` | `CAP_CRYPTO_V2` | CP/NET-SEC v2.0 X25519 + ChaCha20-HMAC supported |
| `0x40` | `CAP_CRYPTO_REQ` | Plaintext auth/RPCs rejected (v2.0 mandatory) |
| `0x80` | `CAP_PSK_REQ` | Host requires 32-byte PSK mixing |

### 2.3 X25519 Handshake (`FNC_SEC_KEYEX = 0x17`, `FMT=0x80/0x81`)

#### Client Request (`51 bytes`):
```text
Offset  Size  Field
------  ----  -----------------------------------------------------------
+0       1B   sub = 0x00 (KEYEX_INIT)
+1       1B   proto_ver = 0x02
+2       1B   cli_flags (bit 0: has_psk)
+3      32B   cli_pub = X25519(cli_priv, basepoint=9)
+35     16B   cli_nonce (16 random bytes from Z80 entropy pool)
```

#### Host Response (`83 bytes` on `TERM_OK`, or `[TERM_ERR_LOCKED, rem]`):
```text
Offset  Size  Field
------  ----  -----------------------------------------------------------
+0       1B   status = 0x00 (TERM_OK)
+1       1B   sess_id (1..250)
+2       1B   srv_flags (bit 0: psk_used, bit 1: auth_file_sha256_chal)
+3      32B   srv_pub = X25519(srv_priv, basepoint=9)
+35     16B   srv_nonce = os.urandom(16)
+51      8B   host_fp = SHA256(host_identity_bytes)[:8]
+59      8B   srv_proof = HMAC-SHA256(K_mac_s2c, "srv-confirm" || T)[:8]
+67     16B   user_salt (16B salt for SHA256_CHAL or dummy random bytes)
```

### 2.4 Transcript Hash & Key Schedule (HKDF-SHA256)

1. Shared secret: `SS = X25519(priv, peer_pub)` (32 bytes; all-zero output is
   strictly rejected per RFC 7748 Section 6.1).
2. Transcript hash `T` (32 bytes):
   ```text
   T = SHA256(
       "CPNET-SEC-v2" (12B) ||
       cli_pub        (32B) ||
       srv_pub        (32B) ||
       cli_nonce      (16B) ||
       srv_nonce      (16B) ||
       host_fp        (8B)  ||
       sid            (1B)  ||
       sess_id        (1B)
   )
   ```
3. Master session key `K_sess` (32 bytes):
   - Without PSK: `K_sess = HMAC-SHA256(key = T, msg = SS)`
   - With PSK: `K_sess = HMAC-SHA256(key = T, msg = SS || PSK_32B)`
4. Directional subkeys (derived deterministically from `K_sess`, 32 bytes each):
   ```text
   K_enc_c2s = HMAC-SHA256(K_sess, "c2s-enc\x01")
   K_mac_c2s = HMAC-SHA256(K_sess, "c2s-mac\x01")
   K_enc_s2c = HMAC-SHA256(K_sess, "s2c-enc\x01")
   K_mac_s2c = HMAC-SHA256(K_sess, "s2c-mac\x01")
   ```
5. Server key confirmation:
   ```text
   srv_proof = HMAC-SHA256(K_mac_s2c, "srv-confirm" || T)[:8]
   ```
   Client MUST verify `srv_proof` in constant time before transmitting
   credentials.

### 2.5 Encrypted Packet Envelope (`FMT=0x82` Request / `FMT=0x83` Response)

Outer CP/NET 1.2 header uses `fmt = 0x82` (client -> host) or `fmt = 0x83`
(host -> client) with outer `fnc = 0x00` so the real RPC opcode is hidden
inside the ciphertext.

```text
Offset      Size   Field
----------  -----  --------------------------------------------------------
+0           1B    sess_id (1..250)
+1           4B    seq (little-endian uint32, strictly monotonic >= 1)
+5          1+N B  ciphertext = ChaCha20(K_enc, ctr=1, nonce) XOR plaintext
                     where plaintext = [inner_fnc (1B) || inner_payload (N)]
+6+N         8B    tag = HMAC-SHA256(K_mac, AAD || ciphertext)[:8]
```

- **96-bit ChaCha20 Nonce (12 bytes)**:
  ```text
  dir_tag (4B: "C2S\x00" for 0x82, "S2C\x00" for 0x83) ||
  seq     (4B little-endian uint32)                    ||
  sess_id (1B) || 0x00, 0x00, 0x00 (3B)
  ```
- **Associated Authenticated Data (`AAD`, 8 bytes)**:
  ```text
  fmt (1B) || did (1B) || sid (1B) || sess_id (1B) || seq (4B LE)
  ```
- **Verification Order (Encrypt-then-MAC)**:
  1. Look up session by `(sid, sess_id)`.
  2. Reject if `seq <= last_rx_seq` (replay / wrap protection).
  3. Compute `expected_tag = HMAC-SHA256(K_mac, AAD || ciphertext)[:8]` and
     verify in constant time. Reject immediately on mismatch (never decrypt).
  4. Update `last_rx_seq = seq`, decrypt `plaintext` via ChaCha20 (`ctr=1`),
     and dispatch `(inner_fnc, inner_payload)`.
- **Maximum Inner Payload**: `112` bytes -> `1 + 4 + 1 + 112 + 8 = 126` bytes,
  fitting inside both 256-byte HBIOS and 128-byte BDOS 67 DMA limits.

### 2.6 Authentication Modes Inside `FMT=0x82` (`FNC_AUTH = 0x12`)

| Mode | Name | Usage |
| :---: | :--- | :--- |
| `0x01` | `WHITENED_PASS` | Legacy XOR (needs `--allow-insecure-auth`) |
| `0x02` | `SHA256_CHAL` | `HMAC(SHA256(salt\|\|pw), nonce\|\|sid\|\|sess)` |
| `0x03` | `ENC_PASS` | Password inside `FMT=0x82` tunnel (`scrypt` / PAM) |

- When `FMT=0x82` is active, `AUTH_MODE_ENC_PASS` (`0x03`) is protected end-to-
  end by X25519 + ChaCha20 + HMAC-SHA256, enabling `scrypt` verification on the
  host and Linux PAM without exposing plaintext bytes on the wire.
- `AUTH_MODE_ENC_PASS` (`0x03`) is unconditionally rejected if ever received in
  plaintext `FMT=0x80`.

---

## 3. Volatile `GIT.COM` Encrypted Session Cache (`CCP_BASE - 64`)

`GIT.COM` caches the active encrypted session in volatile Bank 0 RAM at
`SES_ADDR = ((0x0007) - 9) * 256 + 0xC0` (`0xCFC0..0xCFFF` on RomWBW, 64 B):

```text
Offset  Size  Field
------  ----  -----------------------------------------------------------
+0..3    4B   ASCII magic "GIT2" (47h, 49h, 54h, 32h)
+4       1B   Host SESS_ID (1..250)
+5       1B   flags (bit 0: ENC_V2_ACTIVE)
+6..9    4B   tx_seq (uint32 LE, last client->host encrypted sequence)
+10..13  4B   rx_seq (uint32 LE, last host->client encrypted sequence)
+14..21  8B   Host-issued opaque AUTH_TOKEN
+22..53 32B   K_sess (ephemeral session master key; NEVER password or PSK)
+54..61  8B   host_fp (verified Host ID fingerprint)
+62      1B   reserved (00h)
+63      1B   2's-complement 8-bit checksum (sum of bytes 0..63 == 0)
```

- On subsequent `GIT.COM` invocations, `GIT.COM` re-derives the 4 directional
  subkeys from `K_sess` (< 4 ms on Z80, zero X25519 delay) and sends
  `FNC_GIT_PROBE sub=1` **over `FMT=0x82`** so session resume is encrypted,
  authenticated, and replay-protected.
- On exit, `GIT.COM` updates `tx_seq` and `rx_seq` in `0xCFC0` so ChaCha20
  nonces remain strictly monotonic across commands.
- `GIT LOGOUT`, cold boot, HBIOS boot-timer rollback (`SYSGET_TIMER`), bridge
  restart, or idle TTL expiry (`--git-session-ttl`) invalidates and wipes the
  entire 64-byte record.

---

## 4. Implementation Components & Verification

1. **Host Crypto Module**: `tests/hil/cpnet_crypto.py` (zero-dependency pure
   Python stdlib RFC 7748 X25519, RFC 8439 ChaCha20, HKDF-SHA256, `FMT=0x82/83`
   AEAD seal/open) verified by `tests/test_cpnet_crypto.py`.
2. **Host Services & Bridge**: `tests/hil/cpnet_term.py`,
   `tests/hil/cpnet_server.py`, `tests/hil/cpnet_git.py`, and
   `tools/hil_serial_bridge.py` (`127.0.0.1` default, `--allow-insecure-auth`,
   `--psk-file`, `--host-id-file`, `scrypt` auth file with `0600` enforcement,
   redacted `-v` logs).
3. **Shared Z80 Crypto Library**: `tools/cpnet_crypto/cpnet_crypto.inc`
   (SHA-256, HMAC-SHA256, ChaCha20, X25519 Montgomery ladder with quarter-square
   acceleration, hardware entropy pool, and constant-time MAC compare) verified
   bit-for-bit against RFC test vectors on RomWBW Z80 emulator
   (`tests/test_z80_crypto_emu.py`).
4. **CP/M Clients**: `tools/git_cpm/git.asm` (`GIT.COM`), `plugins/git.asm`
   (`GIT.PRL`, 32K Far RAM slot), and `plugins/term.asm` (`TERM.PRL`, 32K Far
   RAM slot), verified end-to-end on RomWBW CP/M 2.2 emulator
   (`tests/test_cpnet_sec_e2e.py`).

---

## 5. Z80 Performance & `TERM.PRL` Interactive Latency Architecture

Full Encrypt-then-MAC (`ChaCha20` + `HMAC-SHA256`) on a 7.37 MHz Z80 requires
careful cryptographic and polling optimization to keep interactive BASH/`vi`
sessions responsive without weakening wire security:

1. **Precomputed HMAC-SHA256 Midstate Cache (`cpnet_crypto.inc`)**:
   - `SEC_DERIVE_SUBKEYS` precomputes the 4 constant 32-byte SHA-256 midstates
     (`SEC_C2S_IPAD`, `SEC_C2S_OPAD`, `SEC_S2C_IPAD`, `SEC_S2C_OPAD`; 128 B BSS,
     automatically scrubbed by `SEC_CLEAR_KEYS`).
   - `SEC_SEAL_C2S`, `SEC_OPEN_S2C`, and `SEC_VERIFY_SRV_PROOF` resume directly
     from these cached midstates (`HMAC_INIT_MID` / `HMAC_FINAL_MID`), halving
     per-round-trip `SHA256_COMPRESS` calls from **8 down to 4** with 100%
     RFC 2104 bit-for-bit equivalence across `TERM.PRL`, `GIT.PRL`, and
     `GIT.COM`.
2. **Register-Based SHA-256 & ChaCha20 Rotations (`cpnet_crypto.inc`)**:
   - `ROTR32_BE_N` and `SHR32_BE_N` load the 32-bit big-endian word into Z80
     registers `(L, H, E, D)` instead of shifting memory `(HL)` and rotate in
     the shortest direction (left-rotate for `rem = 5..7`, capping every
     SHA-256 bit-shift loop at `<= 3` iterations).
   - `CC_ROTL12` and `CC_ROTL7` in `CHACHA20_XOR` likewise load directly in
     ROTL8-permuted register order `(E, D, C, B)` and shift in registers,
     accelerating ChaCha20 quarter-rounds across `TERM.PRL`, `GIT.PRL`, and
     `GIT.COM`.
3. **Lossless PTY RLE Compression & 224 B Direct HBIOS RX Chunks**:
   - `FNC_TERM_OPEN` appends two backward-compatible optional bytes inside the
     encrypted request: `[OPEN_FLAGS, MAX_RX]`:
     - `OPEN_FLAG_RLE` (`0x01`): enables lossless RLE on PTY output
       (`FLAG_RX_RLE = 0x04` in `IO_FLAGS`; token `[0xFF, count(1..255), byte]`
       for runs `>= 4` or literal `0xFF`, used only when RLE packs more raw
       bytes than an uncompressed chunk). Compresses `vi` `120x40` empty-screen
       redraws (`5,111 B`, 88.7% spaces) by ~8.5×.
     - `MAX_RX`: `224` bytes in direct HBIOS UART 1 mode (`224 + 3 + 14 = 241`
       `<= 255` B frame limit) or `104` bytes in resident CP/NET BDOS 66/67
       mode (128 B DMA ceiling). Combined with RLE, a `120x40` `vi` redraw
       drops from ~50 RPCs down to ~3 RPCs.
4. **Opt-In Fast Plain I/O After Mandatory Encrypted Login**:
   - Login, X25519 key exchange, `FNC_TERM_AUTH`, `FNC_TERM_OPEN`,
     `FNC_GIT_PROBE` (resume/logout/mode negotiation) remain **strictly
     encrypted (`FMT=0x82/0x83`)** — credentials are never transmitted in
     plaintext.
   - **`TERM.PRL`**: In the Tier 2 Login Modal, the `I/O` field defaults to
     `[ Encrypted  ]`. Users on a physically trusted local serial link may
     opt-in by tabbing to `I/O` and pressing `Space` (`[ Fast Plain ]`), which
     sets `OPEN_FLAG_FAST_IO` (`0x02`) inside the encrypted `FNC_TERM_OPEN`.
     When authorized, the host permits unencrypted `FMT=0x80/0x81` strictly
     for `FNC_TERM_IO` (`0x14`), `FNC_TERM_RESIZE` (`0x15`), and
     `FNC_TERM_CLOSE` (`0x16`) matching that exact `(sid, session_id)`.
   - **`GIT.COM` Persistent `ENCRYPT=0|1` (`CONFIG.GIT`)**:
     - Defaults to `ENCRYPT=0` (login-only encryption: post-login `FNC_GIT_*`
       RPCs `0x21..0x29` use fast-plain `FMT=0x80/0x81` after `GIT.COM`
       authorizes `sub=4` inside encrypted `FNC_GIT_PROBE`).
     - Users toggle the persistent setting offline with `GIT ENCRYPT ON`
       (`ENCRYPT=1`, full `FMT=0x82/0x83` on every packet) or `GIT ENCRYPT OFF`
       (`ENCRYPT=0`). `cpnet_git.py` preserves `ENCRYPT=` in synthesized
       `CONFIG.GIT` and hard-rejects `FMT=0x80` for any unauthenticated or
       non-authorized `(sid, session_id)`.
   - Logout or disconnect immediately revokes fast-plain mode and requires
     fresh encrypted keyex/login.
5. **2 KB Console RX Ring Buffer & Paste Coalescing (`plugins/term.asm`)**:
   - `CON_RX_RING` (2,048 B in Far RAM BSS, overlaying handshake-only `QS_RAW`)
     actively drains RomWBW's ~32-byte UART RX queue via `PUMP_CON_RX` during
     `CRYPTO_YIELD` (twice per SHA-256 round and per ChaCha20 quarter-round
     under `CRYPTO_FAR_RAM`), Port B serial I/O, `BDOS 66/67` boundaries, and
     PTY echo / RLE expansion (`TIL_OUT_LP` / `TIL_RLE_LP`).
   - `TIL_KBD_LP` packs up to `MAX_TX_BURST = 96` bytes (`MAX_TX_ABS = 104`)
     with a brief `PASTE_SPIN_CNT = 80` (~1–2 ms) paste-coalescing window and
     atomic CSI/SS3 escape sequence coalescing (`TIL_COALESCE_ESC`).
6. **Adaptive Idle Poll Backoff (`plugins/term.asm`)**:
   - `IDLE_WAIT_KBD` backs off empty `TX_LEN = 0` polls progressively
     (`2 -> 4 -> 10 -> 25` ticks = `40 -> 80 -> 200 -> 500 ms`) while polling
     `CON_RX_HAS_DATA` continuously so any keypress wakes in `< 0.1 ms` and
     resets to `2 ticks`. This prevents the Z80 from sitting trapped inside an
     in-flight empty encrypted RPC when the user starts typing.
7. **Host PTY Response Coalescing (`tests/hil/cpnet_term.py`)**:
   - When `_handle_io` receives non-empty `tx_bytes`, `wait_for_output()` waits
     up to `35 ms` on a `threading.Event` notified by the PTY reader thread
     (plus a `5 ms` settle window once first bytes arrive), returning keystroke
     echo and refreshed shell prompts in the **same** `FNC_TERM_IO` reply
     instead of requiring a second encrypted round-trip.
8. **Terminal Paste Note (`vi` / `vim`)**:
   - `TERM.PRL` forwards xterm bracketed paste enable (`ESC[?2004h`) and
     coalesces `ESC[200~` / `ESC[201~` atomically. Pass-through serial clients
     (e.g. `picocom`) with full `vim` handle pasted code automatically; clients
     with an internal VT102 emulator (e.g. `minicom`) swallow `ESC[?2004h`, so
     use `:set paste` in `vi` before pasting indented source code.

---

## 6. ZX Spectrum Next Encrypted WiFi CP/NET (`FNC_SEC_BDOS = 0x30`)

ZX Spectrum Next systems running NextCPM (CP/M 3.0) communicate with a host
CP/NET server over the onboard ESP-01 WiFi UART (`$133B` TX/status, `$143B`
RX/prescaler, `$153B` UART select, `$163B` 8N1 framing; 512 B hardware RX FIFO;
video-timing prescaler via NextReg `$11`). Because ESP-01 AT TCP links
(`AT+CIPSTART="TCP",...` + `AT+CIPMODE=1` passthrough) carry plaintext TCP over
WiFi, all CP/NET traffic is wrapped end-to-end in **CP/NET-SEC v2.0**:

1. **Host TCP Listener (`--endpoint listen://[host]:<port>`)**:
   - `tests/hil/serial_driver.py` provides `TcpListenTransport` (inbound TCP
     listener with `SO_REUSEADDR`, `TCP_NODELAY`, and automatic accept loop on
     peer disconnect) launched via `./bridgeNextWiFi.sh`.
   - `tests/hil/cpnet_server.py` defaults `--require-crypto` to **ON** whenever
     `listen://` is configured, rejecting plaintext `FMT=0x00` BDOS frames and
     plaintext `FMT=0x80` post-keyex frames unless `--allow-insecure-wifi` is
     explicitly passed.
   - `allow_ext_auth = True` enables `FNC_SEC_KEYEX` (`0x17`) on file-only
     encrypted listeners without requiring `--enable-shell` or `--enable-git`.
2. **Encrypted BDOS Tunneling (`FNC_SEC_BDOS = 0x30` inside `FMT=0x82/0x83`)**:
   - Because classic CP/NET BDOS opcodes (`FNC 16..23` = `0x10..0x17`) collide
     with `FNC_TERM_PROBE..FNC_SEC_KEYEX`, encrypted BDOS packets encapsulate
     `[orig_bdos_fnc (1B) || orig_bdos_payload (N)]` inside `inner_fnc = 0x30`.
   - The largest BDOS payload (`FNC_WRITESEQ`: `1B user + 36B FCB + 128B data =
     165 B`) expands to `1 + 165 + 14 = 180 B <= 256 B`, fitting inside a single
     `FMT=0x82` frame with full ChaCha20 confidentiality and 8-byte HMAC-SHA256
     integrity + replay protection.
3. **Shared Volatile `"GIT2"` Session Cache (`CCP_BASE - 64`)**:
   - `NEXTWIFI.COM` (`tools/next_wifi/nextwifi.asm`) reads `WIFI.CFG` (`HOST=`,
     `PORT=7005`, `BAUD=9600..921600` with volatile `AT+UART_CUR` switching and
     `460800` recommended high-speed rate, optional `PSK=<64-hex>`), drives
     ESP-01 AT commands (`PROBE`, `JOIN`, `CONNECT [host [port [baud]]]`,
     `STATUS`, `CLOSE`), executes the X25519 key exchange + TOFU Host ID
     display + `srv_proof` verification once, and persists the 64-byte `"GIT2"`
     record (with `flags bit 1 = WIFI_ACTIVE` and byte 62 = server `DID`).
     `NEXTWIFI CLOSE` restores volatile `115200` bps cleanly.
   - **`CPNETW.COM`** (`tools/next_wifi/cpnetw.asm`, symmetric-only
     `CRYPTO_NO_X25519`), **`GITNEXT.COM`** (`tools/git_cpm/git.asm` built with
     `-DTARGET_NEXT_CPM`), and **`CPNETW.PRL`** (`plugins/cpnetw.asm`, 8 KB
     Slot 3 plugin for `SE_NEXT.COM` with `CRYPTO_NO_X25519` + `NW_MINIMAL`)
     all share and update the `"GIT2"` session cache and its monotonic
     `tx_seq`/`rx_seq` counters with zero RomWBW HBIOS dependencies.
