#!/usr/bin/env python3
"""Patch next_cpm_setup.py: capture and OCR the screen after each line."""
path = "tools/next_cpm_setup.py"
s = open(path).read()
old = """            for line in args.type or []:
                type_line(sock, line)
                time.sleep(args.type_wait)
"""
new = """            for n, line in enumerate(args.type or [], 1):
                type_line(sock, line)
                time.sleep(args.type_wait)
                if args.screen and args.shots:
                    shot = f"{args.screen}.{n}.bmp"
                    zrcp(sock, "save-screen " + shot, 3.0)
                    time.sleep(2)
                    rom = os.path.join(os.path.dirname(emu), "48.rom")
                    print(f"[+] Console after line {n} ({shot}):",
                          flush=True)
                    for row, text in bmp_console_ocr.ocr_bmp(shot, rom):
                        print(f"    {row:2d}| {text}", flush=True)
"""
assert old in s
s = s.replace(old, new, 1)
old = """    rp.add_argument("--type-wait", type=int, default=10,"""
new = """    rp.add_argument("--shots", action="store_true",
                    help="save and decode the screen after each typed line")
    rp.add_argument("--type-wait", type=int, default=10,"""
assert old in s
s = s.replace(old, new, 1)
open(path, "w").write(s)
print("[+] patched")
