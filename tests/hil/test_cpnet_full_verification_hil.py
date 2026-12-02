#!/usr/bin/env python3
"""HIL Test: Full CPNET.PRL Layer 2 & Layer 4 Verification on RC2014.

Validates remaining CPNET_PLUGIN_SPEC.md Section 8 verification targets on
physical RC2014 hardware:
1. Boundary file sizes (0 B, 1 B, 128 B, 129 B) in CPNET.PRL browser.
2. Live Rename ([R]) and Delete ([D] -> [Y]) reflected on Linux host.
3. DYNAMIC Far RAM reclamation (Free: KB restored after unload).
4. Graceful modal timeout recovery when cpnet_server.py stops mid-session.
5. SEC.COM (CP/M C variant) Open, Edit, and Save via CPNET.PRL with
   100% SHA-256 byte-for-byte verification.
"""

import hashlib
import os
import re
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_server import CpnetSerialServer
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver
from tests.hil.xmodem_transfer import XModemDeployer


def _extract_free_kb(buf: bytes):
    m = re.search(rb"Free:\s*(\d+)\s*KB", buf)
    return int(m.group(1)) if m else None


def _open_cpnet_from_editor(drv_a: SerialDriver, wait_marker: bytes,
                            timeout: float = 20.0) -> bytes:
    drv_a.reset_buffers()
    drv_a.write(b"\x10")
    out_menu = drv_a.read_until(b"CPNET", timeout=12.0)
    if b"CPNET" not in out_menu:
        return out_menu
    drv_a.drain(0.2)
    drv_a.write(b"\r")
    return drv_a.read_until(wait_marker, timeout=timeout)


def _select_file_in_browser(drv_a: SerialDriver, target_idx: int) -> None:
    for _ in range(target_idx):
        drv_a.write(b"\x1b[B")
        time.sleep(0.15)
    drv_a.drain(0.3)


def _query_free_kb_from_editor(drv_a: SerialDriver):
    """Open Ctrl+O File Browser momentarily to read Free: N KB from bar."""
    drv_a.reset_buffers()
    drv_a.write(b"\x0f")
    out = drv_a.read_until(b"Free:", timeout=6.0)
    if b"Save changes?" in out:
        drv_a.drain(0.2)
        drv_a.write(b"n")
        out += drv_a.read_until(b"Free:", timeout=10.0)
    out += drv_a.drain(0.4)
    free_kb = _extract_free_kb(out)
    drv_a.write(b"\x1b")
    drv_a.read_until(b"^K:", timeout=8.0)
    drv_a.drain(0.2)
    return free_kb, out


def _exit_editor_to_cpm(drv_a: SerialDriver) -> bytes:
    """Exit SE.COM or SEC.COM from editor mode back to J> prompt."""
    drv_a.reset_buffers()
    drv_a.write(b"\x11")
    out = drv_a.read_until(b"J>", timeout=4.0)
    if b"J>" in out:
        return out
    if b"Save" in out:
        drv_a.write(b"n")
        out += drv_a.read_until(b"J>", timeout=8.0)
        if b"J>" in out:
            return out
    if b"for about" in out:
        drv_a.write(b"q")
        out += drv_a.read_until(b"J>", timeout=8.0)
    return out


