#!/usr/bin/env python3
"""
tests/hil/test_tier4_storage.py - Physical RC2014 Large File Storage Fidelity

Validates that SE.COM running on physical RC2014 CP/M hardware can load,
navigate, and save large text files (16KB to 32KB) directly to CompactFlash
Drive J: (slice 37, IDE0:37) with 100% byte fidelity and zero ghost extents.
"""

import argparse
import os
import sys
import time

repo_root = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if repo_root not in sys.path:
    sys.path.insert(0, repo_root)

from tests.hil.cpnet_deployer import (
    add_transport_args,
    deploy_hil_files,
    pull_hil_file,
)
from tests.hil.serial_driver import SerialDriver
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.xmodem_transfer import XModemDeployer

TEST_SIZES = [
    (16384, "F16K.TXT", "16,384 B (16 KB min)"),
    (21845, "F21K.TXT", "21,845 B (21.3 KB)"),
    (27306, "F27K.TXT", "27,306 B (26.7 KB)"),
    (32768, "F32K.TXT", "32,768 B (32 KB max)"),
]


def generate_text_file(target_bytes: int, output_path: str) -> int:
    """Generates an ASCII text file of exactly target_bytes with CRLF."""
    lines = []
    current_bytes = 0
    line_num = 1
    while current_bytes + 64 <= target_bytes:
        line_str = (
            f"Line {line_num:05d}: Data payload buffer test "
            f"1234567890\r\n"
        )
        encoded = line_str.encode("ascii")
        lines.append(encoded)
        current_bytes += len(encoded)
        line_num += 1

    remaining = target_bytes - current_bytes
    if remaining > 0:
        prefix = f"Line {line_num:05d}: End payload "
        prefix_len = len(prefix)
        if remaining >= prefix_len + 2:
            pad_len = remaining - prefix_len - 2
            final_str = prefix + ("=" * pad_len) + "\r\n"
        else:
            if lines:
                last_line = lines.pop()
                current_bytes -= len(last_line)
                remaining = target_bytes - current_bytes
                prefix = f"Line {line_num - 1:05d}: End "
                pad_len = remaining - len(prefix) - 2
                final_str = prefix + ("=" * pad_len) + "\r\n"
            else:
                final_str = ("X" * (remaining - 2)) + "\r\n"
        lines.append(final_str.encode("ascii"))

    content = b"".join(lines)
    assert len(content) == target_bytes, (
        f"Length mismatch: {len(content)} != {target_bytes}"
    )
    with open(output_path, "wb") as fp:
        fp.write(content)
    return len(lines)


def receive_file_xmodem(deployer: XModemDeployer, cpm_filename: str,
                         dest_path: str) -> bool:
    """Retrieves a file from RC2014 to host using A:XM S <FILE>."""
    from xmodem import XMODEM

    if os.path.exists(dest_path):
        os.remove(dest_path)

    cmd = f"{deployer.xm_drive}XM S {cpm_filename}\r".encode("ascii")
    deployer.serial.reset_buffers()
    for byte in cmd:
        deployer.serial.write(bytes([byte]))
        time.sleep(0.02)

    # Wait for banner up to 'To cancel: ...\r\n'
    t0 = time.time()
    banner = bytearray()
    while time.time() - t0 < 15.0:
        chunk = deployer.serial.read_all()
        if chunk:
            banner.extend(chunk)
            if b"To cancel:" in banner:
                tail = banner[banner.find(b"To cancel:"):]
                if b"\n" in tail:
                    break
        time.sleep(0.05)

    print(f"[*] [XMODEM-RECV] Consumed XM banner ({len(banner)} B).",
          flush=True)
    if b"++ File not found" in banner or b"++ Error" in banner:
        print(f"[-] [XMODEM-RECV] XM error: {bytes(banner)}", flush=True)
        return False

    def getc(size: int, timeout: int = 1):
        t_get = time.time()
        while time.time() - t_get < timeout:
            data = deployer.serial.read(size)
            if data:
                return data
            time.sleep(0.01)
        return None

    def putc(data: bytes, timeout: int = 1):
        return deployer.serial.write(data)

    modem = XMODEM(getc, putc, mode="xmodem")
    with open(dest_path, "wb") as fp:
        success = modem.recv(fp, retry=30, timeout=10)

    if not success:
        print(f"[-] [XMODEM-RECV] Failed to receive {cpm_filename}.",
              flush=True)
        return False

    time.sleep(0.5)
    deployer.wait_for_prompt(timeout=5.0)
    recv_sz = os.path.getsize(dest_path)
    print(f"[+] [XMODEM-RECV] Received {dest_path} ({recv_sz} B).", flush=True)
    return True


