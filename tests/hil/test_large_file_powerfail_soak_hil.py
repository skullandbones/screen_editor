#!/usr/bin/env python3
"""Physical RC2014 HIL & 1-Hour Soak: Large-File (16-32 KB) & Power-Fail.

Exercises multi-extent CP/M 2.2 large documents (exact 16,384 B 1-extent
and exact 32,768 B 2-extent boundaries), Far RAM bank paging, cross-extent
Search/Replace and Goto Line, ghost-extent-free BDOS Call 34 writes,
deliberate mid-session APC PDU hard power-cut recovery, and Port A
XMODEM-CRC byte-for-byte SHA-256 verification on physical RC2014 silicon
(Drive J:, Port A :7001, Port B :7002, APC PDU Outlet 1):

  Step 1: PDU power-on / cold boot and CP/NET deployment of SE.COM,
          LF16K.ORG (exact 16,384 B), LF32K.ORG (exact 32,768 B), and
          empty LF_CFG.ORG.
  Step 2: Reset cycle fixtures (LF16K.TXT, LF32K.TXT, PLUGIN.CFG) and
          record/verify constant SE.COM Splash Free KB baseline (96 KB).
  Step 3: Open LF16K.TXT (16,384 B / 128 sectors), verify exact line
          count, Ctrl+G bottom / Ctrl+T top, Ctrl+L Goto Line + 3 ms UART
          jitter, cross-file Ctrl+F Search & Ctrl+R Search/Replace round-
          trip under 3 ms jitter, Overwrite Save (Ctrl+S), and clean exit.
  Step 4: Open LF32K.TXT (32,768 B / 256 sectors), verify exact line
          count, Ctrl+G / Ctrl+T, 3 ms jitter PgDn/PgUp, Ctrl+L across the
          16 KB extent boundary, cross-extent Ctrl+F Search & Ctrl+R
          Search/Replace round-trip, Save-As LF32S.TXT (new 2-extent BDOS
          Call 34 write), and Overwrite-Save LF32K.TXT.
  Step 5: With LF32K.TXT open in SE.COM, apply an unsaved dirty edit
          (verifying '*' dirty indicator), then execute a deliberate
          physical APC PDU hard power-cut mid-session! Cold-boot back to
          J>, verify constant Splash Free KB (96 KB), and confirm LF32K.TXT
          re-opens cleanly with zero corruption and without the unsaved
          pre-power-cut edit.
  Step 6: Pull LF16K.TXT (16,384 B), LF32S.TXT (32,768 B), and
          post-power-cut LF32K.TXT (32,768 B) over Port A XMODEM-CRC,
          verifying exact byte lengths (zero ghost extents / null holes)
          and 100% SHA-256 byte fidelity against host fixtures.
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


def generate_large_fixture(
    target_bytes: int,
    mid_line: int,
    mid_token: str,
    tail_token: str,
) -> tuple:
    """Build exact-size ASCII CRLF document with cross-extent tokens."""
    lines = []
    cur_bytes = 0
    line_num = 1

    while cur_bytes + 64 <= target_bytes:
        if line_num == mid_line:
            text = (
                f"Line {line_num:05d}: Extent marker {mid_token} "
                "1234567890\r\n"
            )
        else:
            text = (
                f"Line {line_num:05d}: Data payload buffer test "
                "1234567890\r\n"
            )
        enc = text.encode("ascii")
        lines.append(enc)
        cur_bytes += len(enc)
        line_num += 1

    remaining = target_bytes - cur_bytes
    if remaining > 0:
        prefix = f"Line {line_num:05d}: {tail_token} "
        if remaining >= len(prefix) + 2:
            pad_len = remaining - len(prefix) - 2
            final_str = prefix + ("=" * pad_len) + "\r\n"
        else:
            last_line = lines.pop()
            cur_bytes -= len(last_line)
            remaining = target_bytes - cur_bytes
            prefix = f"Line {line_num - 1:05d}: {tail_token} "
            pad_len = remaining - len(prefix) - 2
            final_str = prefix + ("=" * pad_len) + "\r\n"
        lines.append(final_str.encode("ascii"))

    content = b"".join(lines)
    if len(content) != target_bytes:
        raise ValueError(
            f"Fixture size mismatch: {len(content)} != {target_bytes}"
        )
    return content, len(lines)


def strip_ansi(data: bytes) -> bytes:
    """Strip ANSI CSI escape sequences for plain-text assertions."""
    return ANSI_RE.sub(b"", data)


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.03) -> None:
    """Pace keystrokes to physical Z80 UART without overrunning buffers."""
    for byte in data:
        drv.write(bytes([byte]))
        time.sleep(delay)


def send_jitter_seq(
    drv: SerialDriver, seq: bytes, jitter: float = 0.003
) -> None:
    """Transmit multi-byte ANSI CSI sequence with 3 ms inter-byte jitter."""
    for byte in seq:
        drv.write(bytes([byte]))
        time.sleep(jitter)


def read_plain_until(
    drv: SerialDriver, marker: bytes, timeout: float = 30.0
) -> tuple:
    """Read Port A until ANSI-stripped marker appears or timeout expires."""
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
    drv: SerialDriver, cmd: str, timeout: float = 35.0
) -> tuple:
    """Execute a CP/M CCP command on Drive J: and wait for J> prompt."""
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.02)
    _, plain, ok = read_plain_until(drv, b"J>", timeout=timeout)
    return plain, ok


def parse_free_kb(plain: bytes):
    """Extract last Free: <N> KB reading from plain screen output."""
    matches = FREE_KB_RE.findall(plain)
    return int(matches[-1]) if matches else None


def do_replace_single(
    drv: SerialDriver,
    find_str: bytes,
    rep_str: bytes,
    jitter_test: bool = True,
) -> tuple:
    """Execute Ctrl+R Find -> Replace -> Confirm ('y') -> Dismiss."""
    drv.drain(0.15)
    drv.write(b"\x12")  # Ctrl+R
    _, p_f, ok_f = read_plain_until(drv, b"Find:", timeout=20.0)
    if not ok_f:
        return False, f"Ctrl+R Find prompt missing. Buffer: {repr(p_f[-250:])}"
    if jitter_test:
        send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
        time.sleep(0.12)
    send_slow(drv, find_str + b"\r", delay=0.025)
    _, p_r, ok_r = read_plain_until(drv, b"Replace with:", timeout=35.0)
    if not ok_r:
        return False, (
            f"Replace with: prompt missing for {find_str!r}. "
            f"Buffer: {repr(p_r[-300:])}"
        )
    if jitter_test:
        send_jitter_seq(drv, b"\x1b[B", jitter=0.003)
        time.sleep(0.12)
    send_slow(drv, rep_str + b"\r", delay=0.025)
    _, p_c, ok_c = read_plain_until(
        drv, b"Replace this occurrence?", timeout=25.0
    )
    if not ok_c:
        return False, (
            f"Replace confirm missing. Buffer: {repr(p_c[-300:])}"
        )
    if jitter_test:
        send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
        time.sleep(0.15)
    drv.drain(0.1)
    drv.write(b"y")
    _, p_d, ok_d = read_plain_until(
        drv, b"Press any key to continue", timeout=35.0
    )
    if not ok_d:
        return False, (
            f"Replace completion popup missing. Buffer: {repr(p_d[-300:])}"
        )
    drv.drain(0.12)
    if jitter_test:
        send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    else:
        drv.write(b" ")
    _, p_ed, ok_ed = read_plain_until(drv, b"^K: Editor keys", timeout=20.0)
    if not ok_ed:
        return False, (
            f"Editor did not resume after replace. "
            f"Buffer: {repr(p_ed[-300:])}"
        )
    return True, p_ed


def verify_xmodem_exact(
    drv: SerialDriver,
    cpm_name: str,
    expected_bytes: bytes,
    expected_sha: str,
) -> tuple:
    """Pull file over Port A XMODEM-CRC and verify exact size & SHA-256."""
    deployer = XModemDeployer(
        serial_driver=drv, target_drive="J:", xm_drive="A:"
    )
    with tempfile.TemporaryDirectory(prefix="hil_lf_xm_") as xtmp:
        dest = os.path.join(xtmp, cpm_name)
        if not receive_file_xmodem(deployer, cpm_name, dest):
            return False, f"XMODEM pull of {cpm_name} failed."
        with open(dest, "rb") as fp:
            raw = fp.read()
        if len(raw) != len(expected_bytes):
            return False, (
                f"{cpm_name} size mismatch (ghost extent?): "
                f"got {len(raw)} B vs expected {len(expected_bytes)} B"
            )
        actual_sha = hashlib.sha256(raw).hexdigest()
        if actual_sha != expected_sha:
            # Pinpoint first differing byte offset for diagnostics
            diff_off = next(
                (i for i, (a, b) in enumerate(zip(raw, expected_bytes))
                 if a != b),
                -1,
            )
            return False, (
                f"{cpm_name} SHA-256 mismatch at byte {diff_off}: "
                f"{actual_sha[:12]} vs {expected_sha[:12]}"
            )
    return True, expected_sha


def run_single_cycle(
    drv: SerialDriver,
    ctrl: RC2014Controller,
    cycle: int,
    f16_bytes: bytes,
    f16_lines: int,
    f16_sha: str,
    f32_bytes: bytes,
    f32_lines: int,
    f32_sha: str,
    baseline_free_kb: list,
) -> tuple:
    """Execute one complete 6-step large-file & power-fail soak cycle."""
    tag = f"[Cycle {cycle}]"

    # ------------------------------------------------------------------
    # Step 2: Reset working fixtures & verify baseline Free KB
    # ------------------------------------------------------------------
    print(
        f"[*] Step 2: {tag} Resetting 16 KB / 32 KB working fixtures & "
        "verifying SE.COM Splash Free KB...",
        flush=True,
    )
    for cmd in (
        "ERA LF16K.TXT",
        "ERA LF32K.TXT",
        "ERA LF32S.TXT",
        "ERA PLUGIN.CFG",
        "A:PIP J:LF16K.TXT=J:LF16K.ORG",
        "A:PIP J:LF32K.TXT=J:LF32K.ORG",
    ):
        plain, ok = send_cpm_cmd(drv, cmd, timeout=45.0)
        if not ok:
            return False, (
                f"Step 2: '{cmd}' timed out. Buffer: {repr(plain[-250:])}"
            )

    drv.drain(0.2)
    send_slow(drv, b"SE\r", delay=0.025)
    _, p_sp, ok_sp = read_plain_until(drv, b"for about", timeout=35.0)
    if not ok_sp:
        return False, (
            f"Step 2: SE.COM splash not reached. Buffer: {repr(p_sp[-300:])}"
        )
    free_kb = parse_free_kb(p_sp)
    if free_kb is None:
        return False, (
            f"Step 2: Free KB missing on splash. Buffer: {repr(p_sp[-300:])}"
        )
    if not baseline_free_kb:
        baseline_free_kb.append(free_kb)
    elif free_kb != baseline_free_kb[0]:
        return False, (
            f"Step 2: Splash Free KB drift: {free_kb} vs {baseline_free_kb[0]}"
        )
    drv.drain(0.15)
    drv.write(b"q")
    _, p_q0, ok_q0 = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok_q0:
        return False, (
            f"Step 2: Quit splash to J> failed. Buffer: {repr(p_q0[-250:])}"
        )
    print(
        f"[+] Step 2: {tag} Fixtures staged & Splash Free: "
        f"{baseline_free_kb[0]} KB verified.",
        flush=True,
    )

    # ------------------------------------------------------------------
    # Step 3: 16 KB Exact-Extent Load, Goto/Search/Replace & Overwrite
    # ------------------------------------------------------------------
    print(
        f"[*] Step 3: {tag} Testing LF16K.TXT (16,384 B / {f16_lines} lines) "
        "load, Ctrl+G/T/L/F/R, & Overwrite Save...",
        flush=True,
    )
    exp_16_top = f"1/{f16_lines}".encode("ascii")
    exp_16_bot = f"{f16_lines}/{f16_lines}".encode("ascii")
    drv.drain(0.15)
    send_slow(drv, b"SE LF16K.TXT\r", delay=0.025)
    _, p_l16, ok_l16 = read_plain_until(drv, exp_16_top, timeout=65.0)
    if not ok_l16:
        return False, (
            f"Step 3: Failed loading LF16K.TXT (expected {exp_16_top!r}). "
            f"Buffer: {repr(p_l16[-300:])}"
        )

    # Ctrl+G (bottom) -> Ctrl+T (top) -> Ctrl+L (Goto 170 with 3 ms jitter)
    drv.drain(0.15)
    drv.write(b"\x07")
    _, p_b16, ok_b16 = read_plain_until(drv, exp_16_bot, timeout=25.0)
    if not ok_b16:
        return False, (
            f"Step 3: LF16K Ctrl+G bottom failed. Buffer: {repr(p_b16[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"\x14")
    _, p_t16, ok_t16 = read_plain_until(drv, exp_16_top, timeout=25.0)
    if not ok_t16:
        return False, (
            f"Step 3: LF16K Ctrl+T top failed. Buffer: {repr(p_t16[-250:])}"
        )

    drv.drain(0.15)
    drv.write(b"\x0c")  # Ctrl+L Goto Line
    _, p_gl, ok_gl = read_plain_until(
        drv, b"Enter line number to jump to", timeout=20.0
    )
    if not ok_gl:
        return False, (
            f"Step 3: Goto Line modal missing. Buffer: {repr(p_gl[-250:])}"
        )
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    time.sleep(0.12)
    send_slow(drv, b"170\r", delay=0.025)
    exp_16_170 = f"170/{f16_lines}".encode("ascii")
    _, p_170, ok_170 = read_plain_until(drv, exp_16_170, timeout=25.0)
    if not ok_170:
        return False, (
            f"Step 3: Goto Line 170 failed. Buffer: {repr(p_170[-250:])}"
        )

    # Ctrl+F cross-file Search to tail token, then Ctrl+T -> Ctrl+R round-trip
    drv.drain(0.15)
    drv.write(b"\x06")
    _, p_fn, ok_fn = read_plain_until(drv, b"Find:", timeout=20.0)
    if not ok_fn:
        return False, (
            f"Step 3: Find prompt missing. Buffer: {repr(p_fn[-250:])}"
        )
    send_slow(drv, b"TOK16_END\r", delay=0.025)
    _, p_fhit, ok_fhit = read_plain_until(drv, b"TOK16_END", timeout=35.0)
    if not ok_fhit:
        return False, (
            f"Step 3: Find TOK16_END failed. Buffer: {repr(p_fhit[-300:])}"
        )

    drv.drain(0.15)
    drv.write(b"\x14")
    read_plain_until(drv, exp_16_top, timeout=20.0)

    ok_r1, res_r1 = do_replace_single(
        drv, b"TOK16_MID", b"REP16_MID", jitter_test=True
    )
    if not ok_r1 or b"LF16K.TXT*" not in res_r1:
        return False, f"Step 3: Replace TOK16_MID -> REP16_MID failed: {res_r1}"

    drv.drain(0.15)
    drv.write(b"\x14")
    read_plain_until(drv, exp_16_top, timeout=20.0)
    ok_r2, res_r2 = do_replace_single(
        drv, b"REP16_MID", b"TOK16_MID", jitter_test=False
    )
    if not ok_r2:
        return False, f"Step 3: Reverse replace failed: {res_r2}"

    # Overwrite Save LF16K.TXT via Ctrl+S -> Enter -> 'y' -> clean Ctrl+Q
    drv.drain(0.15)
    drv.write(b"\x13")
    _, p_sv16, ok_sv16 = read_plain_until(drv, b"SAVE FILE", timeout=20.0)
    if not ok_sv16:
        return False, (
            f"Step 3: Save dialog missing. Buffer: {repr(p_sv16[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"\r")
    _, p_ow16, ok_ow16 = read_plain_until(drv, b"Overwrite?", timeout=20.0)
    if not ok_ow16:
        return False, (
            f"Step 3: Overwrite? prompt missing. Buffer: {repr(p_ow16[-250:])}"
        )
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    time.sleep(0.12)
    drv.drain(0.1)
    drv.write(b"y")
    _, p_sd16, ok_sd16 = read_plain_until(
        drv, b"^K: Editor keys", timeout=65.0
    )
    if not ok_sd16 or b"LF16K.TXT*" in p_sd16:
        return False, (
            f"Step 3: LF16K.TXT overwrite save failed. "
            f"Buffer: {repr(p_sd16[-300:])}"
        )
    drv.drain(0.15)
    drv.write(b"\x11")
    _, p_ex16, ok_ex16 = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok_ex16:
        return False, (
            f"Step 3: Clean exit from LF16K.TXT failed. "
            f"Buffer: {repr(p_ex16[-250:])}"
        )
    print(
        f"[+] Step 3: {tag} LF16K.TXT (16,384 B) load, Ctrl+G/T/L/F/R, & "
        "overwrite save passed.",
        flush=True,
    )

    # ------------------------------------------------------------------
    # Step 4: 32 KB Exact-2-Extent Load, Cross-Extent Search/Replace,
    #         Save-As LF32S.TXT, & Overwrite-Save LF32K.TXT
    # ------------------------------------------------------------------
    print(
        f"[*] Step 4: {tag} Testing LF32K.TXT (32,768 B / {f32_lines} lines) "
        "cross-extent nav, Search/Replace, Save-As, & Overwrite...",
        flush=True,
    )
    exp_32_top = f"1/{f32_lines}".encode("ascii")
    exp_32_bot = f"{f32_lines}/{f32_lines}".encode("ascii")
    drv.drain(0.15)
    send_slow(drv, b"SE LF32K.TXT\r", delay=0.025)
    _, p_l32, ok_l32 = read_plain_until(drv, exp_32_top, timeout=90.0)
    if not ok_l32:
        return False, (
            f"Step 4: Failed loading LF32K.TXT (expected {exp_32_top!r}). "
            f"Buffer: {repr(p_l32[-300:])}"
        )

    # Ctrl+G -> Ctrl+T -> 3 ms jitter PgDn x3 / PgUp x3 -> Ctrl+L 340
    drv.drain(0.15)
    drv.write(b"\x07")
    _, p_b32, ok_b32 = read_plain_until(drv, exp_32_bot, timeout=30.0)
    if not ok_b32:
        return False, (
            f"Step 4: LF32K Ctrl+G bottom failed. Buffer: {repr(p_b32[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"\x14")
    _, p_t32, ok_t32 = read_plain_until(drv, exp_32_top, timeout=30.0)
    if not ok_t32:
        return False, (
            f"Step 4: LF32K Ctrl+T top failed. Buffer: {repr(p_t32[-250:])}"
        )

    for seq in (b"\x1b[6~", b"\x1b[6~", b"\x1b[6~", b"\x1b[5~", b"\x1b[5~",
                b"\x1b[5~"):
        drv.drain(0.08)
        send_jitter_seq(drv, seq, jitter=0.003)
        time.sleep(0.25)
    drv.drain(0.2)

    drv.write(b"\x0c")
    read_plain_until(drv, b"Enter line number to jump to", timeout=20.0)
    send_slow(drv, b"340\r", delay=0.025)
    exp_32_340 = f"340/{f32_lines}".encode("ascii")
    _, p_340, ok_340 = read_plain_until(drv, exp_32_340, timeout=30.0)
    if not ok_340:
        return False, (
            f"Step 4: LF32K Goto Line 340 failed. Buffer: {repr(p_340[-250:])}"
        )

    # Cross-extent Search to tail token, then Ctrl+T -> Ctrl+R round-trip
    drv.drain(0.15)
    drv.write(b"\x06")
    read_plain_until(drv, b"Find:", timeout=20.0)
    send_slow(drv, b"TOK32_END\r", delay=0.025)
    _, p_f32, ok_f32 = read_plain_until(drv, b"TOK32_END", timeout=45.0)
    if not ok_f32:
        return False, (
            f"Step 4: Cross-extent Find TOK32_END failed. "
            f"Buffer: {repr(p_f32[-300:])}"
        )

    drv.drain(0.15)
    drv.write(b"\x14")
    read_plain_until(drv, exp_32_top, timeout=25.0)
    ok_r3, res_r3 = do_replace_single(
        drv, b"TOK32_MID", b"REP32_MID", jitter_test=True
    )
    if not ok_r3 or b"LF32K.TXT*" not in res_r3:
        return False, f"Step 4: Cross-extent Replace failed: {res_r3}"

    drv.drain(0.15)
    drv.write(b"\x14")
    read_plain_until(drv, exp_32_top, timeout=25.0)
    ok_r4, res_r4 = do_replace_single(
        drv, b"REP32_MID", b"TOK32_MID", jitter_test=False
    )
    if not ok_r4:
        return False, f"Step 4: Cross-extent reverse replace failed: {res_r4}"

    # Save-As brand new 2-extent file LF32S.TXT (BDOS Call 34 random write)
    drv.drain(0.15)
    drv.write(b"\x13")
    read_plain_until(drv, b"SAVE FILE", timeout=20.0)
    send_slow(drv, b"\x08" * 20 + b"LF32S.TXT\r", delay=0.025)
    _, p_s32, ok_s32 = read_plain_until(drv, b"^K: Editor keys", timeout=90.0)
    if not ok_s32 or b"LF32S.TXT" not in p_s32 or b"LF32S.TXT*" in p_s32:
        return False, (
            f"Step 4: Save-As LF32S.TXT failed. Buffer: {repr(p_s32[-300:])}"
        )

    # Overwrite-Save LF32K.TXT too before power-fail test
    drv.drain(0.15)
    drv.write(b"\x13")
    read_plain_until(drv, b"SAVE FILE", timeout=20.0)
    send_slow(drv, b"\x08" * 20 + b"LF32K.TXT\r", delay=0.025)
    _, p_ow32, ok_ow32 = read_plain_until(drv, b"Overwrite?", timeout=20.0)
    if not ok_ow32:
        return False, (
            f"Step 4: Overwrite? for LF32K.TXT missing. "
            f"Buffer: {repr(p_ow32[-250:])}"
        )
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    time.sleep(0.12)
    drv.drain(0.1)
    drv.write(b"y")
    _, p_sd32, ok_sd32 = read_plain_until(
        drv, b"^K: Editor keys", timeout=90.0
    )
    if not ok_sd32 or b"LF32K.TXT*" in p_sd32:
        return False, (
            f"Step 4: Overwrite-Save LF32K.TXT failed. "
            f"Buffer: {repr(p_sd32[-300:])}"
        )
    print(
        f"[+] Step 4: {tag} LF32K.TXT (32,768 B) cross-extent nav, "
        "Search/Replace, Save-As LF32S.TXT, & Overwrite passed.",
        flush=True,
    )

    # ------------------------------------------------------------------
    # Step 5: Unsaved Dirty Edit + Physical APC PDU Hard Power-Cut
    # ------------------------------------------------------------------
    print(
        f"[*] Step 5: {tag} Applying unsaved dirty edit & triggering real "
        "APC PDU hard power-cut recovery...",
        flush=True,
    )
    drv.drain(0.15)
    send_slow(drv, b"UNSAVED_POWERCUT_MARKER ", delay=0.025)
    _, p_dty, ok_dty = read_plain_until(drv, b"LF32K.TXT*", timeout=15.0)
    if not ok_dty:
        return False, (
            f"Step 5: Dirty marker 'LF32K.TXT*' did not appear before "
            f"power-cut. Buffer: {repr(p_dty[-250:])}"
        )

    # Deliberate physical APC PDU hard power-cycle while SE.COM is dirty!
    if not ctrl.cold_boot(timeout=45.0):
        return False, "Step 5: Post-power-cut cold boot to Drive J: failed."

    # Verify clean Splash Free KB & clean LF32K.TXT reload without dirty text
    drv.drain(0.2)
    send_slow(drv, b"SE\r", delay=0.025)
    _, p_sp2, ok_sp2 = read_plain_until(drv, b"for about", timeout=35.0)
    if not ok_sp2 or parse_free_kb(p_sp2) != baseline_free_kb[0]:
        return False, (
            f"Step 5: Post-power-cut Splash Free KB mismatch "
            f"({parse_free_kb(p_sp2)} vs {baseline_free_kb[0]}). "
            f"Buffer: {repr(p_sp2[-300:])}"
        )
    drv.drain(0.15)
    drv.write(b"q")
    read_plain_until(drv, b"J>", timeout=20.0)

    drv.drain(0.15)
    send_slow(drv, b"SE LF32K.TXT\r", delay=0.025)
    _, p_rec, ok_rec = read_plain_until(drv, exp_32_top, timeout=90.0)
    if not ok_rec or b"UNSAVED_POWERCUT_MARKER" in p_rec:
        return False, (
            f"Step 5: Post-power-cut LF32K.TXT recovery invalid. "
            f"Buffer: {repr(p_rec[-350:])}"
        )
    drv.drain(0.15)
    drv.write(b"\x11")
    _, p_exr, ok_exr = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok_exr:
        return False, (
            f"Step 5: Clean exit after recovery failed. "
            f"Buffer: {repr(p_exr[-250:])}"
        )
    print(
        f"[+] Step 5: {tag} Mid-session APC PDU hard power-cut recovery "
        f"passed (Free: {baseline_free_kb[0]} KB, LF32K.TXT intact).",
        flush=True,
    )

    # ------------------------------------------------------------------
    # Step 6: Port A XMODEM-CRC Exact-Size & SHA-256 Fidelity Audit
    # ------------------------------------------------------------------
    print(
        f"[*] Step 6: {tag} Pulling LF16K.TXT, LF32S.TXT, & post-powercut "
        "LF32K.TXT via Port A XMODEM-CRC...",
        flush=True,
    )
    for fname, exp_b, exp_h in (
        ("LF16K.TXT", f16_bytes, f16_sha),
        ("LF32S.TXT", f32_bytes, f32_sha),
        ("LF32K.TXT", f32_bytes, f32_sha),
    ):
        ok_x, detail_x = verify_xmodem_exact(drv, fname, exp_b, exp_h)
        if not ok_x:
            return False, f"Step 6: {detail_x}"

    print(
        f"[+] Step 6: {tag} 100% byte fidelity verified (LF16K={len(f16_bytes)}"
        f"B {f16_sha[:10]}..., LF32S/LF32K={len(f32_bytes)}B "
        f"{f32_sha[:10]}..., 0 ghost extents).",
        flush=True,
    )
    return True, "OK"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL 1-Hour Soak: Large-File (16-32K) & Power-Fail."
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
        "--deploy-se-only", action="store_true",
        help="Deploy only SE.COM to Drive J:.",
    )
    parser.add_argument(
        "--keep-power-on", action="store_true",
        help="Leave APC PDU Outlet 1 powered ON after completion.",
    )
    parser.add_argument(
        "--report-json", default="",
        help="Optional path to write structured JSON soak report.",
    )
    args = parser.parse_args()

    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    if not os.path.isfile(se_bin):
        print(f"[-] Step 1: Missing binary: {se_bin}", flush=True)
        return 1

    f16_bytes, f16_lines = generate_large_fixture(
        16384, mid_line=170, mid_token="TOK16_MID", tail_token="TOK16_END"
    )
    f32_bytes, f32_lines = generate_large_fixture(
        32768, mid_line=340, mid_token="TOK32_MID", tail_token="TOK32_END"
    )
    f16_sha = hashlib.sha256(f16_bytes).hexdigest()
    f32_sha = hashlib.sha256(f32_bytes).hexdigest()

    t_start = time.monotonic()
    pdu = PDUManager()
    drv_a = SerialDriver(
        endpoint=args.port_a, baudrate=115200, rtscts=True, timeout=2.0
    )

    baseline_free_kb = []
    report = {
        "suite": "large_file_powerfail_soak_hil",
        "duration_target_s": args.duration_seconds,
        "f16_bytes": len(f16_bytes),
        "f16_lines": f16_lines,
        "f16_sha256": f16_sha,
        "f32_bytes": len(f32_bytes),
        "f32_lines": f32_lines,
        "f32_sha256": f32_sha,
        "cycles_passed": 0,
        "cycles_failed": 0,
        "cycles": [],
        "failures": [],
    }

    print("=" * 72, flush=True)
    print(
        "  RC2014 HIL SOAK: SE.COM LARGE-FILE (16-32 KB) & POWER-FAIL RECOVERY",
        flush=True,
    )
    cap = args.max_cycles if args.max_cycles > 0 else "unlimited"
    print(f"  Duration Target : {args.duration_seconds}s | Max Cycles : {cap}",
          flush=True)
    print(
        f"  Fixtures        : LF16K ({len(f16_bytes)}B / {f16_lines}L) | "
        f"LF32K ({len(f32_bytes)}B / {f32_lines}L)",
        flush=True,
    )
    print("=" * 72, flush=True)

    try:
        print(
            "[*] Step 1: Powering ON RC2014, cold-booting to Drive J:, and "
            "staging SE.COM + 16 KB / 32 KB fixtures...",
            flush=True,
        )
        drv_a.open()
        ctrl = RC2014Controller(drv_a, pdu_manager=pdu, target_drive="J:")
        if not ctrl.cold_boot(timeout=40.0):
            print("[-] Step 1: Initial cold boot failed.", flush=True)
            return 1

        if not args.skip_deploy:
            with tempfile.TemporaryDirectory(prefix="hil_lf_stg_") as tmp:
                f16_p = os.path.join(tmp, "LF16K.ORG")
                with open(f16_p, "wb") as fp:
                    fp.write(f16_bytes)
                f32_p = os.path.join(tmp, "LF32K.ORG")
                with open(f32_p, "wb") as fp:
                    fp.write(f32_bytes)
                if args.deploy_se_only:
                    payload = [(se_bin, "SE.COM")]
                else:
                    payload = [
                        (se_bin, "SE.COM"),
                        (f16_p, "LF16K.ORG"),
                        (f32_p, "LF32K.ORG"),
                    ]

                deployer = CpnetDeployer(
                    console_driver=drv_a,
                    aux_endpoint=args.port_b,
                    aux_baudrate=115200,
                    target_drive="J:",
                    virtual_drive="K:",
                    cpnet_drive="A:",
                )
                if not deployer.deploy_files(
                    payload, verify=True, unmount_after=True
                ):
                    print(
                        "[-] Step 1: CP/NET deployment to J: failed.",
                        flush=True,
                    )
                    return 1
            if not ctrl.cold_boot(timeout=40.0):
                print("[-] Step 1: Post-deploy cold boot failed.", flush=True)
                return 1
            print(
                f"[+] Step 1: Deployed {len(payload)} asset(s) to J: and "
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
            ok, detail = run_single_cycle(
                drv_a,
                ctrl,
                cycle,
                f16_bytes,
                f16_lines,
                f16_sha,
                f32_bytes,
                f32_lines,
                f32_sha,
                baseline_free_kb,
            )
            c_dur = time.monotonic() - c_start
            elapsed = time.monotonic() - soak_start
            if ok:
                report["cycles_passed"] += 1
                report["cycles"].append({
                    "cycle": cycle,
                    "status": "PASS",
                    "duration_s": round(c_dur, 2),
                })
                print(
                    f"[+] Cycle {cycle} PASSED in {c_dur:.2f}s "
                    f"(elapsed={elapsed:.1f}s / {args.duration_seconds}s)",
                    flush=True,
                )
            else:
                report["cycles_failed"] += 1
                report["cycles"].append({
                    "cycle": cycle,
                    "status": "FAIL",
                    "duration_s": round(c_dur, 2),
                    "error": detail,
                })
                report["failures"].append({
                    "cycle": cycle,
                    "elapsed_s": round(elapsed, 2),
                    "error": detail,
                })
                print(
                    f"[-] Cycle {cycle} FAILED in {c_dur:.2f}s: {detail}",
                    flush=True,
                )
                if args.max_cycles == 1:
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
        drv_a.close()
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
            f"[-] Large-File & Power-Fail Soak finished with "
            f"{report['cycles_failed']} failure(s) across "
            f"{report['cycles_passed']} passed cycle(s) in "
            f"{total_elapsed:.2f}s.",
            flush=True,
        )
        return 1

    print(
        f"[+] All Large-File & Power-Fail Soak ({report['cycles_passed']}/"
        f"{report['cycles_passed']} cycles) tests PASSED in "
        f"{total_elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
