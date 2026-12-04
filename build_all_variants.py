#!/usr/bin/env python3
"""SE Multi-Variant Build Verification Harness.

Builds all Screen Editor (SE) variants sequentially across Linux native,
CP/M, and ZX Spectrum Next platforms. When any build fails, the harness
records the failure diagnostics, continues to the next variant without
aborting, and displays a comprehensive pass/fail summary table.

Mandatory pre-merge validation gate complying with AGENTS.md house rules.
"""

import argparse
import os
import subprocess
import sys
import time

VARIANTS = [
    {
        "id": "se-linux",
        "name": "Linux Native C (se-linux)",
        "cmd": ["make", "se-linux"],
        "category": "Linux Native",
    },
    {
        "id": "plugins-linux",
        "name": "Linux Dynamic Plugins (.so)",
        "cmd": ["make", "plugins-linux"],
        "category": "Linux Plugins",
    },
    {
        "id": "se-rs",
        "name": "Linux Native Rust (se-rs)",
        "cmd": ["make", "se-rs"],
        "category": "Linux Native",
    },
    {
        "id": "se-pas",
        "name": "Linux Native Free Pascal (se-pas)",
        "cmd": ["make", "se-pas"],
        "category": "Linux Native",
    },
    {
        "id": "se-ada",
        "name": "Linux Native Ada (se-ada)",
        "cmd": ["make", "se-ada"],
        "category": "Linux Native",
    },
    {
        "id": "se-a68",
        "name": "Linux Native Algol 68 (se-a68)",
        "cmd": ["make", "se-a68"],
        "category": "Linux Native",
    },
    {
        "id": "se-go",
        "name": "Linux Native Go (se-go)",
        "cmd": ["make", "se-go"],
        "category": "Linux Native",
    },
    {
        "id": "se-lisp",
        "name": "Linux Native Common Lisp (se-lisp)",
        "cmd": ["make", "se-lisp"],
        "category": "Linux Native",
    },
    {
        "id": "se-pl",
        "name": "Linux Native Perl (se-pl)",
        "cmd": ["make", "se-pl"],
        "category": "Linux Native",
    },
    {
        "id": "se-for",
        "name": "Linux Native Fortran (se-for)",
        "cmd": ["make", "se-for"],
        "category": "Linux Native",
    },
    {
        "id": "se-cpp",
        "name": "Linux Native C++20 (se-cpp)",
        "cmd": ["make", "se-cpp"],
        "category": "Linux Native",
    },
    {
        "id": "se-java",
        "name": "Linux Native Java / JNI (se-java)",
        "cmd": ["make", "se-java"],
        "category": "Linux Native",
    },
    {
        "id": "se-py",
        "name": "Linux Native Python Launcher (se-py)",
        "cmd": ["python3", "-m", "compileall", "-q", "ports/python"],
        "category": "Linux Native",
    },
    {
        "id": "SE.COM",
        "name": "Standard CP/M 2.2/3.0 Z80 (SE.COM)",
        "cmd": ["make", "SE.COM"],
        "category": "CP/M Z80",
    },
    {
        "id": "SEC.COM",
        "name": "CP/M C Semantic Equivalent (SEC.COM)",
        "cmd": ["make", "SEC.COM"],
        "category": "CP/M Z80",
    },
    {
        "id": "SE_NEXT.COM",
        "name": "ZX Spectrum Next CP/M (SE_NEXT.COM)",
        "cmd": ["make", "SE_NEXT.COM"],
        "category": "Next CP/M",
    },
    {
        "id": "se-next-native",
        "name": "ZX Spectrum Next Native (SE.NEX/.se)",
        "cmd": ["make", "se-next-native"],
        "category": "Next Native",
    },
    {
        "id": "plugins",
        "name": "CP/M Overlay Plugins (.PRL/.OVL)",
        "cmd": ["make", "plugins"],
        "category": "CP/M Plugins",
    },
    {
        "id": "GIT.COM",
        "name": "CP/M Standalone Git Utility (GIT.COM)",
        "cmd": ["make", "git-com"],
        "category": "CP/M Z80",
    },
]


def format_error_excerpt(text, max_lines=6):
    """Format and indent trailing lines of compiler error output."""
    if not text:
        return "    (No output captured)"
    raw_lines = text.strip().splitlines()
    lines = [ln.rstrip() for ln in raw_lines if ln.strip()]
    if not lines:
        return "    (No output captured)"
    tail = lines[-max_lines:]
    return "\n".join("    " + ln[:72] for ln in tail)


