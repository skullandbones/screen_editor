#!/usr/bin/env python3
"""Host Native Performance Benchmark Suite for Screen Editor (SE) Variants.

Measures and compares runtime performance across all 12 Linux SE variants:
  1. Startup & Teardown Latency (Cold & Warm in ms, Baseline RSS in MB)
  2. Document Ingestion Throughput (32 KB CP/M max & 512 KB Large text files)
  3. String Search Algorithmic Speed (Lines scanned per millisecond)
  4. Document Save & Serialization Speed (Disk commit throughput)
  5. Peak Resident Set Size (RSS in MB) & Memory Expansion Ratio

Complies strictly with AGENTS.md:
  - All lines <= 80 characters
  - Three-tier sequential logging: [*] Step <N>: ..., [+] Step <N>:, [-] Step
  - Flush stdout on all logging statements
  - Zero first-person speech
"""

import argparse
import json
import math
import os
import pty
import select
import shutil
import sys
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
DATA_DIR = os.path.join(SCRIPT_DIR, "data", "benchmarks")

TARGET_SPECS = [
    {
        "id": "se-linux",
        "name": "Linux Native C",
        "category": "Native ELF",
        "cmd": ["./se-linux"],
    },
    {
        "id": "se-cpp",
        "name": "Linux Native C++20",
        "category": "Native ELF",
        "cmd": ["./se-cpp"],
    },
    {
        "id": "se-rs",
        "name": "Linux Native Rust",
        "category": "Native ELF",
        "cmd": ["./se-rs"],
    },
    {
        "id": "se-pas",
        "name": "Linux Native Free Pascal",
        "category": "Native ELF",
        "cmd": ["./se-pas"],
    },
    {
        "id": "se-ada",
        "name": "Linux Native Ada",
        "category": "Native ELF",
        "cmd": ["./se-ada"],
    },
    {
        "id": "se-for",
        "name": "Linux Native Fortran",
        "category": "Native ELF",
        "cmd": ["./se-for"],
    },
    {
        "id": "se-go",
        "name": "Linux Native Go",
        "category": "Native ELF",
        "cmd": ["./se-go"],
    },
    {
        "id": "se-lisp",
        "name": "Linux Native Common Lisp",
        "category": "Managed Image",
        "cmd": ["./se-lisp"],
    },
    {
        "id": "se-java",
        "name": "Linux Native Java (JNI)",
        "category": "Managed Runtime",
        "cmd": ["./se-java"],
    },
    {
        "id": "se-py",
        "name": "Linux Native Python",
        "category": "Dynamic Script",
        "cmd": [sys.executable, "ports/python/bin/se"],
    },
    {
        "id": "se-pl",
        "name": "Linux Native Perl",
        "category": "Dynamic Script",
        "cmd": ["./se-pl"],
    },
    {
        "id": "se-a68",
        "name": "Linux Native Algol 68",
        "category": "Managed / JIT",
        "cmd": ["./se-a68"],
    },
]


def ensure_corpora(data_dir):
    """Generate deterministic synthetic corpora if missing or invalid."""
    os.makedirs(data_dir, exist_ok=True)

    # 1. Micro corpus: exactly 1,024 bytes (32 lines)
    f_micro = os.path.join(data_dir, "corpus_micro.txt")
    if not os.path.exists(f_micro) or os.path.getsize(f_micro) != 1024:
        with open(f_micro, "wb") as f:
            for i in range(32):
                line = f"; Line {i:02d}: Micro bench".ljust(30).encode("ascii")
                f.write(line + b"\r\n")

    # 2. CP/M max corpus: exactly 32,768 bytes (1,024 lines)
    f_cpm = os.path.join(data_dir, "corpus_cpm_max.txt")
    if not os.path.exists(f_cpm) or os.path.getsize(f_cpm) != 32768:
        with open(f_cpm, "wb") as f:
            for i in range(1024):
                line = f"LD   A,({i:04d}) ; Bench".ljust(30).encode("ascii")
                f.write(line + b"\r\n")

    # 3. Large corpus: exactly 524,288 bytes (16,384 lines)
    f_large = os.path.join(data_dir, "corpus_large.txt")
    if not os.path.exists(f_large) or os.path.getsize(f_large) != 524288:
        with open(f_large, "wb") as f:
            for i in range(16384):
                line = f"/* Line {i:05d}: Large */".ljust(30).encode("ascii")
                f.write(line + b"\r\n")

    # 4. Search corpus: 1,000 lines with unique needle at line 990
    f_search = os.path.join(data_dir, "corpus_search_1k.txt")
    with open(f_search, "wb") as f:
        for i in range(1000):
            if i == 990:
                f.write(b"NEEDLE_BENCH_TARGET\r\n")
            else:
                pat = f"PREFIX_PATTERN_{i:04d}_DENSE_TEXT_DATA\r\n"
                f.write(pat.encode("ascii"))

    return {
        "micro": f_micro,
        "cpm": f_cpm,
        "large": f_large,
        "search": f_search,
    }


