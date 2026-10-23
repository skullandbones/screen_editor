#!/usr/bin/env python3
"""Let tests pass extra emulator flags via NEXT_EMU_EXTRA."""
path = "tests/test_next_cpm_open_c_drive.py"
s = open(path).read()
old = """             "--remoteprotocol-port", str(PORT)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)"""
new = """             "--remoteprotocol-port", str(PORT)]
            + os.environ.get("NEXT_EMU_EXTRA", "").split(),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)"""
assert old in s
open(path, "w").write(s.replace(old, new, 1))
print("[+] patched")
