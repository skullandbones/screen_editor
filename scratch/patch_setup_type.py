#!/usr/bin/env python3
"""Patch next_cpm_setup.py: add --add-file (prepare) and --type (run)."""
path = "tools/next_cpm_setup.py"
s = open(path).read()

# prepare: --add-file
old = """        if args.autoexec == "cpm":"""
new = """        for extra in args.add_file or []:
            mtools("mcopy", "-o", "-i", target, extra, "::/")
            print(f"[+] Copied {os.path.basename(extra)} to C:/ "
                  "(use IMPORT in CP/M).", flush=True)
        if args.autoexec == "cpm":"""
assert old in s
s = s.replace(old, new, 1)
old = """    pp.add_argument("--autoexec", choices=["cpm", "keep"], default="cpm")"""
new = old + """
    pp.add_argument("--add-file", action="append",
                    help="copy a file to the card root (repeatable)")"""
assert old in s
s = s.replace(old, new, 1)

# run: --type
old = """        if args.headless:
            time.sleep(args.seconds)
            if args.screen:"""
new = """        if args.headless:
            time.sleep(args.seconds)
            for line in args.type or []:
                type_line(sock, line)
                time.sleep(args.type_wait)
            if args.screen:"""
assert old in s
s = s.replace(old, new, 1)
old = """def run(args):"""
new = '''def type_line(sock, text):
    """Type text plus Enter using held key events (ASCII codes)."""
    print(f"[*] Typing: {text!r}", flush=True)
    for ch in text + "\\r":
        code = ord(ch)
        zrcp(sock, f"send-keys-event {code} 1")
        time.sleep(0.25)
        zrcp(sock, f"send-keys-event {code} 0")
        time.sleep(0.15)


def run(args):'''
s = s.replace(old, new, 1)
old = """    rp.add_argument("--screen", help="save a BMP screenshot (headless)")"""
new = old + """
    rp.add_argument("--type", action="append",
                    help="type a line at the prompt (headless, repeatable)")
    rp.add_argument("--type-wait", type=int, default=10,
                    help="seconds to wait after each typed line")"""
assert old in s
s = s.replace(old, new, 1)
open(path, "w").write(s)
print("[+] patched")
