#!/usr/bin/env python3
"""browse_c.py: try several list specs at the open-file prompt."""
path = "scratch/browse_c.py"
s = open(path).read()
start = s.index("    keys(127, 127, 127)")
end = s.index("finally:")
new = '''    for spec in ("*.TXT", "A:", "C1:", "1C:", "C:/", "C:*.*"):
        keys(*[ord(c) for c in spec], 13)
        time.sleep(5)
        show(f"after {spec!r} + Enter")
        keys(32)  # dismiss any dialog / reset
        time.sleep(2)
'''
open(path, "w").write(s[:start] + new + s[end:])
print("[+] patched")
