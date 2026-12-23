#!/usr/bin/env python3
"""Physical RC2014 HIL & 1-Hour Dual-UART Soak: CPNET.PRL + TERM.PRL.

Exercises sustained alternating CPNET.PRL (8K) and TERM.PRL (8K) sessions over
shared SIO1 (Port B tcp://172.19.0.1:7002) while driving SE.COM on SIO0
(Port A tcp://172.19.0.1:7001) on physical RC2014 Z80/Z180 hardware:

  Step 1: PDU power-on / cold boot and CP/NET deployment of SE.COM,
          PLUGIN.PRL, CPNET.PRL, TERM.PRL, and DYNAMIC 2-slot PLUGIN.CFG.
  Step 2: Plugin Manager Far RAM Free KB stability check, [A] About and
          [C] Config on DYNAMIC CPNET.PRL & TERM.PRL (including arrow-key
          escape-sequence hygiene without leaking into Plugin Manager).
  Step 3: CPNET.PRL Ctrl+K help, 24 KB (512-line) multi-extent open over
          SIO1, Ctrl+G / Ctrl+T navigation, Line 1 edit, direct Ctrl+S
          (Action 3) save-back, and 100% SHA-256 host verification.
  Step 4: Immediate alternation to TERM.PRL over shared SIO1: arrow-key
          hygiene in Login modal, wrong-password rejection with masked '*'
          echo, live Linux BASH PTY commands + multi-chunk MORE_DATA burst,
          Ctrl+] arrow-key hygiene + [R] Resize (stty size 24 80), [D] Logout
          to Login -> re-login -> 'exit' clean EOF return to SE.COM editor.
  Step 5: Immediate alternation back to CPNET.PRL: nested /SUB1/SUB2
          traversal, DEEP.TXT open + direct Ctrl+S SHA-256 verify, [S] Save-As
          (12-char 8.3 name with bracket check), [R] Rename (12-char 8.3
          name), [D] Delete confirmation, and Backspace parent traversal to '/'.
  Step 6: Stop host CpnetSerialServer and verify graceful unreachable timeout
          recovery in both CPNET.PRL and TERM.PRL without hanging SE.COM,
          followed by clean Ctrl+Q exit to CP/M J> prompt.
"""

import argparse
import hashlib
import json
import os
import pwd
import re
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

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
FREE_KB_RE = re.compile(rb"Free:\s*(\d+)\s*KB")

PLUGIN_CFG_DATA = (
    "SLOT0=CPNET.PRL,DYNAMIC\r\n"
    "SLOT1=TERM.PRL,DYNAMIC\r\n"
    "SLOT2=\r\nSLOT3=\r\nSLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
    "SLOT8=\r\nSLOT9=\r\nSLOT10=\r\nSLOT11=\r\n"
    "SLOT12=\r\nSLOT13=\r\nSLOT14=\r\nSLOT15=\r\n"
)


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.035) -> None:
    for byte in data:
        drv.write(bytes([byte]))
        time.sleep(delay)


def read_plain_until(
    drv: SerialDriver, marker: bytes, timeout: float = 20.0
) -> tuple:
    """Read serial bytes until marker appears in ANSI-stripped output."""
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


def launch_plugin_slot(
    drv: SerialDriver, digit: bytes, expect_in_popup: bytes
) -> tuple:
    """Open Ctrl+P popup in SE.COM, select slot digit, and press Enter."""
    drv.drain(0.2)
    drv.write(b"\x10")
    _, plain_cp, ok = read_plain_until(
        drv, b"Plugins for Editor", timeout=15.0
    )
    if not ok or expect_in_popup not in plain_cp:
        return plain_cp, False
    drv.drain(0.15)
    drv.write(digit)
    time.sleep(0.2)
    drv.drain(0.15)
    drv.write(b"\r")
    return plain_cp, True


def return_to_editor_after_modal(
    drv: SerialDriver, timeout: float = 15.0
) -> tuple:
    """Return to SE.COM editor, dismissing auto-reopened Ctrl+P popup."""
    _, plain, ok = read_plain_until(drv, b"Plugins for Editor", timeout=4.0)
    if ok:
        drv.drain(0.15)
        drv.write(b"\x1b")
        _, plain2, ok2 = read_plain_until(
            drv, b"^K: Editor keys", timeout=timeout
        )
        return plain + plain2, ok2
    if b"^K: Editor keys" in plain:
        return plain, True
    _, plain2, ok2 = read_plain_until(
        drv, b"^K: Editor keys", timeout=timeout
    )
    return plain + plain2, ok2


