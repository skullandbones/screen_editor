#!/usr/bin/env python3
"""
check_footprint.py - Automated TPA Headroom & Plugin Footprint Regression Gate

Enforces explicit memory-ceiling and headroom budgets across Z80/CP/M binaries
(SE.COM, SE_NEXT.COM, SEC.COM, SE.NEX, GIT.COM) and all CP/M plugins under
plugins/. Prevents silent TPA/CCP or plugin-slot regressions across commits.
"""

import argparse
import json
import os
import subprocess
import sys

import check_ccp

# Authoritative regression budgets (updated when headroom improves).
# Each entry specifies the maximum permitted runtime top address (max_top)
# and boundary reference (boundary) used to compute headroom.
TARGET_BUDGETS = [
    {
        "name": "SE.COM",
        "kind": "cpm_ccp",
        "binary": "SE.COM",
        "boundary": 0xD000,
        "boundary_label": "CCP",
        "max_top": 0xC700,
        "min_headroom": 2304,
    },
    {
        "name": "SE_NEXT.COM",
        "kind": "cpm_ccp",
        "binary": "SE_NEXT.COM",
        "boundary": 0xD000,
        "boundary_label": "CCP",
        "max_top": 0xCA00,
        "min_headroom": 1536,
    },
    {
        "name": "SEC.COM",
        "kind": "cpm_ccp",
        "binary": "SEC.COM",
        "boundary": 0xD000,
        "boundary_label": "CCP",
        "max_top": 0xCF00,
        "min_headroom": 256,
    },
    {
        "name": "SE.NEX",
        "kind": "nex_map",
        "binary": "SE.NEX",
        "map_file": "SE_NEX.map",
        "boundary": 0xFF00,
        "boundary_label": "SP",
        "max_top": 0xF200,
        "min_headroom": 3328,
    },
    {
        "name": "GIT.COM",
        "kind": "cpm_tpa",
        "binary": "GIT.COM",
        "boundary": 0xD800,
        "boundary_label": "BDOS",
        "max_top": 0x9000,
        "min_headroom": 18432,
    },
]

MIN_PLUGIN_COUNT = 23


def parse_override(raw_items):
    """Parse --override-budget NAME=0xADDR pairs into a dict."""
    overrides = {}
    for item in raw_items or []:
        if "=" not in item:
            raise ValueError(f"Invalid override syntax (expected NAME=ADDR): "
                             f"{item}")
        key, val_str = item.split("=", 1)
        val = int(val_str.strip(), 0)
        overrides[key.strip().upper()] = val
    return overrides


def audit_cpm_ccp_target(repo_root, spec, max_top):
    """Audit a CP/M .COM target using check_ccp.audit_ccp_headroom."""
    bin_path = os.path.join(repo_root, spec["binary"])
    res = check_ccp.audit_ccp_headroom(bin_path, ccp_base=spec["boundary"])
    mem_top = res["bss_end"]
    headroom = res["ccp_headroom"]
    min_hr = spec["boundary"] - max_top
    ok = (
        res["status"] == "PASS"
        and mem_top <= max_top
        and headroom >= min_hr
    )
    return {
        "name": spec["name"],
        "file_size": res["filesize"],
        "mem_top": mem_top,
        "mem_top_hex": f"0x{mem_top:04X}",
        "max_top": max_top,
        "max_top_hex": f"0x{max_top:04X}",
        "boundary_label": spec["boundary_label"],
        "headroom": headroom,
        "min_headroom": min_hr,
        "status": "PASS" if ok else "FAIL",
        "detail": "" if ok else (
            f"mem_top 0x{mem_top:04X} exceeds budget 0x{max_top:04X} "
            f"(headroom {headroom:+d} B < +{min_hr} B)"
        ),
    }


def audit_nex_target(repo_root, spec, max_top):
    """Audit SE.NEX BSS_END against SP=0xFF00 using SE_NEX.map."""
    bin_path = os.path.join(repo_root, spec["binary"])
    map_path = os.path.join(repo_root, spec["map_file"])
    if not os.path.isfile(bin_path):
        raise FileNotFoundError(f"Binary not found: {bin_path}")
    if not os.path.isfile(map_path):
        raise FileNotFoundError(f"Map file not found: {map_path}")
    syms = check_ccp.parse_symbols(map_path, None)
    if "BSS_END" not in syms:
        raise ValueError(f"BSS_END symbol missing from {map_path}")
    mem_top = syms["BSS_END"]
    headroom = spec["boundary"] - mem_top
    min_hr = spec["boundary"] - max_top
    ok = mem_top <= max_top and headroom >= min_hr
    return {
        "name": spec["name"],
        "file_size": os.path.getsize(bin_path),
        "mem_top": mem_top,
        "mem_top_hex": f"0x{mem_top:04X}",
        "max_top": max_top,
        "max_top_hex": f"0x{max_top:04X}",
        "boundary_label": spec["boundary_label"],
        "headroom": headroom,
        "min_headroom": min_hr,
        "status": "PASS" if ok else "FAIL",
        "detail": "" if ok else (
            f"BSS_END 0x{mem_top:04X} exceeds budget 0x{max_top:04X} "
            f"(headroom {headroom:+d} B < +{min_hr} B)"
        ),
    }


