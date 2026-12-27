#!/usr/bin/env python3
"""
tests/test_git_com_cpmtools.py - Option A Protection & CPMTOOLS --TOOLS Suite

Validates both the host CP/NET-GIT service (tests/hil/cpnet_git.py) and the
Z80 standalone GIT.COM binary on RomWBW CP/M 2.2:
1. Option A protected-file rejection on normal repos (explicit error instead
   of Git's misleading 'pathspec did not match any files').
2. Strict ACTIVE=CPMTOOLS enforcement for --TOOLS (client & host guards).
3. Always-protected control files (CONFIG.GIT, FILES.GIT, GITMSG.TMP,
   GIT.$$$) blocked even when --TOOLS is active on CPMTOOLS.
4. Binary-safe upload, commit, and fresh-drive checkout (SYNC & CHECKOUT) of
   GIT.COM, PLUGIN.CFG, and ROT13.PRL in CPMTOOLS without Xmodem.
5. Real Z80 GIT.COM execution on RomWBW CP/M 2.2 verifying CLI guards,
   binary 0x1A-safe upload, and fresh-drive download of a .PRL binary.
"""

import os
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import tty
import zlib

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_git import (  # noqa: E402
    CPMTOOLS_TAG,
    FLAG_EXEC_ALLOW_TOOLS,
    FLAG_EXEC_MUTATED,
    FLAG_HASH_ALLOW_TOOLS,
    FLAG_MORE_DATA,
    FNC_GIT_EXEC,
    FNC_GIT_GET_FILE,
    FNC_GIT_HASH_LIST,
    FNC_GIT_INIT_REPO,
    FNC_GIT_PUT_FILE,
    FNC_GIT_READ_OUT,
    FNC_GIT_SYNC_META,
    GIT_ERR_BAD_CMD,
    GIT_OK,
    CpnetGitService,
    crc32_u32,
    is_eligible_cpm_83,
    name_to_fcb11,
)
from tests.hil.cpnet_term import (  # noqa: E402
    AUTH_MODE_WHITENED_PASS,
    FNC_TERM_AUTH,
    FNC_TERM_CHALLENGE,
    TERM_OK,
    CpnetTermService,
    create_auth_file_entry,
)


def _auth(term: CpnetTermService, sid: int = 0xFF) -> int:
    ch = term.handle_payload(sid, FNC_TERM_CHALLENGE, b"")
    assert ch[0] == TERM_OK and len(ch) >= 18
    sess_id = ch[1]
    nonce = ch[2:18]
    user = b"cpmuser"
    pw = b"secret99"
    masked = bytes(pw[i] ^ nonce[i % len(nonce)] for i in range(len(pw)))
    req = (
        bytes([sess_id, AUTH_MODE_WHITENED_PASS, len(user)])
        + user
        + bytes([len(masked)])
        + masked
    )
    resp = term.handle_payload(sid, FNC_TERM_AUTH, req)
    assert resp[0] == TERM_OK
    return sess_id


def _read_meta(srv: CpnetGitService, sid: int, sess: int, which: int,
               tag: str) -> bytes:
    buf = bytearray()
    off = 0
    while True:
        req = (
            bytes([sess, which])
            + struct.pack("<H", off)
            + tag.encode("ascii")
            + b"\x00"
        )
        r = srv.handle_payload(sid, FNC_GIT_SYNC_META, req)
        assert r[0] == GIT_OK
        buf.extend(r[4:])
        off += len(r[4:])
        if not (r[1] & FLAG_MORE_DATA):
            break
    return bytes(buf)


def _exec_git(srv: CpnetGitService, sid: int, sess: int, tag: str, cmd: str,
              flags: int = 0x04) -> tuple:
    tb = tag.encode("ascii")
    req = bytes([sess, 1, flags, len(tb)]) + tb + cmd.encode("ascii")
    r = srv.handle_payload(sid, FNC_GIT_EXEC, req)
    assert r[0] == GIT_OK, f"exec rpc error {r}"
    rc, oflags = r[1], r[2]
    out = bytearray()
    if oflags & FLAG_MORE_DATA:
        off = 0
        while True:
            rr = srv.handle_payload(
                sid, FNC_GIT_READ_OUT, bytes([sess]) + struct.pack("<H", off)
            )
            assert rr[0] == GIT_OK
            out.extend(rr[4:])
            off += len(rr[4:])
            if not (rr[1] & FLAG_MORE_DATA):
                break
    return rc, oflags, bytes(out)


