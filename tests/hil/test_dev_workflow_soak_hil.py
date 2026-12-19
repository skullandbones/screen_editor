#!/usr/bin/env python3
"""Physical RC2014 HIL Overnight Soak: End-to-End Code Development Workflow.

Exercises a complete C99-Lite software development lifecycle on physical
RC2014 Z80/Z180 silicon (Drive J:, Port A :7001, Port B :7002, APC PDU
Outlet 1) combining SE.COM, GIT.COM, SECZ80.PRL, Z80ASM.PRL, and Z80DBG.PRL:

  Step 1: APC PDU power-on / cold boot, CP/NET staging of SE.COM, PLUGIN.PRL,
          SECZ80.PRL, Z80ASM.PRL, Z80DBG.PRL, RUNCOM.PRL, GIT.COM, and
          PLUGIN.CFG to Drive J:, post-deploy reboot, and live Port B
          CpnetSerialServer (--git).
  Step 2: Verify constant Splash Free KB, interactively create a
          sophisticated Hello World C99-Lite program (HELLO.C) inside
          SE.COM, compile via SECZ80.PRL -> Z80ASM.PRL (.SYM) -> Quick-Run,
          and commit V1 to a new GIT.COM repository (HELLOAPP on main).
  Step 3: Create branch FEATBAN via GIT.COM, enhance HELLO.C in SE.COM
          (V2 + banner()), compile/assemble/Quick-Run, and commit on FEATBAN.
  Step 4: Branch FEATMATH from main, create NOTES.TXT in SE.COM, commit on
          FEATMATH, then merge both FEATBAN and FEATMATH into main with
          --no-ff and verify merged host Git history & post-sync on J:.
  Step 5: Intentional Bug A (compile-time syntax/semantic errors) on branch
          BUGSYN -> evaluate SECZ80.PRL Error Modal navigation & jump-to-line
          -> fix bugs in SE.COM -> verify clean 0-error compile -> cleanup.
  Step 6: Intentional Bug B (runtime logic bug in score()) on branch BUGLOG
          -> evaluate Z80DBG.PRL [V] VERIFY lockstep oracle, symbol BP
          (_SCORE), [S]/[N]/[U] stepping -> catch buggy output -> fix in
          SE.COM -> re-verify 0 VFY diffs & correct output -> merge to main.
  Step 7: Intentional Bug C (runtime infinite-loop hang) on branch BUGHANG
          -> compile/Quick-Run -> live Ctrl+C [BREAK] -> [D] Debug View
          inspection & single-step inside loop -> clean exit & branch drop.
  Step 8: Rebuild merged main HELLO.COM, run bare-metal at J> CP/M prompt,
          verify exact output, and audit clean host Git repository state.
"""

import argparse
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_deployer import CpnetDeployer
from tests.hil.cpnet_server import CpnetSerialServer
from tests.hil.cpnet_term import create_auth_file_entry
from tests.hil.pdu_manager import PDUManager
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z~]")
FREE_KB_RE = re.compile(rb"Free:\s*(\d+)\s*KB")
LINE1_RE = re.compile(rb"Line\s+1/\d+")

QR_BDG_EX = b"[EXITED: R=Run A=Args L=Load D=Debug Q=Exit]"
QR_BDG_BR = b"[BREAK:  R=Run A=Args L=Load D=Debug Q=Exit]"

OUT_V1 = b"HELLO_RC2014:V1:F=13:S=29:BDOS=0022"
OUT_V2 = b"HELLO_RC2014:V2:F=13:S=29:BDOS=0022"
OUT_BUGGY = b"HELLO_RC2014:V2:F=13:S=116:BDOS=0022"
BANNER_TXT = b"RC2014 STUDIO"

PLUGIN_CFG_DATA = (
    "SLOT0=SECZ80.PRL,DYNAMIC\r\n"
    "SLOT1=Z80ASM.PRL,DYNAMIC\r\n"
    "SLOT2=Z80DBG.PRL,DYNAMIC\r\n"
    "SLOT3=RUNCOM.PRL,DYNAMIC\r\n"
    "SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
    "SLOT8=\r\nSLOT9=\r\nSLOT10=\r\nSLOT11=\r\n"
    "SLOT12=\r\nSLOT13=\r\nSLOT14=\r\nSLOT15=\r\n"
)

HELLO_V1_LINES = [
    "// Sophisticated Hello World for RC2014 SECZ80",
    "#include <stdio.h>",
    "#include <stdbool.h>",
    "#define APP_VER 1",
    "int fib(int n)",
    "{",
    "    if (n <= 1) return n;",
    "    return fib(n - 1) + fib(n - 2);",
    "}",
    "int score(int a, int b)",
    "{",
    "    return a + b + 12;",
    "}",
    "void banner(void)",
    "{",
    "    int hdr = 1;",
    "    putchar(13);",
    "    putchar(10);",
    "}",
    "int main(void)",
    "{",
    "    bool ok = true;",
    "    int f7 = fib(7);",
    "    int sc = score(10, 7);",
    "    int ver = bdos(12, 0);",
    "    int loop_ok = 1;",
    "    banner();",
    "    if (ok && loop_ok) {",
    '        printf("HELLO_RC2014:V%d:F=%d:S=%d:BDOS=",',
    "               APP_VER, f7, sc);",
    "        print_hex(ver);",
    "        putchar(13);",
    "        putchar(10);",
    "    }",
    "}",
]


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.025) -> None:
    for byte in data:
        drv.write(bytes([byte]))
        time.sleep(delay)


def read_plain_until(
    drv: SerialDriver, marker: bytes, timeout: float = 25.0
) -> tuple:
    raw = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            if marker in strip_ansi(raw):
                time.sleep(0.15)
                raw += drv.drain(0.2)
                return raw, strip_ansi(raw), True
        else:
            time.sleep(0.03)
    return raw, strip_ansi(raw), (marker in strip_ansi(raw))


def read_plain_until_any(
    drv: SerialDriver, markers: list, timeout: float = 35.0
) -> tuple:
    raw = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            plain = strip_ansi(raw)
            for mk in markers:
                if mk in plain:
                    time.sleep(0.15)
                    raw += drv.drain(0.2)
                    return raw, strip_ansi(raw), mk
        else:
            time.sleep(0.03)
    plain = strip_ansi(raw)
    for mk in markers:
        if mk in plain:
            return raw, plain, mk
    return raw, plain, None


