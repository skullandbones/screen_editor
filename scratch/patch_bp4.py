#!/usr/bin/env python3
"""Fix breakpoint syntax in editor_bp.py (unquoted PC=xxxxH)."""
path = "scratch/editor_bp.py"
s = open(path).read()
s = s.replace('''    print(z('set-breakpoint 1 "PC=075BH"'), flush=True)
    print(z("enable-breakpoint 1"), flush=True)
    print(z('set-breakpoint 2 "PC=09F2H"'), flush=True)
    print(z("enable-breakpoint 2"), flush=True)
''', '''    for idx, cond in ((1, "PC=75BH"), (2, "PC=9F2H"), (3, "PC=100H")):
        print(z(f"set-breakpoint {idx} {cond}"), flush=True)
    print(z("get-breakpoints")[:120], flush=True)
''')
s = s.replace("    time.sleep(25)\n", "    time.sleep(25)\n"
              "    print(z(\"get-breakpoints\")[:200], flush=True)\n")
open(path, "w").write(s)
print("[+] patched")