def _put_file(srv: CpnetGitService, sid: int, sess: int, tag: str, fname: str,
              data: bytes) -> int:
    tb = tag.encode("ascii")
    r0 = srv.handle_payload(
        sid,
        FNC_GIT_PUT_FILE,
        bytes([sess, 0, len(tb)]) + tb + name_to_fcb11(fname),
    )
    if r0[0] != GIT_OK:
        return r0[0]
    for off in range(0, len(data), 96):
        r1 = srv.handle_payload(
            sid, FNC_GIT_PUT_FILE, bytes([sess, 1]) + data[off:off + 96]
        )
        if r1[0] != GIT_OK:
            return r1[0]
    r2 = srv.handle_payload(
        sid,
        FNC_GIT_PUT_FILE,
        bytes([sess, 2]) + struct.pack("<I", crc32_u32(data)),
    )
    return r2[0]


def _get_file(srv: CpnetGitService, sid: int, sess: int, tag: str,
              fname: str) -> bytes:
    tb = tag.encode("ascii")
    r0 = srv.handle_payload(
        sid,
        FNC_GIT_GET_FILE,
        bytes([sess, 0, len(tb)]) + tb + name_to_fcb11(fname),
    )
    assert r0[0] == GIT_OK, f"open_get failed: {r0}"
    exp_sz, exp_crc = struct.unpack_from("<II", r0, 1)
    buf = bytearray()
    off = 0
    while True:
        r1 = srv.handle_payload(
            sid, FNC_GIT_GET_FILE, bytes([sess, 1]) + struct.pack("<I", off)
        )
        assert r1[0] == GIT_OK
        buf.extend(r1[2:])
        off += len(r1[2:])
        if not (r1[1] & FLAG_MORE_DATA):
            break
    out = bytes(buf)
    assert len(out) == exp_sz and crc32_u32(out) == exp_crc
    return out


def _hash_plan(srv: CpnetGitService, sid: int, sess: int, tag: str,
               entries: list, allow_tools: bool = False) -> tuple:
    tb = tag.encode("ascii")
    tbit = FLAG_HASH_ALLOW_TOOLS if allow_tools else 0
    if not entries:
        req = bytes([sess, 0, 0x03 | tbit, len(tb)]) + tb + bytes([0])
        r = srv.handle_payload(sid, FNC_GIT_HASH_LIST, req)
        return r[0], (r[1], r[2], r[3]) if r[0] == GIT_OK else (0, 0, 0)
    last_r = b""
    for idx, (fname, sz, crc) in enumerate(entries):
        seq = (0x01 | tbit) if idx == 0 else 0
        if idx == len(entries) - 1:
            seq |= 0x02
        item = name_to_fcb11(fname) + struct.pack("<II", sz, crc)
        req = bytes([sess, 0, seq, len(tb)]) + tb + bytes([1]) + item
        last_r = srv.handle_payload(sid, FNC_GIT_HASH_LIST, req)
        if last_r[0] != GIT_OK:
            return last_r[0], (0, 0, 0)
    return last_r[0], (last_r[1], last_r[2], last_r[3])


def _fetch_plan_names(srv: CpnetGitService, sid: int, sess: int, kind: int,
                      count: int) -> list:
    out = []
    for idx in range(count):
        r = srv.handle_payload(
            sid, FNC_GIT_HASH_LIST, bytes([sess, 1, kind, idx])
        )
        assert r[0] == GIT_OK and r[1] == 1
        stem = r[2:10].decode("ascii").rstrip(" ")
        ext = r[10:13].decode("ascii").rstrip(" ")
        out.append(f"{stem}.{ext}" if ext else stem)
    return out