def read_plain_until_re(
    drv: SerialDriver, pattern: re.Pattern, timeout: float = 45.0
) -> tuple:
    raw = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            if pattern.search(strip_ansi(raw)):
                time.sleep(0.15)
                raw += drv.drain(0.2)
                return raw, strip_ansi(raw), True
        else:
            time.sleep(0.03)
    return raw, strip_ansi(raw), bool(pattern.search(strip_ansi(raw)))


def drain_until_quiet(
    drv: SerialDriver, quiet: float = 1.5, max_wait: float = 12.0
) -> bytes:
    raw = b""
    end = time.monotonic() + max_wait
    last_rx = time.monotonic()
    while time.monotonic() < end:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            last_rx = time.monotonic()
        elif time.monotonic() - last_rx >= quiet:
            break
        else:
            time.sleep(0.04)
    return raw


def send_cpm_cmd(
    drv: SerialDriver, cmd: str, timeout: float = 30.0
) -> tuple:
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.025)
    _, plain, ok = read_plain_until(drv, b"J>", timeout=timeout)
    return plain, ok


def run_git_cmd(
    drv: SerialDriver,
    cmd: str,
    username: str,
    password: str,
    timeout: float = 120.0,
) -> tuple:
    """Run a GIT.COM CLI command, answering X25519/auth prompts if shown."""
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.025)
    raw = b""
    deadline = time.monotonic() + timeout
    sent_user = False
    sent_pass = False
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            plain = strip_ansi(raw)
            if not sent_user and b"Git user:" in plain:
                sent_user = True
                time.sleep(0.15)
                send_slow(drv, f"{username}\r".encode("ascii"), delay=0.03)
            elif not sent_pass and b"Password:" in plain:
                sent_pass = True
                time.sleep(0.15)
                send_slow(drv, f"{password}\r".encode("ascii"), delay=0.03)
            if b"\nJ>" in plain or plain.rstrip().endswith(b"J>"):
                time.sleep(0.15)
                raw += drv.drain(0.2)
                return strip_ansi(raw), True
        else:
            time.sleep(0.03)
    return strip_ansi(raw), False


