#!/usr/bin/env python3
"""Patch next_cpm_setup.py type_line to use send-keys-ascii (time first)."""
path = "tools/next_cpm_setup.py"
s = open(path).read()
start = s.index("def type_line(sock, text):")
end = s.index("def run(args):")
new = '''def type_line(sock, text):
    """Type text plus Enter with ZRCP send-keys-ascii (250 ms per key)."""
    print(f"[*] Typing: {text!r}", flush=True)
    codes = " ".join(str(ord(c)) for c in text) + " 13"
    zrcp(sock, f"send-keys-ascii 250 {codes}")
    time.sleep(0.5 * (len(text) + 3) + 2)


'''
open(path, "w").write(s[:start] + new + s[end:])
print("[+] patched")
