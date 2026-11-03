#!/usr/bin/env python3
"""browse_c.py: clear the A0: prefix with backspaces before typing C:."""
path = "scratch/browse_c.py"
s = open(path).read()
start = s.index("    keys(ord(\"C\"), ord(\":\"), 13)")
end = s.index("finally:")
new = '''    keys(127, 127, 127)
    show("after 3x DEL (127)")
    keys(8, 8, 8)
    show("after 3x BS (8)")
    keys(ord("C"), ord(":"), 13)
    time.sleep(6)
    show("after C: + Enter")
'''
open(path, "w").write(s[:start] + new + s[end:])
print("[+] patched")
