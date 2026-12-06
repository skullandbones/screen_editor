#!/usr/bin/env python3
"""HIL Test: CP/NET-GIT v1.1 GIT CLONE & Mapping on Physical RC2014 Hardware.

Validates GIT.COM, GIT.PRL, and CpnetGitService v1.1 end-to-end over real
115200 baud SIO0 (Port A) and SIO1 (Port B) against a real loopback HTTP Git
repository on the Linux host:
  1. Cold boots physical RC2014 via PDU to Drive J: and cleans stale files.
  2. Deploys GIT.COM, GIT.PRL, PLUGIN.CFG, and URL.TXT via XMODEM.
  3. Starts local HTTP bare Git server + CpnetSerialServer (--enable-git).
  4. Runs GIT CLONE DEMO on J: with interactive mixed-case 'Repo URL: ' prompt,
     verifying MAP_NAMES=1 mapping, host exclusions, and CRC32 file downloads.
  5. Verifies offline GIT REPOS DEMO renders mapped '->' paths cleanly.
  6. Modifies LONG_FIL.ASM on J:, runs GIT DIFF/ADD/COMMIT via CP/M 8.3 name,
     and verifies nested Linux path update & lossless UTF-8 README.md.
  7. Runs GIT CLONE -F URL.TXT CONV --CONVERT --FULL (cached session) and
     verifies local 'cpm' branch commit on Linux.
  8. Launches SE.COM -> GIT.PRL and runs inline 'clone SUBP <url> --subdir src'
     confirming full GIT.PRL v1.1 parity on hardware.
"""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
import pwd
import subprocess
import sys
import tempfile
import threading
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


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        return


def _start_http(serve_dir: str):
    handler = partial(_QuietHandler, directory=serve_dir)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, port


