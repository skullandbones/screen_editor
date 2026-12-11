#!/usr/bin/env python3
"""Host protocol and integration tests for CP/NET-GIT v1.3 Option 1 worktrees.

Validates:
  1. GIT_INIT_REPO with J0: binding, WT_SET_DU (sub=4), and authoritative
     server-side rejection (GIT_ERR_WRONG_DRIVE) when drive is unset or wrong.
  2. FNC_GIT_WORKTREE WT_ADD preserving the same logical tag [MYAPP] under
     (TAG, DRIVE) identity (J0:/main primary + J1:/dev worktree) and WT_LIST.
  3. Per-drive collision isolation and strictly cur_du-scoped CONFIG.GIT /
     FILES.GIT with zero duplicate [MYAPP] INI sections.
  4. Authoritative server-side enforcement on HASH, PUT, GET, and EXEC from
     unauthorized drive K0: (even without local CONFIG.GIT).
  5. End-to-end J1: (dev) -> J0: (main) merge workflow using the same [MYAPP]
     tag across both drives, preserving (TAG, DRIVE) bindings & GIT MODIFIED.
  6. WT_BIND collision guards, rebinding (J1: -> K1: -> J1:), and worktree /
     primary-with-worktrees ANY unbinding refusal.
  7. Security & quota guards (auth, bad drive, renamed/traversal tag, bad
     branch, duplicate branch, primary removal refusal, max_worktrees quota).
  8. WT_REMOVE disambiguation by (TAG, DRIVE), cleanup, and host prune.
"""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
import time
from typing import Tuple

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_git import (  # noqa: E402
    CpnetGitService,
    FLAG_EXEC_MUTATED,
    FLAG_MORE_DATA,
    FNC_GIT_EXEC,
    FNC_GIT_GET_FILE,
    FNC_GIT_HASH_LIST,
    FNC_GIT_INIT_REPO,
    FNC_GIT_PUT_FILE,
    FNC_GIT_READ_OUT,
    FNC_GIT_SYNC_META,
    FNC_GIT_WORKTREE,
    GIT_ERR_AUTH,
    GIT_ERR_BAD_CMD,
    GIT_ERR_BAD_REPO,
    GIT_ERR_COLLISION,
    GIT_ERR_WRONG_DRIVE,
    GIT_OK,
    WT_AUTO_BRANCH,
    WT_CCP_UPPER,
    crc32_u32,
    name_to_fcb11,
)


def read_meta(
    srv: CpnetGitService,
    sid: int,
    sess: int,
    which: int,
    active_tag: str = "",
    cur_du: str = "",
) -> Tuple[bytes, bool]:
    buf = bytearray()
    has_col = False
    off = 0
    tail = active_tag.encode("ascii")
    if cur_du:
        tail += b"\x00" + cur_du.encode("ascii") + b"\x00"
    else:
        tail += b"\x00"
    while True:
        req = bytes([sess, which]) + struct.pack("<H", off) + tail
        resp = srv.handle_payload(sid, FNC_GIT_SYNC_META, req)
        assert resp[0] == GIT_OK, f"SYNC_META rc={resp[0]}"
        flags = resp[1]
        if flags & 0x02:
            has_col = True
        chunk = resp[4:]
        buf.extend(chunk)
        off += len(chunk)
        if not (flags & FLAG_MORE_DATA):
            break
    return bytes(buf), has_col


def wt_set_du(
    srv: CpnetGitService,
    sid: int,
    sess: int,
    du: str,
) -> Tuple[int, str]:
    db = du.encode("ascii")
    req = bytes([sess, 4, len(db)]) + db
    resp = srv.handle_payload(sid, FNC_GIT_WORKTREE, req)
    msg = resp[2:2 + resp[1]].decode("ascii", errors="ignore") if len(
        resp
    ) >= 2 else ""
    return resp[0], msg


def put_file(
    srv: CpnetGitService,
    sid: int,
    sess: int,
    tag: str,
    fname: str,
    data: bytes,
) -> int:
    tb = tag.encode("ascii")
    r0 = srv.handle_payload(
        sid,
        FNC_GIT_PUT_FILE,
        bytes([sess, 0, len(tb)]) + tb + name_to_fcb11(fname),
    )
    if r0[0] != GIT_OK:
        return r0[0]
    for i in range(0, len(data), 96):
        r1 = srv.handle_payload(
            sid, FNC_GIT_PUT_FILE, bytes([sess, 1]) + data[i:i + 96]
        )
        if r1[0] != GIT_OK:
            return r1[0]
    r2 = srv.handle_payload(
        sid,
        FNC_GIT_PUT_FILE,
        bytes([sess, 2]) + struct.pack("<I", crc32_u32(data)),
    )
    return r2[0]


