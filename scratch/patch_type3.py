#!/usr/bin/env python3
"""Patch type_line to send keys in short chunks (ZRCP arg limit)."""
path = "tools/next_cpm_setup.py"
s = open(path).read()
start = s.index("def type_line(sock, text):")
end = s.index("def run(args):")
new = '''def type_line(sock, text):
    """Type text plus Enter with send-keys-ascii, in chunks of 8 keys.

    ZRCP drops keys beyond roughly 19 per command, so long lines are
    split and each chunk is allowed to finish before the next starts.
    """
    print(f"[*] Typing: {text!r}", flush=True)
    codes = [str(ord(c)) for c in text] + ["13"]
    for i in range(0, len(codes), 8):
        chunk = codes[i:i + 8]
        zrcp(sock, "send-keys-ascii 250 " + " ".join(chunk))
        time.sleep(0.9 * len(chunk) + 1.5)


'''
open(path, "w").write(s[:start] + new + s[end:])
print("[+] patched")
