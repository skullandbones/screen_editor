#!/usr/bin/env python3
"""
tests/test_cpnet_git_proto.py - Unit Tests for CP/NET-GIT v1.0 Host Service

Validates FMT=0x80/0x81 CP/NET-GIT (FNC=0x20..0x27) protocol and security:
  1. Mandatory authentication via shared FNC=0x11/0x12 handshake while
     keeping remote shell disabled when enable_shell=False.
  2. GIT_INIT_REPO creation, single-repo CONFIG.GIT seeding, and traversal
     rejection.
  3. Strict uppercase 8.3 filename filtering (lowercase/subdirs ignored).
  4. Hybrid CONFIG.GIT synthesis and git ls-files FILES.GIT generation
     across multiple repositories including SUBDIR= mapping.
  5. Full PUT/EXEC/READ_OUT/HASH_LIST/GET round-trip with SE.COM GITMSG.TMP
     comment stripping, CRLF<->LF + 0x1A handling, and binary preservation.
  6. Cross-repo filename collision detection and overwrite blocking.
  7. Command security allowlist blocking dangerous git config overrides.
"""

import os
import struct
import subprocess
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_git import (
    CAP_AUTH_MANDATORY,
    CAP_RESUMED,
    CpnetGitService,
    FLAG_EXEC_MUTATED,
    FLAG_HAS_COLLISIONS,
    FLAG_MORE_DATA,
    FNC_GIT_EXEC,
    FNC_GIT_GET_FILE,
    FNC_GIT_HASH_LIST,
    FNC_GIT_INIT_REPO,
    FNC_GIT_PROBE,
    FNC_GIT_PUT_FILE,
    FNC_GIT_READ_OUT,
    FNC_GIT_SYNC_META,
    GIT_ERR_AUTH,
    GIT_ERR_BAD_CMD,
    GIT_ERR_BAD_REPO,
    GIT_ERR_COLLISION,
    GIT_ERR_CRC,
    GIT_OK,
    crc32_u32,
    is_eligible_cpm_83,
    name_to_fcb11,
)
from tests.hil.cpnet_term import (
    AUTH_MODE_WHITENED_PASS,
    CAP_ENABLED,
    CpnetTermService,
    FNC_TERM_AUTH,
    FNC_TERM_CHALLENGE,
    FNC_TERM_OPEN,
    TERM_ERR_DISABLED,
    TERM_OK,
    create_auth_file_entry,
)


def whiten(pw: str, nonce: bytes) -> bytes:
    raw = pw.encode("utf-8")
    return bytes(b ^ nonce[i % len(nonce)] for i, b in enumerate(raw))


def authenticate(
    term: CpnetTermService, sid: int, user: str, pw: str
) -> int:
    r_ch = term.handle_payload(sid, FNC_TERM_CHALLENGE, b"")
    assert r_ch[0] == TERM_OK, f"Challenge failed: {r_ch!r}"
    sess_id = r_ch[1]
    nonce = r_ch[2:18]
    ub = user.encode("ascii")
    cred = whiten(pw, nonce)
    pl = bytes([sess_id, AUTH_MODE_WHITENED_PASS, len(ub)]) + ub + bytes(
        [len(cred)]
    ) + cred
    r_au = term.handle_payload(sid, FNC_TERM_AUTH, pl)
    assert r_au[0] == TERM_OK, f"Auth failed: {r_au!r}"
    return sess_id


def read_meta(
    git_srv: CpnetGitService, sid: int, sess_id: int, which: int, tag: str = ""
) -> tuple:
    buf = bytearray()
    offset = 0
    has_col = False
    while True:
        req = (
            bytes([sess_id, which])
            + struct.pack("<H", offset)
            + tag.encode("ascii")
            + b"\x00"
        )
        resp = git_srv.handle_payload(sid, FNC_GIT_SYNC_META, req)
        assert resp[0] == GIT_OK, f"SYNC_META failed: {resp!r}"
        flags = resp[1]
        if flags & FLAG_HAS_COLLISIONS:
            has_col = True
        chunk = resp[4:]
        buf.extend(chunk)
        offset += len(chunk)
        if not (flags & FLAG_MORE_DATA):
            break
    return bytes(buf), has_col


def put_file(
    git_srv: CpnetGitService,
    sid: int,
    sess_id: int,
    tag: str,
    fname: str,
    data: bytes,
    bad_crc: bool = False,
) -> int:
    tb = tag.encode("ascii")
    r0 = git_srv.handle_payload(
        sid,
        FNC_GIT_PUT_FILE,
        bytes([sess_id, 0, len(tb)]) + tb + name_to_fcb11(fname),
    )
    if r0[0] != GIT_OK:
        return r0[0]
    for off in range(0, len(data), 100):
        r1 = git_srv.handle_payload(
            sid, FNC_GIT_PUT_FILE, bytes([sess_id, 1]) + data[off:off + 100]
        )
        if r1[0] != GIT_OK:
            return r1[0]
    crc = crc32_u32(data) ^ (0x12345678 if bad_crc else 0)
    r2 = git_srv.handle_payload(
        sid, FNC_GIT_PUT_FILE, bytes([sess_id, 2]) + struct.pack("<I", crc)
    )
    return r2[0]


def get_file(
    git_srv: CpnetGitService, sid: int, sess_id: int, tag: str, fname: str
) -> bytes:
    tb = tag.encode("ascii")
    r0 = git_srv.handle_payload(
        sid,
        FNC_GIT_GET_FILE,
        bytes([sess_id, 0, len(tb)]) + tb + name_to_fcb11(fname),
    )
    assert r0[0] == GIT_OK, f"GET open failed: {r0!r}"
    size, exp_crc = struct.unpack_from("<II", r0, 1)
    buf = bytearray()
    off = 0
    while True:
        r1 = git_srv.handle_payload(
            sid,
            FNC_GIT_GET_FILE,
            bytes([sess_id, 1]) + struct.pack("<I", off),
        )
        assert r1[0] == GIT_OK, f"GET chunk failed: {r1!r}"
        flags = r1[1]
        chunk = r1[2:]
        buf.extend(chunk)
        off += len(chunk)
        if not (flags & FLAG_MORE_DATA):
            break
    out = bytes(buf)
    assert len(out) == size, f"Size mismatch: {len(out)} != {size}"
    assert crc32_u32(out) == exp_crc, "CRC32 mismatch on download"
    return out


def exec_git(
    git_srv: CpnetGitService,
    sid: int,
    sess_id: int,
    tag: str,
    cmd: str,
    body: bytes = b"",
    cflags: int = 0,
) -> tuple:
    if body:
        cflags |= 0x01
        for i in range(0, len(body), 100):
            rst = 1 if i == 0 else 0
            rb = git_srv.handle_payload(
                sid, FNC_GIT_EXEC, bytes([sess_id, 0, rst]) + body[i:i + 100]
            )
            assert rb[0] == GIT_OK
    tb = tag.encode("ascii")
    r = git_srv.handle_payload(
        sid,
        FNC_GIT_EXEC,
        bytes([sess_id, 1, cflags, len(tb)]) + tb + cmd.encode("utf-8"),
    )
    if r[0] != GIT_OK:
        return r[0], 0, 0, "", b""
    exit_rc = r[1]
    out_flags = r[2]
    blen = r[3]
    branch = r[4:4 + blen].decode("ascii", errors="ignore")
    out = bytearray()
    off = 0
    while out_flags & FLAG_MORE_DATA:
        ro = git_srv.handle_payload(
            sid, FNC_GIT_READ_OUT, bytes([sess_id]) + struct.pack("<H", off)
        )
        assert ro[0] == GIT_OK
        chunk = ro[4:]
        out.extend(chunk)
        off += len(chunk)
        if not (ro[1] & FLAG_MORE_DATA):
            break
    return GIT_OK, exit_rc, out_flags, branch, bytes(out)