def get_file(
    srv: CpnetGitService,
    sid: int,
    sess: int,
    tag: str,
    fname: str,
) -> Tuple[int, bytes]:
    tb = tag.encode("ascii")
    r0 = srv.handle_payload(
        sid,
        FNC_GIT_GET_FILE,
        bytes([sess, 0, len(tb)]) + tb + name_to_fcb11(fname),
    )
    if r0[0] != GIT_OK:
        return r0[0], b""
    buf = bytearray()
    off = 0
    while True:
        r1 = srv.handle_payload(
            sid, FNC_GIT_GET_FILE, bytes([sess, 1]) + struct.pack("<I", off)
        )
        if r1[0] != GIT_OK:
            return r1[0], b""
        buf.extend(r1[2:])
        off += len(r1[2:])
        if not (r1[1] & FLAG_MORE_DATA):
            break
    return GIT_OK, bytes(buf)


def exec_git(
    srv: CpnetGitService,
    sid: int,
    sess: int,
    tag: str,
    cmd: str,
    flags: int = 0x04,
) -> Tuple[int, int, int, bytes]:
    tb = tag.encode("ascii")
    req = bytes([sess, 1, flags, len(tb)]) + tb + cmd.encode("ascii")
    resp = srv.handle_payload(sid, FNC_GIT_EXEC, req)
    if resp[0] != GIT_OK:
        msg = resp[2:2 + resp[1]] if len(resp) >= 2 else b""
        return resp[0], 255, 0, msg
    rc = resp[1]
    oflags = resp[2]
    out = bytearray()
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
    return GIT_OK, rc, oflags, bytes(out)


def wt_add(
    srv: CpnetGitService,
    sid: int,
    sess: int,
    src_tag: str,
    branch: str,
    du: str,
    new_tag: str = "",
    flags: int = WT_AUTO_BRANCH | WT_CCP_UPPER,
) -> Tuple[int, str]:
    s_b = src_tag.encode("ascii")
    n_b = new_tag.encode("ascii")
    b_b = branch.encode("ascii")
    d_b = du.encode("ascii")
    req = (
        bytes([sess, 0, flags, len(s_b)])
        + s_b
        + bytes([len(n_b)])
        + n_b
        + bytes([len(b_b)])
        + b_b
        + bytes([len(d_b)])
        + d_b
    )
    resp = srv.handle_payload(sid, FNC_GIT_WORKTREE, req)
    msg = resp[2:2 + resp[1]].decode("ascii", errors="ignore") if len(
        resp
    ) >= 2 else ""
    return resp[0], msg


def wt_list(srv: CpnetGitService, sid: int, sess: int) -> str:
    buf = bytearray()
    off = 0
    while True:
        req = bytes([sess, 1]) + struct.pack("<H", off)
        resp = srv.handle_payload(sid, FNC_GIT_WORKTREE, req)
        assert resp[0] == GIT_OK, f"WT_LIST rc={resp[0]}"
        buf.extend(resp[4:])
        off += len(resp[4:])
        if not (resp[1] & FLAG_MORE_DATA):
            break
    return buf.decode("ascii", errors="ignore")


def wt_remove(
    srv: CpnetGitService,
    sid: int,
    sess: int,
    tag: str,
    du: str = "",
    flags: int = 0,
) -> Tuple[int, str]:
    tb = tag.encode("ascii")
    req = bytes([sess, 2, flags, len(tb)]) + tb
    if du:
        db = du.encode("ascii")
        req += bytes([len(db)]) + db
    resp = srv.handle_payload(sid, FNC_GIT_WORKTREE, req)
    msg = resp[2:2 + resp[1]].decode("ascii", errors="ignore") if len(
        resp
    ) >= 2 else ""
    return resp[0], msg