def audit_cpm_tpa_target(repo_root, spec, max_top):
    """Audit a standalone CP/M .COM target via check_tpa.py --json."""
    bin_path = os.path.join(repo_root, spec["binary"])
    tpa_script = os.path.join(repo_root, "check_tpa.py")
    proc = subprocess.run(
        [sys.executable, tpa_script, "--json", "--plugins", "none", bin_path],
        capture_output=True,
        text=True,
    )
    if proc.returncode not in (0, 1):
        raise RuntimeError(
            f"check_tpa.py error for {spec['name']}: {proc.stderr.strip()}"
        )
    data = json.loads(proc.stdout)
    mem_top = data["mem_top"]
    headroom = data["headroom_bytes"]
    min_hr = spec["boundary"] - max_top
    ok = (
        data["status"] == "PASS"
        and mem_top <= max_top
        and headroom >= min_hr
    )
    return {
        "name": spec["name"],
        "file_size": data["file_size"],
        "mem_top": mem_top,
        "mem_top_hex": f"0x{mem_top:04X}",
        "max_top": max_top,
        "max_top_hex": f"0x{max_top:04X}",
        "boundary_label": spec["boundary_label"],
        "headroom": headroom,
        "min_headroom": min_hr,
        "status": "PASS" if ok else "FAIL",
        "detail": "" if ok else (
            f"mem_top 0x{mem_top:04X} exceeds budget 0x{max_top:04X} "
            f"(headroom {headroom:+d} B < +{min_hr} B)"
        ),
    }


def audit_plugins(repo_root):
    """Audit all CP/M .PRL/.OVL plugins via check_plugin.py --all --json."""
    plug_script = os.path.join(repo_root, "check_plugin.py")
    proc = subprocess.run(
        [sys.executable, plug_script, "--all", "--json"],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    if proc.returncode not in (0, 1):
        raise RuntimeError(
            f"check_plugin.py error: {proc.stderr.strip()}"
        )
    data = json.loads(proc.stdout)
    total = data["total"]
    failed = data["failed"]
    min_hr_item = None
    for p in data["plugins"]:
        hr = p["headroom_bytes"]
        if min_hr_item is None or hr < min_hr_item["headroom_bytes"]:
            min_hr_item = p
    ok = (
        data["status"] == "PASS"
        and failed == 0
        and total >= MIN_PLUGIN_COUNT
    )
    return {
        "total": total,
        "passed": data["passed"],
        "failed": failed,
        "tightest_plugin": min_hr_item["filename"] if min_hr_item else "N/A",
        "tightest_headroom": (
            min_hr_item["headroom_bytes"] if min_hr_item else 0
        ),
        "status": "PASS" if ok else "FAIL",
    }


def run_audit(repo_root, overrides=None):
    """Run all binary and plugin footprint budget checks."""
    overrides = overrides or {}
    results = []
    for spec in TARGET_BUDGETS:
        max_top = overrides.get(spec["name"].upper(), spec["max_top"])
        kind = spec["kind"]
        if kind == "cpm_ccp":
            res = audit_cpm_ccp_target(repo_root, spec, max_top)
        elif kind == "nex_map":
            res = audit_nex_target(repo_root, spec, max_top)
        elif kind == "cpm_tpa":
            res = audit_cpm_tpa_target(repo_root, spec, max_top)
        else:
            raise ValueError(f"Unknown target kind: {kind}")
        results.append(res)

    plugin_res = audit_plugins(repo_root)
    all_ok = (
        all(r["status"] == "PASS" for r in results)
        and plugin_res["status"] == "PASS"
    )
    return {
        "status": "PASS" if all_ok else "FAIL",
        "targets": results,
        "plugins": plugin_res,
    }


def print_report(report):
    """Print an 80-column footprint and headroom regression table."""
    bar = "=" * 80
    sep = "-" * 80
    print(bar)
    print("  SE Z80 / CP/M Footprint & Headroom Regression Gate")
    print(bar)
    print(
        f"{'Target':<12} {'Disk':>8} {'MemTop':>8} {'Budget':>8} "
        f"{'Headroom':>11} {'Ref':>5}  {'Status':>8}"
    )
    print(sep)
    for r in report["targets"]:
        disk_str = f"{r['file_size']:,}B"
        hr_str = f"{r['headroom']:+,d}B"
        st = f"[ {r['status']} ]"
        print(
            f"{r['name']:<12} {disk_str:>8} {r['mem_top_hex']:>8} "
            f"{r['max_top_hex']:>8} {hr_str:>11} {r['boundary_label']:>5}  "
            f"{st:>8}"
        )
        if r["detail"]:
            print(f"  [-] {r['name']}: {r['detail']}")
    print(sep)
    p = report["plugins"]
    print(
        f"CP/M Plugins : {p['passed']}/{p['total']} PASS "
        f"(tightest: {p['tightest_plugin']} +{p['tightest_headroom']} B) "
        f"[{p['status']}]"
    )
    print(bar)
    print(f"VERDICT: [ {report['status']} ] Footprint regression audit.")
    print(bar)


def main():
    parser = argparse.ArgumentParser(
        description="SE Z80/CP/M footprint and headroom regression gate"
    )
    parser.add_argument(
        "--repo",
        default=os.path.dirname(os.path.abspath(__file__)),
        help="Repository root directory",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON summary",
    )
    parser.add_argument(
        "--override-budget",
        action="append",
        default=[],
        help="Override target max_top budget (e.g. SE.COM=0xC000)",
    )
    args = parser.parse_args()

    try:
        overrides = parse_override(args.override_budget)
        report = run_audit(args.repo, overrides=overrides)
    except Exception as exc:
        print(f"[-] Footprint audit error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(report)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