def run_tests() -> bool:
    t0 = time.monotonic()
    sid = 0xFF

    with tempfile.TemporaryDirectory(prefix="cpnet_git_test_") as tmp:
        auth_file = os.path.join(tmp, "users.auth")
        with open(auth_file, "w", encoding="utf-8") as fp:
            fp.write(create_auth_file_entry("cpmuser", "secret42"))
        os.chmod(auth_file, 0o600)
        git_root = os.path.join(tmp, "repos")
        os.makedirs(git_root, exist_ok=True)

        term = CpnetTermService(
            enabled=False,
            allowed_user="cpmuser",
            auth_file=auth_file,
            fail_delay_s=0.0,
            allow_ext_auth=True,
            allow_insecure_auth=True,
        )
        git_srv = CpnetGitService(
            enabled=True, git_root=git_root, term_service=term
        )

        # ---- Step 1: Mandatory Auth & Shell Isolation ----
        print("[*] Step 1: Testing mandatory auth and shell isolation...",
              flush=True)
        rp = git_srv.handle_payload(sid, FNC_GIT_PROBE, b"")
        if rp[:5] != bytes([GIT_OK, ord("G"), ord("T"), 1, 0]):
            print(f"[-] Step 1: Bad PROBE response. Buffer: {repr(rp)}",
                  flush=True)
            return False
        if not (rp[5] & CAP_ENABLED) or not (rp[5] & CAP_AUTH_MANDATORY):
            print(f"[-] Step 1: Missing ENABLED/MANDATORY caps: {rp[5]:02X}",
                  flush=True)
            return False

        # Unauthenticated SYNC_META must fail with GIT_ERR_AUTH
        r_unauth = git_srv.handle_payload(
            sid, FNC_GIT_SYNC_META, bytes([1, 0, 0, 0, 0])
        )
        if r_unauth[0] != GIT_ERR_AUTH:
            print(f"[-] Step 1: Unauth request not blocked: {repr(r_unauth)}",
                  flush=True)
            return False

        sess_id = authenticate(term, sid, "cpmuser", "secret42")

        # Remote shell must remain disabled even after auth
        r_sh = term.handle_payload(sid, FNC_TERM_OPEN, bytes([sess_id, 80, 24]))
        if r_sh[0] != TERM_ERR_DISABLED:
            print(f"[-] Step 1: Shell opened unexpectedly: {repr(r_sh)}",
                  flush=True)
            return False
        print("[+] Step 1: Mandatory auth verified and shell stays disabled.",
              flush=True)

        # ---- Step 2: GIT_INIT_REPO & Traversal Protection ----
        print("[*] Step 2: Testing GIT_INIT_REPO and traversal guard...",
              flush=True)
        bad_init = git_srv.handle_payload(
            sid,
            FNC_GIT_INIT_REPO,
            bytes([sess_id, 3]) + b"BAD" + bytes([7]) + b"../evil",
        )
        if bad_init[0] != GIT_ERR_BAD_REPO:
            print(f"[-] Step 2: Traversal not blocked: {repr(bad_init)}",
                  flush=True)
            return False

        ok_init = git_srv.handle_payload(
            sid,
            FNC_GIT_INIT_REPO,
            bytes([sess_id, 6]) + b"MYPROJ" + bytes([9]) + b"my_z80app",
        )
        if ok_init[0] != GIT_OK:
            print(f"[-] Step 2: GIT_INIT_REPO failed: {repr(ok_init)}",
                  flush=True)
            return False
        repo1 = os.path.join(git_root, "my_z80app")
        br_res = subprocess.run(
            ["git", "symbolic-ref", "--short", "HEAD"],
            cwd=repo1, capture_output=True, text=True, check=True,
        )
        if br_res.stdout.strip() != "main":
            print(f"[-] Step 2: Expected default branch 'main', got "
                  f"{br_res.stdout.strip()!r}.", flush=True)
            return False
        subprocess.run(
            ["git", "config", "user.email", "test@rc2014.local"],
            cwd=repo1, check=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "RC2014 Tester"],
            cwd=repo1, check=True,
        )
        print("[+] Step 2: GIT_INIT_REPO created repo + CONFIG.GIT cleanly.",
              flush=True)

        # ---- Step 3: Strict Uppercase 8.3 Filter ----
        print("[*] Step 3: Verifying strict uppercase 8.3 eligibility...",
              flush=True)
        checks = [
            ("MAIN.ASM", True),
            ("DEFS.INC", True),
            ("BUILD", True),
            ("README.md", False),
            ("Makefile", False),
            ("main.asm", False),
            (".gitignore", False),
            ("LONGNAME1.ASM", False),
            ("SUB/MAIN.ASM", False),
            ("CONFIG.GIT", False),
            ("FILES.GIT", False),
            ("GITMSG.TMP", False),
            ("SE.COM", False),
            ("FILEMGR.PRL", False),
        ]
        for fname, exp in checks:
            got = is_eligible_cpm_83(fname)
            if got != exp:
                print(f"[-] Step 3: Eligibility mismatch for {fname!r}: "
                      f"got={got} exp={exp}", flush=True)
                return False
        print("[+] Step 3: All 14 strict uppercase 8.3 checks passed.",
              flush=True)

        # ---- Step 4: Upload, Commit with GITMSG.TMP Body, Branch/Checkout ----
        print("[*] Step 4: Testing PUT, GITMSG.TMP commit, branch & GET...",
              flush=True)
        # Verify CRC rejection first
        rc_bad = put_file(
            git_srv, sid, sess_id, "MYPROJ", "MAIN.ASM", b"NOP\r\n",
            bad_crc=True,
        )
        if rc_bad != GIT_ERR_CRC:
            print(f"[-] Step 4: Bad CRC not rejected: {rc_bad}", flush=True)
            return False

        v1_cpm = b"        ORG 0100H\r\n        NOP\r\n        RET\r\n\x1a\x1a"
        v1_clean = b"        ORG 0100H\r\n        NOP\r\n        RET\r\n"
        rc_put = put_file(
            git_srv, sid, sess_id, "MYPROJ", "MAIN.ASM", v1_cpm
        )
        if rc_put != GIT_OK:
            print(f"[-] Step 4: PUT MAIN.ASM failed: {rc_put}", flush=True)
            return False

        # Also add a lowercase host-only file to confirm it is skipped
        with open(os.path.join(repo1, "README.md"), "w", encoding="utf-8") as f:
            f.write("# Host-only docs\n")
        subprocess.run(
            ["git", "add", "README.md"], cwd=repo1, check=True
        )

        # Binary file test (contains NUL bytes -> verbatim preservation)
        bin_blob = b"\x00\x01\x02\x0A\x0D\x1A\xFF\x00Z80BIN"
        rc_bin = put_file(
            git_srv, sid, sess_id, "MYPROJ", "SPRITE.BIN", bin_blob
        )
        if rc_bin != GIT_OK:
            print(f"[-] Step 4: PUT SPRITE.BIN failed: {rc_bin}", flush=True)
            return False

        rc, ex, _, _, _ = exec_git(
            git_srv, sid, sess_id, "MYPROJ", "add MAIN.ASM SPRITE.BIN"
        )
        if rc != GIT_OK or ex != 0:
            print(f"[-] Step 4: git add failed: rc={rc} ex={ex}", flush=True)
            return False

        msg_body = (
            b"# Enter commit message in SE.COM\r\n"
            b"Initial CP/M Z80 commit\r\n\r\n"
            b"Multi-line body preserved.\r\n\x1a"
        )
        rc, ex, _, br, out_c = exec_git(
            git_srv, sid, sess_id, "MYPROJ", "commit", body=msg_body
        )
        if rc != GIT_OK or ex != 0:
            print(f"[-] Step 4: git commit failed: rc={rc} ex={ex} "
                  f"Buffer: {repr(out_c)}", flush=True)
            return False

        # Verify commit message stripped '#' comment line & kept body
        rc, ex, _, _, out_log = exec_git(
            git_srv, sid, sess_id, "MYPROJ", "log -n 1 --format=%B"
        )
        exp_msg = b"Initial CP/M Z80 commit\r\n\r\nMulti-line body preserved."
        if exp_msg not in out_log or b"# Enter" in out_log:
            print(f"[-] Step 4: Commit body incorrect. Buffer: {repr(out_log)}",
                  flush=True)
            return False

        # Create branch 'dev', modify MAIN.ASM, commit with -m title & body
        rc, ex, _, _, _ = exec_git(
            git_srv, sid, sess_id, "MYPROJ", "checkout -b dev"
        )
        assert rc == GIT_OK and ex == 0
        v2_cpm = b"        ORG 0100H\r\n        LD A,42\r\n        RET\r\n"
        assert put_file(
            git_srv, sid, sess_id, "MYPROJ", "MAIN.ASM", v2_cpm
        ) == GIT_OK
        rc, ex, _, _, _ = exec_git(
            git_srv, sid, sess_id, "MYPROJ",
            'commit -am "Dev edit" -m "Second paragraph body"',
        )
        assert rc == GIT_OK and ex == 0
        rc, ex, _, _, out_dev_log = exec_git(
            git_srv, sid, sess_id, "MYPROJ", "log -n 1 --format=%B"
        )
        if b"Dev edit\r\n\r\nSecond paragraph body" not in out_dev_log:
            print(f"[-] Step 4: Multi-'-m' commit body incorrect. "
                  f"Buffer: {repr(out_dev_log)}", flush=True)
            return False

        rc, ex, oflags, br_back, _ = exec_git(
            git_srv, sid, sess_id, "MYPROJ", f"checkout {br}"
        )
        if rc != GIT_OK or ex != 0 or not (oflags & FLAG_EXEC_MUTATED):
            print(f"[-] Step 4: Checkout did not report MUTATED: "
                  f"rc={rc} ex={ex} flags={oflags:02X}", flush=True)
            return False

        # Delta hash list: local still has v2_cpm + stale OLD.ASM
        tb = b"MYPROJ"
        hl_req = (
            bytes([sess_id, 0, 0x03, len(tb)])
            + tb
            + bytes([2])
            + name_to_fcb11("MAIN.ASM")
            + struct.pack("<II", len(v2_cpm), crc32_u32(v2_cpm))
            + name_to_fcb11("OLD.ASM")
            + struct.pack("<II", 10, 0x12345678)
        )
        r_hl = git_srv.handle_payload(sid, FNC_GIT_HASH_LIST, hl_req)
        if r_hl[0] != GIT_OK:
            print(f"[-] Step 4: HASH_LIST failed: {repr(r_hl)}", flush=True)
            return False
        n_up, n_dn, n_del, n_skip, n_col = r_hl[1:6]
        if (n_dn, n_del, n_skip, n_col) != (2, 1, 1, 0):
            print(f"[-] Step 4: Unexpected delta counts: up={n_up} dn={n_dn} "
                  f"del={n_del} skip={n_skip} col={n_col}", flush=True)
            return False

        got_v1 = get_file(git_srv, sid, sess_id, "MYPROJ", "MAIN.ASM")
        got_bin = get_file(git_srv, sid, sess_id, "MYPROJ", "SPRITE.BIN")
        if got_v1 != v1_clean or got_bin != bin_blob:
            print(f"[-] Step 4: Download fidelity mismatch. "
                  f"v1={repr(got_v1)} bin={repr(got_bin)}", flush=True)
            return False
        print("[+] Step 4: PUT/EXEC/GITMSG/checkout/delta/GET verified.",
              flush=True)

        # ---- Step 5: Multi-Repo CONFIG.GIT, FILES.GIT & Collisions ----
        print("[*] Step 5: Testing multi-repo SUBDIR and collision guard...",
              flush=True)
        repo2 = os.path.join(git_root, "se_repo")
        os.makedirs(os.path.join(repo2, "examples"), exist_ok=True)
        subprocess.run(["git", "init"], cwd=repo2, check=True,
                       stdout=subprocess.DEVNULL)
        subprocess.run(
            ["git", "config", "user.email", "t@rc2014.local"],
            cwd=repo2, check=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "Tester"], cwd=repo2, check=True
        )
        with open(os.path.join(repo2, "CONFIG.GIT"), "w",
                  encoding="ascii") as fp:
            fp.write("[SE_PROJ]\nSUBDIR=examples\nEOL=CRLF\n")
        with open(os.path.join(repo2, "examples", "HELLO.ASM"), "w",
                  encoding="ascii") as fp:
            fp.write("NOP\n")
        subprocess.run(["git", "add", "."], cwd=repo2, check=True)
        subprocess.run(
            ["git", "commit", "-m", "init"], cwd=repo2, check=True,
            stdout=subprocess.DEVNULL,
        )

        cfg_b, col1 = read_meta(git_srv, sid, sess_id, 0, "SE_PROJ")
        files_b, col2 = read_meta(git_srv, sid, sess_id, 1)
        if col1 or col2:
            print("[-] Step 5: False collision detected.", flush=True)
            return False
        if b"ACTIVE=SE_PROJ" not in cfg_b or b"SUBDIR=examples" not in cfg_b:
            print(f"[-] Step 5: Bad CONFIG.GIT. Buffer: {repr(cfg_b)}",
                  flush=True)
            return False
        if (
            b"[SE_PROJ]\r\nHELLO.ASM" not in files_b
            or b"README.md" in files_b
            or b"MAIN.ASM" not in files_b
        ):
            print(f"[-] Step 5: Bad FILES.GIT. Buffer: {repr(files_b)}",
                  flush=True)
            return False

        # Introduce cross-repo collision on MAIN.ASM
        with open(os.path.join(repo2, "examples", "MAIN.ASM"), "w",
                  encoding="ascii") as fp:
            fp.write("HALT\n")
        subprocess.run(["git", "add", "."], cwd=repo2, check=True)
        _, col3 = read_meta(git_srv, sid, sess_id, 1)
        col_rep, col4 = read_meta(git_srv, sid, sess_id, 2)
        rc_col = put_file(
            git_srv, sid, sess_id, "MYPROJ", "MAIN.ASM", b"NOP\r\n"
        )
        if not col3 or not col4 or b"MAIN.ASM" not in col_rep:
            print(f"[-] Step 5: Collision not detected: {repr(col_rep)}",
                  flush=True)
            return False
        if rc_col != GIT_ERR_COLLISION:
            print(f"[-] Step 5: Collision overwrite not blocked: {rc_col}",
                  flush=True)
            return False
        print("[+] Step 5: Multi-repo synthesis and collision guard verified.",
              flush=True)

        # ---- Step 6: Security Validation ----
        print("[*] Step 6: Testing dangerous git flag rejection...", flush=True)
        bad_cmds = [
            '-c core.sshCommand="id" status',
            "-c core.fsmonitor=/bin/sh status",
            "--git-dir=/tmp/.git status",
            "-C /etc status",
            "",
        ]
        for bc in bad_cmds:
            rc_sec, _, _, _, _ = exec_git(
                git_srv, sid, sess_id, "MYPROJ", bc
            )
            if rc_sec != GIT_ERR_BAD_CMD:
                print(f"[-] Step 6: Unsafe command allowed: {bc!r} -> {rc_sec}",
                      flush=True)
                return False
        print("[+] Step 6: All 5 unsafe git invocations rejected.", flush=True)

        # ---- Step 7: Non-Interactive Guard (No Editor Hang) ----
        print("[*] Step 7: Testing non-interactive commit without -m...",
              flush=True)
        with open(os.path.join(repo1, "TEST7.TXT"), "w",
                  encoding="ascii") as fp:
            fp.write("hello\n")
        subprocess.run(["git", "add", "TEST7.TXT"], cwd=repo1, check=True)
        t_ni = time.monotonic()
        rc_ni, ex_ni, _, _, out_ni = exec_git(
            git_srv, sid, sess_id, "MYPROJ", "COMMIT"
        )
        dt_ni = time.monotonic() - t_ni
        if rc_ni != GIT_OK or ex_ni == 0 or dt_ni >= 3.0:
            print(f"[-] Step 7: Non-interactive commit hang/rc error: "
                  f"rc={rc_ni} exit={ex_ni} dt={dt_ni:.2f}s "
                  f"Buffer: {repr(out_ni)}", flush=True)
            return False
        print(f"[+] Step 7: Non-interactive commit failed cleanly in "
              f"{dt_ni:.2f}s (exit={ex_ni}).", flush=True)

        # ---- Step 8: Volatile Session Token Resume, Reboot Guard & Logout ---
        print("[*] Step 8: Testing session token resume, reboot guard, "
              "and logout...", flush=True)
        r_ch8 = term.handle_payload(sid, FNC_TERM_CHALLENGE, b"\x00")
        s8, n8 = r_ch8[1], r_ch8[2:18]
        cr8 = whiten("secret42", n8)
        pl8 = (bytes([s8, AUTH_MODE_WHITENED_PASS, 7]) + b"cpmuser"
               + bytes([len(cr8)]) + cr8)
        r_au8 = term.handle_payload(sid, FNC_TERM_AUTH, pl8)
        if r_au8[0] != TERM_OK or len(r_au8) < 10:
            print(f"[-] Step 8: Auth token missing: {repr(r_au8)}", flush=True)
            return False
        tok8 = r_au8[2:10]

        # Bind initial CP/M 50Hz boot ticks = 1000
        rb8 = git_srv.handle_payload(
            sid, FNC_GIT_PROBE, bytes([2, s8]) + tok8 + struct.pack("<I", 1000)
        )
        if rb8 != bytes([GIT_OK]):
            print(f"[-] Step 8: Tick bind failed: {repr(rb8)}", flush=True)
            return False

        # Valid resume with advancing ticks (1200 >= 1000) sets CAP_RESUMED
        rp_ok = git_srv.handle_payload(
            sid, FNC_GIT_PROBE, bytes([1, s8]) + tok8 + struct.pack("<I", 1200)
        )
        if not (rp_ok[5] & CAP_RESUMED):
            print(f"[-] Step 8: Valid resume rejected: {repr(rp_ok)}",
                  flush=True)
            return False

        # Wrong token must NOT resume
        rp_bad = git_srv.handle_payload(
            sid, FNC_GIT_PROBE,
            bytes([1, s8]) + (b"\x00" * 8) + struct.pack("<I", 1300),
        )
        if rp_bad[5] & CAP_RESUMED:
            print(f"[-] Step 8: Bad token resumed unexpectedly: {repr(rp_bad)}",
                  flush=True)
            return False

        # Rolled-back ticks (200 < 1200) simulate CP/M reboot -> revoke!
        rp_reb = git_srv.handle_payload(
            sid, FNC_GIT_PROBE, bytes([1, s8]) + tok8 + struct.pack("<I", 200)
        )
        if rp_reb[5] & CAP_RESUMED:
            print(f"[-] Step 8: Reboot not detected: {repr(rp_reb)}",
                  flush=True)
            return False

        # Re-auth and verify explicit LOGOUT (sub=3) revokes session
        r_ch9 = term.handle_payload(sid, FNC_TERM_CHALLENGE, b"\x00")
        s9, n9 = r_ch9[1], r_ch9[2:18]
        cr9 = whiten("secret42", n9)
        pl9 = (bytes([s9, AUTH_MODE_WHITENED_PASS, 7]) + b"cpmuser"
               + bytes([len(cr9)]) + cr9)
        r_au9 = term.handle_payload(sid, FNC_TERM_AUTH, pl9)
        tok9 = r_au9[2:10]
        git_srv.handle_payload(sid, FNC_GIT_PROBE, bytes([3, s9]) + tok9)
        rp_out = git_srv.handle_payload(
            sid, FNC_GIT_PROBE, bytes([1, s9]) + tok9 + struct.pack("<I", 500)
        )
        if rp_out[5] & CAP_RESUMED:
            print(f"[-] Step 8: Session resumed after logout: {repr(rp_out)}",
                  flush=True)
            return False
        print("[+] Step 8: Session resume, reboot detection, and logout OK.",
              flush=True)

        # ---- Step 9: CP/M CCP Uppercase Branch / Tag / Remote Resolution ----
        print("[*] Step 9: Testing CCP uppercase branch, range, and remote "
              "resolution...", flush=True)
        sess9 = authenticate(term, sid, "cpmuser", "secret42")
        # Create bare remote 'origin' for push/pull resolution tests
        bare_dir = os.path.join(tmp, "origin.git")
        subprocess.run(
            ["git", "init", "--bare", "-b", "main", bare_dir],
            capture_output=True, check=True,
        )
        subprocess.run(
            ["git", "remote", "add", "origin", bare_dir],
            cwd=repo1, check=True,
        )

        # GIT CHECKOUT -B EXP -> creates lowercase 'exp'
        st, rc, _, br, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "CHECKOUT -B EXP", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or br != "exp":
            print(f"[-] Step 9: CHECKOUT -B EXP failed: rc={rc} br={br!r} "
                  f"Buffer: {repr(out)}", flush=True)
            return False

        # GIT CHECKOUT MAIN -> resolves MAIN -> main
        st, rc, _, br, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "CHECKOUT MAIN", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or br != "main":
            print(f"[-] Step 9: CHECKOUT MAIN failed: rc={rc} br={br!r} "
                  f"Buffer: {repr(out)}", flush=True)
            return False

        # GIT CHECKOUT -F EXP -> boolean -f does not swallow EXP
        st, rc, _, br, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "CHECKOUT -F EXP", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or br != "exp":
            print(f"[-] Step 9: CHECKOUT -F EXP failed: rc={rc} br={br!r} "
                  f"Buffer: {repr(out)}", flush=True)
            return False

        # GIT DIFF MAIN..EXP -> resolves both sides of range
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "DIFF MAIN..EXP", cflags=0x04
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 9: DIFF MAIN..EXP failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False

        # GIT PUSH -U ORIGIN MAIN -> resolves ORIGIN -> origin, MAIN -> main
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "PUSH -U ORIGIN MAIN", cflags=0x04
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 9: PUSH -U ORIGIN MAIN failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False

        # GIT CHECKOUT MAIN && GIT BRANCH -D EXP
        exec_git(git_srv, sid, sess9, "MYPROJ", "CHECKOUT MAIN", cflags=0x04)
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "BRANCH -D EXP", cflags=0x04
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 9: BRANCH -D EXP failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False

        # CP/M uppercase file MAIN.ASM stays uppercase on GIT DIFF MAIN.ASM
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "DIFF MAIN.ASM", cflags=0x04
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 9: DIFF MAIN.ASM failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        print("[+] Step 9: CCP uppercase branch, range, remote, and file "
              "resolution verified.", flush=True)

        # ---- Step 10: Comprehensive GIT BRANCH Subcommand Suite ----
        print("[*] Step 10: Testing GIT BRANCH list, -A, -V, create, -M "
              "rename, and -D delete...", flush=True)
        # 1. Bare GIT BRANCH listing
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "BRANCH", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or b"* main" not in out:
            print(f"[-] Step 10: Bare GIT BRANCH failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False

        # 2. GIT BRANCH -A (includes remotes/origin/main)
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "BRANCH -A", cflags=0x04
        )
        if (st != GIT_OK or rc != 0 or b"* main" not in out
                or b"remotes/origin/main" not in out):
            print(f"[-] Step 10: GIT BRANCH -A failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False

        # 3. GIT BRANCH -V (verbose listing)
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "BRANCH -V", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or b"* main" not in out:
            print(f"[-] Step 10: GIT BRANCH -V failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False

        # 4. GIT BRANCH TOPIC & GIT BRANCH TOPIC2 MAIN (create without co)
        for cmd in ("BRANCH TOPIC", "BRANCH TOPIC2 MAIN"):
            st, rc, _, _, out = exec_git(
                git_srv, sid, sess9, "MYPROJ", cmd, cflags=0x04
            )
            if st != GIT_OK or rc != 0:
                print(f"[-] Step 10: {cmd} failed: rc={rc} "
                      f"Buffer: {repr(out)}", flush=True)
                return False

        # 5. GIT BRANCH -M TOPIC TOPIC_NEW (2-arg rename under CCP upper)
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "BRANCH -M TOPIC TOPIC_NEW",
            cflags=0x04,
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 10: BRANCH -M 2-arg rename failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "BRANCH", cflags=0x04
        )
        if (b"topic_new" not in out or b"topic2" not in out
                or b"  topic\r\n" in out):
            print(f"[-] Step 10: Post-rename GIT BRANCH mismatch. "
                  f"Buffer: {repr(out)}", flush=True)
            return False

        # 6. Checkout topic_new and test 1-arg rename: GIT BRANCH -M TOPIC_REN
        st, rc, _, br, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "CHECKOUT TOPIC_NEW", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or br != "topic_new":
            print(f"[-] Step 10: CHECKOUT TOPIC_NEW failed: rc={rc} "
                  f"br={br!r} Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, br, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "BRANCH -M TOPIC_REN", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or br != "topic_ren":
            print(f"[-] Step 10: BRANCH -M 1-arg rename failed: rc={rc} "
                  f"br={br!r} Buffer: {repr(out)}", flush=True)
            return False

        # 7. Switch back to main and delete both branches
        exec_git(git_srv, sid, sess9, "MYPROJ", "CHECKOUT MAIN", cflags=0x04)
        for dcmd in ("BRANCH -D TOPIC_REN", "BRANCH -D TOPIC2"):
            st, rc, _, _, out = exec_git(
                git_srv, sid, sess9, "MYPROJ", dcmd, cflags=0x04
            )
            if st != GIT_OK or rc != 0:
                print(f"[-] Step 10: {dcmd} failed: rc={rc} "
                      f"Buffer: {repr(out)}", flush=True)
                return False

        # 8. Unborn repo: GIT BRANCH returns rc=0 empty, GIT STATUS shows main
        ok_u = git_srv.handle_payload(
            sid, FNC_GIT_INIT_REPO,
            bytes([sess9, 6]) + b"UNBORN" + bytes([6]) + b"unborn",
        )
        if ok_u[0] != GIT_OK:
            print(f"[-] Step 10: Init UNBORN failed: {repr(ok_u)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "UNBORN", "BRANCH", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or out != b"":
            print(f"[-] Step 10: Unborn GIT BRANCH mismatch: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "UNBORN", "STATUS", cflags=0x04
        )
        if (
            st != GIT_OK
            or rc != 0
            or b"On branch main" not in out
            or b"CONFIG.GIT" in out
        ):
            print(f"[-] Step 10: Unborn GIT STATUS mismatch (or leaked "
                  f"CONFIG.GIT): rc={rc} Buffer: {repr(out)}", flush=True)
            return False
        print("[+] Step 10: All GIT BRANCH subcommand tests passed.",
              flush=True)

        # ---- Step 11: Bugs 2.1.66 & 2.1.67 regressions ----
        print("[*] Step 11: Verifying GIT ADD no-mutate (Bug 2.1.66) and "
              "fresh-init identity fallback (Bug 2.1.67)...", flush=True)
        put_rc = put_file(
            git_srv, sid, sess9, "UNBORN", "NOTE.TXT", b"Hello RC2014\r\n"
        )
        if put_rc != GIT_OK:
            print(f"[-] Step 11: PUT NOTE.TXT into UNBORN failed: rc={put_rc}",
                  flush=True)
            return False
        st, rc, oflags, _, out = exec_git(
            git_srv, sid, sess9, "UNBORN", "ADD NOTE.TXT", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or (oflags & FLAG_EXEC_MUTATED):
            print(f"[-] Step 11: GIT ADD failed or set FLAG_EXEC_MUTATED: "
                  f"rc={rc} flags={oflags:02X} Buffer: {repr(out)}",
                  flush=True)
            return False
        old_gcfg = os.environ.get("GIT_CONFIG_GLOBAL")
        os.environ["GIT_CONFIG_GLOBAL"] = "/dev/null"
        try:
            st, rc, _, _, out = exec_git(
                git_srv, sid, sess9, "UNBORN",
                'COMMIT -M "Fresh repo commit"', cflags=0x04
            )
        finally:
            if old_gcfg is None:
                os.environ.pop("GIT_CONFIG_GLOBAL", None)
            else:
                os.environ["GIT_CONFIG_GLOBAL"] = old_gcfg
        if st != GIT_OK or rc != 0 or b"Fresh repo commit" not in out:
            print(f"[-] Step 11: Fresh-init commit failed without global "
                  f"gitconfig: rc={rc} Buffer: {repr(out)}", flush=True)
            return False
        print("[+] Step 11: GIT ADD no-mutate and fresh-init identity "
              "fallback verified.", flush=True)

        # ---- Step 12: Bug 2.1.68 nested subcommands under CCP ----
        print("[*] Step 12: Verifying GIT STASH/REMOTE/REFLOG nested "
              "subcommands under CCP uppercasing...", flush=True)
        put_rc2 = put_file(
            git_srv, sid, sess9, "UNBORN", "NOTE.TXT", b"Dirty edit\r\n"
        )
        if put_rc2 != GIT_OK:
            print(f"[-] Step 12: PUT dirty NOTE.TXT failed: rc={put_rc2}",
                  flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "UNBORN", "STASH", cflags=0x04
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 12: GIT STASH failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "UNBORN", "STASH LIST", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or b"stash@{0}" not in out:
            print(f"[-] Step 12: GIT STASH LIST failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "UNBORN", "STASH SHOW STASH@{0}",
            cflags=0x04
        )
        if st != GIT_OK or rc != 0 or b"NOTE.TXT" not in out:
            print(f"[-] Step 12: GIT STASH SHOW STASH@{{0}} failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "UNBORN", "STASH POP", cflags=0x04
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 12: GIT STASH POP failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "UNBORN",
            "REMOTE ADD ORIGIN https://example.invalid/repo.git", cflags=0x04
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 12: GIT REMOTE ADD failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "UNBORN", "REMOTE -V", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or b"origin\t" not in out:
            print(f"[-] Step 12: GIT REMOTE -V failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "UNBORN", "REMOTE REMOVE ORIGIN", cflags=0x04
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 12: GIT REMOTE REMOVE failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "UNBORN", "REFLOG SHOW", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or b"HEAD@{0}" not in out:
            print(f"[-] Step 12: GIT REFLOG SHOW failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        print("[+] Step 12: Nested subcommands (STASH/REMOTE/REFLOG) "
              "verified under CCP uppercasing.", flush=True)

        # ---- Step 13: CP/M Wildcard Expansion (GIT ADD/DIFF *.C, *.*) ----
        print("[*] Step 13: Testing CP/M wildcard expansion across strict, "
              "SUBDIR, CPMTOOLS, and MAP_NAMES=1 repos...", flush=True)
        for cname, body in [
            ("ALPHA.C", b"int a(void){return 1;}\r\n"),
            ("BASE64.C", b"int b(void){return 64;}\r\n"),
            ("SKIP.TXT", b"not a c file\r\n"),
        ]:
            if put_file(git_srv, sid, sess9, "UNBORN", cname, body) != GIT_OK:
                print(f"[-] Step 13: PUT {cname} failed.", flush=True)
                return False
        # Plant protected files on host disk to confirm wildcards skip them
        unborn_dir = os.path.join(git_root, "unborn")
        for pname in ("CONFIG.GIT", "FILES.GIT", "SE.COM", "DIFF.PRL"):
            pfull = os.path.join(unborn_dir, pname)
            if not os.path.exists(pfull):
                with open(pfull, "wb") as fp:
                    fp.write(b"PROTECTED\r\n")

        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "UNBORN", "ADD *.C", cflags=0x04
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 13: GIT ADD *.C failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        staged = subprocess.check_output(
            ["git", "diff", "--cached", "--name-only"],
            cwd=unborn_dir,
            text=True,
        ).splitlines()
        if sorted(staged) != ["ALPHA.C", "BASE64.C"]:
            print(f"[-] Step 13: Unexpected staged files for *.C: {staged}",
                  flush=True)
            return False

        # Suffix glob (*64.C) and unmatched protected glob (*.GIT, *.PRL)
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "UNBORN", "ADD *.GIT", cflags=0x04
        )
        if st != GIT_OK or rc != 128 or b"did not match" not in out:
            print(f"[-] Step 13: GIT ADD *.GIT should fail: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "UNBORN", "ADD *.PRL", cflags=0x04
        )
        if st != GIT_OK or rc != 128 or b"did not match" not in out:
            print(f"[-] Step 13: GIT ADD *.PRL without --TOOLS should fail: "
                  f"rc={rc} Buffer: {repr(out)}", flush=True)
            return False

        # GIT ADD *.* must stage SKIP.TXT while excluding protected files
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "UNBORN", "ADD *.*", cflags=0x04
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 13: GIT ADD *.* failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        staged_all = subprocess.check_output(
            ["git", "diff", "--cached", "--name-only"],
            cwd=unborn_dir,
            text=True,
        ).splitlines()
        for forbidden in ("CONFIG.GIT", "FILES.GIT", "SE.COM", "DIFF.PRL"):
            if forbidden in staged_all:
                print(f"[-] Step 13: Protected file {forbidden} leaked into "
                      f"GIT ADD *.*! staged={staged_all}", flush=True)
                return False
        if "SKIP.TXT" not in staged_all:
            print(f"[-] Step 13: SKIP.TXT missing from *.*: {staged_all}",
                  flush=True)
            return False

        # SUBDIR=examples wildcard test on SE_PROJ (repo2)
        if put_file(
            git_srv, sid, sess9, "SE_PROJ", "DEMO1.C", b"int d1(void){}\r\n"
        ) != GIT_OK:
            print("[-] Step 13: PUT DEMO1.C into SE_PROJ failed.", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "SE_PROJ", "ADD *.C", cflags=0x04
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 13: SUBDIR GIT ADD *.C failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        sub_staged = subprocess.check_output(
            ["git", "diff", "--cached", "--name-only"],
            cwd=repo2, text=True,
        ).splitlines()
        if "examples/DEMO1.C" not in sub_staged:
            print(f"[-] Step 13: examples/DEMO1.C not staged: {sub_staged}",
                  flush=True)
            return False

        # MAP_NAMES=1 wildcard ADD & DIFF test
        mrepo = os.path.join(git_root, "map_wild_repo")
        os.makedirs(os.path.join(mrepo, "src"), exist_ok=True)
        subprocess.run(["git", "init"], cwd=mrepo, check=True,
                       stdout=subprocess.DEVNULL)
        subprocess.run(["git", "config", "user.email", "t@rc2014.local"],
                       cwd=mrepo, check=True)
        subprocess.run(["git", "config", "user.name", "Tester"],
                       cwd=mrepo, check=True)
        with open(os.path.join(mrepo, "CONFIG.GIT"), "w",
                  encoding="ascii") as fp:
            fp.write("[MAPWILD]\nEOL=CRLF\nAUTOSYNC=1\nMAP_NAMES=1\n")
        with open(os.path.join(mrepo, "src", "main.c"), "w",
                  encoding="ascii") as fp:
            fp.write("int main(void){return 0;}\n")
        subprocess.run(["git", "add", "src/main.c"], cwd=mrepo, check=True)
        subprocess.run(["git", "commit", "-m", "Init map"], cwd=mrepo,
                       check=True, stdout=subprocess.DEVNULL)
        # Modify src/main.c via mapped CP/M name and upload a new EXTRA.C
        if put_file(
            git_srv, sid, sess9, "MAPWILD", "MAIN.C",
            b"int main(void){return 7;}\r\n"
        ) != GIT_OK:
            print("[-] Step 13: PUT mapped MAIN.C failed.", flush=True)
            return False
        if put_file(
            git_srv, sid, sess9, "MAPWILD", "EXTRA.C",
            b"int extra(void){return 2;}\r\n"
        ) != GIT_OK:
            print("[-] Step 13: PUT EXTRA.C failed.", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MAPWILD", "DIFF *.C", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or b"return 7;" not in out:
            print(f"[-] Step 13: MAP_NAMES=1 GIT DIFF *.C failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MAPWILD", "ADD *.C", cflags=0x04
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 13: MAP_NAMES=1 GIT ADD *.C failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        map_staged = subprocess.check_output(
            ["git", "diff", "--cached", "--name-only"],
            cwd=mrepo, text=True,
        ).splitlines()
        if sorted(map_staged) != ["EXTRA.C", "src/main.c"]:
            print(f"[-] Step 13: MAP_NAMES=1 staged mismatch: {map_staged}",
                  flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MAPWILD", "STATUS", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or b"CONFIG.GIT" in out:
            print(f"[-] Step 13: Pre-existing repo GIT STATUS leaked "
                  f"CONFIG.GIT: rc={rc} Buffer: {repr(out)}", flush=True)
            return False

        # CPMTOOLS --TOOLS ADD *.PRL test
        trepo = os.path.join(git_root, "cpmtools_wild")
        os.makedirs(trepo, exist_ok=True)
        subprocess.run(["git", "init"], cwd=trepo, check=True,
                       stdout=subprocess.DEVNULL)
        with open(os.path.join(trepo, "CONFIG.GIT"), "w",
                  encoding="ascii") as fp:
            fp.write("[CPMTOOLS]\nEOL=CRLF\nAUTOSYNC=1\n")
        for prl in ("DIFF.PRL", "GIT.PRL"):
            with open(os.path.join(trepo, prl), "wb") as fp:
                fp.write(b"\x00PRL_DATA")
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "CPMTOOLS", "ADD *.PRL", cflags=0x0C
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 13: CPMTOOLS --TOOLS ADD *.PRL failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        t_staged = subprocess.check_output(
            ["git", "diff", "--cached", "--name-only"],
            cwd=trepo, text=True,
        ).splitlines()
        if sorted(t_staged) != ["DIFF.PRL", "GIT.PRL"]:
            print(f"[-] Step 13: CPMTOOLS *.PRL staged mismatch: {t_staged}",
                  flush=True)
            return False
        print("[+] Step 13: CP/M wildcard expansion verified across strict, "
              "SUBDIR, CPMTOOLS, protected-filter, and MAP_NAMES=1 repos.",
              flush=True)

        # ---- Step 14: CCP Lowercase Branch Auto-Conversion & Interactive ----
        print("[*] Step 14: Testing CCP branch auto-lowercasing and "
              "case-preserving interactive exec...", flush=True)
        # Seed uppercase 'MAIN' branch via interactive (cflags=0x00)
        st, rc, _, br, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "branch -m main MAIN", cflags=0x00
        )
        if st != GIT_OK or rc != 0 or br != "MAIN":
            print(f"[-] Step 14: Failed to create uppercase MAIN: rc={rc} "
                  f"br={br!r} Buffer: {repr(out)}", flush=True)
            return False

        # 1. CCP 1-arg rename on uppercase MAIN -> auto-lowercased 'main'
        st, rc, _, br, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "BRANCH -M MAIN", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or br != "main":
            print(f"[-] Step 14: CCP 1-arg BRANCH -M MAIN failed: rc={rc} "
                  f"br={br!r} Buffer: {repr(out)}", flush=True)
            return False

        # 2. CCP 2-arg rename MAIN -> main while on another branch
        exec_git(
            git_srv, sid, sess9, "MYPROJ", "branch -m main MAIN", cflags=0x00
        )
        exec_git(
            git_srv, sid, sess9, "MYPROJ", "CHECKOUT -B TEMP_BR", cflags=0x04
        )
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "BRANCH -M MAIN MAIN", cflags=0x04
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 14: CCP 2-arg BRANCH -M MAIN MAIN failed: "
                  f"rc={rc} Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, br, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "CHECKOUT MAIN", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or br != "main":
            print(f"[-] Step 14: Post-2-arg rename CHECKOUT MAIN failed: "
                  f"rc={rc} br={br!r} Buffer: {repr(out)}", flush=True)
            return False
        exec_git(
            git_srv, sid, sess9, "MYPROJ", "BRANCH -D TEMP_BR", cflags=0x04
        )

        # 3. CCP CHECKOUT -B MAIN while uppercase MAIN exists -> creates 'main'
        exec_git(
            git_srv, sid, sess9, "MYPROJ", "branch -m main MAIN", cflags=0x00
        )
        st, rc, _, br, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "CHECKOUT -B MAIN", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or br != "main":
            print(f"[-] Step 14: CCP CHECKOUT -B MAIN failed: rc={rc} "
                  f"br={br!r} Buffer: {repr(out)}", flush=True)
            return False
        exec_git(
            git_srv, sid, sess9, "MYPROJ", "branch -D MAIN", cflags=0x00
        )

        # 4. CCP SWITCH -C and BRANCH -C auto-lowercase
        st, rc, _, br, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "SWITCH -C FEAT_ONE", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or br != "feat_one":
            print(f"[-] Step 14: CCP SWITCH -C FEAT_ONE failed: rc={rc} "
                  f"br={br!r} Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "BRANCH -C FEAT_ONE FEAT_COPY",
            cflags=0x04,
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 14: CCP BRANCH -C failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "BRANCH", cflags=0x04
        )
        if b"feat_copy" not in out:
            print(f"[-] Step 14: feat_copy missing after BRANCH -C. "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        exec_git(git_srv, sid, sess9, "MYPROJ", "CHECKOUT MAIN", cflags=0x04)
        exec_git(
            git_srv, sid, sess9, "MYPROJ", "BRANCH -D FEAT_ONE", cflags=0x04
        )
        exec_git(
            git_srv, sid, sess9, "MYPROJ", "BRANCH -D FEAT_COPY", cflags=0x04
        )

        # 5. CCP PUSH refspec lowercases new remote branch + DWIM checkout
        bare_dst = os.path.join(tmp, "bare_ccp.git")
        subprocess.run(
            ["git", "init", "--bare", bare_dst], check=True,
            stdout=subprocess.DEVNULL,
        )
        subprocess.run(
            ["git", "remote", "set-url", "origin", bare_dst],
            cwd=repo1, check=True,
        )
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MYPROJ",
            "PUSH ORIGIN MAIN:NEW_REM_BR", cflags=0x04,
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 14: CCP PUSH refspec failed: rc={rc} "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        rem_heads = subprocess.check_output(
            ["git", "for-each-ref", "--format=%(refname:short)", "refs/heads"],
            cwd=bare_dst, text=True,
        ).splitlines()
        if "new_rem_br" not in rem_heads:
            print(f"[-] Step 14: Remote branch not lowercased: {rem_heads}",
                  flush=True)
            return False
        exec_git(git_srv, sid, sess9, "MYPROJ", "FETCH ORIGIN", cflags=0x04)
        st, rc, _, br, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "CHECKOUT NEW_REM_BR", cflags=0x04
        )
        if st != GIT_OK or rc != 0 or br != "new_rem_br":
            print(f"[-] Step 14: CCP DWIM CHECKOUT NEW_REM_BR failed: "
                  f"rc={rc} br={br!r} Buffer: {repr(out)}", flush=True)
            return False
        exec_git(git_srv, sid, sess9, "MYPROJ", "CHECKOUT MAIN", cflags=0x04)
        exec_git(
            git_srv, sid, sess9, "MYPROJ", "BRANCH -D NEW_REM_BR", cflags=0x04
        )

        # 6. Interactive (cflags=0x00) preserves exact mixed-case branches/URLs
        st, rc, _, br, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "checkout -b MyCamelBranch",
            cflags=0x00,
        )
        if st != GIT_OK or rc != 0 or br != "MyCamelBranch":
            print(f"[-] Step 14: Interactive mixed-case branch failed: "
                  f"rc={rc} br={br!r} Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MYPROJ",
            "remote add MixedRem https://example.invalid/User/CaseRepo.git",
            cflags=0x00,
        )
        if st != GIT_OK or rc != 0:
            print(f"[-] Step 14: Interactive mixed-case remote add failed: "
                  f"rc={rc} Buffer: {repr(out)}", flush=True)
            return False
        st, rc, _, _, out = exec_git(
            git_srv, sid, sess9, "MYPROJ", "remote -v", cflags=0x00
        )
        if b"MixedRem\thttps://example.invalid/User/CaseRepo.git" not in out:
            print(f"[-] Step 14: Mixed-case remote/URL not preserved. "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        print("[+] Step 14: CCP branch lowercasing and interactive mixed-case "
              "branches/URLs verified.", flush=True)

        # ---- Step 15: Persistent ENCRYPT=0|1 & FNC_GIT_PROBE sub=4 ----
        print("[*] Step 15: Testing encrypted-only sub=4 & fast-plain "
              "mode...", flush=True)
        sec_term = CpnetTermService(
            enabled=True,
            allowed_user="cpmuser",
            auth_file=auth_file,
            allow_insecure_auth=False,
        )
        sec_git = CpnetGitService(
            enabled=True,
            git_root=git_root,
            term_service=sec_term,
        )
        # Perform real X25519 KEYEX + encrypted ENC_PASS login
        from tests.hil.cpnet_crypto import FNC_SEC_KEYEX, x25519_keypair
        _, cli_pub = x25519_keypair()
        kx_pl = bytes([0x00, 0x02, 0x00]) + cli_pub + (b"\x11" * 16)
        kx_r = sec_term.handle_payload(sid, FNC_SEC_KEYEX, kx_pl)
        if not kx_r or kx_r[0] != 0:
            print(f"[-] Step 15: KEYEX failed. Buffer: {repr(kx_r)}",
                  flush=True)
            return False
        sec_sess = kx_r[1]
        a_pl = (bytes([sec_sess, 0x03, len("cpmuser")]) + b"cpmuser"
                + bytes([len("secret42")]) + b"secret42")
        a_r = sec_term.handle_payload(
            sid, FNC_TERM_AUTH, a_pl, encrypted=True
        )
        if not a_r or a_r[0] != 0:
            print(f"[-] Step 15: Encrypted auth failed. Buffer: {repr(a_r)}",
                  flush=True)
            return False
        tok15 = a_r[2:10]
        # 1. Unencrypted sub=4 must be rejected
        r_u3 = sec_git.handle_payload(
            sid, FNC_GIT_PROBE, bytes([4, sec_sess, 0]), encrypted=False
        )
        if not r_u3 or r_u3[0] != GIT_ERR_AUTH:
            print(f"[-] Step 15: Unencrypted sub=4 not rejected. "
                  f"Buffer: {repr(r_u3)}", flush=True)
            return False
        # 2. Unencrypted SYNC_META before sub=4 must be rejected
        sm_req = bytes([sec_sess, 0, 0, 0]) + b"MYPROJ\x00"
        r_sm0 = sec_git.handle_payload(
            sid, FNC_GIT_SYNC_META, sm_req, encrypted=False
        )
        if not r_sm0 or r_sm0[0] != GIT_ERR_AUTH:
            print(f"[-] Step 15: Unauthorized plain RPC not rejected. "
                  f"Buffer: {repr(r_sm0)}", flush=True)
            return False
        # 3. Encrypted sub=4 enc=0 authorizes plain RPC & emits ENCRYPT=0
        r_e3 = sec_git.handle_payload(
            sid, FNC_GIT_PROBE, bytes([4, sec_sess, 0]), encrypted=True
        )
        if r_e3 != bytes([GIT_OK, 0]):
            print(f"[-] Step 15: Encrypted sub=4 enc=0 failed. "
                  f"Buffer: {repr(r_e3)}", flush=True)
            return False
        r_sm1 = sec_git.handle_payload(
            sid, FNC_GIT_SYNC_META, sm_req, encrypted=False
        )
        if not r_sm1 or r_sm1[0] != GIT_OK or b"ENCRYPT=0" not in r_sm1:
            print(f"[-] Step 15: Fast-plain SYNC_META failed. "
                  f"Buffer: {repr(r_sm1)}", flush=True)
            return False
        # 4. Encrypted sub=4 enc=1 re-blocks plain RPC & emits ENCRYPT=1
        r_e3_1 = sec_git.handle_payload(
            sid, FNC_GIT_PROBE, bytes([4, sec_sess, 1]), encrypted=True
        )
        if r_e3_1 != bytes([GIT_OK, 1]):
            print(f"[-] Step 15: Encrypted sub=4 enc=1 failed. "
                  f"Buffer: {repr(r_e3_1)}", flush=True)
            return False
        r_sm2 = sec_git.handle_payload(
            sid, FNC_GIT_SYNC_META, sm_req, encrypted=False
        )
        if not r_sm2 or r_sm2[0] != GIT_ERR_AUTH:
            print(f"[-] Step 15: Plain RPC allowed after ENCRYPT=1! "
                  f"Buffer: {repr(r_sm2)}", flush=True)
            return False
        r_sm3 = sec_git.handle_payload(
            sid, FNC_GIT_SYNC_META, sm_req, encrypted=True
        )
        if not r_sm3 or r_sm3[0] != GIT_OK or b"ENCRYPT=1" not in r_sm3:
            print(f"[-] Step 15: Encrypted SYNC_META missing ENCRYPT=1. "
                  f"Buffer: {repr(r_sm3)}", flush=True)
            return False
        # 5. Re-enable fast-plain then logout (sub=3) -> plain RPC revoked
        sec_git.handle_payload(
            sid, FNC_GIT_PROBE, bytes([4, sec_sess, 0]), encrypted=True
        )
        sec_git.handle_payload(
            sid, FNC_GIT_PROBE, bytes([3, sec_sess]) + tok15, encrypted=True
        )
        r_sm4 = sec_git.handle_payload(
            sid, FNC_GIT_SYNC_META, sm_req, encrypted=False
        )
        if not r_sm4 or r_sm4[0] != GIT_ERR_AUTH:
            print(f"[-] Step 15: Logout did not revoke fast-plain. "
                  f"Buffer: {repr(r_sm4)}", flush=True)
            return False
        print("[+] Step 15: Encrypted-only sub=4, fast-plain, ENCRYPT=0|1, "
              "and logout revocation verified.", flush=True)

        # ---- Step 16: Batched FNC_GIT_HASH & Post-Sync Cache Reuse ----
        print("[*] Step 16: Testing batched hash list & post-sync cache "
              "reuse...", flush=True)
        # Send 2 entries in a single batched RESET|FINALIZE packet
        b1 = b"BATCH1\r\n"
        b2 = b"BATCH2\r\n"
        myproj_dir = os.path.join(git_root, "my_z80app")
        p_b1 = os.path.join(myproj_dir, "BATCH1.TXT")
        p_b2 = os.path.join(myproj_dir, "BATCH2.TXT")
        with open(p_b1, "wb") as fp:
            fp.write(b"BATCH1\n")
        with open(p_b2, "wb") as fp:
            fp.write(b"BATCH2\n")
        subprocess.run(
            ["git", "add", "BATCH1.TXT", "BATCH2.TXT"],
            cwd=myproj_dir, check=True,
        )
        e1 = name_to_fcb11("BATCH1.TXT") + struct.pack(
            "<II", len(b1), crc32_u32(b1)
        )
        e2 = name_to_fcb11("BATCH2.TXT") + struct.pack(
            "<II", len(b2), crc32_u32(b2)
        )
        batch_pl = (
            bytes([sess9, 0, 0x03, len("MYPROJ")])
            + b"MYPROJ"
            + bytes([2])
            + e1
            + e2
        )
        rb = git_srv.handle_payload(sid, FNC_GIT_HASH_LIST, batch_pl)
        if not rb or rb[0] != GIT_OK or rb[1] != 0 or rb[3] != 0:
            print(f"[-] Step 16: Batched hash failed. Buffer: {repr(rb)}",
                  flush=True)
            return False
        # Simulate git pull: modify BATCH1.TXT and delete BATCH2.TXT on host
        with open(p_b1, "wb") as fp:
            fp.write(b"BATCH1_NEW\n")
        os.remove(p_b2)
        # Post-sync sends FINALIZE-only (0x02, count=0, no RESET) reusing cache
        fin_pl = bytes([sess9, 0, 0x02, len("MYPROJ")]) + b"MYPROJ\x00"
        rf = git_srv.handle_payload(sid, FNC_GIT_HASH_LIST, fin_pl)
        if not rf or rf[0] != GIT_OK or rf[2] < 1 or rf[3] != 1:
            print(f"[-] Step 16: Post-sync cache reuse failed. "
                  f"Buffer: {repr(rf)}", flush=True)
            return False
        # Verify BATCH2.TXT is in plan_delete (kind=2, idx=0)
        rd = git_srv.handle_payload(
            sid, FNC_GIT_HASH_LIST, bytes([sess9, 1, 2, 0])
        )
        if not rd or rd[0] != GIT_OK or rd[2:13] != name_to_fcb11("BATCH2.TXT"):
            print(f"[-] Step 16: Expected BATCH2.TXT in plan_delete. "
                  f"Buffer: {repr(rd)}", flush=True)
            return False
        print("[+] Step 16: Batched FNC_GIT_HASH and post-sync cache reuse "
              "verified.", flush=True)

        # ---- Step 17: FNC_GIT_CLONE --DRIVE J0: + --MAX-KB 0 Parsing ----
        print("[*] Step 17: Testing FNC_GIT_CLONE drive + max_kb=0 "
              "parsing...", flush=True)
        from tests.hil.cpnet_git import CLONE_MAP_NAMES, FNC_GIT_CLONE
        url17 = b"https://127.0.0.1:1/never.git"
        r_u17 = git_srv.handle_payload(
            sid, FNC_GIT_CLONE, bytes([sess9, 0, 0x01]) + url17
        )
        if not r_u17 or r_u17[0] != GIT_OK:
            print(f"[-] Step 17: URL upload failed. Buffer: {repr(r_u17)}",
                  flush=True)
            return False
        # sub=1: [sess, 1, flags, depth, tlen, tag, nlen=0, slen, subdir,
        #         dlen=3, "J0:", max_kb_lo=0, max_kb_hi=0]
        c_pl = (
            bytes([sess9, 1, CLONE_MAP_NAMES, 1, 5])
            + b"MKB17"
            + bytes([0, 3])
            + b"src"
            + bytes([3])
            + b"J0:"
            + bytes([0, 0])
        )
        r_c17 = git_srv.handle_payload(sid, FNC_GIT_CLONE, c_pl)
        if not r_c17 or r_c17[0] != GIT_OK:
            print(f"[-] Step 17: Clone start failed. Buffer: {repr(r_c17)}",
                  flush=True)
            return False
        jid17 = r_c17[1]
        job17 = git_srv._get_client(sid).clone_jobs.get(jid17)
        if job17 is None or job17.drive != "J0:" or job17.max_file_kb != 0:
            got_drv = getattr(job17, "drive", None)
            got_mkb = getattr(job17, "max_file_kb", None)
            print(f"[-] Step 17: Bad drive/max_kb: drive={got_drv!r} "
                  f"max_kb={got_mkb!r}", flush=True)
            return False
        # Cancel background clone thread cleanly
        git_srv.handle_payload(
            sid, FNC_GIT_CLONE, bytes([sess9, 3, jid17])
        )
        # Verify omitted/empty drive defaults to client's st.cur_du
        st17 = git_srv._get_client(sid)
        prev_du = st17.cur_du
        st17.cur_du = "K3:"
        git_srv.handle_payload(
            sid, FNC_GIT_CLONE, bytes([sess9, 0, 0x01]) + url17
        )
        c_def = (
            bytes([sess9, 1, CLONE_MAP_NAMES, 1, 5])
            + b"DEF17"
            + bytes([0, 0, 0])
        )
        r_def = git_srv.handle_payload(sid, FNC_GIT_CLONE, c_def)
        jid_def = r_def[1] if len(r_def) >= 2 else 0
        job_def = st17.clone_jobs.get(jid_def)
        if not r_def or r_def[0] != GIT_OK or not job_def or (
            job_def.drive != "K3:"
        ):
            print(f"[-] Step 17: Default cur_du bind failed: "
                  f"drive={getattr(job_def, 'drive', None)!r}", flush=True)
            st17.cur_du = prev_du
            return False
        git_srv.handle_payload(sid, FNC_GIT_CLONE, bytes([sess9, 3, jid_def]))
        # Verify explicit --DRIVE ANY overrides st.cur_du to unbound ("")
        git_srv.handle_payload(
            sid, FNC_GIT_CLONE, bytes([sess9, 0, 0x01]) + url17
        )
        c_any = (
            bytes([sess9, 1, CLONE_MAP_NAMES, 1, 5])
            + b"ANY17"
            + bytes([0, 0, 3])
            + b"ANY"
        )
        r_any = git_srv.handle_payload(sid, FNC_GIT_CLONE, c_any)
        jid_any = r_any[1] if len(r_any) >= 2 else 0
        job_any = st17.clone_jobs.get(jid_any)
        st17.cur_du = prev_du
        if not r_any or r_any[0] != GIT_OK or not job_any or (
            job_any.drive != ""
        ):
            print(f"[-] Step 17: --DRIVE ANY override failed: "
                  f"drive={getattr(job_any, 'drive', None)!r}", flush=True)
            return False
        git_srv.handle_payload(sid, FNC_GIT_CLONE, bytes([sess9, 3, jid_any]))
        print("[+] Step 17: FNC_GIT_CLONE drive default/ANY + --MAX-KB 0 "
              "verified.", flush=True)

        # ---- Step 18: 2KB Native Bulk-Block GET & PUT + NAK Retry ----
        print("[*] Step 18: Testing 2KB BULK_GET / BULK_PUT & NAK retry...",
              flush=True)
        from tests.hil.cpnet_git import (
            BULK_2K_CAP,
            BULK_ACK,
            BULK_NAK,
            BULK_STX,
        )

        class _MemTransport:
            def __init__(self, rx_init: bytes = b"") -> None:
                self.rx = bytearray(rx_init)
                self.tx = bytearray()

            def read_exact(self, size: int, timeout: float):
                if len(self.rx) < size:
                    return None
                out_b = bytes(self.rx[:size])
                del self.rx[:size]
                return out_b

            def write_all(self, data: bytes) -> None:
                self.tx.extend(data)

        # 18a: BULK_PUT 5,000-byte file with 1 corrupted-checksum NAK retry
        bdata = bytes([(i * 37 + 13) & 0xFF for i in range(5000)])
        bdata_txt = b"BULK18 LINE\r\n" * 385  # 5,005 B text file
        f18 = name_to_fcb11("BULK18.TXT")
        r_op = git_srv.handle_payload(
            sid, FNC_GIT_PUT_FILE, bytes([sess9, 0, 6]) + b"MYPROJ" + f18
        )
        if len(r_op) < 2 or r_op[0] != GIT_OK or not (r_op[1] & BULK_2K_CAP):
            print(f"[-] Step 18: OPEN_PUT missing BULK_2K_CAP: {r_op!r}",
                  flush=True)
            return False
        r_bp = git_srv.handle_payload(
            sid, FNC_GIT_PUT_FILE, bytes([sess9, 3])
        )
        if r_bp != bytes([GIT_OK]) or git_srv.pop_pending_bulk() != (
            "put", sid
        ):
            print(f"[-] Step 18: BULK_PUT arm failed: {r_bp!r}", flush=True)
            return False
        # Build 3 blocks (2048, 2048, 909), corrupt block 0 once then resend
        tx_stream = bytearray()
        for idx_b, off_b in enumerate((0, 2048, 4096)):
            ch = bdata_txt[off_b:off_b + 2048]
            lh = struct.pack("<H", len(ch))
            s1, s2 = git_srv._fletcher16(lh + ch)
            if idx_b == 0:
                tx_stream.extend(
                    bytes([BULK_STX]) + lh + ch + bytes([s1 ^ 0xFF, s2])
                )
            tx_stream.extend(bytes([BULK_STX]) + lh + ch + bytes([s1, s2]))
        tx_stream.extend(bytes([BULK_STX, 0, 0]))
        mt_put = _MemTransport(bytes(tx_stream))
        if not git_srv.run_bulk_put(mt_put, sid):
            print("[-] Step 18: run_bulk_put returned False.", flush=True)
            return False
        if BULK_NAK not in mt_put.tx:
            print(f"[-] Step 18: Expected NAK on corrupted block: "
                  f"{bytes(mt_put.tx)!r}", flush=True)
            return False
        crc18 = crc32_u32(bdata_txt)
        r_fp = git_srv.handle_payload(
            sid, FNC_GIT_PUT_FILE,
            bytes([sess9, 2]) + struct.pack("<I", crc18),
        )
        if r_fp != bytes([GIT_OK]):
            print(f"[-] Step 18: FINISH_PUT failed: {r_fp!r}", flush=True)
            return False

        # 18b: BULK_GET same 5,005-byte file with 1 NAK retry on block 0
        r_og = git_srv.handle_payload(
            sid, FNC_GIT_GET_FILE, bytes([sess9, 0, 6]) + b"MYPROJ" + f18
        )
        if len(r_og) < 10 or r_og[0] != GIT_OK or not (r_og[9] & BULK_2K_CAP):
            print(f"[-] Step 18: OPEN_GET missing BULK_2K_CAP: {r_og!r}",
                  flush=True)
            return False
        r_bg = git_srv.handle_payload(
            sid, FNC_GIT_GET_FILE, bytes([sess9, 2])
        )
        if r_bg != bytes([GIT_OK]) or git_srv.pop_pending_bulk() != (
            "get", sid
        ):
            print(f"[-] Step 18: BULK_GET arm failed: {r_bg!r}", flush=True)
            return False
        # Client sends: init ACK, NAK (retry blk 0), ACK, ACK, ACK, final ACK
        mt_get = _MemTransport(
            bytes([BULK_ACK, BULK_NAK, BULK_ACK, BULK_ACK, BULK_ACK, BULK_ACK])
        )
        if not git_srv.run_bulk_get(mt_get, sid):
            print("[-] Step 18: run_bulk_get returned False.", flush=True)
            return False
        # Verify streamed blocks: 4 data blocks (blk0 sent twice) + 3B EOF
        got_raw = bytes(mt_get.tx)
        pos = 0
        rebuilt = bytearray()
        blk_seen = 0
        while pos < len(got_raw):
            assert got_raw[pos] == BULK_STX
            blen = got_raw[pos + 1] | (got_raw[pos + 2] << 8)
            pos += 3
            if blen == 0:
                break
            pl = got_raw[pos:pos + blen]
            s1, s2 = git_srv._fletcher16(
                struct.pack("<H", blen) + pl
            )
            assert got_raw[pos + blen] == s1 and got_raw[pos + blen + 1] == s2
            pos += blen + 2
            blk_seen += 1
            if blk_seen != 1:  # Skip first (NAK'd) copy of block 0
                rebuilt.extend(pl)
        if bytes(rebuilt) != bdata_txt:
            print(f"[-] Step 18: BULK_GET mismatch: len={len(rebuilt)} vs "
                  f"{len(bdata_txt)}", flush=True)
            return False
        print("[+] Step 18: 2KB BULK_GET / BULK_PUT and NAK retry verified.",
              flush=True)

        # ---- Step 19: Pending Protected Tool Hints (No --TOOLS) ----
        print("[*] Step 19: Testing pending protected tool hints on "
              "CPMTOOLS...", flush=True)
        from tests.hil.cpnet_git import (
            FLAG_HASH_ALLOW_TOOLS,
            fcb11_to_name,
        )
        # Reuse CPMTOOLS repo from Step 13 (clear old .PRL files first)
        for fn in os.listdir(trepo):
            if fn.endswith(".PRL") or fn in ("GIT.COM", "SE.COM"):
                os.remove(os.path.join(trepo, fn))
        git_new = b"\xC3\x00\x01" + b"\xAA" * 125
        se_same = b"\xC3\x00\x01" + b"\x55" * 125
        with open(os.path.join(trepo, "GIT.COM"), "wb") as fp:
            fp.write(git_new)
        with open(os.path.join(trepo, "SE.COM"), "wb") as fp:
            fp.write(se_same)
        subprocess.run(
            ["git", "add", "GIT.COM", "SE.COM"], cwd=trepo, check=True
        )
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=t@t.local",
             "commit", "-m", "step19"], cwd=trepo,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
        )

        # Send matching SE.COM hash + stale GIT.COM hash WITHOUT --TOOLS
        e_se = name_to_fcb11("SE.COM") + struct.pack(
            "<II", len(se_same), crc32_u32(se_same)
        )
        e_git = name_to_fcb11("GIT.COM") + struct.pack("<II", 128, 0x12345678)
        r_h19 = git_srv.handle_payload(
            sid, FNC_GIT_HASH_LIST,
            bytes([sess9, 0, 0x03, 8]) + b"CPMTOOLS" + bytes([2])
            + e_se + e_git,
        )
        if len(r_h19) < 7 or r_h19[0] != GIT_OK or r_h19[6] != 1:
            print(f"[-] Step 19: Expected 1 pending protected file: {r_h19!r}",
                  flush=True)
            return False
        r_p19 = git_srv.handle_payload(
            sid, FNC_GIT_HASH_LIST, bytes([sess9, 1, 3, 0])
        )
        if (
            len(r_p19) < 13
            or r_p19[0] != GIT_OK
            or r_p19[1] != 1
            or fcb11_to_name(r_p19[2:13]) != "GIT.COM"
        ):
            print(f"[-] Step 19: Expected GIT.COM from kind=3: {r_p19!r}",
                  flush=True)
            return False

        # Exec 'reset --hard' WITHOUT --TOOLS must still set FLAG_EXEC_MUTATED
        # so DO_POST_SYNC runs and prints pending (--TOOLS) hints.
        r_rst19 = git_srv.handle_payload(
            sid, FNC_GIT_EXEC,
            bytes([sess9, 1, 0x04, 8]) + b"CPMTOOLS" + b"RESET --HARD",
        )
        if (
            len(r_rst19) < 3
            or r_rst19[0] != GIT_OK
            or r_rst19[1] != 0
            or not (r_rst19[2] & FLAG_EXEC_MUTATED)
        ):
            print(f"[-] Step 19: RESET --HARD without --TOOLS missed "
                  f"FLAG_EXEC_MUTATED: {r_rst19!r}", flush=True)
            return False

        # With --TOOLS: n_prot_pending == 0 and GIT.COM is in plan_download
        r_h19t = git_srv.handle_payload(
            sid, FNC_GIT_HASH_LIST,
            bytes([sess9, 0, 0x03 | FLAG_HASH_ALLOW_TOOLS, 8])
            + b"CPMTOOLS" + bytes([2]) + e_se + e_git,
        )
        if (
            len(r_h19t) < 7
            or r_h19t[0] != GIT_OK
            or r_h19t[6] != 0
            or r_h19t[2] < 1
        ):
            print(f"[-] Step 19: --TOOLS plan mismatch: {r_h19t!r}",
                  flush=True)
            return False
        print("[+] Step 19: Pending protected tool hints (kind=3) verified.",
              flush=True)

        # ------------------------------------------------------------------
        # Step 20: 3-wire write_bulk pacing & XMODEM 0x1A binary tail match
        # ------------------------------------------------------------------
        print("[*] Step 20: Testing write_bulk 3-wire pacing & 0x1A tail...",
              flush=True)
        from tests.hil.cpnet_git import _cpm_record_matches
        from tests.hil.cpnet_server import SerialDriverTransport

        raw_com = b"\xC3\x00\x01" + bytes(range(1, 200))
        hp = (len(raw_com), crc32_u32(raw_com))
        pad_n = 128 - (len(raw_com) % 128)
        p_nul = raw_com + (b"\x00" * pad_n)
        p_eof = raw_com + (b"\x1a" * pad_n)
        p_bad = raw_com + (b"\x55" * pad_n)
        if not _cpm_record_matches(
            (len(p_nul), crc32_u32(p_nul)), hp, raw_com, "GIT.COM"
        ):
            print("[-] Step 20: 0x00-padded binary tail failed.", flush=True)
            return False
        if not _cpm_record_matches(
            (len(p_eof), crc32_u32(p_eof)), hp, raw_com, "GIT.COM"
        ):
            print("[-] Step 20: 0x1A-padded binary tail failed.", flush=True)
            return False
        if _cpm_record_matches(
            (len(p_bad), crc32_u32(p_bad)), hp, raw_com, "GIT.COM"
        ):
            print("[-] Step 20: Bad binary tail wrongly matched.", flush=True)
            return False

        class _FakeDrv:
            def __init__(self, rtscts: bool) -> None:
                self.rtscts = rtscts
                self.chunks: list[bytes] = []

            def write(self, data: bytes) -> None:
                self.chunks.append(bytes(data))

        payload_64 = bytes(range(64))
        drv_fc = _FakeDrv(rtscts=True)
        SerialDriverTransport(drv_fc).write_bulk(payload_64)
        drv_nofc = _FakeDrv(rtscts=False)
        SerialDriverTransport(drv_nofc).write_bulk(payload_64)
        if drv_fc.chunks != [payload_64]:
            print(f"[-] Step 20: RTS/CTS write_bulk fragmented: "
                  f"{len(drv_fc.chunks)}", flush=True)
            return False
        if (
            len(drv_nofc.chunks) != 32
            or b"".join(drv_nofc.chunks) != payload_64
            or any(len(c) > 2 for c in drv_nofc.chunks)
        ):
            print(f"[-] Step 20: no-flow-ctrl write_bulk mismatch: "
                  f"{[len(c) for c in drv_nofc.chunks]}", flush=True)
            return False
        print("[+] Step 20: write_bulk 3-wire pacing & 0x1A tail verified.",
              flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All CP/NET-GIT Protocol tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
