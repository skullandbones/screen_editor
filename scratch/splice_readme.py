#!/usr/bin/env python3
"""Replace README.md lines 274-295 with scratch/readme_new.txt."""
lines = open("README.md").read().split("\n")
new = open("scratch/readme_new.txt").read().rstrip("\n").split("\n") + [""]
assert lines[273].startswith("### 2. Running Next CP/M"), lines[273]
assert lines[295].startswith("### 3. Automated"), lines[295]
out = lines[:273] + new + lines[295:]
open("README.md", "w").write("\n".join(out))
print("[+] README.md updated")