def run_host_protocol_tests() -> bool:
    tmp = tempfile.mkdtemp(prefix="se_cpmtools_proto_")
    try:
        auth_file = os.path.join(tmp, "users.auth")
        with open(auth_file, "w", encoding="utf-8") as fp:
            fp.write(create_auth_file_entry("cpmuser", "secret99"))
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
        srv = CpnetGitService(
            enabled=True, git_root=git_root, term_service=term
        )
        sid = 0xFF
        sess = _auth(term, sid)

        print("[*] Step 1: Testing Option A protected-file rejection on "
              "normal repo...", flush=True)
        for tag, rname in (("MYPROJ", "myproj"), (CPMTOOLS_TAG, "cpmtools")):
            tb = tag.encode("ascii")
            rb = rname.encode("ascii")
            r = srv.handle_payload(
                sid,
                FNC_GIT_INIT_REPO,
                bytes([sess, len(tb)]) + tb + bytes([len(rb)]) + rb,
            )
            if r[0] != GIT_OK:
                print(f"[-] Step 1: Init {tag} failed: {r}", flush=True)
                return False
            rdir = os.path.join(git_root, rname)
            subprocess.run(
                ["git", "config", "user.name", "CP/M Test"],
                cwd=rdir, check=True,
            )
            subprocess.run(
                ["git", "config", "user.email", "cpm@test.local"],
                cwd=rdir, check=True,
            )

        for blocked in ("GIT.COM", "SE.COM", "SECZ80.PRL", "HELP.OVL",
                        "PLUGIN.CFG"):
            if is_eligible_cpm_83(blocked, allow_tools=False):
                print(f"[-] Step 1: {blocked} should be excluded by default.",
                      flush=True)
                return False
            rc, _, out = _exec_git(srv, sid, sess, "MYPROJ", f"ADD {blocked}")
            if rc == 0 or b"protected CP/M tool" not in out:
                print(f"[-] Step 1: Expected Option A tool error for "
                      f"{blocked}. Buffer: {repr(out)}", flush=True)
                return False

        for ctl in ("CONFIG.GIT", "FILES.GIT", "GITMSG.TMP", "GIT.$$$"):
            rc, _, out = _exec_git(srv, sid, sess, "MYPROJ", f"ADD {ctl}")
            if rc == 0 or b"protected CP/NET-GIT control" not in out:
                print(f"[-] Step 1: Expected control file error for {ctl}. "
                      f"Buffer: {repr(out)}", flush=True)
                return False
        print("[+] Step 1: Option A protected-file diagnostics verified.",
              flush=True)

        print("[*] Step 2: Testing --TOOLS active-repo CPMTOOLS guard and "
              "control-file lock...", flush=True)
        st_code, _ = _hash_plan(
            srv, sid, sess, "MYPROJ", [], allow_tools=True
        )
        if st_code != GIT_ERR_BAD_CMD:
            print(f"[-] Step 2: Expected GIT_ERR_BAD_CMD for --TOOLS hash "
                  f"on MYPROJ, got {st_code}.", flush=True)
            return False
        rc, _, out = _exec_git(
            srv, sid, sess, "MYPROJ", "ADD GIT.COM",
            flags=0x04 | FLAG_EXEC_ALLOW_TOOLS,
        )
        if rc == 0 or b"requires active repo CPMTOOLS" not in out:
            print(f"[-] Step 2: Expected CPMTOOLS active-repo guard error. "
                  f"Buffer: {repr(out)}", flush=True)
            return False
        rc, _, out = _exec_git(
            srv, sid, sess, CPMTOOLS_TAG, "ADD CONFIG.GIT",
            flags=0x04 | FLAG_EXEC_ALLOW_TOOLS,
        )
        if rc == 0 or b"protected CP/NET-GIT control" not in out:
            print(f"[-] Step 2: CONFIG.GIT must remain blocked even with "
                  f"--TOOLS. Buffer: {repr(out)}", flush=True)
            return False
        print("[+] Step 2: Active-repo CPMTOOLS and control guards verified.",
              flush=True)

        print("[*] Step 3: Uploading & committing GIT.COM, PLUGIN.CFG, and "
              "ROT13.PRL into CPMTOOLS...", flush=True)
        with open(os.path.join(REPO_ROOT, "GIT.COM"), "rb") as fp:
            git_com_bytes = fp.read()
        with open(os.path.join(REPO_ROOT, "plugins", "ROT13.PRL"), "rb") as fp:
            rot13_bytes = fp.read()
        cfg_bytes = b"SLOT0=ROT13.PRL,TPA\r\n"

        # Pad GIT.COM to 128B as CP/M stores it; leave ROT13.PRL unpadded
        # to verify both exact and 128B-padded binary matching!
        if len(git_com_bytes) % 128:
            git_com_cpm = git_com_bytes + b"\x00" * (
                128 - (len(git_com_bytes) % 128)
            )
        else:
            git_com_cpm = git_com_bytes

        st_code, (nup, ndn, ndel) = _hash_plan(
            srv, sid, sess, CPMTOOLS_TAG,
            [
                ("GIT.COM", len(git_com_cpm), crc32_u32(git_com_cpm)),
                ("PLUGIN.CFG", len(cfg_bytes), crc32_u32(cfg_bytes)),
                ("ROT13.PRL", len(rot13_bytes), crc32_u32(rot13_bytes)),
            ],
            allow_tools=True,
        )
        if st_code != GIT_OK or nup != 3:
            print(f"[-] Step 3: Expected 3 tool uploads, got st={st_code} "
                  f"up={nup} dn={ndn} del={ndel}.", flush=True)
            return False

        for fname, payload in (
            ("GIT.COM", git_com_cpm),
            ("PLUGIN.CFG", cfg_bytes),
            ("ROT13.PRL", rot13_bytes),
        ):
            rc_p = _put_file(srv, sid, sess, CPMTOOLS_TAG, fname, payload)
            if rc_p != GIT_OK:
                print(f"[-] Step 3: PUT {fname} failed ({rc_p}).", flush=True)
                return False

        rc, _, out = _exec_git(
            srv, sid, sess, CPMTOOLS_TAG, "ADD GIT.COM PLUGIN.CFG ROT13.PRL",
            flags=0x04 | FLAG_EXEC_ALLOW_TOOLS,
        )
        if rc != 0:
            print(f"[-] Step 3: git add failed ({rc}). Buffer: {repr(out)}",
                  flush=True)
            return False
        rc, _, out = _exec_git(
            srv, sid, sess, CPMTOOLS_TAG, 'COMMIT -M "Initial CP/M tools"',
            flags=0x04 | FLAG_EXEC_ALLOW_TOOLS,
        )
        if rc != 0:
            print(f"[-] Step 3: git commit failed ({rc}). Buffer: {repr(out)}",
                  flush=True)
            return False

        manifest = _read_meta(srv, sid, sess, 1, CPMTOOLS_TAG)
        if (b"[CPMTOOLS]" not in manifest or b"GIT.COM" not in manifest or
                b"ROT13.PRL" not in manifest or b"PLUGIN.CFG" not in manifest):
            print(f"[-] Step 3: FILES.GIT missing CPMTOOLS entries. "
                  f"Buffer: {repr(manifest)}", flush=True)
            return False
        print("[+] Step 3: CPMTOOLS commit & FILES.GIT manifest verified.",
              flush=True)

        print("[*] Step 4: Testing fresh-drive SYNC & CHECKOUT without "
              "Xmodem...", flush=True)
        # Fresh empty drive K: sends empty hash list with FLAG_HASH_ALLOW_TOOLS
        st_code, (nup, ndn, ndel) = _hash_plan(
            srv, sid, sess, CPMTOOLS_TAG, [], allow_tools=True
        )
        if st_code != GIT_OK or nup != 0 or ndn != 3 or ndel != 0:
            print(f"[-] Step 4: Fresh-drive plan mismatch: st={st_code} "
                  f"up={nup} dn={ndn} del={ndel}.", flush=True)
            return False
        dn_names = _fetch_plan_names(srv, sid, sess, 1, ndn)
        if sorted(dn_names) != ["GIT.COM", "PLUGIN.CFG", "ROT13.PRL"]:
            print(f"[-] Step 4: Unexpected download list: {dn_names}",
                  flush=True)
            return False

        # Also verify CHECKOUT on already-checked-out branch sets FLAG_MUTATED
        # when local CP/M drive is empty!
        rc, oflags, out = _exec_git(
            srv, sid, sess, CPMTOOLS_TAG, "CHECKOUT HEAD",
            flags=0x04 | FLAG_EXEC_ALLOW_TOOLS,
        )
        if rc != 0 or not (oflags & FLAG_EXEC_MUTATED):
            print(f"[-] Step 4: Fresh-drive CHECKOUT did not set "
                  f"FLAG_EXEC_MUTATED. rc={rc} flags={oflags} "
                  f"Buffer: {repr(out)}", flush=True)
            return False

        got_git = _get_file(srv, sid, sess, CPMTOOLS_TAG, "GIT.COM")
        got_rot = _get_file(srv, sid, sess, CPMTOOLS_TAG, "ROT13.PRL")
        got_cfg = _get_file(srv, sid, sess, CPMTOOLS_TAG, "PLUGIN.CFG")
        if (got_git != git_com_cpm or got_rot != rot13_bytes or
                got_cfg != cfg_bytes):
            print("[-] Step 4: Fresh-drive downloaded bytes mismatch.",
                  flush=True)
            return False

        # Verify 128B zero-padded CP/M record of unpadded ROT13.PRL matches
        # cleanly on next sync with zero spurious re-upload/download!
        rot_pad = rot13_bytes + b"\x00" * (128 - (len(rot13_bytes) % 128))
        st_code, (nup, ndn, ndel) = _hash_plan(
            srv, sid, sess, CPMTOOLS_TAG,
            [
                ("GIT.COM", len(git_com_cpm), crc32_u32(git_com_cpm)),
                ("PLUGIN.CFG", len(cfg_bytes), crc32_u32(cfg_bytes)),
                ("ROT13.PRL", len(rot_pad), crc32_u32(rot_pad)),
            ],
            allow_tools=True,
        )
        if st_code != GIT_OK or (nup, ndn, ndel) != (0, 0, 0):
            print(f"[-] Step 4: Post-checkout re-sync not clean: "
                  f"up={nup} dn={ndn} del={ndel}.", flush=True)
            return False
        print("[+] Step 4: Fresh-drive checkout & 128B binary sync verified.",
              flush=True)

        # ---- Step 5: Custom ALLOW_TOOLS=1 repo (NEXTSE + SUBDIR=SE) ----
        print("[*] Step 5: Testing ALLOW_TOOLS=1 custom repo (NEXTSE, "
              "SUBDIR=SE, MAP_NAMES=0)...", flush=True)
        git_root2 = os.path.join(tmp, "git_root_nextse")
        nse_dir = os.path.join(git_root2, "nextse")
        os.makedirs(os.path.join(nse_dir, "SE", "native"), exist_ok=True)
        subprocess.run(
            ["git", "init", "-q"], cwd=nse_dir, check=True,
        )
        subprocess.run(
            ["git", "config", "user.email", "test@example.com"],
            cwd=nse_dir, check=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "Test"],
            cwd=nse_dir, check=True,
        )
        with open(os.path.join(nse_dir, "CONFIG.GIT"), "w",
                  encoding="ascii") as fp:
            fp.write("[NEXTSE]\nSUBDIR=SE\nEOL=CRLF\n"
                     "AUTOSYNC=1\nALLOW_TOOLS=1\n")
        se_samples = {
            "SE/SE_NEXT.COM": b"\xC3\x00\x01" + b"\x00" * 125,
            "SE/NEXTFS.PRL": b"\x00\x80\x00" + b"\xAB" * 125,
            "SE/HELPNEXT.OVL": b"\x00\x80\x00" + b"\xCD" * 125,
            "SE/PLUGIN.CFG": b"SLOT1=NEXTFS.PRL\r\n",
            "SE/native/SE": b"\x00" * 256,
            "SE/native/.se": b"\x00" * 256,
            "SE/native/SE.NEX": b"\x00" * 256,
        }
        for rel_p, body in se_samples.items():
            with open(os.path.join(nse_dir, rel_p), "wb") as fp:
                fp.write(body)
        subprocess.run(
            ["git", "add", "SE"], cwd=nse_dir, check=True,
        )
        subprocess.run(
            ["git", "commit", "-q", "-m", "Add SE and SE/native fixtures"],
            cwd=nse_dir, check=True,
        )

        srv2 = CpnetGitService(
            enabled=True, git_root=git_root2, term_service=term
        )
        cfg_meta = _read_meta(srv2, sid, sess, 0, "NEXTSE")
        if b"[NEXTSE]" not in cfg_meta or b"ALLOW_TOOLS=1" not in cfg_meta:
            print(f"[-] Step 5: Synthesized CONFIG.GIT missing ALLOW_TOOLS=1. "
                  f"Buffer: {repr(cfg_meta)}", flush=True)
            return False

        nse_files = _read_meta(srv2, sid, sess, 1, "NEXTSE")
        nse_sec = nse_files.split(b"[NEXTSE]", 1)[1].split(b"\r\n[", 1)[0]
        for must_have in (
            b"SE_NEXT.COM", b"NEXTFS.PRL", b"HELPNEXT.OVL", b"PLUGIN.CFG"
        ):
            if must_have not in nse_sec:
                print(f"[-] Step 5: FILES.GIT missing {must_have!r}. "
                      f"Buffer: {repr(nse_sec)}", flush=True)
                return False
        if b"native" in nse_sec or b"SE.NEX" in nse_sec:
            print(f"[-] Step 5: SE/native leaked into NEXTSE FILES.GIT. "
                  f"Buffer: {repr(nse_sec)}", flush=True)
            return False

        # Without --TOOLS: only SE_NEXT.COM downloads (3 tools pending)
        st_no, (u0, d0, del0) = _hash_plan(
            srv2, sid, sess, "NEXTSE", [], allow_tools=False
        )
        if st_no != GIT_OK or (u0, d0, del0) != (0, 1, 0):
            print(f"[-] Step 5: Expected 1 non-tool download without --TOOLS, "
                  f"got st={st_no} up={u0} dn={d0} del={del0}.", flush=True)
            return False

        # With --TOOLS: all 4 SE/ files download; CONFIG.GIT still blocked
        st_tl, (u1, d1, del1) = _hash_plan(
            srv2, sid, sess, "NEXTSE", [], allow_tools=True
        )
        if st_tl != GIT_OK or (u1, d1, del1) != (0, 4, 0):
            print(f"[-] Step 5: Expected 4 downloads with --TOOLS on NEXTSE, "
                  f"got st={st_tl} up={u1} dn={d1} del={del1}.", flush=True)
            return False

        got_prl = _get_file(srv2, sid, sess, "NEXTSE", "NEXTFS.PRL")
        if got_prl != se_samples["SE/NEXTFS.PRL"]:
            print("[-] Step 5: NEXTFS.PRL download mismatch.", flush=True)
            return False

        rc_c, _, out_c = _exec_git(
            srv2, sid, sess, "NEXTSE", "ADD CONFIG.GIT",
            flags=0x04 | FLAG_EXEC_ALLOW_TOOLS,
        )
        if rc_c == 0 or b"control file" not in out_c:
            print(f"[-] Step 5: CONFIG.GIT must remain blocked on NEXTSE. "
                  f"Buffer: {repr(out_c)}", flush=True)
            return False

        print("[+] Step 5: ALLOW_TOOLS=1 custom repo (NEXTSE) verified "
              "with zero native/ leakage.", flush=True)

        # Also verify NO_DIRS=1 + MAP_NAMES=1 keeps flat mapped files and
        # strictly excludes subdirectories (e.g. SE/native/SE)
        with open(os.path.join(nse_dir, "SE", "readme_next.txt"), "wb") as fp:
            fp.write(b"Mixed-case flat file\n")
        subprocess.run(
            ["git", "add", "SE/readme_next.txt"], cwd=nse_dir, check=True,
        )
        subprocess.run(
            ["git", "commit", "-q", "-m", "Add mixed-case flat file"],
            cwd=nse_dir, check=True,
        )
        with open(os.path.join(nse_dir, "CONFIG.GIT"), "w",
                  encoding="ascii") as fp:
            fp.write("[NEXTSE]\nSUBDIR=SE\nEOL=CRLF\nAUTOSYNC=1\n"
                     "MAP_NAMES=1\nALLOW_TOOLS=1\nNO_DIRS=1\n")
        cfg_nd = _read_meta(srv2, sid, sess, 0, "NEXTSE")
        if b"NO_DIRS=1" not in cfg_nd or b"MAP_NAMES=1" not in cfg_nd:
            print(f"[-] Step 5: CONFIG.GIT missing NO_DIRS=1. "
                  f"Buffer: {repr(cfg_nd)}", flush=True)
            return False
        files_nd = _read_meta(srv2, sid, sess, 1, "NEXTSE")
        sec_nd = files_nd.split(b"[NEXTSE]", 1)[1].split(b"\r\n[", 1)[0]
        if (b"README_N.TXT=readme_next.txt" not in sec_nd
                or b"NEXTFS.PRL" not in sec_nd
                or b"native" in sec_nd):
            print(f"[-] Step 5: NO_DIRS=1 + MAP_NAMES=1 filter mismatch. "
                  f"Buffer: {repr(sec_nd)}", flush=True)
            return False
        print("[+] Step 5: NO_DIRS=1 + MAP_NAMES=1 mapped flat files while "
              "excluding subdirectories.", flush=True)
        return True
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _read_until(fd, markers, timeout=15.0):
    if isinstance(markers, (bytes, bytearray)):
        markers = [markers]
    buf = b""
    deadline = time.time() + timeout
    while time.time() < deadline:
        rem = deadline - time.time()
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


