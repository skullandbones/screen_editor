#!/usr/bin/env python3
"""
tests/test_cpnet_git_machines.py - Multi-Machine CP/NET-GIT Filtering Tests

Validates per-repo multi-machine tagging (MACHINES= / MACHINE= in CONFIG.GIT),
bridge machine filtering (CpnetGitService machine=, CpnetSerialServer
--git-machine, and bridgeNextWiFi.sh / bridgeSC131.sh / bridgeRC2014.sh),
same-tag separation across machines, worktree inheritance, and auto-stamping
on GIT INIT / GIT CLONE.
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
    CLONE_MAP_NAMES,
    CLONE_STATE_DONE_OK,
    CpnetGitService,
    FLAG_HAS_COLLISIONS,
    FLAG_HASH_ALLOW_TOOLS,
    FLAG_MORE_DATA,
    FNC_GIT_HASH_LIST,
    FNC_GIT_INIT_REPO,
    FNC_GIT_PROBE,
    FNC_GIT_SYNC_META,
    GIT_ERR_BAD_REPO,
    GIT_OK,
    RepoConfig,
    _CloneJob,
    normalize_machine_tag,
    parse_machines_value,
)
from tests.hil.cpnet_server import CpnetSerialServer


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


def _make_repo(
    path: str, cfg_text: str, files: dict[str, bytes]
) -> None:
    os.makedirs(path, exist_ok=True)
    _git(path, "init", "-b", "main")
    with open(os.path.join(path, "CONFIG.GIT"), "w", encoding="ascii") as fp:
        fp.write(cfg_text)
    for rel, body in files.items():
        full = os.path.join(path, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as fp:
            fp.write(body)
    _git(path, "add", ".")
    _git(path, "commit", "-m", "initial")


def _read_meta(
    srv: CpnetGitService, sid: int, sess: int, which: int, tag: str = ""
) -> tuple[bytes, bool]:
    out = bytearray()
    has_col = False
    offset = 0
    while True:
        payload = (
            bytes([sess, which])
            + struct.pack("<H", offset)
            + tag.encode("ascii")
            + b"\x00"
        )
        resp = srv.handle_payload(sid, FNC_GIT_SYNC_META, payload)
        assert resp[0] == GIT_OK, f"SYNC_META failed rc={resp[0]}"
        flags = resp[1]
        if flags & FLAG_HAS_COLLISIONS:
            has_col = True
        chunk = resp[4:]
        out.extend(chunk)
        offset += len(chunk)
        if not (flags & FLAG_MORE_DATA):
            break
    return bytes(out), has_col


def _hash_plan_downloads(
    srv: CpnetGitService,
    sid: int,
    sess: int,
    tag: str,
    allow_tools: bool = False,
) -> tuple[int, list[str]]:
    tb = tag.encode("ascii")
    tbit = FLAG_HASH_ALLOW_TOOLS if allow_tools else 0
    p1 = bytes([sess, 0, 0x03 | tbit, len(tb)]) + tb + bytes([0])
    r1 = srv.handle_payload(sid, FNC_GIT_HASH_LIST, p1)
    if r1[0] != GIT_OK:
        return r1[0], []
    n_dl = r1[2]
    names: list[str] = []
    for idx in range(n_dl):
        r = srv.handle_payload(
            sid, FNC_GIT_HASH_LIST, bytes([sess, 1, 1, idx])
        )
        assert r[0] == GIT_OK and r[1] == 1
        stem = r[2:10].decode("ascii").rstrip(" ")
        ext = r[10:13].decode("ascii").rstrip(" ")
        names.append(f"{stem}.{ext}" if ext else stem)
    return GIT_OK, names


def _create_bare_fixture(tmp_dir: str) -> str:
    work = os.path.join(tmp_dir, "src_work")
    bare = os.path.join(tmp_dir, "demo.git")
    os.makedirs(work, exist_ok=True)
    _git(work, "init", "-b", "main")
    with open(os.path.join(work, "README.TXT"), "wb") as fp:
        fp.write(b"Hello Next\r\n")
    with open(os.path.join(work, "notes_long.txt"), "wb") as fp:
        fp.write(b"Long name test\n")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "seed")
    _git(tmp_dir, "clone", "--bare", work, bare)
    return bare


def _run_clone_direct(
    srv: CpnetGitService,
    sid: int,
    bare_url: str,
    tag: str,
    rname: str,
    flags: int,
) -> tuple[int, bytes]:
    st = srv._get_client(sid)
    target = os.path.join(srv.git_root, rname)
    job = _CloneJob(
        job_id=1,
        tag=tag,
        rname=rname,
        url=bare_url,
        subdir="",
        flags=flags,
        depth=1,
        target_dir=target,
    )
    srv._run_clone_job(st, job)
    return job.state, job.output


def run_tests() -> bool:
    t0 = time.monotonic()
    sid = 0x01
    sess = 0x01

    # ------------------------------------------------------------------
    # Step 1: Unit checks on machine tag normalization and matching
    # ------------------------------------------------------------------
    print("[*] Step 1: Verifying machine tag parsing and match rules...",
          flush=True)
    if (
        normalize_machine_tag("") != ""
        or normalize_machine_tag("any") != ""
        or normalize_machine_tag("*") != ""
        or normalize_machine_tag(" next ") != "NEXT"
        or normalize_machine_tag("sc-131_a") != "SC-131_A"
    ):
        print("[-] Step 1: normalize_machine_tag returned unexpected values.",
              flush=True)
        return False
    bad_raised = False
    try:
        normalize_machine_tag("NEXT/BAD")
    except ValueError:
        bad_raised = True
    if not bad_raised:
        print("[-] Step 1: Invalid machine tag did not raise ValueError.",
              flush=True)
        return False
    if parse_machines_value("sc131, next sc131") != ("SC131", "NEXT"):
        print("[-] Step 1: Multi-tag parsing failed deduplication/order.",
              flush=True)
        return False
    if parse_machines_value("SC131, ANY") != ("ANY",):
        print("[-] Step 1: Wildcard ANY collapse failed.", flush=True)
        return False

    cfg_multi = RepoConfig(
        tag="DEMO", repo_dir="/tmp/d", machines=("SC131", "NEXT")
    )
    cfg_any = RepoConfig(tag="ANYR", repo_dir="/tmp/a", machines=("ANY",))
    cfg_none = RepoConfig(tag="OLD", repo_dir="/tmp/o", machines=())
    if not (
        cfg_multi.matches_machine("NEXT")
        and cfg_multi.matches_machine("sc131")
        and not cfg_multi.matches_machine("RC2014")
        and cfg_multi.matches_machine("")
        and cfg_multi.matches_machine("ANY")
        and cfg_any.matches_machine("RC2014")
        and not cfg_none.matches_machine("NEXT")
        and cfg_none.matches_machine("")
    ):
        print("[-] Step 1: RepoConfig.matches_machine failed assertions.",
              flush=True)
        return False
    print("[+] Step 1: Machine tag parsing and match rules verified.",
          flush=True)

    with tempfile.TemporaryDirectory(prefix="cpnet_git_mach_") as tmp:
        # --------------------------------------------------------------
        # Step 2: Multi-repo shared --git-root with overlapping .PRLs
        # --------------------------------------------------------------
        print("[*] Step 2: Testing cross-machine collision isolation on "
              "shared git-root...", flush=True)
        git_root = os.path.join(tmp, "git_root")
        os.makedirs(git_root, exist_ok=True)

        _make_repo(
            os.path.join(git_root, "cpmtools"),
            "[CPMTOOLS]\nEOL=CRLF\nAUTOSYNC=1\nMACHINES=SC131,RC2014\n",
            {
                "SE.COM": b"SC131_SE",
                "HELP.PRL": b"SC131_HELP",
                "FIND.PRL": b"SC131_FIND",
            },
        )
        _make_repo(
            os.path.join(git_root, "nextse"),
            (
                "[NEXTSE]\nSUBDIR=SE\nEOL=CRLF\nAUTOSYNC=1\n"
                "ALLOW_TOOLS=1\nNO_DIRS=1\nMACHINES=NEXT\n"
            ),
            {
                "SE/SE.COM": b"NEXT_SE",
                "SE/HELP.PRL": b"NEXT_HELP",
                "SE/FIND.PRL": b"NEXT_FIND",
                "SE/NEXTFS.PRL": b"NEXT_FS",
                "SE/native/SE": b"NATIVE_IGNORED",
            },
        )
        _make_repo(
            os.path.join(git_root, "shared"),
            "[SHARED]\nEOL=CRLF\nMACHINE=SC131\nMACHINE=NEXT\n",
            {"COMMON.ASM": b"; shared\r\n"},
        )
        _make_repo(
            os.path.join(git_root, "universal"),
            "[UNIV]\nEOL=CRLF\nMACHINES=ANY\n",
            {"NOTES.TXT": b"universal\r\n"},
        )
        _make_repo(
            os.path.join(git_root, "legacy"),
            "[LEGACY]\nEOL=CRLF\n",
            {"HELP.PRL": b"LEGACY_COLLIDER"},
        )

        auth_ok = lambda _sid, _sess: True
        srv_next = CpnetGitService(
            enabled=True, git_root=git_root, auth_checker=auth_ok,
            machine="NEXT",
        )
        srv_sc131 = CpnetGitService(
            enabled=True, git_root=git_root, auth_checker=auth_ok,
            machine="SC131",
        )
        srv_rc = CpnetGitService(
            enabled=True, git_root=git_root, auth_checker=auth_ok,
            machine="RC2014",
        )
        srv_all = CpnetGitService(
            enabled=True, git_root=git_root, auth_checker=auth_ok,
            machine="",
        )
        srv_any = CpnetGitService(
            enabled=True, git_root=git_root, auth_checker=auth_ok,
            machine="ANY",
        )

        next_tags = sorted(srv_next.discover_repos().keys())
        sc_tags = sorted(srv_sc131.discover_repos().keys())
        rc_tags = sorted(srv_rc.discover_repos().keys())
        all_tags = sorted(srv_all.discover_repos().keys())
        any_tags = sorted(srv_any.discover_repos().keys())

        if (
            next_tags != ["NEXTSE", "SHARED", "UNIV"]
            or sc_tags != ["CPMTOOLS", "SHARED", "UNIV"]
            or rc_tags != ["CPMTOOLS", "UNIV"]
            or all_tags != ["CPMTOOLS", "LEGACY", "NEXTSE", "SHARED", "UNIV"]
            or any_tags != all_tags
        ):
            print(
                f"[-] Step 2: Unexpected discovered repo sets. "
                f"Buffer: NEXT={next_tags} SC131={sc_tags} RC={rc_tags} "
                f"ALL={all_tags}",
                flush=True,
            )
            return False

        # Verify zero collisions for NEXT/SC131/RC2014, collision for ALL
        if (
            srv_next.detect_collisions()
            or srv_sc131.detect_collisions()
            or srv_rc.detect_collisions()
            or "HELP.PRL" not in srv_all.detect_collisions()
        ):
            print(
                f"[-] Step 2: Collision filtering mismatch. "
                f"Buffer: NEXT={srv_next.detect_collisions()} "
                f"ALL={srv_all.detect_collisions()}",
                flush=True,
            )
            return False

        # Verify NEXT SYNC_META and HASH_LIST --TOOLS plan ALL 4 NEXTSE files
        cfg_n, col_cfg = _read_meta(srv_next, sid, sess, 0, "NEXTSE")
        files_n, col_f = _read_meta(srv_next, sid, sess, 1, "NEXTSE")
        if (
            col_cfg
            or col_f
            or b"[CPMTOOLS]" in cfg_n
            or b"[LEGACY]" in cfg_n
            or b"MACHINES=NEXT" not in cfg_n
            or b"MACHINES=SC131,NEXT" not in cfg_n
            or b"MACHINES=ANY" not in cfg_n
            or b"[CPMTOOLS]" in files_n
            or b"HELP.PRL" not in files_n
        ):
            print(
                f"[-] Step 2: NEXT SYNC_META mismatch. "
                f"Buffer: cfg={cfg_n!r} files={files_n!r}",
                flush=True,
            )
            return False

        rc_hl, dl_names = _hash_plan_downloads(
            srv_next, sid, sess, "NEXTSE", allow_tools=True
        )
        expected_dl = ["FIND.PRL", "HELP.PRL", "NEXTFS.PRL", "SE.COM"]
        if rc_hl != GIT_OK or sorted(dl_names) != expected_dl:
            print(
                f"[-] Step 2: NEXTSE --TOOLS sync plan mismatch rc={rc_hl}. "
                f"Buffer: {dl_names!r}",
                flush=True,
            )
            return False

        # Verify PROBE reports exact filtered repo count (3 for NEXT)
        pr_next = srv_next.handle_payload(sid, FNC_GIT_PROBE, b"")
        if pr_next[0] != GIT_OK or len(pr_next) < 7 or pr_next[6] != 3:
            print(
                f"[-] Step 2: PROBE repo count mismatch for NEXT. "
                f"Buffer: {pr_next!r}",
                flush=True,
            )
            return False
        print("[+] Step 2: Cross-machine isolation and zero-collision "
              "NEXTSE sync verified.", flush=True)

        # --------------------------------------------------------------
        # Step 3: Identical [TAG] across two machines in one git-root
        # --------------------------------------------------------------
        print("[*] Step 3: Testing identical [CPMTOOLS] tag separated by "
              "machine...", flush=True)
        dup_root = os.path.join(tmp, "dup_root")
        os.makedirs(dup_root, exist_ok=True)
        _make_repo(
            os.path.join(dup_root, "a_sc131_tools"),
            "[CPMTOOLS]\nEOL=CRLF\nMACHINES=SC131\n",
            {"SC131.COM": b"S1"},
        )
        _make_repo(
            os.path.join(dup_root, "z_next_tools"),
            "[CPMTOOLS]\nEOL=CRLF\nMACHINES=NEXT\n",
            {"NEXT.COM": b"N1"},
        )
        d_sc = CpnetGitService(
            enabled=True, git_root=dup_root, auth_checker=auth_ok,
            machine="SC131",
        )
        d_nx = CpnetGitService(
            enabled=True, git_root=dup_root, auth_checker=auth_ok,
            machine="NEXT",
        )
        _, f_sc = _hash_plan_downloads(d_sc, sid, sess, "CPMTOOLS", True)
        _, f_nx = _hash_plan_downloads(d_nx, sid, sess, "CPMTOOLS", True)
        if f_sc != ["SC131.COM"] or f_nx != ["NEXT.COM"]:
            print(
                f"[-] Step 3: Same-tag separation failed. "
                f"Buffer: sc={f_sc!r} nx={f_nx!r}",
                flush=True,
            )
            return False
        print("[+] Step 3: Identical [TAG] cleanly separated per machine.",
              flush=True)

        # --------------------------------------------------------------
        # Step 4: Linked worktree MACHINES= inheritance and override
        # --------------------------------------------------------------
        print("[*] Step 4: Testing linked worktree MACHINES= inheritance "
              "and override...", flush=True)
        wt_root = os.path.join(tmp, "wt_root")
        os.makedirs(wt_root, exist_ok=True)
        prim = os.path.join(wt_root, "app_main")
        _make_repo(
            prim,
            "[APP]\nEOL=CRLF\nMACHINES=SC131,NEXT\n",
            {"MAIN.ASM": b"; main\r\n"},
        )
        wt_inh = os.path.join(wt_root, "app_inh")
        _git(prim, "worktree", "add", "-b", "feat_inh", wt_inh)
        os.remove(os.path.join(wt_inh, "CONFIG.GIT"))
        wt_ovr = os.path.join(wt_root, "app_ovr")
        _git(prim, "worktree", "add", "-b", "feat_ovr", wt_ovr)
        with open(
            os.path.join(wt_ovr, "CONFIG.GIT"), "w", encoding="ascii"
        ) as fp:
            fp.write("[APP_NX]\nEOL=CRLF\nMACHINES=NEXT\n")

        w_nx = CpnetGitService(
            enabled=True, git_root=wt_root, auth_checker=auth_ok,
            machine="NEXT",
        )
        w_sc = CpnetGitService(
            enabled=True, git_root=wt_root, auth_checker=auth_ok,
            machine="SC131",
        )
        nx_dirs = sorted(
            os.path.basename(c.repo_dir) for c in w_nx.discover_all_repos()
        )
        sc_dirs = sorted(
            os.path.basename(c.repo_dir) for c in w_sc.discover_all_repos()
        )
        # Note: primary + wt_inh share (APP, '') so seen_keys keeps primary;
        # bind wt_inh to J1: so both primary and wt_inh appear distinctly.
        gd_inh = w_nx._resolve_git_dir(wt_inh)
        assert gd_inh
        w_nx._save_bind_json(gd_inh, "APP", "J1:", "APP")
        nx_dirs = sorted(
            os.path.basename(c.repo_dir) for c in w_nx.discover_all_repos()
        )
        sc_dirs = sorted(
            os.path.basename(c.repo_dir) for c in w_sc.discover_all_repos()
        )
        if (
            nx_dirs != ["app_inh", "app_main", "app_ovr"]
            or sc_dirs != ["app_inh", "app_main"]
        ):
            print(
                f"[-] Step 4: Worktree machine inheritance/override failed. "
                f"Buffer: NEXT={nx_dirs} SC131={sc_dirs}",
                flush=True,
            )
            return False
        print("[+] Step 4: Worktree MACHINES= inheritance and override "
              "verified.", flush=True)

        # --------------------------------------------------------------
        # Step 5: Auto-stamping MACHINES= on GIT INIT and GIT CLONE
        # --------------------------------------------------------------
        print("[*] Step 5: Testing auto-stamping on GIT INIT and "
              "GIT CLONE (MAP & CONVERT)...", flush=True)
        stamp_root = os.path.join(tmp, "stamp_root")
        os.makedirs(stamp_root, exist_ok=True)
        st_nx = CpnetGitService(
            enabled=True, git_root=stamp_root, auth_checker=auth_ok,
            machine="NEXT",
        )
        st_sc = CpnetGitService(
            enabled=True, git_root=stamp_root, auth_checker=auth_ok,
            machine="SC131",
        )

        # GIT INIT under machine=NEXT
        tag_b = b"NEWNX"
        name_b = b"newnx_dir"
        p_init = (
            bytes([sess, len(tag_b)])
            + tag_b
            + bytes([len(name_b)])
            + name_b
        )
        r_init = st_nx.handle_payload(sid, FNC_GIT_INIT_REPO, p_init)
        if r_init != bytes([GIT_OK]):
            print(f"[-] Step 5: GIT INIT failed. Buffer: {r_init!r}",
                  flush=True)
            return False
        with open(
            os.path.join(stamp_root, "newnx_dir", "CONFIG.GIT"),
            "r",
            encoding="ascii",
        ) as fp:
            init_cfg = fp.read()
        if "MACHINES=NEXT" not in init_cfg:
            print(f"[-] Step 5: INIT CONFIG.GIT missing MACHINES=NEXT. "
                  f"Buffer: {init_cfg!r}", flush=True)
            return False

        # Foreign machine must not hijack existing directory via GIT INIT
        r_hijack = st_sc.handle_payload(sid, FNC_GIT_INIT_REPO, p_init)
        if r_hijack != bytes([GIT_ERR_BAD_REPO]):
            print(f"[-] Step 5: Foreign INIT hijack not blocked. "
                  f"Buffer: {r_hijack!r}", flush=True)
            return False

        # GIT CLONE (MAP and CONVERT) under machine=NEXT
        bare_url = _create_bare_fixture(tmp)
        st_m, out_m = _run_clone_direct(
            st_nx, sid, bare_url, "CLMAP", "cl_map", CLONE_MAP_NAMES
        )
        st_c, out_c = _run_clone_direct(
            st_nx, sid, bare_url, "CLCVT", "cl_cvt", CLONE_CONVERT_BRANCH
        )

        if st_m != CLONE_STATE_DONE_OK or st_c != CLONE_STATE_DONE_OK:
            print(
                f"[-] Step 5: CLONE failed. "
                f"Buffer: map=({st_m},{out_m!r}) cvt=({st_c},{out_c!r})",
                flush=True,
            )
            return False

        for sub_dir in ("cl_map", "cl_cvt"):
            with open(
                os.path.join(stamp_root, sub_dir, "CONFIG.GIT"),
                "r",
                encoding="ascii",
            ) as fp:
                c_txt = fp.read()
            if "MACHINES=NEXT" not in c_txt:
                print(
                    f"[-] Step 5: {sub_dir}/CONFIG.GIT missing MACHINES=NEXT. "
                    f"Buffer: {c_txt!r}",
                    flush=True,
                )
                return False

        if (
            sorted(st_nx.discover_repos().keys())
            != ["CLCVT", "CLMAP", "NEWNX"]
            or st_sc.discover_repos() != {}
        ):
            print(
                f"[-] Step 5: Post-stamp discovery mismatch. "
                f"Buffer: NEXT={sorted(st_nx.discover_repos())} "
                f"SC131={sorted(st_sc.discover_repos())}",
                flush=True,
            )
            return False
        print("[+] Step 5: INIT and CLONE auto-stamping and foreign-init "
              "guard verified.", flush=True)

        # --------------------------------------------------------------
        # Step 6: CpnetSerialServer wiring and bridge script checks
        # --------------------------------------------------------------
        print("[*] Step 6: Verifying CpnetSerialServer --git-machine and "
              "bridge scripts...", flush=True)
        csrv = CpnetSerialServer(
            root_dir=tmp,
            enable_git=True,
            git_root=git_root,
            git_machine="next",
        )
        if csrv.git_service.machine != "NEXT":
            print(
                f"[-] Step 6: CpnetSerialServer did not wire git_machine. "
                f"Buffer: {csrv.git_service.machine!r}",
                flush=True,
            )
            return False

        # Verify invalid --git-machine CLI flag exits cleanly with rc=2
        bad_cli = subprocess.run(
            [
                sys.executable, "-m", "tests.hil.cpnet_server",
                "--root", tmp, "--enable-git", "--git-machine", "BAD/NAME",
            ],
            cwd=REPO_ROOT,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10.0,
            check=False,
        )
        if bad_cli.returncode != 2:
            print(
                f"[-] Step 6: Expected rc=2 for invalid --git-machine. "
                f"Buffer: rc={bad_cli.returncode} err={bad_cli.stderr!r}",
                flush=True,
            )
            return False

        bridges = (
            ("bridgeNextWiFi.sh", "default: NEXT"),
            ("bridgeSC131.sh", "default: SC131"),
            ("bridgeRC2014.sh", "default: RC2014"),
        )
        for script, expected_def in bridges:
            spath = os.path.join(REPO_ROOT, script)
            syn = subprocess.run(
                ["bash", "-n", spath],
                cwd=REPO_ROOT,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10.0,
                check=False,
            )
            if syn.returncode != 0:
                print(
                    f"[-] Step 6: bash -n failed on {script}. "
                    f"Buffer: {syn.stderr!r}",
                    flush=True,
                )
                return False
            hlp = subprocess.run(
                ["bash", spath, "--help"],
                cwd=REPO_ROOT,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10.0,
                check=False,
            )
            if (
                hlp.returncode != 0
                or "--machine" not in hlp.stdout
                or "--git-machine" not in hlp.stdout
                or expected_def not in hlp.stdout
            ):
                print(
                    f"[-] Step 6: {script} --help missing machine option. "
                    f"Buffer: {hlp.stdout!r}",
                    flush=True,
                )
                return False
        print("[+] Step 6: CpnetSerialServer and all 3 bridge scripts "
              "verified.", flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All CP/NET-GIT Multi-Machine Filtering tests PASSED "
          f"in {elapsed:.2f}s!", flush=True)
    return True


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
