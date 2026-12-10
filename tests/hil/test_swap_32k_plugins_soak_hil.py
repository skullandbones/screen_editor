#!/usr/bin/env python3
"""Physical RC2014 HIL Soak: Virtual Swap, 32K/120x40 & 16-Slot Plugins.

Exercises disk-backed virtual memory swap ($$$SE$$$.SWP), 32K dual line tables,
120x40 terminal geometry, TAB=4, Linux LF vs CP/M CRLF format toggling,
cross-user (J0:/J1:) saving of swapped documents, and 16-slot DYNAMIC plugin
thrashing across all 4 size classes (4K/8K/16K/32K) on physical RC2014 silicon:

  Step 1: PDU power-on / cold boot and CP/NET deployment of SE.COM,
          PLUGIN.PRL, ROT13.PRL (4K), WORDCNT.OVL (4K), MIDPLUG.PRL (8K),
          HALFPLUG.PRL (16K), BIGPLUG.PRL (32K), SE.CFG (120x40, PROTECTED,
          TAB=4, LINES=32K, PLUGINS=AUTOLOAD), 16-slot PLUGIN.CFG,
          SWAP32K.ORG (768 lines = 32,256 B across 3 Far RAM pages), and
          TABLF.ORG (8 lines Linux LF with tabs).
  Step 2: Reset CF fixtures (J0: & J1:), boot SE.COM, verify 120x40 / 32,768
          lines / Protected / constant Free: 64 KB (2 banks = 512 slots),
          audit Memory Info dual 16K Line Tables (0 & 1), open 16-slot Plugin
          Manager (Loaded: [6/16] including Slot 15), and verify WORDCNT [C]
          Config & MID/HALF/BIG [A] About arrow-key ESC hygiene.
  Step 3: Open 768-line SWAP32K.TXT (forces live $$$SE$$$.SWP page faults on
          Page 2), jump Ctrl+G (768) / Ctrl+L 350 / Ctrl+T (1), run WORDCNT
          across all 3 swapped pages (768 lines, 2304 words, 30720 chars)
          with Up Arrow dismiss hygiene, run ROT13 on Line 300 (Page 1) and
          Line 700 (Page 2) forcing dirty eviction & readback, save in-place
          to J0:SWAP32K.TXT AND cross-user to J1:SWPOUT.TXT, then Ctrl+W.
  Step 4: Open Linux-LF TABLF.TXT (verify Linux status & TAB=4), thrash all
          three Far-RAM size classes dynamically via Ctrl+P (MIDPLUG 8K ->
          HALFPLUG 16K -> BIGPLUG 32K) with Up Arrow dismiss hygiene, toggle
          Ctrl+F (Linux -> CP/M) and save TABCPM.TXT, then Ctrl+Q exit.
  Step 5: Verify $$$SE$$$.SWP deleted on both J0: and J1:, pull J0:SWAP32K.TXT,
          J1:SWPOUT.TXT, and J0:TABCPM.TXT over Port A XMODEM-CRC, and verify
          100% SHA-256 byte fidelity across all 3 swapped pages & CRLF output.
"""

import argparse
import hashlib
import json
import os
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
from tests.hil.pdu_manager import PDUManager
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver
from tests.hil.test_tier4_storage import receive_file_xmodem
from tests.hil.xmodem_transfer import XModemDeployer

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
FREE_KB_RE = re.compile(rb"Free:\s*(\d+)\s*KB")

SE_CFG_DATA = (
    "# SE.CFG - Screen Editor Configuration\r\n"
    "SCREEN=120x40\r\n"
    "RAMDRIVE=PROTECTED\r\n"
    "TAB=4\r\n"
    "LINES=32K\r\n"
    "PLUGINS=AUTOLOAD\r\n"
)


def build_plugin_cfg() -> bytes:
    """Build 512-byte 16-slot PLUGIN.CFG covering 4K/8K/16K/32K + Slot 15."""
    lines = [
        "SLOT0=ROT13.PRL,DYNAMIC",
        "SLOT1=WORDCNT.OVL,DYNAMIC",
        "SLOT2=MIDPLUG.PRL,DYNAMIC",
        "SLOT3=HALFPLUG.PRL,DYNAMIC",
        "SLOT4=BIGPLUG.PRL,DYNAMIC",
    ]
    for idx in range(5, 15):
        lines.append(f"SLOT{idx}=")
    lines.append("SLOT15=WORDCNT.OVL,DYNAMIC")
    raw = ("\r\n".join(lines) + "\r\n").encode("ascii")
    if len(raw) < 512:
        raw += b"\x1a" * (512 - len(raw))
    return raw


def build_swap32k_fixture() -> tuple:
    """Build 768-line (32,256 B, 3-page) fixture + expected post-replace."""
    orig_lines = []
    exp_lines = []
    # 768 lines x 42 bytes (40 chars + CRLF) = 32,256 bytes (252 CP/M records).
    # 768 lines -> 768 Far RAM slots = 3 full 32 KB pages (Page 0, 1, 2).
    # With Free: 64 KB (2 banks = 512 slots), Page 2 forces $$$SE$$$.SWP!
    for idx in range(1, 769):
        body = f"L{idx:03d}_SWAP WORD_{idx:03d} PAYLOAD_PAGE{(idx - 1) // 256}"
        body = body.ljust(40, "X")
        assert len(body) == 40
        orig_lines.append(body + "\r\n")
        if idx == 300:
            exp_lines.append(body.replace("WORD_300", "SWP1_300") + "\r\n")
        elif idx == 700:
            exp_lines.append(body.replace("WORD_700", "SWP2_700") + "\r\n")
        else:
            exp_lines.append(body + "\r\n")
    orig_bytes = "".join(orig_lines).encode("ascii")
    exp_bytes = "".join(exp_lines).encode("ascii")
    assert len(orig_bytes) == 32256
    assert len(exp_bytes) == 32256
    return orig_bytes, exp_bytes