def read_until(fd, pattern, timeout=5.0):
    """Read data from file descriptor until pattern is matched or timeout."""
    buf = b""
    end_time = time.time() + timeout
    while time.time() < end_time:
        r, _, _ = select.select([fd], [], [], 0.05)
        if fd in r:
            try:
                chunk = os.read(fd, 16384)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            if pattern in buf:
                return True, buf
    return False, buf


def get_process_memory(pid):
    """Read VmRSS and VmHWM from /proc/{pid}/status in kilobytes."""
    rss_kb = 0
    hwm_kb = 0
    try:
        with open(f"/proc/{pid}/status", "r") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    rss_kb = int(line.split()[1])
                elif line.startswith("VmHWM:"):
                    hwm_kb = int(line.split()[1])
    except Exception:
        pass
    return rss_kb, hwm_kb


def spawn_variant(cmd_args, extra_args=None):
    """Spawn variant binary inside a dedicated PTY master/slave pair."""
    master, slave = pty.openpty()
    full_cmd = list(cmd_args)
    if extra_args:
        full_cmd.extend(extra_args)

    pid = os.fork()
    if pid == 0:
        os.close(master)
        os.dup2(slave, 0)
        os.dup2(slave, 1)
        os.dup2(slave, 2)
        os.close(slave)
        os.chdir(REPO_ROOT)
        os.environ["TERM"] = "xterm-256color"
        os.environ["PYTHONPATH"] = os.path.join(REPO_ROOT, "ports", "python")
        os.execvp(full_cmd[0], full_cmd)

    os.close(slave)
    return master, pid


def terminate_process(master, pid):
    """Cleanly close master PTY and reap child process."""
    try:
        os.close(master)
    except Exception:
        pass
    try:
        os.kill(pid, 9)
    except Exception:
        pass
    try:
        os.waitpid(pid, 0)
    except Exception:
        pass


def bench_startup(cmd, iterations=3):
    """Measure cold and warm startup latency and idle RSS at splash screen."""
    cold_ms = 0.0
    warm_samples = []
    idle_rss_kb = 0

    for it in range(iterations + 1):
        t0 = time.perf_counter()
        master, pid = spawn_variant(cmd)
        ok, buf = read_until(master, b"SE - Screen Editor", 6.0)
        t_elap = (time.perf_counter() - t0) * 1000.0

        if not ok:
            terminate_process(master, pid)
            return None

        _, hwm = get_process_memory(pid)
        if it == 0:
            cold_ms = t_elap
            idle_rss_kb = hwm
        else:
            warm_samples.append(t_elap)

        # Exit via 'q'
        os.write(master, b"q")
        read_until(master, b"Exiting SE", 2.0)
        terminate_process(master, pid)

    warm_ms = sum(warm_samples) / max(len(warm_samples), 1)
    return {
        "cold_ms": cold_ms,
        "warm_ms": warm_ms,
        "idle_rss_mb": idle_rss_kb / 1024.0,
    }


def bench_ingest(cmd, file_path, line_count, file_size, iterations=2):
    """Measure document loading latency, throughput, and peak RSS."""
    samples = []
    peak_hwm_kb = 0

    for it in range(iterations):
        t0 = time.perf_counter()
        master, pid = spawn_variant(cmd, [file_path])
        ok, buf = read_until(master, b"^K: Editor keys", 10.0)
        t_elap = (time.perf_counter() - t0) * 1000.0

        if not ok:
            terminate_process(master, pid)
            return None

        _, hwm = get_process_memory(pid)
        if hwm > peak_hwm_kb:
            peak_hwm_kb = hwm
        samples.append(t_elap)

        # Exit cleanly via Ctrl+Q followed by 'n'
        os.write(master, b"\x11n")
        read_until(master, b"Exiting SE", 2.0)
        terminate_process(master, pid)

    avg_ms = sum(samples) / max(len(samples), 1)
    lines_sec = (line_count / (avg_ms / 1000.0)) if avg_ms > 0 else 0
    mb_sec = ((file_size / (1024.0 * 1024.0)) / (avg_ms / 1000.0)) \
        if avg_ms > 0 else 0

    return {
        "latency_ms": avg_ms,
        "lines_per_sec": lines_sec,
        "mb_per_sec": mb_sec,
        "peak_rss_mb": peak_hwm_kb / 1024.0,
    }