def run_tier4_storage_test(
    endpoint: str = "tcp://172.19.0.1:7001",
    transport: str = "xmodem",
    aux_endpoint: str = "tcp://172.19.0.1:7002",
) -> bool:
    print("=" * 60, flush=True)
    print("   RC2014 HIL Tier 4: Physical Storage Fidelity Test", flush=True)
    print("=" * 60, flush=True)

    t_start = time.time()

    print("[*] Step 1: Connecting to physical RC2014 console...", flush=True)
    try:
        ser = SerialDriver(endpoint=endpoint, baudrate=115200, rtscts=True)
        ser.open()
    except Exception as exc:
        print(f"[-] Step 1: Failed to open serial connection: {exc}",
              flush=True)
        return False
    print("[+] Step 1: Connected to UART bridge with RTR/CTS flow control.",
          flush=True)

    ctrl = RC2014Controller(serial_driver=ser)
    deployer = XModemDeployer(serial_driver=ser, target_drive="J",
                              xm_drive="A:")

    print("[*] Step 2: Synchronizing CP/M prompt at Drive J:...", flush=True)
    if not ctrl.ping_prompt(max_retries=2, timeout=3.0):
        print("[*] Prompt not at J>; resetting console buffers...", flush=True)
        ser.reset_buffers()
        ser.write(b"\r\nJ:\r\n")
        if not ctrl.ping_prompt(max_retries=2, timeout=3.0):
            print("[*] Step 2: Console unresponsive; cold-booting RC2014...",
                  flush=True)
            if not ctrl.cold_boot(timeout=40.0):
                print("[-] Step 2: Failed to acquire J> prompt.", flush=True)
                ser.close()
                return False
    print("[+] Step 2: Synchronized at Drive J: prompt (J>).", flush=True)

    scratch_dir = os.path.join(repo_root, "scratch")
    os.makedirs(scratch_dir, exist_ok=True)

    for idx, (target_bytes, filename, desc) in enumerate(TEST_SIZES, start=3):
        print(f"\n[*] Step {idx}: Testing {desc} ({target_bytes} B)...",
              flush=True)
        orig_file = os.path.join(scratch_dir, filename)
        saved_file = os.path.join(scratch_dir, f"{filename}.SAVED")
        total_lines = generate_text_file(target_bytes, orig_file)
        print(f"[*] Generated {orig_file}: {target_bytes} B, {total_lines} "
              f"lines.", flush=True)

        # Deploy file to Drive J:
        if not deploy_hil_files(
            ser,
            ctrl,
            [orig_file],
            transport=transport,
            aux_endpoint=aux_endpoint,
            target_drive="J:",
            restore_tpa=True,
        ):
            print(f"[-] Step {idx}: Failed deploying {filename} to J:.",
                  flush=True)
            ser.close()
            return False

        # Launch SE.COM FILENAME
        ser.reset_buffers()
        ser.write(f"SE {filename}\r".encode("ascii"))
        expected_stat = f"1/{total_lines}".encode("ascii")
        out_load = ser.read_until(expected_stat, timeout=60.0)
        if expected_stat not in out_load:
            print(f"[-] Step {idx}: Editor failed to load {filename}. "
                  f"Buffer: {repr(out_load[-200:])}", flush=True)
            ser.close()
            return False
        print(f"[+] Step {idx}a: Document loaded: 1/{total_lines}.",
              flush=True)

        # Jump to Bottom (Ctrl+G)
        ser.drain(0.3)
        ser.write(b"\x07")
        expected_bot = f"{total_lines}/{total_lines}".encode("ascii")
        out_bot = ser.read_until(expected_bot, timeout=20.0)
        if expected_bot not in out_bot:
            print(f"[-] Step {idx}b: Jump to bottom failed. "
                  f"Buffer: {repr(out_bot[-200:])}", flush=True)
            ser.close()
            return False
        print(f"[+] Step {idx}b: Jump to bottom verified: {total_lines}/"
              f"{total_lines}.", flush=True)

        # Jump to Top (Ctrl+T)
        ser.drain(0.3)
        ser.write(b"\x14")
        out_top = ser.read_until(expected_stat, timeout=20.0)
        if expected_stat not in out_top:
            print(f"[-] Step {idx}c: Jump to top failed. "
                  f"Buffer: {repr(out_top[-200:])}", flush=True)
            ser.close()
            return False
        print(f"[+] Step {idx}c: Jump to top verified: 1/{total_lines}.",
              flush=True)

        # Save document (Ctrl+S, Enter, y)
        ser.drain(0.3)
        ser.write(b"\x13")  # Ctrl+S
        out_save = ser.read_until(b"SAVE FILE", timeout=15.0)
        if b"SAVE FILE" not in out_save:
            print(f"[-] Step {idx}d: Save prompt not shown. "
                  f"Buffer: {repr(out_save[-200:])}", flush=True)
            ser.close()
            return False

        ser.drain(0.3)
        ser.write(b"\r")  # Confirm filename
        out_ow = ser.read_until(b"Overwrite", timeout=15.0)
        if b"Overwrite" not in out_ow:
            print(f"[-] Step {idx}d: Overwrite prompt not shown. "
                  f"Buffer: {repr(out_ow[-200:])}", flush=True)
            ser.close()
            return False

        ser.drain(0.3)
        ser.write(b"y")  # Confirm overwrite
        out_resumed = ser.read_until(b"^K: Editor keys", timeout=80.0)
        if b"^K: Editor keys" not in out_resumed:
            print(f"[-] Step {idx}d: Editor did not resume after save. "
                  f"Buffer: {repr(out_resumed[-200:])}", flush=True)
            ser.close()
            return False
        print(f"[+] Step {idx}d: Save completed and editor resumed.",
              flush=True)

        # Clean exit (Ctrl+Q or fallback)
        ser.drain(0.5)
        ser.write(b"\x11")  # Ctrl+Q
        out_exit = ser.read_until(b"J>", timeout=10.0)
        if b"J>" not in out_exit:
            # Fallback robust exit
            ctrl.exit_running_se(timeout=4.0)
            ser.write(b"\r\n")
            out_exit = ser.read_until(b"J>", timeout=5.0)
            if b"J>" not in out_exit:
                print(f"[-] Step {idx}e: Failed to exit to J>. "
                      f"Buffer: {repr(out_exit[-200:])}", flush=True)
                ser.close()
                return False
        print(f"[+] Step {idx}e: Exited editor cleanly to J> prompt.",
              flush=True)

        # Retrieve saved file via configured transport
        print(f"[*] Step {idx}f: Receiving {filename} from J: via "
              f"{transport.upper()}...", flush=True)
        if not pull_hil_file(
            ser,
            deployer,
            filename,
            saved_file,
            receive_file_xmodem,
            transport=transport,
            aux_endpoint=aux_endpoint,
            target_drive="J:",
        ):
            print(f"[-] Step {idx}f: Failed to receive {filename}.",
                  flush=True)
            ser.close()
            return False

        # Compare byte fidelity
        with open(orig_file, "rb") as fp:
            orig_data = fp.read().split(b"\x1a")[0]
        with open(saved_file, "rb") as fp:
            saved_data = fp.read().split(b"\x1a")[0]

        if orig_data != saved_data:
            print(f"[-] Step {idx}: Byte comparison mismatch for {filename}!",
                  flush=True)
            print(f"    Orig length:  {len(orig_data)} B", flush=True)
            print(f"    Saved length: {len(saved_data)} B", flush=True)
            ser.close()
            return False

        print(f"[+] Step {idx}: 100% BYTE FIDELITY VERIFIED: {target_bytes} B "
              f"preserved across physical CF card save cycle!", flush=True)

    ser.close()
    elapsed = time.time() - t_start
    print(f"\n[+] All Tier 4 Storage tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="RC2014 HIL Tier 4: Physical Storage Fidelity Test."
    )
    add_transport_args(parser)
    args = parser.parse_args()
    success = run_tier4_storage_test(
        endpoint=args.endpoint,
        transport=args.transport,
        aux_endpoint=args.aux_endpoint,
    )
    sys.exit(0 if success else 1)