def wt_bind(
    srv: CpnetGitService,
    sid: int,
    sess: int,
    tag: str,
    du: str,
    old_du: str = "",
) -> Tuple[int, str]:
    tb = tag.encode("ascii")
    db = du.encode("ascii")
    req = bytes([sess, 3, len(tb)]) + tb + bytes([len(db)]) + db
    if old_du:
        ob = old_du.encode("ascii")
        req += bytes([len(ob)]) + ob
    resp = srv.handle_payload(sid, FNC_GIT_WORKTREE, req)
    msg = resp[2:2 + resp[1]].decode("ascii", errors="ignore") if len(
        resp
    ) >= 2 else ""
    return resp[0], msg


def run_tests() -> bool:
    t0 = time.monotonic()
    sid = 0xFF
    sess = 1

    with tempfile.TemporaryDirectory(prefix="cpnet_git_wt_") as tmp:
        srv = CpnetGitService(
            enabled=True,
            git_root=tmp,
            auth_checker=lambda s, tok: (s == sid and tok == sess),
            max_worktrees=2,
        )

        # ---- Step 1: GIT_INIT_REPO with J0: binding & unset-drive block ----
        print("[*] Step 1: Testing GIT_INIT_REPO (J0:) and unset-drive "
              "server block...", flush=True)
        init_req = (
            bytes([sess, 5]) + b"MYAPP"
            + bytes([5]) + b"myapp"
            + bytes([3]) + b"J0:"
        )
        r_init = srv.handle_payload(sid, FNC_GIT_INIT_REPO, init_req)
        if r_init != bytes([GIT_OK]):
            print(f"[-] Step 1: GIT_INIT_REPO failed. Buffer: {repr(r_init)}",
                  flush=True)
            return False

        # Without WT_SET_DU, bound repo [MYAPP] must be hard-rejected
        st_un, _, _, msg_un = exec_git(srv, sid, sess, "MYAPP", "STATUS")
        if st_un != GIT_ERR_WRONG_DRIVE or b"J0:" not in msg_un:
            print(f"[-] Step 1: Unset-drive EXEC not blocked! "
                  f"Buffer: {repr((st_un, msg_un))}", flush=True)
            return False

        rc_du, _ = wt_set_du(srv, sid, sess, "J0:")
        if rc_du != GIT_OK:
            print(f"[-] Step 1: WT_SET_DU J0: failed: {rc_du}", flush=True)
            return False

        rc_put = put_file(
            srv, sid, sess, "MYAPP", "MAIN.ASM", b"; V1 PROD\r\nRET\r\n"
        )
        if rc_put != GIT_OK:
            print(f"[-] Step 1: PUT MAIN.ASM failed: {rc_put}", flush=True)
            return False
        st1, rc1, _, out1 = exec_git(srv, sid, sess, "MYAPP", "ADD MAIN.ASM")
        st2, rc2, _, out2 = exec_git(
            srv, sid, sess, "MYAPP", 'COMMIT -M "Initial prod v1"'
        )
        if st1 != GIT_OK or rc1 != 0 or st2 != GIT_OK or rc2 != 0:
            print(f"[-] Step 1: Initial commit failed. "
                  f"Buffer: {repr(out1 + out2)}", flush=True)
            return False
        st_s, rc_s, _, out_s = exec_git(
            srv, sid, sess, "MYAPP", "STATUS --SHORT"
        )
        if st_s != GIT_OK or rc_s != 0 or out_s.strip():
            print(f"[-] Step 1: Primary git status not clean. "
                  f"Buffer: {repr(out_s)}", flush=True)
            return False
        bind_p = os.path.join(tmp, "myapp", ".git", "cpnet_bind.json")
        if not os.path.isfile(bind_p):
            print(f"[-] Step 1: Missing cpnet_bind.json at {bind_p}",
                  flush=True)
            return False
        print("[+] Step 1: GIT_INIT_REPO bound J0:, unset-drive blocked, "
              "initial commit clean.", flush=True)

        # ---- Step 2: WT_ADD keeping same [MYAPP] tag on J1: & WT_LIST ----
        print("[*] Step 2: Testing WT_ADD (same [MYAPP] tag on dev -> J1:) "
              "and WT_LIST...", flush=True)
        rc_wt, msg_wt = wt_add(srv, sid, sess, "MYAPP", "DEV", "J1:")
        if rc_wt != GIT_OK or "[MYAPP]" not in msg_wt or "J1:" not in msg_wt:
            print(f"[-] Step 2: WT_ADD failed: rc={rc_wt} msg={repr(msg_wt)}",
                  flush=True)
            return False
        wt_git_file = os.path.join(tmp, "myapp__j1", ".git")
        if not os.path.isfile(wt_git_file):
            print("[-] Step 2: Linked worktree .git pointer file missing.",
                  flush=True)
            return False
        wt_set_du(srv, sid, sess, "J1:")
        st_ws, rc_ws, _, out_ws = exec_git(
            srv, sid, sess, "MYAPP", "STATUS --SHORT"
        )
        if st_ws != GIT_OK or rc_ws != 0 or out_ws.strip():
            print(f"[-] Step 2: Linked worktree status not clean. "
                  f"Buffer: {repr(out_ws)}", flush=True)
            return False
        listing = wt_list(srv, sid, sess)
        if (
            "MYAPP" not in listing
            or "J0:" not in listing
            or "(main)" not in listing
            or "[primary]" not in listing
            or "J1:" not in listing
            or "(dev)" not in listing
            or "[worktree]" not in listing
        ):
            print(f"[-] Step 2: WT_LIST output mismatch. "
                  f"Buffer: {repr(listing)}", flush=True)
            return False
        print("[+] Step 2: Same-tag [MYAPP] linked worktree created on J1: "
              "and listed.", flush=True)

        # ---- Step 3: Per-drive collision isolation & scoped SYNC_META ----
        print("[*] Step 3: Testing per-drive collision isolation and "
              "cur_du-scoped SYNC_META...", flush=True)
        cfg_j0, col_j0 = read_meta(srv, sid, sess, 0, "", "J0:")
        fls_j0, col_f0 = read_meta(srv, sid, sess, 1, "", "J0:")
        cfg_j1, col_j1 = read_meta(srv, sid, sess, 0, "", "J1:")
        fls_j1, col_f1 = read_meta(srv, sid, sess, 1, "", "J1:")
        cfg_k0, _ = read_meta(srv, sid, sess, 0, "", "K0:")
        fls_k0, _ = read_meta(srv, sid, sess, 1, "", "K0:")
        if col_j0 or col_f0 or col_j1 or col_f1:
            print("[-] Step 3: False collision across J0:/J1:!", flush=True)
            return False
        if (
            b"ACTIVE=MYAPP\r\n" not in cfg_j0
            or b"DRIVE=J0:\r\n" not in cfg_j0
            or b"BRANCH=main\r\n" not in cfg_j0
            or b"DRIVE=J1:" in cfg_j0
            or cfg_j0.count(b"[MYAPP]") != 1
        ):
            print(f"[-] Step 3: Bad J0: CONFIG.GIT. Buffer: {repr(cfg_j0)}",
                  flush=True)
            return False
        if b"[MYAPP]\r\nMAIN.ASM" not in fls_j0:
            print(f"[-] Step 3: Bad J0: FILES.GIT. Buffer: {repr(fls_j0)}",
                  flush=True)
            return False
        if (
            b"ACTIVE=MYAPP\r\n" not in cfg_j1
            or b"DRIVE=J1:\r\n" not in cfg_j1
            or b"BRANCH=dev\r\n" not in cfg_j1
            or b"WORKTREE_OF=MYAPP\r\n" not in cfg_j1
            or b"DRIVE=J0:" in cfg_j1
            or cfg_j1.count(b"[MYAPP]") != 1
        ):
            print(f"[-] Step 3: Bad J1: CONFIG.GIT. Buffer: {repr(cfg_j1)}",
                  flush=True)
            return False
        if b"[MYAPP]\r\nMAIN.ASM" not in fls_j1:
            print(f"[-] Step 3: Bad J1: FILES.GIT. Buffer: {repr(fls_j1)}",
                  flush=True)
            return False
        if (
            b"ACTIVE=\r\n" not in cfg_k0
            or b"[MYAPP]" in cfg_k0
            or b"MAIN.ASM" in fls_k0
        ):
            print(f"[-] Step 3: Bad K0: scoping. "
                  f"Buffer: {repr(cfg_k0 + fls_k0)}", flush=True)
            return False
        print("[+] Step 3: Strictly drive-scoped CONFIG.GIT (unique [MYAPP]) "
              "and collision isolation OK.", flush=True)

        # ---- Step 4: Authoritative server-side drive enforcement on K0: ----
        print("[*] Step 4: Testing server-side GIT_ERR_WRONG_DRIVE on K0: "
              "for HASH/PUT/GET/EXEC...", flush=True)
        wt_set_du(srv, sid, sess, "K0:")
        t_b = b"MYAPP"
        h_k0 = (
            bytes([sess, 0, 0x03, len(t_b)])
            + t_b
            + bytes([0])
        )
        r_hk0 = srv.handle_payload(sid, FNC_GIT_HASH_LIST, h_k0)
        rc_pk0 = put_file(srv, sid, sess, "MYAPP", "MAIN.ASM", b"; HACK\r\n")
        rc_gk0, _ = get_file(srv, sid, sess, "MYAPP", "MAIN.ASM")
        st_ek0, _, _, msg_ek0 = exec_git(srv, sid, sess, "MYAPP", "STATUS")
        if (
            r_hk0[0] != GIT_ERR_WRONG_DRIVE
            or rc_pk0 != GIT_ERR_WRONG_DRIVE
            or rc_gk0 != GIT_ERR_WRONG_DRIVE
            or st_ek0 != GIT_ERR_WRONG_DRIVE
            or b"J0:" not in msg_ek0
            or b"K0:" not in msg_ek0
        ):
            print(f"[-] Step 4: Server did not block K0: access! "
                  f"Buffer: {repr((r_hk0, rc_pk0, rc_gk0, st_ek0, msg_ek0))}",
                  flush=True)
            return False
        print("[+] Step 4: Server rejected K0: across HASH, PUT, GET, EXEC.",
              flush=True)

        # ---- Step 5: Dev (J1:) -> Prod (J0:) merge using same [MYAPP] ----
        print("[*] Step 5: Testing dev (J1:) -> prod (J0:) promotion merge "
              "with same [MYAPP] tag...", flush=True)
        wt_set_du(srv, sid, sess, "J1:")
        dev_src = b"; V2 DEV FEATURE\r\nNOP\r\nRET\r\n"
        rc_p2 = put_file(srv, sid, sess, "MYAPP", "MAIN.ASM", dev_src)
        if rc_p2 != GIT_OK:
            print(f"[-] Step 5: PUT to MYAPP on J1: failed: {rc_p2}",
                  flush=True)
            return False
        h0 = (
            bytes([sess, 0, 0x03, len(t_b)])
            + t_b
            + bytes([1])
            + name_to_fcb11("MAIN.ASM")
            + struct.pack("<II", len(dev_src), crc32_u32(dev_src))
        )
        rh0 = srv.handle_payload(sid, FNC_GIT_HASH_LIST, h0)
        rh2 = srv.handle_payload(sid, FNC_GIT_HASH_LIST, bytes([sess, 2]))
        rh3 = srv.handle_payload(sid, FNC_GIT_HASH_LIST, bytes([sess, 3, 0]))
        if (
            rh0[0] != GIT_OK
            or rh2[0] != GIT_OK
            or rh2[1] != 1
            or rh3[0] != GIT_OK
            or not (rh3[2] & 0x02)
        ):
            print(f"[-] Step 5: Worktree GIT MODIFIED failed. "
                  f"Buffer: {repr((rh0, rh2, rh3))}", flush=True)
            return False

        _, rc_a, _, out_a = exec_git(srv, sid, sess, "MYAPP", "ADD MAIN.ASM")
        _, rc_c, _, out_c = exec_git(
            srv, sid, sess, "MYAPP", 'COMMIT -M "Dev v2 feature"'
        )
        if rc_a != 0 or rc_c != 0:
            print(f"[-] Step 5: Dev commit failed. "
                  f"Buffer: {repr(out_a + out_c)}", flush=True)
            return False

        # Switch to J0: and verify Prod still holds V1 PROD
        wt_set_du(srv, sid, sess, "J0:")
        rc_g1, prod_before = get_file(srv, sid, sess, "MYAPP", "MAIN.ASM")
        if rc_g1 != GIT_OK or b"V1 PROD" not in prod_before:
            print(f"[-] Step 5: Prod J0: unexpectedly changed. "
                  f"Buffer: {repr(prod_before)}", flush=True)
            return False

        # Merge dev into main on [MYAPP] (J0:)
        st_m, rc_m, flg_m, out_m = exec_git(
            srv, sid, sess, "MYAPP", "MERGE DEV"
        )
        if st_m != GIT_OK or rc_m != 0 or not (flg_m & FLAG_EXEC_MUTATED):
            print(f"[-] Step 5: Prod merge failed: rc={rc_m} flg={flg_m} "
                  f"Buffer: {repr(out_m)}", flush=True)
            return False
        rc_g2, prod_after = get_file(srv, sid, sess, "MYAPP", "MAIN.ASM")
        if rc_g2 != GIT_OK or prod_after != dev_src:
            print(f"[-] Step 5: Prod MAIN.ASM post-merge mismatch. "
                  f"Buffer: {repr(prod_after)}", flush=True)
            return False
        all_post = srv.discover_all_repos()
        drives_post = {(c.tag, c.drive, c.is_worktree) for c in all_post}
        if (
            ("MYAPP", "J0:", False) not in drives_post
            or ("MYAPP", "J1:", True) not in drives_post
        ):
            print(f"[-] Step 5: Merge clobbered DRIVE bindings! "
                  f"Buffer: {repr(drives_post)}", flush=True)
            return False
        print("[+] Step 5: Dev -> Prod merge succeeded and preserved binds.",
              flush=True)

        # ---- Step 6: WT_BIND collision guards and rebinding ----
        print("[*] Step 6: Testing WT_BIND collision guards and rebinding...",
              flush=True)
        wt_set_du(srv, sid, sess, "J1:")
        rc_b1, msg_b1 = wt_bind(srv, sid, sess, "MYAPP", "J0:")
        if rc_b1 != GIT_ERR_COLLISION:
            print(f"[-] Step 6: Expected collision binding J1: worktree to J0:."
                  f" Buffer: {repr((rc_b1, msg_b1))}", flush=True)
            return False
        rc_b2, msg_b2 = wt_bind(srv, sid, sess, "MYAPP", "ANY")
        if rc_b2 != GIT_ERR_COLLISION:
            print(f"[-] Step 6: Expected refusal unbinding worktree to ANY. "
                  f"Buffer: {repr((rc_b2, msg_b2))}", flush=True)
            return False
        wt_set_du(srv, sid, sess, "J0:")
        rc_b2p, msg_b2p = wt_bind(srv, sid, sess, "MYAPP", "ANY")
        if rc_b2p != GIT_ERR_COLLISION:
            print(f"[-] Step 6: Expected refusal unbinding primary with WT. "
                  f"Buffer: {repr((rc_b2p, msg_b2p))}", flush=True)
            return False
        wt_set_du(srv, sid, sess, "J1:")
        rc_b3, msg_b3 = wt_bind(srv, sid, sess, "MYAPP", "K1:")
        if rc_b3 != GIT_OK or "K1:" not in msg_b3:
            print(f"[-] Step 6: Rebind J1: -> K1: failed. "
                  f"Buffer: {repr((rc_b3, msg_b3))}", flush=True)
            return False
        rc_b4, _ = wt_bind(srv, sid, sess, "MYAPP", "J1:", old_du="K1:")
        if rc_b4 != GIT_OK:
            print("[-] Step 6: Rebind K1: -> J1: failed.", flush=True)
            return False
        print("[+] Step 6: WT_BIND collision guards and rebinding OK.",
              flush=True)

        # ---- Step 7: Security & quota guards ----
        print("[*] Step 7: Testing auth, validation, renamed tag, duplicate "
              "branch, primary removal, and quota guards...", flush=True)
        r_unauth = srv.handle_payload(
            sid, FNC_GIT_WORKTREE, bytes([99, 1, 0, 0])
        )
        if r_unauth != bytes([GIT_ERR_AUTH]):
            print(f"[-] Step 7: Unauth WT request not blocked: {r_unauth!r}",
                  flush=True)
            return False
        for bad_du in ("Q0:", "J16:", "J:", "1J:"):
            rc_bd, _ = wt_bind(srv, sid, sess, "MYAPP", bad_du)
            if rc_bd != GIT_ERR_BAD_CMD:
                print(f"[-] Step 7: Bad drive {bad_du} accepted: {rc_bd}",
                      flush=True)
                return False
        rc_rn, msg_rn = wt_add(
            srv, sid, sess, "MYAPP", "br2", "K2:", new_tag="MYAPP_DEV"
        )
        if rc_rn != GIT_ERR_BAD_REPO:
            print(f"[-] Step 7: Renamed worktree tag accepted: "
                  f"{repr((rc_rn, msg_rn))}", flush=True)
            return False
        rc_bt, _ = wt_add(
            srv, sid, sess, "MYAPP", "br2", "K2:", new_tag="../EVIL"
        )
        if rc_bt != GIT_ERR_BAD_REPO:
            print(f"[-] Step 7: Traversal tag accepted: {rc_bt}", flush=True)
            return False
        rc_nd, _ = wt_add(srv, sid, sess, "MYAPP", "br2", "")
        if rc_nd != GIT_ERR_BAD_CMD:
            print(f"[-] Step 7: Worktree without drive accepted: {rc_nd}",
                  flush=True)
            return False
        rc_bb, _ = wt_add(srv, sid, sess, "MYAPP", "-evil", "K2:")
        if rc_bb != GIT_ERR_BAD_CMD:
            print(f"[-] Step 7: Leading-dash branch accepted: {rc_bb}",
                  flush=True)
            return False
        rc_dup, msg_dup = wt_add(srv, sid, sess, "MYAPP", "MAIN", "K2:")
        if rc_dup != GIT_ERR_BAD_CMD:
            print(f"[-] Step 7: Duplicate branch checkout accepted: "
                  f"{repr((rc_dup, msg_dup))}", flush=True)
            return False
        rc_rmp, msg_rmp = wt_remove(srv, sid, sess, "MYAPP", "J0:")
        if rc_rmp != GIT_ERR_BAD_CMD or "primary" not in msg_rmp.lower():
            print(f"[-] Step 7: Primary removal not refused: "
                  f"{repr((rc_rmp, msg_rmp))}", flush=True)
            return False
        # Fill quota (max_worktrees=2) and verify 3rd is rejected
        rc_q2, msg_q2 = wt_add(srv, sid, sess, "MYAPP", "QA", "J2:")
        rc_q3, msg_q3 = wt_add(srv, sid, sess, "MYAPP", "Q3", "J3:")
        if rc_q2 != GIT_OK or rc_q3 != GIT_ERR_BAD_CMD or "quota" not in (
            msg_q3.lower()
        ):
            print(f"[-] Step 7: Quota check failed: "
                  f"q2={repr((rc_q2, msg_q2))} q3={repr((rc_q3, msg_q3))}",
                  flush=True)
            return False
        print("[+] Step 7: All security and worktree quota guards verified.",
              flush=True)

        # ---- Step 8: WT_REMOVE disambiguation, cleanup, and prune ----
        print("[*] Step 8: Testing WT_REMOVE disambiguation and prune...",
              flush=True)
        # From K0: with 2 worktrees (J1:, J2:), omitting drive is ambiguous
        wt_set_du(srv, sid, sess, "K0:")
        rc_amb, msg_amb = wt_remove(srv, sid, sess, "MYAPP")
        if rc_amb != GIT_ERR_BAD_CMD:
            print(f"[-] Step 8: Ambiguous WT_REMOVE not rejected: "
                  f"{repr((rc_amb, msg_amb))}", flush=True)
            return False
        for rm_du in ("J2:", "J1:"):
            rc_r, msg_r = wt_remove(srv, sid, sess, "MYAPP", rm_du)
            if rc_r != GIT_OK:
                print(f"[-] Step 8: WT_REMOVE MYAPP {rm_du} failed: "
                      f"{repr((rc_r, msg_r))}", flush=True)
                return False
        post_list = wt_list(srv, sid, sess)
        if "J1:" in post_list or "J2:" in post_list:
            print(f"[-] Step 8: Removed worktrees still listed. "
                  f"Buffer: {repr(post_list)}", flush=True)
            return False
        if "MYAPP" not in post_list or "J0:" not in post_list:
            print(f"[-] Step 8: Primary MYAPP missing after WT_REMOVE. "
                  f"Buffer: {repr(post_list)}", flush=True)
            return False
        gwl = subprocess.run(
            ["git", "worktree", "list"],
            cwd=os.path.join(tmp, "myapp"),
            capture_output=True,
            text=True,
            check=False,
        )
        if len(gwl.stdout.strip().splitlines()) != 1:
            print(f"[-] Step 8: Host git worktree list not pruned. "
                  f"Buffer: {repr(gwl.stdout)}", flush=True)
            return False
        print("[+] Step 8: WT_REMOVE disambiguated and pruned cleanly.",
              flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All CP/NET-GIT Worktree tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