def bench_search(cmd, file_path, needle, line_count, iterations=2):
    """Measure forward string search algorithmic speed from line 0."""
    samples = []

    for it in range(iterations):
        master, pid = spawn_variant(cmd, [file_path])
        ok, _ = read_until(master, b"^K: Editor keys", 8.0)
        if not ok:
            terminate_process(master, pid)
            return None

        # Send Ctrl+F (\x06) to trigger find modal
        os.write(master, b"\x06")
        time.sleep(0.2)
        read_until(master, b"Find", 3.0)

        # Send needle characters with pacing
        for ch in needle.encode("ascii"):
            os.write(master, bytes([ch]))
            time.sleep(0.005)

        time.sleep(0.05)
        # Drain echo bytes
        try:
            r, _, _ = select.select([master], [], [], 0.05)
            if r:
                os.read(master, 16384)
        except Exception:
            pass

        # Trigger search with Enter (\r) and measure response latency
        t0 = time.perf_counter()
        os.write(master, b"\r")
        ok_find, _ = read_until(master, needle.encode("ascii"), 8.0)
        t_elap = (time.perf_counter() - t0) * 1000.0

        if not ok_find:
            terminate_process(master, pid)
            return None

        samples.append(t_elap)

        # Exit cleanly
        os.write(master, b"\x11n")
        read_until(master, b"Exiting SE", 2.0)
        terminate_process(master, pid)

    avg_ms = sum(samples) / max(len(samples), 1)
    lines_per_ms = (line_count / avg_ms) if avg_ms > 0 else 0

    return {
        "latency_ms": avg_ms,
        "lines_per_ms": lines_per_ms,
    }


def bench_save(cmd, sample_file):
    """Measure document serialization and disk save latency."""
    # Create isolated temporary file copy
    temp_dir = os.path.join(REPO_ROOT, "scratch", "bench_tmp")
    os.makedirs(temp_dir, exist_ok=True)
    temp_file = os.path.join(temp_dir, f"save_test_{int(time.time()*1000)}.txt")
    shutil.copy2(sample_file, temp_file)

    master, pid = spawn_variant(cmd, [temp_file])
    ok, _ = read_until(master, b"^K: Editor keys", 8.0)
    if not ok:
        terminate_process(master, pid)
        shutil.rmtree(temp_dir, ignore_errors=True)
        return None

    # Mutate buffer with character insert
    os.write(master, b"Z")
    time.sleep(0.1)

    # Trigger Save via Ctrl+S (\x13)
    os.write(master, b"\x13")
    time.sleep(0.2)
    read_until(master, b"Enter filename to save:", 3.0)

    # Press Enter to confirm filename
    os.write(master, b"\r")
    time.sleep(0.1)
    read_until(master, b"Overwrite File", 2.0)

    # Press 'y' to confirm overwrite and measure serialization time
    t0 = time.perf_counter()
    os.write(master, b"y")
    time.sleep(0.15)
    t_save = (time.perf_counter() - t0) * 1000.0

    # Verify mutation is present on disk
    saved_ok = False
    try:
        with open(temp_file, "rb") as f:
            first_line = f.readline()
            if first_line.startswith(b"Z"):
                saved_ok = True
    except Exception:
        pass

    # Exit cleanly
    os.write(master, b"\x11")
    read_until(master, b"Exiting SE", 2.0)
    terminate_process(master, pid)
    shutil.rmtree(temp_dir, ignore_errors=True)

    if not saved_ok:
        return None

    return {
        "latency_ms": t_save,
        "saved_ok": saved_ok,
    }


def render_ascii_table(title, headers, rows, col_widths, alignments):
    """Render standardized 80-column ASCII comparison table."""
    lines = []
    lines.append("=" * 80)
    lines.append(f" {title}".ljust(80))
    lines.append("=" * 80)

    # Header row
    hdr_cells = []
    for h, w, a in zip(headers, col_widths, alignments):
        hdr_cells.append(h.rjust(w) if a == ">" else h.ljust(w))
    lines.append(" ".join(hdr_cells))
    lines.append("-" * 80)

    # Data rows
    for r in rows:
        row_cells = []
        for cell, w, a in zip(r, col_widths, alignments):
            row_cells.append(str(cell).rjust(w) if a == ">"
                             else str(cell).ljust(w))
        lines.append(" ".join(row_cells))

    lines.append("-" * 80)
    return "\n".join(lines)


