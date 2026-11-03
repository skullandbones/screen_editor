#!/usr/bin/env python3
"""List contents of a zip file: name and size."""
import sys
import zipfile

with zipfile.ZipFile(sys.argv[1]) as z:
    for i in z.infolist():
        print(f"{i.file_size:8d}  {i.filename}")
