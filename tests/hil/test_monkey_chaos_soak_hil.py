#!/usr/bin/env python3
"""Physical RC2014 HIL 4-Hour Soak: Drunken Monkey Fuzzing & UART Jitter Chaos.

Sustained seeded chaos fuzzing against SE.COM, PLUGIN.PRL, HELP.OVL,
WORDCNT.OVL, ROT13.PRL, and BEAUTIFY.PRL on physical RC2014 Z80/Z180 silicon
over the 115,200-baud RTR/CTS UART bridge:

  Step 1: APC PDU power-on / cold boot and Port B CP/NET staging of SE.COM,
          PLUGIN.PRL, HELP.OVL, WORDCNT.OVL, ROT13.PRL, BEAUTIFY.PRL, and
          PLUGIN.CFG (3 DYNAMIC slots).
  Step 2: Splash Free KB leak invariant check + Splash/About/MemInfo/Config/
          Plugin Manager 1-5 ms UART jitter CSI fuzzing + alternating
          80x24 (odd cycles) / 120x40 (even cycles) geometry stress.
  Step 3: Boundary-line overflow stress (265-char lines + horizontal panning),
          split/join/delete, block mark/copy/move/delete/menu, and rapid modal
          open/fuzz/cancel storm across Ctrl+F, Ctrl+R, Ctrl+L, Ctrl+K (HELP),
          Ctrl+S, and Ctrl+P (BEAUTIFY) under 1-5 ms UART jitter.
  Step 4: Seeded deterministic Drunken Monkey chaos burst (120 actions/cycle:
          printable bursts, navigation, control keys, malformed/truncated/
          extended VT100 CSI & SS3 escape sequences under 1-5 ms jitter, and
          periodic Ctrl+P WORDCNT/ROT13 execution), continuous crash-signature
          monitoring, deterministic recovery check, and clean discard to J>.
  Step 5: Post-chaos clean document creation, Ctrl+S save to CHAOSTST.TXT,
          reload verification, and Port A XMODEM-CRC 100% SHA-256 audit +
          clean Drive J: cleanup.
"""

import argparse
import hashlib
import json
import os
import random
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

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z~]")
FREE_KB_RE = re.compile(rb"Free:\s*(\d+)\s*KB")

CRASH_SIGNATURES = (
    b"BDOS ERR",
    b"Bdos Err",
    b"Boot [",
    b"RomWBW HBIOS v",
    b"UNHANDLED",
)

PLUGIN_CFG_DATA = (
    "SLOT0=WORDCNT.OVL,DYNAMIC\r\n"
    "SLOT1=ROT13.PRL,DYNAMIC\r\n"
    "SLOT2=BEAUTIFY.PRL,DYNAMIC\r\n"
    "SLOT3=\r\nSLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
    "SLOT8=\r\nSLOT9=\r\nSLOT10=\r\nSLOT11=\r\n"
    "SLOT12=\r\nSLOT13=\r\nSLOT14=\r\nSLOT15=\r\n"
)

# Extended, truncated, and malformed VT100 CSI / SS3 sequences for jitter fuzz
# (Excludes bare ESC because standalone ESC in Editor Mode opens Splash.)
FUZZ_ESCAPE_SEQS = (
    b"\x1b[A",
    b"\x1b[B",
    b"\x1b[C",
    b"\x1b[D",
    b"\x1b[5~",
    b"\x1b[6~",
    b"\x1b[3~",
    b"\x1b[H",
    b"\x1b[F",
    b"\x1b[1;2D",
    b"\x1b[1;5C",
    b"\x1b[1;3A",
    b"\x1b[99;99~",
    b"\x1bOP",
    b"\x1bOQ",
    b"\x1bO",
    b"\x1b[",
    b"\x1b[99",
)

PRINTABLE_POOL = (
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    "0123456789 .,;:!@#%^&*()-_=+[]{}|/<>?"
)


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check_crash(buf: bytes) -> bytes:
    """Return matched crash signature bytes if present, else empty bytes."""
    for sig in CRASH_SIGNATURES:
        if sig in buf:
            return sig
    return b""


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.022) -> None:
    for byte in data:
        drv.write(bytes([byte]))
        time.sleep(delay)


def send_jitter_seq(
    drv: SerialDriver, seq: bytes, jitter: float = 0.003
) -> None:
    """Transmit ESC/CSI sequence with realistic 1-5 ms inter-byte jitter."""
    for idx, byte in enumerate(seq):
        drv.write(bytes([byte]))
        if idx + 1 < len(seq):
            time.sleep(jitter)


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
    drv: SerialDriver, cmd: str, timeout: float = 25.0
) -> tuple:
    """Execute a CP/M CCP command on Drive J: and wait for J> prompt."""
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.02)
    _, plain, ok = read_plain_until(drv, b"J>", timeout=timeout)
    return plain, ok


def parse_free_kb(plain: bytes):
    """Extract last Free: <N> KB integer from plain output, or None."""
    matches = FREE_KB_RE.findall(plain)
    return int(matches[-1]) if matches else None


