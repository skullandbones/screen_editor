#!/usr/bin/env python3
"""
test_footprint_budget.py - Automated Footprint & Headroom Regression Test

Validates check_footprint.py across all Z80/CP/M binaries and CP/M plugins,
including positive budget enforcement and negative regression detection.
"""

import json
import os
import subprocess
import sys
import time


def run_suite():
    t0 = time.time()
    script_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(script_dir)
    gate = os.path.join(repo_root, "check_footprint.py")
    tpa = os.path.join(repo_root, "check_tpa.py")

    # Step 1: Run footprint gate in default table mode
    print("[*] Step 1: Running check_footprint.py table audit...", flush=True)
    res1 = subprocess.run(
        [sys.executable, gate],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    if res1.returncode != 0 or "[ PASS ]" not in res1.stdout:
        print(
            f"[-] Step 1: Footprint gate failed (rc={res1.returncode}). "
            f"Buffer: {repr(res1.stdout[-300:] + res1.stderr[-200:])}",
            flush=True,
        )
        return False
    print("[+] Step 1: Footprint gate table audit passed.", flush=True)

    # Step 2: Verify JSON output and cross-check SE.COM against check_tpa.py
    print("[*] Step 2: Auditing JSON report against check_tpa.py...",
          flush=True)
    res2 = subprocess.run(
        [sys.executable, gate, "--json"],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    res_tpa = subprocess.run(
        [sys.executable, tpa, "--json", os.path.join(repo_root, "SE.COM")],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    if res2.returncode != 0 or res_tpa.returncode != 0:
        print(
            f"[-] Step 2: JSON execution failed. "
            f"Buffer: {repr(res2.stderr + res_tpa.stderr)}",
            flush=True,
        )
        return False
    rep = json.loads(res2.stdout)
    tpa_rep = json.loads(res_tpa.stdout)
    se_entry = next(
        (t for t in rep["targets"] if t["name"] == "SE.COM"), None
    )
    if (
        se_entry is None
        or se_entry["mem_top"] != tpa_rep["mem_top"]
        or se_entry["mem_top"] > 0xC600
    ):
        print(
            f"[-] Step 2: SE.COM footprint mismatch or regression. "
            f"Buffer: {repr(se_entry)}",
            flush=True,
        )
        return False
    if rep["plugins"]["failed"] != 0 or rep["plugins"]["total"] < 23:
        print(
            f"[-] Step 2: Plugin footprint check failed. "
            f"Buffer: {repr(rep['plugins'])}",
            flush=True,
        )
        return False
    print(
        f"[+] Step 2: JSON report verified (SE.COM {se_entry['mem_top_hex']}, "
        f"{rep['plugins']['passed']}/{rep['plugins']['total']} plugins PASS).",
        flush=True,
    )

    # Step 3: Negative test - tighten SE.COM budget and assert FAIL
    print("[*] Step 3: Verifying negative regression detection...", flush=True)
    res3 = subprocess.run(
        [sys.executable, gate, "--override-budget", "SE.COM=0xC000"],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    if res3.returncode != 1 or "[ FAIL ]" not in res3.stdout:
        print(
            f"[-] Step 3: Tightened budget did not trigger FAIL "
            f"(rc={res3.returncode}). Buffer: {repr(res3.stdout[-300:])}",
            flush=True,
        )
        return False
    print("[+] Step 3: Regression gate rejected synthetic SE.COM overflow.",
          flush=True)

    elapsed = time.time() - t0
    print(
        f"[+] All Footprint Budget Regression tests PASSED in {elapsed:.2f}s!",
        flush=True,
    )
    return True


if __name__ == "__main__":
    sys.exit(0 if run_suite() else 1)
