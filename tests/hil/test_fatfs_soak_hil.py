#!/usr/bin/env python3
"""Physical RC2014 HIL & 1-Hour Soak: FATFS.PRL 32 KB VFS & Plugin Lifecycle.

Exercises FATFS.PRL (32 KB Far RAM), FATTEST.COM, and SE.COM U<n>: VFS hooks
on physical RC2014 Z80/Z180 silicon (Drive J:, Port A :7001, Port B :7002,
APC PDU Outlet 1):

  Step 1: PDU power-on / cold boot and CP/NET deployment of SE.COM,
          PLUGIN.PRL, FATFS.PRL, FILEMGR.PRL, FATTEST.COM, FATCFG.ORG,
          and FATSRC.ORG.
  Step 2: Reset cycle fixtures and run native FATTEST.COM HBIOS disk probes
          on physical units: Unit 3 (IDE1: NO MEDIA) and Unit 4 (SD0: NO
          MEDIA) must report FR_NOT_READY without silently hijacking Unit 2;
          Unit 2 (IDE0: CF) runs full FAT16/FAT32 CRUD inside /HILSOAK when
          a FAT partition is present or validates graceful FR_NO_FILESYSTEM,
          then saves UNIT=2 to FATFS.CFG.
  Step 3: Launch SE.COM without FATFS.PRL, verify missing-plugin guards
          ('requires FATFS.PRL') in Open and Save dialogs, record constant
          Splash Free KB baseline, and dynamically load FATFS.PRL (32 KB
          Far RAM) via Plugin Manager.
  Step 4: Stress FATFS.PRL Config and About modals under 3 ms inter-byte
          UART jitter (Up/Down/PgDn) in both 80x24 and 120x40 modes,
          verifying zero modal aborts, zero CSI tail leakage into SE.COM
          Plugin Manager, unit 0..7 selection, and centered 120x40 bounds.
  Step 5: Verify SE.COM U3:/U4:/U2: VFS hooks (plus live U2:/HILSOAK/
          open-edit-save-filter when FAT volume is present) and clean CP/M
          J0: recovery; perform concurrent 32 KB Far RAM bank swap with
          FILEMGR.PRL, RES/DYN toggle, unload/reload cycle, constant Free
          KB check, and clean exit to J>.
  Step 6: Verify FATFS.CFG persistence at J> and Port A XMODEM-CRC
          deterministic SHA-256 verification.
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
CUP_RE = re.compile(rb"\x1b\[(\d+);(\d+)H")
FREE_KB_RE = re.compile(rb"Free:\s*(\d+)\s*KB")

FATSRC_TXT = (
    "FATFS HIL SOAK FIXTURE LINE 1\r\n"
    "RC2014 HBIOS UNIT PROBE LINE 2\r\n"
    "DETERMINISTIC CHECKSUM LINE 3\r\n"
)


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
    drv: SerialDriver, marker: bytes, timeout: float = 25.0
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


def read_plain_until_any(
    drv: SerialDriver, markers: list, timeout: float = 35.0
) -> tuple:
    """Read Port A until any ANSI-stripped marker appears or timeout."""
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


def send_cpm_cmd(
    drv: SerialDriver, cmd: str, timeout: float = 25.0
) -> tuple:
    """Execute a CP/M CCP command on Drive J: and wait for J> prompt."""
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.02)
    _, plain, ok = read_plain_until(drv, b"J>", timeout=timeout)
    return plain, ok


def send_fat_cmd(
    drv: SerialDriver, cmd: str, prompt_marker: bytes, timeout: float = 25.0
) -> tuple:
    """Execute a command inside FATTEST.COM interactive shell."""
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.025)
    _, plain, ok = read_plain_until(drv, prompt_marker, timeout=timeout)
    return plain, ok


def check_centered_120x40(
    raw: bytes, min_row: int, min_col: int
) -> tuple:
    """Verify CUP coordinates reflect centered 120x40 modal positioning."""
    coords = [(int(r), int(c)) for r, c in CUP_RE.findall(raw)]
    if not coords:
        return False, "no CUP coordinates captured"
    max_r = max(r for r, _ in coords)
    max_c = max(c for _, c in coords)
    if max_r < min_row or max_c < min_col:
        return False, (
            f"max CUP ({max_r},{max_c}) below 120x40 threshold "
            f"({min_row},{min_col})"
        )
    return True, f"max CUP=({max_r},{max_c})"


def reset_cycle_fixtures(drv: SerialDriver) -> tuple:
    """Restore clean PLUGIN.CFG and FATSRC.TXT on Drive J: for each cycle."""
    for cmd in (
        "ERA PLUGIN.CFG",
        "ERA FATFS.CFG",
        "ERA FATSRC.TXT",
        "ERA FATOUT.TXT",
        "A:PIP J:PLUGIN.CFG=J:FATCFG.ORG",
        "A:PIP J:FATSRC.TXT=J:FATSRC.ORG",
    ):
        plain, ok = send_cpm_cmd(drv, cmd, timeout=25.0)
        if not ok:
            return False, (
                f"Step 2: CP/M fixture command '{cmd}' timed out. "
                f"Buffer: {repr(plain[-250:])}"
            )
    return True, "OK"


def probe_nomedia_unit(drv: SerialDriver, unit: int) -> tuple:
    """Run FATTEST <unit> on unpopulated HBIOS unit and verify FR_NOT_READY."""
    drv.drain(0.15)
    send_slow(drv, f"FATTEST {unit}\r".encode("ascii"), delay=0.025)
    expected_prompt = f"FAT[{unit}:/]>".encode("ascii")
    _, plain, hit = read_plain_until_any(
        drv,
        [expected_prompt, b"FAT[2:/]>", b"FAT[0:/]>", b"J>"],
        timeout=30.0,
    )
    if hit == b"J>":
        return False, (
            f"FATTEST {unit} exited unexpectedly. "
            f"Buffer: {repr(plain[-300:])}"
        )
    if hit is None:
        return False, (
            f"FATTEST {unit} timed out awaiting shell prompt. "
            f"Buffer: {repr(plain[-300:])}"
        )

    # Quit interactive shell cleanly before returning any error status
    drv.drain(0.15)
    send_slow(drv, b"QUIT\r", delay=0.025)
    _, p_quit, ok_q = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok_q:
        return False, (
            f"FATTEST {unit} QUIT failed to return to J>. "
            f"Buffer: {repr(p_quit[-250:])}"
        )

    if b"Successfully mounted" in plain:
        return False, (
            f"FATTEST {unit} silently hijacked another unit and mounted! "
            f"Buffer: {repr(plain[-350:])}"
        )
    if hit != expected_prompt:
        return False, (
            f"FATTEST {unit} active unit mutated to {hit!r} "
            f"(expected {expected_prompt!r}). Buffer: {repr(plain[-350:])}"
        )
    if b"FR_NOT_READY" not in plain:
        return False, (
            f"FATTEST {unit} did not report FR_NOT_READY. "
            f"Buffer: {repr(plain[-350:])}"
        )
    return True, "OK"


def probe_unit2_fattest(drv: SerialDriver) -> tuple:
    """Probe physical Unit 2 (IDE0: CF) via FATTEST.COM; run CRUD if FAT."""
    drv.drain(0.15)
    send_slow(drv, b"FATTEST 2\r", delay=0.025)
    _, plain, ok = read_plain_until(drv, b"FAT[2:/]>", timeout=35.0)
    if not ok:
        return False, False, (
            f"Step 2: FATTEST 2 did not reach FAT[2:/]> prompt. "
            f"Buffer: {repr(plain[-350:])}"
        )

    has_fat = b"Successfully mounted FAT volume on RomWBW Unit 2!" in plain
    if has_fat:
        # Pre-clean leftover /HILSOAK from any prior interrupted run
        send_fat_cmd(drv, "DEL /HILSOAK/SOAKIN.TXT", b"FAT[2:/]>", timeout=15.0)
        send_fat_cmd(drv, "DEL /HILSOAK/SOAKWR.TXT", b"FAT[2:/]>", timeout=15.0)
        send_fat_cmd(drv, "RMDIR HILSOAK", b"FAT[2:/]>", timeout=15.0)
        ops = [
            ("INFO", b"FAT[2:/]>", b"Filesystem Type"),
            ("DIR", b"FAT[2:/]>", b"Total entries:"),
            ("MKDIR HILSOAK", b"FAT[2:/]>", b"created successfully"),
            ("CD HILSOAK", b"HILSOAK]>", b"HILSOAK"),
            ("PWD", b"HILSOAK]>", b"HILSOAK"),
            ("PUT FATSRC.TXT SOAKIN.TXT", b"HILSOAK]>", b"bytes to FAT"),
            ("TYPE SOAKIN.TXT", b"HILSOAK]>", b"FATFS HIL SOAK FIXTURE"),
            (
                "WRITE SOAKWR.TXT FATFS_HIL_WRITE_OK",
                b"HILSOAK]>",
                b"VERIFICATION PASSED",
            ),
            ("GET SOAKWR.TXT FATOUT.TXT", b"HILSOAK]>", b"bytes to CP/M"),
            ("DEL SOAKIN.TXT", b"HILSOAK]>", b"deleted successfully"),
            ("DEL SOAKWR.TXT", b"HILSOAK]>", b"deleted successfully"),
            ("CD ..", b"FAT[2:/]>", b"/"),
            ("RMDIR HILSOAK", b"FAT[2:/]>", b"removed successfully"),
            ("SAVE 2", b"FAT[2:/]>", b"Configuration saved to FATFS.CFG"),
        ]
        for cmd, prompt_mk, expect_mk in ops:
            out, ok_c = send_fat_cmd(drv, cmd, prompt_mk, timeout=30.0)
            if not ok_c or expect_mk not in out:
                send_slow(drv, b"QUIT\r", delay=0.025)
                read_plain_until(drv, b"J>", timeout=15.0)
                return False, has_fat, (
                    f"Step 2: FATTEST '{cmd}' failed (expected "
                    f"{expect_mk!r}). Buffer: {repr(out[-300:])}"
                )
    else:
        if b"FR_NO_FILESYSTEM" not in plain:
            send_slow(drv, b"QUIT\r", delay=0.025)
            read_plain_until(drv, b"J>", timeout=15.0)
            return False, False, (
                "Step 2: FATTEST 2 neither mounted FAT nor reported "
                f"FR_NO_FILESYSTEM. Buffer: {repr(plain[-350:])}"
            )
        out, ok_s = send_fat_cmd(drv, "SAVE 2", b"FAT[2:/]>", timeout=20.0)
        if not ok_s or b"Configuration saved to FATFS.CFG (UNIT=2)" not in out:
            send_slow(drv, b"QUIT\r", delay=0.025)
            read_plain_until(drv, b"J>", timeout=15.0)
            return False, False, (
                f"Step 2: FATTEST SAVE 2 failed. Buffer: {repr(out[-300:])}"
            )

    drv.drain(0.15)
    send_slow(drv, b"QUIT\r", delay=0.025)
    _, p_quit, ok_q = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok_q:
        return False, has_fat, (
            f"Step 2: FATTEST 2 QUIT failed. Buffer: {repr(p_quit[-250:])}"
        )
    return True, has_fat, "OK"


def test_fatfs_modals_jitter(
    drv: SerialDriver, mode_label: str, is_120x40: bool
) -> tuple:
    """Exercise FATFS.PRL Config & About modals under 3 ms UART jitter."""
    # Config modal ('c') on selected Slot 0 (FATFS)
    drv.drain(0.2)
    drv.write(b"c")
    raw_cfg, p_cfg, ok = read_plain_until(
        drv, b"FAT Plugin Configuration", timeout=20.0
    )
    if not ok or b"[ Unit 2 ]" not in p_cfg:
        return False, (
            f"{mode_label} Config modal failed to open at Unit 2. "
            f"Buffer: {repr(p_cfg[-300:])}"
        )
    geo_cfg = "80x24"
    if is_120x40:
        ok_g, geo_cfg = check_centered_120x40(raw_cfg, min_row=15, min_col=35)
        if not ok_g:
            return False, f"{mode_label} Config geometry error: {geo_cfg}"

    # Inject 3 ms UART jitter Up, Down, PgDn -> modal must NOT abort or leak
    for seq in (b"\x1b[A", b"\x1b[B", b"\x1b[6~"):
        drv.drain(0.1)
        send_jitter_seq(drv, seq, jitter=0.003)
        time.sleep(0.15)
    leak_raw = drv.drain(0.2)
    leak_plain = strip_ansi(leak_raw)
    if b"SE - Plugin Manager" in leak_plain:
        return False, (
            f"{mode_label} Config modal aborted on 3 ms CSI jitter! "
            f"Buffer: {repr(leak_plain[-250:])}"
        )

    # Verify modal still alive by switching Unit 2 -> 4 -> 3 -> 2
    for digit, expected in (
        (b"4", b"[ Unit 4 ]"),
        (b"3", b"[ Unit 3 ]"),
        (b"2", b"[ Unit 2 ]"),
    ):
        drv.drain(0.1)
        drv.write(digit)
        _, p_u, ok_u = read_plain_until(drv, expected, timeout=15.0)
        if not ok_u:
            return False, (
                f"{mode_label} Config unit select {digit!r} failed "
                f"(expected {expected!r}). Buffer: {repr(p_u[-250:])}"
            )

    # Standalone ESC exits Config cleanly back to Plugin Manager
    drv.drain(0.15)
    drv.write(b"\x1b")
    _, p_pm, ok_pm = read_plain_until(
        drv, b"SE - Plugin Manager", timeout=20.0
    )
    if not ok_pm:
        return False, (
            f"{mode_label} Config ESC did not return to Plugin Manager. "
            f"Buffer: {repr(p_pm[-250:])}"
        )

    # About modal ('a') on Slot 0 (FATFS)
    drv.drain(0.2)
    drv.write(b"a")
    raw_ab, p_ab, ok_ab = read_plain_until(
        drv, b"Press any key to continue", timeout=20.0
    )
    if not ok_ab or b"FAT Filesystem Plugin" not in p_ab:
        return False, (
            f"{mode_label} About modal failed to render. "
            f"Buffer: {repr(p_ab[-300:])}"
        )
    geo_ab = "80x24"
    if is_120x40:
        ok_g, geo_ab = check_centered_120x40(raw_ab, min_row=12, min_col=35)
        if not ok_g:
            return False, f"{mode_label} About geometry error: {geo_ab}"

    # Dismiss About with 3 ms jitter Up arrow (\x1b[A): if tail '[A' leaks
    # into Plugin Manager, 'A' immediately re-triggers the About modal!
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    _, p_pm2, ok_pm2 = read_plain_until(
        drv, b"SE - Plugin Manager", timeout=20.0
    )
    time.sleep(0.35)
    extra = strip_ansi(drv.drain(0.25))
    combined = p_pm2 + extra
    if not ok_pm2:
        return False, (
            f"{mode_label} About dismiss did not return to Plugin Manager. "
            f"Buffer: {repr(combined[-300:])}"
        )
    if b"FAT Filesystem Plugin" in combined or b"Press any key" in combined:
        return False, (
            f"{mode_label} About leaked '[A' CSI tail on 3 ms jitter "
            f"(re-triggered About modal!). Buffer: {repr(combined[-300:])}"
        )
    return True, f"cfg={geo_cfg}, about={geo_ab}"


def toggle_display_mode(drv: SerialDriver, target_marker: bytes) -> tuple:
    """Toggle SE.COM 80x24 / 120x40 mode from Splash via Config ('c')."""
    drv.drain(0.2)
    drv.write(b"c")
    _, p_cfg, ok = read_plain_until(drv, b"Toggle Option", timeout=15.0)
    if not ok:
        return False, (
            f"SE Config screen not reached. Buffer: {repr(p_cfg[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"1")
    _, p_t, ok_t = read_plain_until(drv, target_marker, timeout=15.0)
    if not ok_t:
        return False, (
            f"Failed to toggle display mode to {target_marker!r}. "
            f"Buffer: {repr(p_t[-250:])}"
        )
    drv.drain(0.15)
    drv.write(b"\x1b")
    _, p_sp, ok_sp = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok_sp:
        return False, (
            f"Failed to return to Splash from Config. "
            f"Buffer: {repr(p_sp[-250:])}"
        )
    return True, p_sp


def run_single_cycle(
    drv: SerialDriver,
    cycle: int,
    baseline_free_kb: list,
    baseline_cfg_sha: list,
    baseline_out_sha: list,
) -> tuple:
    """Execute one complete 6-step FATFS.PRL HIL soak cycle."""
    tag = f"[Cycle {cycle}]"

    # ------------------------------------------------------------------
    # Step 2: Reset fixtures & native FATTEST.COM HBIOS unit probing
    # ------------------------------------------------------------------
    print(
        f"[*] Step 2: {tag} Resetting fixtures & probing physical HBIOS "
        "units 3, 4, and 2 via FATTEST.COM...",
        flush=True,
    )
    ok_rst, err_rst = reset_cycle_fixtures(drv)
    if not ok_rst:
        return False, err_rst, False

    for empty_unit in (3, 4):
        ok_u, err_u = probe_nomedia_unit(drv, empty_unit)
        if not ok_u:
            return False, f"Step 2: {err_u}", False

    ok_u2, has_fat_u2, err_u2 = probe_unit2_fattest(drv)
    if not ok_u2:
        return False, err_u2, has_fat_u2

    mode_str = "FAT16/32 mounted + CRUD" if has_fat_u2 else "FR_NO_FILESYSTEM"
    print(
        f"[+] Step 2: {tag} FATTEST.COM verified Unit 3/4 FR_NOT_READY & "
        f"Unit 2 ({mode_str}) + FATFS.CFG saved.",
        flush=True,
    )

    # ------------------------------------------------------------------
    # Step 3: SE.COM Missing-Plugin Guards & Dynamic FATFS.PRL Load
    # ------------------------------------------------------------------
    print(
        f"[*] Step 3: {tag} Launching SE.COM, checking missing-plugin "
        "guards, and loading FATFS.PRL (32 KB)...",
        flush=True,
    )
    drv.drain(0.2)
    send_slow(drv, b"SE\r", delay=0.025)
    _, p_sp, ok = read_plain_until(drv, b"for about", timeout=35.0)
    if not ok:
        return False, (
            f"Step 3: SE.COM splash not reached. Buffer: {repr(p_sp[-300:])}"
        ), has_fat_u2

    m_f = FREE_KB_RE.search(p_sp)
    if not m_f:
        return False, (
            f"Step 3: Free KB not visible on splash. "
            f"Buffer: {repr(p_sp[-300:])}"
        ), has_fat_u2
    free_kb = int(m_f.group(1))
    if not baseline_free_kb:
        baseline_free_kb.append(free_kb)
    elif free_kb != baseline_free_kb[0]:
        return False, (
            f"Step 3: Splash Free KB drift at cycle start: "
            f"{free_kb} vs {baseline_free_kb[0]}"
        ), has_fat_u2

    # Missing-plugin guard in Open ('o') and Save ('s') dialogs
    for key, prompt_mk, test_path in (
        (b"o", b"Enter filename to open:", b"U2:TEST.TXT\r"),
        (b"s", b"Enter filename to save:", b"U4:OUTPUT.TXT\r"),
    ):
        drv.drain(0.2)
        drv.write(key)
        _, p_dlg, ok_d = read_plain_until(drv, prompt_mk, timeout=20.0)
        if not ok_d:
            return False, (
                f"Step 3: Dialog {key!r} not reached. "
                f"Buffer: {repr(p_dlg[-250:])}"
            ), has_fat_u2
        send_slow(drv, b"\x08" * 20 + test_path, delay=0.025)
        _, p_req, ok_req = read_plain_until(
            drv, b"requires FATFS.PRL", timeout=20.0
        )
        if not ok_req:
            return False, (
                f"Step 3: Missing-plugin guard failed on {test_path!r}. "
                f"Buffer: {repr(p_req[-250:])}"
            ), has_fat_u2
        drv.drain(0.15)
        drv.write(b" ")
        time.sleep(0.25)
        drv.write(b"\x1b")
        _, p_back, ok_b = read_plain_until(drv, b"for about", timeout=20.0)
        if not ok_b:
            return False, (
                f"Step 3: Return to Splash from {key!r} guard failed. "
                f"Buffer: {repr(p_back[-250:])}"
            ), has_fat_u2

    # Load FATFS.PRL dynamically into Slot 0 via Plugin Manager ('p')
    drv.drain(0.2)
    drv.write(b"p")
    _, p_pm, ok_pm = read_plain_until(
        drv, b"SE - Plugin Manager", timeout=20.0
    )
    if not ok_pm:
        return False, (
            f"Step 3: Plugin Manager not reached. "
            f"Buffer: {repr(p_pm[-250:])}"
        ), has_fat_u2
    drv.drain(0.2)
    drv.write(b"l")
    _, p_ld, ok_ld = read_plain_until(drv, b"Load Plugin", timeout=15.0)
    if not ok_ld:
        return False, (
            f"Step 3: Load Plugin prompt not reached. "
            f"Buffer: {repr(p_ld[-250:])}"
        ), has_fat_u2
    send_slow(drv, b"\x08" * 20 + b"FATFS.PRL\r", delay=0.025)
    _, p_fat, ok_fat = read_plain_until(drv, b"FAR (32KB)", timeout=35.0)
    if not ok_fat or b"FATFS" not in p_fat:
        return False, (
            f"Step 3: FATFS.PRL failed to load in Far RAM. "
            f"Buffer: {repr(p_fat[-300:])}"
        ), has_fat_u2

    print(
        f"[+] Step 3: {tag} Missing-plugin guards & FATFS.PRL 32 KB Far RAM "
        f"load passed (Free: {baseline_free_kb[0]} KB).",
        flush=True,
    )

    # ------------------------------------------------------------------
    # Step 4: FATFS.PRL Config & About 3 ms UART Jitter (80x24 & 120x40)
    # ------------------------------------------------------------------
    print(
        f"[*] Step 4: {tag} Testing FATFS.PRL Config/About 3 ms UART "
        "jitter hygiene in 80x24 and 120x40...",
        flush=True,
    )
    ok_m80, info_80 = test_fatfs_modals_jitter(
        drv, "Step 4 (80x24)", is_120x40=False
    )
    if not ok_m80:
        return False, info_80, has_fat_u2

    # Exit Plugin Manager -> switch to 120x40 -> re-enter Plugin Manager
    drv.drain(0.15)
    drv.write(b"q")
    _, p_sp2, ok_sp2 = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok_sp2:
        return False, (
            f"Step 4: Return to Splash failed. Buffer: {repr(p_sp2[-250:])}"
        ), has_fat_u2

    ok_t120, res_120 = toggle_display_mode(drv, b"120x40")
    if not ok_t120:
        return False, f"Step 4: {res_120}", has_fat_u2

    drv.drain(0.2)
    drv.write(b"p")
    _, p_pm120, ok_pm120 = read_plain_until(
        drv, b"SE - Plugin Manager", timeout=20.0
    )
    if not ok_pm120:
        return False, (
            f"Step 4: 120x40 Plugin Manager failed. "
            f"Buffer: {repr(p_pm120[-250:])}"
        ), has_fat_u2

    ok_m120, info_120 = test_fatfs_modals_jitter(
        drv, "Step 4 (120x40)", is_120x40=True
    )
    if not ok_m120:
        return False, info_120, has_fat_u2

    # Exit Plugin Manager -> restore 80x24
    drv.drain(0.15)
    drv.write(b"q")
    _, p_sp3, ok_sp3 = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok_sp3:
        return False, (
            f"Step 4: 120x40 Splash return failed. "
            f"Buffer: {repr(p_sp3[-250:])}"
        ), has_fat_u2

    ok_t80, res_80 = toggle_display_mode(drv, b"80x24")
    if not ok_t80:
        return False, f"Step 4: {res_80}", has_fat_u2

    print(
        f"[+] Step 4: {tag} Config/About 3 ms jitter & 120x40 geometry "
        f"({info_120}) passed.",
        flush=True,
    )

    # ------------------------------------------------------------------
    # Step 5: SE.COM U<n>: VFS Hooks, 32 KB Swap, & Constant Free KB
    # ------------------------------------------------------------------
    print(
        f"[*] Step 5: {tag} Exercising SE.COM U3:/U4:/U2: VFS hooks, "
        "32 KB Far RAM swap, & constant Free KB...",
        flush=True,
    )
    drv.drain(0.2)
    drv.write(b"o")
    _, p_open, ok_o = read_plain_until(
        drv, b"Enter filename to open:", timeout=20.0
    )
    if not ok_o:
        return False, (
            f"Step 5: Open dialog not reached. Buffer: {repr(p_open[-250:])}"
        ), has_fat_u2

    # Unpopulated units U3: and U4: must show empty directory, never hijack
    for unit_tag, title_mk in (
        (b"U3:\r", b"DRIVE U3:/)"),
        (b"U4:\r", b"DRIVE U4:/)"),
    ):
        drv.drain(0.15)
        send_slow(drv, b"\x08" * 20 + unit_tag, delay=0.025)
        _, p_u, ok_u = read_plain_until(
            drv, b"Enter filename to open:", timeout=25.0
        )
        if (
            not ok_u
            or title_mk not in p_u
            or b"[No files found on current drive]" not in p_u
        ):
            return False, (
                f"Step 5: {unit_tag!r} did not show empty directory cleanly. "
                f"Buffer: {repr(p_u[-400:])}"
            ), has_fat_u2

    # Unit 2 (IDE0: CF): verify title & live FAT16 browse/subdir/filter
    drv.drain(0.15)
    send_slow(drv, b"\x08" * 20 + b"U2:\r", delay=0.025)
    _, p_u2, ok_u2v = read_plain_until(
        drv, b"Enter filename to open:", timeout=25.0
    )
    if not ok_u2v or b"DRIVE U2:/)" not in p_u2:
        return False, (
            f"Step 5: U2: drive switch failed. Buffer: {repr(p_u2[-350:])}"
        ), has_fat_u2
    if has_fat_u2:
        if b"SLICES.TXT" not in p_u2 or b"TE/" not in p_u2:
            return False, (
                f"Step 5: U2: live FAT16 listing missing SLICES.TXT/TE/. "
                f"Buffer: {repr(p_u2[-350:])}"
            ), has_fat_u2
        # Subdirectory descent into TE/ and ascent via ..
        drv.drain(0.15)
        send_slow(drv, b"\x08" * 20 + b"TE/\r", delay=0.025)
        _, p_te, ok_te = read_plain_until(
            drv, b"Enter filename to open:", timeout=25.0
        )
        if not ok_te or b"DRIVE U2:/TE/)" not in p_te or b"../" not in p_te:
            return False, (
                f"Step 5: U2:/TE/ descent failed. Buffer: {repr(p_te[-350:])}"
            ), has_fat_u2
        drv.drain(0.15)
        send_slow(drv, b"\x08" * 20 + b"..\r", delay=0.025)
        _, p_up, ok_up = read_plain_until(
            drv, b"Enter filename to open:", timeout=25.0
        )
        if (
            not ok_up
            or b"DRIVE U2:/)" not in p_up
            or b"SLICES.TXT" not in p_up
        ):
            return False, (
                f"Step 5: U2: '..' ascent failed. Buffer: {repr(p_up[-350:])}"
            ), has_fat_u2
        # Wildcard filter (*.TXT keeps TE/ and SLICES.TXT, hides U2D.COM)
        drv.drain(0.15)
        send_slow(drv, b"\x08" * 20 + b"*.TXT\r", delay=0.025)
        _, p_flt, ok_flt = read_plain_until(
            drv, b"Enter filename to open:", timeout=25.0
        )
        if (
            not ok_flt
            or b"[*.TXT]" not in p_flt
            or b"SLICES.TXT" not in p_flt
            or b"TE/" not in p_flt
            or b"U2D.COM" in p_flt
        ):
            return False, (
                f"Step 5: U2: *.TXT filter failed. "
                f"Buffer: {repr(p_flt[-350:])}"
            ), has_fat_u2
        drv.drain(0.15)
        send_slow(drv, b"\x08" * 20 + b"*.*\r", delay=0.025)
        _, p_rst, ok_rst = read_plain_until(
            drv, b"Enter filename to open:", timeout=25.0
        )
        if not ok_rst or b"U2D.COM" not in p_rst:
            return False, (
                f"Step 5: U2: *.* filter reset failed. "
                f"Buffer: {repr(p_rst[-350:])}"
            ), has_fat_u2
    elif b"[No files found on current drive]" not in p_u2:
        return False, (
            f"Step 5: Non-FAT U2: unexpected listing. "
            f"Buffer: {repr(p_u2[-350:])}"
        ), has_fat_u2

    # Switch back to CP/M Drive J0: and verify non-empty CP/M listing
    drv.drain(0.15)
    send_slow(drv, b"\x08" * 20 + b"J0:\r", delay=0.025)
    _, p_j0, ok_j0 = read_plain_until(
        drv, b"Enter filename to open:", timeout=25.0
    )
    if (
        not ok_j0
        or b"DRIVE J:)" not in p_j0
        or b"[J0:" not in p_j0
        or b"[No files found on current drive]" in p_j0
    ):
        return False, (
            f"Step 5: Return to CP/M J0: browser failed. "
            f"Buffer: {repr(p_j0[-350:])}"
        ), has_fat_u2

    # Exit Open dialog back to Splash
    drv.drain(0.15)
    drv.write(b"\x1b")
    _, p_sp4, ok_sp4 = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok_sp4:
        return False, (
            f"Step 5: ESC from Open dialog failed. "
            f"Buffer: {repr(p_sp4[-250:])}"
        ), has_fat_u2

    # 32 KB Far RAM concurrent swap: FATFS.PRL (RESIDENT in Slot 0) +
    # FILEMGR.PRL (loaded into Slot 1 -> toggled RESIDENT = 64 KB active!)
    drv.drain(0.2)
    drv.write(b"p")
    _, p_pm3, ok_pm3 = read_plain_until(
        drv, b"SE - Plugin Manager", timeout=20.0
    )
    if not ok_pm3:
        return False, (
            f"Step 5: Plugin Manager for 32 KB swap failed. "
            f"Buffer: {repr(p_pm3[-250:])}"
        ), has_fat_u2

    # Load FILEMGR.PRL (32 KB) into Slot 1 (auto-selected as [DYNAMIC])
    drv.drain(0.15)
    drv.write(b"l")
    _, p_lfm, ok_lfm = read_plain_until(drv, b"Load Plugin", timeout=15.0)
    if not ok_lfm:
        return False, (
            f"Step 5: Load Plugin prompt for FILEMGR failed. "
            f"Buffer: {repr(p_lfm[-250:])}"
        ), has_fat_u2
    send_slow(drv, b"\x08" * 20 + b"FILEMGR.PRL\r", delay=0.025)
    _, p_fm, ok_fm = read_plain_until(drv, b"FILEMGR", timeout=35.0)
    if not ok_fm:
        return False, (
            f"Step 5: FILEMGR.PRL 32 KB concurrent load failed. "
            f"Buffer: {repr(p_fm[-300:])}"
        ), has_fat_u2

    # Materialize Slot 1 (FILEMGR) -> RESIDENT alongside RESIDENT FATFS
    drv.drain(0.15)
    drv.write(b"m")
    _, p_fmr, ok_fmr = read_plain_until(drv, b"[RESIDENT]", timeout=35.0)
    if not ok_fmr:
        return False, (
            f"Step 5: FILEMGR RESIDENT concurrent 64 KB load failed. "
            f"Buffer: {repr(p_fmr[-300:])}"
        ), has_fat_u2

    # Unload Slot 1 (FILEMGR) while selected
    drv.drain(0.15)
    drv.write(b"u")
    _, p_u1, ok_u1 = read_plain_until(drv, b"Unload", timeout=15.0)
    if not ok_u1:
        return False, (
            f"Step 5: Unload Slot 1 prompt failed. "
            f"Buffer: {repr(p_u1[-250:])}"
        ), has_fat_u2
    drv.write(b"y")
    _, p_u1d, ok_u1d = read_plain_until(
        drv, b"SE - Plugin Manager", timeout=20.0
    )
    if not ok_u1d:
        return False, (
            f"Step 5: Unload Slot 1 confirm failed. "
            f"Buffer: {repr(p_u1d[-250:])}"
        ), has_fat_u2

    # Move Up to Slot 0 (FATFS), toggle RES -> DYN -> RES, then unload
    drv.drain(0.15)
    send_jitter_seq(drv, b"\x1b[A", jitter=0.003)
    time.sleep(0.25)
    for expect_mode in (b"[DYNAMIC]", b"[RESIDENT]"):
        drv.drain(0.15)
        drv.write(b"m")
        _, p_m, ok_m = read_plain_until(drv, expect_mode, timeout=35.0)
        if not ok_m:
            return False, (
                f"Step 5: FATFS mode toggle to {expect_mode!r} failed. "
                f"Buffer: {repr(p_m[-250:])}"
            ), has_fat_u2

    drv.drain(0.15)
    drv.write(b"u")
    _, p_u0, ok_u0 = read_plain_until(drv, b"Unload", timeout=15.0)
    if not ok_u0:
        return False, (
            f"Step 5: Unload Slot 0 prompt failed. "
            f"Buffer: {repr(p_u0[-250:])}"
        ), has_fat_u2
    drv.write(b"y")
    read_plain_until(drv, b"SE - Plugin Manager", timeout=20.0)

    # Exit Plugin Manager -> verify constant Free KB -> quit SE.COM to J>
    drv.drain(0.15)
    drv.write(b"q")
    _, p_end, ok_end = read_plain_until(drv, b"for about", timeout=20.0)
    if not ok_end:
        return False, (
            f"Step 5: Return to Splash failed. Buffer: {repr(p_end[-250:])}"
        ), has_fat_u2
    m_f2 = FREE_KB_RE.search(p_end)
    if not m_f2 or int(m_f2.group(1)) != baseline_free_kb[0]:
        got = int(m_f2.group(1)) if m_f2 else None
        return False, (
            f"Step 5: End-of-cycle Free KB drift: {got} "
            f"vs {baseline_free_kb[0]}"
        ), has_fat_u2

    drv.drain(0.15)
    drv.write(b"q")
    _, p_ex, ok_ex = read_plain_until(drv, b"J>", timeout=20.0)
    if not ok_ex:
        return False, (
            f"Step 5: Clean exit to J> failed. Buffer: {repr(p_ex[-250:])}"
        ), has_fat_u2

    # If live FAT16 volume on Unit 2: test CLI auto-load + edit + Save-As
    if has_fat_u2:
        drv.drain(0.15)
        send_slow(drv, b"SE U2:SLICES.TXT\r", delay=0.025)
        _, p_cli, ok_cli = read_plain_until(
            drv, b"U2:SLICES.TXT", timeout=45.0
        )
        if not ok_cli:
            return False, (
                f"Step 5: CLI auto-load 'SE U2:SLICES.TXT' failed. "
                f"Buffer: {repr(p_cli[-350:])}"
            ), has_fat_u2
        # Edit line, verify dirty '*', Save-As U2:/SEHIL.TXT, exit cleanly
        drv.drain(0.15)
        drv.write(b"X")
        _, p_dty, ok_dty = read_plain_until(
            drv, b"U2:SLICES.TXT*", timeout=15.0
        )
        if not ok_dty:
            return False, (
                f"Step 5: Dirty indicator 'U2:SLICES.TXT*' missing. "
                f"Buffer: {repr(p_dty[-250:])}"
            ), has_fat_u2
        drv.write(b"\x13")  # Ctrl+S
        _, p_sv, ok_sv = read_plain_until(
            drv, b"Enter filename to save:", timeout=20.0
        )
        if not ok_sv:
            return False, (
                f"Step 5: Save dialog for U2:/SEHIL.TXT failed. "
                f"Buffer: {repr(p_sv[-250:])}"
            ), has_fat_u2
        send_slow(drv, b"\x08" * 24 + b"U2:/SEHIL.TXT\r", delay=0.025)
        _, p_sv2, ok_sv2 = read_plain_until(
            drv, b"U2:SEHIL.TXT", timeout=25.0
        )
        if not ok_sv2:
            return False, (
                f"Step 5: Live FAT16 save U2:/SEHIL.TXT failed. "
                f"Buffer: {repr(p_sv2[-300:])}"
            ), has_fat_u2
        drv.drain(0.15)
        drv.write(b"\x11")  # Ctrl+Q clean exit
        _, p_q2, ok_q2 = read_plain_until(drv, b"J>", timeout=20.0)
        if not ok_q2:
            return False, (
                f"Step 5: Clean Ctrl+Q exit after FAT save failed. "
                f"Buffer: {repr(p_q2[-250:])}"
            ), has_fat_u2
        out_del, ok_del = send_cpm_cmd(
            drv, "FATTEST 2 DEL /SEHIL.TXT", timeout=25.0
        )
        if not ok_del or b"deleted successfully" not in out_del:
            return False, (
                f"Step 5: Cleanup 'FATTEST 2 DEL /SEHIL.TXT' failed. "
                f"Buffer: {repr(out_del[-250:])}"
            ), has_fat_u2

    print(
        f"[+] Step 5: {tag} VFS U3:/U4:/U2: hooks, 32 KB bank swap, & "
        f"constant Free: {baseline_free_kb[0]} KB passed.",
        flush=True,
    )

    # ------------------------------------------------------------------
    # Step 6: FATFS.CFG Verification & Port A XMODEM-CRC SHA-256
    # ------------------------------------------------------------------
    print(
        f"[*] Step 6: {tag} Verifying FATFS.CFG at J> & pulling artifact "
        "via Port A XMODEM-CRC...",
        flush=True,
    )
    out_cfg, ok_tc = send_cpm_cmd(drv, "TYPE FATFS.CFG", timeout=20.0)
    if not ok_tc or b"UNIT=2" not in out_cfg:
        return False, (
            f"Step 6: FATFS.CFG missing UNIT=2. Buffer: {repr(out_cfg[-250:])}"
        ), has_fat_u2

    deployer = XModemDeployer(
        serial_driver=drv, target_drive="J:", xm_drive="A:"
    )
    with tempfile.TemporaryDirectory(prefix="hil_fatfs_xm_") as xtmp:
        cfg_dest = os.path.join(xtmp, "FATFS.CFG")
        if not receive_file_xmodem(deployer, "FATFS.CFG", cfg_dest):
            return False, (
                "Step 6: Port A XMODEM pull of FATFS.CFG failed."
            ), has_fat_u2
        with open(cfg_dest, "rb") as fp:
            cfg_bytes = fp.read()
        if b"UNIT=2" not in cfg_bytes:
            return False, (
                f"Step 6: XMODEM FATFS.CFG content mismatch: "
                f"{repr(cfg_bytes[:80])}"
            ), has_fat_u2
        cfg_sha = hashlib.sha256(cfg_bytes).hexdigest()
        if not baseline_cfg_sha:
            baseline_cfg_sha.append(cfg_sha)
        elif cfg_sha != baseline_cfg_sha[0]:
            return False, (
                f"Step 6: FATFS.CFG SHA-256 drift: "
                f"{cfg_sha[:12]} vs {baseline_cfg_sha[0][:12]}"
            ), has_fat_u2

        if has_fat_u2:
            out_dest = os.path.join(xtmp, "FATOUT.TXT")
            if not receive_file_xmodem(deployer, "FATOUT.TXT", out_dest):
                return False, (
                    "Step 6: Port A XMODEM pull of FATOUT.TXT failed."
                ), has_fat_u2
            with open(out_dest, "rb") as fp:
                out_bytes = fp.read()
            if b"FATFS_HIL_WRITE_OK" not in out_bytes:
                return False, (
                    f"Step 6: FATOUT.TXT payload mismatch: "
                    f"{repr(out_bytes[:80])}"
                ), has_fat_u2
            out_sha = hashlib.sha256(out_bytes).hexdigest()
            if not baseline_out_sha:
                baseline_out_sha.append(out_sha)
            elif out_sha != baseline_out_sha[0]:
                return False, (
                    f"Step 6: FATOUT.TXT SHA-256 drift: "
                    f"{out_sha[:12]} vs {baseline_out_sha[0][:12]}"
                ), has_fat_u2

    print(
        f"[+] Step 6: {tag} FATFS.CFG verified & Port A XMODEM-CRC SHA-256 "
        f"({cfg_sha[:12]}...) passed.",
        flush=True,
    )
    return True, "OK", has_fat_u2


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL 1-Hour Soak: FATFS.PRL 32 KB VFS & Lifecycle."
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
        "--deploy-fatfs-only", action="store_true",
        help="Deploy only FATFS.PRL and FATTEST.COM to Drive J:.",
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
    plug_bin = os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL")
    fat_prl = os.path.join(REPO_ROOT, "plugins", "FATFS.PRL")
    fm_prl = os.path.join(REPO_ROOT, "plugins", "FILEMGR.PRL")
    fattest_com = os.path.join(REPO_ROOT, "plugins", "fat", "FATTEST.COM")
    for path in (se_bin, plug_bin, fat_prl, fm_prl, fattest_com):
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing binary: {path}", flush=True)
            return 1

    t_start = time.monotonic()
    pdu = PDUManager()
    drv_a = SerialDriver(
        endpoint=args.port_a, baudrate=115200, rtscts=True, timeout=2.0
    )

    baseline_free_kb = []
    baseline_cfg_sha = []
    baseline_out_sha = []
    unit2_has_fat = None
    report = {
        "suite": "fatfs_soak_hil",
        "duration_target_s": args.duration_seconds,
        "cycles_passed": 0,
        "cycles_failed": 0,
        "unit2_fat_volume": None,
        "cycles": [],
        "failures": [],
    }

    print("=" * 72, flush=True)
    print("  RC2014 HIL SOAK: FATFS.PRL 32 KB VFS & PLUGIN LIFECYCLE",
          flush=True)
    cap = args.max_cycles if args.max_cycles > 0 else "unlimited"
    print(f"  Duration Target : {args.duration_seconds}s | Max Cycles : {cap}",
          flush=True)
    print("=" * 72, flush=True)

    try:
        print(
            "[*] Step 1: Powering ON RC2014, cold-booting to Drive J:, and "
            "staging FATFS assets...",
            flush=True,
        )
        drv_a.open()
        ctrl = RC2014Controller(drv_a, pdu_manager=pdu, target_drive="J:")
        if not ctrl.cold_boot(timeout=40.0):
            print("[-] Step 1: Initial cold boot failed.", flush=True)
            return 1

        if not args.skip_deploy:
            with tempfile.TemporaryDirectory(prefix="hil_fatfs_stg_") as tmp:
                cfg_p = os.path.join(tmp, "FATCFG.ORG")
                cfg_data = (
                    b"SLOT0=\r\nSLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
                    b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
                )
                cfg_data += b"\x1a" * (256 - len(cfg_data))
                with open(cfg_p, "wb") as fp:
                    fp.write(cfg_data)

                src_p = os.path.join(tmp, "FATSRC.ORG")
                with open(src_p, "wb") as fp:
                    fp.write(FATSRC_TXT.encode("ascii"))

                if args.deploy_se_only:
                    payload = [(se_bin, "SE.COM")]
                elif args.deploy_fatfs_only:
                    payload = [
                        (fat_prl, "FATFS.PRL"),
                        (fattest_com, "FATTEST.COM"),
                    ]
                else:
                    payload = [
                        (se_bin, "SE.COM"),
                        (plug_bin, "PLUGIN.PRL"),
                        (fat_prl, "FATFS.PRL"),
                        (fm_prl, "FILEMGR.PRL"),
                        (fattest_com, "FATTEST.COM"),
                        (cfg_p, "FATCFG.ORG"),
                        (src_p, "FATSRC.ORG"),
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
            ok, detail, has_fat = run_single_cycle(
                drv_a,
                cycle,
                baseline_free_kb,
                baseline_cfg_sha,
                baseline_out_sha,
            )
            if unit2_has_fat is None:
                unit2_has_fat = has_fat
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
    report["unit2_fat_volume"] = unit2_has_fat
    report["baseline_free_kb"] = (
        baseline_free_kb[0] if baseline_free_kb else None
    )
    report["baseline_cfg_sha"] = (
        baseline_cfg_sha[0] if baseline_cfg_sha else None
    )
    report["baseline_out_sha"] = (
        baseline_out_sha[0] if baseline_out_sha else None
    )
    if args.report_json:
        os.makedirs(
            os.path.dirname(os.path.abspath(args.report_json)), exist_ok=True
        )
        with open(args.report_json, "w", encoding="utf-8") as fp:
            json.dump(report, fp, indent=2)

    if report["cycles_failed"] > 0 or report["cycles_passed"] == 0:
        print(
            f"[-] FATFS Soak finished with {report['cycles_failed']} "
            f"failure(s) across {report['cycles_passed']} passed cycle(s) "
            f"in {total_elapsed:.2f}s.",
            flush=True,
        )
        return 1

    print(
        f"[+] All FATFS VFS Soak ({report['cycles_passed']}/"
        f"{report['cycles_passed']} cycles) tests PASSED in "
        f"{total_elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