def deploy_assets(
    drv: SerialDriver,
    aux_endpoint: str,
    plugins_only: bool = False,
    se_only: bool = False,
) -> bool:
    """Stage SE.COM, PLUGIN/HELP/WORDCNT/ROT13/BEAUTIFY, and PLUGIN.CFG."""
    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    plugins = [
        ("PLUGIN.PRL", os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL")),
        ("HELP.OVL", os.path.join(REPO_ROOT, "plugins", "HELP.OVL")),
        ("WORDCNT.OVL", os.path.join(REPO_ROOT, "plugins", "WORDCNT.OVL")),
        ("ROT13.PRL", os.path.join(REPO_ROOT, "plugins", "ROT13.PRL")),
        ("BEAUTIFY.PRL", os.path.join(REPO_ROOT, "plugins", "BEAUTIFY.PRL")),
    ]
    missing = [p for _, p in [("SE.COM", se_bin)] + plugins
               if not os.path.isfile(p)]
    if missing:
        print(f"[-] Step 1: Missing built binaries: {missing}", flush=True)
        return False

    with tempfile.TemporaryDirectory(prefix="hil_monkey_stg_") as tmp:
        if se_only:
            specs = [(se_bin, "SE.COM")]
        elif plugins_only:
            specs = [(path, name) for name, path in plugins]
        else:
            cfg_path = os.path.join(tmp, "PLUGIN.CFG")
            cfg_bytes = PLUGIN_CFG_DATA.encode("ascii")
            pad = (128 - (len(cfg_bytes) % 128)) % 128
            with open(cfg_path, "wb") as fp:
                fp.write(cfg_bytes + b"\x1a" * pad)
            specs = (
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
        return deployer.deploy_files(specs, verify=True, unmount_after=True)


def set_splash_geometry(
    drv: SerialDriver, target_120x40: bool
) -> tuple:
    """From Splash screen, open Config ('c'), ensure geometry, return."""
    want = b"120x40" if target_120x40 else b"80x24"
    drv.drain(0.2)
    drv.write(b"c")
    _, p_cfg, ok = read_plain_until(drv, b"Toggle Option", timeout=15.0)
    if not ok:
        return False, f"Config screen missing. Buffer: {repr(p_cfg[-250:])}"
    if want not in p_cfg:
        drv.drain(0.15)
        drv.write(b"1")
        _, p_t, ok = read_plain_until(drv, want, timeout=15.0)
        if not ok:
            return False, (
                f"Geometry toggle to {want!r} failed. "
                f"Buffer: {repr(p_t[-250:])}"
            )
    # Inject 3 ms jitter extended CSI inside Config before standalone ESC
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[1;2D", jitter=0.003)
    time.sleep(0.25)
    drv.drain(0.15)
    drv.write(b"\x1b")
    _, p_sp, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok:
        return False, f"ESC from Config failed. Buffer: {repr(p_sp[-250:])}"
    return True, "OK"


def step2_splash_and_plugin_mgr_chaos(
    drv: SerialDriver,
    cycle_num: int,
    rng: random.Random,
    baseline_free_kb: list,
    use_120x40: bool,
) -> tuple:
    """Audit Free KB invariant + jitter-fuzz Splash, About, Mem, PluginMgr."""
    tag = f"[Cycle {cycle_num}]"
    geom_lbl = "120x40" if use_120x40 else "80x24"
    print(
        f"[*] Step 2: {tag} Auditing Free KB & jitter-fuzzing Splash, About, "
        f"MemInfo, Config ({geom_lbl}), & Plugin Manager...",
        flush=True,
    )
    for cleanup_cmd in ("ERA CHAOSTST.TXT", "ERA SE.CFG", "ERA RAMDRV.IMG"):
        send_cpm_cmd(drv, cleanup_cmd, timeout=20.0)
    drv.drain(0.2)
    send_slow(drv, b"SE\r", delay=0.025)
    _, p_sp, ok = read_plain_until(drv, b"for about", timeout=30.0)
    if not ok:
        return False, f"Step 2: Splash missing. Buffer: {repr(p_sp[-250:])}"
    sig = check_crash(p_sp)
    if sig:
        return False, f"Step 2: Crash {sig!r} on SE.COM splash."

    free_kb = parse_free_kb(p_sp)
    if free_kb is None:
        return False, f"Step 2: Free KB missing. Buffer: {repr(p_sp[-250:])}"
    if not baseline_free_kb:
        baseline_free_kb.append(free_kb)
    elif free_kb != baseline_free_kb[0]:
        return False, (
            f"Step 2: Splash Free KB leak! got={free_kb} KB vs "
            f"baseline={baseline_free_kb[0]} KB"
        )

    # Fuzz Splash with jittered CSI sequences (must remain on Splash)
    for seq in (b"\x1b[A", b"\x1b[1;2D", b"\x1b[6~", b"\x1bO", b"\x1b"):
        send_jitter_seq(drv, seq, jitter=rng.uniform(0.001, 0.005))
        time.sleep(0.35)
    leak_sp = strip_ansi(drv.drain(0.25))
    sig = check_crash(leak_sp)
    if sig or b"J>" in leak_sp:
        return False, (
            f"Step 2: Splash CSI fuzz crashed/exited! "
            f"Buffer: {repr(leak_sp[-250:])}"
        )

    # [A] About -> dismiss with 3 ms jitter \x1b[1;2D -> back on Splash
    drv.write(b"a")
    _, p_ab, ok = read_plain_until(drv, b"Screen Editor", timeout=15.0)
    if not ok:
        return False, f"Step 2: About screen missing. {repr(p_ab[-250:])}"
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[1;2D", jitter=0.003)
    _, p_sp2, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok:
        return False, (
            f"Step 2: About CSI dismissal failed. Buffer: {repr(p_sp2[-250:])}"
        )

    # [M] MemInfo -> dismiss with 4 ms jitter \x1b[A -> back on Splash
    drv.drain(0.15)
    drv.write(b"m")
    _, p_mm, ok = read_plain_until(drv, b"Memory", timeout=15.0)
    if not ok:
        return False, f"Step 2: MemInfo screen missing. {repr(p_mm[-250:])}"
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.004)
    _, p_sp3, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok:
        return False, (
            f"Step 2: MemInfo CSI dismissal failed. "
            f"Buffer: {repr(p_sp3[-250:])}"
        )

    # [P] Plugin Manager -> wait for bottom footer -> fuzz CSI -> About
    drv.drain(0.15)
    drv.write(b"p")
    _, p_pm, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=20.0)
    if not ok or b"WORDCNT" not in p_pm or b"BEAUTIFY" not in p_pm:
        return False, (
            f"Step 2: Plugin Manager missing WORDCNT/BEAUTIFY. "
            f"Buffer: {repr(p_pm[-300:])}"
        )
    drv.drain(0.3)
    for seq in (b"\x1b[1;2D", b"\x1b[6~", b"\x1b[5~", b"\x1b[B", b"\x1b[A"):
        send_jitter_seq(drv, seq, jitter=rng.uniform(0.002, 0.004))
        time.sleep(0.3)
    drv.drain(0.25)

    # Slot 0 (WORDCNT): [A] About -> dismiss with 3 ms jitter ESC[A
    drv.write(b"a")
    _, p_wa, ok = read_plain_until(
        drv, b"Press any key to continue", timeout=20.0
    )
    if not ok:
        return False, (
            f"Step 2: WORDCNT About missing. Buffer: {repr(p_wa[-250:])}"
        )
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    _, p_pm2, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=20.0)
    if not ok or b"Plugin Manager" not in p_pm2:
        return False, (
            f"Step 2: Return to Plugin Manager after WORDCNT About failed. "
            f"Buffer: {repr(p_pm2[-250:])}"
        )
    time.sleep(0.35)
    leak_wa = strip_ansi(drv.drain(0.25))
    if b"Press any key to continue" in leak_wa:
        return False, (
            f"Step 2: 3 ms jitter ESC[A in WORDCNT About leaked 'A'! "
            f"Buffer: {repr(leak_wa[-250:])}"
        )

    # Slot 2 (BEAUTIFY): Down x2 -> [A] About -> dismiss with 3 ms jitter ESC[A
    for _ in range(2):
        send_jitter_seq(drv, b"\x1b[B", jitter=0.003)
        time.sleep(0.35)
    drv.drain(0.15)
    drv.write(b"a")
    _, p_ba, ok = read_plain_until(
        drv, b"Press any key to continue", timeout=20.0
    )
    if not ok or b"Z80 Code Beautifier" not in p_ba:
        return False, (
            f"Step 2: BEAUTIFY About missing. Buffer: {repr(p_ba[-250:])}"
        )
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    _, p_pm3, ok = read_plain_until(drv, b"[ESC]=Exit", timeout=20.0)
    if not ok or b"Plugin Manager" not in p_pm3:
        return False, (
            f"Step 2: Return after BEAUTIFY About failed. "
            f"Buffer: {repr(p_pm3[-250:])}"
        )
    time.sleep(0.35)
    leak_ba = strip_ansi(drv.drain(0.25))
    if b"Z80 Code Beautifier" in p_pm3 or b"Z80 Code Beautifier" in leak_ba:
        return False, (
            f"Step 2: 3 ms jitter ESC[A in BEAUTIFY About leaked 'A'! "
            f"Buffer: {repr((p_pm3 + leak_ba)[-300:])}"
        )

    drv.write(b"q")
    _, p_sp4, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok:
        return False, (
            f"Step 2: Quit Plugin Manager to Splash failed. "
            f"Buffer: {repr(p_sp4[-250:])}"
        )

    # Set cycle geometry (80x24 odd, 120x40 even)
    ok_g, err_g = set_splash_geometry(drv, target_120x40=use_120x40)
    if not ok_g:
        return False, f"Step 2: {err_g}"

    # Enter Editor Mode ('e')
    drv.drain(0.15)
    drv.write(b"e")
    _, p_ed, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok:
        return False, (
            f"Step 2: Enter Editor Mode failed. Buffer: {repr(p_ed[-250:])}"
        )
    drv.drain(0.3)
    print(
        f"[+] Step 2: {tag} Free KB={baseline_free_kb[0]} KB, {geom_lbl} "
        "geometry, & Splash/PluginMgr jitter audit passed.",
        flush=True,
    )
    return True, "OK"


def step3_boundary_and_modal_storm(
    drv: SerialDriver, cycle_num: int, rng: random.Random
) -> tuple:
    """265-char line boundary, block ops, & rapid modal jitter fuzz storm."""
    tag = f"[Cycle {cycle_num}]"
    print(
        f"[*] Step 3: {tag} Boundary-line overflow (265 chars), block ops, & "
        "rapid modal jitter storm (Ctrl+F/R/L/K/S/P)...",
        flush=True,
    )
    # 3a. 265-char boundary line -> horizontal panning -> split/join -> home
    long_line = ("BOUNDARY_" + "X" * 256).encode("ascii")
    send_slow(drv, long_line, delay=0.008)
    time.sleep(0.35)
    out_b = drv.drain(0.35)
    sig = check_crash(out_b)
    if sig:
        return False, f"Step 3a: Crash {sig!r} during 265-char line input."

    # Home -> End -> Backspace x10 -> Enter -> seed 6 lines for block/modal ops
    for seq in (b"\x01", b"\x05", b"\x08" * 10, b"\r"):
        send_slow(drv, seq, delay=0.02)
        time.sleep(0.15)
    for ln in range(1, 7):
        send_slow(
            drv,
            f"    LD A,{ln:02d} ; CHAOS_LINE_{ln:02d}\r".encode("ascii"),
            delay=0.015,
        )
        time.sleep(0.1)
    drv.drain(0.3)

    # 3b. Block Mark (Ctrl+B) -> Down x2 -> Solidify/Copy (Ctrl+C) -> Move
    drv.write(b"\x14")  # Ctrl+T top
    time.sleep(0.2)
    drv.drain(0.15)
    drv.write(b"\x02")  # Ctrl+B mark start
    time.sleep(0.2)
    send_jitter_seq(drv, b"\x1b[B", jitter=0.003)
    time.sleep(0.2)
    send_jitter_seq(drv, b"\x1b[B", jitter=0.003)
    time.sleep(0.2)
    # Ctrl+K with block active opens Block Menu Popup -> fuzz jitter CSI -> ESC
    drv.drain(0.15)
    drv.write(b"\x0b")
    time.sleep(0.35)
    send_jitter_seq(drv, b"\x1b[1;2D", jitter=0.003)
    time.sleep(0.25)
    drv.write(b"\x1b")
    time.sleep(0.3)
    drv.drain(0.2)
    drv.write(b"\x03")  # Ctrl+C copy block (clears block selection)
    time.sleep(0.45)
    out_blk = drv.drain(0.35)
    sig = check_crash(out_blk)
    if sig:
        return False, f"Step 3b: Crash {sig!r} during block ops."

    # Ensure block is off before modal storm
    drv.write(b"\x14")
    _, p_chk, _ = read_plain_until(drv, b"Col ", timeout=10.0)
    if b"Block" in p_chk or b"Mark" in p_chk:
        drv.write(b"\x02")
        time.sleep(0.35)
        drv.drain(0.25)

    # 3c. Ctrl+F Find modal: jittered CSI + garbage + standalone ESC cancel
    drv.drain(0.15)
    drv.write(b"\x06")
    _, p_f, ok = read_plain_until(drv, b"Find:", timeout=15.0)
    if not ok:
        return False, f"Step 3c: Ctrl+F Find missing. {repr(p_f[-250:])}"
    for seq in (b"\x1b[A", b"\x1b[1;2D", b"\x1b[6~", b"\x1bO"):
        send_jitter_seq(drv, seq, jitter=rng.uniform(0.002, 0.004))
        time.sleep(0.12)
    send_slow(drv, b"FUZZ_FIND\x08\x08", delay=0.02)
    time.sleep(0.15)
    drv.write(b"\x1b")
    _, p_fex, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok:
        return False, (
            f"Step 3c: Ctrl+F ESC cancel failed. Buffer: {repr(p_fex[-250:])}"
        )

    # 3d. Ctrl+R Replace modal: jittered CSI -> Find match -> Replace cancel
    drv.drain(0.15)
    drv.write(b"\x12")
    _, p_r, ok = read_plain_until(drv, b"Find:", timeout=15.0)
    if not ok:
        return False, f"Step 3d: Ctrl+R Find missing. {repr(p_r[-250:])}"
    send_jitter_seq(drv, b"\x1b[1;2D", jitter=0.003)
    time.sleep(0.12)
    send_slow(drv, b"CHAOS_LINE\r", delay=0.02)
    _, p_rw, ok = read_plain_until(drv, b"Replace with:", timeout=20.0)
    if not ok:
        return False, (
            f"Step 3d: Replace with: missing. Buffer: {repr(p_rw[-250:])}"
        )
    send_jitter_seq(drv, b"\x1b[6~", jitter=0.003)
    time.sleep(0.12)
    drv.write(b"\x1b")
    _, p_rex, ok = read_plain_until(drv, b"Col ", timeout=15.0)
    if not ok or b"Line " not in p_rex:
        return False, (
            f"Step 3d: Ctrl+R ESC cancel failed. Buffer: {repr(p_rex[-250:])}"
        )
    if b"Block:" in p_rex:
        drv.drain(0.15)
        drv.write(b"\x02")  # Clear search match highlight before Ctrl+K Help
        time.sleep(0.25)
        drv.drain(0.2)

    # 3e. Ctrl+L Goto Line: non-numeric + overflow + jitter CSI -> jump line 1
    drv.drain(0.15)
    drv.write(b"\x0c")
    _, p_gl, ok = read_plain_until(
        drv, b"Enter line number to jump to", timeout=15.0
    )
    if not ok:
        return False, f"Step 3e: Goto Line modal missing. {repr(p_gl[-250:])}"
    send_jitter_seq(drv, b"\x1b[1;2D", jitter=0.003)
    time.sleep(0.12)
    send_slow(drv, b"abc!@#99999\x08\x08\x08\x08\x081\r", delay=0.02)
    _, p_g1, ok = read_plain_until(drv, b"1/", timeout=15.0)
    if not ok:
        return False, f"Step 3e: Goto Line 1 failed. {repr(p_g1[-250:])}"

    # 3f. Ctrl+K Help (HELP.OVL) -> dismiss with 3 ms jitter \x1b[1;2D
    drv.drain(0.15)
    drv.write(b"\x0b")
    _, p_hk, ok = read_plain_until(drv, b"EDITOR MODE KEYS", timeout=20.0)
    if not ok:
        return False, f"Step 3f: Ctrl+K HELP.OVL missing. {repr(p_hk[-250:])}"
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[1;2D", jitter=0.003)
    _, p_hed, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok:
        return False, (
            f"Step 3f: Return from HELP.OVL failed. {repr(p_hed[-250:])}"
        )

    # 3g. Ctrl+S Save modal -> jitter CSI + cancel cleanly with ESC
    drv.drain(0.15)
    drv.write(b"\x13")
    _, p_sv, ok = read_plain_until(drv, b"SAVE FILE", timeout=15.0)
    if not ok:
        return False, f"Step 3g: SAVE FILE modal missing. {repr(p_sv[-250:])}"
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[6~", jitter=0.003)
    time.sleep(0.15)
    send_jitter_seq(drv, b"\x1b[1;2D", jitter=0.003)
    time.sleep(0.15)
    drv.write(b"\x1b")
    _, p_svx, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok:
        return False, (
            f"Step 3g: ESC cancel from SAVE FILE failed. {repr(p_svx[-250:])}"
        )

    # 3h. Ctrl+P -> Slot 2 Beautify (BEAUTIFY.PRL) -> dismiss with 3 ms CSI
    drv.drain(0.2)
    drv.write(b"\x10")
    _, p_bp, ok = read_plain_until(drv, b"BEAUTIFY", timeout=15.0)
    if not ok:
        return False, (
            f"Step 3h: Ctrl+P palette missing BEAUTIFY. "
            f"Buffer: {repr(p_bp[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"2")
    time.sleep(0.15)
    drv.write(b"\r")
    _, p_bt, ok = read_plain_until(
        drv, b"Press any key to continue", timeout=35.0
    )
    if not ok:
        return False, (
            f"Step 3h: Ctrl+P BEAUTIFY completion modal missing. "
            f"Buffer: {repr(p_bt[-300:])}"
        )
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    _, p_bex, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok and b"BEAUTIFY" in p_bex:
        drv.write(b"\x1b")
        _, p_bex, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok:
        return False, (
            f"Step 3h: Return from BEAUTIFY failed. {repr(p_bex[-250:])}"
        )

    print(
        f"[+] Step 3: {tag} 265-char boundary, block ops, & Ctrl+F/R/L/K/S/P "
        "modal jitter storm passed.",
        flush=True,
    )
    return True, "OK"


def step4_drunken_monkey_chaos_burst(
    drv: SerialDriver,
    cycle_num: int,
    seed: int,
    rng: random.Random,
    actions: int,
) -> tuple:
    """Execute seeded Drunken Monkey chaos burst, verify recovery & exit."""
    tag = f"[Cycle {cycle_num}]"
    print(
        f"[*] Step 4: {tag} Executing {actions}-action seeded chaos burst "
        f"(seed={seed}, 1-5 ms UART jitter, periodic plugins)...",
        flush=True,
    )
    recent_trace = []
    plugin_runs = 0
    jitter_seqs = 0

    for idx in range(1, actions + 1):
        roll = rng.random()
        action_desc = ""
        if roll < 0.30:
            # Printable ASCII burst (2..10 chars)
            burst_len = rng.randint(2, 10)
            txt = "".join(rng.choice(PRINTABLE_POOL) for _ in range(burst_len))
            send_slow(drv, txt.encode("ascii"), delay=rng.uniform(0.006, 0.015))
            action_desc = f"TXT({burst_len})"
        elif roll < 0.52:
            # Truncated / malformed / extended CSI or SS3 with 1-5 ms jitter
            seq = rng.choice(FUZZ_ESCAPE_SEQS)
            jit = rng.uniform(0.001, 0.005)
            send_jitter_seq(drv, seq, jitter=jit)
            jitter_seqs += 1
            action_desc = f"CSI({seq!r},{jit*1000:.1f}ms)"
        elif roll < 0.72:
            # Core editing & navigation keys (Enter, BS, Tab, ^A, ^E, ^D, ^G/T)
            key = rng.choice((
                b"\r", b"\x08", b"\t", b"\x01", b"\x05",
                b"\x04", b"\x07", b"\x14", b"\x15", b"\x16",
            ))
            drv.write(key)
            action_desc = f"NAV({key!r})"
        elif roll < 0.84:
            # Block toggle / copy / delete storm
            key = rng.choice((b"\x02", b"\x03", b"\x18"))
            drv.write(key)
            action_desc = f"BLK({key!r})"
        elif roll < 0.94:
            # Rapid modal open + jitter CSI fuzz + deterministic modal close
            mkey = rng.choice((b"\x06", b"\x0c", b"\x0b"))
            drv.drain(0.1)
            drv.write(mkey)
            if mkey == b"\x0b":
                _, m_out, is_help = read_plain_until(
                    drv, b"EDITOR MODE KEYS", timeout=2.5
                )
            else:
                time.sleep(0.35)
                m_out = strip_ansi(drv.read_all())
                is_help = False
            send_jitter_seq(
                drv,
                rng.choice(FUZZ_ESCAPE_SEQS),
                jitter=rng.uniform(0.002, 0.005),
            )
            time.sleep(0.35)
            # HELP.OVL already dismissed on the CSI key; Find/Goto/Block
            # modals require one standalone ESC to cancel back to editor.
            if not is_help and (
                b"Find:" in m_out
                or b"Goto line:" in m_out
                or b"BLOCK" in m_out
                or b"Block" in m_out
            ):
                drv.write(b"\x1b")
                time.sleep(0.35)
            action_desc = f"MODAL({mkey!r})"
        else:
            # Periodic Ctrl+P -> WORDCNT (0) or ROT13 (1) -> dismiss with CSI
            slot = rng.choice((b"0", b"1"))
            drv.drain(0.15)
            drv.write(b"\x10")
            _, p_p, ok_p = read_plain_until(drv, b"WORDCNT", timeout=10.0)
            if ok_p:
                drv.drain(0.1)
                drv.write(slot)
                time.sleep(0.15)
                drv.write(b"\r")
                if slot == b"0":
                    read_plain_until(
                        drv, b"Press any key to continue", timeout=20.0
                    )
                    drv.drain(0.1)
                    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
                    _, p_ret, ok_pop = read_plain_until(
                        drv, b"WORDCNT", timeout=2.5
                    )
                    if ok_pop:
                        drv.write(b"\x1b")
                        time.sleep(0.35)
                else:
                    time.sleep(0.6)
                plugin_runs += 1
            else:
                if b"Plugin" in p_p:
                    drv.write(b"\x1b")
                    time.sleep(0.35)
            action_desc = f"PLUG({slot.decode()})"

        recent_trace.append(f"{idx}:{action_desc}")
        if len(recent_trace) > 20:
            recent_trace.pop(0)

        time.sleep(rng.uniform(0.06, 0.14))
        chunk = drv.read_all()
        if chunk:
            plain_c = strip_ansi(chunk)
            sig = check_crash(plain_c)
            if sig:
                return False, (
                    f"Step 4: Crash {sig!r} at action {idx} (seed={seed}). "
                    f"Trace={recent_trace} Buffer={repr(plain_c[-250:])}"
                ), {}
            if b"\r\nJ>" in plain_c or plain_c.endswith(b"J>"):
                return False, (
                    f"Step 4: Unexpected drop to CP/M J> at action {idx} "
                    f"(seed={seed}). Trace={recent_trace}"
                ), {}

    # Deterministic recovery: unwind any modal/editor cleanly to Splash Screen
    # (in SE.COM Editor Mode, standalone ESC returns to Splash Screen).
    time.sleep(0.4)
    rec_buf = strip_ansi(drv.drain(0.3))
    on_splash = b"for about" in rec_buf
    for _ in range(4):
        if on_splash:
            break
        drv.write(b"\x1b")
        _, p_esc, ok_sp = read_plain_until(drv, b"for about", timeout=3.0)
        rec_buf += p_esc
        if ok_sp:
            on_splash = True
            break
    if not on_splash:
        # Handle any "Press any key" modal (e.g. HELP/WORDCNT) then ESC
        drv.write(b" ")
        time.sleep(0.35)
        drv.write(b"\x1b")
        _, p_esc2, on_splash = read_plain_until(
            drv, b"for about", timeout=5.0
        )
        rec_buf += p_esc2

    # If on Splash Screen, re-enter Editor Mode ('e') to verify responsiveness
    if on_splash:
        drv.drain(0.2)
        drv.write(b"e")
        _, p_ed_back, ok_ed = read_plain_until(drv, b"Col ", timeout=15.0)
        if not ok_ed:
            return False, (
                f"Step 4: Failed re-entering Editor after chaos (seed={seed})."
                f" Buffer={repr(p_ed_back[-250:])}"
            ), {}

    # Probe live editor responsiveness with Ctrl+G -> Ctrl+T -> expect 1/
    drv.drain(0.2)
    drv.write(b"\x07")
    time.sleep(0.35)
    drv.drain(0.2)
    drv.write(b"\x14")
    _, p_rec, ok_rec = read_plain_until(drv, b"1/", timeout=15.0)
    if not ok_rec:
        return False, (
            f"Step 4: Editor unresponsive after {actions}-action chaos storm "
            f"(seed={seed}). Trace={recent_trace} Buffer={repr(p_rec[-300:])}"
        ), {}

    # Discard chaotic buffer via Ctrl+Q -> handle Save changes? ('n') -> J>
    drv.drain(0.2)
    drv.write(b"\x11")
    _, p_q, ok_q = read_plain_until(drv, b"Save changes?", timeout=15.0)
    if ok_q:
        drv.drain(0.15)
        send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
        time.sleep(0.2)
        drv.drain(0.1)
        drv.write(b"n")
        _, p_j, ok_j = read_plain_until(drv, b"J>", timeout=20.0)
    else:
        ok_j = b"J>" in p_q
        p_j = p_q
    if not ok_j:
        return False, (
            f"Step 4: Clean discard exit to J> failed (seed={seed}). "
            f"Buffer={repr(p_j[-300:])}"
        ), {}

    print(
        f"[+] Step 4: {tag} {actions} chaos actions (seed={seed}, "
        f"jitter_csi={jitter_seqs}, plugins={plugin_runs}) survived & "
        "exited cleanly to J>.",
        flush=True,
    )
    return True, "OK", {
        "seed": seed,
        "jitter_csi": jitter_seqs,
        "plugin_runs": plugin_runs,
    }


def step5_post_chaos_save_and_xmodem(
    drv: SerialDriver, cycle_num: int, seed: int, restore_80x24: bool
) -> tuple:
    """Save deterministic canary file post-chaos, reload, & XMODEM SHA-256."""
    tag = f"[Cycle {cycle_num}]"
    print(
        f"[*] Step 5: {tag} Post-chaos clean save (CHAOSTST.TXT), reload, & "
        "Port A XMODEM-CRC SHA-256 audit...",
        flush=True,
    )
    drv.drain(0.2)
    send_slow(drv, b"SE\r", delay=0.025)
    _, p_sp, ok = read_plain_until(drv, b"for about", timeout=30.0)
    if not ok:
        return False, (
            f"Step 5: Post-chaos SE splash missing. Buffer: {repr(p_sp[-250:])}"
        )

    if restore_80x24:
        ok_g, err_g = set_splash_geometry(drv, target_120x40=False)
        if not ok_g:
            return False, f"Step 5: Restore 80x24 failed: {err_g}"

    drv.drain(0.15)
    drv.write(b"e")
    _, p_ed, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: Post-chaos editor entry failed. "
            f"Buffer: {repr(p_ed[-250:])}"
        )

    canary_lines = [
        f"CHAOS_SOAK_CYCLE_{cycle_num:03d}_SEED_{seed}_LINE_01",
        f"POST_FUZZ_INTEGRITY_CANARY_ALPHA_{cycle_num:03d}_LINE_02",
        f"POST_FUZZ_INTEGRITY_CANARY_OMEGA_{cycle_num:03d}_LINE_03",
    ]
    expected_bytes = ("\r\n".join(canary_lines) + "\r\n").encode("ascii")
    expected_sha = sha256_bytes(expected_bytes)

    drv.drain(0.15)
    for idx, line in enumerate(canary_lines):
        send_slow(drv, line.encode("ascii"), delay=0.025)
        if idx + 1 < len(canary_lines):
            drv.write(b"\r")
            time.sleep(0.12)
    time.sleep(0.25)

    # Ctrl+S -> Save as CHAOSTST.TXT
    drv.drain(0.15)
    drv.write(b"\x13")
    _, p_sv, ok = read_plain_until(drv, b"SAVE FILE", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: SAVE FILE missing. Buffer: {repr(p_sv[-250:])}"
        )
    drv.drain(0.15)
    send_slow(drv, b"CHAOSTST.TXT\r", delay=0.025)
    _, p_sd, ok = read_plain_until(drv, b"^K: Editor keys", timeout=30.0)
    if not ok or b"CHAOSTST.TXT" not in p_sd or b"CHAOSTST.TXT*" in p_sd:
        return False, (
            f"Step 5: Save CHAOSTST.TXT failed. Buffer: {repr(p_sd[-300:])}"
        )

    drv.drain(0.15)
    drv.write(b"\x11")
    _, p_jq, ok = read_plain_until(drv, b"J>", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: Clean exit after save failed. Buffer: {repr(p_jq[-250:])}"
        )

    # Reload CHAOSTST.TXT in SE.COM to verify 3/3 lines and canary content
    drv.drain(0.15)
    send_slow(drv, b"SE CHAOSTST.TXT\r", delay=0.025)
    _, p_rl, ok = read_plain_until(drv, b"1/3", timeout=30.0)
    if not ok or canary_lines[0].encode("ascii") not in p_rl:
        return False, (
            f"Step 5: Reload CHAOSTST.TXT failed. Buffer: {repr(p_rl[-300:])}"
        )
    drv.drain(0.15)
    drv.write(b"\x11")
    _, p_jq2, ok = read_plain_until(drv, b"J>", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: Exit after reload failed. Buffer: {repr(p_jq2[-250:])}"
        )

    # Port A XMODEM-CRC pull & 100% SHA-256 verification
    deployer = XModemDeployer(
        serial_driver=drv, target_drive="J:", xm_drive="A:"
    )
    with tempfile.TemporaryDirectory(prefix="hil_chaos_xm_") as xtmp:
        dest = os.path.join(xtmp, "CHAOSTST.TXT")
        if not receive_file_xmodem(deployer, "CHAOSTST.TXT", dest):
            return False, "Step 5: XMODEM pull of CHAOSTST.TXT failed."
        with open(dest, "rb") as fp:
            got = fp.read().split(b"\x1a", 1)[0]
    got_sha = sha256_bytes(got)
    if got_sha != expected_sha:
        return False, (
            f"Step 5: CHAOSTST.TXT SHA-256 mismatch! "
            f"got={got_sha[:16]} ({len(got)}B) vs "
            f"exp={expected_sha[:16]} ({len(expected_bytes)}B)"
        )
    send_cpm_cmd(drv, "ERA CHAOSTST.TXT", timeout=20.0)
    print(
        f"[+] Step 5: {tag} Post-chaos CHAOSTST.TXT reload & XMODEM-CRC "
        f"100% SHA-256 verified ({len(got)} B, {got_sha[:10]}...).",
        flush=True,
    )
    return True, "OK"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL 4-Hour Soak: Drunken Monkey & UART Jitter."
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
        "--duration-seconds", type=int, default=14400,
        help="Target soak duration in seconds (default: 14400 = 4 hours).",
    )
    parser.add_argument(
        "--max-cycles", type=int, default=0,
        help="Optional cycle cap (0 = run until duration-seconds reached).",
    )
    parser.add_argument(
        "--actions-per-cycle", type=int, default=120,
        help="Seeded chaos actions per cycle (default: 120).",
    )
    parser.add_argument(
        "--seed", type=int, default=4242,
        help="Base RNG seed (cycle N uses seed + N; default: 4242).",
    )
    parser.add_argument(
        "--skip-deploy", action="store_true",
        help="Skip CP/NET binary deployment (assume Drive J: staged).",
    )
    parser.add_argument(
        "--deploy-plugins-only", action="store_true",
        help="Deploy only PLUGIN/HELP/WORDCNT/ROT13/BEAUTIFY via CP/NET.",
    )
    parser.add_argument(
        "--deploy-se-only", action="store_true",
        help="Deploy only SE.COM via CP/NET.",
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
    drv = SerialDriver(
        endpoint=args.port_a, baudrate=115200, rtscts=True, timeout=2.0
    )

    baseline_free_kb = []
    report = {
        "suite": "monkey_chaos_soak_hil",
        "duration_target_s": args.duration_seconds,
        "base_seed": args.seed,
        "actions_per_cycle": args.actions_per_cycle,
        "cycles_passed": 0,
        "cycles_failed": 0,
        "total_actions": 0,
        "total_jitter_csi": 0,
        "total_plugin_runs": 0,
        "cycles": [],
        "failures": [],
    }

    print("=" * 72, flush=True)
    print(
        "  RC2014 HIL SOAK: DRUNKEN MONKEY FUZZING & UART JITTER CHAOS",
        flush=True,
    )
    cap = args.max_cycles if args.max_cycles > 0 else "unlimited"
    print(
        f"  Duration Target : {args.duration_seconds}s | Max Cycles : {cap} | "
        f"Base Seed : {args.seed}",
        flush=True,
    )
    print("=" * 72, flush=True)

    try:
        print(
            "[*] Step 1: Powering ON RC2014, cold-booting to Drive J:, and "
            "staging SE.COM + utility plugins...",
            flush=True,
        )
        drv.open()
        ctrl = RC2014Controller(
            serial_driver=drv, pdu_manager=pdu, target_drive="J:"
        )
        if not ctrl.cold_boot(timeout=40.0):
            print("[-] Step 1: Initial cold boot failed.", flush=True)
            return 1

        if not args.skip_deploy:
            if not deploy_assets(
                drv,
                args.port_b,
                plugins_only=args.deploy_plugins_only,
                se_only=args.deploy_se_only,
            ):
                print("[-] Step 1: CP/NET deployment failed.", flush=True)
                return 1
            if not ctrl.cold_boot(timeout=40.0):
                print("[-] Step 1: Post-deploy cold boot failed.", flush=True)
                return 1
            print(
                "[+] Step 1: Deployed binaries & PLUGIN.CFG to J: and "
                "rebooted cleanly.",
                flush=True,
            )
        else:
            print(
                "[+] Step 1: Cold boot complete (--skip-deploy).", flush=True
            )

        soak_start = time.monotonic()
        cycle = 0
        while True:
            cycle += 1
            c_start = time.monotonic()
            c_seed = args.seed + cycle
            rng = random.Random(c_seed)
            use_120x40 = (cycle % 2 == 0)
            c_metrics = {
                "seed": c_seed,
                "geometry": "120x40" if use_120x40 else "80x24",
            }

            ok, detail = step2_splash_and_plugin_mgr_chaos(
                drv, cycle, rng, baseline_free_kb, use_120x40
            )
            if ok:
                ok, detail = step3_boundary_and_modal_storm(drv, cycle, rng)
            if ok:
                ok, detail, m4 = step4_drunken_monkey_chaos_burst(
                    drv, cycle, c_seed, rng, args.actions_per_cycle
                )
                c_metrics.update(m4)
            if ok:
                ok, detail = step5_post_chaos_save_and_xmodem(
                    drv, cycle, c_seed, restore_80x24=use_120x40
                )

            c_dur = round(time.monotonic() - c_start, 2)
            elapsed = time.monotonic() - soak_start
            if ok:
                report["cycles_passed"] += 1
                report["total_actions"] += args.actions_per_cycle
                report["total_jitter_csi"] += c_metrics.get("jitter_csi", 0)
                report["total_plugin_runs"] += c_metrics.get("plugin_runs", 0)
                report["cycles"].append({
                    "cycle": cycle,
                    "status": "PASS",
                    "duration_s": c_dur,
                    **c_metrics,
                })
                print(
                    f"[+] Cycle {cycle} PASSED in {c_dur:.2f}s "
                    f"(seed={c_seed}, geom={c_metrics['geometry']}, "
                    f"elapsed={elapsed:.1f}s / {args.duration_seconds}s)",
                    flush=True,
                )
            else:
                report["cycles_failed"] += 1
                report["cycles"].append({
                    "cycle": cycle,
                    "status": "FAIL",
                    "duration_s": c_dur,
                    "error": detail,
                    **c_metrics,
                })
                report["failures"].append({
                    "cycle": cycle,
                    "seed": c_seed,
                    "elapsed_s": round(elapsed, 2),
                    "error": detail,
                })
                print(
                    f"[-] Cycle {cycle} FAILED in {c_dur:.2f}s: {detail}",
                    flush=True,
                )
                if args.max_cycles in (1, 2):
                    break
                print(
                    "[*] Recovering RC2014 via cold boot for next cycle...",
                    flush=True,
                )
                if not ctrl.cold_boot(timeout=40.0):
                    print(
                        "[-] Recovery cold boot failed; aborting soak.",
                        flush=True,
                    )
                    break

            if args.max_cycles > 0 and cycle >= args.max_cycles:
                break
            if args.duration_seconds > 0 and elapsed >= args.duration_seconds:
                break
            if args.duration_seconds <= 0 and args.max_cycles <= 0:
                break

    finally:
        drv.close()
        if not args.keep_power_on:
            print(
                "[*] Powering OFF APC PDU Outlet 1 (RC2014 CP/M)...",
                flush=True,
            )
            pdu.power_off()

    total_elapsed = time.monotonic() - t_start
    report["elapsed_s"] = round(total_elapsed, 2)
    report["baseline_free_kb"] = (
        baseline_free_kb[0] if baseline_free_kb else None
    )
    if args.report_json:
        os.makedirs(
            os.path.dirname(os.path.abspath(args.report_json)), exist_ok=True
        )
        with open(args.report_json, "w", encoding="utf-8") as fp:
            json.dump(report, fp, indent=2)

    if report["cycles_failed"] > 0 or report["cycles_passed"] == 0:
        print(
            f"[-] Drunken Monkey Chaos Soak finished with "
            f"{report['cycles_failed']} failure(s) across "
            f"{report['cycles_passed']} passed cycle(s) in "
            f"{total_elapsed:.2f}s.",
            flush=True,
        )
        return 1

    print(
        f"[+] All Drunken Monkey Chaos Soak ({report['cycles_passed']}/"
        f"{report['cycles_passed']} cycles, {report['total_actions']} "
        f"actions) tests PASSED in {total_elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