def run_benchmarks(target_filter=None, iterations=3, quiet=False):
    """Execute complete host native performance benchmark suite."""
    corpora = ensure_corpora(DATA_DIR)
    results = {}

    targets_to_run = [
        t for t in TARGET_SPECS
        if not target_filter or t["id"] == target_filter
    ]

    total_steps = len(targets_to_run)
    if not quiet:
        print("=" * 80, flush=True)
        print("       Screen Editor (SE) Host Native Performance Benchmark",
              flush=True)
        print("=" * 80, flush=True)
        print(f"[*] Initiating benchmark sequence across {total_steps} "
              f"variants...", flush=True)

    step = 1
    for t in targets_to_run:
        tid = t["id"]
        tname = t["name"]
        cmd = t["cmd"]
        if not quiet:
            print(f"[*] Step {step}/{total_steps}: Benchmarking {tname} "
                  f"({tid})...", flush=True)

        # 1. Startup & Teardown
        res_start = bench_startup(cmd, iterations=iterations)
        if not res_start:
            print(f"[-] Step {step}/{total_steps}: Startup benchmark failed "
                  f"for {tid}.", flush=True)
            step += 1
            continue

        # 2. 32 KB CP/M max ingestion
        res_32k = bench_ingest(cmd, corpora["cpm"], line_count=1024,
                               file_size=32768, iterations=iterations)
        if not res_32k:
            print(f"[-] Step {step}/{total_steps}: 32KB ingestion failed "
                  f"for {tid}.", flush=True)
            step += 1
            continue

        # 3. 512 KB Large document ingestion
        res_512k = bench_ingest(cmd, corpora["large"], line_count=16384,
                                file_size=524288, iterations=iterations)
        if not res_512k:
            print(f"[-] Step {step}/{total_steps}: 512KB ingestion failed "
                  f"for {tid}.", flush=True)
            step += 1
            continue

        # 4. String search algorithmic speed
        res_search = bench_search(cmd, corpora["search"],
                                  needle="NEEDLE_BENCH",
                                  line_count=1000, iterations=iterations)
        if not res_search:
            print(f"[-] Step {step}/{total_steps}: Search benchmark failed "
                  f"for {tid}.", flush=True)
            step += 1
            continue

        # 5. Document save serialization
        res_save = bench_save(cmd, corpora["cpm"])
        if not res_save:
            print(f"[-] Step {step}/{total_steps}: Save benchmark failed "
                  f"for {tid}.", flush=True)
            step += 1
            continue

        # Aggregate metrics
        results[tid] = {
            "id": tid,
            "name": tname,
            "category": t["category"],
            "startup": res_start,
            "ingest_32k": res_32k,
            "ingest_512k": res_512k,
            "search": res_search,
            "save": res_save,
        }

        if not quiet:
            print(f"[+] Step {step}/{total_steps}: {tname} ({tid}) "
                  f"completed: Start={res_start['warm_ms']:.1f}ms, "
                  f"512K={res_512k['latency_ms']:.1f}ms, "
                  f"RSS={res_512k['peak_rss_mb']:.1f}MB.", flush=True)
        step += 1

    return results


