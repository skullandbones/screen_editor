#!/usr/bin/env python3
"""Rewrite editor_control.py main sequence: one key at a time."""
path = "scratch/editor_control.py"
s = open(path).read()
start = s.index("    keys(emu, ord(\"Z\"), ord(\"Y\"))")
end = s.index("finally:")
new = '''    for label, code in (("Ctrl+X down", 24), ("Ctrl+T bottom", 20),
                        ("Ctrl+G top", 7), ("type 'k'", ord("k")),
                        ("type 'm'", ord("m"))):
        keys(emu, code)
        show(emu, label)
'''
open(path, "w").write(s[:start] + new + s[end:])
print("[+] patched")