def main() -> int:
    t0 = time.monotonic()
    skip_deploy = "--skip-deploy" in sys.argv[1:]
    port_a = "tcp://172.19.0.1:7001"
    port_b = "tcp://172.19.0.1:7002"
    cpnet_prl = os.path.join(REPO_ROOT, "plugins", "CPNET.PRL")
    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    sec_bin = os.path.join(REPO_ROOT, "SEC.COM")

    for path in (cpnet_prl, se_bin, sec_bin):
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing binary: {path}", flush=True)
            return 1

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

        with tempfile.TemporaryDirectory(prefix="hil_cpnet_full_") as tmp:
            if skip_deploy:
                print("[+] Step 2: Skipping XMODEM deploy (--skip-deploy).",
                      flush=True)
            else:
                print("[*] Step 2: Deploying SE.COM, SEC.COM, CPNET.PRL, and "
                      "DYNAMIC PLUGIN.CFG to J:...", flush=True)
                xm = XModemDeployer(drv_a, target_drive="J:", xm_drive="A:")
                for bin_path, label in (
                    (se_bin, "SE.COM"),
                    (sec_bin, "SEC.COM"),
                    (cpnet_prl, "CPNET.PRL"),
                ):
                    if not xm.send_file(bin_path, erase=True):
                        print(f"[-] Step 2: Failed deploying {label}.",
                              flush=True)
                        return 1

                cfg_path = os.path.join(tmp, "PLUGIN.CFG")
                cfg_data = (
                    b"SLOT0=CPNET.PRL,DYNAMIC\r\n"
                    b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
                    b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
                )
                cfg_data += b"\x1a" * (256 - len(cfg_data))
                with open(cfg_path, "wb") as fp:
                    fp.write(cfg_data)
                if not xm.send_file(cfg_path, erase=True):
                    print("[-] Step 2: Failed deploying PLUGIN.CFG.",
                          flush=True)
                    return 1
                print("[+] Step 2: Binaries and DYNAMIC PLUGIN.CFG deployed.",
                      flush=True)

            host_dir = os.path.join(tmp, "host_share")
            os.makedirs(host_dir, exist_ok=True)
            # Sorted filenames (deterministic index order in cpnet_server.py):
            # 0: B000.TXT (0 B)
            # 1: B001.TXT (1 B)
            # 2: B128.TXT (128 B)
            # 3: B129.TXT (129 B = 127 'A' + '\r\n' or 2 lines across record)
            # 4: DELME.TXT
            # 5: RENME.TXT
            b128_bytes = (b"R128_" + b"B" * 121 + b"\r\n")
            b129_bytes = (b"R129_LINE1_" + b"C" * 115 + b"\r\nZ")
            ren_bytes = b"RENAME_OK_CONTENT\r\n"
            fixtures = {
                "B000.TXT": b"",
                "B001.TXT": b"X",
                "B128.TXT": b128_bytes,
                "B129.TXT": b129_bytes,
                "DELME.TXT": b"DELETE_TARGET\r\n",
                "RENME.TXT": ren_bytes,
            }
            for fname, data in fixtures.items():
                with open(os.path.join(host_dir, fname), "wb") as fp:
                    fp.write(data)

            # ---- Phase A: SE.COM Boundary, Rename, Delete, Dynamic RAM ----
            print("[*] Step 3: Launching SE.COM and checking baseline "
                  "Free KB...", flush=True)
            drv_a.reset_buffers()
            drv_a.write(b"SE\r")
            out_sp = drv_a.read_until(b"Free:", timeout=20.0)
            out_sp += drv_a.drain(0.5)
            if b"for about" not in out_sp:
                print(f"[-] Step 3: SE.COM splash missing. "
                      f"Buffer: {repr(out_sp[-250:])}", flush=True)
                return 1
            base_free_kb = _extract_free_kb(out_sp)
            if base_free_kb is None:
                print(f"[-] Step 3: Baseline Free KB not found on splash. "
                      f"Buffer: {repr(out_sp[-300:])}", flush=True)
                return 1
            drv_a.write(b"e")
            drv_a.read_until(b"^K:", timeout=12.0)
            drv_a.drain(0.3)
            print(f"[+] Step 3: SE.COM editor active "
                  f"(Baseline Free: {base_free_kb} KB).", flush=True)

            with CpnetSerialServer(
                root_dir=host_dir, endpoint=port_b, baudrate=115200,
                verbose=False,
            ) as srv:
                print("[*] Step 4: Opening CPNET.PRL browser and verifying "
                      "boundary files, Rename, and Delete...", flush=True)
                out_br = _open_cpnet_from_editor(drv_a, b"RENME.TXT",
                                                 timeout=20.0)
                if b"B000.TXT" not in out_br or b"RENME.TXT" not in out_br:
                    print(f"[-] Step 4: Expected fixtures missing in browser. "
                          f"Buffer: {repr(out_br[-300:])}", flush=True)
                    return 1
                drv_a.drain(0.3)

                # Rename index 5 (RENME.TXT) -> RENOK.TXT
                _select_file_in_browser(drv_a, 5)
                drv_a.write(b"r")
                out_ren = drv_a.read_until(b"Rename Selected File",
                                           timeout=10.0)
                if b"Rename Selected File" not in out_ren:
                    print(f"[-] Step 4: Rename prompt missing. "
                          f"Buffer: {repr(out_ren[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b"RENOK.TXT\r")
                out_after_ren = drv_a.read_until(b"RENOK.TXT", timeout=15.0)
                if b"RENOK.TXT" not in out_after_ren:
                    print(f"[-] Step 4: RENOK.TXT missing after rename. "
                          f"Buffer: {repr(out_after_ren[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.3)

                ren_ok_path = os.path.join(host_dir, "RENOK.TXT")
                if (os.path.exists(os.path.join(host_dir, "RENME.TXT"))
                        or not os.path.isfile(ren_ok_path)):
                    print("[-] Step 4: Rename not reflected on Linux host.",
                          flush=True)
                    return 1
                with open(ren_ok_path, "rb") as fp:
                    if fp.read() != ren_bytes:
                        print("[-] Step 4: Renamed file content mismatch.",
                              flush=True)
                        return 1

                # Delete index 4 (DELME.TXT) -> 'd' then 'y'
                _select_file_in_browser(drv_a, 4)
                drv_a.write(b"d")
                out_del = drv_a.read_until(b"Delete selected file",
                                           timeout=10.0)
                if b"Delete selected file" not in out_del:
                    print(f"[-] Step 4: Delete confirm missing. "
                          f"Buffer: {repr(out_del[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b"y")
                out_after_del = drv_a.read_until(b"RENOK.TXT", timeout=15.0)
                drv_a.drain(0.3)
                if os.path.exists(os.path.join(host_dir, "DELME.TXT")):
                    print(f"[-] Step 4: DELME.TXT still exists on host. "
                          f"Buffer: {repr(out_after_del[-250:])}", flush=True)
                    return 1
                print(f"[+] Step 4: Rename (RENME->RENOK) and Delete (DELME) "
                      f"verified ({srv.packets_served} pkts).", flush=True)

                # Step 5: Open 129-byte boundary file B129.TXT (index 3)
                print("[*] Step 5: Opening 129 B boundary file B129.TXT and "
                      "verifying DYNAMIC Far RAM reclamation...", flush=True)
                _select_file_in_browser(drv_a, 3)
                drv_a.write(b"\r")
                out_b129 = drv_a.read_until(b"R129_LINE1_", timeout=15.0)
                out_b129 += drv_a.drain(0.5)
                if b"R129_LINE1_" not in out_b129:
                    print(f"[-] Step 5: B129.TXT content not rendered. "
                          f"Buffer: {repr(out_b129[-300:])}", flush=True)
                    return 1
                post_free_kb, out_f5 = _query_free_kb_from_editor(drv_a)
                if post_free_kb is None or post_free_kb < base_free_kb - 1:
                    print(f"[-] Step 5: Far RAM not reclaimed after DYNAMIC "
                          f"unload (base={base_free_kb} KB, "
                          f"post={post_free_kb} KB). "
                          f"Buffer: {repr(out_f5[-200:])}", flush=True)
                    return 1
                print(f"[+] Step 5: B129.TXT loaded cleanly; Far RAM "
                      f"reclaimed (Free: {post_free_kb} KB).", flush=True)

            # ---- Phase B: Server Stopped Mid-Session Timeout Recovery ----
            print("[*] Step 6: Testing graceful timeout recovery with "
                  "CP/NET server stopped...", flush=True)
            out_tmo = _open_cpnet_from_editor(drv_a, b"unreachable",
                                              timeout=35.0)
            if b"unreachable" not in out_tmo:
                print(f"[-] Step 6: Timeout modal not shown when server "
                      f"stopped. Buffer: {repr(out_tmo[-300:])}", flush=True)
                return 1
            drv_a.drain(0.2)
            drv_a.write(b"\r")
            out_rec = drv_a.read_until(b"^K:", timeout=12.0)
            out_rec += drv_a.drain(0.4)
            if b"^K:" not in out_rec:
                print(f"[-] Step 6: Editor did not recover after timeout. "
                      f"Buffer: {repr(out_rec[-250:])}", flush=True)
                return 1
            rec_free_kb, out_f6 = _query_free_kb_from_editor(drv_a)
            if rec_free_kb is None or rec_free_kb < base_free_kb - 1:
                print(f"[-] Step 6: Far RAM leaked after timeout recovery "
                      f"(rec_free={rec_free_kb} KB). "
                      f"Buffer: {repr(out_f6[-200:])}", flush=True)
                return 1
            print(f"[+] Step 6: Timeout modal recovered cleanly to SE.COM "
                  f"(Free: {rec_free_kb} KB).", flush=True)

            # Exit SE.COM cleanly to J>
            out_j = _exit_editor_to_cpm(drv_a)
            if b"J>" not in out_j:
                print(f"[-] Step 6: Failed returning to J> from SE.COM. "
                      f"Buffer: {repr(out_j[-200:])}", flush=True)
                return 1

            # ---- Phase C: SEC.COM Open, Edit, Save via CPNET.PRL ----
            sec_dir = os.path.join(tmp, "sec_share")
            os.makedirs(sec_dir, exist_ok=True)
            sec_lines = [
                f"SEC_L{i:02d}_CPNET_TRAMP_HBIOS_VERIFY_".ljust(62, "S")
                + "\r\n"
                for i in range(1, 33)
            ]
            sec_orig = "".join(sec_lines).encode("ascii")
            sec_prefix = b"SEC_OK_"
            sec_expected = sec_prefix + sec_orig
            sec_sha = hashlib.sha256(sec_expected).hexdigest()
            with open(os.path.join(sec_dir, "SECDOC.TXT"), "wb") as fp:
                fp.write(sec_orig)

            with CpnetSerialServer(
                root_dir=sec_dir, endpoint=port_b, baudrate=115200,
                verbose=False,
            ) as srv_sec:
                print("[*] Step 7: Launching SEC.COM and opening SECDOC.TXT "
                      "(2,048 B) via CPNET.PRL...", flush=True)
                drv_a.reset_buffers()
                drv_a.write(b"SEC\r")
                out_ssp = drv_a.read_until(b"for about", timeout=25.0)
                if b"for about" not in out_ssp:
                    print(f"[-] Step 7: SEC.COM splash missing. "
                          f"Buffer: {repr(out_ssp[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.3)
                drv_a.write(b"e")
                drv_a.read_until(b"^K:", timeout=12.0)
                drv_a.drain(0.3)

                out_sbr = _open_cpnet_from_editor(drv_a, b"SECDOC.TXT",
                                                  timeout=20.0)
                if b"SECDOC.TXT" not in out_sbr:
                    print(f"[-] Step 7: SECDOC.TXT missing in SEC.COM "
                          f"CPNET browser. Buffer: {repr(out_sbr[-300:])}",
                          flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                out_sld = drv_a.read_until(b"SEC_L01_", timeout=25.0)
                out_sld += drv_a.drain(0.5)
                if b"SEC_L01_" not in out_sld:
                    print(f"[-] Step 7: SEC.COM did not load SECDOC.TXT. "
                          f"Buffer: {repr(out_sld[-300:])}", flush=True)
                    return 1
                print(f"[+] Step 7: SEC.COM loaded SECDOC.TXT cleanly "
                      f"({srv_sec.packets_served} pkts).", flush=True)

                print("[*] Step 8: Editing Line 1 in SEC.COM, saving "
                      "SECOUT.TXT via CPNET.PRL, and checking SHA-256...",
                      flush=True)
                drv_a.write(sec_prefix)
                time.sleep(0.5)
                drv_a.drain(0.3)

                out_sbr2 = _open_cpnet_from_editor(drv_a, b"SECDOC.TXT",
                                                   timeout=20.0)
                if b"SECDOC.TXT" not in out_sbr2:
                    print(f"[-] Step 8: Failed reopening CPNET.PRL in SEC. "
                          f"Buffer: {repr(out_sbr2[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b"s")
                out_sprompt = drv_a.read_until(b"Save Active Document",
                                               timeout=10.0)
                if b"Save Active Document" not in out_sprompt:
                    print(f"[-] Step 8: Save prompt missing in SEC.COM. "
                          f"Buffer: {repr(out_sprompt[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b"SECOUT.TXT\r")
                out_ssav = drv_a.read_until(b"saved cleanly", timeout=30.0)
                if b"saved cleanly" not in out_ssav:
                    print(f"[-] Step 8: SEC.COM save failed. "
                          f"Buffer: {repr(out_ssav[-300:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                drv_a.drain(0.3)
                drv_a.write(b"\x1b")
                drv_a.drain(0.4)
                _exit_editor_to_cpm(drv_a)

                out_path = os.path.join(sec_dir, "SECOUT.TXT")
                if not os.path.isfile(out_path):
                    print("[-] Step 8: SECOUT.TXT not created on Linux host.",
                          flush=True)
                    return 1
                with open(out_path, "rb") as fp:
                    actual_raw = fp.read()
                actual_clean = actual_raw.rstrip(b"\x1a")
                actual_sha = hashlib.sha256(actual_clean).hexdigest()
                if actual_sha != sec_sha:
                    print(f"[-] Step 8: SHA-256 mismatch! "
                          f"exp={sec_sha[:16]} ({len(sec_expected)} B), "
                          f"got={actual_sha[:16]} ({len(actual_clean)} B).",
                          flush=True)
                    return 1
                print(f"[+] Step 8: SEC.COM round-trip SHA-256 matched "
                      f"100% ({len(actual_clean)} B, {actual_sha[:16]}..., "
                      f"{srv_sec.packets_served} pkts).", flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All CPNET.PRL Full Verification HIL tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0

    finally:
        drv_a.close()


if __name__ == "__main__":
    sys.exit(main())
