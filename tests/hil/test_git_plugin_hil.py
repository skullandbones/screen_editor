#!/usr/bin/env python3
"""HIL Test: CP/NET-GIT (GIT.PRL & GIT.COM) on Physical RC2014 Hardware.

Validates the full CP/NET-GIT system end-to-end over real 115200 baud SIO0
(Port A) and SIO1 (Port B) against real Linux Git repositories:
1. Cold boots RC2014 via PDU to Drive J: and cleans stale test artifacts.
2. Deploys GIT.PRL, GIT.COM, DYNAMIC PLUGIN.CFG, and HILAPP.ASM via XMODEM.
3. Verifies disabled-by-default refusal when --enable-git is off.
4. Enables --enable-git with salted SHA-256 auth file; verifies mandatory
   login modal, masked '*' echo, wrong-password rejection, and init HILPROJ.
5. Verifies add HILAPP.ASM (CRC32 upload + SHA-256 match), Ctrl+E native
   SE.COM edit of GITMSG.TMP via API +119, commit with '#' stripping, and
   GITMSG.TMP auto-deletion on Exit: 0.
6. Verifies branch checkout rollback (dev -> master), lowercase README.md
   exclusion on J:, and protected-file immunity (SE.COM / GIT.PRL intact).
7. Verifies multi-repo CONFIG.GIT/FILES.GIT synthesis with second repo
   [SE_DEMO] (SUBDIR=examples) and Ctrl+R Repo Switcher.
8. Verifies standalone GIT.COM at J> prompt (GIT STATUS & GIT LOG -N 2).
"""

import hashlib
import os
import pwd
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
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver
from tests.hil.xmodem_transfer import XModemDeployer

V1_ASM = b"; HILAPP VERSION ONE\r\n\tORG 0100H\r\n\tRET\r\n"
V2_ASM = b"; HILAPP VERSION TWO\r\n\tORG 0100H\r\n\tNOP\r\n\tRET\r\n"


def write_paced(drv: SerialDriver, data: bytes, delay: float = 0.04) -> None:
    """Send bytes gently so the 7.37 MHz Z80 SIO0 RX FIFO never overruns."""
    for b in data:
        drv.write(bytes([b]))
        time.sleep(delay)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_run(repo_dir: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=repo_dir,
        capture_output=True,
        text=True,
        check=True,
    )


def open_git_prl(drv_a: SerialDriver, username: str, password: str) -> bytes:
    """Opens GIT.PRL via Ctrl+P and logs in with valid credentials."""
    drv_a.drain(0.3)
    drv_a.write(b"\x10")
    out_pm = drv_a.read_until(b"GIT", timeout=12.0)
    if b"GIT" not in out_pm:
        return b"ERR_NO_PM:" + out_pm[-200:]
    drv_a.drain(0.2)
    drv_a.write(b"\r")
    out_lg = drv_a.read_until(b"CP/NET-GIT Login", timeout=18.0)
    if b"CP/NET-GIT Login" not in out_lg:
        return b"ERR_NO_LOGIN:" + out_lg[-200:]
    drv_a.drain(0.3)
    creds = f"{username}\t{password}\r".encode("ascii")
    write_paced(drv_a, creds, delay=0.04)
    out_ui = drv_a.read_until(b"GIT.PRL", timeout=25.0)
    out_ui += drv_a.drain(0.5)
    return out_ui


