"""CP/NET 1.2 virtual-disk deployer for RC2014 HIL (CP/M 2.2 stage-and-drop).

Uses the 2nd RC2014 UART (Port B: /dev/ttyACM1 or TCP :7002) via
CpnetSerialServer to expose a host staging directory as CP/M drive K:.
Files are bulk-copied to/from local CompactFlash drive J: via PIP, after
which CP/NET is unloaded so SE.COM and SEC.COM run with full 0xD800 TPA.
"""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile
import time
from typing import Callable, List, Optional, Tuple

from .cpnet_server import ByteTransport, CpnetSerialServer
from .rc2014_controller import RC2014Controller
from .serial_driver import DEFAULT_BAUDRATE, DEFAULT_PORT_B, SerialDriver
from .xmodem_transfer import XModemDeployer, is_cpm_83_compliant


class CpnetDeployer:
    """Deploys and extracts CP/M files over Port B CP/NET virtual drive K:."""

    def __init__(
        self,
        console_driver: SerialDriver,
        aux_endpoint: str = DEFAULT_PORT_B,
        aux_baudrate: int = DEFAULT_BAUDRATE,
        target_drive: str = "J:",
        virtual_drive: str = "K:",
        cpnet_drive: str = "A:",
        aux_transport: Optional[ByteTransport] = None,
    ) -> None:
        self.console = console_driver
        self.aux_endpoint = aux_endpoint
        self.aux_baudrate = aux_baudrate
        self.target_drive = target_drive.upper().rstrip(":")
        self.virtual_drive = virtual_drive.upper().rstrip(":")
        self.cpnet_drive = cpnet_drive.upper().rstrip(":")
        self._aux_transport = aux_transport

    def _send_cmd(
        self,
        cmd: str,
        expect: bytes,
        timeout: float = 15.0,
    ) -> Tuple[bool, bytes]:
        """Dispatches a CP/M console command paced for polled CCP UART RX."""
        self.console.reset_buffers()
        for b in f"{cmd}\r".encode("ascii"):
            self.console.write(bytes([b]))
            time.sleep(0.015)
        out = self.console.read_until(expect, timeout=timeout)
        return (expect in out), out

    def mount_virtual_drive(self, timeout: float = 15.0) -> bool:
        """Loads CPNETLDR, logs into server 0, and maps virtual drive K:=A:."""
        cpn_prompt = f"{self.cpnet_drive}>".encode("ascii")
        print(f"[*] [CP/NET] Switching to {self.cpnet_drive}: to load "
              f"CP/NET 1.2...", flush=True)
        ok, out = self._send_cmd(f"{self.cpnet_drive}:", cpn_prompt, 5.0)
        if not ok:
            print(f"[-] [CP/NET] Failed to select {self.cpnet_drive}:. "
                  f"Buffer: {repr(out[-200:])}", flush=True)
            return False

        print("[*] [CP/NET] Loading CPNETLDR...", flush=True)
        ok, out = self._send_cmd("CPNETLDR", cpn_prompt, timeout)
        if not ok:
            print(f"[-] [CP/NET] CPNETLDR did not return to prompt. "
                  f"Buffer: {repr(out[-200:])}", flush=True)
            return False

        print("[*] [CP/NET] Logging into host CP/NET server...", flush=True)
        ok, out = self._send_cmd("LOGIN", cpn_prompt, timeout)
        if not ok:
            print(f"[-] [CP/NET] LOGIN failed. "
                  f"Buffer: {repr(out[-200:])}", flush=True)
            return False

        map_cmd = f"NETWORK {self.virtual_drive}:=A:"
        print(f"[*] [CP/NET] Mapping virtual drive ({map_cmd})...", flush=True)
        ok, out = self._send_cmd(map_cmd, cpn_prompt, timeout)
        if not ok:
            print(f"[-] [CP/NET] {map_cmd} failed. "
                  f"Buffer: {repr(out[-200:])}", flush=True)
            return False

        tgt_prompt = f"{self.target_drive}>".encode("ascii")
        ok, out = self._send_cmd(f"{self.target_drive}:", tgt_prompt, 5.0)
        if not ok:
            print(f"[-] [CP/NET] Failed to select {self.target_drive}:. "
                  f"Buffer: {repr(out[-200:])}", flush=True)
            return False

        print(f"[+] [CP/NET] Virtual drive {self.virtual_drive}: mounted.",
              flush=True)
        return True

    def unmount_virtual_drive(self, timeout: float = 10.0) -> bool:
        """Detaches virtual drive K: and logs off host server.

        Note: NETDOWN is intentionally omitted because RomWBW NETDOWN halts
        awaiting RESET/power-off. Call RC2014Controller.cold_boot() after
        unmounting when full 0xD800 TPA is needed for SE.COM or SEC.COM.
        """
        tgt_prompt = f"{self.target_drive}>".encode("ascii")
        local_cmd = f"{self.cpnet_drive}:LOCAL {self.virtual_drive}:"
        ok1, _ = self._send_cmd(local_cmd, tgt_prompt, timeout)
        ok2, _ = self._send_cmd(
            f"{self.cpnet_drive}:LOGOFF", tgt_prompt, timeout
        )
        return ok1 and ok2

    def _pip_copy(
        self,
        dst_spec: str,
        src_spec: str,
        verify: bool = True,
        timeout: float = 240.0,
    ) -> bool:
        """Executes PIP copy on CP/M console with optional [V] verification."""
        tgt_prompt = f"{self.target_drive}>".encode("ascii")
        flags = "[V]" if verify else ""
        cmd = f"{self.cpnet_drive}:PIP {dst_spec}={src_spec}{flags}"
        print(f"[*] [CP/NET] Executing '{cmd}'...", flush=True)
        ok, out = self._send_cmd(cmd, tgt_prompt, timeout=timeout)
        if not ok or b"ERROR" in out.upper() or b"NO FILE" in out.upper():
            print(f"[-] [CP/NET] PIP failed for {src_spec} -> {dst_spec}. "
                  f"Buffer: {repr(out[-250:])}", flush=True)
            return False
        print(f"[+] [CP/NET] Copied {src_spec} -> {dst_spec}.", flush=True)
        return True

    def deploy_files(
        self,
        file_specs: List[Tuple[str, str]],
        verify: bool = True,
        unmount_after: bool = True,
    ) -> bool:
        """Stages host files and copies them from K: to target drive J:.

        Args:
            file_specs: List of (local_host_path, cpm_83_filename) pairs.
            verify: Pass [V] to PIP for read-after-write verification.
            unmount_after: Detach K: and execute NETDOWN after copying.
        """
        for local_path, remote_name in file_specs:
            if not os.path.isfile(local_path):
                print(f"[-] [CP/NET] Missing local file: {local_path}",
                      flush=True)
                return False
            if not is_cpm_83_compliant(remote_name.upper()):
                print(f"[-] [CP/NET] Invalid CP/M 8.3 name: {remote_name}",
                      flush=True)
                return False

        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="hil_cpnet_stage_") as stage:
            for local_path, remote_name in file_specs:
                shutil.copy2(
                    local_path, os.path.join(stage, remote_name.upper())
                )

            with CpnetSerialServer(
                root_dir=stage,
                transport=self._aux_transport,
                endpoint=self.aux_endpoint,
                baudrate=self.aux_baudrate,
            ):
                if not self.mount_virtual_drive():
                    return False

                for local_path, remote_name in file_specs:
                    name_up = remote_name.upper()
                    dst = f"{self.target_drive}:{name_up}"
                    src = f"{self.virtual_drive}:{name_up}"
                    pip_timeout = max(
                        240.0, os.path.getsize(local_path) / 150.0 + 45.0
                    )
                    if not self._pip_copy(
                        dst, src, verify=verify, timeout=pip_timeout
                    ):
                        return False

                if unmount_after:
                    self.unmount_virtual_drive()

        elapsed = time.monotonic() - t0
        print(f"[+] [CP/NET] Deployed {len(file_specs)} file(s) in "
              f"{elapsed:.2f}s.", flush=True)
        return True

    def pull_file(
        self,
        remote_name: str,
        local_dest_path: str,
        verify: bool = True,
        unmount_after: bool = True,
    ) -> bool:
        """Copies a file from CP/M drive J: to K: and saves it on the host."""
        name_up = remote_name.upper()
        if not is_cpm_83_compliant(name_up):
            print(f"[-] [CP/NET] Invalid CP/M 8.3 name: {remote_name}",
                  flush=True)
            return False

        with tempfile.TemporaryDirectory(prefix="hil_cpnet_pull_") as stage:
            with CpnetSerialServer(
                root_dir=stage,
                transport=self._aux_transport,
                endpoint=self.aux_endpoint,
                baudrate=self.aux_baudrate,
            ):
                if not self.mount_virtual_drive():
                    return False

                dst = f"{self.virtual_drive}:{name_up}"
                src = f"{self.target_drive}:{name_up}"
                if not self._pip_copy(dst, src, verify=verify):
                    return False

                if unmount_after:
                    self.unmount_virtual_drive()

            pulled = os.path.join(stage, name_up)
            if not os.path.isfile(pulled):
                print(f"[-] [CP/NET] Pulled file not found in stage: {name_up}",
                      flush=True)
                return False
            shutil.copy2(pulled, local_dest_path)

        print(f"[+] [CP/NET] Pulled {self.target_drive}:{name_up} -> "
              f"{local_dest_path}.", flush=True)
        return True


