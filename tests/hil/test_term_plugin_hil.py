#!/usr/bin/env python3
"""HIL Test: Authenticated Remote BASH Terminal (TERM.PRL) on Physical RC2014.

Validates TERM.PRL end-to-end inside SE.COM on physical RC2014 hardware over
real 115200 baud SIO0 (Port A) + SIO1 (Port B) against a real Linux BASH PTY:
1. Cold boots RC2014 via PDU and reaches Drive J:.
2. Deploys TERM.PRL and DYNAMIC PLUGIN.CFG to Drive J: via XMODEM.
3. Verifies disabled-by-default refusal when --enable-shell is off.
4. Enables CP/NET-TERM with salted SHA-256 auth file; verifies Tier 2 Login
   modal, masked '*' password echo, and wrong-password rejection (no leak).
5. Authenticates real non-root Linux user, opens interactive BASH PTY, runs
   live Linux commands (echo, uname -s), and verifies multi-chunk MORE_DATA
   burst rendering over 115200 baud SIO1.
6. Verifies Ctrl+] local escape menu ([R] TERM_RESIZE -> stty size 24 80,
   [Q] TERM_CLOSE clean disconnect and return to SE.COM editor status bar).
7. Stops host server and verifies graceful unreachable timeout modal.
"""

import os
import pwd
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


def write_paced(drv: SerialDriver, data: bytes, delay: float = 0.035) -> None:
    """Send bytes gently so the 7.37 MHz Z80 SIO0 RX FIFO never overruns."""
    for b in data:
        drv.write(bytes([b]))
        time.sleep(delay)