def build_tablf_fixture() -> tuple:
    """Build 8-line Linux-LF tab fixture + expected CP/M CRLF conversion."""
    lines = [
        "TABLF_01\tALPHA\tFOUR_COL_ALIGN",
        "TABLF_02\tBRAVO\tLINUX_LF_MODE",
        "TABLF_03\tCHARLIE\tMIDPLUG_8K",
        "TABLF_04\tDELTA\tHALFPLUG_16K",
        "TABLF_05\tECHO\tBIGPLUG_32K",
        "TABLF_06\tFOXTROT\tCTRL_F_TOGGLE",
        "TABLF_07\tGOLF\tCLEAN_SAVE",
        "TABLF_08\tHOTEL\tEND_MARKER",
    ]
    lf_bytes = ("\n".join(lines) + "\n").encode("ascii")
    crlf_bytes = ("\r\n".join(lines) + "\r\n").encode("ascii")
    return lf_bytes, crlf_bytes


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.03) -> None:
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


def send_cpm_cmd(
    drv: SerialDriver, cmd: str, prompt: bytes = b"J>", timeout: float = 25.0
) -> tuple:
    """Execute CP/M CCP command and wait for prompt."""
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.02)
    _, plain, ok = read_plain_until(drv, prompt, timeout=timeout)
    return plain, ok


def open_file_from_splash(
    drv: SerialDriver,
    filename: str,
    expected_marker: bytes,
    timeout: float = 90.0,
) -> tuple:
    """Open file from SE.COM Splash Screen via 'o' Tier 1 browser."""
    drv.drain(0.2)
    drv.write(b"o")
    _, plain_op, ok = read_plain_until(
        drv, b"Enter filename to open:", timeout=20.0
    )
    if not ok:
        return plain_op, False
    drv.drain(0.2)
    send_slow(drv, f"{filename}\r".encode("ascii"))
    _, plain_ed, ok = read_plain_until(
        drv, expected_marker, timeout=timeout
    )
    if not ok or filename.encode("ascii") not in plain_ed:
        return plain_ed, False
    return plain_ed, True


def save_file_in_editor(
    drv: SerialDriver,
    target_name: str = "",
    toggle_format: bool = False,
    expected_stat: bytes = b"^K: Editor keys",
    timeout: float = 90.0,
) -> tuple:
    """Save active document via Ctrl+S with optional rename & Ctrl+F toggle."""
    drv.drain(0.25)
    drv.write(b"\x13")
    _, plain_sv, ok = read_plain_until(drv, b"SAVE FILE", timeout=15.0)
    if not ok:
        return plain_sv, False
    if toggle_format:
        drv.drain(0.2)
        drv.write(b"\x06")  # Ctrl+F toggle Linux <-> CP/M
        _, plain_fmt, ok = read_plain_until(drv, b"CP/M", timeout=12.0)
        if not ok:
            return plain_fmt, False
    drv.drain(0.2)
    if target_name:
        # Clear prefilled filename with Backspace x16 then type target_name
        send_slow(
            drv, (b"\x08" * 16) + f"{target_name}\r".encode("ascii"),
            delay=0.03,
        )
    else:
        drv.write(b"\r")
    raw = b""
    deadline = time.monotonic() + timeout
    answered_ow = False
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            plain = strip_ansi(raw)
            if not answered_ow and b"Overwrite" in plain:
                answered_ow = True
                time.sleep(0.2)
                drv.drain(0.15)
                drv.write(b"y")
            if expected_stat in plain:
                time.sleep(0.25)
                raw += drv.drain(0.2)
                return strip_ansi(raw), True
        else:
            time.sleep(0.03)
    return strip_ansi(raw), False


def run_ctrl_p_slot(
    drv: SerialDriver,
    down_steps: int,
    expected_banner: bytes,
    dismiss_arrow: bool = True,
    timeout: float = 35.0,
) -> tuple:
    """Invoke Ctrl+P from editor, step Down N times, run plugin & dismiss."""
    drv.drain(0.2)
    drv.write(b"\x10")
    _, plain_cp, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=15.0)
    if not ok:
        return plain_cp, False
    for _ in range(down_steps):
        drv.drain(0.15)
        drv.write(b"\x1b[B")
        _, plain_mv, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=10.0)
        if not ok:
            return plain_mv, False
    drv.drain(0.2)
    drv.write(b"\r")
    _, plain_pl, ok = read_plain_until(drv, b"Press any key", timeout=timeout)
    if not ok or expected_banner not in plain_pl:
        return plain_pl, False
    drv.drain(0.2)
    if dismiss_arrow:
        # 3 ms inter-byte jitter Up Arrow -> MUST NOT leak '[A' into host!
        send_slow(drv, b"\x1b[A", delay=0.003)
    else:
        drv.write(b" ")
    # Dynamic Action 0 plugins dismiss directly back to the editor
    # ('^K: Editor keys'); if Ctrl+P menu ('[ESC]=Exit') reappears instead,
    # press ESC to return to the editor.
    raw_ret = b""
    deadline = time.monotonic() + 15.0
    returned_ed = False
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw_ret += chunk
            plain_ret = strip_ansi(raw_ret)
            if b"^K: Editor keys" in plain_ret:
                time.sleep(0.15)
                raw_ret += drv.drain(0.2)
                returned_ed = True
                break
            if b"[ESC]=Exit" in plain_ret:
                time.sleep(0.15)
                drv.drain(0.15)
                drv.write(b"\x1b")
        else:
            time.sleep(0.03)
    plain_ed = strip_ansi(raw_ret)
    return plain_pl + b"\n---RET---\n" + plain_ed, returned_ed


