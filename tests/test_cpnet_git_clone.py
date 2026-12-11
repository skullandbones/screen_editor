#!/usr/bin/env python3
"""
tests/test_cpnet_git_clone.py - Unit Tests for CP/NET-GIT v1.1 Clone & Mapping

Validates FNC_GIT_CLONE (0x28), MAP_NAMES=1 on-the-fly filename mapping,
bidirectional GIT_EXEC path translation, security allowlists, and --CONVERT
branch conversion against a local loopback HTTP Git fixture.
"""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_git import (
    CLONE_CONVERT_BRANCH,
    CLONE_FULL_HISTORY,
    CLONE_MAP_NAMES,
    CLONE_STATE_DONE_ERR,
    CLONE_STATE_DONE_OK,
    CLONE_STATE_RUNNING,
    CLONE_URL_CCP_UPPER,
    CpnetGitService,
    FLAG_HAS_COLLISIONS,
    FLAG_MORE_DATA,
    FNC_GIT_CLONE,
    FNC_GIT_EXEC,
    FNC_GIT_GET_FILE,
    FNC_GIT_HASH_LIST,
    FNC_GIT_INIT_REPO,
    FNC_GIT_PUT_FILE,
    FNC_GIT_READ_OUT,
    FNC_GIT_SYNC_META,
    GIT_ERR_BAD_CMD,
    GIT_ERR_COLLISION,
    GIT_OK,
    crc32_u32,
    name_to_fcb11,
    validate_clone_url,
)
from tests.hil.cpnet_term import (
    AUTH_MODE_WHITENED_PASS,
    CpnetTermService,
    FNC_TERM_AUTH,
    FNC_TERM_CHALLENGE,
    TERM_OK,
    create_auth_file_entry,
)


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        return


def _start_http_server(serve_dir: str):
    handler = partial(_QuietHandler, directory=serve_dir)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, port


