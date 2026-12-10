#!/usr/bin/env python3
"""Physical RC2014 HIL & 2-Hour Soak: GIT.COM Commit Editor/Pager + GIT.PRL.

Exercises the complete GIT.COM built-in VT100 commit message editor, draft
recovery, interactive --More-- pager, and GIT.PRL Ctrl+A Amend / revert /
merge body streaming on physical RC2014 Z80/Z180 silicon (Drive J:,
Port A tcp://172.19.0.1:7001, Port B tcp://172.19.0.1:7002):

  Step 1: PDU power-on / cold boot and CP/NET deployment of SE.COM,
          PLUGIN.PRL, GIT.PRL, GIT.COM, PLUGIN.CFG, and HILCME.ASM.
  Step 2: GIT.COM -I init, add HILCME.ASM, commit editor status summary,
          live [>72] subject warning, Ctrl+L redraw, 72-col body auto
          word-wrap, and host git log verification.
  Step 3: GIT.COM `commit --amend` HEAD pre-population & edit verification.
  Step 4: GIT.COM failed commit GITMSG.TMP draft auto-save, Y reload
          prompt, commit, and GITMSG.TMP auto-deletion.
  Step 5: GIT.COM `revert HEAD` pre-populated `(revert)` template & host
          rollback verification.
  Step 6: GIT.COM `pager off/on`, `merge --no-ff` `(merge)` editor, and
          real multi-page `log -p` `--More--` pager with early `q` quit.
  Step 7: SE.COM + GIT.PRL: login, Ctrl+K 11-row Help (`[Ctrl+A] Amend`),
          Ctrl+A HEAD fetch into GITMSG.TMP inside SE.COM, edit & save,
          and `commit --amend` host verification.
  Step 8: SE.COM + GIT.PRL: Ctrl+E GITMSG.TMP body streaming for both
          `merge --no-ff` and `revert HEAD` + clean exit to J>.
"""

import argparse
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_deployer import CpnetDeployer
from tests.hil.cpnet_server import CpnetSerialServer
from tests.hil.cpnet_term import create_auth_file_entry
from tests.hil.pdu_manager import PDUManager
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
CME_FTR = b"^L: Redraw | Arrows/BS/Del"

V1_ASM = b"; HILCME V1\r\n\tORG 0100H\r\n\tRET\r\n"
V2_ASM = b"; HILCME V2\r\n\tORG 0100H\r\n\tNOP\r\n\tRET\r\n"
V3_ASM = b"; HILCME V3\r\n\tORG 0100H\r\n\tNOP\r\n\tNOP\r\n\tRET\r\n"


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.04) -> None:
    for byte in data:
        drv.write(bytes([byte]))
        time.sleep(delay)


def read_plain_until(
    drv: SerialDriver, marker: bytes, timeout: float = 25.0
) -> tuple:
    raw = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            if marker in strip_ansi(raw):
                time.sleep(0.15)
                raw += drv.drain(0.25)
                return raw, strip_ansi(raw), True
        else:
            time.sleep(0.03)
    return raw, strip_ansi(raw), (marker in strip_ansi(raw))


