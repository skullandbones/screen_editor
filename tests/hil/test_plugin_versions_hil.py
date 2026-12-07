#!/usr/bin/env python3
"""
tests/hil/test_plugin_versions_hil.py - RC2014 HIL Option 3 Soak Test

Validates CP/M plugin SemVer display, 80x24 and 120x40 Plugin Manager layout,
DYNAMIC/RESIDENT lifecycle, corrupt/ABI-mismatched PRL rejection, and SEC.COM
parity on physical RC2014 Z80/RomWBW hardware (tcp://172.19.0.1:7001, J:).

Usage:
  python3 tests/hil/test_plugin_versions_hil.py --duration 7200
  python3 tests/hil/test_plugin_versions_hil.py --rounds 1 --skip-deploy
"""

import argparse
import json
import os
import re
import struct
import sys
import tempfile
import time
from typing import Dict, List, Optional, Tuple

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver
from tests.hil.xmodem_transfer import XModemDeployer

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
CSI_RE = re.compile(r"\x1b\[([0-9;?]*)([A-Za-z])")

ALL_CPM_PLUGINS = [
    ("ASMCONV", "ASMCONV.PRL"),
    ("BEAUTIFY", "BEAUTIFY.PRL"),
    ("BIGPLUG", "BIGPLUG.PRL"),
    ("CPNET", "CPNET.PRL"),
    ("DIFF", "DIFF.PRL"),
    ("FATFS", "FATFS.PRL"),
    ("FILEMGR", "FILEMGR.PRL"),
    ("GIT", "GIT.PRL"),
    ("HALFPLUG", "HALFPLUG.PRL"),
    ("HELP", "HELP.OVL"),
    ("HELPNEXT", "HELPNEXT.OVL"),
    ("HIBERN", "HIBERN.OVL"),
    ("MARKDOWN", "MARKDOWN.PRL"),
    ("MIDPLUG", "MIDPLUG.PRL"),
    ("NEXTFS", "NEXTFS.PRL"),
    ("PLUGIN", "PLUGIN.PRL"),
    ("ROT13", "ROT13.PRL"),
    ("SECZ80", "SECZ80.PRL"),
    ("TERM", "TERM.PRL"),
    ("WORDCNT", "WORDCNT.OVL"),
    ("Z80ASM", "Z80ASM.PRL"),
    ("Z80DBG", "Z80DBG.PRL"),
]

# Far-RAM-safe resident batches covering all 22 CP/M plugins within real
# RC2014 3-dedicated-bank Far RAM budget (1 bank reserved for PLUGIN.PRL)
RESIDENT_BATCHES: List[Tuple[str, List[Tuple[int, str, str]]]] = [
    (
        "Batch1_4K_8K_TPA",
        [
            (0, "ROT13.PRL", "RESIDENT"),
            (1, "WORDCNT.OVL", "RESIDENT"),
            (2, "HELP.OVL", "RESIDENT"),
            (3, "HIBERN.OVL", "RESIDENT"),
            (4, "HELPNEXT.OVL", "RESIDENT"),
            (5, "BEAUTIFY.PRL", "RESIDENT"),
            (14, "DIFF.PRL", "DYNAMIC"),
            (15, "FILEMGR.PRL", "DYNAMIC"),
        ],
    ),
    (
        "Batch2a_8K_Far",
        [
            (0, "ASMCONV.PRL", "RESIDENT"),
            (1, "CPNET.PRL", "RESIDENT"),
            (2, "MARKDOWN.PRL", "RESIDENT"),
            (13, "TERM.PRL", "DYNAMIC"),
            (15, "GIT.PRL", "DYNAMIC"),
        ],
    ),
    (
        "Batch2b_8K_Far",
        [
            (0, "MIDPLUG.PRL", "RESIDENT"),
            (1, "NEXTFS.PRL", "RESIDENT"),
            (2, "TERM.PRL", "RESIDENT"),
            (15, "PLUGIN.PRL", "DYNAMIC"),
        ],
    ),
    (
        "Batch3_16K_32K_A",
        [
            (0, "HALFPLUG.PRL", "RESIDENT"),
            (1, "GIT.PRL", "RESIDENT"),
            (2, "DIFF.PRL", "RESIDENT"),
        ],
    ),
    (
        "Batch4a_32K_B",
        [
            (0, "BIGPLUG.PRL", "RESIDENT"),
            (1, "FATFS.PRL", "RESIDENT"),
            (2, "FILEMGR.PRL", "RESIDENT"),
        ],
    ),
    (
        "Batch4b_32K_C",
        [
            (0, "SECZ80.PRL", "RESIDENT"),
            (1, "Z80ASM.PRL", "RESIDENT"),
            (2, "Z80DBG.PRL", "RESIDENT"),
        ],
    ),
    (
        "Batch5_PluginSelf",
        [
            (0, "PLUGIN.PRL", "RESIDENT"),
            (15, "ROT13.PRL", "DYNAMIC"),
        ],
    ),
]


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def load_cpm_versions() -> Dict[str, str]:
    """Parses [cpm] section of plugins/VERSIONS.TXT -> {NAME: 'X.Y.Z'}."""
    vpath = os.path.join(REPO_ROOT, "plugins", "VERSIONS.TXT")
    out: Dict[str, str] = {}
    in_cpm = False
    with open(vpath, "r", encoding="ascii") as fp:
        for raw in fp:
            ln = raw.strip()
            if not ln or ln.startswith("#"):
                continue
            if ln.startswith("["):
                in_cpm = ln.lower() == "[cpm]"
                continue
            if in_cpm and "=" in ln:
                name, rest = ln.split("=", 1)
                parts = rest.strip().split()
                if parts:
                    out[name.strip().upper()] = parts[0].strip()
    return out


