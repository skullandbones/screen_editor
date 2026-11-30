"""RC2014 Hardware Controller for RomWBW CP/M 2.2.

Orchestrates hardware power cycling, RomWBW boot selection ('2'),
Drive A: switch, 'SUBMIT SE.SUB' partition mounting, and prompt synchronization
at Drive J: on CompactFlash storage.
"""

import re
import time
from typing import Optional, Tuple

from .pdu_manager import PDUManager
from .serial_driver import SerialDriver


class RC2014Controller:
    """Manages boot state transitions and execution on RC2014 hardware."""

    def __init__(
        self,
        serial_driver: SerialDriver,
        pdu_manager: Optional[PDUManager] = None,
        target_drive: str = "J:",
    ) -> None:
        self.serial = serial_driver
        self.pdu = pdu_manager or PDUManager()
        self.target_drive = target_drive.upper().rstrip(":")

    @property
    def expected_prompt(self) -> bytes:
        return f"{self.target_drive}>".encode("ascii")

    def exit_running_se(self, timeout: float = 5.0) -> bool:
        """Exits running SE.COM session via Ctrl+Q and discard confirmation."""
        print("[*] [Exit-SE] Sending Ctrl+Q and handling save confirmation...",
              flush=True)
        self.serial.drain(0.2)
        # Send Ctrl+Q (0x11) directly without ESC (ESC jumps to splash)
        self.serial.write(b"\x11")

        t0 = time.time()
        buf = bytearray()
        sent_discard = False
        while time.time() - t0 < timeout:
            chunk = self.serial.read_all()
            if chunk:
                buf.extend(chunk)
                if (b"Exiting" in buf or b"Returned to CP/M" in buf
                        or self.expected_prompt in buf):
                    time.sleep(0.2)
                    buf.extend(self.serial.read_all())
                    break
                if (not sent_discard and
                        (b"Save changes?" in buf or b"Unsaved" in buf)):
                    time.sleep(0.25)
                    self.serial.write(b"N")
                    sent_discard = True
            time.sleep(0.05)

        if not sent_discard and self.expected_prompt not in buf:
            # Fallback if currently on Splash or modal dialog
            self.serial.write(b"N")
            time.sleep(0.3)
            self.serial.write(b"\r\n")
            time.sleep(0.3)

        self.serial.reset_buffers()
        print("[+] [Exit-SE] Editor exit sequence dispatched.", flush=True)
        return True

    def cold_boot(
        self,
        timeout: float = 30.0,
    ) -> bool:
        """Cold boots RC2014 via PDU, selects CP/M 2.2, and mounts Drive J:."""
        print("[*] Step 1: Initiating PDU power cycle on RC2014...", flush=True)
        if not self.pdu.reboot(settle_delay=3.0):
            print("[-] Step 1: Failed to cycle power via PDU.", flush=True)
            return False
        print("[+] Step 1: Hardware power cycle applied.", flush=True)

        if not self.serial.is_open:
            self.serial.open()

        self.serial.reset_buffers()

        # Step 2: Detect RomWBW bootloader prompt
        print("[*] Step 2: Waiting for RomWBW boot prompt ('Boot [')...",
              flush=True)
        t0 = time.time()
        boot_detected = False
        buf = bytearray()
        last_poke = time.time()

        while time.time() - t0 < timeout:
            chunk = self.serial.read_all()
            if chunk:
                buf.extend(chunk)
                if b"Boot [" in buf or b"Boot [H=Help]:" in buf:
                    boot_detected = True
                    break
            else:
                if time.time() - last_poke > 2.0:
                    self.serial.write(b"\r")
                    last_poke = time.time()
                time.sleep(0.1)

        if not boot_detected:
            print(f"[-] Step 2: RomWBW prompt not detected in {timeout:.1f}s. "
                  f"Buffer: {repr(bytes(buf)[-200:])}", flush=True)
            return False
        print("[+] Step 2: RomWBW bootloader prompt detected.", flush=True)
        time.sleep(0.3)

        # Step 3: Send '2' to boot CP/M 2.2
        print("[*] Step 3: Booting CP/M 2.2 (sending '2')...", flush=True)
        self.serial.reset_buffers()
        self.serial.write(b"2\r")

        # Step 4: Wait for initial CP/M prompt
        t0 = time.time()
        cpm_booted = False
        buf = bytearray()
        prompt_re = re.compile(rb"[A-P]>")
        while time.time() - t0 < 30.0:
            chunk = self.serial.read_all()
            if chunk:
                buf.extend(chunk)
                if prompt_re.search(buf):
                    cpm_booted = True
                    break
            time.sleep(0.05)

        if not cpm_booted:
            print(f"[-] Step 4: CP/M 2.2 prompt not detected. "
                  f"Buffer: {repr(bytes(buf)[-200:])}", flush=True)
            return False
        print("[+] Step 4: CP/M 2.2 boot prompt reached.", flush=True)
        time.sleep(0.3)

        # Step 5: Switch to Drive A:
        print("[*] Step 5: Ensuring Drive A: active ('A:\\r')...", flush=True)
        self.serial.reset_buffers()
        self.serial.write(b"A:\r")
        out_a = self.serial.read_until(b"A>", timeout=5.0)
        if b"A>" not in out_a:
            print("[-] Step 5: Drive A> unconfirmed, proceeding with caution.",
                  flush=True)
        else:
            print("[+] Step 5: Drive A: active.", flush=True)

        # Step 6: Execute SUBMIT SE.SUB on A:
        print(f"[*] Step 6: Executing 'SUBMIT SE.SUB' to assign Drive "
              f"{self.target_drive}:...", flush=True)
        self.serial.reset_buffers()
        self.serial.write(b"SUBMIT SE.SUB\r")

        out_sub = self.serial.read_until(self.expected_prompt, timeout=25.0)
        if self.expected_prompt not in out_sub:
            print(f"[-] Step 6: Prompt {self.target_drive}> not reached after "
                  f"SUBMIT SE.SUB. Buffer: {repr(out_sub[-200:])}", flush=True)
            return False

        print(f"[+] Step 6: SUBMIT SE.SUB done! Drive {self.target_drive}: "
              f"active.", flush=True)
        self.serial.reset_buffers()
        return True

    def ping_prompt(self, max_retries: int = 3, timeout: float = 3.0) -> bool:
        """Pings CCP console and confirms target drive prompt."""
        print(f"[*] [Ping] Pinging CP/M console for {self.target_drive}> "
              f"prompt...", flush=True)
        self.serial.reset_buffers()

        for attempt in range(1, max_retries + 1):
            self.serial.write(b"\r\n")
            time.sleep(0.3)
            self.serial.write(f"{self.target_drive}:\r".encode("ascii"))

            out = self.serial.read_until(self.expected_prompt, timeout=timeout)
            if self.expected_prompt in out:
                print(f"[+] [Ping] CP/M prompt confirmed: Drive "
                      f"{self.target_drive}: active.", flush=True)
                self.serial.reset_buffers()
                return True

            print(f"[-] [Ping] Attempt {attempt}/{max_retries} timed out. "
                  f"Retrying...", flush=True)
            self.serial.reset_buffers()

        print(f"[-] [Ping] Failed to confirm {self.target_drive}> after "
              f"{max_retries} attempts.", flush=True)
        return False

    def execute_command(
        self,
        command: str,
        timeout: float = 10.0,
    ) -> Tuple[bool, str]:
        """Executes a command line on CP/M and returns captured output."""
        print(f"[*] [Exec] Sending command: '{command}'...", flush=True)
        self.serial.reset_buffers()
        cmd_bytes = command.strip().encode("ascii") + b"\r"
        self.serial.write(cmd_bytes)

        out = self.serial.read_until(self.expected_prompt, timeout=timeout)
        success = self.expected_prompt in out
        decoded = out.decode("ascii", errors="replace")
        if success:
            print(f"[+] [Exec] Command completed: '{command}'.", flush=True)
        else:
            print(f"[-] [Exec] Command timed out waiting for prompt. "
                  f"Buffer: {repr(out[-200:])}", flush=True)
        return success, decoded