def git_run(repo_dir: str, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=repo_dir,
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout


def git_log_body(repo_dir: str) -> str:
    return git_run(repo_dir, "log", "-1", "--format=%B")


def open_git_prl(
    drv: SerialDriver, username: str, password: str
) -> tuple:
    """Open GIT.PRL from SE.COM Editor Mode (Ctrl+P -> slot 0) & login."""
    drv.drain(0.25)
    drv.write(b"\x10")
    _, plain_cp, ok = read_plain_until(drv, b"GIT", timeout=15.0)
    if not ok:
        return plain_cp, False
    drv.drain(0.15)
    drv.write(b"\r")
    _, plain_lg, ok = read_plain_until(drv, b"CP/NET-GIT Login", timeout=20.0)
    if not ok:
        return plain_lg, False
    drv.drain(0.2)
    send_slow(drv, f"{username}\t{password}\r".encode("ascii"), delay=0.04)
    _, plain_ui, ok = read_plain_until(drv, b"GIT.PRL", timeout=25.0)
    return plain_ui, ok


def save_se_file_overwrite(drv: SerialDriver) -> tuple:
    """Save current SE.COM buffer via Ctrl+S, confirming Overwrite if shown."""
    drv.drain(0.2)
    drv.write(b"\x13")
    _, plain_sv, ok = read_plain_until(
        drv, b"Enter filename to save", timeout=15.0
    )
    if not ok:
        return plain_sv, False
    drv.drain(0.2)
    drv.write(b"\r")
    time.sleep(0.35)
    raw = drv.drain(0.6)
    plain = strip_ansi(raw)
    if b"Overwrite" in plain or b"(Y/N)" in plain:
        drv.write(b"y")
        _, plain2, ok2 = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
        return plain + plain2, ok2
    if b"^K: Editor keys" in plain:
        return plain, True
    _, plain3, ok3 = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    return plain + plain3, ok3


def run_single_cycle(
    drv: SerialDriver,
    git_root: str,
    username: str,
    password: str,
    cycle_num: int,
) -> tuple:
    """Execute Steps 2..8 on physical RC2014 hardware."""
    tag = f"[Cycle {cycle_num}]"
    repo_name = "hilcme"
    repo_dir = os.path.join(git_root, repo_name)
    if os.path.exists(repo_dir):
        shutil.rmtree(repo_dir, ignore_errors=True)

    # ------------------------------------------------------------------
    # Step 2: Clean J: Git state -> GIT -I init, add, [>72], wrap commit
    # ------------------------------------------------------------------
    print(f"[*] Step 2: {tag} Testing GIT.COM init, add, [>72], Ctrl+L & "
          f"72-col wrap...", flush=True)
    drv.drain(0.25)
    drv.write(b"\r")
    drv.read_until(b"J>", timeout=8.0)
    for stale in ("CONFIG.GIT", "FILES.GIT", "GITMSG.TMP"):
        send_slow(drv, f"ERA {stale}\r".encode("ascii"), delay=0.02)
        drv.read_until(b"J>", timeout=6.0)

    send_slow(drv, b"GIT -I\r", delay=0.03)
    _, plain_i, ok = read_plain_until(drv, b"git> ", timeout=15.0)
    if not ok:
        msg = f"GIT -I prompt missing. Buf: {repr(plain_i[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    send_slow(
        drv, f"init HILCME {repo_name}\r".encode("ascii"), delay=0.03
    )
    _, plain_u, ok = read_plain_until(drv, b"Git user:", timeout=15.0)
    if not ok:
        msg = f"Git user prompt missing. Buf: {repr(plain_u[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"
    send_slow(drv, f"{username}\r".encode("ascii"), delay=0.03)
    drv.read_until(b"Password:", timeout=10.0)
    send_slow(drv, f"{password}\r".encode("ascii"), delay=0.03)
    _, plain_in, ok = read_plain_until(drv, b"git [HILCME]> ", timeout=25.0)
    if not ok:
        msg = f"GIT init HILCME failed. Buf: {repr(plain_in[-300:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    git_run(repo_dir, "config", "user.name", "RC2014 HIL")
    git_run(repo_dir, "config", "user.email", "hil@rc2014.local")

    send_slow(drv, b"add HILCME.ASM\r", delay=0.03)
    _, plain_ad, ok = read_plain_until(drv, b"git [HILCME]> ", timeout=25.0)
    if not ok:
        msg = f"add HILCME.ASM failed. Buf: {repr(plain_ad[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    send_slow(drv, b"commit\r", delay=0.03)
    _, plain_ed, ok = read_plain_until(drv, CME_FTR, timeout=25.0)
    if (not ok or b"# Changes (status --short):" not in plain_ed
            or b"HILCME.ASM" not in plain_ed):
        msg = f"Commit status summary missing. Buf: {repr(plain_ed[-300:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    # Verify live [>72] indicator when Line 1 exceeds 72 characters
    over72 = b"A" * 74
    send_slow(drv, over72, delay=0.03)
    _, plain_72, ok = read_plain_until(drv, b"[>72]", timeout=10.0)
    if not ok:
        msg = (f"Live [>72] subject warning missing. "
               f"Buf: {repr(plain_72[-250:])}")
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    # Replace Line 1 via Ctrl+K, write clean subject + >72-col body line
    drv.write(b"\x0b")  # Ctrl+K clear line
    time.sleep(0.2)
    long_body = (
        b"Initial HIL commit\r\r"
        b"This body line intentionally exceeds seventy two "
        b"columns to trigger auto wrapping cleanly."
    )
    send_slow(drv, long_body, delay=0.04)
    time.sleep(0.25)
    drv.write(b"\x0c")  # Ctrl+L redraw
    _, plain_rd, ok = read_plain_until(drv, CME_FTR, timeout=15.0)
    if not ok:
        msg = f"Ctrl+L redraw failed. Buf: {repr(plain_rd[-250:])}"
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"

    drv.write(b"\x13")  # Ctrl+S Save & Commit
    _, plain_c1, ok = read_plain_until(drv, b"git [HILCME]> ", timeout=25.0)
    body1 = git_log_body(repo_dir)
    if (not ok or "Initial HIL commit" not in body1
            or any(len(ln) > 72 for ln in body1.splitlines())):
        msg = (f"Commit/wrap mismatch. Body={repr(body1)} "
               f"Out={repr(plain_c1[-200:])}")
        print(f"[-] Step 2: {tag} {msg}", flush=True)
        return False, f"Step 2: {msg}"
    print(f"[+] Step 2: {tag} GIT.COM status, [>72], Ctrl+L & 72-col wrap "
          f"verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 3: GIT.COM commit --amend HEAD pre-population
    # ------------------------------------------------------------------
    print(f"[*] Step 3: {tag} Testing GIT.COM `commit --amend` HEAD fetch...",
          flush=True)
    send_slow(drv, b"commit --amend\r", delay=0.03)
    _, plain_am, ok = read_plain_until(drv, CME_FTR, timeout=25.0)
    if not ok or b"Initial HIL commit" not in plain_am:
        msg = f"HEAD not pre-populated. Buf: {repr(plain_am[-300:])}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"
    send_slow(drv, b"\x0bAmended HIL commit\r", delay=0.04)
    time.sleep(0.25)
    drv.write(b"\x13")
    _, plain_a2, ok = read_plain_until(drv, b"git [HILCME]> ", timeout=25.0)
    body2 = git_log_body(repo_dir)
    if not ok or "Amended HIL commit" not in body2:
        msg = f"Amended commit mismatch. Body={repr(body2)}"
        print(f"[-] Step 3: {tag} {msg}", flush=True)
        return False, f"Step 3: {msg}"
    print(f"[+] Step 3: {tag} GIT.COM `commit --amend` verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 4: Failed commit GITMSG.TMP draft save, Y reload & auto-delete
    # ------------------------------------------------------------------
    print(f"[*] Step 4: {tag} Testing GITMSG.TMP draft save, reload & "
          f"commit...", flush=True)
    send_slow(drv, b"commit\r", delay=0.03)
    _, plain_f0, ok = read_plain_until(drv, CME_FTR, timeout=25.0)
    if not ok:
        msg = f"Clean-tree commit editor failed. Buf: {repr(plain_f0[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    send_slow(drv, b"Saved HIL Draft\x13", delay=0.04)
    _, plain_fl, ok = read_plain_until(drv, b"git [HILCME]> ", timeout=25.0)
    if not ok or b"Saved draft to GITMSG.TMP" not in plain_fl:
        msg = f"GITMSG.TMP save notice missing. Buf: {repr(plain_fl[-300:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"

    # Stage a distinct host file (not in CP/M FILES.GIT so Pre-Sync keeps it)
    with open(os.path.join(repo_dir, "DRAFTV2.ASM"), "wb") as fp:
        fp.write(V2_ASM.replace(b"\r\n", b"\n"))
    git_run(repo_dir, "add", "DRAFTV2.ASM")

    send_slow(drv, b"commit\r", delay=0.03)
    _, plain_pr, ok = read_plain_until(
        drv, b"Load saved GITMSG.TMP draft? (Y/N):", timeout=20.0
    )
    if not ok:
        msg = f"Draft reload prompt missing. Buf: {repr(plain_pr[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    drv.write(b"Y")
    _, plain_ld, ok = read_plain_until(drv, CME_FTR, timeout=25.0)
    if not ok or b"Saved HIL Draft" not in plain_ld:
        msg = f"Reloaded draft missing. Buf: {repr(plain_ld[-300:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    drv.write(b"\x13")
    read_plain_until(drv, b"git [HILCME]> ", timeout=25.0)
    body3 = git_log_body(repo_dir)
    if "Saved HIL Draft" not in body3:
        msg = f"Reloaded draft commit failed. Body={repr(body3)}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"

    # Verify GITMSG.TMP auto-deleted (next commit has no reload prompt)
    send_slow(drv, b"commit\r", delay=0.03)
    _, plain_nd, ok = read_plain_until(drv, CME_FTR, timeout=20.0)
    if not ok or b"Load saved GITMSG.TMP" in plain_nd:
        msg = f"GITMSG.TMP not auto-deleted. Buf: {repr(plain_nd[-250:])}"
        print(f"[-] Step 4: {tag} {msg}", flush=True)
        return False, f"Step 4: {msg}"
    drv.write(b"\x1b")  # Cancel commit editor
    read_plain_until(drv, b"git [HILCME]> ", timeout=15.0)
    print(f"[+] Step 4: {tag} GITMSG.TMP draft save, reload & auto-delete "
          f"verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 5: GIT.COM revert HEAD pre-populated template
    # ------------------------------------------------------------------
    print(f"[*] Step 5: {tag} Testing GIT.COM `revert HEAD` template...",
          flush=True)
    send_slow(drv, b"revert HEAD\r", delay=0.03)
    _, plain_rv, ok = read_plain_until(drv, CME_FTR, timeout=25.0)
    if (not ok or b"(revert)" not in plain_rv
            or b'Revert "Saved HIL Draft"' not in plain_rv):
        msg = f"Revert template missing. Buf: {repr(plain_rv[-300:])}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"
    drv.write(b"\x13")
    read_plain_until(drv, b"git [HILCME]> ", timeout=30.0)
    body4 = git_log_body(repo_dir)
    if 'Revert "Saved HIL Draft"' not in body4:
        msg = f"Revert commit mismatch. Body={repr(body4)}"
        print(f"[-] Step 5: {tag} {msg}", flush=True)
        return False, f"Step 5: {msg}"
    print(f"[+] Step 5: {tag} GIT.COM `revert HEAD` verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 6: GIT.COM pager off/on, merge --no-ff & real --More-- quit
    # ------------------------------------------------------------------
    print(f"[*] Step 6: {tag} Testing `pager`, `merge --no-ff` & real "
          f"`--More--` quit...", flush=True)
    send_slow(drv, b"pager off\r", delay=0.03)
    _, plain_po, ok = read_plain_until(drv, b"git [HILCME]> ", timeout=12.0)
    if not ok or b"Pager: OFF" not in plain_po:
        msg = f"pager off failed. Buf: {repr(plain_po[-200:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    send_slow(drv, b"pager on\r", delay=0.03)
    _, plain_pn, ok = read_plain_until(drv, b"git [HILCME]> ", timeout=12.0)
    if not ok or b"Pager: ON" not in plain_pn:
        msg = f"pager on failed. Buf: {repr(plain_pn[-200:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    send_slow(drv, b"checkout -b feat\r", delay=0.03)
    read_plain_until(drv, b"git [HILCME]> ", timeout=20.0)
    with open(os.path.join(repo_dir, "FEAT.ASM"), "wb") as fp:
        fp.write(V2_ASM.replace(b"\r\n", b"\n"))
    git_run(repo_dir, "add", "FEAT.ASM")
    send_slow(drv, b"commit -m FeatChange\r", delay=0.03)
    _, plain_fc, _ = read_plain_until(drv, b"git [HILCME]> ", timeout=20.0)
    send_slow(drv, b"checkout main\r", delay=0.03)
    _, plain_co, _ = read_plain_until(drv, b"git [HILCME]> ", timeout=20.0)

    send_slow(drv, b"merge --no-ff feat\r", delay=0.03)
    _, plain_mg, ok = read_plain_until(drv, CME_FTR, timeout=25.0)
    if (not ok or b"(merge)" not in plain_mg
            or b"Merge branch 'feat'" not in plain_mg):
        msg = f"Merge template missing. Buf: {repr(plain_mg[-300:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.write(b"\x13")
    _, plain_mg2, _ = read_plain_until(drv, b"git [HILCME]> ", timeout=30.0)
    body5 = git_log_body(repo_dir)
    if "Merge branch 'feat'" not in body5:
        br_now = git_run(repo_dir, "rev-parse", "--abbrev-ref", "HEAD").strip()
        msg = (f"Merge commit mismatch. br={br_now} Body={repr(body5)} "
               f"co={repr(plain_co[-150:])} mg={repr(plain_mg2[-220:])}")
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    # Trigger >22 lines via `log -p` and verify live --More-- early quit
    send_slow(drv, b"log -p\r", delay=0.03)
    _, plain_mr, ok = read_plain_until(drv, b"--More--", timeout=25.0)
    if not ok:
        msg = (f"Interactive --More-- prompt missing. "
               f"Buf: {repr(plain_mr[-300:])}")
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    drv.write(b"q")
    _, plain_mq, ok = read_plain_until(drv, b"git [HILCME]> ", timeout=15.0)
    if not ok:
        msg = f"--More-- early quit failed. Buf: {repr(plain_mq[-250:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"

    send_slow(drv, b"quit\r", delay=0.03)
    _, plain_jq, ok = read_plain_until(drv, b"J>", timeout=15.0)
    if not ok:
        msg = f"GIT -I quit to J> failed. Buf: {repr(plain_jq[-200:])}"
        print(f"[-] Step 6: {tag} {msg}", flush=True)
        return False, f"Step 6: {msg}"
    print(f"[+] Step 6: {tag} GIT.COM `merge --no-ff`, `pager` & `--More--` "
          f"quit verified.", flush=True)

    # ------------------------------------------------------------------
    # Step 7: SE.COM + GIT.PRL Ctrl+K Help & Ctrl+A Amend Fetch
    # ------------------------------------------------------------------
    print(f"[*] Step 7: {tag} Testing GIT.PRL Ctrl+K Help & Ctrl+A Amend "
          f"fetch into SE.COM...", flush=True)
    drv.drain(0.2)
    send_slow(drv, b"SE HILCME.ASM\r", delay=0.03)
    _, plain_se, ok = read_plain_until(drv, b"^K: Editor keys", timeout=30.0)
    if not ok or b"HILCME.ASM" not in plain_se:
        msg = f"SE HILCME.ASM failed. Buf: {repr(plain_se[-250:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"

    plain_ui, ok = open_git_prl(drv, username, password)
    if not ok:
        msg = f"GIT.PRL open/login failed. Buf: {repr(plain_ui[-300:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"

    # Ctrl+K Help Modal (11 rows, includes [Ctrl+A] Amend)
    drv.drain(0.15)
    drv.write(b"\x0b")
    _, plain_hp, ok = read_plain_until(
        drv, b"[Ctrl+A]    Amend: fetch HEAD into SE.COM", timeout=15.0
    )
    if not ok:
        msg = (f"GIT.PRL Ctrl+K Help missing Ctrl+A. "
               f"Buf: {repr(plain_hp[-300:])}")
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"
    drv.drain(0.15)
    drv.write(b"\x1b")
    read_plain_until(drv, b"GIT.PRL", timeout=15.0)

    # Ctrl+A -> fetches HEAD ("Merge branch 'feat'") into GITMSG.TMP & SE.COM
    drv.drain(0.2)
    drv.write(b"\x01")
    _, plain_am2, ok = read_plain_until(drv, b"^K: Editor keys", timeout=30.0)
    if (not ok or b"GITMSG.TMP" not in plain_am2
            or b"Merge branch 'feat'" not in plain_am2
            or b"Editing HEAD commit message" not in plain_am2):
        msg = (f"GIT.PRL Ctrl+A Amend fetch failed. "
               f"Buf: {repr(plain_am2[-350:])}")
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"

    # Prepend prefix on line 1, save GITMSG.TMP, re-enter GIT.PRL & amend
    send_slow(drv, b"PRL Amended: ", delay=0.04)
    plain_sv, ok = save_se_file_overwrite(drv)
    if not ok:
        msg = f"Saving amended GITMSG.TMP failed. Buf: {repr(plain_sv[-250:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"

    plain_re, ok = open_git_prl(drv, username, password)
    if not ok or b"GITMSG.TMP ready" not in plain_re:
        msg = f"GITMSG.TMP not ready after Ctrl+A. Buf: {repr(plain_re[-300:])}"
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"

    send_slow(drv, b"commit --amend\r", delay=0.04)
    _, plain_ca, ok = read_plain_until(drv, b"GIT.PRL", timeout=30.0)
    body6 = git_log_body(repo_dir)
    if (not ok or "PRL Amended: Merge branch 'feat'" not in body6
            or b"Body: none" not in plain_ca):
        msg = (f"GIT.PRL commit --amend failed. Body={repr(body6)} "
               f"Buf={repr(plain_ca[-300:])}")
        print(f"[-] Step 7: {tag} {msg}", flush=True)
        return False, f"Step 7: {msg}"
    print(f"[+] Step 7: {tag} GIT.PRL Ctrl+K Help & Ctrl+A Amend verified.",
          flush=True)

    # ------------------------------------------------------------------
    # Step 8: GIT.PRL merge & revert GITMSG.TMP body streaming + exit
    # ------------------------------------------------------------------
    print(f"[*] Step 8: {tag} Testing GIT.PRL merge & revert body streaming...",
          flush=True)
    # Create branch prlbr with a host commit so master can merge --no-ff
    git_run(repo_dir, "checkout", "-b", "prlbr")
    with open(os.path.join(repo_dir, "PRLBR.ASM"), "wb") as fp:
        fp.write(V3_ASM.replace(b"\r\n", b"\n"))
    git_run(repo_dir, "add", "PRLBR.ASM")
    git_run(repo_dir, "commit", "-m", "PRL Branch Commit")
    git_run(repo_dir, "checkout", "main")

    # Ctrl+E -> edit GITMSG.TMP for merge -> save -> re-enter -> merge --no-ff
    drv.drain(0.2)
    drv.write(b"\x05")
    _, plain_e1, ok = read_plain_until(drv, b"^K: Editor keys", timeout=25.0)
    if not ok or b"GITMSG.TMP" not in plain_e1:
        msg = f"Step 8 Ctrl+E (merge) failed. Buf: {repr(plain_e1[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    send_slow(drv, b"PRL Merge Body OK\r", delay=0.04)
    plain_sv1, ok = save_se_file_overwrite(drv)
    if not ok:
        msg = f"Save merge GITMSG.TMP failed. Buf: {repr(plain_sv1[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    plain_r1, ok = open_git_prl(drv, username, password)
    if not ok or b"GITMSG.TMP ready" not in plain_r1:
        msg = f"GITMSG.TMP not ready for merge. Buf: {repr(plain_r1[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    send_slow(drv, b"merge --no-ff prlbr\r", delay=0.04)
    _, plain_m1, ok = read_plain_until(drv, b"GIT.PRL", timeout=30.0)
    body7 = git_log_body(repo_dir)
    if (not ok or "PRL Merge Body OK" not in body7
            or b"Body: none" not in plain_m1):
        msg = (f"GIT.PRL merge body failed. Body={repr(body7)} "
               f"Buf={repr(plain_m1[-300:])}")
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"

    # Add a single-parent commit on master, then test GIT.PRL revert body
    with open(os.path.join(repo_dir, "TEMPREV.ASM"), "wb") as fp:
        fp.write(V1_ASM.replace(b"\r\n", b"\n"))
    git_run(repo_dir, "add", "TEMPREV.ASM")
    git_run(repo_dir, "commit", "-m", "Temp Commit To Revert")

    drv.drain(0.2)
    drv.write(b"\x05")
    _, plain_e2, ok = read_plain_until(drv, b"^K: Editor keys", timeout=25.0)
    if not ok or b"GITMSG.TMP" not in plain_e2:
        msg = f"Step 8 Ctrl+E (revert) failed. Buf: {repr(plain_e2[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    send_slow(drv, b"PRL Revert Body OK\r", delay=0.04)
    plain_sv2, ok = save_se_file_overwrite(drv)
    if not ok:
        msg = f"Save revert GITMSG.TMP failed. Buf: {repr(plain_sv2[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    plain_r2, ok = open_git_prl(drv, username, password)
    if not ok or b"GITMSG.TMP ready" not in plain_r2:
        msg = f"GITMSG.TMP not ready for revert. Buf: {repr(plain_r2[-250:])}"
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    send_slow(drv, b"revert HEAD\r", delay=0.04)
    _, plain_rv2, ok = read_plain_until(drv, b"GIT.PRL", timeout=30.0)
    body8 = git_log_body(repo_dir)
    if (not ok or "PRL Revert Body OK" not in body8
            or b"Body: none" not in plain_rv2):
        msg = (f"GIT.PRL revert body failed. Body={repr(body8)} "
               f"Buf={repr(plain_rv2[-300:])}")
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"

    # Exit GIT.PRL (ESC) -> SE.COM Editor -> Ctrl+Q -> J>
    drv.drain(0.2)
    drv.write(b"\x1b")
    read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    drv.drain(0.2)
    drv.write(b"\x11")  # Ctrl+Q
    _, plain_ex, ok = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok:
        msg = (f"Clean exit from SE.COM to J> failed. "
               f"Buf: {repr(plain_ex[-250:])}")
        print(f"[-] Step 8: {tag} {msg}", flush=True)
        return False, f"Step 8: {msg}"
    print(f"[+] Step 8: {tag} GIT.PRL merge & revert body streaming & clean "
          f"J> exit verified.", flush=True)
    return True, "OK"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="GIT.COM Commit Editor/Pager & GIT.PRL 2-Hour HIL Suite."
    )
    parser.add_argument(
        "--port-a", default="tcp://172.19.0.1:7001",
        help="RC2014 Port A console endpoint",
    )
    parser.add_argument(
        "--port-b", default="tcp://172.19.0.1:7002",
        help="RC2014 Port B CP/NET aux endpoint",
    )
    parser.add_argument(
        "--duration-seconds", type=int, default=0,
        help="Endurance soak duration in seconds (0 = single cycle)",
    )
    parser.add_argument(
        "--max-cycles", type=int, default=0,
        help="Optional hard cap on soak cycles (0 = unlimited for duration)",
    )
    parser.add_argument(
        "--skip-deploy", action="store_true",
        help="Skip initial CP/NET deployment of binaries/fixtures to J:",
    )
    parser.add_argument(
        "--no-pdu", action="store_true",
        help="Do not manage APC PDU Outlet 1 power automatically",
    )
    parser.add_argument(
        "--keep-power", action="store_true",
        help="Leave RC2014 PDU Outlet 1 powered ON when exiting",
    )
    parser.add_argument(
        "--report-json",
        default=os.path.join(
            REPO_ROOT, "scratch", "git_editor_pager_hil_report.json"
        ),
        help="Path to write JSON soak summary report",
    )
    args = parser.parse_args()

    t0 = time.monotonic()
    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    plug_bin = os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL")
    git_prl = os.path.join(REPO_ROOT, "plugins", "GIT.PRL")
    git_com = os.path.join(REPO_ROOT, "GIT.COM")
    for path in (se_bin, plug_bin, git_prl, git_com):
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing required binary: {path}", flush=True)
            return 1

    username = pwd.getpwuid(os.getuid()).pw_name
    password = "git_soak_pw8"

    pdu = None if args.no_pdu else PDUManager()
    powered_on_by_script = False

    if pdu is not None:
        if not pdu.is_outlet_on():
            if not pdu.power_on():
                print("[-] Step 1: Failed to power ON RC2014 PDU outlet.",
                      flush=True)
                return 1
            powered_on_by_script = True
            time.sleep(3.0)

    drv_a = SerialDriver(endpoint=args.port_a, baudrate=115200, timeout=2.0)
    report = {
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "duration_target_s": args.duration_seconds,
        "cycles_passed": 0,
        "cycles_failed": 0,
        "failures": [],
    }

    try:
        print("[*] Step 1: Connecting to RC2014 Port A and staging J:...",
              flush=True)
        drv_a.open()
        ctrl = RC2014Controller(drv_a, target_drive="J:")
        if not ctrl.cold_boot(timeout=35.0):
            print("[-] Step 1: Initial cold boot failed.", flush=True)
            return 1

        with tempfile.TemporaryDirectory(prefix="hil_git_soak_") as tmp:
            cfg_path = os.path.join(tmp, "PLUGIN.CFG")
            cfg_data = (
                b"SLOT0=GIT.PRL,DYNAMIC\r\n"
                b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
                b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
            )
            cfg_data += b"\x1a" * (256 - len(cfg_data))
            with open(cfg_path, "wb") as fp:
                fp.write(cfg_data)

            app_path = os.path.join(tmp, "HILCME.ASM")
            with open(app_path, "wb") as fp:
                fp.write(V1_ASM)

            if not args.skip_deploy:
                deployer = CpnetDeployer(
                    console_driver=drv_a,
                    aux_endpoint=args.port_b,
                    aux_baudrate=115200,
                    target_drive="J:",
                    virtual_drive="K:",
                    cpnet_drive="A:",
                )
                payload = [
                    (se_bin, "SE.COM"),
                    (plug_bin, "PLUGIN.PRL"),
                    (git_prl, "GIT.PRL"),
                    (git_com, "GIT.COM"),
                    (cfg_path, "PLUGIN.CFG"),
                    (app_path, "HILCME.ASM"),
                ]
                if not deployer.deploy_files(
                    payload, verify=True, unmount_after=True
                ):
                    print("[-] Step 1: CP/NET deployment to J: failed.",
                          flush=True)
                    return 1
                if not ctrl.cold_boot(timeout=35.0):
                    print("[-] Step 1: Post-deploy cold boot failed.",
                          flush=True)
                    return 1
            print("[+] Step 1: RC2014 booted and J: staged with GIT.COM & "
                  "GIT.PRL.", flush=True)

            host_dir = os.path.join(tmp, "host_share")
            git_root = os.path.join(tmp, "git_repos")
            os.makedirs(host_dir, exist_ok=True)
            os.makedirs(git_root, exist_ok=True)
            auth_file = os.path.join(tmp, "git_auth.txt")
            with open(auth_file, "w", encoding="ascii") as fp:
                fp.write(create_auth_file_entry(username, password) + "\n")
            os.chmod(auth_file, 0o600)

            with CpnetSerialServer(
                root_dir=host_dir, endpoint=args.port_b, baudrate=115200,
                verbose=False, enable_git=True, git_root=git_root,
                shell_user=username, shell_auth_file=auth_file,
            ):
                soak_start = time.monotonic()
                soak_end = soak_start + max(0, args.duration_seconds)
                cycle = 0
                while True:
                    cycle += 1
                    c_start = time.monotonic()
                    ok, detail = run_single_cycle(
                        drv_a, git_root, username, password, cycle
                    )
                    c_dur = time.monotonic() - c_start
                    elapsed_total = time.monotonic() - soak_start
                    if ok:
                        report["cycles_passed"] += 1
                        print(
                            f"[+] Cycle {cycle} PASSED in {c_dur:.2f}s "
                            f"(total {elapsed_total:.1f}s / "
                            f"{args.duration_seconds}s)",
                            flush=True,
                        )
                    else:
                        report["cycles_failed"] += 1
                        report["failures"].append({
                            "cycle": cycle,
                            "elapsed_s": round(elapsed_total, 2),
                            "detail": detail,
                        })
                        print(
                            f"[-] Cycle {cycle} FAILED in {c_dur:.2f}s: "
                            f"{detail}",
                            flush=True,
                        )
                        if args.duration_seconds <= 0:
                            break
                        print(f"[*] Recovering RC2014 via cold boot after "
                              f"Cycle {cycle} failure...", flush=True)
                        if not ctrl.cold_boot(timeout=35.0):
                            print("[-] Recovery cold boot failed; aborting.",
                                  flush=True)
                            break

                    os.makedirs(
                        os.path.dirname(os.path.abspath(args.report_json)),
                        exist_ok=True,
                    )
                    with open(args.report_json, "w", encoding="utf-8") as rf:
                        json.dump(report, rf, indent=2)

                    if args.max_cycles > 0 and cycle >= args.max_cycles:
                        break
                    if args.duration_seconds <= 0:
                        break
                    if time.monotonic() >= soak_end:
                        break
    finally:
        drv_a.close()
        if pdu is not None and powered_on_by_script and not args.keep_power:
            pdu.power_off()

    elapsed = time.monotonic() - t0
    report["elapsed_s"] = round(elapsed, 2)
    os.makedirs(
        os.path.dirname(os.path.abspath(args.report_json)), exist_ok=True
    )
    with open(args.report_json, "w", encoding="utf-8") as rf:
        json.dump(report, rf, indent=2)

    if report["cycles_failed"] > 0 or report["cycles_passed"] == 0:
        print(
            f"[-] Git Editor/Pager HIL finished with "
            f"{report['cycles_failed']} failure(s) across "
            f"{report['cycles_passed']} passed cycle(s) in {elapsed:.2f}s.",
            flush=True,
        )
        return 1

    print(
        f"[+] All Git Editor/Pager HIL tests PASSED "
        f"({report['cycles_passed']} cycle(s)) in {elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