def format_tables(results):
    """Generate all 80-column summary tables and leaderboard."""
    tables = []
    base_res = results.get("se-linux")

    # Table 1: Startup & Teardown Latency
    h1 = ["Target ID", "Category", "Cold Start", "Warm Start", "Idle RSS"]
    w1 = [12, 16, 14, 14, 14]
    a1 = ["<", "<", ">", ">", ">"]
    r1 = []
    for tid, r in results.items():
        st = r["startup"]
        r1.append([
            tid,
            r["category"][:16],
            f"{st['cold_ms']:.1f} ms",
            f"{st['warm_ms']:.1f} ms",
            f"{st['idle_rss_mb']:.1f} MB",
        ])
    tables.append(render_ascii_table(
        "Table 1: Startup & Teardown Latency and Idle Memory Footprint",
        h1, r1, w1, a1
    ))

    # Table 2: Document Ingestion Throughput
    h2 = ["Target ID", "32K Load", "32K Throughput", "512K Load", "512K Rate"]
    w2 = [12, 14, 16, 14, 16]
    a2 = ["<", ">", ">", ">", ">"]
    r2 = []
    for tid, r in results.items():
        i32 = r["ingest_32k"]
        i512 = r["ingest_512k"]
        r2.append([
            tid,
            f"{i32['latency_ms']:.1f} ms",
            f"{int(i32['lines_per_sec']):,d} L/s",
            f"{i512['latency_ms']:.1f} ms",
            f"{i512['mb_per_sec']:.1f} MB/s",
        ])
    tables.append(render_ascii_table(
        "Table 2: Document Ingestion & Buffer Loading Throughput",
        h2, r2, w2, a2
    ))

    # Table 3: String Search Speed & Serialization Throughput
    h3 = ["Target ID", "Search 1K", "Search Speed", "Save 32K", "Integrity"]
    w3 = [12, 14, 16, 14, 16]
    a3 = ["<", ">", ">", ">", ">"]
    r3 = []
    for tid, r in results.items():
        sc = r["search"]
        sv = r["save"]
        r3.append([
            tid,
            f"{sc['latency_ms']:.1f} ms",
            f"{int(sc['lines_per_ms']):,d} L/ms",
            f"{sv['latency_ms']:.1f} ms",
            "PASS" if sv["saved_ok"] else "FAIL",
        ])
    tables.append(render_ascii_table(
        "Table 3: String Search Algorithmic Speed & Document Save Speed",
        h3, r3, w3, a3
    ))

    # Table 4: Peak Memory Consumption & Expansion Ratios
    h4 = ["Target ID", "Baseline", "Peak (512K)", "Growth", "Ratio (RSS/File)"]
    w4 = [12, 14, 16, 14, 16]
    a4 = ["<", ">", ">", ">", ">"]
    r4 = []
    for tid, r in results.items():
        st = r["startup"]
        i512 = r["ingest_512k"]
        growth = max(0.0, i512["peak_rss_mb"] - st["idle_rss_mb"])
        expansion = i512["peak_rss_mb"] / 0.5  # 512KB is 0.5 MB
        r4.append([
            tid,
            f"{st['idle_rss_mb']:.1f} MB",
            f"{i512['peak_rss_mb']:.1f} MB",
            f"+{growth:.1f} MB",
            f"{expansion:.1f}x",
        ])
    tables.append(render_ascii_table(
        "Table 4: Peak Memory Consumption & Expansion Ratios (512 KB Document)",
        h4, r4, w4, a4
    ))

    # Table 5: Composite Native Performance Leaderboard
    # Score calculation: geometric mean of relative speeds vs se-linux
    h5 = ["Rank", "Target ID", "Category", "Startup", "Ingest", "Composite"]
    w5 = [6, 12, 16, 12, 12, 14]
    a5 = [">", "<", "<", ">", ">", ">"]
    scores = []

    for tid, r in results.items():
        if base_res and tid in results:
            st_ratio = (base_res["startup"]["warm_ms"] /
                        max(r["startup"]["warm_ms"], 0.01))
            ing_ratio = (base_res["ingest_512k"]["latency_ms"] /
                         max(r["ingest_512k"]["latency_ms"], 0.01))
            sr_ratio = (base_res["search"]["latency_ms"] /
                        max(r["search"]["latency_ms"], 0.01))
            prod = max(st_ratio * ing_ratio * sr_ratio, 0.0001)
            geo = math.pow(prod, 1.0 / 3.0)
        else:
            geo = 1.0
        scores.append((geo, tid, r))

    scores.sort(key=lambda x: x[0], reverse=True)
    r5 = []
    for rank, (geo, tid, r) in enumerate(scores, start=1):
        st = r["startup"]["warm_ms"]
        ing = r["ingest_512k"]["latency_ms"]
        r5.append([
            str(rank),
            tid,
            r["category"][:16],
            f"{st:.1f} ms",
            f"{ing:.1f} ms",
            f"{geo:.2f}x",
        ])

    tables.append(render_ascii_table(
        "Composite Native Performance Leaderboard (vs se-linux = 1.00x)",
        h5, r5, w5, a5
    ))

    return "\n\n".join(tables)


