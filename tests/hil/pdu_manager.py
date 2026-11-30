"""PDU Manager for APC AP7920 Switched Rack PDU.

Controls AC power to the RC2014 hardware test rig over SNMPv1 / CLI.
Integrates with /home/dean/projects/tcs/wip/antigravity/projects/apc_control/.
"""

import json
import os
import subprocess
import sys
import time
from typing import Any, Dict, Optional


APC_DIR = "/home/dean/projects/tcs/wip/antigravity/projects/apc_control"
APC_CTL = os.path.join(APC_DIR, "apc_ctl.py")
DEFAULT_PDU_HOST = "192.168.1.105"
DEFAULT_OUTLET = "1"


class PDUManager:
    """Manages power state transitions for the RC2014 CP/M target."""

    def __init__(
        self,
        host: str = DEFAULT_PDU_HOST,
        outlet: str = DEFAULT_OUTLET,
        apc_script: str = APC_CTL,
    ) -> None:
        self.host = host
        self.outlet = str(outlet)
        self.apc_script = apc_script

    def _run_cli(self, args: list[str]) -> subprocess.CompletedProcess:
        """Executes apc_ctl.py with specified arguments."""
        cmd = [sys.executable, self.apc_script, "--host", self.host] + args
        return subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )

    def get_status(self) -> Optional[Dict[str, Any]]:
        """Queries PDU status as structured JSON."""
        res = self._run_cli(["status", "--json"])
        if res.returncode != 0:
            print(f"[-] [PDU] Failed to query status: {res.stderr.strip()}",
                  flush=True)
            return None
        try:
            return json.loads(res.stdout)
        except json.JSONDecodeError as exc:
            print(f"[-] [PDU] JSON decode error: {exc}", flush=True)
            return None

    def is_outlet_on(self, outlet: Optional[str] = None) -> bool:
        """Returns True if the target outlet is currently ON."""
        target = str(outlet or self.outlet)
        status = self.get_status()
        if not status or "outlets" not in status:
            return False
        for entry in status["outlets"]:
            matched_num = str(entry.get("number")) == target
            matched_name = entry.get("name") == target
            if matched_num or matched_name:
                return entry.get("state", "").lower() == "on"
        return False

    def power_on(self, outlet: Optional[str] = None) -> bool:
        """Powers ON the target outlet."""
        target = str(outlet or self.outlet)
        print(f"[*] [PDU] Powering ON outlet {target}...", flush=True)
        res = self._run_cli(["on", target])
        if res.returncode == 0:
            print(f"[+] [PDU] Outlet {target} is now ON.", flush=True)
            return True
        print(f"[-] [PDU] Failed to power ON outlet {target}: "
              f"{res.stderr.strip()}", flush=True)
        return False

    def power_off(self, outlet: Optional[str] = None) -> bool:
        """Powers OFF the target outlet."""
        target = str(outlet or self.outlet)
        print(f"[*] [PDU] Powering OFF outlet {target}...", flush=True)
        res = self._run_cli(["off", target])
        if res.returncode == 0:
            print(f"[+] [PDU] Outlet {target} is now OFF.", flush=True)
            return True
        print(f"[-] [PDU] Failed to power OFF outlet {target}: "
              f"{res.stderr.strip()}", flush=True)
        return False

    def reboot(
        self,
        outlet: Optional[str] = None,
        settle_delay: float = 3.0,
    ) -> bool:
        """Reboots the target outlet and waits for power to stabilize."""
        target = str(outlet or self.outlet)
        print(f"[*] [PDU] Triggering cold reboot on outlet {target}...",
              flush=True)
        res = self._run_cli(["reboot", target])
        if res.returncode != 0:
            print(f"[-] [PDU] Reboot command failed: {res.stderr.strip()}",
                  flush=True)
            return False

        print(f"[*] [PDU] Waiting {settle_delay:.1f}s for power settle...",
              flush=True)
        time.sleep(settle_delay)
        print(f"[+] [PDU] Cold reboot sequence complete on outlet {target}.",
              flush=True)
        return True
