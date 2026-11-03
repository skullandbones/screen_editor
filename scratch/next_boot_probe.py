#!/usr/bin/env python3
"""Probe: boot ZEsarUX TBBlue with MMC image, capture text output."""
import os
import subprocess
import sys

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
emu = os.path.join(root, "..", "..", "tools", "zesarux", "zesarux")
mmc = os.path.join(root, "disks", "tbblue.mmc")
vo = sys.argv[1] if len(sys.argv) > 1 else "stdout"
secs = sys.argv[2] if len(sys.argv) > 2 else "20"
cmd = [emu, "--noconfigfile", "--machine", "TBBlue", "--enable-mmc",
       "--enable-divmmc", "--mmc-file", mmc, "--vo", vo, "--ao", "null",
       "--exit-after", secs, "--quickexit"]
print("[*] cmd:", " ".join(cmd), flush=True)
p = subprocess.run(cmd, capture_output=True, text=True, timeout=120,
                   errors="replace")
print("rc", p.returncode)
print("STDOUT tail:\n", p.stdout[-2500:])
print("STDERR tail:\n", p.stderr[-2500:])
