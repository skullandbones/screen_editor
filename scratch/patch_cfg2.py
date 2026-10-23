#!/usr/bin/env python3
"""Rewrite config_toggles.py main loop for keys 4,5,3,3,4,ESC."""
path = "scratch/config_toggles.py"
s = open(path).read()
start = s.index("def key(ch):")
new = '''def key(code):
    ns.zrcp(emu.sock, f"send-keys-ascii 250 {code}")
    time.sleep(4)


try:
    ok, _ = emu.wait_for("A>", 120)
    emu.type("SE_NEXT")
    time.sleep(8)
    key(ord("C"))
    show("configure screen")
    for label, code in (("4", ord("4")), ("5", ord("5")), ("3", ord("3")),
                        ("3", ord("3")), ("4", ord("4")), ("ESC", 27)):
        key(code)
        time.sleep(2)
        show(f"after {label}")
finally:
    emu.stop()
'''
open(path, "w").write(s[:start] + new)
print("[+] patched")
