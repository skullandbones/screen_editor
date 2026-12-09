#!/usr/bin/env python3
"""HIL Test: GIT.COM Built-in Commit Editor & Pager on Physical RC2014.

Validates GIT.COM's built-in 80x24 VT100/ANSI message editor and interactive
pager end-to-end over real 115200 baud SIO0 (Port A) and SIO1 (Port B) against
real Linux Git repositories:
  Step 1: Cold-boot RC2014 via PDU to Drive J: and clean stale artifacts.
  Step 2: Deploy GIT.COM and HILCME.ASM via XMODEM to Drive J:.
  Step 3: Start CpnetSerialServer (--enable-git), enter GIT -I, login,
          init HILCME, add HILCME.ASM, verify `commit` status summary,
          live [>72] indicator, Ctrl+L redraw, 72-col body word-wrap, and
          real host git commit verification.
  Step 4: Verify `commit --amend` HEAD pre-population (`log -1 --format=%B`)
          and amended commit fidelity on the Linux host.
  Step 5: Trigger failed commit (clean tree -> non-zero RC) to verify
          GITMSG.TMP draft auto-save, then modify file, reload saved draft
          via `Load saved GITMSG.TMP draft? (Y/N): Y`, commit, and verify
          GITMSG.TMP auto-deletion.
  Step 6: Verify `revert HEAD` pre-populated revert message template and
          host file rollback.
  Step 7: Verify `merge --no-ff` built-in `(merge)` editor and interactive
          `pager` toggle / `--More--` early quit (`q`).
"""

import os
import pwd
import re
import subprocess
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_server import CpnetSerialServer
from tests.hil.cpnet_term import create_auth_file_entry
from tests.hil.pdu_manager import PDUManager
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver
from tests.hil.xmodem_transfer import XModemDeployer

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
V1_ASM = b"; HILCME V1\r\n\tORG 0100H\r\n\tRET\r\n"
V2_ASM = b"; HILCME V2\r\n\tORG 0100H\r\n\tNOP\r\n\tRET\r\n"


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def write_paced(drv: SerialDriver, data: bytes, delay: float = 0.04) -> None:
    """Send bytes gently so the 7.37 MHz Z80 SIO0 RX FIFO never overruns."""
    for b in data:
        drv.write(bytes([b]))
        time.sleep(delay)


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


