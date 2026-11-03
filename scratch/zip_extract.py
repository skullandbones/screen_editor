#!/usr/bin/env python3
"""Extract a zip file: zip_extract.py <zip> <outdir>."""
import sys
import zipfile

with zipfile.ZipFile(sys.argv[1]) as z:
    z.extractall(sys.argv[2])
    print(f"[+] extracted {len(z.namelist())} files to {sys.argv[2]}")