def deploy_assets(
    drv: SerialDriver,
    aux_endpoint: str,
    swap32k_orig: bytes,
    tablf_orig: bytes,
    bins_only: bool = False,
) -> bool:
    """Deploy SE.COM, plugins (4K/8K/16K/32K), configs & fixtures to J:."""
    bin_names = [
        (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
        (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
        (os.path.join(REPO_ROOT, "plugins", "ROT13.PRL"), "ROT13.PRL"),
        (os.path.join(REPO_ROOT, "plugins", "WORDCNT.OVL"), "WORDCNT.OVL"),
        (os.path.join(REPO_ROOT, "plugins", "MIDPLUG.PRL"), "MIDPLUG.PRL"),
        (os.path.join(REPO_ROOT, "plugins", "HALFPLUG.PRL"), "HALFPLUG.PRL"),
        (os.path.join(REPO_ROOT, "plugins", "BIGPLUG.PRL"), "BIGPLUG.PRL"),
    ]
    for path, _ in bin_names:
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing required binary: {path}", flush=True)
            return False

    with tempfile.TemporaryDirectory(prefix="hil_swap32k_stage_") as tmp:
        if bins_only:
            file_specs = bin_names
        else:
            se_cfg_p = os.path.join(tmp, "SE.CFG")
            pl_cfg_p = os.path.join(tmp, "PLUGIN.CFG")
            swp_p = os.path.join(tmp, "SWAP32K.ORG")
            tlf_p = os.path.join(tmp, "TABLF.ORG")
            with open(se_cfg_p, "wb") as fp:
                fp.write(SE_CFG_DATA.encode("ascii"))
            with open(pl_cfg_p, "wb") as fp:
                fp.write(build_plugin_cfg())
            with open(swp_p, "wb") as fp:
                fp.write(swap32k_orig)
            with open(tlf_p, "wb") as fp:
                fp.write(tablf_orig)
            file_specs = bin_names + [
                (se_cfg_p, "SE.CFG"),
                (pl_cfg_p, "PLUGIN.CFG"),
                (swp_p, "SWAP32K.ORG"),
                (tlf_p, "TABLF.ORG"),
            ]

        deployer = CpnetDeployer(
            console_driver=drv,
            aux_endpoint=aux_endpoint,
            target_drive="J:",
            virtual_drive="K:",
        )
        return deployer.deploy_files(
            file_specs, verify=True, unmount_after=True
        )


def step2_boot_32k_120x40_and_plugin_mgr(
    drv: SerialDriver, cycle_num: int, baseline_free_kb: list
) -> bool:
    """Reset CF fixtures, verify 120x40/32K/Free KB, Memory Info, & PM."""
    print(f"[*] Step 2: [Cycle {cycle_num}] Resetting fixtures, booting SE "
          "(120x40, 32K lines, TAB=4, 16-slot plugins) & checking PM...",
          flush=True)
    cmds = [
        "USER 0",
        "ERA $$$SE$$$.SWP",
        "ERA SWAP32K.TXT",
        "A:PIP SWAP32K.TXT=SWAP32K.ORG",
        "ERA TABLF.TXT",
        "A:PIP TABLF.TXT=TABLF.ORG",
        "ERA TABCPM.TXT",
        "ERA SWP1CHK.TXT",
        "USER 1",
        "ERA SWPOUT.TXT",
        "ERA $$$SE$$$.SWP",
        "USER 0",
    ]
    for cmd in cmds:
        out, ok = send_cpm_cmd(drv, cmd, timeout=30.0)
        if not ok:
            print(f"[-] Step 2: Command '{cmd}' timed out. "
                  f"Buffer: {repr(out[-250:])}", flush=True)
            return False

    drv.drain(0.2)
    send_slow(drv, b"SE\r", delay=0.02)
    _, plain_sp, ok = read_plain_until(drv, b"for about", timeout=35.0)
    if not ok:
        print(f"[-] Step 2: SE.COM splash failed. "
              f"Buffer: {repr(plain_sp[-350:])}", flush=True)
        return False
    if (b"120x40" not in plain_sp or b"32,768 lines" not in plain_sp
            or b"Preserved" not in plain_sp):
        print(f"[-] Step 2: Splash missing 120x40 / 32,768 lines / Preserved. "
              f"Buffer: {repr(plain_sp[-400:])}", flush=True)
        return False
    m_free = FREE_KB_RE.search(plain_sp)
    if not m_free:
        print(f"[-] Step 2: Splash missing Free KB. "
              f"Buffer: {repr(plain_sp[-300:])}", flush=True)
        return False
    free_kb = int(m_free.group(1))
    if free_kb != 64:
        print(f"[-] Step 2: Expected Free: 64 KB (2 banks = 512 slots under "
              f"32K+AUTOLOAD+PROTECTED), got {free_kb} KB.", flush=True)
        return False
    if not baseline_free_kb:
        baseline_free_kb.append(free_kb)
    elif free_kb != baseline_free_kb[0]:
        print(f"[-] Step 2: Free KB drift: {free_kb} vs {baseline_free_kb[0]}",
              flush=True)
        return False

    # 2a. Memory Info ('m'): verify dual 16K Line Tables (0 & 1)
    drv.drain(0.2)
    drv.write(b"m")
    _, plain_mem, ok = read_plain_until(drv, b"Press any key", timeout=15.0)
    if (not ok or b"Line Slots (0..16K)" not in plain_mem
            or b"Line Slots (16K..32K)" not in plain_mem):
        print(f"[-] Step 2: Memory Info missing dual 32K Line Slots (0..16K "
              f"& 16K..32K). Buffer: {repr(plain_mem[-500:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b" ")
    _, plain_sp2, ok = read_plain_until(drv, b"for about", timeout=12.0)
    if not ok:
        print(f"[-] Step 2: Return from Memory Info failed. "
              f"Buffer: {repr(plain_sp2[-300:])}", flush=True)
        return False

    # 2b. Plugin Manager ('p'): verify Loaded: [6/16], Slot 15, WORDCNT [C]
    # Config ESC hygiene, and MIDPLUG/HALFPLUG/BIGPLUG [A] About ESC hygiene
    drv.drain(0.2)
    drv.write(b"p")
    _, plain_pm, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=15.0)
    if (not ok or b"Loaded: [6/16]" not in plain_pm
            or b"[04] BIGPLUG" not in plain_pm
            or b"[15] WORDCNT" not in plain_pm):
        print(f"[-] Step 2: 16-slot 120x40 Plugin Manager mismatch. "
              f"Buffer: {repr(plain_pm[-600:])}", flush=True)
        return False

    # Down x1 to Slot 01 WORDCNT -> [C] Config -> send Up Arrow (3ms jitter)
    # -> MUST stay inside Config (NOT cancel or leak '[A' into About)!
    drv.drain(0.2)
    drv.write(b"\x1b[B")
    read_plain_until(drv, b"[ESC]=Exit", timeout=10.0)
    drv.drain(0.2)
    drv.write(b"c")
    _, plain_wc_cfg, ok = read_plain_until(drv, b"Config", timeout=15.0)
    if not ok:
        print(f"[-] Step 2: WORDCNT [C] Config modal missing. "
              f"Buffer: {repr(plain_wc_cfg[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    send_slow(drv, b"\x1b[A", delay=0.003)  # Arrow key MUST be ignored!
    time.sleep(0.4)
    leak = strip_ansi(drv.read_all())
    if b"[ESC]=Exit" in leak or b"About" in leak or b"Version:" in leak:
        print(f"[-] Step 2: WORDCNT Config aborted/leaked on Up Arrow! "
              f"Buffer: {repr(leak[-350:])}", flush=True)
        return False
    drv.write(b"1")  # Toggle option 1 (proves still inside Config!)
    _, plain_tog, ok = read_plain_until(drv, b"YES", timeout=10.0)
    if not ok:
        print(f"[-] Step 2: WORDCNT Config option 1 toggle failed after arrow. "
              f"Buffer: {repr(plain_tog[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x1b")  # Standalone ESC cancels Config cleanly
    _, plain_pm2, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=12.0)
    if not ok:
        print(f"[-] Step 2: ESC from WORDCNT Config did not return to PM. "
              f"Buffer: {repr(plain_pm2[-300:])}", flush=True)
        return False

    # Step down across Slot 02 MIDPLUG (8K), 03 HALFPLUG (16K), 04 BIGPLUG
    # (32K), invoking [A] About and dismissing with Up Arrow (3 ms jitter)
    for name, expected in [
        ("MIDPLUG", b"8KB Reference"),
        ("HALFPLUG", b"16KB Reference"),
        ("BIGPLUG", b"32KB Reference"),
    ]:
        drv.drain(0.15)
        drv.write(b"\x1b[B")
        read_plain_until(drv, b"[ESC]=Exit", timeout=10.0)
        drv.drain(0.15)
        drv.write(b"a")
        _, plain_ab, ok = read_plain_until(drv, expected, timeout=20.0)
        if not ok:
            print(f"[-] Step 2: {name} [A] About failed. "
                  f"Buffer: {repr(plain_ab[-350:])}", flush=True)
            return False
        drv.drain(0.15)
        send_slow(drv, b"\x1b[A", delay=0.003)
        _, plain_pmr, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=15.0)
        if not ok:
            print(f"[-] Step 2: Return to PM after {name} About failed. "
                  f"Buffer: {repr(plain_pmr[-350:])}", flush=True)
            return False
        time.sleep(0.25)
        extra = strip_ansi(drv.read_all())
        if b"Version:" in extra or expected in extra:
            print(f"[-] Step 2: {name} About leaked '[A' back into PM! "
                  f"Buffer: {repr(extra[-350:])}", flush=True)
            return False

    # Exit Plugin Manager -> Splash -> verify Free: 64 KB constant
    drv.drain(0.2)
    drv.write(b"\x1b")
    _, plain_sp3, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok or b"Free: 64 KB" not in plain_sp3:
        print(f"[-] Step 2: Free KB leaked after 8K/16K/32K About thrash. "
              f"Buffer: {repr(plain_sp3[-350:])}", flush=True)
        return False

    print(f"[+] Step 2: [Cycle {cycle_num}] 120x40 + 32K dual line tables + "
          "WORDCNT Config & 8K/16K/32K About ESC hygiene passed (64 KB).",
          flush=True)
    return True


def step3_virtual_swap_and_cross_user_save(
    drv: SerialDriver, cycle_num: int
) -> bool:
    """Load 768-line doc forcing $$$SE$$$.SWP, mutate Page 1/2, save J0/J1."""
    print(f"[*] Step 3: [Cycle {cycle_num}] Opening 768-line SWAP32K.TXT "
          "(live $$$SE$$$.SWP), mutating Page 1/2 & saving J0:/J1:...",
          flush=True)
    out_op, ok = open_file_from_splash(
        drv, "SWAP32K.TXT", expected_marker=b"1/768", timeout=95.0
    )
    if not ok:
        print(f"[-] Step 3: Failed opening 768-line SWAP32K.TXT. "
              f"Buffer: {repr(out_op[-350:])}", flush=True)
        return False

    # 3a. Jump across all 3 pages: Ctrl+G (768/Page 2) -> Ctrl+L 350 (Page 1,
    # forces swap fetch!) -> Ctrl+T (1/Page 0)
    drv.drain(0.2)
    drv.write(b"\x07")
    _, plain_bot, ok = read_plain_until(drv, b"768/768", timeout=25.0)
    if not ok or b"L768_SWAP" not in plain_bot:
        print(f"[-] Step 3: Ctrl+G to Page 2 (768/768) failed. "
              f"Buffer: {repr(plain_bot[-350:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x0c")
    _, plain_gl, ok = read_plain_until(drv, b"Goto line:", timeout=12.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+L modal missing. "
              f"Buffer: {repr(plain_gl[-250:])}", flush=True)
        return False
    drv.drain(0.15)
    send_slow(drv, b"350\r", delay=0.03)
    _, plain_350, ok = read_plain_until(drv, b"350/768", timeout=25.0)
    if not ok or b"L350_SWAP" not in plain_350:
        print(f"[-] Step 3: Goto 350 (Page 1 swap fetch) failed. "
              f"Buffer: {repr(plain_350[-350:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x14")
    _, plain_top, ok = read_plain_until(drv, b"1/768", timeout=20.0)
    if not ok:
        print(f"[-] Step 3: Ctrl+T to 1/768 failed. "
              f"Buffer: {repr(plain_top[-300:])}", flush=True)
        return False

    # 3b. Replace WORD_300 -> SWP1_300 (dirties Page 1), then WORD_700 ->
    # SWP2_700 (evicts dirty Page 1 to $$$SE$$$.SWP, fetches & dirties Page 2)
    for idx, (find_s, repl_s) in enumerate([
        ("WORD_300", "SWP1_300"),
        ("WORD_700", "SWP2_700"),
    ]):
        drv.drain(0.2)
        drv.write(b"\x14")  # Ctrl+T -> top
        read_plain_until(drv, b"1/768", timeout=15.0)
        drv.drain(0.2)
        drv.write(b"\x12")  # Ctrl+R Replace
        _, p_rf, ok = read_plain_until(drv, b"Find: [", timeout=12.0)
        if not ok:
            print(f"[-] Step 3: Ctrl+R Find prompt missing ({find_s}). "
                  f"Buffer: {repr(p_rf[-250:])}", flush=True)
            return False
        drv.drain(0.15)
        clr = (b"\x08" * 12) if idx > 0 else b""
        send_slow(drv, clr + f"{find_s}\r".encode("ascii"), delay=0.03)
        _, p_rw, ok = read_plain_until(drv, b"Replace with: [", timeout=12.0)
        if not ok:
            print(f"[-] Step 3: Replace-with prompt missing ({repl_s}). "
                  f"Buffer: {repr(p_rw[-250:])}", flush=True)
            return False
        drv.drain(0.15)
        send_slow(drv, clr + f"{repl_s}\r".encode("ascii"), delay=0.03)
        _, p_rc, ok = read_plain_until(
            drv, b"Replace this occurrence?", timeout=35.0
        )
        if not ok:
            print(f"[-] Step 3: Replace confirm missing ({find_s}). "
                  f"Buffer: {repr(p_rc[-300:])}", flush=True)
            return False
        drv.drain(0.2)
        drv.write(b"a")
        _, p_rd, ok = read_plain_until(drv, b"1 replacement(s).", timeout=45.0)
        if not ok:
            print(f"[-] Step 3: Replace Done missing ({find_s}). "
                  f"Buffer: {repr(p_rd[-300:])}", flush=True)
            return False
        drv.drain(0.2)
        drv.write(b" ")
        _, p_ed, ok = read_plain_until(drv, b"SWAP32K.TXT*", timeout=20.0)
        if not ok:
            print(f"[-] Step 3: Return to editor after {find_s} failed. "
                  f"Buffer: {repr(p_ed[-300:])}", flush=True)
            return False

    # 3c. Save swapped 3-page doc in-place to J0:SWAP32K.TXT
    out_sv0, ok = save_file_in_editor(drv, timeout=150.0)
    if not ok or b"SWAP32K.TXT*" in out_sv0:
        print(f"[-] Step 3: In-place save of swapped J0:SWAP32K.TXT failed. "
              f"Buffer: {repr(out_sv0[-350:])}", flush=True)
        return False

    # 3d. Save SAME swapped 3-page doc cross-user to J1:SWPOUT.TXT!
    # Exercises Bug 2.1.141 fix (SWAP_ENTER_USER / SWAP_LEAVE_USER).
    out_sv1, ok = save_file_in_editor(
        drv, target_name="J1:SWPOUT.TXT", timeout=150.0
    )
    if not ok or b"SWPOUT.TXT" not in out_sv1:
        print(f"[-] Step 3: Cross-user save to J1:SWPOUT.TXT failed. "
              f"Buffer: {repr(out_sv1[-350:])}", flush=True)
        return False

    # Close to Splash -> triggers CLEANUP_SWAP_FILE in SWAP_USER_NUM (0)
    drv.drain(0.25)
    drv.write(b"\x17")  # Ctrl+W
    _, plain_sp, ok = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok or b"Free: 64 KB" not in plain_sp:
        print(f"[-] Step 3: Ctrl+W after swap close failed or Free KB drift. "
              f"Buffer: {repr(plain_sp[-350:])}", flush=True)
        return False

    print(f"[+] Step 3: [Cycle {cycle_num}] 768-line swap (3 pages), Page 1/2 "
          "replace/evict, J0: & cross-user J1: saves passed.", flush=True)
    return True


def step4_tablf_format_and_far_plugins(
    drv: SerialDriver, cycle_num: int
) -> bool:
    """Open Linux-LF TABLF.TXT, thrash 4K/8K/16K/32K plugins, Ctrl+F->CP/M."""
    print(f"[*] Step 4: [Cycle {cycle_num}] Opening Linux-LF TABLF.TXT, "
          "thrashing 4K/8K/16K/32K plugins via Ctrl+P & Ctrl+F->CP/M...",
          flush=True)
    out_op, ok = open_file_from_splash(
        drv, "J0:TABLF.TXT", expected_marker=b"1/8", timeout=25.0
    )
    if not ok or b"Linux" not in out_op:
        print(f"[-] Step 4: Failed opening Linux-LF J0:TABLF.TXT. "
              f"Buffer: {repr(out_op[-350:])}", flush=True)
        return False

    # 4a. Slot 01 WORDCNT (4K TPA/Far): verify 00008 lines, 00024 words + ESC
    out_wc, ok = run_ctrl_p_slot(
        drv, down_steps=1, expected_banner=b"Document Statistics",
        dismiss_arrow=True, timeout=30.0,
    )
    if (not ok or b"00008" not in out_wc or b"00024" not in out_wc
            or b"TABLF.TXT*" in out_wc):
        print(f"[-] Step 4: WORDCNT (4K) or ESC hygiene failed! "
              f"Buffer: {repr(out_wc[-400:])}", flush=True)
        return False

    # 4b. Thrash all 3 Far-RAM dynamic size classes on live open document:
    # Slot 02 MIDPLUG (8K), Slot 03 HALFPLUG (16K), Slot 04 BIGPLUG (32K)
    for down_n, name, banner in [
        (2, "MIDPLUG (8K)", b"MIDPLUG (8KB"),
        (3, "HALFPLUG (16K)", b"HALFPLUG (16KB"),
        (4, "BIGPLUG (32K)", b"BIGPLUG (32KB"),
    ]:
        out_p, ok = run_ctrl_p_slot(
            drv, down_steps=down_n, expected_banner=banner,
            dismiss_arrow=True, timeout=30.0,
        )
        if not ok or b"TABLF.TXT*" in out_p:
            print(f"[-] Step 4: {name} Ctrl+P exec or ESC hygiene failed! "
                  f"Buffer: {repr(out_p[-400:])}", flush=True)
            return False

    # 4c. Slot 00 ROT13 (4K TPA): run twice on Line 1 (round-trip identity)
    # with Up Arrow dismiss hygiene (must NOT leak '[A')
    for pass_n in (1, 2):
        out_r, ok = run_ctrl_p_slot(
            drv, down_steps=0, expected_banner=b"ROT13",
            dismiss_arrow=True, timeout=25.0,
        )
        if not ok or b"[A" in out_r:
            print(f"[-] Step 4: ROT13 pass {pass_n} or ESC hygiene failed! "
                  f"Buffer: {repr(out_r[-400:])}", flush=True)
            return False

    # Save as J0:TABCPM.TXT toggling Ctrl+F (Linux LF -> CP/M CRLF)
    out_sv, ok = save_file_in_editor(
        drv, target_name="J0:TABCPM.TXT", toggle_format=True, timeout=25.0
    )
    if not ok or b"CP/M" not in out_sv or b"TABCPM.TXT" not in out_sv:
        print(f"[-] Step 4: Ctrl+F Linux->CP/M save to TABCPM.TXT failed. "
              f"Buffer: {repr(out_sv[-350:])}", flush=True)
        return False

    drv.drain(0.25)
    drv.write(b"\x11")  # Ctrl+Q exit to J>
    _, plain_q, ok = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok:
        print(f"[-] Step 4: Ctrl+Q exit to J> failed. "
              f"Buffer: {repr(plain_q[-300:])}", flush=True)
        return False

    print(f"[+] Step 4: [Cycle {cycle_num}] Linux-LF TABLF, 4K/8K/16K/32K "
          "plugin thrash + ROT13 round-trip, Ctrl+F->CP/M & exit passed.",
          flush=True)
    return True


def step5_verify_swap_cleanup_and_sha256(
    drv: SerialDriver,
    cycle_num: int,
    swap32k_exp: bytes,
    tabcpm_exp: bytes,
) -> bool:
    """Verify $$$SE$$$.SWP deleted (J0 & J1) + 100% XMODEM SHA-256 fidelity."""
    print(f"[*] Step 5: [Cycle {cycle_num}] Auditing $$$SE$$$.SWP cleanup "
          "(J0/J1) and XMODEM SHA-256 of SWAP32K, J1:SWPOUT, and TABCPM...",
          flush=True)
    # 5a. Verify NO orphaned $$$SE$$$.SWP in User 0 or User 1
    out_d0, ok = send_cpm_cmd(drv, "DIR $$$SE$$$.SWP", timeout=15.0)
    if not ok or b"NO FILE" not in out_d0.upper():
        print(f"[-] Step 5: Orphaned $$$SE$$$.SWP left on J0:! "
              f"Buffer: {repr(out_d0[-300:])}", flush=True)
        return False
    send_cpm_cmd(drv, "USER 1", timeout=10.0)
    out_d1, ok = send_cpm_cmd(drv, "DIR $$$SE$$$.SWP", timeout=15.0)
    send_cpm_cmd(drv, "USER 0", timeout=10.0)
    if not ok or b"NO FILE" not in out_d1.upper():
        print(f"[-] Step 5: Orphaned $$$SE$$$.SWP left on J1:! "
              f"Buffer: {repr(out_d1[-300:])}", flush=True)
        return False

    # Copy J1:SWPOUT.TXT -> J0:SWP1CHK.TXT using CP/M PIP [G1] so A:XM.COM
    # (which lives in User 0) can transfer it over Port A XMODEM-CRC.
    out_cp1, ok = send_cpm_cmd(
        drv, "A:PIP J:SWP1CHK.TXT=J:SWPOUT.TXT[G1]", timeout=35.0
    )
    if not ok or b"NO FILE" in out_cp1.upper():
        print(f"[-] Step 5: Failed copying J1:SWPOUT.TXT via PIP [G1]. "
              f"Buffer: {repr(out_cp1[-300:])}", flush=True)
        return False

    exp_swp_sha = hashlib.sha256(swap32k_exp).hexdigest()
    exp_tab_sha = hashlib.sha256(tabcpm_exp).hexdigest()
    deployer = XModemDeployer(
        serial_driver=drv, target_drive="J:", xm_drive="A:"
    )

    with tempfile.TemporaryDirectory(prefix="hil_swap32k_xm_") as tmp:
        # 5b. Pull J1:SWPOUT.TXT (via J0:SWP1CHK.TXT)
        p_j1 = os.path.join(tmp, "SWP1CHK.TXT")
        if not receive_file_xmodem(deployer, "SWP1CHK.TXT", p_j1):
            print("[-] Step 5: XMODEM pull of SWP1CHK.TXT (J1:SWPOUT) failed.",
                  flush=True)
            return False
        with open(p_j1, "rb") as fp:
            got_j1 = fp.read().split(b"\x1a")[0]
        sha_j1 = hashlib.sha256(got_j1).hexdigest()
        if sha_j1 != exp_swp_sha or len(got_j1) != len(swap32k_exp):
            print(f"[-] Step 5: J1:SWPOUT.TXT SHA-256 mismatch (cross-user "
                  f"swap corruption)! exp={exp_swp_sha[:16]} "
                  f"got={sha_j1[:16]} len={len(got_j1)}/{len(swap32k_exp)}",
                  flush=True)
            return False

        # 5c. Pull J0:SWAP32K.TXT
        p_j0 = os.path.join(tmp, "SWAP32K.TXT")
        if not receive_file_xmodem(deployer, "SWAP32K.TXT", p_j0):
            print("[-] Step 5: XMODEM pull of J0:SWAP32K.TXT failed.",
                  flush=True)
            return False
        with open(p_j0, "rb") as fp:
            got_j0 = fp.read().split(b"\x1a")[0]
        sha_j0 = hashlib.sha256(got_j0).hexdigest()
        if sha_j0 != exp_swp_sha or len(got_j0) != len(swap32k_exp):
            print(f"[-] Step 5: J0:SWAP32K.TXT SHA-256 mismatch! "
                  f"exp={exp_swp_sha[:16]} got={sha_j0[:16]} "
                  f"len={len(got_j0)}/{len(swap32k_exp)}", flush=True)
            return False

        # 5d. Pull J0:TABCPM.TXT and verify Linux LF -> CP/M CRLF fidelity
        p_tab = os.path.join(tmp, "TABCPM.TXT")
        if not receive_file_xmodem(deployer, "TABCPM.TXT", p_tab):
            print("[-] Step 5: XMODEM pull of J0:TABCPM.TXT failed.",
                  flush=True)
            return False
        with open(p_tab, "rb") as fp:
            got_tab = fp.read().split(b"\x1a")[0]
        sha_tab = hashlib.sha256(got_tab).hexdigest()
        if sha_tab != exp_tab_sha or got_tab != tabcpm_exp:
            print(f"[-] Step 5: J0:TABCPM.TXT CRLF conversion mismatch! "
                  f"exp={exp_tab_sha[:16]} got={sha_tab[:16]}", flush=True)
            return False

    print(f"[+] Step 5: [Cycle {cycle_num}] $$$SE$$$.SWP clean (J0/J1), "
          f"J0/J1 32 KB swap SHA-256 100% ({sha_j0[:12]}...), TABCPM CRLF OK.",
          flush=True)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL 1-Hour Soak: Swap, 32K/120x40 & 16-Slot PM."
    )
    parser.add_argument(
        "--endpoint", default="tcp://172.19.0.1:7001",
        help="Port A console endpoint (default: tcp://172.19.0.1:7001).",
    )
    parser.add_argument(
        "--aux-endpoint", default="tcp://172.19.0.1:7002",
        help="Port B CP/NET endpoint (default: tcp://172.19.0.1:7002).",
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
        help="Skip CP/NET deployment (assume Drive J: already staged).",
    )
    parser.add_argument(
        "--deploy-bins-only", action="store_true",
        help="Deploy only SE.COM and plugin binaries via CP/NET.",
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

    swap32k_orig, swap32k_exp = build_swap32k_fixture()
    tablf_orig, tabcpm_exp = build_tablf_fixture()

    t_start = time.monotonic()
    pdu = PDUManager()
    drv = SerialDriver(
        endpoint=args.endpoint, baudrate=115200, rtscts=True, timeout=2.0
    )

    cycles_passed = 0
    cycles_failed = 0
    cycle_log = []
    baseline_free_kb = []

    print("=" * 72, flush=True)
    print("  RC2014 HIL SOAK: SWAP ($$$SE$$$.SWP) + 32K/120x40 + 16-SLOT PM",
          flush=True)
    print(f"  Duration Target : {args.duration_seconds}s | "
          f"Max Cycles : {args.max_cycles or 'unlimited'}", flush=True)
    print("=" * 72, flush=True)

    try:
        print("[*] Step 1: Powering ON RC2014, cold-booting to Drive J:, and "
              "staging assets...", flush=True)
        drv.open()
        ctrl = RC2014Controller(serial_driver=drv, pdu_manager=pdu)
        if not ctrl.cold_boot(timeout=45.0):
            print("[-] Step 1: Cold boot to Drive J: failed.", flush=True)
            return 1

        if not args.skip_deploy:
            if not deploy_assets(
                drv, args.aux_endpoint, swap32k_orig, tablf_orig,
                bins_only=args.deploy_bins_only,
            ):
                print("[-] Step 1: CP/NET deployment to Drive J: failed.",
                      flush=True)
                return 1
            if not ctrl.cold_boot(timeout=45.0):
                print("[-] Step 1: Post-deploy cold boot failed.", flush=True)
                return 1
            print("[+] Step 1: Cold boot & CP/NET deployment completed.",
                  flush=True)
        else:
            print("[+] Step 1: Cold boot complete (--skip-deploy).",
                  flush=True)

        cycle_num = 0
        while True:
            if args.max_cycles > 0 and cycle_num >= args.max_cycles:
                break
            elapsed = time.monotonic() - t_start
            if cycle_num > 0 and elapsed >= args.duration_seconds:
                break
            cycle_num += 1
            t_cyc = time.monotonic()

            ok = (
                step2_boot_32k_120x40_and_plugin_mgr(
                    drv, cycle_num, baseline_free_kb
                )
                and step3_virtual_swap_and_cross_user_save(drv, cycle_num)
                and step4_tablf_format_and_far_plugins(drv, cycle_num)
                and step5_verify_swap_cleanup_and_sha256(
                    drv, cycle_num, swap32k_exp, tabcpm_exp
                )
            )
            cyc_dur = round(time.monotonic() - t_cyc, 2)
            if ok:
                cycles_passed += 1
                cycle_log.append({
                    "cycle": cycle_num,
                    "status": "PASS",
                    "duration_s": cyc_dur,
                })
                total_el = time.monotonic() - t_start
                print(f"[+] Cycle {cycle_num} PASSED in {cyc_dur:.2f}s "
                      f"(elapsed={total_el:.1f}s / {args.duration_seconds}s)",
                      flush=True)
            else:
                cycles_failed += 1
                cycle_log.append({
                    "cycle": cycle_num,
                    "status": "FAIL",
                    "duration_s": cyc_dur,
                })
                print(f"[-] Cycle {cycle_num} FAILED in {cyc_dur:.2f}s!",
                      flush=True)
                break
    finally:
        drv.close()
        if not args.keep_power_on:
            print("[*] Powering OFF APC PDU Outlet 1 (RC2014 CP/M)...",
                  flush=True)
            pdu.power_off(1)

    total_elapsed = round(time.monotonic() - t_start, 2)
    summary = {
        "suite": "swap_32k_plugins_soak_hil",
        "elapsed_s": total_elapsed,
        "cycles_passed": cycles_passed,
        "cycles_failed": cycles_failed,
        "baseline_free_kb": baseline_free_kb[0] if baseline_free_kb else 0,
        "cycles": cycle_log,
    }
    if args.report_json:
        with open(args.report_json, "w", encoding="utf-8") as fp:
            json.dump(summary, fp, indent=2)

    if cycles_failed == 0 and cycles_passed > 0:
        print(f"[+] All Swap+32K+Plugins Soak ({cycles_passed}/{cycles_passed} "
              f"cycles) tests PASSED in {total_elapsed:.2f}s!", flush=True)
        return 0
    print(f"[-] Swap+32K+Plugins Soak FAILED ({cycles_passed} passed, "
          f"{cycles_failed} failed) in {total_elapsed:.2f}s!", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