def deploy_assets(
    drv: SerialDriver, aux_endpoint: str, plugins_only: bool = False
) -> bool:
    """Deploy SE.COM, PLUGIN.PRL, CPNET.PRL, TERM.PRL, and PLUGIN.CFG."""
    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    plugins = [
        ("PLUGIN.PRL", os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL")),
        ("CPNET.PRL", os.path.join(REPO_ROOT, "plugins", "CPNET.PRL")),
        ("TERM.PRL", os.path.join(REPO_ROOT, "plugins", "TERM.PRL")),
    ]
    missing = [p for _, p in [("SE.COM", se_bin)] + plugins
               if not os.path.isfile(p)]
    if missing:
        print(f"[-] Step 1: Missing built binaries: {missing}", flush=True)
        return False

    with tempfile.TemporaryDirectory(prefix="hil_cpnet_term_stage_") as tmp:
        if plugins_only:
            file_specs = [(path, name) for name, path in plugins]
        else:
            cfg_path = os.path.join(tmp, "PLUGIN.CFG")
            cfg_bytes = PLUGIN_CFG_DATA.encode("ascii")
            pad = (128 - (len(cfg_bytes) % 128)) % 128
            with open(cfg_path, "wb") as fp:
                fp.write(cfg_bytes + b"\x1a" * pad)
            file_specs = (
                [(se_bin, "SE.COM")]
                + [(path, name) for name, path in plugins]
                + [(cfg_path, "PLUGIN.CFG")]
            )

        deployer = CpnetDeployer(
            console_driver=drv,
            aux_endpoint=aux_endpoint,
            target_drive="J:",
            virtual_drive="K:",
        )
        return deployer.deploy_files(
            file_specs, verify=True, unmount_after=True
        )


def step2_plugin_mgr_about_config(
    drv: SerialDriver, cycle_num: int, baseline_free_kb: list
) -> bool:
    """Audit Free KB, DYNAMIC [A] About, [C] Config, and arrow-key hygiene."""
    print(f"[*] Step 2: [Cycle {cycle_num}] Launching SE.COM, checking Free "
          "KB, [A] About, [C] Config, and arrow-key hygiene...", flush=True)
    drv.drain(0.2)
    send_slow(drv, b"SE\r", delay=0.02)
    _, plain_sp, ok = read_plain_until(drv, b"for about", timeout=25.0)
    if not ok:
        print(f"[-] Step 2: Splash screen missing. "
              f"Buffer: {repr(plain_sp[-300:])}", flush=True)
        return False

    drv.drain(0.2)
    drv.write(b"p")
    _, plain_pm, ok = read_plain_until(drv, b"TERM", timeout=20.0)
    if not ok or b"CPNET" not in plain_pm:
        print(f"[-] Step 2: Plugin Manager missing CPNET/TERM. "
              f"Buffer: {repr(plain_pm[-300:])}", flush=True)
        return False

    m_free = FREE_KB_RE.search(plain_pm)
    if m_free:
        free_kb = int(m_free.group(1))
        if not baseline_free_kb:
            baseline_free_kb.append(free_kb)
        elif free_kb != baseline_free_kb[0]:
            print(f"[-] Step 2: Far RAM Free KB drift! Expected "
                  f"{baseline_free_kb[0]} KB, got {free_kb} KB.", flush=True)
            return False

    # Slot 0 (CPNET): [A] About -> dismiss -> [C] Config -> arrow key -> ESC
    drv.drain(0.15)
    drv.write(b"a")
    _, plain_ab0, ok = read_plain_until(drv, b"About CPNET.PRL", timeout=20.0)
    if not ok:
        print(f"[-] Step 2: CPNET [A] About missing. "
              f"Buffer: {repr(plain_ab0[-300:])}", flush=True)
        return False
    drv.drain(0.15)
    drv.write(b" ")
    _, plain_pm1, ok = read_plain_until(drv, b"Plugin Manager", timeout=20.0)
    if not ok:
        print(f"[-] Step 2: Return to Plugin Manager failed after CPNET About. "
              f"Buffer: {repr(plain_pm1[-300:])}", flush=True)
        return False

    drv.drain(0.15)
    drv.write(b"c")
    _, plain_cfg0, ok = read_plain_until(
        drv, b"CPNET.PRL Configuration", timeout=20.0
    )
    if not ok:
        print(f"[-] Step 2: CPNET [C] Config missing. "
              f"Buffer: {repr(plain_cfg0[-300:])}", flush=True)
        return False
    # Send arrow key inside CPNET Config: must stay in Config, no leak!
    drv.drain(0.15)
    drv.write(b"\x1b[A")
    time.sleep(0.5)
    leak_chk = strip_ansi(drv.drain(0.3))
    if b"Plugin Manager" in leak_chk or b"About CPNET" in leak_chk:
        print(f"[-] Step 2: Arrow key inside CPNET Config exited/leaked! "
              f"Buffer: {repr(leak_chk[-300:])}", flush=True)
        return False
    drv.write(b"\x1b")  # Standalone ESC -> exit Config cleanly
    _, plain_pm2, ok = read_plain_until(drv, b"Plugin Manager", timeout=20.0)
    if not ok:
        print(f"[-] Step 2: ESC did not return to Plugin Manager from CPNET "
              f"Config. Buffer: {repr(plain_pm2[-300:])}", flush=True)
        return False

    # Move down to Slot 1 (TERM): [A] About -> [C] Config -> [M] + arrow -> ESC
    drv.drain(0.15)
    drv.write(b"\x1b[B")
    time.sleep(0.35)
    drv.drain(0.15)
    drv.write(b"a")
    _, plain_ab1, ok = read_plain_until(drv, b"About TERM.PRL", timeout=20.0)
    if not ok:
        print(f"[-] Step 2: TERM [A] About missing. "
              f"Buffer: {repr(plain_ab1[-300:])}", flush=True)
        return False
    drv.drain(0.15)
    drv.write(b" ")
    _, plain_pm3, ok = read_plain_until(drv, b"Plugin Manager", timeout=20.0)
    if not ok:
        print(f"[-] Step 2: Return to Plugin Manager failed after TERM About. "
              f"Buffer: {repr(plain_pm3[-300:])}", flush=True)
        return False

    drv.drain(0.15)
    drv.write(b"c")
    _, plain_cfg1, ok = read_plain_until(
        drv, b"TERM.PRL Configuration", timeout=20.0
    )
    if not ok:
        print(f"[-] Step 2: TERM [C] Config missing. "
              f"Buffer: {repr(plain_cfg1[-300:])}", flush=True)
        return False
    drv.drain(0.15)
    drv.write(b"m")
    _, plain_tm, ok = read_plain_until(drv, b"HBIOS ]", timeout=10.0)
    if not ok:
        print(f"[-] Step 2: TERM Config [M] toggle to HBIOS failed. "
              f"Buffer: {repr(plain_tm[-300:])}", flush=True)
        return False
    # Send arrow key inside TERM Config: must stay in Config, no leak!
    drv.drain(0.15)
    drv.write(b"\x1b[A")
    time.sleep(0.5)
    leak_chk2 = strip_ansi(drv.drain(0.3))
    if b"Plugin Manager" in leak_chk2 or b"About TERM" in leak_chk2:
        print(f"[-] Step 2: Arrow key inside TERM Config exited/leaked! "
              f"Buffer: {repr(leak_chk2[-300:])}", flush=True)
        return False
    drv.write(b"\x1b")
    _, plain_pm4, ok = read_plain_until(drv, b"Plugin Manager", timeout=20.0)
    if not ok:
        print(f"[-] Step 2: ESC did not return to Plugin Manager from TERM "
              f"Config. Buffer: {repr(plain_pm4[-300:])}", flush=True)
        return False

    # Exit Plugin Manager -> Splash -> Editor Mode ('e')
    drv.drain(0.15)
    drv.write(b"q")
    _, plain_sp2, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok:
        print(f"[-] Step 2: Return to Splash failed. "
              f"Buffer: {repr(plain_sp2[-300:])}", flush=True)
        return False
    drv.drain(0.15)
    drv.write(b"e")
    _, plain_ed, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok:
        print(f"[-] Step 2: Enter Editor Mode failed. "
              f"Buffer: {repr(plain_ed[-300:])}", flush=True)
        return False

    print(f"[+] Step 2: [Cycle {cycle_num}] Free KB={baseline_free_kb}, "
          "CPNET/TERM [A] About, [C] Config, and arrow-key hygiene passed.",
          flush=True)
    return True


def step3_cpnet_24k_open_and_direct_save(
    drv: SerialDriver,
    cycle_num: int,
    host_dir: str,
    big24k_orig: bytes,
    srv: CpnetSerialServer,
) -> tuple:
    """Open 24 KB BIG24K.TXT over SIO1, edit Line 1, direct Ctrl+S + SHA."""
    print(f"[*] Step 3: [Cycle {cycle_num}] CPNET.PRL Help + 24 KB open, "
          "Ctrl+G/Ctrl+T nav, edit, and direct Ctrl+S SHA-256 audit...",
          flush=True)
    out_cp, ok = launch_plugin_slot(drv, b"0", b"CPNET")
    if not ok:
        print(f"[-] Step 3: Ctrl+P missing CPNET. "
              f"Buffer: {repr(out_cp[-300:])}", flush=True)
        return False, {}
    _, plain_br, ok = read_plain_until(drv, b"BIG24K.TXT", timeout=25.0)
    if not ok or b"CPNET:/]" not in plain_br:
        print(f"[-] Step 3: CPNET:/ browser or BIG24K.TXT missing. "
              f"Buffer: {repr(plain_br[-300:])}", flush=True)
        return False, {}

    # Ctrl+K Help screen
    drv.drain(0.2)
    drv.write(b"\x0b")
    _, plain_hlp, ok = read_plain_until(
        drv, b"CPNET.PRL Help Keys", timeout=15.0
    )
    if not ok:
        print(f"[-] Step 3: CPNET Ctrl+K Help missing. "
              f"Buffer: {repr(plain_hlp[-300:])}", flush=True)
        return False, {}
    drv.drain(0.2)
    drv.write(b" ")
    _, plain_br2, ok = read_plain_until(drv, b"BIG24K.TXT", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: Return from CPNET Help failed. "
              f"Buffer: {repr(plain_br2[-300:])}", flush=True)
        return False, {}

    # Entries at '/': Index 0 = SUB1 <DIR>, Index 1 = BIG24K.TXT -> Down+Enter
    drv.drain(0.2)
    drv.write(b"\x1b[B")
    time.sleep(0.25)
    drv.drain(0.15)
    t_open = time.monotonic()
    drv.write(b"\r")
    _, plain_ld, ok = read_plain_until(drv, b"/512", timeout=180.0)
    if not ok or b"CPNET:BIG24K.T" not in plain_ld:
        print(f"[-] Step 3: 24 KB BIG24K.TXT load failed. "
              f"Buffer: {repr(plain_ld[-350:])}", flush=True)
        return False, {}
    open_s = round(time.monotonic() - t_open, 2)

    # Ctrl+G (512/512) -> Ctrl+T (1/512)
    drv.drain(0.2)
    drv.write(b"\x07")
    _, plain_bot, ok = read_plain_until(drv, b"512/512", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+G did not reach 512/512. "
              f"Buffer: {repr(plain_bot[-300:])}", flush=True)
        return False, {}
    drv.drain(0.2)
    drv.write(b"\x14")
    _, plain_top, ok = read_plain_until(drv, b"1/512", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+T did not return to 1/512. "
              f"Buffer: {repr(plain_top[-300:])}", flush=True)
        return False, {}

    # Edit Line 1 and trigger direct Ctrl+S (Action 3) over SIO1
    prefix = f"C{cycle_num:02d}_24K_".encode("ascii")
    exp_bytes = prefix + big24k_orig
    exp_sha = hashlib.sha256(exp_bytes).hexdigest()

    drv.drain(0.2)
    send_slow(drv, prefix, delay=0.04)
    time.sleep(0.3)
    drv.drain(0.2)
    t_save = time.monotonic()
    drv.write(b"\x13")  # Direct Ctrl+S -> CPNET.PRL Action 3
    _, plain_sv, ok = read_plain_until(drv, b"CPNET:BIG24K.T", timeout=180.0)
    if not ok:
        print(f"[-] Step 3: Direct Ctrl+S on 24 KB BIG24K.TXT timed out. "
              f"Buffer: {repr(plain_sv[-350:])}", flush=True)
        return False, {}
    save_s = round(time.monotonic() - t_save, 2)

    host_path = os.path.join(host_dir, "BIG24K.TXT")
    with open(host_path, "rb") as fp:
        got_bytes = fp.read().rstrip(b"\x1a")
    got_sha = hashlib.sha256(got_bytes).hexdigest()
    if got_sha != exp_sha:
        print(f"[-] Step 3: 24 KB direct Ctrl+S SHA-256 mismatch! "
              f"exp={exp_sha[:16]} got={got_sha[:16]} "
              f"(len={len(got_bytes)} vs {len(exp_bytes)})", flush=True)
        return False, {}

    print(f"[+] Step 3: [Cycle {cycle_num}] 24 KB open={open_s}s, "
          f"direct Ctrl+S={save_s}s, SHA-256 verified (pkts="
          f"{srv.packets_served}).", flush=True)
    return True, {"open_24k_s": open_s, "save_24k_s": save_s}


def step4_term_auth_burst_resize_logout_eof(
    drv: SerialDriver, cycle_num: int, username: str, password: str
) -> bool:
    """Alternate directly into TERM.PRL: arrow hygiene, auth, burst, EOF."""
    print(f"[*] Step 4: [Cycle {cycle_num}] Alternating to TERM.PRL: "
          "arrow hygiene, auth reject/accept, burst, resize, [D] logout, "
          "and clean 'exit' EOF...", flush=True)
    out_cp, ok = launch_plugin_slot(drv, b"1", b"TERM")
    if not ok:
        print(f"[-] Step 4: Ctrl+P missing TERM. "
              f"Buffer: {repr(out_cp[-300:])}", flush=True)
        return False
    _, plain_lg, ok = read_plain_until(
        drv, b"Remote BASH Shell Login", timeout=300.0
    )
    if not ok:
        print(f"[-] Step 4: TERM Login modal missing. "
              f"Buffer: {repr(plain_lg[-300:])}", flush=True)
        return False

    # 4a. Arrow-key hygiene inside Login modal (must NOT exit or leak into ed)
    drv.drain(0.2)
    drv.write(b"\x1b[A")
    time.sleep(0.5)
    leak_lg = strip_ansi(drv.drain(0.3))
    if b"^K: Editor keys" in leak_lg or b"CPNET:BIG24K" in leak_lg:
        print(f"[-] Step 4: Arrow key in TERM Login modal aborted login and "
              f"leaked into editor! Buffer: {repr(leak_lg[-300:])}",
              flush=True)
        return False

    # 4b. Wrong password -> rejected with masked '*' echo, zero leak
    send_slow(drv, f"{username}\twrongpw\r".encode("ascii"), delay=0.04)
    _, plain_bad, ok = read_plain_until(
        drv, b"Authentication failed", timeout=15.0
    )
    if (not ok or b"wrongpw" in plain_bad or b"*******" not in plain_bad):
        print(f"[-] Step 4: Bad-auth rejection or masking failed. "
              f"Buffer: {repr(plain_bad[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b" ")
    _, plain_lg2, ok = read_plain_until(
        drv, b"Remote BASH Shell Login", timeout=15.0
    )
    if not ok:
        print(f"[-] Step 4: Login retry modal missing. "
              f"Buffer: {repr(plain_lg2[-300:])}", flush=True)
        return False

    # 4c. Valid authentication -> live BASH PTY + MORE_DATA burst
    drv.drain(0.2)
    send_slow(drv, f"{username}\t{password}\r".encode("ascii"), delay=0.04)
    _, plain_sh, ok = read_plain_until(drv, b"$", timeout=18.0)
    if not ok or password.encode("ascii") in plain_sh:
        print(f"[-] Step 4: BASH PTY login failed or leaked password. "
              f"Buffer: {repr(plain_sh[-300:])}", flush=True)
        return False
    drv.drain(0.4)

    marker = f"TERM_SOAK_C{cycle_num:02d}_OK".encode("ascii")
    send_slow(
        drv,
        f"echo {marker.decode()}; uname -s\r".encode("ascii"),
        delay=0.03,
    )
    _, plain_cmd, ok = read_plain_until(drv, b"Linux", timeout=15.0)
    if not ok or marker not in plain_cmd:
        print(f"[-] Step 4: Live BASH command output missing. "
              f"Buffer: {repr(plain_cmd[-350:])}", flush=True)
        return False
    drv.drain(0.3)

    # Multi-chunk MORE_DATA burst over 115200 baud SIO1
    end_tok = f"BURST_END_C{cycle_num:02d}".encode("ascii")
    send_slow(
        drv,
        f"seq 1 30 | tr '\\n' ' '; echo {end_tok.decode()}\r".encode("ascii"),
        delay=0.03,
    )
    burst_marker = b"29 30 " + end_tok
    _, plain_bst, ok = read_plain_until(drv, burst_marker, timeout=18.0)
    if not ok or b"1 2 3 " not in plain_bst:
        print(f"[-] Step 4: Multi-chunk MORE_DATA burst incomplete. "
              f"Buffer: {repr(plain_bst[-400:])}", flush=True)
        return False

    # 4d. Ctrl+] Escape Menu -> arrow-key hygiene -> [R] Resize -> stty size
    drv.drain(0.3)
    drv.write(b"\x1d")
    _, plain_em, ok = read_plain_until(
        drv, b"Remote Terminal Menu", timeout=12.0
    )
    if not ok:
        print(f"[-] Step 4: Ctrl+] escape menu missing. "
              f"Buffer: {repr(plain_em[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x1b[A")  # Must be ignored inside Escape Menu, no leak!
    time.sleep(0.4)
    drv.drain(0.2)
    drv.write(b"r")  # [R] Resize PTY (24 80)
    time.sleep(0.4)
    drv.drain(0.3)
    send_slow(drv, b"stty size\r", delay=0.03)
    _, plain_sz, ok = read_plain_until(drv, b"24 80", timeout=12.0)
    if not ok:
        print(f"[-] Step 4: PTY resize (24 80) failed. "
              f"Buffer: {repr(plain_sz[-300:])}", flush=True)
        return False

    # 4e. Ctrl+] -> [D] Logout to Login -> re-login -> 'exit' clean EOF
    drv.drain(0.3)
    drv.write(b"\x1d")
    _, plain_em2, ok = read_plain_until(
        drv, b"Remote Terminal Menu", timeout=12.0
    )
    if not ok:
        print(f"[-] Step 4: Second Ctrl+] menu missing. "
              f"Buffer: {repr(plain_em2[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"d")
    _, plain_lg3, ok = read_plain_until(
        drv, b"Remote BASH Shell Login", timeout=300.0
    )
    if not ok:
        print(f"[-] Step 4: [D] Logout did not return to Login modal. "
              f"Buffer: {repr(plain_lg3[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    send_slow(drv, f"{username}\t{password}\r".encode("ascii"), delay=0.04)
    _, plain_sh2, ok = read_plain_until(drv, b"$", timeout=18.0)
    if not ok:
        print(f"[-] Step 4: Re-login after [D] Logout failed. "
              f"Buffer: {repr(plain_sh2[-300:])}", flush=True)
        return False
    drv.drain(0.3)
    send_slow(drv, b"exit\r", delay=0.03)
    _, plain_eof, ok = read_plain_until(
        drv, b"Remote BASH session exited cleanly", timeout=18.0
    )
    if not ok:
        print(f"[-] Step 4: Clean 'exit' EOF modal missing. "
              f"Buffer: {repr(plain_eof[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b" ")
    plain_ed, ok = return_to_editor_after_modal(drv, timeout=15.0)
    if (not ok or b"CPNET:BIG24K.T*" in plain_ed
            or b"CPNET:BIG24K.*" in plain_ed):
        print(f"[-] Step 4: Return to SE.COM editor failed or doc dirtied. "
              f"Buffer: {repr(plain_ed[-300:])}", flush=True)
        return False

    print(f"[+] Step 4: [Cycle {cycle_num}] TERM.PRL auth, burst, resize, "
          "[D] logout/re-login, and clean 'exit' EOF passed.", flush=True)
    return True


def step5_cpnet_subdir_save_rename_delete(
    drv: SerialDriver,
    cycle_num: int,
    host_dir: str,
    deep_orig: bytes,
    srv: CpnetSerialServer,
) -> bool:
    """Alternate back to CPNET.PRL: /SUB1/SUB2 open/save, [S], [R], [D]."""
    print(f"[*] Step 5: [Cycle {cycle_num}] Alternating back to CPNET.PRL: "
          "/SUB1/SUB2 traversal, direct Ctrl+S, [S] Save-As, [R] Rename, "
          "[D] Delete...", flush=True)
    out_cp, ok = launch_plugin_slot(drv, b"0", b"CPNET")
    if not ok:
        print(f"[-] Step 5: Ctrl+P missing CPNET. "
              f"Buffer: {repr(out_cp[-300:])}", flush=True)
        return False
    _, plain_rt, ok = read_plain_until(drv, b"SUB1", timeout=20.0)
    if not ok or b"CPNET:/]" not in plain_rt:
        print(f"[-] Step 5: Root CPNET:/ or SUB1 missing. "
              f"Buffer: {repr(plain_rt[-300:])}", flush=True)
        return False

    # Enter SUB1 (index 0) -> Down + Enter SUB2 -> Down + Enter DEEP.TXT
    drv.drain(0.2)
    drv.write(b"\r")
    _, plain_s1, ok = read_plain_until(drv, b"CPNET:/SUB1]", timeout=15.0)
    if not ok or b"SUB2" not in plain_s1:
        print(f"[-] Step 5: Entering /SUB1 failed. "
              f"Buffer: {repr(plain_s1[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x1b[B")
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(b"\r")
    _, plain_s2, ok = read_plain_until(
        drv, b"CPNET:/SUB1/SUB2]", timeout=15.0
    )
    if not ok or b"DEEP.TXT" not in plain_s2:
        print(f"[-] Step 5: Entering /SUB1/SUB2 failed. "
              f"Buffer: {repr(plain_s2[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x1b[B")
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(b"\r")
    _, plain_ld, ok = read_plain_until(drv, b"CPNET:DEEP.TXT", timeout=25.0)
    if not ok or b"DEEP_L01_" not in plain_ld:
        print(f"[-] Step 5: Opening DEEP.TXT failed. "
              f"Buffer: {repr(plain_ld[-300:])}", flush=True)
        return False

    # Edit DEEP.TXT and direct Ctrl+S save-back inside /SUB1/SUB2
    sub_pfx = f"SUBC{cycle_num:02d}_".encode("ascii")
    exp_deep = sub_pfx + deep_orig
    exp_sha = hashlib.sha256(exp_deep).hexdigest()
    drv.drain(0.2)
    send_slow(drv, sub_pfx, delay=0.04)
    time.sleep(0.3)
    drv.drain(0.2)
    drv.write(b"\x13")
    _, plain_sv, ok = read_plain_until(drv, b"CPNET:DEEP.TXT", timeout=30.0)
    if not ok:
        print(f"[-] Step 5: Direct Ctrl+S on /SUB1/SUB2/DEEP.TXT failed. "
              f"Buffer: {repr(plain_sv[-300:])}", flush=True)
        return False

    deep_path = os.path.join(host_dir, "SUB1", "SUB2", "DEEP.TXT")
    with open(deep_path, "rb") as fp:
        got_deep = fp.read().rstrip(b"\x1a")
    if hashlib.sha256(got_deep).hexdigest() != exp_sha:
        print("[-] Step 5: DEEP.TXT direct Ctrl+S SHA-256 mismatch!",
              flush=True)
        return False

    # Re-open CPNET.PRL (still at /SUB1/SUB2): [S] Save-As COPY1234.TXT
    out_cp2, ok = launch_plugin_slot(drv, b"0", b"CPNET")
    if not ok:
        print(f"[-] Step 5: Re-opening Ctrl+P CPNET failed. "
              f"Buffer: {repr(out_cp2[-300:])}", flush=True)
        return False
    _, plain_b2, ok = read_plain_until(
        drv, b"CPNET:/SUB1/SUB2]", timeout=20.0
    )
    if not ok:
        print(f"[-] Step 5: CPNET:/SUB1/SUB2 browser missing on re-open. "
              f"Buffer: {repr(plain_b2[-300:])}", flush=True)
        return False

    drv.drain(0.2)
    drv.write(b"s")
    _, plain_ps, ok = read_plain_until(drv, b"Filename:", timeout=12.0)
    if not ok:
        print(f"[-] Step 5: [S] Save-As prompt missing. "
              f"Buffer: {repr(plain_ps[-300:])}", flush=True)
        return False
    drv.drain(0.15)
    # Arrow key inside Filename prompt must NOT abort or leak!
    drv.write(b"\x1b[A")
    time.sleep(0.4)
    leak_fn = strip_ansi(drv.drain(0.2))
    if b"CPNET:/SUB1/SUB2]" in leak_fn:
        print(f"[-] Step 5: Arrow key in PROMPT_FILENAME cancelled modal! "
              f"Buffer: {repr(leak_fn[-300:])}", flush=True)
        return False
    send_slow(drv, b"COPY1234.TXT\r", delay=0.035)
    _, plain_ok, ok = read_plain_until(
        drv, b"File saved cleanly", timeout=30.0
    )
    if not ok:
        print(f"[-] Step 5: [S] Save-As COPY1234.TXT failed. "
              f"Buffer: {repr(plain_ok[-300:])}", flush=True)
        return False
    drv.drain(0.15)
    drv.write(b" ")
    _, plain_b3, ok = read_plain_until(drv, b"COPY1234.TXT", timeout=20.0)
    if not ok:
        print(f"[-] Step 5: COPY1234.TXT missing after refresh. "
              f"Buffer: {repr(plain_b3[-300:])}", flush=True)
        return False

    copy_path = os.path.join(host_dir, "SUB1", "SUB2", "COPY1234.TXT")
    if not os.path.isfile(copy_path):
        print("[-] Step 5: COPY1234.TXT missing on Linux host.", flush=True)
        return False

    # Sorted entries in /SUB1/SUB2: 0='..', 1='COPY1234.TXT', 2='DEEP.TXT'
    # Select COPY1234.TXT (Down) -> [R] Rename -> RENAMED1.TXT
    drv.drain(0.2)
    drv.write(b"\x1b[B")
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(b"r")
    _, plain_pr, ok = read_plain_until(drv, b"Rename Selected", timeout=12.0)
    if not ok:
        print(f"[-] Step 5: [R] Rename prompt missing. "
              f"Buffer: {repr(plain_pr[-300:])}", flush=True)
        return False
    drv.drain(0.15)
    send_slow(drv, b"RENAMED1.TXT\r", delay=0.035)
    _, plain_b4, ok = read_plain_until(drv, b"RENAMED1.TXT", timeout=20.0)
    if not ok:
        print(f"[-] Step 5: RENAMED1.TXT missing after rename. "
              f"Buffer: {repr(plain_b4[-300:])}", flush=True)
        return False

    ren_path = os.path.join(host_dir, "SUB1", "SUB2", "RENAMED1.TXT")
    if os.path.isfile(copy_path) or not os.path.isfile(ren_path):
        print("[-] Step 5: Host rename COPY1234.TXT -> RENAMED1.TXT failed.",
              flush=True)
        return False

    # Sorted entries now: 0='..', 1='DEEP.TXT', 2='RENAMED1.TXT'
    # Down twice -> [D] Delete -> [Y] Confirm
    for _ in range(2):
        drv.drain(0.15)
        drv.write(b"\x1b[B")
        time.sleep(0.25)
    drv.drain(0.15)
    drv.write(b"d")
    _, plain_del, ok = read_plain_until(
        drv, b"Delete selected file", timeout=12.0
    )
    if not ok:
        print(f"[-] Step 5: [D] Delete confirmation modal missing. "
              f"Buffer: {repr(plain_del[-300:])}", flush=True)
        return False
    drv.drain(0.15)
    drv.write(b"y")
    _, plain_b5, ok = read_plain_until(drv, b"DEEP.TXT", timeout=20.0)
    if not ok or b"RENAMED1.TXT" in plain_b5:
        print(f"[-] Step 5: RENAMED1.TXT still visible after Delete. "
              f"Buffer: {repr(plain_b5[-300:])}", flush=True)
        return False
    if os.path.isfile(ren_path):
        print("[-] Step 5: RENAMED1.TXT still exists on host after Delete.",
              flush=True)
        return False

    # Backspace twice: /SUB1/SUB2 -> /SUB1 -> / -> ESC to editor
    drv.drain(0.2)
    drv.write(b"\x08")
    _, plain_up1, ok = read_plain_until(drv, b"CPNET:/SUB1]", timeout=15.0)
    if not ok:
        print(f"[-] Step 5: Backspace to /SUB1 failed. "
              f"Buffer: {repr(plain_up1[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x08")
    _, plain_up0, ok = read_plain_until(drv, b"CPNET:/]", timeout=15.0)
    if not ok:
        print(f"[-] Step 5: Backspace to / failed. "
              f"Buffer: {repr(plain_up0[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x1b")
    plain_ed, ok = return_to_editor_after_modal(drv, timeout=15.0)
    if not ok:
        print(f"[-] Step 5: ESC exit from CPNET browser failed. "
              f"Buffer: {repr(plain_ed[-300:])}", flush=True)
        return False

    print(f"[+] Step 5: [Cycle {cycle_num}] /SUB1/SUB2 save, [S] Save-As, "
          f"[R] Rename, [D] Delete, Backspace traversal passed (pkts="
          f"{srv.packets_served}).", flush=True)
    return True


def step6_unreachable_recovery_and_exit(
    drv: SerialDriver, cycle_num: int
) -> bool:
    """Verify graceful unreachable recovery in CPNET & TERM, then Ctrl+Q."""
    print(f"[*] Step 6: [Cycle {cycle_num}] Verifying unreachable server "
          "recovery in CPNET.PRL & TERM.PRL, then clean exit to J>...",
          flush=True)
    time.sleep(0.5)
    out_cp, ok = launch_plugin_slot(drv, b"0", b"CPNET")
    if not ok:
        print(f"[-] Step 6: Ctrl+P missing CPNET. "
              f"Buffer: {repr(out_cp[-300:])}", flush=True)
        return False
    _, plain_t0, ok = read_plain_until(drv, b"unreachable", timeout=40.0)
    if not ok:
        print(f"[-] Step 6: CPNET unreachable modal missing. "
              f"Buffer: {repr(plain_t0[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b" ")
    plain_ed1, ok = return_to_editor_after_modal(drv, timeout=15.0)
    if not ok:
        print(f"[-] Step 6: Return to editor after CPNET timeout failed. "
              f"Buffer: {repr(plain_ed1[-300:])}", flush=True)
        return False

    out_cp2, ok = launch_plugin_slot(drv, b"1", b"TERM")
    if not ok:
        print(f"[-] Step 6: Ctrl+P missing TERM. "
              f"Buffer: {repr(out_cp2[-300:])}", flush=True)
        return False
    _, plain_t1, ok = read_plain_until(drv, b"unreachable", timeout=40.0)
    if not ok:
        print(f"[-] Step 6: TERM unreachable modal missing. "
              f"Buffer: {repr(plain_t1[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b" ")
    plain_ed2, ok = return_to_editor_after_modal(drv, timeout=15.0)
    if not ok:
        print(f"[-] Step 6: Return to editor after TERM timeout failed. "
              f"Buffer: {repr(plain_ed2[-300:])}", flush=True)
        return False

    # Clean Ctrl+Q exit to CP/M J>
    drv.drain(0.25)
    drv.write(b"\x11")
    _, plain_j, ok = read_plain_until(drv, b"J>", timeout=15.0)
    if not ok:
        print(f"[-] Step 6: Clean Ctrl+Q exit to J> failed. "
              f"Buffer: {repr(plain_j[-300:])}", flush=True)
        return False

    print(f"[+] Step 6: [Cycle {cycle_num}] Unreachable server recovery "
          "(CPNET + TERM) and clean exit to J> passed.", flush=True)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL 1-Hour Dual-UART Soak: CPNET.PRL + TERM.PRL."
    )
    parser.add_argument(
        "--endpoint", default="tcp://172.19.0.1:7001",
        help="Port A console endpoint (default: tcp://172.19.0.1:7001).",
    )
    parser.add_argument(
        "--aux-endpoint", default="tcp://172.19.0.1:7002",
        help="Port B CP/NET-TERM endpoint (default: tcp://172.19.0.1:7002).",
    )
    parser.add_argument(
        "--duration-seconds", type=int, default=3600,
        help="Target soak duration in seconds (default: 3600 = 1 hour).",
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
        "--deploy-plugins-only", action="store_true",
        help="Deploy only PLUGIN.PRL, CPNET.PRL, and TERM.PRL via CP/NET.",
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

    username = pwd.getpwuid(os.getuid()).pw_name
    password = "hil_dual_uart_42"

    t_start = time.monotonic()
    pdu = PDUManager()
    drv = SerialDriver(
        endpoint=args.endpoint, baudrate=115200, rtscts=True, timeout=2.0
    )

    cycles_passed = 0
    cycles_failed = 0
    total_packets = 0
    cycle_log = []
    baseline_free_kb = []

    print("=" * 72, flush=True)
    print("  RC2014 HIL DUAL-UART SOAK: CPNET.PRL + TERM.PRL (SIO0 + SIO1)",
          flush=True)
    print(f"  Duration Target : {args.duration_seconds}s | "
          f"Max Cycles : {args.max_cycles or 'unlimited'}", flush=True)
    print("=" * 72, flush=True)

    try:
        print("[*] Step 1: Powering ON RC2014, cold-booting to Drive J:, "
              "and staging binaries...", flush=True)
        drv.open()
        ctrl = RC2014Controller(
            serial_driver=drv, pdu_manager=pdu, target_drive="J:"
        )
        if not ctrl.cold_boot(timeout=40.0):
            print("[-] Step 1: Cold boot to Drive J: failed.", flush=True)
            return 1

        if not args.skip_deploy:
            if not deploy_assets(
                drv, args.aux_endpoint, plugins_only=args.deploy_plugins_only
            ):
                print("[-] Step 1: CP/NET deployment failed.", flush=True)
                return 1
            if not ctrl.cold_boot(timeout=40.0):
                print("[-] Step 1: Post-deploy cold boot failed.", flush=True)
                return 1
            print("[+] Step 1: Cold boot & CP/NET deployment completed.",
                  flush=True)
        else:
            print("[+] Step 1: Cold boot complete (--skip-deploy).",
                  flush=True)

        big24k_orig = "".join(
            f"L{i:04d}_CPNET_24K_SOAK_".ljust(46, "A") + "\r\n"
            for i in range(1, 513)
        ).encode("ascii")
        deep_orig = "".join(
            f"DEEP_L{i:02d}_CPNET_SUBDIR_SOAK_".ljust(62, "X") + "\r\n"
            for i in range(1, 17)
        ).encode("ascii")

        cycle_num = 0
        while True:
            elapsed = time.monotonic() - t_start
            if cycle_num > 0 and elapsed >= args.duration_seconds:
                break
            if args.max_cycles > 0 and cycle_num >= args.max_cycles:
                break

            cycle_num += 1
            c_start = time.monotonic()
            c_pkts = 0
            c_metrics = {}
            ok = False

            with tempfile.TemporaryDirectory(prefix="hil_duart_") as tmp:
                host_dir = os.path.join(tmp, "host_share")
                sub2 = os.path.join(host_dir, "SUB1", "SUB2")
                os.makedirs(sub2, exist_ok=True)
                with open(os.path.join(host_dir, "BIG24K.TXT"), "wb") as fp:
                    fp.write(big24k_orig)
                with open(os.path.join(host_dir, "ROOT.TXT"), "wb") as fp:
                    fp.write(b"ROOT_LEVEL_SENTINEL\r\n")
                with open(os.path.join(sub2, "DEEP.TXT"), "wb") as fp:
                    fp.write(deep_orig)

                auth_file = os.path.join(tmp, "term_auth.txt")
                with open(auth_file, "w", encoding="ascii") as fp:
                    fp.write(create_auth_file_entry(username, password) + "\n")
                os.chmod(auth_file, 0o600)

                if step2_plugin_mgr_about_config(
                    drv, cycle_num, baseline_free_kb
                ):
                    with CpnetSerialServer(
                        root_dir=host_dir,
                        endpoint=args.aux_endpoint,
                        baudrate=115200,
                        verbose=False,
                        enable_shell=True,
                        shell_user=username,
                        shell_auth_file=auth_file,
                    ) as srv:
                        ok3, c_metrics = step3_cpnet_24k_open_and_direct_save(
                            drv, cycle_num, host_dir, big24k_orig, srv
                        )
                        ok = (
                            ok3
                            and step4_term_auth_burst_resize_logout_eof(
                                drv, cycle_num, username, password
                            )
                            and step5_cpnet_subdir_save_rename_delete(
                                drv, cycle_num, host_dir, deep_orig, srv
                            )
                        )
                        c_pkts = srv.packets_served

                    if ok:
                        ok = step6_unreachable_recovery_and_exit(
                            drv, cycle_num
                        )

            c_dur = round(time.monotonic() - c_start, 2)
            total_packets += c_pkts
            cycle_log.append({
                "cycle": cycle_num,
                "status": "PASS" if ok else "FAIL",
                "duration_s": c_dur,
                "packets_served": c_pkts,
                **c_metrics,
            })
            if ok:
                cycles_passed += 1
                tot_el = time.monotonic() - t_start
                print(f"[+] Cycle {cycle_num} PASSED in {c_dur:.2f}s "
                      f"(pkts={c_pkts}, total_pkts={total_packets}, "
                      f"elapsed={tot_el:.1f}s / {args.duration_seconds}s)",
                      flush=True)
            else:
                cycles_failed += 1
                print(f"[-] Cycle {cycle_num} FAILED in {c_dur:.2f}s!",
                      flush=True)
                break

    finally:
        try:
            drv.close()
        except Exception:
            pass
        if not args.keep_power_on:
            print("[*] Powering OFF APC PDU Outlet 1 (RC2014 CP/M)...",
                  flush=True)
            pdu.power_off()

    total_elapsed = time.monotonic() - t_start
    report = {
        "suite": "cpnet_term_soak_hil",
        "elapsed_s": round(total_elapsed, 2),
        "cycles_passed": cycles_passed,
        "cycles_failed": cycles_failed,
        "total_packets": total_packets,
        "baseline_free_kb": baseline_free_kb[0] if baseline_free_kb else None,
        "cycles": cycle_log,
    }
    if args.report_json:
        with open(args.report_json, "w", encoding="utf-8") as fp:
            json.dump(report, fp, indent=2)

    if cycles_failed == 0 and cycles_passed > 0:
        print(f"[+] All Dual-UART CPNET+TERM Soak ({cycles_passed}/"
              f"{cycles_passed} cycles, {total_packets} pkts) tests PASSED "
              f"in {total_elapsed:.2f}s!", flush=True)
        return 0

    print(f"[-] Dual-UART CPNET+TERM Soak FAILED ({cycles_passed} passed, "
          f"{cycles_failed} failed) in {total_elapsed:.2f}s!", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