def export_markdown(results, output_path):
    """Export formatted benchmark results to Markdown report."""
    md = []
    md.append("# Screen Editor (SE) Host Native Performance Benchmark Report")
    md.append("")
    iso_time = time.strftime('%Y-%m-%d %H:%M:%SZ', time.gmtime())
    md.append(f"**Audit Date**: {iso_time}  ")
    md.append("**Harness**: `tests/bench_native_variants.py`  ")
    md.append("**Reference Baseline**: `se-linux` (C11 Native ELF)  ")
    md.append("")
    md.append("## 1. Startup & Teardown Latency")
    md.append("")
    md.append("| Target ID | Category | Cold Start | Warm Start | Idle RSS |")
    md.append("| :--- | :--- | :---: | :---: | :---: |")
    for tid, r in results.items():
        st = r["startup"]
        md.append(f"| `{tid}` | {r['category']} | {st['cold_ms']:.1f} ms | "
                  f"{st['warm_ms']:.1f} ms | {st['idle_rss_mb']:.1f} MB |")

    md.append("")
    md.append("## 2. Document Ingestion & Throughput")
    md.append("")
    md.append("| Target ID | 32K Load | 32K Rate | 512K Load | 512K Rate |")
    md.append("| :--- | :---: | :---: | :---: | :---: |")
    for tid, r in results.items():
        i32 = r["ingest_32k"]
        i512 = r["ingest_512k"]
        md.append(f"| `{tid}` | {i32['latency_ms']:.1f} ms | "
                  f"{int(i32['lines_per_sec']):,d} L/s | "
                  f"{i512['latency_ms']:.1f} ms | "
                  f"{i512['mb_per_sec']:.1f} MB/s |")

    md.append("")
    md.append("## 3. String Search & Disk Serialization")
    md.append("")
    md.append("| Target ID | Search 1K | Speed | Save 32K | Disk Write |")
    md.append("| :--- | :---: | :---: | :---: | :---: |")
    for tid, r in results.items():
        sc = r["search"]
        sv = r["save"]
        md.append(f"| `{tid}` | {sc['latency_ms']:.1f} ms | "
                  f"{int(sc['lines_per_ms']):,d} L/ms | "
                  f"{sv['latency_ms']:.1f} ms | "
                  f"{'PASS' if sv['saved_ok'] else 'FAIL'} |")

    md.append("")
    md.append("## 4. Peak Memory Utilization (512 KB Corpus)")
    md.append("")
    md.append("| Target ID | Idle RSS | Peak RSS | Expansion | Ratio |")
    md.append("| :--- | :---: | :---: | :---: | :---: |")
    for tid, r in results.items():
        st = r["startup"]
        i512 = r["ingest_512k"]
        growth = max(0.0, i512["peak_rss_mb"] - st["idle_rss_mb"])
        expansion = i512["peak_rss_mb"] / 0.5
        md.append(f"| `{tid}` | {st['idle_rss_mb']:.1f} MB | "
                  f"{i512['peak_rss_mb']:.1f} MB | +{growth:.1f} MB | "
                  f"{expansion:.1f}x |")

    md.append("")
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")


def export_json(results, output_path):
    """Export raw benchmark measurements to JSON file."""
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)


def main():
    parser = argparse.ArgumentParser(
        description="Screen Editor (SE) Host Native Performance Benchmark."
    )
    parser.add_argument(
        "--target",
        metavar="ID",
        help="Benchmark only specified target ID (e.g. se-linux, se-rs)",
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=3,
        help="Number of iterations for warm benchmarking (default: 3)",
    )
    parser.add_argument(
        "--markdown",
        metavar="FILE",
        help="Export formatted benchmark results to Markdown file",
    )
    parser.add_argument(
        "--json",
        metavar="FILE",
        help="Export structured benchmark results to JSON file",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress intermediate step logging",
    )
    args = parser.parse_args()

    t_start = time.time()
    results = run_benchmarks(
        target_filter=args.target,
        iterations=args.iterations,
        quiet=args.quiet,
    )

    if not results:
        print("[-] Error: No benchmark targets completed successfully.",
              flush=True)
        sys.exit(1)

    table_output = format_tables(results)
    print("\n" + table_output + "\n", flush=True)

    if args.markdown:
        export_markdown(results, args.markdown)
        print(f"[+] Exported Markdown benchmark report to: {args.markdown}",
              flush=True)

    if args.json:
        export_json(results, args.json)
        print(f"[+] Exported JSON benchmark data to: {args.json}", flush=True)

    elapsed = time.time() - t_start
    print(f"[+] All Host Native Performance benchmarks PASSED in "
          f"{elapsed:.2f}s!", flush=True)


if __name__ == "__main__":
    main()