def parse_vt100_grid(raw: bytes, rows: int, cols: int) -> Tuple[List[str], int]:
    """Renders VT100 stream onto a rows x cols grid; returns (lines, wraps)."""
    text = raw.decode("ascii", errors="ignore")
    grid = [[" "] * cols for _ in range(rows)]
    r, c = 0, 0
    wraps = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\x1b" and i + 1 < n and text[i + 1] == "[":
            m = CSI_RE.match(text, i)
            if m:
                params = m.group(1)
                cmd = m.group(2)
                i = m.end()
                if cmd in ("H", "f"):
                    nums = [int(x) for x in params.split(";") if x.isdigit()]
                    r = (nums[0] - 1) if len(nums) >= 1 else 0
                    c = (nums[1] - 1) if len(nums) >= 2 else 0
                    r = max(0, min(rows - 1, r))
                    c = max(0, min(cols - 1, c))
                elif cmd == "J":
                    if params in ("", "2"):
                        grid = [[" "] * cols for _ in range(rows)]
                        r, c = 0, 0
                elif cmd == "K":
                    for cc in range(c, cols):
                        grid[r][cc] = " "
                continue
        if ch == "\r":
            c = 0
        elif ch == "\n":
            if r < rows - 1:
                r += 1
            else:
                grid.pop(0)
                grid.append([" "] * cols)
        elif 0x20 <= ord(ch) <= 0x7E:
            if c >= cols:
                wraps += 1
                c = 0
                if r < rows - 1:
                    r += 1
            grid[r][c] = ch
            c += 1
        i += 1
    return ["".join(row) for row in grid], wraps


def build_cfg_bytes(entries: List[Tuple[int, str, str]]) -> bytes:
    """Builds 512-byte 16-slot PLUGIN.CFG with CP/M CRLF and 0x1A padding."""
    slot_map = {idx: (fn, pol) for idx, fn, pol in entries}
    lines = []
    for idx in range(16):
        if idx in slot_map:
            fn, pol = slot_map[idx]
            if pol:
                lines.append(f"SLOT{idx}={fn},{pol}")
            else:
                lines.append(f"SLOT{idx}={fn}")
        else:
            lines.append(f"SLOT{idx}=")
    raw = ("\r\n".join(lines) + "\r\n").encode("ascii")
    if len(raw) < 512:
        raw += b"\x1a" * (512 - len(raw))
    return raw[:512]


def make_tampered_fixtures(tmp_dir: str) -> List[str]:
    """Creates tampered and edge-case PRL fixtures from ROT13.PRL."""
    rot_path = os.path.join(REPO_ROOT, "plugins", "ROT13.PRL")
    with open(rot_path, "rb") as fp:
        base = fp.read()

    out_paths: List[str] = []

    def write_fix(fname: str, data: bytes) -> None:
        p = os.path.join(tmp_dir, fname)
        with open(p, "wb") as fo:
            fo.write(data)
        out_paths.append(p)

    # 1. BADABI.PRL: ABI_VERSION = 0x0200 (> host 0x0117)
    b_abi = bytearray(base)
    b_abi[0x0C:0x1C] = b"BADABI".ljust(16, b"\x00")
    struct.pack_into("<H", b_abi, 0x1E, 0x0200)
    write_fix("BADABI.PRL", bytes(b_abi))

    # 2. BADSIZE.PRL: 4K class with PROG_SIZE = 8192 (> 4096 limit)
    b_sz = bytearray(base)
    b_sz[0x0C:0x1C] = b"BADSIZE".ljust(16, b"\x00")
    struct.pack_into("<H", b_sz, 0x01, 8192)
    write_fix("BADSIZE.PRL", bytes(b_sz))

    # 3. BADHDR.PRL: Truncated 128-byte file (< 256-byte PRL header)
    write_fix("BADHDR.PRL", bytes(base[:128]))

    # 4. BADZERO.PRL: 256-byte all-zero corrupt header (PROG_SIZE=0, no name)
    write_fix("BADZERO.PRL", b"\x00" * 256)

    # 5. BADVFLG.PRL: Legacy unversioned plugin (VER_FLAGS = 0x00)
    b_vf = bytearray(base)
    b_vf[0x0C:0x1C] = b"BADVFLG".ljust(16, b"\x00")
    b_vf[0x20:0x24] = bytes([0, 0, 0, 0])
    write_fix("BADVFLG.PRL", bytes(b_vf))

    # 6. BIGVER.PRL: 7-char SemVer 12.34.5 (tests 6-char Ver column clamp)
    b_bv = bytearray(base)
    b_bv[0x0C:0x1C] = b"BIGVER".ljust(16, b"\x00")
    b_bv[0x20:0x24] = bytes([12, 34, 5, 1])
    write_fix("BIGVER.PRL", bytes(b_bv))

    return out_paths


class Option3HilHarness:
    """Orchestrates continuous Option 3 plugin versioning HIL soak."""

    def __init__(
        self,
        drv: SerialDriver,
        ctrl: RC2014Controller,
        versions: Dict[str, str],
        tmp_dir: str,
        summary_path: str,
    ) -> None:
        self.drv = drv
        self.ctrl = ctrl
        self.xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
        self.versions = versions
        self.tmp_dir = tmp_dir
        self.summary_path = summary_path
        self.anomalies: List[Dict[str, object]] = []
        self.stats = {
            "rounds": 0,
            "checks_passed": 0,
            "checks_failed": 0,
            "cold_boots": 0,
            "recoveries": 0,
        }

    def record_anomaly(
        self,
        round_no: int,
        suite: str,
        code: str,
        detail: str,
        screen: Optional[List[str]] = None,
        raw_tail: bytes = b"",
    ) -> None:
        self.stats["checks_failed"] += 1
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "round": round_no,
            "suite": suite,
            "code": code,
            "detail": detail,
            "screen": screen or [],
            "raw_tail": repr(raw_tail[-300:]),
        }
        self.anomalies.append(entry)
        print(
            f"[-] ANOMALY [R{round_no}/{suite}] {code}: {detail}",
            flush=True,
        )
        self.flush_summary()

    def pass_check(self, msg: str) -> None:
        self.stats["checks_passed"] += 1
        print(f"[+] {msg}", flush=True)

    def flush_summary(self) -> None:
        data = {
            "stats": self.stats,
            "anomaly_count": len(self.anomalies),
            "anomalies": self.anomalies,
        }
        with open(self.summary_path, "w", encoding="utf-8") as fp:
            json.dump(data, fp, indent=2)

    def ensure_j_prompt(self, round_no: int) -> bool:
        """Recovers cleanly to CP/M J> prompt, cold-booting if wedged."""
        self.drv.reset_buffers()
        self.drv.write(b"\r")
        out = self.drv.read_until(b"J>", timeout=3.0)
        if b"J>" in out:
            return True
        # Try escaping SE.COM (ESC -> q or Ctrl+Q -> n)
        for seq in (b"\x1b", b"\x1b", b"q", b"\x11", b"n", b"\r"):
            self.drv.write(seq)
            time.sleep(0.35)
            out = self.drv.read_all()
            if b"J>" in out:
                return True
        self.drv.write(b"\r")
        out = self.drv.read_until(b"J>", timeout=4.0)
        if b"J>" in out:
            return True
        print(
            f"[*] [R{round_no}] Prompt wedged; cold-booting RC2014 via PDU...",
            flush=True,
        )
        self.stats["recoveries"] += 1
        self.stats["cold_boots"] += 1
        return self.ctrl.cold_boot(timeout=40.0)

    def deploy_cfg(self, entries: List[Tuple[int, str, str]]) -> bool:
        cfg_p = os.path.join(self.tmp_dir, "PLUGIN.CFG")
        with open(cfg_p, "wb") as fo:
            fo.write(build_cfg_bytes(entries))
        return self.xm.send_file(cfg_p, erase=True)

    def launch_editor(self, cmd: bytes, timeout: float = 40.0) -> bytes:
        self.drv.reset_buffers()
        self.drv.write(cmd + b"\r")
        out = self.drv.read_until(b"for about", timeout=timeout)
        out += self.drv.drain(0.4)
        return out

    def exit_from_splash(self) -> bool:
        self.drv.write(b"q")
        out = self.drv.read_until(b"J>", timeout=15.0)
        return b"J>" in strip_ansi(out)

    def read_until_any(
        self, markers: List[bytes], timeout: float = 15.0
    ) -> bytes:
        """Reads serial bytes until any marker in markers appears."""
        t0 = time.monotonic()
        buf = bytearray()
        while time.monotonic() - t0 < timeout:
            chunk = self.drv.read_all()
            if chunk:
                buf.extend(chunk)
                for mk in markers:
                    if mk in buf:
                        return bytes(buf)
            time.sleep(0.05)
        return bytes(buf)

    def open_plugin_mgr(self) -> bytes:
        self.drv.reset_buffers()
        self.drv.write(b"p")
        out = self.drv.read_until(b"[ESC]=Exit", timeout=18.0)
        out += self.drv.drain(0.5)
        return out

    def check_slot_grid(
        self,
        round_no: int,
        suite: str,
        raw: bytes,
        rows: int,
        cols: int,
        expected: List[Tuple[int, str, str]],
    ) -> None:
        """Checks 2D grid alignment, wraps, and SemVer strings."""
        grid, wraps = parse_vt100_grid(raw, rows, cols)
        full_text = "\n".join(grid)
        if wraps > 0:
            self.record_anomaly(
                round_no, suite, "COL_WRAP",
                f"Detected {wraps} line wrap(s) in {cols}x{rows} mode",
                screen=grid, raw_tail=raw,
            )
        if "Ver" not in full_text or "Plugin Name" not in full_text:
            self.record_anomaly(
                round_no, suite, "HDR_MISSING",
                f"Missing Plugin Manager table header in {cols}x{rows}",
                screen=grid, raw_tail=raw,
            )
        if "Bank FFh" in full_text:
            self.record_anomaly(
                round_no, suite, "FAR_BANK_FFH",
                "Bug 2.1.75: System line displayed bogus 'Bank FFh (32KB)'",
                screen=grid, raw_tail=raw,
            )
        for slot_idx, fname, pol in expected:
            stem = fname.split(".", 1)[0].upper()
            slot_tag = f"[{slot_idx:02d}]"
            matched_line = ""
            for ln in grid:
                if slot_tag in ln:
                    matched_line = ln
                    break
            if not matched_line:
                continue
            if stem not in matched_line:
                self.record_anomaly(
                    round_no, suite, "SLOT_NAME_MISSING",
                    f"Slot {slot_tag} missing {stem}: {matched_line!r}",
                    screen=grid, raw_tail=raw,
                )
                continue
            if pol == "RESIDENT":
                exp_ver = self.versions.get(stem, "")
                if exp_ver and exp_ver not in matched_line:
                    self.record_anomaly(
                        round_no, suite, "SEMVER_MISMATCH",
                        f"Slot {slot_tag} {stem} expected ver {exp_ver!r}, "
                        f"got row: {matched_line!r}",
                        screen=grid, raw_tail=raw,
                    )
                if "[RESIDENT]" not in matched_line:
                    self.record_anomaly(
                        round_no, suite, "STATUS_MISMATCH",
                        f"Slot {slot_tag} {stem} missing [RESIDENT]: "
                        f"{matched_line!r}",
                        screen=grid, raw_tail=raw,
                    )
            elif pol == "DYNAMIC":
                if "[DYNAMIC]" not in matched_line:
                    self.record_anomaly(
                        round_no, suite, "STATUS_MISMATCH",
                        f"Slot {slot_tag} {stem} missing [DYNAMIC]: "
                        f"{matched_line!r}",
                        screen=grid, raw_tail=raw,
                    )

    def run_suite_all_22(self, round_no: int) -> None:
        """Suite 1: Verify all 22 CP/M plugins' SemVer & 80x24 alignment."""
        print(f"[*] [R{round_no}] Suite 1: All 22 CP/M plugins SemVer audit...",
              flush=True)
        for bname, entries in RESIDENT_BATCHES:
            if not self.ensure_j_prompt(round_no):
                self.record_anomaly(
                    round_no, bname, "BOOT_FAIL",
                    "Could not reach J> prompt before batch",
                )
                return
            if not self.deploy_cfg(entries):
                self.record_anomaly(
                    round_no, bname, "CFG_DEPLOY_FAIL",
                    "XMODEM PLUGIN.CFG deploy failed",
                )
                continue
            out_sp = self.launch_editor(b"SE", timeout=45.0)
            if b"for about" not in strip_ansi(out_sp):
                self.record_anomaly(
                    round_no, bname, "SE_LAUNCH_FAIL",
                    "SE.COM splash not reached", raw_tail=out_sp,
                )
                self.ensure_j_prompt(round_no)
                continue

            # Page 1: slots 00..07
            out_pm = self.open_plugin_mgr()
            top_entries = [e for e in entries if e[0] < 8]
            self.check_slot_grid(
                round_no, bname, out_pm, 24, 80, top_entries
            )
            # Check slots 08..15 if any in this batch
            bot_entries = [e for e in entries if e[0] >= 8]
            if bot_entries:
                self.drv.reset_buffers()
                self.drv.write(b"\x1b[A")
                out_s15 = self.drv.read_until(b"[ESC]=Exit", timeout=12.0)
                out_s15 += self.drv.drain(0.5)
                self.check_slot_grid(
                    round_no, f"{bname}_S15", out_pm + out_s15,
                    24, 80, bot_entries,
                )

            # Exit Plugin Manager -> Splash -> CP/M
            self.drv.write(b"\x1b")
            self.drv.read_until(b"for about", timeout=12.0)
            self.drv.drain(0.3)
            if not self.exit_from_splash():
                self.ensure_j_prompt(round_no)
            self.pass_check(f"[R{round_no}] Suite 1 {bname} completed.")

    def run_suite_120x40(self, round_no: int) -> None:
        """Suite 2: Verify 120x40 16-slot simultaneous SemVer rendering."""
        print(f"[*] [R{round_no}] Suite 2: 120x40 Plugin Manager SemVer...",
              flush=True)
        entries = RESIDENT_BATCHES[0][1]
        if not self.ensure_j_prompt(round_no) or not self.deploy_cfg(entries):
            self.record_anomaly(
                round_no, "Suite2_120x40", "PREP_FAIL",
                "Failed preparing J: for 120x40 test",
            )
            return
        out_sp = self.launch_editor(b"SE", timeout=45.0)
        if b"for about" not in strip_ansi(out_sp):
            self.record_anomaly(
                round_no, "Suite2_120x40", "SE_LAUNCH_FAIL",
                "SE.COM splash failed", raw_tail=out_sp,
            )
            self.ensure_j_prompt(round_no)
            return

        # Switch geometry to 120x40 directly from Splash via '2'
        self.drv.reset_buffers()
        self.drv.write(b"2")
        out_t = self.drv.read_until(b"120x40", timeout=12.0)
        out_t += self.drv.drain(0.4)
        if b"120x40" not in strip_ansi(out_t):
            self.record_anomaly(
                round_no, "Suite2_120x40", "MODE_120X40_FAIL",
                "Pressing '2' on splash did not switch to 120x40",
                raw_tail=out_t,
            )

        out_pm40 = self.open_plugin_mgr()
        grid40, wraps40 = parse_vt100_grid(out_pm40, 40, 120)
        full40 = "\n".join(grid40)
        if "[00]" not in full40 or "[15]" not in full40:
            self.record_anomaly(
                round_no, "Suite2_120x40", "VIEWPORT_16_MISSING",
                "120x40 Plugin Manager did not display slots 00..15 together",
                screen=grid40, raw_tail=out_pm40,
            )
        self.check_slot_grid(
            round_no, "Suite2_120x40", out_pm40, 40, 120, entries
        )

        # Exit Plugin Manager -> restore 80x24 -> quit
        self.drv.write(b"\x1b")
        self.drv.read_until(b"for about", timeout=12.0)
        self.drv.drain(0.3)
        if not self.exit_from_splash():
            self.ensure_j_prompt(round_no)
        self.pass_check(f"[R{round_no}] Suite 2 120x40 SemVer verified.")

    def run_suite_lifecycle(self, round_no: int) -> None:
        """Suite 3: Dynamic <-> Resident SemVer, About dialogs & Ctrl+P."""
        print(f"[*] [R{round_no}] Suite 3: Lifecycle, SemVer & About...",
              flush=True)
        entries = [
            (0, "ROT13.PRL", "RESIDENT"),
            (1, "WORDCNT.OVL", "DYNAMIC"),
        ]
        if not self.ensure_j_prompt(round_no) or not self.deploy_cfg(entries):
            self.record_anomaly(
                round_no, "Suite3_Life", "PREP_FAIL",
                "Failed preparing J: for lifecycle test",
            )
            return
        out_sp = self.launch_editor(b"SE", timeout=40.0)
        if b"for about" not in strip_ansi(out_sp):
            self.record_anomaly(
                round_no, "Suite3_Life", "SE_LAUNCH_FAIL",
                "SE.COM splash failed", raw_tail=out_sp,
            )
            self.ensure_j_prompt(round_no)
            return

        out_pm = self.open_plugin_mgr()
        self.check_slot_grid(round_no, "Suite3_Init", out_pm, 24, 80, entries)

        # Open About ('a') on Slot 0 (ROT13)
        self.drv.reset_buffers()
        self.drv.write(b"a")
        out_ab = self.drv.read_until(b"ROT13", timeout=12.0)
        out_ab += self.drv.drain(0.4)
        if b"ROT13" not in strip_ansi(out_ab):
            self.record_anomaly(
                round_no, "Suite3_About", "ABOUT_FAIL",
                "ROT13 About dialog failed to render", raw_tail=out_ab,
            )
        self.drv.write(b" ")
        self.drv.read_until(b"[ESC]=Exit", timeout=12.0)
        self.drv.drain(0.3)

        # Down to Slot 1 (WORDCNT, DYNAMIC) -> toggle [M] to RESIDENT -> check
        self.drv.write(b"\x1b[B")
        self.drv.read_until(b"[ESC]=Exit", timeout=10.0)
        self.drv.drain(0.25)

        self.drv.reset_buffers()
        self.drv.write(b"m")
        out_mr = self.drv.read_until(b"[ESC]=Exit", timeout=18.0)
        out_mr += self.drv.drain(0.4)
        self.check_slot_grid(
            round_no, "Suite3_DynToRes", out_mr, 24, 80,
            [(0, "ROT13.PRL", "RESIDENT"), (1, "WORDCNT.OVL", "RESIDENT")],
        )

        # Toggle [M] back to DYNAMIC -> verify version retained or clean
        self.drv.reset_buffers()
        self.drv.write(b"m")
        out_md = self.drv.read_until(b"[ESC]=Exit", timeout=15.0)
        out_md += self.drv.drain(0.4)
        grid_md, _ = parse_vt100_grid(out_md, 24, 80)
        row1 = next((ln for ln in grid_md if "[01]" in ln), "")
        if "WORDCNT" not in row1 or "[DYNAMIC]" not in row1:
            self.record_anomaly(
                round_no, "Suite3_ResToDyn", "TOGGLE_DYN_FAIL",
                f"Slot 1 failed toggle back to DYNAMIC: {row1!r}",
                screen=grid_md, raw_tail=out_md,
            )

        # Down to empty Slot 2 -> interactively load DIFF.PRL
        self.drv.write(b"\x1b[B")
        self.drv.read_until(b"[ESC]=Exit", timeout=10.0)
        self.drv.drain(0.25)
        self.drv.reset_buffers()
        self.drv.write(b"\r")
        self.drv.read_until(b"Select File", timeout=15.0)
        self.drv.drain(0.35)
        self.drv.reset_buffers()
        self.drv.write(b"DIFF.PRL\r")
        out_ld = self.drv.read_until(b"Loaded: [3/16]", timeout=25.0)
        out_ld += self.drv.drain(0.5)
        grid_ld, _ = parse_vt100_grid(out_ld, 24, 80)
        row2 = next((ln for ln in grid_ld if "[02]" in ln), "")
        if "DIFF" not in row2 or "[DYNAMIC]" not in row2:
            self.record_anomaly(
                round_no, "Suite3_AddDyn", "INTERACTIVE_LOAD_FAIL",
                f"Interactive DIFF.PRL load failed: {row2!r}",
                screen=grid_ld, raw_tail=out_ld,
            )

        # Toggle Slot 2 to RESIDENT and verify DIFF version 1.4.0
        self.drv.reset_buffers()
        self.drv.write(b"m")
        out_dr = self.drv.read_until(b"[ESC]=Exit", timeout=25.0)
        out_dr += self.drv.drain(0.5)
        self.check_slot_grid(
            round_no, "Suite3_DiffVer", out_dr, 24, 80,
            [(2, "DIFF.PRL", "RESIDENT")],
        )

        # Unload Slot 2
        self.drv.write(b"\r")
        self.drv.read_until(b"Unload Slot 02?", timeout=10.0)
        self.drv.drain(0.25)
        self.drv.write(b"y")
        self.drv.read_until(b"Loaded: [2/16]", timeout=12.0)
        self.drv.drain(0.3)

        self.drv.write(b"\x1b")
        self.drv.read_until(b"for about", timeout=12.0)
        self.drv.drain(0.3)
        if not self.exit_from_splash():
            self.ensure_j_prompt(round_no)
        self.pass_check(f"[R{round_no}] Suite 3 lifecycle verified.")

    def run_suite_abi_reject(self, round_no: int) -> None:
        """Suite 4: ABI mismatch, corrupt header, legacy & big-ver torture."""
        print(f"[*] [R{round_no}] Suite 4: ABI rejection & corrupt headers...",
              flush=True)
        # Part A: Autoload with BADABI + BADHDR mixed with valid plugins
        mixed_cfg = [
            (0, "ROT13.PRL", "RESIDENT"),
            (1, "BADABI.PRL", "RESIDENT"),
            (2, "BADHDR.PRL", "RESIDENT"),
            (3, "BEAUTIFY.PRL", "RESIDENT"),
        ]
        if not self.ensure_j_prompt(round_no) or not self.deploy_cfg(
            mixed_cfg
        ):
            self.record_anomaly(
                round_no, "Suite4_Auto", "PREP_FAIL",
                "Failed deploying mixed autoload PLUGIN.CFG",
            )
            return

        out_sp = self.launch_editor(b"SE", timeout=45.0)
        if b"for about" not in strip_ansi(out_sp):
            self.record_anomaly(
                round_no, "Suite4_Auto", "SE_CRASH_AUTOLOAD",
                "SE.COM failed to boot with BADABI/BADHDR in PLUGIN.CFG",
                raw_tail=out_sp,
            )
            self.ensure_j_prompt(round_no)
            return

        out_pm = self.open_plugin_mgr()
        grid_a, _ = parse_vt100_grid(out_pm, 24, 80)
        full_a = "\n".join(grid_a)
        if "Loaded: [2/16]" not in full_a:
            self.record_anomaly(
                round_no, "Suite4_Auto", "AUTOLOAD_REJECT_COUNT",
                "Expected Loaded: [2/16] after rejecting BADABI+BADHDR",
                screen=grid_a, raw_tail=out_pm,
            )
        if "BADABI" in full_a or "BADHDR" in full_a:
            self.record_anomaly(
                round_no, "Suite4_Auto", "BAD_PLUGIN_LOADED",
                "Tampered plugin loaded during autoload!",
                screen=grid_a, raw_tail=out_pm,
            )
        if "ROT13" not in full_a or "BEAUTIFY" not in full_a:
            self.record_anomaly(
                round_no, "Suite4_Auto", "VALID_SLOT_DAMAGED",
                "Valid plugin lost when BADHDR/BADABI rejected in autoload!",
                screen=grid_a, raw_tail=out_pm,
            )

        # Part B: Interactive rejection of 5 bad plugins on empty Slot 2
        # Navigate to Slot 2 (Down x2)
        for _ in range(2):
            self.drv.write(b"\x1b[B")
            self.drv.read_until(b"[ESC]=Exit", timeout=10.0)
            self.drv.drain(0.25)

        bad_cases = [
            ("BADABI.PRL", b"Plugin Load Error"),
            ("BADSIZE.PRL", b"Plugin Load Error"),
            ("BADHDR.PRL", b"Plugin Load Error"),
            ("BADZERO.PRL", b"Plugin Load Error"),
            ("BADEMPTY.PRL", b"Plugin Load Error"),
            ("NOEXIST.PRL", b"not found"),
        ]
        for bname, exp_modal in bad_cases:
            self.drv.reset_buffers()
            self.drv.write(b"\r")
            out_b = self.drv.read_until(b"Select File", timeout=15.0)
            out_b += self.drv.drain(0.35)
            if b"Select File" not in strip_ansi(out_b):
                self.record_anomaly(
                    round_no, f"Suite4_{bname}", "BROWSER_STUCK",
                    f"Plugin browser did not open for {bname}",
                    raw_tail=out_b,
                )
                break
            self.drv.reset_buffers()
            self.drv.write(bname.encode("ascii") + b"\r")
            out_m = self.read_until_any(
                [b"Press any key", b"[ESC]=Exit"], timeout=18.0
            )
            out_m += self.drv.drain(0.4)
            plain_m = strip_ansi(out_m)
            if exp_modal not in plain_m:
                self.record_anomaly(
                    round_no, f"Suite4_{bname}", "REJECT_MODAL_MISMATCH",
                    f"{bname} expected modal {exp_modal!r}",
                    raw_tail=plain_m,
                )
            # Dismiss rejection modal -> ESC out of Load Plugin browser
            if b"[ESC]=Exit" not in plain_m:
                self.drv.write(b" ")
                self.drv.read_until(b"Select File", timeout=12.0)
                self.drv.drain(0.3)
                self.drv.reset_buffers()
                self.drv.write(b"\x1b")
                out_r = self.drv.read_until(b"[ESC]=Exit", timeout=15.0)
                out_r += self.drv.drain(0.4)
            else:
                out_r = out_m
            grid_r, _ = parse_vt100_grid(out_r, 24, 80)
            full_r = "\n".join(grid_r)
            if "Loaded: [2/16]" not in full_r:
                self.record_anomaly(
                    round_no, f"Suite4_{bname}", "INTERACTIVE_REJECT_FAIL",
                    f"{bname} altered loaded count (expected [2/16])",
                    screen=grid_r, raw_tail=out_r,
                )
            if "ROT13" not in full_r or "BEAUTIFY" not in full_r:
                self.record_anomaly(
                    round_no, f"Suite4_{bname}", "EXISTING_SLOT_CORRUPT",
                    f"Loading {bname} corrupted existing ROT13/BEAUTIFY slot!",
                    screen=grid_r, raw_tail=out_r,
                )

        # Part C: Legacy unversioned BADVFLG.PRL ('--') & BIGVER.PRL (12.34.5)
        for edge_fn, expect_sub in [
            ("BADVFLG.PRL", "--"),
            ("BIGVER.PRL", "12.34."),
        ]:
            self.drv.reset_buffers()
            self.drv.write(b"\r")
            self.drv.read_until(b"Select File", timeout=15.0)
            self.drv.drain(0.35)
            self.drv.reset_buffers()
            self.drv.write(edge_fn.encode("ascii") + b"\r")
            out_e = self.drv.read_until(b"Loaded: [3/16]", timeout=20.0)
            out_e += self.drv.drain(0.4)
            # Toggle to RESIDENT so full header SemVer is displayed
            self.drv.reset_buffers()
            self.drv.write(b"m")
            out_em = self.drv.read_until(b"[ESC]=Exit", timeout=20.0)
            out_em += self.drv.drain(0.4)
            grid_e, wraps_e = parse_vt100_grid(out_em, 24, 80)
            row_e = next((ln for ln in grid_e if "[02]" in ln), "")
            if wraps_e > 0:
                self.record_anomaly(
                    round_no, f"Suite4_{edge_fn}", "EDGE_COL_WRAP",
                    f"{edge_fn} caused {wraps_e} wrap(s): {row_e!r}",
                    screen=grid_e, raw_tail=out_em,
                )
            if expect_sub not in row_e:
                self.record_anomaly(
                    round_no, f"Suite4_{edge_fn}", "EDGE_VER_MISMATCH",
                    f"{edge_fn} expected {expect_sub!r} in row: {row_e!r}",
                    screen=grid_e, raw_tail=out_em,
                )
            # Unload Slot 2 cleanly
            self.drv.write(b"\r")
            self.drv.read_until(b"Unload Slot 02?", timeout=10.0)
            self.drv.drain(0.25)
            self.drv.write(b"y")
            self.drv.read_until(b"Loaded: [2/16]", timeout=12.0)
            self.drv.drain(0.3)

        self.drv.write(b"\x1b")
        self.drv.read_until(b"for about", timeout=12.0)
        self.drv.drain(0.3)
        if not self.exit_from_splash():
            self.ensure_j_prompt(round_no)
        self.pass_check(f"[R{round_no}] Suite 4 ABI & header checks done.")

    def run_suite_sec_parity(self, round_no: int) -> None:
        """Suite 5: SEC.COM SemVer display & ABI rejection parity on RC2014."""
        print(f"[*] [R{round_no}] Suite 5: SEC.COM SemVer & ABI parity...",
              flush=True)
        # Fits SEC.COM's 2-dedicated-bank RC2014 budget while proving BADABI
        # and BADHDR are rejected before borrowing a Far RAM bank.
        entries = [
            (0, "ROT13.PRL", "RESIDENT"),
            (1, "BADABI.PRL", "RESIDENT"),
            (2, "BADHDR.PRL", "RESIDENT"),
            (3, "DIFF.PRL", "RESIDENT"),
        ]
        if not self.ensure_j_prompt(round_no) or not self.deploy_cfg(entries):
            self.record_anomaly(
                round_no, "Suite5_SEC", "PREP_FAIL",
                "Failed preparing PLUGIN.CFG for SEC.COM",
            )
            return
        out_sc = self.launch_editor(b"SEC", timeout=45.0)
        if b"for about" not in strip_ansi(out_sc):
            self.record_anomaly(
                round_no, "Suite5_SEC", "SEC_LAUNCH_FAIL",
                "SEC.COM splash not reached", raw_tail=out_sc,
            )
            self.ensure_j_prompt(round_no)
            return

        out_pm = self.open_plugin_mgr()
        grid_s, wraps_s = parse_vt100_grid(out_pm, 24, 80)
        full_s = "\n".join(grid_s)
        if wraps_s > 0:
            self.record_anomaly(
                round_no, "Suite5_SEC", "SEC_COL_WRAP",
                f"SEC.COM caused {wraps_s} wrap(s) in 80x24",
                screen=grid_s, raw_tail=out_pm,
            )
        if (
            "BADABI" in full_s
            or "BADHDR" in full_s
            or "Loaded: [2/16]" not in full_s
        ):
            self.record_anomaly(
                round_no, "Suite5_SEC", "SEC_ABI_NOT_REJECTED",
                "SEC.COM failed rejecting BADABI/BADHDR (want [2/16])",
                screen=grid_s, raw_tail=out_pm,
            )
        self.check_slot_grid(
            round_no, "Suite5_SEC", out_pm, 24, 80,
            [
                (0, "ROT13.PRL", "RESIDENT"),
                (1, "DIFF.PRL", "RESIDENT"),
            ],
        )

        self.drv.write(b"\x1b")
        self.drv.read_until(b"for about", timeout=12.0)
        self.drv.drain(0.3)
        if not self.exit_from_splash():
            self.ensure_j_prompt(round_no)
        self.pass_check(f"[R{round_no}] Suite 5 SEC.COM parity completed.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL Option 3 Plugin Versioning & ABI Soak"
    )
    parser.add_argument(
        "--duration", type=int, default=7200,
        help="Target soak duration in seconds (default: 7200 = 2 hours)",
    )
    parser.add_argument(
        "--rounds", type=int, default=0,
        help="Optional fixed number of rounds (overrides --duration if > 0)",
    )
    parser.add_argument(
        "--skip-deploy", action="store_true",
        help="Skip XMODEM deployment of SE.COM, SEC.COM, and 22 plugins",
    )
    parser.add_argument(
        "--deploy-core", action="store_true",
        help="Deploy only SE.COM, SEC.COM, and PLUGIN.PRL via XMODEM",
    )
    parser.add_argument(
        "--skip-fixtures", action="store_true",
        help="Skip XMODEM deployment of tampered BAD*.PRL fixtures",
    )
    parser.add_argument(
        "--endpoint", default="tcp://172.19.0.1:7001",
        help="RC2014 Port A serial bridge endpoint",
    )
    parser.add_argument(
        "--summary",
        default=os.path.join(REPO_ROOT, "scratch", "hil_option3_summary.json"),
        help="Output JSON anomaly summary path",
    )
    args = parser.parse_args()

    t0 = time.monotonic()
    os.makedirs(os.path.dirname(args.summary), exist_ok=True)
    versions = load_cpm_versions()
    if len(versions) < 22:
        print(f"[-] Step 1: Expected 22 [cpm] versions, got {len(versions)}",
              flush=True)
        return 1

    print("[*] Step 1: Connecting to physical RC2014 Port A...", flush=True)
    drv = SerialDriver(endpoint=args.endpoint, baudrate=115200, timeout=2.0)
    drv.open()
    ctrl = RC2014Controller(drv, target_drive="J:")

    try:
        with tempfile.TemporaryDirectory(prefix="hil_opt3_") as tmp:
            harness = Option3HilHarness(
                drv, ctrl, versions, tmp, args.summary
            )
            if not harness.ensure_j_prompt(0):
                print("[-] Step 1: Failed reaching J> prompt on RC2014.",
                      flush=True)
                return 1
            print("[+] Step 1: RC2014 synchronized at Drive J:.", flush=True)

            # Step 2: Deploy binaries and tampered fixtures via XMODEM
            if args.deploy_core:
                print("[*] Step 2: Deploying updated SE.COM, SEC.COM, and "
                      "PLUGIN.PRL via XMODEM...", flush=True)
                core_files = [
                    os.path.join(REPO_ROOT, "SE.COM"),
                    os.path.join(REPO_ROOT, "SEC.COM"),
                    os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"),
                ]
                for idx, fp in enumerate(core_files, 1):
                    print(
                        f"[*] Step 2: [{idx}/3] Deploying "
                        f"{os.path.basename(fp)}...",
                        flush=True,
                    )
                    if not harness.xm.send_file(fp, erase=True):
                        print(f"[-] Step 2: Failed deploying {fp}", flush=True)
                        return 1
                print("[+] Step 2: Updated SE.COM, SEC.COM, and PLUGIN.PRL "
                      "deployed.", flush=True)
            elif not args.skip_deploy:
                print("[*] Step 2: Deploying SE.COM, SEC.COM, and all 22 "
                      "CP/M plugins via XMODEM...", flush=True)
                files_to_send = [
                    os.path.join(REPO_ROOT, "SE.COM"),
                    os.path.join(REPO_ROOT, "SEC.COM"),
                ] + [
                    os.path.join(REPO_ROOT, "plugins", fn)
                    for _, fn in ALL_CPM_PLUGINS
                ]
                for idx, fp in enumerate(files_to_send, 1):
                    if not os.path.isfile(fp):
                        print(f"[-] Step 2: Missing binary {fp}", flush=True)
                        return 1
                    print(
                        f"[*] Step 2: [{idx}/{len(files_to_send)}] "
                        f"Deploying {os.path.basename(fp)}...",
                        flush=True,
                    )
                    if not harness.xm.send_file(fp, erase=True):
                        print(f"[-] Step 2: Failed deploying {fp}", flush=True)
                        return 1
                print("[+] Step 2: All 24 core/plugin binaries deployed.",
                      flush=True)
            else:
                print("[+] Step 2: Core/plugin deploy skipped (--skip-deploy).",
                      flush=True)

            if not args.skip_fixtures:
                print("[*] Step 3: Building and deploying 6 tampered/edge "
                      "PRL fixtures + 0-byte BADEMPTY.PRL...", flush=True)
                fixtures = make_tampered_fixtures(tmp)
                for fp in fixtures:
                    if not harness.xm.send_file(fp, erase=True):
                        print(f"[-] Step 3: Failed deploying {fp}", flush=True)
                        return 1
                # Create true 0-byte CP/M file via SAVE 0 BADEMPTY.PRL
                drv.reset_buffers()
                drv.write(b"ERA BADEMPTY.PRL\r")
                drv.read_until(b"J>", timeout=8.0)
                drv.write(b"SAVE 0 BADEMPTY.PRL\r")
                drv.read_until(b"J>", timeout=8.0)
                print("[+] Step 3: Deployed 6 fixtures + BADEMPTY.PRL.",
                      flush=True)
            else:
                print("[+] Step 3: Fixture deploy skipped (--skip-fixtures).",
                      flush=True)

            # Step 4: Continuous soak loop
            deadline = t0 + args.duration
            round_no = 0
            print(
                f"[*] Step 4: Starting Option 3 HIL soak "
                f"(duration={args.duration}s, rounds={args.rounds})...",
                flush=True,
            )
            while True:
                if args.rounds > 0 and round_no >= args.rounds:
                    break
                if args.rounds == 0 and time.monotonic() >= deadline:
                    break
                round_no += 1
                harness.stats["rounds"] = round_no
                elapsed_s = time.monotonic() - t0
                print(
                    f"\n[*] === Round {round_no} (elapsed {elapsed_s:.0f}s / "
                    f"{args.duration}s) ===",
                    flush=True,
                )
                harness.run_suite_all_22(round_no)
                if args.rounds == 0 and time.monotonic() >= deadline:
                    break
                harness.run_suite_120x40(round_no)
                if args.rounds == 0 and time.monotonic() >= deadline:
                    break
                harness.run_suite_lifecycle(round_no)
                if args.rounds == 0 and time.monotonic() >= deadline:
                    break
                harness.run_suite_abi_reject(round_no)
                if args.rounds == 0 and time.monotonic() >= deadline:
                    break
                harness.run_suite_sec_parity(round_no)

                # Every 3rd round, perform real PDU cold-boot persistence check
                if (
                    round_no % 3 == 0
                    and (args.rounds == 0 and time.monotonic() < deadline)
                ):
                    print(
                        f"[*] [R{round_no}] Periodic PDU cold-boot check...",
                        flush=True,
                    )
                    harness.stats["cold_boots"] += 1
                    if not ctrl.cold_boot(timeout=40.0):
                        harness.record_anomaly(
                            round_no, "PDU_Boot", "COLD_BOOT_FAIL",
                            "Periodic PDU cold boot failed",
                        )
                    else:
                        harness.pass_check(
                            f"[R{round_no}] Periodic PDU cold boot OK."
                        )
                harness.flush_summary()

            harness.flush_summary()
            elapsed = time.monotonic() - t0
            print(
                f"[*] Step 4: Soak finished: rounds={harness.stats['rounds']} "
                f"passed={harness.stats['checks_passed']} "
                f"anomalies={len(harness.anomalies)} "
                f"cold_boots={harness.stats['cold_boots']} "
                f"recoveries={harness.stats['recoveries']}",
                flush=True,
            )
            if harness.anomalies:
                print(
                    f"[-] Option 3 HIL soak detected "
                    f"{len(harness.anomalies)} anomaly(ies). "
                    f"Summary: {args.summary}",
                    flush=True,
                )
                return 1
            print(
                f"[+] All RC2014 HIL Option 3 Plugin Versioning tests PASSED "
                f"in {elapsed:.2f}s!",
                flush=True,
            )
            return 0
    finally:
        drv.close()


if __name__ == "__main__":
    sys.exit(main())