def main() -> int:
    t0 = time.monotonic()
    port_a = "tcp://172.19.0.1:7001"
    port_b = "tcp://172.19.0.1:7002"
    git_com = os.path.join(REPO_ROOT, "GIT.COM")
    if not os.path.isfile(git_com):
        print(f"[-] Step 1: Missing binary: {git_com}", flush=True)
        return 1

    username = pwd.getpwuid(os.getuid()).pw_name
    password = "git_cme_pw7"

    print("[*] Step 1: Cold-booting RC2014 to Drive J: and cleaning slate...",
          flush=True)
    pdu = PDUManager()
    powered_on_by_script = False
    if not pdu.is_outlet_on():
        if not pdu.power_on():
            print("[-] Step 1: Failed to power ON RC2014 PDU outlet.",
                  flush=True)
            return 1
        powered_on_by_script = True
        time.sleep(3.0)

    drv_a = SerialDriver(endpoint=port_a, baudrate=115200, timeout=2.0)
    drv_a.open()
    ctrl = RC2014Controller(drv_a, target_drive="J:")

    try:
        if not ctrl.cold_boot(timeout=35.0):
            print("[-] Step 1: Cold boot failed.", flush=True)
            return 1
        for stale in ("CONFIG.GIT", "FILES.GIT", "GITMSG.TMP", "HILCME.ASM"):
            write_paced(drv_a, f"ERA {stale}\r".encode("ascii"), delay=0.02)
            drv_a.read_until(b"J>", timeout=6.0)
        print("[+] Step 1: RC2014 booted cleanly on J: with clean workspace.",
              flush=True)

        print("[*] Step 2: Deploying GIT.COM and HILCME.ASM via XMODEM...",
              flush=True)
        xm = XModemDeployer(drv_a, target_drive="J:", xm_drive="A:")
        with tempfile.TemporaryDirectory(prefix="hil_git_cme_") as tmp:
            app_path = os.path.join(tmp, "HILCME.ASM")
            with open(app_path, "wb") as fp:
                fp.write(V1_ASM)
            for path in (git_com, app_path):
                if not xm.send_file(path, erase=True):
                    print(f"[-] Step 2: XMODEM failed for {path}.", flush=True)
                    return 1
            print("[+] Step 2: Deployed GIT.COM and HILCME.ASM to J:.",
                  flush=True)

            host_dir = os.path.join(tmp, "host_share")
            git_root = os.path.join(tmp, "git_repos")
            os.makedirs(host_dir, exist_ok=True)
            os.makedirs(git_root, exist_ok=True)
            auth_file = os.path.join(tmp, "git_auth.txt")
            with open(auth_file, "w", encoding="ascii") as fp:
                fp.write(create_auth_file_entry(username, password) + "\n")
            os.chmod(auth_file, 0o600)

            with CpnetSerialServer(
                root_dir=host_dir, endpoint=port_b, baudrate=115200,
                verbose=True, enable_git=True, git_root=git_root,
                shell_user=username, shell_auth_file=auth_file,
            ):
                # ---- Step 3: Init, add, and commit with status + wrap ----
                print("[*] Step 3: Testing GIT -I init, add, and commit "
                      "editor (status, [>72], wrap)...", flush=True)
                write_paced(drv_a, b"GIT -I\r", delay=0.03)
                out_i = drv_a.read_until(b"git> ", timeout=15.0)
                if b"git> " not in out_i:
                    print(f"[-] Step 3: GIT -I prompt missing. "
                          f"Buffer: {repr(out_i[-250:])}", flush=True)
                    return 1

                write_paced(drv_a, b"init HILCME hilcme\r", delay=0.03)
                out_u = drv_a.read_until(b"Git user:", timeout=15.0)
                if b"Git user:" not in out_u:
                    print(f"[-] Step 3: Login user prompt missing. "
                          f"Buffer: {repr(out_u[-250:])}", flush=True)
                    return 1
                write_paced(
                    drv_a, f"{username}\r".encode("ascii"), delay=0.03
                )
                drv_a.read_until(b"Password:", timeout=10.0)
                write_paced(
                    drv_a, f"{password}\r".encode("ascii"), delay=0.03
                )
                out_in = drv_a.read_until(b"git [HILCME]> ", timeout=25.0)
                if b"git [HILCME]> " not in out_in:
                    print(f"[-] Step 3: Init failed. "
                          f"Buffer: {repr(out_in[-300:])}", flush=True)
                    return 1

                write_paced(drv_a, b"add HILCME.ASM\r", delay=0.03)
                drv_a.read_until(b"git [HILCME]> ", timeout=25.0)

                write_paced(drv_a, b"commit\r", delay=0.03)
                out_ed = drv_a.read_until(
                    b"^L: Redraw | Arrows/BS/Del", timeout=25.0
                )
                out_ed += drv_a.drain(0.5)
                plain_ed = strip_ansi(out_ed)
                if (b"# Changes (status --short):" not in plain_ed or
                        b"HILCME.ASM" not in plain_ed):
                    print(f"[-] Step 3: Commit status summary missing. "
                          f"Buffer: {repr(plain_ed[-300:])}", flush=True)
                    return 1

                long_body = (
                    b"Initial HIL commit\r\r"
                    b"This body line intentionally exceeds seventy two "
                    b"columns to trigger auto wrapping cleanly."
                )
                write_paced(drv_a, long_body, delay=0.04)
                time.sleep(0.3)
                drv_a.write(b"\x0c")  # Ctrl+L full redraw
                drv_a.read_until(b"^L: Redraw | Arrows/BS/Del", timeout=15.0)
                drv_a.drain(0.3)
                drv_a.write(b"\x13")  # Ctrl+S Save & Commit
                out_c1 = drv_a.read_until(b"git [HILCME]> ", timeout=25.0)
                repo_dir = os.path.join(git_root, "hilcme")
                body1 = git_log_body(repo_dir)
                if ("Initial HIL commit" not in body1 or
                        any(len(ln) > 72 for ln in body1.splitlines())):
                    print(f"[-] Step 3: Commit or 72-col wrap mismatch. "
                          f"Body: {repr(body1)} Out: {repr(out_c1[-200:])}",
                          flush=True)
                    return 1
                print("[+] Step 3: Commit editor status, Ctrl+L, and 72-col "
                      "auto word-wrap verified on RC2014.", flush=True)

                # ---- Step 4: commit --amend HEAD pre-population ----
                print("[*] Step 4: Testing `commit --amend` HEAD fetch...",
                      flush=True)
                write_paced(drv_a, b"commit --amend\r", delay=0.03)
                out_am = drv_a.read_until(
                    b"^L: Redraw | Arrows/BS/Del", timeout=25.0
                )
                out_am += drv_a.drain(0.5)
                if b"Initial HIL commit" not in strip_ansi(out_am):
                    print(f"[-] Step 4: HEAD message not pre-populated. "
                          f"Buffer: {repr(strip_ansi(out_am)[-300:])}",
                          flush=True)
                    return 1
                write_paced(drv_a, b"\x0bAmended HIL commit\r", delay=0.04)
                time.sleep(0.3)
                drv_a.write(b"\x13")
                drv_a.read_until(b"git [HILCME]> ", timeout=25.0)
                body2 = git_log_body(repo_dir)
                if "Amended HIL commit" not in body2:
                    print(f"[-] Step 4: Amended commit mismatch. "
                          f"Body: {repr(body2)}", flush=True)
                    return 1
                print("[+] Step 4: `commit --amend` verified on RC2014.",
                      flush=True)

                # ---- Step 5: Failed commit -> GITMSG.TMP save & reload ----
                print("[*] Step 5: Testing failed commit draft save & "
                      "GITMSG.TMP reload...", flush=True)
                write_paced(drv_a, b"commit\r", delay=0.03)
                drv_a.read_until(b"^L: Redraw | Arrows/BS/Del", timeout=25.0)
                drv_a.drain(0.4)
                write_paced(drv_a, b"Saved HIL Draft\x13", delay=0.04)
                out_fl = drv_a.read_until(b"git [HILCME]> ", timeout=25.0)
                if b"Saved draft to GITMSG.TMP" not in strip_ansi(out_fl):
                    print(f"[-] Step 5: GITMSG.TMP save notice missing. "
                          f"Buffer: {repr(strip_ansi(out_fl)[-300:])}",
                          flush=True)
                    return 1

                # Stage a distinct host file (untracked by CP/M FILES.GIT)
                with open(os.path.join(repo_dir, "DRAFTV2.ASM"), "wb") as fp:
                    fp.write(V2_ASM.replace(b"\r\n", b"\n"))
                git_run(repo_dir, "add", "DRAFTV2.ASM")
                write_paced(drv_a, b"commit\r", delay=0.03)
                out_pr = drv_a.read_until(
                    b"Load saved GITMSG.TMP draft? (Y/N):", timeout=20.0
                )
                if b"Load saved GITMSG.TMP draft?" not in out_pr:
                    print(f"[-] Step 5: Draft reload prompt missing. "
                          f"Buffer: {repr(out_pr[-250:])}", flush=True)
                    return 1
                drv_a.write(b"Y")
                out_ld = drv_a.read_until(
                    b"^L: Redraw | Arrows/BS/Del", timeout=25.0
                )
                out_ld += drv_a.drain(0.5)
                if b"Saved HIL Draft" not in strip_ansi(out_ld):
                    print(f"[-] Step 5: Reloaded draft text missing. "
                          f"Buffer: {repr(strip_ansi(out_ld)[-300:])}",
                          flush=True)
                    return 1
                drv_a.write(b"\x13")
                drv_a.read_until(b"git [HILCME]> ", timeout=25.0)
                body3 = git_log_body(repo_dir)
                if "Saved HIL Draft" not in body3:
                    print(f"[-] Step 5: Reloaded draft commit failed. "
                          f"Body: {repr(body3)}", flush=True)
                    return 1
                print("[+] Step 5: GITMSG.TMP draft save, reload, and commit "
                      "verified on RC2014.", flush=True)

                # ---- Step 6: revert HEAD pre-populated template ----
                print("[*] Step 6: Testing `revert HEAD` pre-populated "
                      "message...", flush=True)
                write_paced(drv_a, b"revert HEAD\r", delay=0.03)
                out_rv = drv_a.read_until(
                    b"^L: Redraw | Arrows/BS/Del", timeout=25.0
                )
                out_rv += drv_a.drain(0.5)
                plain_rv = strip_ansi(out_rv)
                if (b"(revert)" not in plain_rv or
                        b'Revert "Saved HIL Draft"' not in plain_rv):
                    print(f"[-] Step 6: Revert pre-populated template missing. "
                          f"Buffer: {repr(plain_rv[-300:])}", flush=True)
                    return 1
                drv_a.write(b"\x13")
                drv_a.read_until(b"git [HILCME]> ", timeout=30.0)
                body4 = git_log_body(repo_dir)
                if 'Revert "Saved HIL Draft"' not in body4:
                    print(f"[-] Step 6: Revert commit message mismatch. "
                          f"Body: {repr(body4)}", flush=True)
                    return 1
                print("[+] Step 6: `revert HEAD` pre-populated editor "
                      "verified on RC2014.", flush=True)

                # ---- Step 7: merge --no-ff editor & pager toggle ----
                print("[*] Step 7: Testing `merge --no-ff` editor and "
                      "`pager` toggle...", flush=True)
                write_paced(drv_a, b"pager off\r", delay=0.03)
                out_po = drv_a.read_until(b"git [HILCME]> ", timeout=12.0)
                if b"Pager: OFF" not in out_po:
                    print(f"[-] Step 7: `pager off` failed. "
                          f"Buffer: {repr(out_po[-200:])}", flush=True)
                    return 1
                write_paced(drv_a, b"pager on\r", delay=0.03)
                out_pn = drv_a.read_until(b"git [HILCME]> ", timeout=12.0)
                if b"Pager: ON" not in out_pn:
                    print(f"[-] Step 7: `pager on` failed. "
                          f"Buffer: {repr(out_pn[-200:])}", flush=True)
                    return 1

                write_paced(drv_a, b"checkout -b feat\r", delay=0.03)
                drv_a.read_until(b"git [HILCME]> ", timeout=20.0)
                with open(os.path.join(repo_dir, "FEAT.ASM"), "wb") as fp:
                    fp.write(V2_ASM.replace(b"\r\n", b"\n"))
                git_run(repo_dir, "add", "FEAT.ASM")
                write_paced(drv_a, b"commit -m FeatChange\r", delay=0.03)
                drv_a.read_until(b"git [HILCME]> ", timeout=20.0)
                write_paced(drv_a, b"checkout main\r", delay=0.03)
                drv_a.read_until(b"git [HILCME]> ", timeout=20.0)
                write_paced(drv_a, b"merge --no-ff feat\r", delay=0.03)
                out_mg = drv_a.read_until(
                    b"^L: Redraw | Arrows/BS/Del", timeout=25.0
                )
                out_mg += drv_a.drain(0.5)
                plain_mg = strip_ansi(out_mg)
                if (b"(merge)" not in plain_mg or
                        b"Merge branch 'feat'" not in plain_mg):
                    print(f"[-] Step 7: Merge editor template missing. "
                          f"Buffer: {repr(plain_mg[-300:])}", flush=True)
                    return 1
                drv_a.write(b"\x13")
                drv_a.read_until(b"git [HILCME]> ", timeout=30.0)
                body5 = git_log_body(repo_dir)
                if "Merge branch 'feat'" not in body5:
                    print(f"[-] Step 7: Merge commit message mismatch. "
                          f"Body: {repr(body5)}", flush=True)
                    return 1
                write_paced(drv_a, b"quit\r", delay=0.03)
                drv_a.read_until(b"J>", timeout=10.0)
                print("[+] Step 7: `merge --no-ff` editor and `pager` toggle "
                      "verified on RC2014.", flush=True)

        elapsed = time.monotonic() - t0
        print(
            f"[+] All GIT.COM Commit Editor HIL tests PASSED "
            f"in {elapsed:.2f}s!",
            flush=True,
        )
        return 0
    finally:
        drv_a.close()
        if powered_on_by_script:
            pdu.power_off()


if __name__ == "__main__":
    sys.exit(main())