def git_host(repo_dir: str, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=repo_dir,
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout


def deploy_assets(drv_a: SerialDriver, port_b: str) -> bool:
    """Stage SE.COM, toolchain plugins, GIT.COM, and PLUGIN.CFG to J:."""
    files = [
        (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
        (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
        (os.path.join(REPO_ROOT, "plugins", "SECZ80.PRL"), "SECZ80.PRL"),
        (os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL"), "Z80ASM.PRL"),
        (os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL"), "Z80DBG.PRL"),
        (os.path.join(REPO_ROOT, "plugins", "RUNCOM.PRL"), "RUNCOM.PRL"),
        (os.path.join(REPO_ROOT, "GIT.COM"), "GIT.COM"),
    ]
    for path, name in files:
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing binary {name} at {path}", flush=True)
            return False
    with tempfile.TemporaryDirectory(prefix="hil_devwf_cfg_") as td:
        cfg_path = os.path.join(td, "PLUGIN.CFG")
        with open(cfg_path, "wb") as fp:
            fp.write(PLUGIN_CFG_DATA.encode("ascii"))
        files.append((cfg_path, "PLUGIN.CFG"))
        dep = CpnetDeployer(
            console_driver=drv_a,
            aux_endpoint=port_b,
            aux_baudrate=115200,
            target_drive="J:",
            virtual_drive="K:",
            cpnet_drive="A:",
        )
        return dep.deploy_files(files, verify=True, unmount_after=True)


def launch_se_splash(drv: SerialDriver) -> tuple:
    drv.drain(0.15)
    send_slow(drv, b"SE\r", delay=0.03)
    _, plain, ok = read_plain_until(drv, b"for about", timeout=35.0)
    return plain, ok


def open_se_file(drv: SerialDriver, filename: str) -> tuple:
    drv.drain(0.15)
    send_slow(drv, f"SE {filename}\r".encode("ascii"), delay=0.03)
    _, plain, ok = read_plain_until(drv, b"^K: Editor keys", timeout=35.0)
    return plain, ok


def exit_se_to_cpm(drv: SerialDriver, discard: bool = False) -> tuple:
    """Exit SE.COM cleanly from Editor Mode to J> CP/M prompt."""
    drv.drain(0.15)
    drv.write(b"\x11")  # Ctrl+Q
    _, p_q, hit = read_plain_until_any(
        drv, [b"Save changes", b"J>", b"for about"], timeout=20.0
    )
    if hit == b"Save changes":
        drv.drain(0.1)
        drv.write(b"n" if discard else b"y")
        _, p_q, ok = read_plain_until(drv, b"J>", timeout=20.0)
        return p_q, ok
    if hit == b"for about":
        drv.drain(0.1)
        drv.write(b"q")
        _, p_q, ok = read_plain_until(drv, b"J>", timeout=20.0)
        return p_q, ok
    return p_q, (hit == b"J>")


def save_file_in_se(drv: SerialDriver, filename: str = "") -> tuple:
    """Save active buffer via Ctrl+S (optionally providing new filename)."""
    drv.drain(0.15)
    drv.write(b"\x13")  # Ctrl+S
    _, p_sv, hit = read_plain_until_any(
        drv,
        [b"SAVE FILE", b"Save Complete", b"Press any key", b"^K: Editor keys"],
        timeout=20.0,
    )
    if hit == b"SAVE FILE":
        drv.drain(0.15)
        if filename:
            send_slow(drv, f"{filename}\r".encode("ascii"), delay=0.025)
        else:
            drv.write(b"\r")
        _, p_sv, hit = read_plain_until_any(
            drv,
            [b"^K: Editor keys", b"Save Complete", b"Press any key",
             b"Overwrite"],
            timeout=25.0,
        )
        if hit == b"Overwrite":
            drv.drain(0.1)
            drv.write(b"y")
            _, p_sv, hit = read_plain_until_any(
                drv, [b"^K: Editor keys", b"Save Complete", b"Press any key"],
                timeout=25.0,
            )
    if hit == b"^K: Editor keys":
        return p_sv, True
    if hit in (b"Save Complete", b"Press any key"):
        drv.drain(0.15)
        drv.write(b" ")
        _, p_ed, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
        return p_ed, ok
    return p_sv, False


def replace_in_se(drv: SerialDriver, find_str: str, repl_str: str) -> tuple:
    """Use SE.COM Ctrl+R Find & Replace to perform deterministic edit."""
    drv.drain(0.15)
    drv.write(b"\x14")  # Ctrl+T top of file
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(b"\x12")  # Ctrl+R
    _, p_f, ok = read_plain_until(drv, b"Find:", timeout=15.0)
    if not ok:
        return p_f, False
    drv.drain(0.1)
    send_slow(drv, f"{find_str}\r".encode("ascii"), delay=0.02)
    _, p_r, ok = read_plain_until(drv, b"Replace with:", timeout=20.0)
    if not ok:
        return p_r, False
    drv.drain(0.1)
    send_slow(drv, f"{repl_str}\r".encode("ascii"), delay=0.02)
    _, p_cf, hit = read_plain_until_any(
        drv,
        [b"Replace this occurrence?", b"Replace?", b"Not Found", b"not found"],
        timeout=20.0,
    )
    if hit not in (b"Replace this occurrence?", b"Replace?"):
        return p_cf, False
    drv.drain(0.1)
    drv.write(b"y")
    _, p_dn, hit2 = read_plain_until_any(
        drv,
        [b"^K: Editor keys", b"Press any key", b"Replace this occurrence?",
         b"Col "],
        timeout=15.0,
    )
    if hit2 == b"Press any key":
        drv.drain(0.1)
        drv.write(b" ")
        _, p_dn, _ = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    elif hit2 == b"Replace this occurrence?":
        drv.drain(0.1)
        drv.write(b"\x1b")
        _, p_dn, _ = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    time.sleep(0.25)
    drv.drain(0.15)
    return p_dn, (hit2 is not None)


def launch_plugin_slot(drv: SerialDriver, slot_digit: bytes) -> tuple:
    """Open Ctrl+P Plugin Palette and invoke specified slot digit."""
    drv.drain(0.2)
    drv.write(b"\x10")
    _, p_cp, ok = read_plain_until(drv, b"SECZ80", timeout=15.0)
    if not ok:
        return p_cp, False
    drv.drain(0.15)
    drv.write(slot_digit)
    time.sleep(0.15)
    drv.write(b"\r")
    return p_cp, True


def compile_assemble_and_quickrun(
    drv: SerialDriver, expected_out: bytes, extra_marker: bytes = b""
) -> tuple:
    """Run SECZ80 -> [O] Open ASM -> Z80ASM [S] .SYM -> [R] Quick-Run -> [Q]."""
    p_cp0, ok = launch_plugin_slot(drv, b"0")
    if not ok:
        return False, f"Ctrl+P SECZ80 launch failed. {repr(p_cp0[-200:])}"
    _, p_rep, hit = read_plain_until_any(
        drv, [b"SECZ80 C COMPILER REPORT", b"ERROR(S)"], timeout=50.0
    )
    if (hit != b"SECZ80 C COMPILER REPORT"
            or b"HELLO.ASM (OK)" not in p_rep
            or b"Errors : 0" not in p_rep):
        return False, f"SECZ80 compile failed. {repr(p_rep[-300:])}"

    drv.drain(0.15)
    drv.write(b"o")
    raw_oa, _, ok = read_plain_until_re(drv, LINE1_RE, timeout=55.0)
    raw_oa += drain_until_quiet(drv, quiet=1.5, max_wait=12.0)
    p_oa = strip_ansi(raw_oa)
    if not ok or b"HELLO.ASM" not in p_oa:
        return False, f"[O] Open HELLO.ASM failed. {repr(p_oa[-250:])}"

    p_cp1, ok = launch_plugin_slot(drv, b"1")
    if not ok:
        return False, f"Ctrl+P Z80ASM launch failed. {repr(p_cp1[-200:])}"
    _, p_as, hit = read_plain_until_any(
        drv, [b"Write .SYM", b"ERROR(S)"], timeout=60.0
    )
    if hit != b"Write .SYM" or b"HELLO.COM" not in p_as:
        return False, f"Z80ASM assemble failed. {repr(p_as[-300:])}"

    drv.drain(0.15)
    drv.write(b"s")
    _, p_sy, ok = read_plain_until(drv, b"Wrote .SYM", timeout=20.0)
    if not ok:
        return False, f"Z80ASM [S] Write .SYM failed. {repr(p_sy[-200:])}"

    drv.drain(0.15)
    drv.write(b"r")
    _, p_qr, ok = read_plain_until(drv, QR_BDG_EX, timeout=45.0)
    if not ok or expected_out not in p_qr:
        return False, f"Quick-Run output mismatch. {repr(p_qr[-350:])}"
    if extra_marker and extra_marker not in p_qr:
        return False, f"Quick-Run missing marker {extra_marker!r}."

    drv.drain(0.15)
    drv.write(b"q")
    _, p_q, ok = read_plain_until(drv, b"HELLO.ASM", timeout=20.0)
    if not ok:
        return False, f"Quick-Run [Q] return failed. {repr(p_q[-200:])}"
    return True, "OK"


def run_z80dbg_verify(
    drv: SerialDriver, sym_bp: bytes, expected_out: bytes
) -> tuple:
    """Launch Z80DBG (Slot 2) in [V] VERIFY mode with symbol BP & steps."""
    p_cp2, ok = launch_plugin_slot(drv, b"2")
    if not ok:
        return False, f"Ctrl+P Z80DBG launch failed. {repr(p_cp2[-200:])}"
    _, p_dg, ok = read_plain_until(drv, b"[PAUSED]", timeout=35.0)
    if not ok or b"HELLO.COM" not in p_dg:
        return False, f"Z80DBG load HELLO.COM failed. {repr(p_dg[-250:])}"

    drv.drain(0.15)
    drv.write(b"v")
    _, p_vf, ok = read_plain_until(drv, b"[VFY]", timeout=15.0)
    if not ok:
        return False, f"Z80DBG [V] VERIFY mode failed. {repr(p_vf[-200:])}"

    drv.drain(0.15)
    drv.write(b"b")
    _, p_bp, ok = read_plain_until(drv, b"TOGGLE BREAKPOINT", timeout=15.0)
    if not ok:
        return False, f"Z80DBG [B] modal missing. {repr(p_bp[-200:])}"
    drv.drain(0.15)
    send_slow(drv, sym_bp + b"\r", delay=0.03)
    _, p_bs, ok = read_plain_until(drv, b"BP set at", timeout=15.0)
    if not ok:
        return False, f"Z80DBG BP {sym_bp!r} failed. {repr(p_bs[-200:])}"

    drv.drain(0.15)
    drv.write(b"r")
    _, p_bh, ok = read_plain_until(drv, b"Breakpoint hit", timeout=35.0)
    if not ok or b"VFY @" in p_bh:
        return False, f"Z80DBG BP hit/VFY failed. {repr(p_bh[-250:])}"

    for key, label in ((b"s", "Step Into"), (b"n", "Step Over"),
                       (b"u", "Step Out")):
        drv.drain(0.15)
        drv.write(key)
        _, p_st, ok = read_plain_until(drv, b"[PAUSED]", timeout=25.0)
        if not ok or b"VFY @" in p_st:
            return False, f"Z80DBG {label} failed. {repr(p_st[-250:])}"

    drv.drain(0.15)
    drv.write(b"b")
    read_plain_until(drv, b"TOGGLE BREAKPOINT", timeout=15.0)
    drv.drain(0.15)
    send_slow(drv, b"-\r", delay=0.03)
    read_plain_until(drv, b"cleared", timeout=15.0)

    drv.drain(0.15)
    drv.write(b"r")
    _, p_dn, ok = read_plain_until(
        drv, b"[EXITED: Ctrl+] Debug]", timeout=55.0
    )
    if not ok or expected_out not in p_dn or b"VFY @" in p_dn:
        return False, f"Z80DBG VERIFY run failed. {repr(p_dn[-300:])}"

    drv.drain(0.15)
    drv.write(b"\x1d")
    _, p_dv, ok = read_plain_until(drv, b"[EXITED]", timeout=15.0)
    if not ok:
        return False, f"Z80DBG Ctrl+] failed. {repr(p_dv[-200:])}"
    drv.drain(0.15)
    drv.write(b"q")
    _, p_q, ok = read_plain_until(drv, b"HELLO.ASM", timeout=20.0)
    if not ok:
        return False, f"Z80DBG [Q] return failed. {repr(p_q[-200:])}"
    return True, "OK"


def run_single_cycle(
    drv: SerialDriver,
    git_root: str,
    username: str,
    password: str,
    cycle_num: int,
    baseline_free_kb: list,
) -> tuple:
    """Execute one full 7-step end-to-end dev/git/compile/debug cycle."""
    tag = f"[Cycle {cycle_num}]"
    repo_dir = os.path.join(git_root, "HELLOAPP")

    # ------------------------------------------------------------------
    # Step 2: Reset workspace, create V1 HELLO.C in SE.COM, build, GIT INIT
    # ------------------------------------------------------------------
    print(f"[*] Step 2: {tag} Creating V1 HELLO.C in SE.COM, compiling with "
          "SECZ80, and committing on main via GIT.COM...", flush=True)
    if os.path.exists(repo_dir):
        shutil.rmtree(repo_dir)
    for fn in ("HELLO.C", "HELLO.ASM", "HELLO.COM", "HELLO.SYM", "NOTES.TXT"):
        send_cpm_cmd(drv, f"ERA {fn}", timeout=15.0)

    p_sp, ok = launch_se_splash(drv)
    m_free = FREE_KB_RE.search(p_sp)
    if not ok or not m_free:
        return False, f"Step 2: Splash/Free KB missing. {repr(p_sp[-250:])}"
    free_kb = int(m_free.group(1))
    if not baseline_free_kb:
        baseline_free_kb.append(free_kb)
    elif free_kb != baseline_free_kb[0]:
        return False, (
            f"Step 2: Free KB leak detected: {free_kb} vs {baseline_free_kb[0]}"
        )

    drv.drain(0.15)
    drv.write(b"e")
    _, p_ed, ok = read_plain_until(drv, b"^K: Editor keys", timeout=20.0)
    if not ok:
        return False, f"Step 2: Enter Editor Mode failed. {repr(p_ed[-250:])}"

    for line in HELLO_V1_LINES:
        send_slow(drv, (line + "\r").encode("ascii"), delay=0.012)
        time.sleep(0.06)
    drv.drain(0.25)

    p_sv, ok = save_file_in_se(drv, "HELLO.C")
    if not ok:
        return False, f"Step 2: Save HELLO.C failed. {repr(p_sv[-250:])}"

    ok_b, msg_b = compile_assemble_and_quickrun(drv, OUT_V1)
    if not ok_b:
        return False, f"Step 2: V1 build/run failed: {msg_b}"

    p_ex, ok = exit_se_to_cpm(drv, discard=False)
    if not ok:
        return False, f"Step 2: Exit SE.COM failed. {repr(p_ex[-200:])}"

    out_in, ok = run_git_cmd(
        drv, "GIT INIT HELLOAPP", username, password, timeout=180.0
    )
    if not ok or b"HELLOAPP" not in out_in:
        return False, f"Step 2: GIT INIT HELLOAPP failed. {repr(out_in[-250:])}"
    out_ad, ok = run_git_cmd(drv, "GIT ADD HELLO.C", username, password)
    if not ok:
        return False, f"Step 2: GIT ADD HELLO.C failed. {repr(out_ad[-250:])}"
    out_cm, ok = run_git_cmd(
        drv, 'GIT COMMIT -m "feat: initial hello world v1"',
        username, password,
    )
    if not ok or b"initial hello world v1" not in out_cm:
        return False, f"Step 2: GIT COMMIT V1 failed. {repr(out_cm[-250:])}"
    print(f"[+] Step 2: {tag} Free={free_kb} KB, V1 HELLO.C built, verified, "
          "and committed on main.", flush=True)

    # ------------------------------------------------------------------
    # Step 3: Branch FEATBAN -> edit HELLO.C in SE.COM -> build -> commit
    # ------------------------------------------------------------------
    print(f"[*] Step 3: {tag} Branching FEATBAN, enhancing HELLO.C in SE.COM, "
          "building V2, and committing...", flush=True)
    out_b1, ok = run_git_cmd(
        drv, "GIT CHECKOUT -B FEATBAN", username, password
    )
    if not ok or b"FEATBAN" not in out_b1.upper():
        return False, (
            f"Step 3: GIT CHECKOUT -B FEATBAN failed. {out_b1[-250:]!r}"
        )

    p_o1, ok = open_se_file(drv, "HELLO.C")
    if not ok or b"APP_VER 1" not in p_o1:
        return False, f"Step 3: Open HELLO.C failed. {repr(p_o1[-250:])}"
    p_r1, ok = replace_in_se(drv, "#define APP_VER 1", "#define APP_VER 2")
    if not ok:
        return False, f"Step 3: Replace APP_VER failed. {repr(p_r1[-250:])}"
    p_r2, ok = replace_in_se(
        drv, "int hdr = 1;",
        'printf("RC2014 STUDIO");',
    )
    if not ok:
        return False, f"Step 3: Replace banner() failed. {repr(p_r2[-250:])}"
    p_sv2, ok = save_file_in_se(drv)
    if not ok:
        return False, f"Step 3: Save V2 HELLO.C failed. {repr(p_sv2[-250:])}"

    ok_b2, msg_b2 = compile_assemble_and_quickrun(
        drv, OUT_V2, extra_marker=BANNER_TXT
    )
    if not ok_b2:
        return False, f"Step 3: V2 build/run failed: {msg_b2}"
    p_ex2, ok = exit_se_to_cpm(drv, discard=False)
    if not ok:
        return False, f"Step 3: Exit SE.COM failed. {repr(p_ex2[-200:])}"

    out_ad2, ok = run_git_cmd(drv, "GIT ADD HELLO.C", username, password)
    if not ok:
        return False, f"Step 3: GIT ADD V2 failed. {repr(out_ad2[-250:])}"
    out_cm2, ok = run_git_cmd(
        drv, 'GIT COMMIT -m "feat: add studio banner v2"',
        username, password,
    )
    if not ok or b"studio banner v2" not in out_cm2:
        return False, f"Step 3: GIT COMMIT V2 failed. {repr(out_cm2[-250:])}"
    print(f"[+] Step 3: {tag} FEATBAN V2 built, Quick-Run verified, and "
          "committed.", flush=True)

    # ------------------------------------------------------------------
    # Step 4: Branch FEATMATH from main -> create NOTES.TXT -> merge both
    # ------------------------------------------------------------------
    print(f"[*] Step 4: {tag} Branching FEATMATH from main, creating "
          "NOTES.TXT, and merging FEATBAN + FEATMATH into main...", flush=True)
    out_m0, ok = run_git_cmd(drv, "GIT CHECKOUT main", username, password)
    if not ok:
        return False, f"Step 4: GIT CHECKOUT main failed. {repr(out_m0[-250:])}"
    out_b2, ok = run_git_cmd(
        drv, "GIT CHECKOUT -B FEATMATH", username, password
    )
    if not ok or b"FEATMATH" not in out_b2.upper():
        return False, (
            f"Step 4: GIT CHECKOUT -B FEATMATH failed. {out_b2[-250:]!r}"
        )

    p_sp4, ok = launch_se_splash(drv)
    if not ok:
        return False, f"Step 4: Launch SE splash failed. {repr(p_sp4[-200:])}"
    drv.write(b"e")
    _, p_e4, ok = read_plain_until(drv, b"^K: Editor keys", timeout=20.0)
    if not ok:
        return False, f"Step 4: Enter Editor Mode failed. {repr(p_e4[-200:])}"
    send_slow(
        drv,
        f"RC2014 HELLO STUDIO NOTES - CYCLE {cycle_num}\r"
        "fib(7)=13 score(10,7)=29\r".encode("ascii"),
        delay=0.015,
    )
    p_sn, ok = save_file_in_se(drv, "NOTES.TXT")
    if not ok:
        return False, f"Step 4: Save NOTES.TXT failed. {repr(p_sn[-250:])}"
    p_ex4, ok = exit_se_to_cpm(drv, discard=False)
    if not ok:
        return False, f"Step 4: Exit SE.COM failed. {repr(p_ex4[-200:])}"

    out_an, ok = run_git_cmd(drv, "GIT ADD NOTES.TXT", username, password)
    if not ok:
        return False, f"Step 4: GIT ADD NOTES.TXT failed. {repr(out_an[-250:])}"
    out_cn, ok = run_git_cmd(
        drv, 'GIT COMMIT -m "docs: add math verification notes"',
        username, password,
    )
    if not ok or b"verification notes" not in out_cn:
        return False, f"Step 4: GIT COMMIT NOTES failed. {repr(out_cn[-250:])}"

    out_m1, ok = run_git_cmd(drv, "GIT CHECKOUT main", username, password)
    if not ok:
        return False, f"Step 4: Return to main failed. {repr(out_m1[-250:])}"
    out_mg1, ok = run_git_cmd(
        drv, 'GIT MERGE --no-ff FEATBAN -m "Merge FEATBAN into main"',
        username, password, timeout=60.0,
    )
    if not ok or b"Updated HELLO.C" not in out_mg1:
        return False, f"Step 4: Merge FEATBAN failed. {repr(out_mg1[-300:])}"
    out_mg2, ok = run_git_cmd(
        drv, 'GIT MERGE --no-ff FEATMATH -m "Merge FEATMATH into main"',
        username, password, timeout=60.0,
    )
    if not ok or b"Updated NOTES.TXT" not in out_mg2:
        return False, f"Step 4: Merge FEATMATH failed. {repr(out_mg2[-300:])}"
    print(f"[+] Step 4: {tag} Merged FEATBAN & FEATMATH into main cleanly.",
          flush=True)

    # ------------------------------------------------------------------
    # Step 5: Bug A (Compile-Time Errors) -> SECZ80 Error Modal -> Fix
    # ------------------------------------------------------------------
    print(f"[*] Step 5: {tag} Injecting Bug A (compile-time errors) on "
          "BUGSYN and evaluating SECZ80.PRL Error Modal...", flush=True)
    out_bs, ok = run_git_cmd(
        drv, "GIT CHECKOUT -B BUGSYN", username, password
    )
    if not ok:
        return False, (
            f"Step 5: GIT CHECKOUT -B BUGSYN failed. {out_bs[-250:]!r}"
        )

    p_o5, ok = open_se_file(drv, "HELLO.C")
    if not ok or b"APP_VER 2" not in p_o5:
        return False, f"Step 5: Open HELLO.C failed. {repr(p_o5[-250:])}"
    p_b5, ok = replace_in_se(
        drv, "int loop_ok = 1;", "int loop_ok = bad1+bad2;"
    )
    if not ok:
        return False, f"Step 5: Inject Bug A failed. {repr(p_b5[-250:])}"
    p_s5, ok = save_file_in_se(drv)
    if not ok:
        return False, f"Step 5: Save Bug A HELLO.C failed. {repr(p_s5[-250:])}"

    p_cp5, ok = launch_plugin_slot(drv, b"0")
    if not ok:
        return False, f"Step 5: Ctrl+P SECZ80 failed. {repr(p_cp5[-200:])}"
    _, p_em, hit = read_plain_until_any(
        drv, [b"2 ERROR(S)", b"ERROR(S)", b"SECZ80 C COMPILER REPORT"],
        timeout=45.0,
    )
    if hit not in (b"2 ERROR(S)", b"ERROR(S)"):
        return False, f"Step 5: SECZ80 missed Bug A! {repr(p_em[-300:])}"

    drv.drain(0.15)
    drv.write(b"\x1b[B")
    time.sleep(0.25)
    drv.write(b"\x1b[A")
    time.sleep(0.25)
    drv.write(b"\r")  # Jump to buggy line
    _, p_jl, ok = read_plain_until(drv, b"bad1", timeout=20.0)
    if not ok:
        return False, f"Step 5: Jump to buggy line failed. {repr(p_jl[-250:])}"

    # Fix Bug A and verify clean 0-error compile
    p_fx5, ok = replace_in_se(
        drv, "int loop_ok = bad1+bad2;", "int loop_ok = 1;"
    )
    if not ok:
        return False, f"Step 5: Fix Bug A failed. {repr(p_fx5[-250:])}"
    p_s5f, ok = save_file_in_se(drv)
    if not ok:
        return False, f"Step 5: Save fixed Bug A failed. {repr(p_s5f[-250:])}"
    p_cp5f, ok = launch_plugin_slot(drv, b"0")
    if not ok:
        return False, f"Step 5: Recompile SECZ80 failed. {repr(p_cp5f[-200:])}"
    _, p_ok5, hit = read_plain_until_any(
        drv, [b"SECZ80 C COMPILER REPORT", b"ERROR(S)"], timeout=45.0
    )
    if hit != b"SECZ80 C COMPILER REPORT" or b"Errors : 0" not in p_ok5:
        return False, f"Step 5: Clean recompile failed. {repr(p_ok5[-300:])}"
    drv.drain(0.15)
    drv.write(b"\x1b")
    read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    exit_se_to_cpm(drv, discard=False)
    run_git_cmd(drv, "GIT CHECKOUT main", username, password)
    run_git_cmd(drv, "GIT BRANCH -D BUGSYN", username, password)
    print(f"[+] Step 5: {tag} Bug A caught by SECZ80 Error Modal, jumped, "
          "fixed, and recompiled cleanly.", flush=True)

    # ------------------------------------------------------------------
    # Step 6: Bug B (Runtime Logic Bug) -> Z80DBG VERIFY + BP -> Fix -> Merge
    # ------------------------------------------------------------------
    print(f"[*] Step 6: {tag} Injecting Bug B (logic bug in score()) on "
          "BUGLOG and evaluating Z80DBG.PRL [V] VERIFY + _SCORE BP...",
          flush=True)
    out_bl, ok = run_git_cmd(
        drv, "GIT CHECKOUT -B BUGLOG", username, password
    )
    if not ok:
        return False, (
            f"Step 6: GIT CHECKOUT -B BUGLOG failed. {out_bl[-250:]!r}"
        )

    p_o6, ok = open_se_file(drv, "HELLO.C")
    if not ok:
        return False, f"Step 6: Open HELLO.C failed. {repr(p_o6[-250:])}"
    p_b6, ok = replace_in_se(
        drv, "return a + b + 12;", "return a + b + 99;"
    )
    if not ok:
        return False, f"Step 6: Inject Bug B failed. {repr(p_b6[-250:])}"
    p_s6, ok = save_file_in_se(drv)
    if not ok:
        return False, f"Step 6: Save Bug B failed. {repr(p_s6[-250:])}"

    ok_b6, msg_b6 = compile_assemble_and_quickrun(drv, OUT_BUGGY)
    if not ok_b6:
        return False, f"Step 6: Buggy build/Quick-Run failed: {msg_b6}"
    ok_d6, msg_d6 = run_z80dbg_verify(drv, b"_SCORE", OUT_BUGGY)
    if not ok_d6:
        return False, f"Step 6: Z80DBG VERIFY on Bug B failed: {msg_d6}"

    # Return to HELLO.C, fix logic bug, rebuild, re-verify with Z80DBG VERIFY
    exit_se_to_cpm(drv, discard=False)
    p_o6f, ok = open_se_file(drv, "HELLO.C")
    if not ok:
        return False, f"Step 6: Reopen HELLO.C failed. {repr(p_o6f[-250:])}"
    p_f6, ok = replace_in_se(
        drv, "return a + b + 99;", "return a + b + 12;"
    )
    if not ok:
        return False, f"Step 6: Fix Bug B failed. {repr(p_f6[-250:])}"
    p_s6f, ok = save_file_in_se(drv)
    if not ok:
        return False, f"Step 6: Save fixed Bug B failed. {repr(p_s6f[-250:])}"

    ok_b6f, msg_b6f = compile_assemble_and_quickrun(
        drv, OUT_V2, extra_marker=BANNER_TXT
    )
    if not ok_b6f:
        return False, f"Step 6: Fixed build failed: {msg_b6f}"
    ok_d6f, msg_d6f = run_z80dbg_verify(drv, b"_FIB", OUT_V2)
    if not ok_d6f:
        return False, f"Step 6: Z80DBG VERIFY on fixed build failed: {msg_d6f}"

    exit_se_to_cpm(drv, discard=False)
    run_git_cmd(drv, "GIT CHECKOUT main", username, password)
    run_git_cmd(drv, "GIT BRANCH -D BUGLOG", username, password)
    print(f"[+] Step 6: {tag} Bug B caught & verified in Z80DBG [V] VERIFY "
          "(_SCORE & _FIB BPs, 0 diffs).", flush=True)

    # ------------------------------------------------------------------
    # Step 7: Bug C (Infinite Loop Hang) -> Live Ctrl+C [BREAK] -> [D] Debug
    # ------------------------------------------------------------------
    print(f"[*] Step 7: {tag} Injecting Bug C (infinite loop) on BUGHANG "
          "and evaluating live Ctrl+C [BREAK] + [D] Debug...", flush=True)
    out_bh, ok = run_git_cmd(
        drv, "GIT CHECKOUT -B BUGHANG", username, password
    )
    if not ok:
        return False, (
            f"Step 7: GIT CHECKOUT -B BUGHANG failed. {out_bh[-250:]!r}"
        )

    p_o7, ok = open_se_file(drv, "HELLO.C")
    if not ok:
        return False, f"Step 7: Open HELLO.C failed. {repr(p_o7[-250:])}"
    p_b7, ok = replace_in_se(
        drv, "banner();", "while (1) { f7++; }"
    )
    if not ok:
        return False, f"Step 7: Inject Bug C failed. {repr(p_b7[-250:])}"
    p_s7, ok = save_file_in_se(drv)
    if not ok:
        return False, f"Step 7: Save Bug C failed. {repr(p_s7[-250:])}"

    p_cp7, ok = launch_plugin_slot(drv, b"0")
    if not ok:
        return False, f"Step 7: Ctrl+P SECZ80 failed. {repr(p_cp7[-200:])}"
    _, p_r7, hit = read_plain_until_any(
        drv, [b"SECZ80 C COMPILER REPORT", b"ERROR(S)"], timeout=50.0
    )
    if hit != b"SECZ80 C COMPILER REPORT" or b"Errors : 0" not in p_r7:
        return False, (
            f"Step 7: SECZ80 Bug C compile failed. {repr(p_r7[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"o")
    read_plain_until_re(drv, LINE1_RE, timeout=55.0)
    drain_until_quiet(drv, quiet=1.5, max_wait=12.0)

    p_cp7a, ok = launch_plugin_slot(drv, b"1")
    if not ok:
        return False, f"Step 7: Ctrl+P Z80ASM failed. {repr(p_cp7a[-200:])}"
    _, p_a7, hit = read_plain_until_any(
        drv, [b"Write .SYM", b"ERROR(S)"], timeout=60.0
    )
    if hit != b"Write .SYM":
        return False, f"Step 7: Z80ASM Bug C failed. {repr(p_a7[-250:])}"
    drv.drain(0.15)
    drv.write(b"r")  # Quick-Run enters infinite loop!
    time.sleep(1.5)
    drv.write(b"\x03")  # Live Ctrl+C break!
    _, p_br, ok = read_plain_until(drv, QR_BDG_BR, timeout=20.0)
    if not ok:
        return False, f"Step 7: Live Ctrl+C [BREAK] failed. {repr(p_br[-300:])}"

    drv.drain(0.15)
    drv.write(b"d")  # Transition to Z80DBG Debug View on trapped loop
    _, p_db, ok = read_plain_until(drv, b"[PAUSED]", timeout=20.0)
    if not ok:
        return False, (
            f"Step 7: Post-break [D] Debug failed. {repr(p_db[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"s")  # Single-step inside infinite loop
    _, p_st7, ok = read_plain_until(drv, b"[PAUSED]", timeout=20.0)
    if not ok:
        return False, (
            f"Step 7: Post-break [S] step failed. {repr(p_st7[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"q")
    read_plain_until(drv, b"HELLO.ASM", timeout=20.0)
    exit_se_to_cpm(drv, discard=False)

    # Restore clean main HELLO.C and drop BUGHANG branch
    run_git_cmd(drv, "GIT RESET --HARD HEAD", username, password)
    out_cm7, ok = run_git_cmd(drv, "GIT CHECKOUT main", username, password)
    if not ok:
        return False, f"Step 7: Return to main failed. {repr(out_cm7[-250:])}"
    run_git_cmd(drv, "GIT BRANCH -D BUGHANG", username, password)
    print(f"[+] Step 7: {tag} Bug C infinite loop interrupted via Ctrl+C "
          "[BREAK], inspected in Z80DBG, and branch dropped cleanly.",
          flush=True)

    # ------------------------------------------------------------------
    # Step 8: Final bare-metal rebuild/run on main + Host Git Audit
    # ------------------------------------------------------------------
    print(f"[*] Step 8: {tag} Rebuilding merged main HELLO.COM, running "
          "bare-metal at J>, and auditing host Git history...", flush=True)
    p_o8, ok = open_se_file(drv, "HELLO.C")
    if not ok or b"APP_VER 2" not in p_o8:
        return False, f"Step 8: Open merged HELLO.C failed. {repr(p_o8[-250:])}"
    ok_b8, msg_b8 = compile_assemble_and_quickrun(
        drv, OUT_V2, extra_marker=BANNER_TXT
    )
    if not ok_b8:
        return False, f"Step 8: Final main build failed: {msg_b8}"
    exit_se_to_cpm(drv, discard=False)

    out_bm, ok = send_cpm_cmd(drv, "HELLO", timeout=25.0)
    if not ok or OUT_V2 not in out_bm or BANNER_TXT not in out_bm:
        return False, (
            f"Step 8: Bare-metal J>HELLO failed. {repr(out_bm[-300:])}"
        )

    st_host = git_host(repo_dir, "status", "--porcelain").strip()
    log_host = git_host(repo_dir, "log", "--oneline", "--merges")
    if st_host:
        return False, f"Step 8: Host Git repo dirty: {st_host!r}"
    if "FEATBAN" not in log_host or "FEATMATH" not in log_host:
        return False, f"Step 8: Missing merge commits on main: {log_host!r}"

    print(f"[+] Step 8: {tag} Bare-metal HELLO.COM & host Git merge history "
          "verified cleanly.", flush=True)
    return True, "OK"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL End-to-End Dev Workflow Soak Test."
    )
    parser.add_argument(
        "--port-a", default="tcp://172.19.0.1:7001",
        help="Port A console endpoint (default: tcp://172.19.0.1:7001).",
    )
    parser.add_argument(
        "--port-b", default="tcp://172.19.0.1:7002",
        help="Port B CP/NET endpoint (default: tcp://172.19.0.1:7002).",
    )
    parser.add_argument(
        "--duration-seconds", type=int, default=21600,
        help="Target soak duration in seconds (default: 21600 = 6 hours).",
    )
    parser.add_argument(
        "--max-cycles", type=int, default=0,
        help="Optional cycle cap (0 = run until duration-seconds reached).",
    )
    parser.add_argument(
        "--skip-deploy", action="store_true",
        help="Skip CP/NET binary deployment (assume Drive J: staged).",
    )
    parser.add_argument(
        "--keep-power-on", action="store_true",
        help="Leave APC PDU Outlet 1 powered ON after completion.",
    )
    parser.add_argument(
        "--report-json", default="",
        help="Optional path to write structured JSON soak summary.",
    )
    args = parser.parse_args()

    t_start = time.monotonic()
    pdu = PDUManager()
    drv_a = SerialDriver(
        endpoint=args.port_a, baudrate=115200, rtscts=True, timeout=2.0
    )
    username = pwd.getpwuid(os.getuid()).pw_name
    password = "hil_devwf_pass_2026"
    baseline_free_kb = []

    report = {
        "suite": "dev_workflow_soak_hil",
        "duration_target_s": args.duration_seconds,
        "cycles_passed": 0,
        "cycles_failed": 0,
        "cycles": [],
        "failures": [],
    }

    print("=" * 72, flush=True)
    print("  RC2014 HIL SOAK: SE + GIT + SECZ80 + Z80DBG DEV WORKFLOW",
          flush=True)
    cap = args.max_cycles if args.max_cycles > 0 else "unlimited"
    print(f"  Duration Target : {args.duration_seconds}s | Max Cycles : {cap}",
          flush=True)
    print("=" * 72, flush=True)

    with tempfile.TemporaryDirectory(prefix="hil_devwf_srv_") as tmp:
        try:
            print("[*] Step 1: Powering ON RC2014, cold-booting to Drive J:, "
                  "and staging toolchain + GIT.COM...", flush=True)
            drv_a.open()
            ctrl = RC2014Controller(
                serial_driver=drv_a, pdu_manager=pdu, target_drive="J:"
            )
            if not ctrl.cold_boot(timeout=45.0):
                print("[-] Step 1: Initial cold boot failed.", flush=True)
                return 1

            if not args.skip_deploy:
                if not deploy_assets(drv_a, args.port_b):
                    print("[-] Step 1: CP/NET deployment failed.", flush=True)
                    return 1
                if not ctrl.cold_boot(timeout=45.0):
                    print("[-] Step 1: Post-deploy cold boot failed.",
                          flush=True)
                    return 1
                print("[+] Step 1: Deployed SE, toolchain, GIT.COM & "
                      "PLUGIN.CFG to J: and rebooted cleanly.", flush=True)
            else:
                print("[+] Step 1: Cold boot complete (--skip-deploy).",
                      flush=True)

            host_dir = os.path.join(tmp, "host_share")
            git_root = os.path.join(tmp, "git_repos")
            os.makedirs(host_dir, exist_ok=True)
            os.makedirs(git_root, exist_ok=True)
            auth_file = os.path.join(tmp, "git_auth.txt")
            with open(auth_file, "w", encoding="ascii") as fp:
                fp.write(create_auth_file_entry(username, password) + "\n")
            os.chmod(auth_file, 0o600)

            with CpnetSerialServer(
                root_dir=host_dir, endpoint=args.port_b, baudrate=115200,
                verbose=False, enable_git=True, git_root=git_root,
                shell_user=username, shell_auth_file=auth_file,
            ):
                soak_start = time.monotonic()
                cycle = 0
                while True:
                    if args.max_cycles > 0 and cycle >= args.max_cycles:
                        break
                    elapsed = time.monotonic() - soak_start
                    if cycle > 0 and elapsed >= args.duration_seconds:
                        break
                    cycle += 1
                    c_start = time.monotonic()
                    ok, detail = run_single_cycle(
                        drv_a, git_root, username, password,
                        cycle, baseline_free_kb,
                    )
                    c_dur = round(time.monotonic() - c_start, 2)
                    elapsed_now = time.monotonic() - soak_start
                    if ok:
                        report["cycles_passed"] += 1
                        report["cycles"].append({
                            "cycle": cycle,
                            "status": "PASS",
                            "duration_s": c_dur,
                        })
                        print(
                            f"[+] Cycle {cycle} PASSED in {c_dur:.2f}s "
                            f"(elapsed={elapsed_now:.1f}s / "
                            f"{args.duration_seconds}s)",
                            flush=True,
                        )
                    else:
                        report["cycles_failed"] += 1
                        report["cycles"].append({
                            "cycle": cycle,
                            "status": "FAIL",
                            "duration_s": c_dur,
                            "error": detail,
                        })
                        report["failures"].append({
                            "cycle": cycle,
                            "elapsed_s": round(elapsed_now, 2),
                            "error": detail,
                        })
                        print(
                            f"[-] Cycle {cycle} FAILED in {c_dur:.2f}s: "
                            f"{detail}",
                            flush=True,
                        )
                        if args.max_cycles == 1:
                            break
                        print("[*] Recovering RC2014 via cold boot for next "
                              "cycle...", flush=True)
                        if not ctrl.cold_boot(timeout=45.0):
                            print("[-] Recovery cold boot failed; aborting.",
                                  flush=True)
                            break

                    if args.report_json:
                        report["elapsed_s"] = round(
                            time.monotonic() - t_start, 2
                        )
                        report["baseline_free_kb"] = (
                            baseline_free_kb[0] if baseline_free_kb else None
                        )
                        os.makedirs(
                            os.path.dirname(os.path.abspath(args.report_json)),
                            exist_ok=True,
                        )
                        with open(args.report_json, "w", encoding="utf-8") as f:
                            json.dump(report, f, indent=2)
        finally:
            drv_a.close()
            if not args.keep_power_on:
                print("[*] Powering OFF APC PDU Outlet 1 (RC2014 CP/M)...",
                      flush=True)
                pdu.power_off()

    total_elapsed = time.monotonic() - t_start
    if report["cycles_failed"] > 0 or report["cycles_passed"] == 0:
        print(
            f"[-] Dev Workflow Soak finished with {report['cycles_failed']} "
            f"failure(s) across {report['cycles_passed']} passed cycle(s) in "
            f"{total_elapsed:.2f}s.",
            flush=True,
        )
        return 1

    print(
        f"[+] All Dev Workflow Soak ({report['cycles_passed']}/"
        f"{report['cycles_passed']} cycles) tests PASSED in "
        f"{total_elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