def main() -> int:
    t0 = time.monotonic()
    port_a = "tcp://172.19.0.1:7001"
    port_b = "tcp://172.19.0.1:7002"
    term_prl = os.path.join(REPO_ROOT, "plugins", "TERM.PRL")

    if not os.path.isfile(term_prl):
        print(f"[-] Step 1: Missing plugin binary: {term_prl}", flush=True)
        return 1

    username = pwd.getpwuid(os.getuid()).pw_name
    password = "hil_pass_42"

    print("[*] Step 1: Connecting to RC2014 Port A and cold-booting...",
          flush=True)
    drv_a = SerialDriver(endpoint=port_a, baudrate=115200, timeout=2.0)
    drv_a.open()
    ctrl = RC2014Controller(drv_a, target_drive="J:")

    try:
        if not ctrl.cold_boot(timeout=35.0):
            print("[-] Step 1: Cold boot failed.", flush=True)
            return 1
        print("[+] Step 1: RC2014 booted cleanly to Drive J:.", flush=True)

        print("[*] Step 2: Deploying TERM.PRL and DYNAMIC PLUGIN.CFG to J:...",
              flush=True)
        xm = XModemDeployer(drv_a, target_drive="J:", xm_drive="A:")
        if not xm.send_file(term_prl, erase=True):
            print("[-] Step 2: Failed deploying TERM.PRL.", flush=True)
            return 1

        with tempfile.TemporaryDirectory(prefix="hil_term_prl_") as tmp:
            cfg_path = os.path.join(tmp, "PLUGIN.CFG")
            cfg_data = (
                b"SLOT0=TERM.PRL,DYNAMIC\r\n"
                b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
                b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
            )
            cfg_data += b"\x1a" * (256 - len(cfg_data))
            with open(cfg_path, "wb") as fp:
                fp.write(cfg_data)
            if not xm.send_file(cfg_path, erase=True):
                print("[-] Step 2: Failed deploying PLUGIN.CFG.", flush=True)
                return 1
            print("[+] Step 2: TERM.PRL and PLUGIN.CFG deployed to J:.",
                  flush=True)

            host_dir = os.path.join(tmp, "host_share")
            os.makedirs(host_dir, exist_ok=True)
            auth_file = os.path.join(tmp, "term_auth.txt")
            with open(auth_file, "w", encoding="ascii") as fp:
                fp.write(create_auth_file_entry(username, password) + "\n")
            os.chmod(auth_file, 0o600)

            # Step 3: Default disabled-shell refusal
            print("[*] Step 3: Launching SE.COM and verifying disabled-shell "
                  "refusal...", flush=True)
            with CpnetSerialServer(
                root_dir=host_dir, endpoint=port_b, baudrate=115200,
                verbose=True, enable_shell=False,
            ):
                drv_a.reset_buffers()
                drv_a.write(b"SE\r")
                out_sp = drv_a.read_until(b"for about", timeout=20.0)
                if b"for about" not in out_sp:
                    print(f"[-] Step 3: Splash missing. "
                          f"Buffer: {repr(out_sp[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.3)
                drv_a.write(b"e")
                out_ed = drv_a.read_until(b"^K:", timeout=12.0)
                if b"^K:" not in out_ed:
                    print(f"[-] Step 3: Editor did not open. "
                          f"Buffer: {repr(out_ed[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.3)

                drv_a.write(b"\x10")
                out_pm = drv_a.read_until(b"TERM", timeout=12.0)
                if b"TERM" not in out_pm:
                    print(f"[-] Step 3: TERM missing in Ctrl+P. "
                          f"Buffer: {repr(out_pm[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                out_dis = drv_a.read_until(b"Host shell disabled", timeout=15.0)
                if b"Host shell disabled" not in out_dis:
                    print(f"[-] Step 3: Disabled modal missing. "
                          f"Buffer: {repr(out_dis[-300:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b" ")
                drv_a.read_until(b"^K:", timeout=12.0)
                print("[+] Step 3: Disabled-by-default modal verified on "
                      "physical RC2014.", flush=True)

            # Steps 4-6: Live authenticated BASH PTY over SIO1
            with CpnetSerialServer(
                root_dir=host_dir, endpoint=port_b, baudrate=115200,
                verbose=True, enable_shell=True, shell_user=username,
                shell_auth_file=auth_file,
            ):
                print("[*] Step 4: Testing Login modal, masked echo, and wrong "
                      "password rejection...", flush=True)
                drv_a.drain(0.3)
                drv_a.write(b"\x10")
                drv_a.read_until(b"TERM", timeout=12.0)
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                out_lg = drv_a.read_until(
                    b"Remote BASH Shell Login", timeout=15.0
                )
                if b"Remote BASH Shell Login" not in out_lg:
                    print(f"[-] Step 4: Login modal missing. "
                          f"Buffer: {repr(out_lg[-300:])}", flush=True)
                    return 1
                drv_a.drain(0.3)

                bad_creds = f"{username}\twrongpass\r".encode("ascii")
                write_paced(drv_a, bad_creds, delay=0.04)
                out_bad = drv_a.read_until(
                    b"Authentication failed", timeout=15.0
                )
                if b"Authentication failed" not in out_bad:
                    print(f"[-] Step 4: Auth failure modal missing. "
                          f"Buffer: {repr(out_bad[-300:])}", flush=True)
                    return 1
                if b"wrongpass" in out_bad:
                    print(f"[-] Step 4: Plaintext password echoed! "
                          f"Buffer: {repr(out_bad[-300:])}", flush=True)
                    return 1
                if b"*********" not in out_bad:
                    print(f"[-] Step 4: Masked '*' echo missing. "
                          f"Buffer: {repr(out_bad[-300:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b" ")
                out_retry = drv_a.read_until(
                    b"Remote BASH Shell Login", timeout=15.0
                )
                if b"Remote BASH Shell Login" not in out_retry:
                    print(f"[-] Step 4: Login retry modal missing. "
                          f"Buffer: {repr(out_retry[-300:])}", flush=True)
                    return 1
                print("[+] Step 4: Wrong password rejected with masked '*' "
                      "echo (zero leak).", flush=True)

                print("[*] Step 5: Authenticating real Linux BASH PTY and "
                      "running live commands...", flush=True)
                drv_a.drain(0.3)
                good_creds = f"{username}\t{password}\r".encode("ascii")
                write_paced(drv_a, good_creds, delay=0.04)
                out_login = drv_a.read_until(b"$", timeout=15.0)
                if password.encode("ascii") in out_login:
                    print(f"[-] Step 5: Plaintext password leaked! "
                          f"Buffer: {repr(out_login[-300:])}", flush=True)
                    return 1
                drv_a.drain(0.5)

                write_paced(
                    drv_a, b"echo RC2014_HIL_TERM_OK; uname -s\r", delay=0.03
                )
                out_cmd = drv_a.read_until(b"Linux", timeout=15.0)
                if (b"RC2014_HIL_TERM_OK" not in out_cmd
                        or b"Linux" not in out_cmd):
                    print(f"[-] Step 5: Live BASH command output missing. "
                          f"Buffer: {repr(out_cmd[-400:])}", flush=True)
                    return 1
                drv_a.drain(0.4)

                # Multi-chunk MORE_DATA burst (>112B) over 115200 baud SIO1
                write_paced(
                    drv_a,
                    b"seq 1 25 | tr '\\n' ' '; echo BURST_HIL_END\r",
                    delay=0.03,
                )
                out_bst = drv_a.read_until(b"\r\n", timeout=4.0)
                out_bst += drv_a.read_until(b"BURST_HIL_END\r\n", timeout=15.0)
                if (b"24 25 " not in out_bst
                        or b"BURST_HIL_END\r\n" not in out_bst):
                    print(f"[-] Step 5: Multi-chunk burst incomplete. "
                          f"Buffer: {repr(out_bst[-400:])}", flush=True)
                    return 1
                print("[+] Step 5: Live Linux BASH PTY & MORE_DATA burst "
                      "verified over SIO1.", flush=True)

                print("[*] Step 6: Testing Ctrl+] escape menu ([R] resize, "
                      "[Q] quit to SE.COM)...", flush=True)
                drv_a.drain(0.4)
                drv_a.write(b"\x1d")
                out_esc = drv_a.read_until(
                    b"Remote Terminal Menu", timeout=12.0
                )
                if b"Remote Terminal Menu" not in out_esc:
                    print(f"[-] Step 6: Ctrl+] escape menu missing. "
                          f"Buffer: {repr(out_esc[-300:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b"r")
                time.sleep(0.4)
                drv_a.drain(0.3)

                write_paced(drv_a, b"stty size\r", delay=0.03)
                out_sz = drv_a.read_until(b"24 80", timeout=12.0)
                if b"24 80" not in out_sz:
                    print(f"[-] Step 6: PTY resize (24 80) not verified. "
                          f"Buffer: {repr(out_sz[-300:])}", flush=True)
                    return 1
                drv_a.drain(0.3)

                drv_a.write(b"\x1d")
                out_esc2 = drv_a.read_until(
                    b"Remote Terminal Menu", timeout=12.0
                )
                if b"Remote Terminal Menu" not in out_esc2:
                    print(f"[-] Step 6: Second Ctrl+] menu missing. "
                          f"Buffer: {repr(out_esc2[-300:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b"q")
                out_ret = drv_a.read_until(b"^K:", timeout=15.0)
                if b"^K:" not in out_ret:
                    print(f"[-] Step 6: Clean return to SE.COM failed. "
                          f"Buffer: {repr(out_ret[-300:])}", flush=True)
                    return 1
                print("[+] Step 6: Ctrl+] resize (24x80), disconnect, and "
                      "SE.COM return verified.", flush=True)

            # Step 7: Unreachable server timeout modal
            print("[*] Step 7: Verifying graceful timeout when host server "
                  "is stopped...", flush=True)
            t7 = time.monotonic()
            drv_a.drain(0.6)
            drv_a.write(b"\x10")
            out_pm7 = drv_a.read_until(b"TERM", timeout=12.0)
            if b"TERM" not in out_pm7:
                print(f"[-] Step 7: Ctrl+P did not open TERM "
                      f"({time.monotonic() - t7:.1f}s). "
                      f"Buffer: {repr(out_pm7[-300:])}", flush=True)
                return 1
            drv_a.drain(0.3)
            drv_a.write(b"\r")
            out_tmo = drv_a.read_until(b"unreachable", timeout=35.0)
            if b"unreachable" not in out_tmo:
                print(f"[-] Step 7: Timeout modal missing "
                      f"({time.monotonic() - t7:.1f}s). "
                      f"Buffer: {repr(out_tmo[-300:])}", flush=True)
                return 1
            drv_a.drain(0.2)
            drv_a.write(b" ")
            drv_a.read_until(b"^K:", timeout=12.0)
            print("[+] Step 7: Unreachable server handled gracefully without "
                  "hanging SE.COM.", flush=True)

            ctrl.exit_running_se(timeout=5.0)
    finally:
        drv_a.close()

    elapsed = time.monotonic() - t0
    print(f"[+] All HIL TERM.PRL tests PASSED in {elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
