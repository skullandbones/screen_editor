#!/usr/bin/env python3
"""
tests/test_cpnet_git_subdir_convert.py - Regression Tests (Bugs 2.1.85 & 2.1.86)

Verifies:
- Bug 2.1.85: --SUBDIR + --CONVERT keeps converted 8.3 files inside <subdir>,
  writes SUBDIR=<subdir> in CONFIG.GIT, and does not sweep root files into
  FILES.GIT.
- Bug 2.1.86: GIT_EXEC commit/tag with explicit -m/--message succeeds even
  when a GITMSG.TMP body buffer was uploaded (cflags bit 0 set).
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
    CLONE_CONVERT_BRANCH,
    CLONE_CRLF_COMMIT,
    CpnetGitService,
    FLAG_MORE_DATA,
    FNC_GIT_EXEC,
    FNC_GIT_PUT_FILE,
    FNC_GIT_READ_OUT,
    FNC_GIT_SYNC_META,
    GIT_OK,
    _CloneJob,
    crc32_u32,
    name_to_fcb11,
)
from tests.hil.cpnet_term import (
    AUTH_MODE_WHITENED_PASS,
    CpnetTermService,
    FNC_TERM_AUTH,
    FNC_TERM_CHALLENGE,
    TERM_OK,
    create_auth_file_entry,
)


def _auth(term: CpnetTermService, sid: int, user: str, pw: str) -> int:
    r_ch = term.handle_payload(sid, FNC_TERM_CHALLENGE, b"")
    assert r_ch[0] == TERM_OK
    sess_id = r_ch[1]
    nonce = r_ch[2:18]
    ub = user.encode("ascii")
    cred = bytes(b ^ nonce[i % len(nonce)] for i, b in enumerate(pw.encode()))
    pl = (
        bytes([sess_id, AUTH_MODE_WHITENED_PASS, len(ub)])
        + ub
        + bytes([len(cred)])
        + cred
    )
    r_au = term.handle_payload(sid, FNC_TERM_AUTH, pl)
    assert r_au[0] == TERM_OK
    return sess_id


def _read_meta(srv: CpnetGitService, sid: int, sess: int, which: int,
               tag: str = "") -> bytes:
    buf = bytearray()
    offset = 0
    while True:
        req = (
            bytes([sess, which])
            + struct.pack("<H", offset)
            + tag.encode("ascii")
            + b"\x00"
        )
        rsp = srv.handle_payload(sid, FNC_GIT_SYNC_META, req)
        assert rsp[0] == GIT_OK
        chunk = rsp[4:]
        buf.extend(chunk)
        offset += len(chunk)
        if not (rsp[1] & FLAG_MORE_DATA):
            break
    return bytes(buf)


def _read_out(srv: CpnetGitService, sid: int, sess: int) -> bytes:
    buf = bytearray()
    offset = 0
    while True:
        req = bytes([sess]) + struct.pack("<H", offset)
        rsp = srv.handle_payload(sid, FNC_GIT_READ_OUT, req)
        assert rsp[0] == GIT_OK
        chunk = rsp[4:]
        buf.extend(chunk)
        offset += len(chunk)
        if not (rsp[1] & FLAG_MORE_DATA):
            break
    return bytes(buf)


def _put_file(srv: CpnetGitService, sid: int, sess: int, tag: str,
              fname: str, data: bytes) -> int:
    tb = tag.encode("ascii")
    r0 = srv.handle_payload(
        sid, FNC_GIT_PUT_FILE,
        bytes([sess, 0, len(tb)]) + tb + name_to_fcb11(fname),
    )
    if r0[0] != GIT_OK:
        return r0[0]
    r1 = srv.handle_payload(sid, FNC_GIT_PUT_FILE, bytes([sess, 1]) + data)
    if r1[0] != GIT_OK:
        return r1[0]
    r2 = srv.handle_payload(
        sid, FNC_GIT_PUT_FILE,
        bytes([sess, 2]) + struct.pack("<I", crc32_u32(data)),
    )
    return r2[0]


def main() -> int:
    t0 = time.monotonic()
    sid = 0xFF

    with tempfile.TemporaryDirectory(prefix="cpnet_git_reg_") as tmp:
        print("[*] Step 1: Setting up local Git repo with root and subdir "
              "files...", flush=True)
        git_root = os.path.join(tmp, "git_root")
        repo_dir = os.path.join(git_root, "subconv")
        os.makedirs(os.path.join(repo_dir, "sub"), exist_ok=True)
        env = os.environ.copy()
        env["GIT_AUTHOR_NAME"] = "Test"
        env["GIT_AUTHOR_EMAIL"] = "t@example.com"
        env["GIT_COMMITTER_NAME"] = "Test"
        env["GIT_COMMITTER_EMAIL"] = "t@example.com"
        subprocess.run(["git", "init", "-b", "master"], cwd=repo_dir,
                       env=env, check=True, capture_output=True)
        with open(os.path.join(repo_dir, "2.TXT"), "w", encoding="ascii") as f:
            f.write("root 2.txt\n")
        with open(os.path.join(repo_dir, "DEMO.MD"), "w",
                  encoding="ascii") as f:
            f.write("root demo\n")
        with open(os.path.join(repo_dir, "sub", "long_routine.c"), "w",
                  encoding="ascii") as f:
            f.write("int f(void) { return 1; }\n")
        subprocess.run(["git", "add", "."], cwd=repo_dir, env=env,
                       check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "initial"], cwd=repo_dir,
                       env=env, check=True, capture_output=True)
        print("[+] Step 1: Local test repository created.", flush=True)

        print("[*] Step 2: Testing --SUBDIR --CONVERT isolation "
              "(Bug 2.1.85)...", flush=True)
        auth_file = os.path.join(tmp, "auth.txt")
        with open(auth_file, "w", encoding="ascii") as fp:
            fp.write(create_auth_file_entry("cpmuser", "secret123") + "\n")
        os.chmod(auth_file, 0o600)
        term = CpnetTermService(
            enabled=False, allowed_user="cpmuser", auth_file=auth_file,
            fail_delay_s=0.0, allow_ext_auth=True, allow_insecure_auth=True,
        )
        srv = CpnetGitService(
            enabled=True, git_root=git_root, term_service=term
        )
        sess = _auth(term, sid, "cpmuser", "secret123")

        job = _CloneJob(
            job_id=1, tag="SUBC", rname="subconv",
            url="https://example.invalid/demo.git", subdir="sub",
            flags=CLONE_CONVERT_BRANCH | CLONE_CRLF_COMMIT,
            depth=1, target_dir=repo_dir,
        )
        ok, msg = srv._convert_repo_to_cpm_branch(job, env)
        if not ok:
            print(f"[-] Step 2: Convert failed. Buffer: {msg!r}", flush=True)
            return 1
        if not os.path.isfile(os.path.join(repo_dir, "sub", "LONG_ROU.C")):
            print("[-] Step 2: Converted file missing under sub/.", flush=True)
            return 1
        if os.path.exists(os.path.join(repo_dir, "LONG_ROU.C")):
            print("[-] Step 2: Converted file escaped to repo root.",
                  flush=True)
            return 1
        cfg = _read_meta(srv, sid, sess, 0, "SUBC")
        fls = _read_meta(srv, sid, sess, 1, "SUBC").decode("utf-8")
        if b"SUBDIR=sub" not in cfg:
            print(f"[-] Step 2: SUBDIR=sub missing in CONFIG.GIT. "
                  f"Buffer: {cfg!r}", flush=True)
            return 1
        if "2.TXT" in fls or "DEMO.MD" in fls or "LONG_ROU.C" not in fls:
            print(f"[-] Step 2: Root files leaked or subdir file missing. "
                  f"Buffer: {fls!r}", flush=True)
            return 1
        print("[+] Step 2: --SUBDIR --CONVERT isolation verified.", flush=True)

        print("[*] Step 3: Testing commit -m precedence over GITMSG.TMP body "
              "(Bug 2.1.86)...", flush=True)
        srv.handle_payload(
            sid, FNC_GIT_EXEC,
            bytes([sess, 0, 1]) + b"Stale GITMSG.TMP body\r\n",
        )
        rc_p = _put_file(
            srv, sid, sess, "SUBC", "SUBNEW.C", b"int g(void){return 2;}\r\n"
        )
        if rc_p != GIT_OK:
            print(f"[-] Step 3: PUT SUBNEW.C failed rc={rc_p}.", flush=True)
            return 1
        tb = b"SUBC"
        srv.handle_payload(
            sid, FNC_GIT_EXEC,
            bytes([sess, 1, 0x04, len(tb)]) + tb + b"ADD SUBNEW.C",
        )
        rsp = srv.handle_payload(
            sid, FNC_GIT_EXEC,
            bytes([sess, 1, 0x01, len(tb)]) + tb
            + b'commit -m "explicit override"',
        )
        out = _read_out(srv, sid, sess)
        if len(rsp) < 2 or rsp[0] != GIT_OK or rsp[1] != 0:
            print(f"[-] Step 3: commit -m failed rsp={rsp!r}. "
                  f"Buffer: {out!r}", flush=True)
            return 1
        print("[+] Step 3: commit -m succeeded cleanly with GITMSG.TMP "
              "present.", flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All CP/NET-GIT Subdir-Convert & Commit-M tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