def run_build(repo_root, variant, stop_on_fail=False):
    """Execute build command for a single SE variant and return metrics."""
    del stop_on_fail  # Unused parameter retained for signature stability
    env = os.environ.copy()
    # Ensure BUILD_SDCC is unset so make does not trigger SDCC compilation
    env.pop("BUILD_SDCC", None)

    cmd = variant["cmd"]
    start_time = time.time()
    try:
        proc = subprocess.run(
            cmd,
            cwd=repo_root,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=300,
        )
        elapsed = time.time() - start_time
        passed = (proc.returncode == 0)
        output = proc.stdout
    except subprocess.TimeoutExpired as exc:
        elapsed = time.time() - start_time
        passed = False
        output = (exc.stdout or "") + "\nBuild timed out after 300s."
    except Exception as exc:
        elapsed = time.time() - start_time
        passed = False
        output = f"Execution error: {exc}"

    return {
        "id": variant["id"],
        "name": variant["name"],
        "category": variant["category"],
        "passed": passed,
        "elapsed": elapsed,
        "output": output,
    }


def parse_args():
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Build all SE variants with pass/fail summary."
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Execute 'make clean' before initiating variant builds.",
    )
    parser.add_argument(
        "--stop-on-fail",
        action="store_true",
        help="Halt build sequence immediately upon the first failure.",
    )
    parser.add_argument(
        "--only",
        type=str,
        default=None,
        help="Comma-separated variant IDs to build (e.g. 'se-linux,se-rs').",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List all recognized SE variant IDs and descriptions.",
    )
    return parser.parse_args()


def main():
    """Main verification harness entry point."""
    args = parse_args()

    if args.list:
        print("Recognized Screen Editor (SE) Build Variants:")
        for v in VARIANTS:
            print(f"  {v['id']:<18} : {v['name']}")
        return 0

    repo_root = os.path.dirname(os.path.abspath(__file__))

    selected_variants = VARIANTS
    if args.only:
        targets = set(t.strip() for t in args.only.split(",") if t.strip())
        selected_variants = [v for v in VARIANTS if v["id"] in targets]
        if not selected_variants:
            print(f"[-] No matching variants: {args.only}", flush=True)
            return 2

    if args.clean:
        print("[*] Performing clean workspace build ('make clean')...",
              flush=True)
        subprocess.run(["make", "clean"], cwd=repo_root, check=False)

    total_variants = len(selected_variants)
    print("=" * 80, flush=True)
    print("        SE Multi-Variant Pre-Merge Build Verification Harness",
          flush=True)
    print("=" * 80, flush=True)
    print(f"[*] Initiating build sequence across {total_variants} "
          f"variants...", flush=True)

    suite_start = time.time()
    results = []

    for idx, variant in enumerate(selected_variants, start=1):
        v_name = variant["name"]
        print(f"[*] Step {idx}/{total_variants}: Building {v_name}...",
              flush=True)
        res = run_build(repo_root, variant, stop_on_fail=args.stop_on_fail)
        results.append(res)

        if res["passed"]:
            print(f"[+] Step {idx}/{total_variants}: {v_name} "
                  f"PASSED in {res['elapsed']:.2f}s.", flush=True)
        else:
            print(f"[-] Step {idx}/{total_variants}: {v_name} "
                  f"FAILED in {res['elapsed']:.2f}s.", flush=True)
            if args.stop_on_fail:
                print("[!] Halting sequence on failure as requested.",
                      flush=True)
                break

    suite_elapsed = time.time() - suite_start
    passed_count = sum(1 for r in results if r["passed"])
    failed_count = total_variants - passed_count

    # Render summary table
    print("\n" + "=" * 80, flush=True)
    print("                 SE Variant Build Verification Summary", flush=True)
    print("=" * 80, flush=True)
    print(f"{'Target ID':<16} {'Platform / Description':<40} "
          f"{'Time':>8} {'Status':>12}", flush=True)
    print("-" * 80, flush=True)

    for r in results:
        status_str = "[ PASS ]" if r["passed"] else "[ FAIL ]"
        print(f"{r['id']:<16} {r['name']:<40} {r['elapsed']:>7.2f}s "
              f"{status_str:>12}", flush=True)

    print("=" * 80, flush=True)
    print(f"Total Targets: {total_variants} | Passed: {passed_count} | "
          f"Failed: {failed_count} | Time: {suite_elapsed:.2f}s",
          flush=True)
    print("=" * 80, flush=True)

    if failed_count > 0:
        print("\nDiagnostic Error Summaries for Failed Targets:", flush=True)
        print("-" * 80, flush=True)
        for r in results:
            if not r["passed"]:
                print(f"[-] Target '{r['id']}' ({r['name']}):", flush=True)
                print(format_error_excerpt(r["output"]), flush=True)
                print("-" * 80, flush=True)
        print(f"[-] Verification FAILED: {failed_count} target(s) failed.",
              flush=True)
        return 1

    print(f"[+] Verification SUCCESS: All {passed_count} targets "
          f"built cleanly!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
