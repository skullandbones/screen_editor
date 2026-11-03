#!/usr/bin/env python3
"""Insert a headless-verification paragraph into README.md."""
src = open("README.md").read()
marker = "Why these steps are needed:\n"
add = """To verify the `A>` prompt without a display (headless), capture the
console as text; the screenshot is decoded locally with the ZX ROM font:

```bash
python3 tools/next_cpm_setup.py run --headless --seconds 60 \\
    --screen /tmp/next.bmp
```

"""
assert marker in src and "headless), capture" not in src
open("README.md", "w").write(src.replace(marker, add + marker, 1))
print("[+] README.md updated")