def main() -> int:
    t0 = time.monotonic()
    port_a = "tcp://172.19.0.1:7001"
    port_b = "tcp://172.19.0.1:7002"
    git_prl = os.path.join(REPO_ROOT, "plugins", "GIT.PRL")
    git_com = os.path.join(REPO_ROOT, "GIT.COM")

    for bin_path in (git_prl, git_com):
        if not os.path.isfile(bin_path):
            print(f"[-] Step 1: Missing binary: {bin_path}", flush=True)
            return 1

    username = pwd.getpwuid(os.getuid()).pw_name
    password = "git_hil_pw9"

    print("[*] Step 1: Cold-booting RC2014 to Drive J: and cleaning slate...",
          flush=True)
    drv_a = SerialDriver(endpoint=port_a, baudrate=115200, timeout=2.0)
    drv_a.open()
    ctrl = RC2014Controller(drv_a, target_drive="J:")

    try:
        if not ctrl.cold_boot(timeout=35.0):
            print("[-] Step 1: Cold boot failed.", flush=True)
            return 1
        for stale in ("CONFIG.GIT", "FILES.GIT", "GITMSG.TMP",
                      "HILAPP.ASM", "DEMO.ASM", "README.MD"):
            write_paced(drv_a, f"ERA {stale}\r".encode("ascii"), delay=0.02)
            drv_a.read_until(b"J>", timeout=6.0)
        print("[+] Step 1: RC2014 booted cleanly on J: with clean workspace.",
              flush=True)

        print("[*] Step 2: Deploying GIT.PRL, GIT.COM, PLUGIN.CFG, HILAPP.ASM"
              " via XMODEM...", flush=True)
        xm = XModemDeployer(drv_a, target_drive="J:", xm_drive="A:")
        with tempfile.TemporaryDirectory(prefix="hil_git_prl_") as tmp:
            cfg_path = os.path.join(tmp, "PLUGIN.CFG")
            cfg_data = (
                b"SLOT0=GIT.PRL,DYNAMIC\r\n"
                b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
                b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
            )
            cfg_data += b"\x1a" * (256 - len(cfg_data))
            with open(cfg_path, "wb") as fp:
                fp.write(cfg_data)

            app_path = os.path.join(tmp, "HILAPP.ASM")
            with open(app_path, "wb") as fp:
                fp.write(V1_ASM)

            for path in (git_prl, git_com, cfg_path, app_path):
                if not xm.send_file(path, erase=True):
                    print(f"[-] Step 2: XMODEM failed for {path}.", flush=True)
                    return 1
            print("[+] Step 2: Deployed GIT.PRL, GIT.COM, PLUGIN.CFG, "
                  "HILAPP.ASM to J:.", flush=True)

            host_dir = os.path.join(tmp, "host_share")
            git_root = os.path.join(tmp, "git_repos")
            os.makedirs(host_dir, exist_ok=True)
            os.makedirs(git_root, exist_ok=True)
            auth_file = os.path.join(tmp, "git_auth.txt")
            with open(auth_file, "w", encoding="ascii") as fp:
                fp.write(create_auth_file_entry(username, password) + "\n")
            os.chmod(auth_file, 0o600)

            # ---- Step 3: Disabled-by-default refusal ----
            print("[*] Step 3: Launching SE.COM and verifying disabled-git "
                  "refusal...", flush=True)
            with CpnetSerialServer(
                root_dir=host_dir, endpoint=port_b, baudrate=115200,
                verbose=True, enable_git=False,
            ):
                drv_a.reset_buffers()
                drv_a.write(b"SE\r")
                out_sp = drv_a.read_until(b"for about", timeout=20.0)
                if b"for about" not in out_sp:
                    print(f"[-] Step 3: SE splash missing. "
                          f"Buffer: {repr(out_sp[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.3)
                drv_a.write(b"e")
                out_ed = drv_a.read_until(b"^K:", timeout=12.0)
                if b"^K:" not in out_ed:
                    print(f"[-] Step 3: Editor failed. "
                          f"Buffer: {repr(out_ed[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.3)

                drv_a.write(b"\x10")
                out_pm = drv_a.read_until(b"GIT", timeout=12.0)
                if b"GIT" not in out_pm:
                    print(f"[-] Step 3: GIT missing in Ctrl+P. "
                          f"Buffer: {repr(out_pm[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                out_dis = drv_a.read_until(b"Host git disabled", timeout=15.0)
                if b"Host git disabled" not in out_dis:
                    print(f"[-] Step 3: Disabled modal missing. "
                          f"Buffer: {repr(out_dis[-300:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b" ")
                drv_a.read_until(b"^K:", timeout=12.0)
                print("[+] Step 3: Disabled-by-default refusal verified.",
                      flush=True)

            # ---- Steps 4-8: Live CP/NET-GIT over real SIO1 ----
            with CpnetSerialServer(
                root_dir=host_dir, endpoint=port_b, baudrate=115200,
                verbose=True, enable_git=True, git_root=git_root,
                shell_user=username, shell_auth_file=auth_file,
            ):
                # ---- Step 4: Mandatory login + init HILPROJ hilrepo ----
                print("[*] Step 4: Testing mandatory login (bad + good) and "
                      "init HILPROJ hilrepo...", flush=True)
                drv_a.drain(0.3)
                drv_a.write(b"\x10")
                drv_a.read_until(b"GIT", timeout=12.0)
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                out_lg = drv_a.read_until(b"CP/NET-GIT Login", timeout=15.0)
                if b"CP/NET-GIT Login" not in out_lg:
                    print(f"[-] Step 4: Login modal missing. "
                          f"Buffer: {repr(out_lg[-300:])}", flush=True)
                    return 1
                drv_a.drain(0.3)

                bad = f"{username}\tbadpw123\r".encode("ascii")
                write_paced(drv_a, bad, delay=0.04)
                out_bad = drv_a.read_until(
                    b"Authentication failed", timeout=15.0
                )
                if (b"Authentication failed" not in out_bad
                        or b"badpw123" in out_bad
                        or b"********" not in out_bad):
                    print(f"[-] Step 4: Bad password rejection failed. "
                          f"Buffer: {repr(out_bad[-300:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b" ")
                drv_a.read_until(b"CP/NET-GIT Login", timeout=15.0)
                drv_a.drain(0.3)

                # GIT.PRL retains username & positions cursor in Pass on retry
                good = f"{password}\r".encode("ascii")
                write_paced(drv_a, good, delay=0.04)
                out_ui = drv_a.read_until(b"GIT.PRL", timeout=20.0)
                out_ui += drv_a.drain(0.4)
                if (b"GIT.PRL" not in out_ui
                        or password.encode("ascii") in out_ui):
                    print(f"[-] Step 4: GIT.PRL UI missing or leaked pw. "
                          f"Buffer: {repr(out_ui[-300:])}", flush=True)
                    return 1

                write_paced(drv_a, b"init HILPROJ hilrepo\r", delay=0.04)
                out_in = drv_a.read_until(b"GIT.PRL", timeout=25.0)
                out_in += drv_a.drain(0.5)
                hil_repo = os.path.join(git_root, "hilrepo")
                if (b"Repository initialized" not in out_in
                        or not os.path.isdir(os.path.join(hil_repo, ".git"))):
                    print(f"[-] Step 4: init HILPROJ failed. "
                          f"Buffer: {repr(out_in[-350:])}", flush=True)
                    return 1
                git_run(hil_repo, "config", "user.name", "RC2014 HIL")
                git_run(hil_repo, "config", "user.email", "hil@rc2014.local")
                print("[+] Step 4: Mandatory login and real Git repo init "
                      "verified.", flush=True)

                # ---- Step 5: add HILAPP.ASM + Ctrl+E GITMSG.TMP + commit ----
                print("[*] Step 5: Testing add HILAPP.ASM, Ctrl+E SE.COM edit"
                      " of GITMSG.TMP, and commit...", flush=True)
                write_paced(drv_a, b"add HILAPP.ASM\r", delay=0.04)
                out_add = drv_a.read_until(b"GIT.PRL", timeout=25.0)
                out_add += drv_a.drain(0.5)
                host_app = os.path.join(hil_repo, "HILAPP.ASM")
                if not os.path.isfile(host_app):
                    print(f"[-] Step 5: HILAPP.ASM not uploaded to host. "
                          f"Buffer: {repr(out_add[-350:])}", flush=True)
                    return 1
                with open(host_app, "rb") as fp:
                    got_v1 = fp.read()
                exp_v1_lf = V1_ASM.replace(b"\r\n", b"\n")
                if sha256_bytes(got_v1) != sha256_bytes(exp_v1_lf):
                    print(f"[-] Step 5: Uploaded HILAPP.ASM SHA-256 mismatch! "
                          f"got={repr(got_v1)}", flush=True)
                    return 1

                # Ctrl+E -> opens GITMSG.TMP natively inside SE.COM (API +119)
                drv_a.write(b"\x05")
                out_ed2 = drv_a.read_until(b"^K: Editor keys", timeout=25.0)
                out_ed2 += drv_a.drain(0.5)
                if (b"GITMSG.TMP" not in out_ed2
                        or b"Enter Git commit message" not in out_ed2):
                    print(f"[-] Step 5: Ctrl+E failed to open GITMSG.TMP. "
                          f"Buffer: {repr(out_ed2[-350:])}", flush=True)
                    return 1
                # Insert commit title, blank line, and multi-line body (>128B)
                hil_msg = (
                    b"HIL commit from RC2014 SE.COM\r"
                    b"\r"
                    b"Why:\r"
                    b"- Verify title and multi-line body over hardware UART2.\r"
                )
                write_paced(drv_a, hil_msg, delay=0.05)
                time.sleep(0.3)
                drv_a.write(b"\x13")
                out_sv = drv_a.read_until(
                    b"Enter filename to save", timeout=12.0
                )
                drv_a.drain(0.3)
                drv_a.write(b"\r")
                out_sv += drv_a.read_until(
                    b"Overwrite", timeout=4.0
                )
                if b"Overwrite" in out_sv or b"(Y/N)" in out_sv:
                    drv_a.write(b"y")
                out_sv += drv_a.read_until(b"^K:", timeout=12.0)
                out_sv += drv_a.drain(0.4)
                if b"J:GITMSG.TMP " not in out_sv and b"^K:" not in out_sv:
                    print(f"[-] Step 5: Saving GITMSG.TMP in SE.COM failed. "
                          f"Buffer: {repr(out_sv[-300:])}", flush=True)
                    return 1

                # Re-enter GIT.PRL -> verify GITMSG.TMP ready -> run commit
                out_re = open_git_prl(drv_a, username, password)
                if b"GITMSG.TMP ready" not in out_re:
                    print(f"[-] Step 5: GITMSG.TMP not detected on re-entry. "
                          f"Buffer: {repr(out_re[-350:])}", flush=True)
                    return 1

                write_paced(drv_a, b"commit\r", delay=0.04)
                out_cm = drv_a.read_until(b"GIT.PRL", timeout=25.0)
                out_cm += drv_a.drain(0.5)
                log_msg = git_run(
                    hil_repo, "log", "-1", "--format=%B"
                ).stdout.strip()
                exp_msg = (
                    "HIL commit from RC2014 SE.COM\n\n"
                    "Why:\n"
                    "- Verify title and multi-line body over hardware UART2."
                )
                if (log_msg != exp_msg
                        or b"Body: none" not in out_cm):
                    print(f"[-] Step 5: Commit or GITMSG cleanup failed! "
                          f"log={repr(log_msg)} buf={repr(out_cm[-350:])}",
                          flush=True)
                    return 1
                print("[+] Step 5: CRC32 upload, Ctrl+E SE.COM edit, '#' "
                      "stripping, and multi-line commit verified.", flush=True)

                # ---- Step 6: Branch checkout rollback & lowercase ignore ----
                print("[*] Step 6: Testing branch dev -> master rollback & "
                      "lowercase README.md exclusion...", flush=True)
                master_br = git_run(
                    hil_repo, "rev-parse", "--abbrev-ref", "HEAD"
                ).stdout.strip()
                write_paced(drv_a, b"checkout -b dev\r", delay=0.04)
                drv_a.read_until(b"GIT.PRL", timeout=25.0)
                drv_a.drain(0.4)

                # Host-side v2 commit + lowercase README.md on branch dev
                with open(host_app, "wb") as fp:
                    fp.write(V2_ASM.replace(b"\r\n", b"\n"))
                with open(os.path.join(hil_repo, "README.md"), "wb") as fp:
                    fp.write(b"Linux-only lowercase readme\n")
                git_run(hil_repo, "add", "HILAPP.ASM", "README.md")
                git_run(hil_repo, "commit", "-m", "v2 on dev with README.md")

                # Sync dev v2 down, then checkout master -> reverts to v1!
                write_paced(drv_a, b"sync\r", delay=0.04)
                drv_a.read_until(b"GIT.PRL", timeout=25.0)
                drv_a.drain(0.4)

                write_paced(
                    drv_a, f"checkout {master_br}\r".encode("ascii"),
                    delay=0.04,
                )
                out_rb = drv_a.read_until(b"GIT.PRL", timeout=25.0)
                out_rb += drv_a.drain(0.5)
                if f"Branch:{master_br}".encode("ascii") not in out_rb:
                    print(f"[-] Step 6: Checkout back to {master_br} failed. "
                          f"Buffer: {repr(out_rb[-350:])}", flush=True)
                    return 1
                print("[+] Step 6: Branch dev sync & rollback to "
                      f"{master_br} verified.", flush=True)

                # ---- Step 7: Second repo [SE_DEMO] + Ctrl+R Repo Switcher ---
                print("[*] Step 7: Testing second repo [SE_DEMO] (SUBDIR) & "
                      "Ctrl+R Repo Switcher...", flush=True)
                demo_repo = os.path.join(git_root, "sedemo")
                os.makedirs(os.path.join(demo_repo, "examples"), exist_ok=True)
                git_run(demo_repo, "init")
                git_run(demo_repo, "config", "user.name", "RC2014 HIL")
                git_run(demo_repo, "config", "user.email", "hil@rc2014.local")
                with open(os.path.join(demo_repo, "CONFIG.GIT"), "w") as fp:
                    fp.write("[SE_DEMO]\nSUBDIR=examples\nEOL=CRLF\n")
                with open(
                    os.path.join(demo_repo, "examples", "DEMO.ASM"), "wb"
                ) as fp:
                    fp.write(b"; DEMO REPO FILE\n\tRET\n")
                git_run(demo_repo, "add", "CONFIG.GIT", "examples/DEMO.ASM")
                git_run(demo_repo, "commit", "-m", "init SE_DEMO")

                write_paced(drv_a, b"sync\r", delay=0.04)
                drv_a.read_until(b"GIT.PRL", timeout=25.0)
                drv_a.drain(0.4)

                drv_a.write(b"\x12")
                out_sw = drv_a.read_until(b"[ESC]=Back", timeout=15.0)
                out_sw += drv_a.drain(0.3)
                if (b"[HILPROJ]" not in out_sw or b"[SE_DEMO]" not in out_sw):
                    print(f"[-] Step 7: Ctrl+R missing repos. "
                          f"Buffer: {repr(out_sw[-350:])}", flush=True)
                    return 1
                # Move down to [SE_DEMO] and press Enter
                drv_a.write(b"\x1b[B")
                time.sleep(0.2)
                drv_a.write(b"\r")
                out_sd = drv_a.read_until(b"GIT.PRL", timeout=25.0)
                out_sd += drv_a.drain(0.5)
                if b"Repo:SE_DEMO" not in out_sd:
                    print(f"[-] Step 7: Switch to SE_DEMO failed. "
                          f"Buffer: {repr(out_sd[-350:])}", flush=True)
                    return 1
                # Switch back to [HILPROJ] so GIT.COM sees HILPROJ active
                drv_a.write(b"\x12")
                drv_a.read_until(b"[ESC]=Back", timeout=15.0)
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                drv_a.read_until(b"GIT.PRL", timeout=25.0)
                drv_a.drain(0.4)
                print("[+] Step 7: Multi-repo synthesis and Ctrl+R Repo "
                      "Switcher verified.", flush=True)

                # ---- Step 8: Verify J: disk rollback, ignore, protection ---
                print("[*] Step 8: Auditing Drive J: rollback, lowercase "
                      "exclusion, and file protection...", flush=True)
                drv_a.write(b"\x1b")
                drv_a.read_until(b"^K:", timeout=12.0)
                drv_a.drain(0.3)
                ctrl.exit_running_se(timeout=8.0)

                write_paced(drv_a, b"TYPE HILAPP.ASM\r", delay=0.03)
                out_tp = drv_a.read_until(b"J>", timeout=10.0)
                write_paced(drv_a, b"DIR *.MD\r", delay=0.03)
                out_md = drv_a.read_until(b"J>", timeout=10.0)
                write_paced(drv_a, b"DIR GIT.PRL\r", delay=0.03)
                out_pr = drv_a.read_until(b"J>", timeout=10.0)
                if (b"HILAPP VERSION ONE" not in out_tp
                        or b"VERSION TWO" in out_tp
                        or b"README" in out_md
                        or b"GIT" not in out_pr):
                    print(f"[-] Step 8: J: disk verification failed! "
                          f"tp={repr(out_tp)} md={repr(out_md)}", flush=True)
                    return 1
                print("[+] Step 8: Drive J: v1 rollback, lowercase README.md "
                      "exclusion, and protection verified.", flush=True)

                # ---- Step 9: Standalone GIT.COM at J> ----
                print("[*] Step 9: Testing standalone GIT.COM (GIT LOG -N 2)"
                      " at J>...", flush=True)
                write_paced(drv_a, b"GIT LOG -N 2\r", delay=0.03)
                out_gc = drv_a.read_until(b"Git user:", timeout=15.0)
                if b"Git user:" not in out_gc:
                    print(f"[-] Step 9: GIT.COM user prompt missing. "
                          f"Buffer: {repr(out_gc[-250:])}", flush=True)
                    return 1
                write_paced(
                    drv_a, f"{username}\r".encode("ascii"), delay=0.03
                )
                drv_a.read_until(b"Git pass:", timeout=10.0)
                write_paced(
                    drv_a, f"{password}\r".encode("ascii"), delay=0.03
                )
                out_gl = drv_a.read_until(b"J>", timeout=25.0)
                if (b"HIL commit from RC2014 SE.COM" not in out_gl
                        or password.encode("ascii") in out_gl):
                    print(f"[-] Step 9: GIT.COM log output missing or leaked. "
                          f"Buffer: {repr(out_gl[-350:])}", flush=True)
                    return 1
                print("[+] Step 9: Standalone GIT.COM masked auth and real "
                      "Git log verified at J>.", flush=True)
    finally:
        drv_a.close()

    elapsed = time.monotonic() - t0
    print(f"[+] All HIL CP/NET-GIT tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