def _git(cwd: str, *args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = "Test Author"
    env["GIT_AUTHOR_EMAIL"] = "test@example.com"
    env["GIT_COMMITTER_NAME"] = "Test Author"
    env["GIT_COMMITTER_EMAIL"] = "test@example.com"
    return subprocess.run(
        ["git"] + list(args),
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=env,
        timeout=15.0,
        check=True,
    )


def _create_bare_fixture(base_dir: str) -> str:
    """Creates a realistic internet-style bare Git repo for HTTP cloning."""
    work = os.path.join(base_dir, "src_work")
    bare = os.path.join(base_dir, "demo.git")
    os.makedirs(work, exist_ok=True)
    _git(work, "init", "-b", "main")

    files = {
        "README.md": (
            "# Demo Repo — UTF-8 Café\nSecond line\n"
        ).encode("utf-8"),
        ".gitignore": b"*.o\n",
        ".github/workflows/ci.yml": b"name: ci\n",
        "src/main.c": b"int main(void) { return 0; }\n",
        "tests/main.c": b"int test_main(void) { return 1; }\n",
        "src/long_filename_routine.asm": b"\tLD A,1\n\tRET\n",
        "assets/big_blob.bin": b"\x00\x01\x02\x03" * 20000,
    }
    for rel, data in files.items():
        full = os.path.join(work, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as fp:
            fp.write(data)
    _git(work, "add", ".")
    _git(work, "commit", "-m", "Initial mixed-case repo")
    _git(base_dir, "clone", "--bare", work, bare)
    _git(bare, "update-server-info")
    return bare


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


def _read_meta(
    git_srv: CpnetGitService, sid: int, sess_id: int, which: int, tag: str = ""
):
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
        assert resp[0] == GIT_OK
        flags = resp[1]
        if flags & FLAG_HAS_COLLISIONS:
            has_col = True
        chunk = resp[4:]
        buf.extend(chunk)
        offset += len(chunk)
        if not (flags & FLAG_MORE_DATA):
            break
    return bytes(buf), has_col


def _read_out(git_srv: CpnetGitService, sid: int, sess_id: int) -> bytes:
    buf = bytearray()
    offset = 0
    while True:
        req = bytes([sess_id]) + struct.pack("<H", offset)
        resp = git_srv.handle_payload(sid, FNC_GIT_READ_OUT, req)
        assert resp[0] == GIT_OK
        flags = resp[1]
        chunk = resp[4:]
        buf.extend(chunk)
        offset += len(chunk)
        if not (flags & FLAG_MORE_DATA):
            break
    return bytes(buf)


def _exec_git(
    git_srv: CpnetGitService,
    sid: int,
    sess_id: int,
    tag: str,
    cmd: str,
    ccp_upper: bool = True,
):
    tb = tag.encode("ascii")
    cflags = 0x04 if ccp_upper else 0x00
    req = (
        bytes([sess_id, 1, cflags, len(tb)])
        + tb
        + cmd.encode("utf-8")
    )
    resp = git_srv.handle_payload(sid, FNC_GIT_EXEC, req)
    assert resp[0] == GIT_OK, f"EXEC failed: {resp!r}"
    rc = resp[1]
    flags = resp[2]
    out = _read_out(git_srv, sid, sess_id) if (flags & FLAG_MORE_DATA) else b""
    return rc, flags, out


def _get_file(
    git_srv: CpnetGitService, sid: int, sess_id: int, tag: str, fname: str
) -> bytes:
    tb = tag.encode("ascii")
    req = bytes([sess_id, 0, len(tb)]) + tb + name_to_fcb11(fname)
    resp = git_srv.handle_payload(sid, FNC_GIT_GET_FILE, req)
    assert resp[0] == GIT_OK, f"GET open failed for {fname}: {resp!r}"
    sz, exp_crc = struct.unpack_from("<II", resp, 1)
    buf = bytearray()
    off = 0
    while True:
        r2 = git_srv.handle_payload(
            sid, FNC_GIT_GET_FILE, bytes([sess_id, 1]) + struct.pack("<I", off)
        )
        assert r2[0] == GIT_OK
        chunk = r2[2:]
        buf.extend(chunk)
        off += len(chunk)
        if not (r2[1] & FLAG_MORE_DATA):
            break
    assert len(buf) == sz and crc32_u32(bytes(buf)) == exp_crc
    return bytes(buf)


def _put_file(
    git_srv: CpnetGitService,
    sid: int,
    sess_id: int,
    tag: str,
    fname: str,
    data: bytes,
) -> int:
    tb = tag.encode("ascii")
    r0 = git_srv.handle_payload(
        sid,
        FNC_GIT_PUT_FILE,
        bytes([sess_id, 0, len(tb)]) + tb + name_to_fcb11(fname),
    )
    if r0[0] != GIT_OK:
        return r0[0]
    for off in range(0, len(data), 96):
        r1 = git_srv.handle_payload(
            sid, FNC_GIT_PUT_FILE, bytes([sess_id, 1]) + data[off:off + 96]
        )
        assert r1[0] == GIT_OK
    r2 = git_srv.handle_payload(
        sid,
        FNC_GIT_PUT_FILE,
        bytes([sess_id, 2]) + struct.pack("<I", crc32_u32(data)),
    )
    return r2[0]


def _start_and_poll_clone(
    git_srv: CpnetGitService,
    sid: int,
    sess_id: int,
    url: str,
    tag: str,
    rname: str = "",
    subdir: str = "",
    flags: int = CLONE_MAP_NAMES,
    depth: int = 1,
):
    ub = url.encode("utf-8")
    for idx in range(0, max(1, len(ub)), 64):
        rst = 1 if idx == 0 else 0
        r_u = git_srv.handle_payload(
            sid, FNC_GIT_CLONE, bytes([sess_id, 0, rst]) + ub[idx:idx + 64]
        )
        if r_u[0] != GIT_OK:
            return r_u[0], CLONE_STATE_DONE_ERR, b""

    tb = tag.encode("ascii")
    nb = rname.encode("ascii")
    sb = subdir.encode("ascii")
    req = (
        bytes([sess_id, 1, flags, depth, len(tb)])
        + tb
        + bytes([len(nb)])
        + nb
        + bytes([len(sb)])
        + sb
    )
    r_st = git_srv.handle_payload(sid, FNC_GIT_CLONE, req)
    if r_st[0] != GIT_OK:
        return r_st[0], CLONE_STATE_DONE_ERR, _read_out(git_srv, sid, sess_id)

    job_id = r_st[1]
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        rp = git_srv.handle_payload(
            sid, FNC_GIT_CLONE, bytes([sess_id, 2, job_id])
        )
        assert rp[0] == GIT_OK
        state = rp[1]
        if state != CLONE_STATE_RUNNING:
            return GIT_OK, state, _read_out(git_srv, sid, sess_id)
        time.sleep(0.05)
    raise AssertionError("Clone poll timed out")


def main() -> int:
    t0 = time.monotonic()
    sid = 0xFF

    # Step 1: URL allowlist & injection negative checks
    print("[*] Step 1: Validating remote clone URL allowlist...", flush=True)
    bad_urls = [
        "file:///etc/passwd",
        "ext::sh -c touch /tmp/pwn",
        "/tmp/local_repo",
        "--upload-pack=evil",
        "https://github.com/a/b\n--evil",
        "https://github.com/" + ("a" * 520),
        "fd::1",
    ]
    for bad in bad_urls:
        if validate_clone_url(bad) is not None:
            print(f"[-] Step 1: Unsafe URL accepted. Buffer: {bad!r}",
                  flush=True)
            return 1
    good_upper = validate_clone_url(
        "HTTPS://GITHUB.COM/USER/REPO.GIT", ccp_upper=True
    )
    if good_upper != "https://github.com/USER/REPO.GIT":
        print(f"[-] Step 1: CCP URL norm failed. Buffer: {good_upper!r}",
              flush=True)
        return 1
    if validate_clone_url("git@github.com:user/repo.git") is None:
        print("[-] Step 1: SCP git@ URL rejected.", flush=True)
        return 1
    print("[+] Step 1: Remote clone URL allowlist and CCP norm verified.",
          flush=True)

    with tempfile.TemporaryDirectory(prefix="cpnet_git_clone_") as tmp:
        http_root = os.path.join(tmp, "http")
        git_root = os.path.join(tmp, "git_root")
        os.makedirs(http_root, exist_ok=True)
        os.makedirs(git_root, exist_ok=True)
        _create_bare_fixture(http_root)

        srv, port = _start_http_server(http_root)
        repo_url = f"http://127.0.0.1:{port}/demo.git"

        auth_file = os.path.join(tmp, "auth.txt")
        with open(auth_file, "w", encoding="ascii") as fp:
            fp.write(create_auth_file_entry("cpmuser", "secret123") + "\n")
        os.chmod(auth_file, 0o600)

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
        sess_id = _auth(term, sid, "cpmuser", "secret123")

        try:
            # Step 2: Async clone with default MAP_NAMES=1 over HTTP
            print("[*] Step 2: Testing async FNC_GIT_CLONE (MAP_NAMES=1)...",
                  flush=True)
            rc_err, _, _ = _start_and_poll_clone(
                git_srv, sid, sess_id, "file:///etc/passwd", "BADTAG"
            )
            if rc_err != GIT_ERR_BAD_CMD:
                print(f"[-] Step 2: Expected BAD_CMD for file://, got "
                      f"{rc_err}.", flush=True)
                return 1

            rc, state, out = _start_and_poll_clone(
                git_srv, sid, sess_id, repo_url, "DEMO", "demo_map",
                flags=CLONE_MAP_NAMES,
            )
            if rc != GIT_OK or state != CLONE_STATE_DONE_OK:
                print(f"[-] Step 2: Clone failed rc={rc} st={state}. "
                      f"Buffer: {out!r}", flush=True)
                return 1

            cfg_bytes, _ = _read_meta(git_srv, sid, sess_id, 0, "DEMO")
            files_bytes, has_col = _read_meta(git_srv, sid, sess_id, 1, "DEMO")
            files_txt = files_bytes.decode("utf-8")
            if has_col or b"MAP_NAMES=1" not in cfg_bytes:
                print(f"[-] Step 2: Bad CONFIG/collision. "
                      f"Buffer: {cfg_bytes!r}", flush=True)
                return 1

            expected_entries = [
                "README.MD=README.md",
                "MAIN.C=src/main.c",
                "MAIN_1.C=tests/main.c",
                "LONG_FIL.ASM=src/long_filename_routine.asm",
            ]
            for entry in expected_entries:
                if entry not in files_txt:
                    print(f"[-] Step 2: Missing '{entry}' in FILES.GIT. "
                          f"Buffer: {files_txt!r}", flush=True)
                    return 1
            for excluded in (".gitignore", "ci.yml", "big_blob.bin"):
                if excluded in files_txt:
                    print(f"[-] Step 2: Excluded '{excluded}' leaked into "
                          f"FILES.GIT. Buffer: {files_txt!r}", flush=True)
                    return 1

            # Verify CONFIG.GIT stays untracked/ignored in git status
            ex_rc, _, ex_out = _exec_git(
                git_srv, sid, sess_id, "DEMO", "STATUS --SHORT"
            )
            if ex_rc != 0 or ex_out.strip():
                print(f"[-] Step 2: Expected clean git status after clone. "
                      f"Buffer: {ex_out!r}", flush=True)
                return 1
            print("[+] Step 2: Async MAP_NAMES=1 clone & FILES.GIT verified.",
                  flush=True)

            # Step 3: Mapped GET/PUT/DIFF/ADD/COMMIT + UTF-8 fidelity
            print("[*] Step 3: Testing mapped round-trip sync & GIT_EXEC...",
                  flush=True)
            readme_cpm = _get_file(git_srv, sid, sess_id, "DEMO", "README.MD")
            expected_utf8 = (
                "# Demo Repo — UTF-8 Café\r\nSecond line\r\n"
            ).encode("utf-8")
            if readme_cpm != expected_utf8:
                print(f"[-] Step 3: UTF-8/CRLF GET mismatch. "
                      f"Buffer: {readme_cpm!r}", flush=True)
                return 1

            # Re-upload README with CP/M 0x1A padding -> git diff must be empty
            put_rc = _put_file(
                git_srv, sid, sess_id, "DEMO", "README.MD",
                readme_cpm + b"\x1a\x1a",
            )
            if put_rc != GIT_OK:
                print(f"[-] Step 3: README PUT failed rc={put_rc}.",
                      flush=True)
                return 1
            _, _, diff_clean = _exec_git(
                git_srv, sid, sess_id, "DEMO", "DIFF README.MD"
            )
            if diff_clean.strip():
                print(f"[-] Step 3: UTF-8 round-trip dirtied diff. "
                      f"Buffer: {diff_clean!r}", flush=True)
                return 1

            # Modify nested mapped file LONG_FIL.ASM and commit via CP/M name
            new_asm = b"\tLD A,42\r\n\tRET\r\n\x1a"
            assert _put_file(
                git_srv, sid, sess_id, "DEMO", "LONG_FIL.ASM", new_asm
            ) == GIT_OK
            d_rc, _, d_out = _exec_git(
                git_srv, sid, sess_id, "DEMO", "DIFF LONG_FIL.ASM"
            )
            if d_rc != 0 or b"LD A,42" not in d_out:
                print(f"[-] Step 3: Mapped GIT DIFF failed. "
                      f"Buffer: {d_out!r}", flush=True)
                return 1
            a_rc, _, a_out = _exec_git(
                git_srv, sid, sess_id, "DEMO", "ADD LONG_FIL.ASM"
            )
            c_rc, _, c_out = _exec_git(
                git_srv, sid, sess_id, "DEMO", 'COMMIT -M "Update mapped asm"'
            )
            if a_rc != 0 or c_rc != 0:
                print(f"[-] Step 3: Mapped ADD/COMMIT failed. "
                      f"Buffer: {(a_out + c_out)!r}", flush=True)
                return 1
            real_asm = os.path.join(
                git_root, "demo_map", "src", "long_filename_routine.asm"
            )
            with open(real_asm, "rb") as fp:
                host_bytes = fp.read()
            if host_bytes != b"\tLD A,42\n\tRET\n":
                print(f"[-] Step 3: Host nested file mismatch. "
                      f"Buffer: {host_bytes!r}", flush=True)
                return 1
            # Verify .git/cpnet_map.json exists and persists
            map_json = os.path.join(
                git_root, "demo_map", ".git", "cpnet_map.json"
            )
            with open(map_json, "r", encoding="utf-8") as fp:
                mobj = json.load(fp)
            if mobj["cpm_to_rel"].get("MAIN_1.C") != "tests/main.c":
                print(f"[-] Step 3: Map JSON wrong. Buffer: {mobj!r}",
                      flush=True)
                return 1
            print("[+] Step 3: Mapped GET/PUT/DIFF/ADD/COMMIT & UTF-8 OK.",
                  flush=True)

            # Step 4: Cross-repo collision guard with mapped 8.3 names
            print("[*] Step 4: Testing cross-repo mapped collision guard...",
                  flush=True)
            t_col = b"NATIVE"
            n_col = b"native_repo"
            init_pl = (
                bytes([sess_id, len(t_col)])
                + t_col
                + bytes([len(n_col)])
                + n_col
            )
            r_init = git_srv.handle_payload(sid, FNC_GIT_INIT_REPO, init_pl)
            assert r_init[0] == GIT_OK
            assert _put_file(
                git_srv, sid, sess_id, "NATIVE", "MAIN.C", b"/* native */\r\n"
            ) == GIT_OK
            _exec_git(git_srv, sid, sess_id, "NATIVE", "ADD MAIN.C")
            _exec_git(git_srv, sid, sess_id, "NATIVE", 'COMMIT -M "add main"')
            _, has_col2 = _read_meta(git_srv, sid, sess_id, 1, "DEMO")
            put_col = _put_file(
                git_srv, sid, sess_id, "DEMO", "MAIN.C", b"blocked\r\n"
            )
            if not has_col2 or put_col != GIT_ERR_COLLISION:
                print(f"[-] Step 4: Expected collision block. "
                      f"has_col={has_col2} put_rc={put_col}", flush=True)
                return 1
            print("[+] Step 4: Cross-repo mapped collision guard verified.",
                  flush=True)

            # Step 5: Opt-in --CONVERT mode creating local 'cpm' branch
            print("[*] Step 5: Testing --CONVERT branch mode...", flush=True)
            rc_cv, st_cv, out_cv = _start_and_poll_clone(
                git_srv, sid, sess_id, repo_url, "CONV", "demo_conv",
                flags=(CLONE_CONVERT_BRANCH | CLONE_FULL_HISTORY),
            )
            if rc_cv != GIT_OK or st_cv != CLONE_STATE_DONE_OK:
                print(f"[-] Step 5: --CONVERT clone failed. "
                      f"Buffer: {out_cv!r}", flush=True)
                return 1
            conv_dir = os.path.join(git_root, "demo_conv")
            br_out = _git(conv_dir, "rev-parse", "--abbrev-ref", "HEAD").stdout
            log_out = _git(conv_dir, "log", "-1", "--pretty=%s").stdout
            if br_out.strip() != "cpm" or "CP/M 8.3" not in log_out:
                print(f"[-] Step 5: Expected branch cpm commit. "
                      f"Buffer: {(br_out + log_out)!r}", flush=True)
                return 1
            if not os.path.isfile(os.path.join(conv_dir, "LONG_FIL.ASM")):
                print("[-] Step 5: Converted root LONG_FIL.ASM missing.",
                      flush=True)
                return 1
            print("[+] Step 5: --CONVERT cpm branch and git mv verified.",
                  flush=True)

            # Step 6: --SUBDIR clone and checkout quota enforcement
            print("[*] Step 6: Testing --SUBDIR clone & quota guard...",
                  flush=True)
            rc_sd, st_sd, out_sd = _start_and_poll_clone(
                git_srv, sid, sess_id, repo_url, "SUBONLY", "demo_sub",
                subdir="src", flags=CLONE_MAP_NAMES,
            )
            if rc_sd != GIT_OK or st_sd != CLONE_STATE_DONE_OK:
                print(f"[-] Step 6: --SUBDIR clone failed. "
                      f"Buffer: {out_sd!r}", flush=True)
                return 1
            f_sub, _ = _read_meta(git_srv, sid, sess_id, 1, "SUBONLY")
            f_sub_txt = f_sub.decode("utf-8")
            if "[SUBONLY]\r\nLONG_FIL.ASM=long_filename_routine.asm" not in (
                f_sub_txt
            ):
                print(f"[-] Step 6: SUBDIR manifest wrong. "
                      f"Buffer: {f_sub_txt!r}", flush=True)
                return 1

            # Quota rejection with low entry cap
            git_srv_small = CpnetGitService(
                enabled=True, git_root=git_root, term_service=term,
                clone_max_entries=2,
            )
            _, st_q, out_q = _start_and_poll_clone(
                git_srv_small, sid, sess_id, repo_url, "TOOBIG", "demo_big",
                flags=CLONE_MAP_NAMES,
            )
            if st_q != CLONE_STATE_DONE_ERR or b"quota" not in out_q.lower():
                print(f"[-] Step 6: Expected quota error. "
                      f"Buffer: {out_q!r}", flush=True)
                return 1
            if os.path.exists(os.path.join(git_root, "demo_big")):
                print("[-] Step 6: Failed quota clone dir not cleaned up.",
                      flush=True)
                return 1
            print("[+] Step 6: --SUBDIR clone and quota cleanup verified.",
                  flush=True)
        finally:
            srv.shutdown()
            srv.server_close()

    elapsed = time.monotonic() - t0
    print(f"[+] All CP/NET-GIT Clone & Mapping tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
