#!/usr/bin/env python3
"""Replace the untested IMPORT instructions in README.md."""
src = open("README.md").read()
old = """1. Launch the editor. `SE_NEXT.COM` sits on the FAT root of the card,
   which CP/M cannot read directly. Copy it into `A:` first (untested):
   ```text
   A>IMPORT SE_NEXT.COM
   A>SE_NEXT
   ```
"""
new = """1. Launch the editor. `SE_NEXT.COM` sits on the FAT root of the card,
   which CP/M cannot read directly. Copy it into `A:` once with
   `IMPORT <nextzxos-file> <cpm-drive>`, then run it (tested; CP/M
   accepts lowercase commands too):
   ```text
   A>IMPORT C:/SE_NEXT.COM A:
   A>SE_NEXT
   ```
   To stage the file and drive this headlessly:
   ```bash
   python3 tools/next_cpm_setup.py prepare --zip cpm3bin_unix.zip \\
       --add-file SE_NEXT.COM
   python3 tools/next_cpm_setup.py run --headless --seconds 60 \\
       --type "IMPORT C:/SE_NEXT.COM A:" --type-wait 12 \\
       --type "SE_NEXT" --type-wait 15 --screen /tmp/next.bmp
   ```
   The editor splash screen is drawn with VT52/VT100 attributes (the
   status bar is highlighted). The text OCR cannot decode the splash
   art, so inspect `/tmp/next.bmp` directly.
"""
assert old in src
open("README.md", "w").write(src.replace(old, new, 1))
print("[+] README.md updated")