def add_transport_args(parser: argparse.ArgumentParser) -> None:
    """Adds standard HIL transport CLI flags to an ArgumentParser."""
    parser.add_argument(
        "--transport",
        choices=("xmodem", "cpnet"),
        default="xmodem",
        help="File transfer transport: xmodem (Port A) or cpnet (Port B K:).",
    )
    parser.add_argument(
        "--endpoint",
        default="tcp://172.19.0.1:7001",
        help="Port A CP/M console endpoint (default: tcp://172.19.0.1:7001).",
    )
    parser.add_argument(
        "--aux-endpoint",
        default="tcp://172.19.0.1:7002",
        help="Port B CP/NET virtual disk endpoint (default: :7002).",
    )


def deploy_hil_files(
    ser: SerialDriver,
    ctrl: RC2014Controller,
    file_paths: List[str],
    transport: str = "xmodem",
    aux_endpoint: str = "tcp://172.19.0.1:7002",
    target_drive: str = "J:",
    restore_tpa: bool = True,
) -> bool:
    """Deploys files to Drive J: via XMODEM-1K or CP/NET Port B K:."""
    if transport == "cpnet":
        specs = [(fp, os.path.basename(fp).upper()) for fp in file_paths]
        cpn = CpnetDeployer(
            console_driver=ser,
            aux_endpoint=aux_endpoint,
            target_drive=target_drive,
        )
        if not cpn.deploy_files(specs, verify=True, unmount_after=True):
            return False
        if restore_tpa:
            return ctrl.cold_boot(timeout=35.0)
        return True

    xm = XModemDeployer(ser, target_drive=target_drive, xm_drive="A:")
    for fp in file_paths:
        if not xm.send_file(fp, erase=True):
            return False
    return True


def pull_hil_file(
    ser: SerialDriver,
    xmodem_deployer: XModemDeployer,
    remote_name: str,
    local_dest: str,
    receive_xmodem_fn: Callable[[XModemDeployer, str, str], bool],
    transport: str = "xmodem",
    aux_endpoint: str = "tcp://172.19.0.1:7002",
    target_drive: str = "J:",
) -> bool:
    """Retrieves a file from Drive J: via XMODEM or CP/NET Port B K:."""
    if transport == "cpnet":
        cpn = CpnetDeployer(
            console_driver=ser,
            aux_endpoint=aux_endpoint,
            target_drive=target_drive,
        )
        return cpn.pull_file(
            remote_name, local_dest, verify=False, unmount_after=True
        )
    return receive_xmodem_fn(xmodem_deployer, remote_name, local_dest)
