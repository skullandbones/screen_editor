"""XMODEM binary transfer module for RC2014 Hardware-in-the-Loop (HIL).

Deploys SE.COM, overlay plugins, and test files directly onto Drive J:
(CompactFlash card) using RomWBW XM.COM on Drive A: with RTR/CTS flow control.
"""

import glob
import os
import re
import sys
import time
from typing import List, Optional

# Ensure virtual environment packages (xmodem, pyserial) are in sys.path
_cur_dir = os.path.dirname(os.path.abspath(__file__))
_repo_candidates = [
    os.path.abspath(os.path.join(_cur_dir, "..", "..")),
    "/home/ai_user/projects/experiment/src/screen_editor",
]
for _candidate in _repo_candidates:
    _venv_patterns = glob.glob(
        os.path.join(_candidate, ".venv", "lib", "python*", "site-packages")
    )
    for _vp in _venv_patterns:
        if os.path.isdir(_vp) and _vp not in sys.path:
            sys.path.insert(0, _vp)

try:
    from xmodem import XMODEM
except ImportError:
    XMODEM = None

from .serial_driver import SerialDriver


CPM_83_PATTERN = re.compile(
    r"^[A-Z0-9_$#@!%&'()~^-]{1,8}(\.[A-Z0-9_$#@!%&'()~^-]{1,3})?$"
)


def is_cpm_83_compliant(filename: str) -> bool:
    """Verifies that filename satisfies CP/M 8:3 naming conventions."""
    return bool(CPM_83_PATTERN.match(filename))


def cpm_ccp_era_pattern(filename: str) -> str:
    """Maps CP/M 2.2 CCP delimiter '_' to '?' for built-in ERA."""
    return filename.replace("_", "?")