def _drain(fd, idle_s=0.25, max_s=1.0):
    buf = b""
    deadline = time.time() + max_s
    last = time.time()
    while time.time() < deadline:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            last = time.time()
        elif time.time() - last >= idle_s:
            break
    return buf


def run_romwbw_cli_guards_test() -> bool:
    """Runs real GIT.COM on RomWBW CP/M 2.2 verifying Option A & --TOOLS."""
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

    print("[*] Step 6: Verifying Z80 GIT.COM Option A & --TOOLS guards on "
          "RomWBW CP/M 2.2...", flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmp = tempfile.mkdtemp(prefix="se_git_cpmtools_emu_")
    try:
        cfg_path = os.path.join(tmp, "CONFIG.GIT")
        cfg_txt = (
            b"ACTIVE=MYPROJ\r\n"
            b"\r\n"
            b"[MYPROJ]\r\n"
            b"EOL=CRLF\r\n"
            b"AUTOSYNC=1\r\n"
            b"\r\n"
            b"[CPMTOOLS]\r\n"
            b"EOL=CRLF\r\n"
            b"AUTOSYNC=1\r\n"
            b"\r\n"
            b"[NEXTSE]\r\n"
            b"SUBDIR=SE\r\n"
            b"EOL=CRLF\r\n"
            b"AUTOSYNC=1\r\n"
            b"ALLOW_TOOLS=1\r\n"
        )
        with open(cfg_path, "wb") as fp:
            fp.write(cfg_txt)

        for src, dst in (
            (os.path.join(REPO_ROOT, "GIT.COM"), "GIT.COM"),
            (cfg_path, "CONFIG.GIT"),
        ):
            subprocess.run(
                [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{dst}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            subprocess.run(
                [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, src, f"0:{dst}"],
                check=True,
            )

        master, slave = os.openpty()
        tty.setraw(slave)
        os.set_blocking(master, False)
        proc = subprocess.Popen(
            [emu_bin, "-b", "-r", rom_bin, "-1", "-S", img_file],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            out = _read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out:
                print(f"[-] Step 6: Boot prompt missing. "
                      f"Buffer: {repr(out[-250:])}", flush=True)
                return False
            time.sleep(0.2)
            os.write(master, b"c\r")
            _read_until(master, b"B>", timeout=20.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            _read_until(master, b"C>", timeout=10.0)
            _drain(master)

            # 1. GIT ADD GIT.COM -> Option A fast-fail (no pathspec error!)
            os.write(master, b"GIT ADD GIT.COM\r")
            out1 = _read_until(master, b"C>", timeout=25.0)
            if (b"Protected CP/M tool" not in out1 or
                    b"pathspec" in out1):
                print(f"[-] Step 6: GIT ADD GIT.COM mismatch. "
                      f"Buffer: {repr(out1[-300:])}", flush=True)
                return False

            # 2. GIT ADD CONFIG.GIT -> always-protected control file error
            os.write(master, b"GIT ADD CONFIG.GIT\r")
            out2 = _read_until(master, b"C>", timeout=25.0)
            if b"Protected CP/NET-GIT control file" not in out2:
                print(f"[-] Step 6: GIT ADD CONFIG.GIT mismatch. "
                      f"Buffer: {repr(out2[-300:])}", flush=True)
                return False

            # 3. GIT --TOOLS ADD GIT.COM while ACTIVE=MYPROJ -> rejected
            os.write(master, b"GIT --TOOLS ADD GIT.COM\r")
            out3 = _read_until(master, b"C>", timeout=25.0)
            if b"--TOOLS requires active repo CPMTOOLS" not in out3:
                print(f"[-] Step 6: --TOOLS on MYPROJ mismatch. "
                      f"Buffer: {repr(out3[-300:])}", flush=True)
                return False

            # 4. GIT @NEXTSE --TOOLS ADD CONFIG.GIT / GIT.COM (ALLOW_TOOLS=1)
            os.write(master, b"GIT @NEXTSE --TOOLS ADD CONFIG.GIT\r")
            out_nc = _read_until(master, b"C>", timeout=25.0)
            if b"Protected CP/NET-GIT control file" not in out_nc:
                print(f"[-] Step 6: @NEXTSE --TOOLS ADD CONFIG.GIT mismatch. "
                      f"Buffer: {repr(out_nc[-300:])}", flush=True)
                return False

            os.write(master, b"GIT @NEXTSE --TOOLS ADD GIT.COM\r")
            out_ns = _read_until(master, b"C>", timeout=55.0)
            if b"host unreachable" not in out_ns.lower():
                print(f"[-] Step 6: --TOOLS on ALLOW_TOOLS=1 NEXTSE did not "
                      f"pass guard. Buffer: {repr(out_ns[-300:])}",
                      flush=True)
                return False

            # 5. GIT USE CPMTOOLS -> switch active repo, verify --TOOLS
            #    still blocks CONFIG.GIT and permits GIT.COM past guard
            os.write(master, b"GIT USE CPMTOOLS\r")
            out4 = _read_until(master, b"C>", timeout=25.0)
            if b"Active repository switched to CPMTOOLS" not in out4:
                print(f"[-] Step 6: GIT USE CPMTOOLS failed. "
                      f"Buffer: {repr(out4[-300:])}", flush=True)
                return False

            os.write(master, b"GIT --TOOLS ADD CONFIG.GIT\r")
            out5 = _read_until(master, b"C>", timeout=25.0)
            if b"Protected CP/NET-GIT control file" not in out5:
                print(f"[-] Step 6: --TOOLS ADD CONFIG.GIT should fail. "
                      f"Buffer: {repr(out5[-300:])}", flush=True)
                return False

            # 6. GIT --TOOLS ADD GIT.COM with ACTIVE=CPMTOOLS passes client
            #    guard and reaches host probe (no host attached -> unreachable)
            os.write(master, b"GIT --TOOLS ADD GIT.COM\r")
            out6 = _read_until(master, b"C>", timeout=55.0)
            if b"host unreachable" not in out6.lower():
                print(f"[-] Step 6: --TOOLS ADD GIT.COM on CPMTOOLS did not "
                      f"pass guard to host probe. Buffer: {repr(out6[-300:])}",
                      flush=True)
                return False

            print("[+] Step 6: Z80 GIT.COM Option A & --TOOLS guards verified "
                  "for CPMTOOLS and ALLOW_TOOLS=1 on RomWBW CP/M 2.2.",
                  flush=True)
            return True
        finally:
            try:
                proc.kill()
                proc.wait(timeout=3.0)
            except OSError:
                pass
            try:
                os.close(master)
            except OSError:
                pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    t0 = time.time()
    if not run_host_protocol_tests():
        return 1
    if not run_romwbw_cli_guards_test():
        return 1
    elapsed = time.time() - t0
    print(f"[+] All CP/NET-GIT Option A & CPMTOOLS tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