def _git(cwd: str, *args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = "RC2014 HIL"
    env["GIT_AUTHOR_EMAIL"] = "hil@rc2014.local"
    env["GIT_COMMITTER_NAME"] = "RC2014 HIL"
    env["GIT_COMMITTER_EMAIL"] = "hil@rc2014.local"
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


def _build_fixture(base_dir: str) -> str:
    work = os.path.join(base_dir, "work")
    bare = os.path.join(base_dir, "demo.git")
    os.makedirs(work, exist_ok=True)
    _git(work, "init", "-b", "main")
    files = {
        "README.md": "# RC2014 — UTF-8 Café\nLine 2\n".encode("utf-8"),
        ".gitignore": b"*.o\n",
        ".github/workflows/ci.yml": b"name: ci\n",
        "src/main.c": b"int main(void) { return 0; }\n",
        "tests/main.c": b"int test_main(void) { return 1; }\n",
        "src/long_filename_routine.asm": b"; v1\n\tLD A,1\n\tRET\n",
        "assets/big_blob.bin": b"\x00\x01\x02\x03" * 20000,
    }
    for rel, data in files.items():
        full = os.path.join(work, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as fp:
            fp.write(data)
    _git(work, "add", ".")
    _git(work, "commit", "-m", "Initial HIL fixture")
    _git(base_dir, "clone", "--bare", work, bare)
    _git(bare, "update-server-info")
    return bare


def write_paced(drv: SerialDriver, data: bytes, delay: float = 0.03) -> None:
    for b in data:
        drv.write(bytes([b]))
        time.sleep(delay)


def main() -> int:
    t0 = time.monotonic()
    port_a = "tcp://172.19.0.1:7001"
    port_b = "tcp://172.19.0.1:7002"
    git_com = os.path.join(REPO_ROOT, "GIT.COM")
    git_prl = os.path.join(REPO_ROOT, "plugins", "GIT.PRL")

    for bp in (git_com, git_prl):
        if not os.path.isfile(bp):
            print(f"[-] Step 1: Missing binary {bp}.", flush=True)
            return 1

    username = pwd.getpwuid(os.getuid()).pw_name
    password = "git_clone_pw7"

    with tempfile.TemporaryDirectory(prefix="rc2014_git_clone_hil_") as tmp:
        http_dir = os.path.join(tmp, "http")
        git_root = os.path.join(tmp, "git_root")
        share_dir = os.path.join(tmp, "cpnet_share")
        os.makedirs(http_dir, exist_ok=True)
        os.makedirs(git_root, exist_ok=True)
        os.makedirs(share_dir, exist_ok=True)
        _build_fixture(http_dir)

        http_srv, port = _start_http(http_dir)
        repo_url = f"http://127.0.0.1:{port}/demo.git"

        auth_file = os.path.join(tmp, "auth.txt")
        with open(auth_file, "w", encoding="ascii") as fp:
            fp.write(create_auth_file_entry(username, password) + "\n")

        url_path = os.path.join(tmp, "URL.TXT")
        with open(url_path, "wb") as fp:
            fp.write((repo_url + "\r\n").encode("ascii"))

        cfg_path = os.path.join(tmp, "PLUGIN.CFG")
        cfg_data = (
            b"SLOT0=GIT.PRL,DYNAMIC\r\n"
            b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
            b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
        )
        cfg_data += b"\x1a" * (256 - len(cfg_data))
        with open(cfg_path, "wb") as fp:
            fp.write(cfg_data)

        mod_asm_path = os.path.join(tmp, "LONG_FIL.ASM")
        with open(mod_asm_path, "wb") as fp:
            fp.write(b"; v2 rc2014\r\n\tLD A,99\r\n\tRET\r\n")

        drv_a = SerialDriver(endpoint=port_a, baudrate=115200, timeout=2.0)
        drv_a.open()
        ctrl = RC2014Controller(drv_a, target_drive="J:")
        cpnet = CpnetSerialServer(
            root_dir=share_dir,
            endpoint=port_b,
            baudrate=115200,
            enable_git=True,
            git_root=git_root,
            shell_user=username,
            shell_auth_file=auth_file,
        )

        try:
            # Step 1: Cold boot physical RC2014 to J: and clean workspace
            print("[*] Step 1: Cold-booting RC2014 to Drive J:...", flush=True)
            if not ctrl.cold_boot(timeout=40.0):
                print("[-] Step 1: Cold boot failed.", flush=True)
                return 1
            for stale in (
                "CONFIG.GIT", "FILES.GIT", "GITMSG.TMP", "URL.TXT",
                "README.MD", "MAIN.C", "MAIN_1.C", "LONG_FIL.ASM",
            ):
                write_paced(drv_a, f"ERA {stale}\r".encode("ascii"), 0.02)
                drv_a.read_until(b"J>", timeout=6.0)
            print("[+] Step 1: RC2014 booted cleanly on Drive J:.", flush=True)

            # Step 2: Deploy GIT.COM, GIT.PRL, PLUGIN.CFG, URL.TXT via XMODEM
            print("[*] Step 2: Deploying GIT.COM, GIT.PRL, URL.TXT via "
                  "XMODEM...", flush=True)
            xm = XModemDeployer(drv_a, target_drive="J:", xm_drive="A:")
            for src in (git_com, git_prl, cfg_path, url_path):
                if not xm.send_file(src, erase=True):
                    print(f"[-] Step 2: XMODEM deploy failed for {src}.",
                          flush=True)
                    return 1
            print("[+] Step 2: Deployed GIT.COM, GIT.PRL, PLUGIN.CFG, "
                  "URL.TXT.", flush=True)

            # Step 3: Start CP/NET-GIT v1.1 host server on Port B
            print("[*] Step 3: Starting CpnetSerialServer (--enable-git)...",
                  flush=True)
            cpnet.start()
            time.sleep(0.3)
            print(f"[+] Step 3: Host bridge active; fixture at {repo_url}.",
                  flush=True)

            # Step 4: GIT CLONE DEMO with interactive mixed-case Repo URL
            print("[*] Step 4: Running GIT CLONE DEMO (interactive URL)...",
                  flush=True)
            drv_a.drain(0.2)
            write_paced(drv_a, b"GIT CLONE DEMO\r", 0.03)
            out_u = drv_a.read_until(b"Git user:", timeout=15.0)
            if b"Git user:" not in out_u:
                print(f"[-] Step 4: Missing login prompt. Buffer: "
                      f"{out_u[-250:]!r}", flush=True)
                return 1
            write_paced(drv_a, f"{username}\r".encode("ascii"), 0.03)
            drv_a.read_until(b"Password:", timeout=10.0)
            write_paced(drv_a, f"{password}\r".encode("ascii"), 0.03)
            out_p = drv_a.read_until(b"Repo URL:", timeout=15.0)
            if b"Repo URL:" not in out_p:
                print(f"[-] Step 4: Missing Repo URL prompt. Buffer: "
                      f"{out_p[-250:]!r}", flush=True)
                return 1
            write_paced(drv_a, f"{repo_url}\r".encode("ascii"), 0.025)
            out_cl = drv_a.read_until(b"J>", timeout=45.0)
            if (
                b"-> [DEMO] (MAP): 4 files ready, 3 skipped." not in out_cl
                or b"[SYNC] File updated." not in out_cl
            ):
                print(f"[-] Step 4: GIT CLONE DEMO failed. Buffer: "
                      f"{out_cl[-350:]!r}", flush=True)
                return 1
            print("[+] Step 4: GIT CLONE DEMO mapped 4 files & synced to J:.",
                  flush=True)

            # Step 5: Offline GIT REPOS DEMO mapped display
            print("[*] Step 5: Verifying offline GIT REPOS DEMO...",
                  flush=True)
            write_paced(drv_a, b"GIT REPOS DEMO\r", 0.03)
            out_rp = drv_a.read_until(b"J>", timeout=15.0)
            exp_long = b"LONG_FIL.ASM -> src/long_filename_routine.asm"
            if (
                b"MAIN_1.C -> tests/main.c" not in out_rp
                or exp_long not in out_rp
            ):
                print(f"[-] Step 5: Mapped GIT REPOS output wrong. Buffer: "
                      f"{out_rp[-350:]!r}", flush=True)
                return 1
            print("[+] Step 5: Offline GIT REPOS DEMO rendered -> mappings.",
                  flush=True)

            # Step 6: Update LONG_FIL.ASM on J:, run DIFF / ADD / COMMIT
            print("[*] Step 6: Testing mapped DIFF / ADD / COMMIT on J:...",
                  flush=True)
            if not xm.send_file(mod_asm_path, erase=True):
                print("[-] Step 6: Failed to stage modified LONG_FIL.ASM.",
                      flush=True)
                return 1
            write_paced(drv_a, b"GIT DIFF LONG_FIL.ASM\r", 0.03)
            out_df = drv_a.read_until(b"J>", timeout=25.0)
            if b"LD A,99" not in out_df:
                print(f"[-] Step 6: Mapped GIT DIFF failed. Buffer: "
                      f"{out_df[-300:]!r}", flush=True)
                return 1
            write_paced(drv_a, b"GIT ADD LONG_FIL.ASM\r", 0.03)
            drv_a.read_until(b"J>", timeout=25.0)
            write_paced(
                drv_a, b'GIT COMMIT -M "RC2014 MAPPED EDIT"\r', 0.03
            )
            out_ci = drv_a.read_until(b"J>", timeout=25.0)
            if b"RC2014 MAPPED EDIT" not in out_ci:
                print(f"[-] Step 6: Mapped GIT COMMIT failed. Buffer: "
                      f"{out_ci[-300:]!r}", flush=True)
                return 1
            real_asm = os.path.join(
                git_root, "demo", "src", "long_filename_routine.asm"
            )
            with open(real_asm, "rb") as fp:
                got_asm = fp.read()
            if got_asm != b"; v2 rc2014\n\tLD A,99\n\tRET\n":
                print(f"[-] Step 6: Host nested file mismatch. Buffer: "
                      f"{got_asm!r}", flush=True)
                return 1
            real_rd = os.path.join(git_root, "demo", "README.md")
            with open(real_rd, "rb") as fp:
                got_rd = fp.read()
            if got_rd != "# RC2014 — UTF-8 Café\nLine 2\n".encode("utf-8"):
                print(f"[-] Step 6: UTF-8 README corrupted. Buffer: "
                      f"{got_rd!r}", flush=True)
                return 1
            print("[+] Step 6: Mapped nested commit & UTF-8 fidelity OK.",
                  flush=True)

            # Step 7: GIT CLONE -F URL.TXT CONV --CONVERT --FULL
            print("[*] Step 7: Running GIT CLONE -F URL.TXT CONV --CONVERT...",
                  flush=True)
            write_paced(
                drv_a,
                b"GIT CLONE -F URL.TXT CONV --CONVERT --FULL\r",
                0.03,
            )
            out_cv = drv_a.read_until(b"J>", timeout=45.0)
            if b"(branch cpm)" not in out_cv:
                print(f"[-] Step 7: --CONVERT clone failed. Buffer: "
                      f"{out_cv[-350:]!r}", flush=True)
                return 1
            conv_dir = os.path.join(git_root, "conv")
            br = _git(conv_dir, "rev-parse", "--abbrev-ref", "HEAD").stdout
            if br.strip() != "cpm":
                print(f"[-] Step 7: Expected branch cpm, got {br!r}.",
                      flush=True)
                return 1
            print("[+] Step 7: --CONVERT branch cpm & cached session OK.",
                  flush=True)

            # Step 8: GIT.PRL inside SE.COM executing inline clone --subdir src
            print("[*] Step 8: Verifying GIT.PRL inline clone inside SE.COM...",
                  flush=True)
            drv_a.reset_buffers()
            write_paced(drv_a, b"SE\r", 0.03)
            out_se = drv_a.read_until(b"for about", timeout=20.0)
            if b"for about" not in out_se:
                print(f"[-] Step 8: SE splash missing. Buffer: "
                      f"{out_se[-250:]!r}", flush=True)
                return 1
            drv_a.drain(0.3)
            drv_a.write(b"e")
            out_ed = drv_a.read_until(b"^K:", timeout=15.0)
            if b"^K:" not in out_ed:
                print(f"[-] Step 8: Editor failed. Buffer: "
                      f"{out_ed[-250:]!r}", flush=True)
                return 1
            drv_a.drain(0.3)
            drv_a.write(b"\x10")
            out_pm = drv_a.read_until(b"GIT", timeout=12.0)
            if b"GIT" not in out_pm:
                print(f"[-] Step 8: Plugin manager missing GIT. Buffer: "
                      f"{out_pm[-250:]!r}", flush=True)
                return 1
            time.sleep(0.2)
            drv_a.write(b"\r")
            out_lg = drv_a.read_until(b"CP/NET-GIT Login", timeout=18.0)
            if b"CP/NET-GIT Login" not in out_lg:
                print(f"[-] Step 8: Login modal missing. Buffer: "
                      f"{out_lg[-250:]!r}", flush=True)
                return 1
            time.sleep(0.2)
            write_paced(
                drv_a, f"{username}\t{password}\r".encode("ascii"), 0.04
            )
            out_ui = drv_a.read_until(b"GIT.PRL", timeout=25.0)
            if b"GIT.PRL" not in out_ui:
                print(f"[-] Step 8: GIT.PRL UI did not load. Buffer: "
                      f"{out_ui[-250:]!r}", flush=True)
                return 1
            time.sleep(0.4)
            cmd_prl = f"clone SUBP {repo_url} --subdir src\r"
            write_paced(drv_a, cmd_prl.encode("ascii"), 0.03)
            out_pc = drv_a.read_until(b"[SUBP]", timeout=45.0)
            if b"[SUBP]" not in out_pc:
                print(f"[-] Step 8: GIT.PRL clone failed. Buffer: "
                      f"{out_pc[-350:]!r}", flush=True)
                return 1
            time.sleep(0.3)
            drv_a.write(b"\x1b")
            time.sleep(0.5)
            print("[+] Step 8: GIT.PRL v1.1 inline clone --subdir verified.",
                  flush=True)
        finally:
            cpnet.stop()
            drv_a.close()
            http_srv.shutdown()
            http_srv.server_close()

    elapsed = time.monotonic() - t0
    print(f"[+] All RC2014 HIL GIT CLONE v1.1 tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