class XModemDeployer:
    """Deploys binaries to CP/M media via RomWBW XM and XMODEM-1K protocol."""

    def __init__(
        self,
        serial_driver: SerialDriver,
        target_drive: str = "J:",
        xm_drive: str = "A:",
    ) -> None:
        self.serial = serial_driver
        self.target_drive = target_drive.upper().rstrip(":")
        self.xm_drive = xm_drive.upper().rstrip(":") + ":"

    @property
    def expected_prompt(self) -> bytes:
        return f"{self.target_drive}>".encode("ascii")

    def wait_for_prompt(self, timeout: float = 5.0) -> bool:
        """Waits for CP/M target drive prompt."""
        t0 = time.time()
        buf = bytearray()
        while time.time() - t0 < timeout:
            chunk = self.serial.read_all()
            if chunk:
                buf.extend(chunk)
                if self.expected_prompt in buf:
                    return True
            time.sleep(0.05)

        self.serial.write(b"\r")
        time.sleep(0.3)
        buf.extend(self.serial.read_all())
        return self.expected_prompt in buf

    def _write_paced(self, data: bytes, delay: float = 0.015) -> None:
        """Writes CP/M CCP command bytes paced for polled UART input."""
        for b in data:
            self.serial.write(bytes([b]))
            time.sleep(delay)

    def erase_file(self, filename: str) -> None:
        """Erases existing file on target drive prior to transfer."""
        era_target = cpm_ccp_era_pattern(filename)
        print(f"[*] [XMODEM] Erasing {self.target_drive}:{filename} "
              f"if present...", flush=True)
        self.serial.reset_buffers()
        cmd = f"ERA {era_target}\r".encode("ascii")
        self._write_paced(cmd)
        time.sleep(0.3)
        self.wait_for_prompt(timeout=3.0)
        self.serial.reset_buffers()

    def consume_xm_banner(
        self,
        timeout: float = 15.0,
    ) -> tuple[str, Optional[bytes]]:
        """Consumes XM startup banner and captures protocol handshake."""
        t0 = time.time()
        raw = bytearray()
        handshake = None
        ready = False

        while time.time() - t0 < timeout:
            chunk = self.serial.read_all()
            if chunk:
                raw.extend(chunk)
                if b"To cancel:" in raw:
                    idx = raw.find(b"To cancel:") + len(b"To cancel:")
                    tail = raw[idx:]
                    if b"\n" in tail:
                        if tail.endswith(b"CK"):
                            handshake = b'C'
                            raw = raw[:-2]
                            break
                        if tail.endswith(b"C") or tail.endswith(b"\x15"):
                            handshake = bytes([tail[-1]])
                            raw = raw[:-1]
                            break
            time.sleep(0.05)

        banner_text = raw.decode("ascii", errors="replace").strip()
        return banner_text, handshake

    def send_file(self, filepath: str, erase: bool = True) -> bool:
        """Transfers single file to target drive using XMODEM-1K."""
        if XMODEM is None:
            print("[-] [XMODEM] Python xmodem package not installed.",
                  flush=True)
            return False

        if not os.path.isfile(filepath):
            print(f"[-] [XMODEM] Local file not found: {filepath}", flush=True)
            return False

        filename = os.path.basename(filepath)
        if not is_cpm_83_compliant(filename):
            print(f"[-] [XMODEM] File {filename} violates CP/M 8:3 convention.",
                  flush=True)
            return False

        filesize = os.path.getsize(filepath)
        print(f"[*] [XMODEM] Deploying {filename} ({filesize} B) to "
              f"{self.target_drive}:...", flush=True)

        if erase:
            self.erase_file(filename)

        # Trigger XM receiver from xm_drive (e.g. A:XM R FILENAME)
        xm_cmd = f"{self.xm_drive}XM R {filename}\r".encode("ascii")
        self.serial.reset_buffers()
        self._write_paced(xm_cmd)

        banner, pre_handshake = self.consume_xm_banner(timeout=15.0)
        print(f"[*] [XMODEM] Consumed XM banner ({len(banner)} B). "
              f"Handshake: {repr(pre_handshake)}", flush=True)
        if "++ File exists" in banner or "++ Error" in banner:
            print(f"[-] [XMODEM] XM reported error: {banner}", flush=True)
            return False

        initial_bytes = [pre_handshake] if pre_handshake else []

        def getc(size: int, timeout: int = 1) -> Optional[bytes]:
            if initial_bytes:
                return initial_bytes.pop(0)
            t0 = time.time()
            while time.time() - t0 < timeout:
                chunk = self.serial.read(size)
                if chunk:
                    if chunk == b'C':
                        time.sleep(0.04)
                        peek = self.serial.read(1)
                        if peek and peek != b'K':
                            initial_bytes.append(peek)
                    return chunk
                time.sleep(0.01)
            return None

        def putc(data: bytes, timeout: int = 1) -> int:
            return self.serial.write(data)

        modem = XMODEM(getc, putc, mode="xmodem1k")
        with open(filepath, "rb") as fp:
            success = modem.send(fp, retry=30, timeout=10)

        if not success:
            print(f"[-] [XMODEM] Transfer FAILED for {filename}.", flush=True)
            return False

        time.sleep(0.5)
        if not self.wait_for_prompt(timeout=5.0):
            print(f"[-] [XMODEM] Prompt not observed after {filename}.",
                  flush=True)
            return False

        print(f"[+] [XMODEM] Successfully deployed {filename} to "
              f"{self.target_drive}:.", flush=True)
        return True

    def send_batch(self, filepaths: List[str], erase: bool = True) -> bool:
        """Deploys a list of files sequentially to the target drive."""
        print(f"[*] [XMODEM] Initiating batch transfer of {len(filepaths)} "
              f"files to {self.target_drive}:...", flush=True)
        for idx, fp in enumerate(filepaths, 1):
            print(f"[*] [XMODEM] ({idx}/{len(filepaths)}) Processing {fp}...",
                  flush=True)
            if not self.send_file(fp, erase=erase):
                print(f"[-] [XMODEM] Batch transfer halted on {fp}.",
                      flush=True)
                return False
        print(f"[+] [XMODEM] Batch transfer complete ({len(filepaths)} files).",
              flush=True)
        return True
