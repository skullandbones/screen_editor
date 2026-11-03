#!/usr/bin/env python3
"""Use chunked typing in editor_bp.py (raw 19-key command was truncated)."""
path = "scratch/editor_bp.py"
s = open(path).read()
start = s.index("    ns.zrcp(emu.sock, \"send-keys-ascii 250 \" + \" \".join(")
end = s.index("    time.sleep(25)")
s = s[:start] + '    emu.type("SE_NEXT SAMPLE.TXT")\n' + s[end:]
open(path, "w").write(s)
print("[+] patched")
