#!/usr/bin/env python3
"""Physical RC2014 HIL & 1-Hour Soak: GIT.COM & GIT.PRL Worktrees (v1.3).

Exercises CP/NET-GIT v1.3 per-drive/user scoping (Option A) and linked Git
worktree workflows end-to-end on physical RC2014 Z80/Z180 silicon across
CP/M User 0 (J0:), User 1 (J1:), and User 2 (J2:) over Port A (:7001) and
Port B (:7002):

  Step 1: PDU power-on / cold boot, CP/NET deployment of SE.COM, PLUGIN.PRL,
          GIT.PRL, GIT.COM, PLUGIN.CFG, and MAIN.ORG to J0:, mirror tools
          into J1:, cold reboot, and launch live CpnetSerialServer (--git).
  Step 2: Reset J0:/J1: workspace & host git_root, copy MAIN.ASM=MAIN.ORG on
          J0:, GIT INIT WTAPP (auto-binds J0:), GIT BIND WTAPP J0: idempotency,
          GIT ADD MAIN.ASM, GIT COMMIT on branch main, verify host
          .git/cpnet_bind.json (drive=J0:, clean git status).
  Step 3: GIT WORKTREE ADD WTAPP_DEV dev --DRIVE J1:, GIT WORKTREE LIST,
          duplicate-branch refusal (dev on J2:), Option A cross-drive guards
          on J0: (GIT USE WTAPP_DEV, GIT @WTAPP_DEV STATUS), and GIT REPOS.
  Step 4: Switch to USER 1 (J1:), run GIT SYNC (auto-selects WTAPP_DEV &
          downloads MAIN.ASM), verify J1: Option A guardrail (@WTAPP STATUS),
          and verify GIT.COM interactive status on dev.
  Step 5: On J1:, launch SE.COM MAIN.ASM, edit to V2, open GIT.PRL (Ctrl+P),
          verify Repo:WTAPP_DEV / Drive:J1:, test Up-Arrow (3 ms jitter)
          history hygiene, test Ctrl+R Repo Switcher Down-Arrow (3 ms jitter)
          & Option A refusal when picking WTAPP (bound to J0:), run worktree
          list, commit V2 MAIN.ASM + new DEVONLY.ASM on dev, verify J0:
          MAIN.ASM remains untouched V1!
  Step 6: Switch to USER 0 (J0:), verify GIT DIFF main..dev, promote dev ->
          main via GIT MERGE --no-ff dev (auto post-sync downloads V2 MAIN.ASM
          and DEVONLY.ASM onto J0:), then in SE.COM + GIT.PRL on J0: run
          worktree add WTAPP_HOT hotfix --drive J2:, worktree list (3 rows),
          and worktree remove WTAPP_HOT.
  Step 7: Verify primary repo removal refusal (GIT WORKTREE REMOVE WTAPP),
          clean GIT WORKTREE REMOVE WTAPP_DEV + host prune, User 0 prompt,
          clean host git status / worktree list, and 100% Port A XMODEM-CRC
          SHA-256 verification of promoted J0:MAIN.ASM & J0:DEVONLY.ASM.
"""

import argparse
import hashlib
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
from tests.hil.test_tier4_storage import receive_file_xmodem
from tests.hil.xmodem_transfer import XModemDeployer

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
DDT_NEXT_RE = re.compile(rb"NEXT\s+PC\s+([0-9A-Fa-f]{4})")

MAIN_V1 = (
    b"; WTAPP MAIN V1 ON J0:\r\n"
    b"\tORG 0100H\r\n"
    b"\tRET\r\n"
)
MAIN_V2_EDIT_LINE = b"; V2 DEV ON J1:"
MAIN_V2_EXPECTED = (
    b"; V2 DEV ON J1:\r\n"
    b"; WTAPP MAIN V1 ON J0:\r\n"
    b"\tORG 0100H\r\n"
    b"\tRET\r\n"
)
DEVONLY_TEXT = (
    b"; DEVONLY MODULE FROM J1:\r\n"
    b"\tNOP\r\n"
    b"\tRET\r\n"
)


def strip_ansi(data: bytes) -> bytes:
    """Strip ANSI CSI escape sequences for plain-text matching."""
    return ANSI_RE.sub(b"", data)


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.03) -> None:
    """Pace keystrokes to physical Z80 UART without overrunning buffers."""
    for byte in data:
        drv.write(bytes([byte]))
        time.sleep(delay)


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


def send_cpm_cmd(
    drv: SerialDriver, cmd: str, prompt: bytes = b"J>", timeout: float = 30.0
) -> tuple:
    """Execute a CP/M CCP command on Drive J: and wait for prompt."""
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.025)
    _, plain, ok = read_plain_until(drv, prompt, timeout=timeout)
    return plain, ok


def run_git_cmd(
    drv: SerialDriver,
    cmd: str,
    username: str,
    password: str,
    timeout: float = 45.0,
) -> tuple:
    """Run a GIT.COM CLI command, answering auth prompts if presented."""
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
    """Execute host git command inside repo_dir and return stdout."""
    res = subprocess.run(
        ["git", *args],
        cwd=repo_dir,
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout


def mirror_tools_to_user1(drv: SerialDriver) -> bool:
    """Mirror SE.COM, PLUGIN.PRL, GIT.PRL, GIT.COM, PLUGIN.CFG to J1:."""
    tools = ("SE.COM", "PLUGIN.PRL", "GIT.PRL", "GIT.COM", "PLUGIN.CFG")
    send_cpm_cmd(drv, "USER 1", timeout=10.0)
    # Test if A:PIP is directly executable from USER 1 on RomWBW CP/M 2.2
    out_t, ok_t = send_cpm_cmd(
        drv, "A:PIP J:PLUGIN.CFG=J:PLUGIN.CFG[G0]", timeout=25.0
    )
    pip_cmd = "A:PIP"
    if not ok_t or b"PIP?" in out_t or b"?" in out_t.split(b"\n")[-2]:
        # Standard CP/M 2.2 fallback: copy PIP.COM into User 1 via DDT + SAVE
        send_cpm_cmd(drv, "USER 0", timeout=10.0)
        drv.drain(0.15)
        send_slow(drv, b"A:DDT A:PIP.COM\r", delay=0.025)
        _, p_ddt, ok_ddt = read_plain_until(drv, b"\n-", timeout=20.0)
        if not ok_ddt:
            print(f"[-] Step 1: DDT A:PIP.COM failed. "
                  f"Buffer: {repr(p_ddt[-250:])}", flush=True)
            return False
        m_next = DDT_NEXT_RE.search(p_ddt)
        pages = (int(m_next.group(1), 16) >> 8) - 1 if m_next else 29
        drv.write(b"\x03")
        _, _, ok_wb = read_plain_until(drv, b"J>", timeout=15.0)
        if not ok_wb:
            return False
        send_cpm_cmd(drv, "USER 1", timeout=10.0)
        out_sv, ok_sv = send_cpm_cmd(
            drv, f"SAVE {pages} PIP.COM", timeout=20.0
        )
        if not ok_sv or b"?" in out_sv:
            print(f"[-] Step 1: SAVE PIP.COM on J1: failed. "
                  f"Buffer: {repr(out_sv[-200:])}", flush=True)
            return False
        pip_cmd = "PIP"
        out_p0, ok_p0 = send_cpm_cmd(
            drv, f"{pip_cmd} J:PLUGIN.CFG=J:PLUGIN.CFG[G0]", timeout=25.0
        )
        if not ok_p0 or b"NO FILE" in out_p0.upper():
            print(f"[-] Step 1: Failed copying PLUGIN.CFG to J1:. "
                  f"Buffer: {repr(out_p0[-200:])}", flush=True)
            return False

    for fname in tools[:-1]:
        out_cp, ok_cp = send_cpm_cmd(
            drv, f"{pip_cmd} J:{fname}=J:{fname}[G0]", timeout=45.0
        )
        if not ok_cp or b"NO FILE" in out_cp.upper() or b"?" in out_cp:
            print(f"[-] Step 1: Failed mirroring {fname} to J1:. "
                  f"Buffer: {repr(out_cp[-250:])}", flush=True)
            return False

    if pip_cmd == "PIP":
        send_cpm_cmd(drv, "ERA PIP.COM", timeout=10.0)
    send_cpm_cmd(drv, "USER 0", timeout=10.0)
    return True


def open_git_prl(
    drv: SerialDriver, username: str, password: str
) -> tuple:
    """Launch GIT.PRL from SE.COM Editor Mode via Ctrl+P (slot 0) & login."""
    drv.drain(0.25)
    drv.write(b"\x10")
    _, p_cp, ok = read_plain_until(drv, b"GIT", timeout=15.0)
    if not ok:
        return p_cp, False
    drv.drain(0.15)
    drv.write(b"\r")
    _, p_lg, ok = read_plain_until(drv, b"CP/NET-GIT Login", timeout=20.0)
    if not ok:
        return p_lg, False
    drv.drain(0.2)
    send_slow(drv, f"{username}\t{password}\r".encode("ascii"), delay=0.04)
    _, p_ui, ok = read_plain_until(drv, b"GIT.PRL", timeout=25.0)
    return p_ui, ok


def run_git_prl_cmd(
    drv: SerialDriver, cmd: str, expected: bytes, timeout: float = 40.0
) -> tuple:
    """Type a command into GIT.PRL prompt and wait for expected marker."""
    drv.drain(0.2)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.035)
    _, plain, ok = read_plain_until(drv, expected, timeout=timeout)
    return plain, ok


def save_se_file(drv: SerialDriver, target_name: str = "") -> tuple:
    """Save active SE.COM buffer via Ctrl+S (optional rename), handle Y/N."""
    drv.drain(0.25)
    drv.write(b"\x13")
    _, p_sv, ok = read_plain_until(
        drv, b"Enter filename to save", timeout=18.0
    )
    if not ok:
        return p_sv, False
    drv.drain(0.2)
    if target_name:
        send_slow(
            drv, (b"\x08" * 16) + f"{target_name}\r".encode("ascii"),
            delay=0.03,
        )
    else:
        drv.write(b"\r")
    raw = b""
    deadline = time.monotonic() + 30.0
    answered = False
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            plain = strip_ansi(raw)
            if not answered and (b"Overwrite" in plain or b"(Y/N)" in plain):
                answered = True
                time.sleep(0.2)
                drv.drain(0.15)
                drv.write(b"y")
            if b"^K: Editor keys" in plain:
                time.sleep(0.2)
                raw += drv.drain(0.2)
                return strip_ansi(raw), True
        else:
            time.sleep(0.03)
    return strip_ansi(raw), False


def run_single_cycle(
    drv: SerialDriver,
    git_root: str,
    username: str,
    password: str,
    cycle_num: int,
) -> tuple:
    """Run Steps 2..7 across J0:, J1:, and J2: on physical RC2014."""
    tag = f"[Cycle {cycle_num}]"

    # Wipe host git_root children cleanly for deterministic per-cycle runs
    for entry in os.listdir(git_root):
        full = os.path.join(git_root, entry)
        if os.path.isdir(full):
            shutil.rmtree(full, ignore_errors=True)
        else:
            try:
                os.unlink(full)
            except OSError:
                pass

    # ------------------------------------------------------------------
    # Step 2: Reset J0:/J1:/J2:, init WTAPP on J0:, bind, add, commit V1
    # ------------------------------------------------------------------
    print(f"[*] Step 2: {tag} Resetting J0:/J1:, GIT INIT WTAPP (J0:), "
          "GIT BIND idempotency, and V1 commit on main...", flush=True)
    for cmd in (
        "USER 0",
        "ERA CONFIG.GIT",
        "ERA FILES.GIT",
        "ERA GITMSG.TMP",
        "ERA MAIN.ASM",
        "ERA DEVONLY.ASM",
        "A:PIP MAIN.ASM=MAIN.ORG",
        "USER 1",
        "ERA CONFIG.GIT",
        "ERA FILES.GIT",
        "ERA GITMSG.TMP",
        "ERA MAIN.ASM",
        "ERA DEVONLY.ASM",
        "USER 0",
    ):
        out_c, ok_c = send_cpm_cmd(drv, cmd, timeout=25.0)
        if not ok_c:
            return False, (
                f"Step 2: Reset '{cmd}' timed out. "
                f"Buffer: {repr(out_c[-250:])}"
            )

    out_in, ok = run_git_cmd(drv, "GIT INIT WTAPP", username, password)
    if not ok or b"WTAPP" not in out_in:
        return False, (
            f"Step 2: GIT INIT WTAPP failed. Buffer: {repr(out_in[-300:])}"
        )

    out_bd, ok = run_git_cmd(drv, "GIT BIND WTAPP J0:", username, password)
    if not ok or b"Bound [WTAPP] to J0:." not in out_bd:
        return False, (
            f"Step 2: GIT BIND WTAPP J0: failed. Buffer: {repr(out_bd[-300:])}"
        )

    out_ad, ok = run_git_cmd(drv, "GIT ADD MAIN.ASM", username, password)
    if not ok:
        return False, (
            f"Step 2: GIT ADD MAIN.ASM failed. Buffer: {repr(out_ad[-300:])}"
        )

    out_cm, ok = run_git_cmd(
        drv, 'GIT COMMIT -m "Initial V1 on main"', username, password
    )
    if not ok or b"Initial V1 on main" not in out_cm:
        return False, (
            f"Step 2: V1 commit failed. Buffer: {repr(out_cm[-300:])}"
        )

    repo_dir = os.path.join(git_root, "WTAPP")
    if not os.path.isdir(repo_dir):
        repo_dir = os.path.join(git_root, "wtapp")
    bind_file = os.path.join(repo_dir, ".git", "cpnet_bind.json")
    if not os.path.isfile(bind_file):
        return False, f"Step 2: Missing host binding file {bind_file}"
    with open(bind_file, "r", encoding="utf-8") as bf:
        bind_data = json.load(bf)
    if bind_data.get("drive") != "J0:" or bind_data.get("tag") != "WTAPP":
        return False, f"Step 2: Unexpected cpnet_bind.json: {bind_data}"
    if git_host(repo_dir, "status", "--porcelain").strip() != "":
        return False, "Step 2: Host repo dirty after V1 commit (bind leaked?)"
    print(f"[+] Step 2: {tag} Primary WTAPP initialized, bound to J0:, and "
          "V1 committed cleanly.", flush=True)

    # ------------------------------------------------------------------
    # Step 3: GIT WORKTREE ADD J1:, LIST, dup-branch & Option A guards
    # ------------------------------------------------------------------
    print(f"[*] Step 3: {tag} Testing GIT WORKTREE ADD WTAPP_DEV dev "
          "--DRIVE J1:, LIST, dup-branch & J0: Option A guards...", flush=True)
    out_wa, ok = run_git_cmd(
        drv, "GIT WORKTREE ADD WTAPP_DEV dev --DRIVE J1:", username, password
    )
    if (not ok or b"Worktree [WTAPP_DEV]" not in out_wa
            or b"J1:" not in out_wa
            or b"Switch to J1: and run GIT SYNC" not in out_wa):
        return False, (
            f"Step 3: GIT WORKTREE ADD failed. Buffer: {repr(out_wa[-300:])}"
        )

    out_wl, ok = run_git_cmd(drv, "GIT WORKTREE LIST", username, password)
    if (not ok or b"WTAPP" not in out_wl or b"J0:" not in out_wl
            or b"WTAPP_DEV" not in out_wl or b"J1:" not in out_wl
            or b"[worktree of WTAPP]" not in out_wl):
        return False, (
            f"Step 3: GIT WORKTREE LIST mismatch. "
            f"Buffer: {repr(out_wl[-350:])}"
        )

    # Duplicate branch refusal (branch dev already checked out in WTAPP_DEV)
    out_dup, ok = run_git_cmd(
        drv, "GIT WORKTREE ADD WTAPP_DUP dev --DRIVE J2:", username, password
    )
    if not ok or b"Worktree [WTAPP_DUP]" in out_dup:
        return False, (
            f"Step 3: Duplicate branch worktree was not rejected! "
            f"Buffer: {repr(out_dup[-300:])}"
        )

    want_j0_err = (
        b"Error: [WTAPP_DEV] is bound to J1: "
        b"(currently on J0:). Switch to J1: first."
    )
    for gcmd in ("GIT USE WTAPP_DEV", "GIT @WTAPP_DEV STATUS"):
        out_g, ok = run_git_cmd(drv, gcmd, username, password)
        if not ok or want_j0_err not in out_g:
            return False, (
                f"Step 3: Option A guard failed for {gcmd!r}. "
                f"Buffer: {repr(out_g[-300:])}"
            )

    out_rp, ok = run_git_cmd(drv, "GIT REPOS", username, password)
    if (not ok or b"DRIVE=J0:" not in out_rp or b"DRIVE=J1:" not in out_rp
            or b"WORKTREE_OF=WTAPP" not in out_rp):
        return False, (
            f"Step 3: GIT REPOS missing worktree metadata. "
            f"Buffer: {repr(out_rp[-350:])}"
        )
    print(f"[+] Step 3: {tag} Worktree ADD/LIST, duplicate-branch guard, "
          "J0: Option A guards, and GIT REPOS passed.", flush=True)

    # ------------------------------------------------------------------
    # Step 4: USER 1 (J1:) GIT SYNC + J1: Option A guardrail
    # ------------------------------------------------------------------
    print(f"[*] Step 4: {tag} Switching to USER 1 (J1:), running GIT SYNC "
          "& testing J1: Option A guardrail...", flush=True)
    out_u1, ok = send_cpm_cmd(drv, "USER 1", timeout=15.0)
    if not ok:
        return False, (
            f"Step 4: USER 1 failed. Buffer: {repr(out_u1[-200:])}"
        )

    out_sy, ok = run_git_cmd(drv, "GIT SYNC", username, password, timeout=55.0)
    if (not ok or b"[SYNC] Updated MAIN.ASM" not in out_sy
            or b"CP/NET-GIT sync complete." not in out_sy):
        return False, (
            f"Step 4: J1: GIT SYNC failed. Buffer: {repr(out_sy[-350:])}"
        )

    want_j1_err = (
        b"Error: [WTAPP] is bound to J0: "
        b"(currently on J1:). Switch to J0: first."
    )
    out_g1, ok = run_git_cmd(drv, "GIT @WTAPP STATUS", username, password)
    if not ok or want_j1_err not in out_g1:
        return False, (
            f"Step 4: J1: Option A guard failed. Buffer: {repr(out_g1[-300:])}"
        )

    out_st1, ok = run_git_cmd(drv, "GIT STATUS", username, password)
    if not ok or b"On branch dev" not in out_st1:
        return False, (
            f"Step 4: J1: GIT STATUS did not auto-select dev. "
            f"Buffer: {repr(out_st1[-300:])}"
        )
    print(f"[+] Step 4: {tag} J1: GIT SYNC auto-selected WTAPP_DEV (dev) "
          "and enforced J1: Option A guardrail.", flush=True)

    # ------------------------------------------------------------------
    # Step 5: On J1:, SE.COM edit V2 + DEVONLY.ASM, GIT.PRL arrow hygiene,
    #         Ctrl+R cross-drive refusal, worktree list, commit on dev
    # ------------------------------------------------------------------
    print(f"[*] Step 5: {tag} Testing SE.COM + GIT.PRL on J1: (V2 edit, "
          "DEVONLY.ASM, Up/Down-Arrow hygiene, Ctrl+R Option A, commit)...",
          flush=True)
    drv.drain(0.2)
    send_slow(drv, b"SE MAIN.ASM\r", delay=0.03)
    _, p_se, ok = read_plain_until(drv, b"^K: Editor keys", timeout=35.0)
    if not ok or b"MAIN.ASM" not in p_se:
        return False, (
            f"Step 5: SE MAIN.ASM on J1: failed. Buffer: {repr(p_se[-300:])}"
        )

    # Insert V2 header line at top of MAIN.ASM and save
    drv.drain(0.2)
    send_slow(drv, MAIN_V2_EDIT_LINE + b"\r", delay=0.035)
    time.sleep(0.25)
    out_sv, ok = save_se_file(drv)
    if not ok or b"MAIN.ASM*" in out_sv:
        return False, (
            f"Step 5: Save MAIN.ASM on J1: failed. "
            f"Buffer: {repr(out_sv[-300:])}"
        )

    # Create DEVONLY.ASM on J1: via Ctrl+W -> 'n' -> type -> Ctrl+S
    drv.drain(0.2)
    drv.write(b"\x17")  # Ctrl+W -> Splash
    _, p_sp, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: Ctrl+W to Splash on J1: failed. "
            f"Buffer: {repr(p_sp[-250:])}"
        )
    drv.drain(0.2)
    drv.write(b"n")
    _, p_nw, ok = read_plain_until(drv, b"(Untitled)", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: New file on J1: failed. Buffer: {repr(p_nw[-250:])}"
        )
    drv.drain(0.2)
    send_slow(
        drv, b"; DEVONLY MODULE FROM J1:\r\tNOP\r\tRET", delay=0.035
    )
    time.sleep(0.25)
    out_sd, ok = save_se_file(drv, target_name="DEVONLY.ASM")
    if not ok or b"DEVONLY.ASM" not in out_sd:
        return False, (
            f"Step 5: Save DEVONLY.ASM on J1: failed. "
            f"Buffer: {repr(out_sd[-300:])}"
        )

    # Launch GIT.PRL on J1:
    out_gp, ok = open_git_prl(drv, username, password)
    if not ok or b"WTAPP_DEV" not in out_gp or b"Drive:J1:" not in out_gp:
        return False, (
            f"Step 5: GIT.PRL on J1: did not auto-select WTAPP_DEV/J1:. "
            f"Buffer: {repr(out_gp[-350:])}"
        )

    # Run worktree list inside GIT.PRL
    out_pwl, ok = run_git_prl_cmd(
        drv, "worktree list", b"[worktree of WTAPP]", timeout=25.0
    )
    if not ok or b"WTAPP_DEV" not in out_pwl:
        return False, (
            f"Step 5: GIT.PRL worktree list failed. "
            f"Buffer: {repr(out_pwl[-350:])}"
        )

    # Test Up-Arrow (3 ms jitter!) history recall in GIT.PRL main UI:
    # MUST NOT exit GIT.PRL or leak '[A' into SE.COM!
    drv.drain(0.2)
    send_slow(drv, b"\x1b[A", delay=0.003)
    _, p_hist, ok = read_plain_until(drv, b"worktree list", timeout=10.0)
    if not ok or b"^K: Editor keys" in p_hist:
        return False, (
            f"Step 5: GIT.PRL Up-Arrow (3 ms jitter) failed or exited! "
            f"Buffer: {repr(p_hist[-350:])}"
        )
    # Clear recalled command via Backspace x 14
    send_slow(drv, b"\x08" * 14, delay=0.02)
    time.sleep(0.2)

    # Test Ctrl+R Repo Switcher with Down-Arrow (3 ms jitter!):
    # On J1:, CONFIG.GIT lists [WTAPP] (J0:) and [WTAPP_DEV] (J1:).
    # Picking [WTAPP] (entry 0) MUST display Option A cross-drive error;
    # Down-Arrow MUST move highlight to [WTAPP_DEV] without aborting modal!
    drv.drain(0.2)
    drv.write(b"\x12")  # Ctrl+R
    _, p_rm, ok = read_plain_until(drv, b"WTAPP_DEV", timeout=12.0)
    if not ok or b"WTAPP" not in p_rm:
        return False, (
            f"Step 5: GIT.PRL Ctrl+R Repo Switcher missing repos. "
            f"Buffer: {repr(p_rm[-350:])}"
        )
    # Verify Down-Arrow (3 ms jitter) moves selection to WTAPP_DEV, then
    # Up-Arrow (3 ms jitter) returns to WTAPP, then Enter triggers Option A
    drv.drain(0.15)
    send_slow(drv, b"\x1b[B", delay=0.003)
    _, p_dn, ok_dn = read_plain_until(drv, b"> [WTAPP_DEV]", timeout=8.0)
    if not ok_dn:
        return False, (
            f"Step 5: GIT.PRL Ctrl+R Down-Arrow (3 ms jitter) failed! "
            f"Buffer: {repr(p_dn[-350:])}"
        )
    drv.drain(0.15)
    send_slow(drv, b"\x1b[A", delay=0.003)
    _, p_up, ok_up = read_plain_until(drv, b"> [WTAPP]", timeout=8.0)
    if not ok_up:
        return False, (
            f"Step 5: GIT.PRL Ctrl+R Up-Arrow (3 ms jitter) failed! "
            f"Buffer: {repr(p_up[-350:])}"
        )
    drv.drain(0.15)
    drv.write(b"\r")
    _, p_gd, ok_gd = read_plain_until(drv, b"bound to J0:", timeout=12.0)
    if not ok_gd or b"Switch to J0: first." not in p_gd:
        return False, (
            f"Step 5: GIT.PRL Ctrl+R Option A cross-drive guard failed. "
            f"Buffer: {repr(p_gd[-350:])}"
        )

    # Stage & commit MAIN.ASM and DEVONLY.ASM on dev from GIT.PRL
    out_pa1, ok = run_git_prl_cmd(
        drv, "add MAIN.ASM", b"Exit: 0", timeout=35.0
    )
    if not ok:
        return False, (
            f"Step 5: GIT.PRL add MAIN.ASM failed. "
            f"Buffer: {repr(out_pa1[-300:])}"
        )
    out_pa2, ok = run_git_prl_cmd(
        drv, "add DEVONLY.ASM", b"Exit: 0", timeout=35.0
    )
    if not ok:
        return False, (
            f"Step 5: GIT.PRL add DEVONLY.ASM failed. "
            f"Buffer: {repr(out_pa2[-300:])}"
        )
    out_pcm, ok = run_git_prl_cmd(
        drv, 'commit -m "Dev V2 on J1 worktree"', b"Dev V2 on J1 worktree",
        timeout=45.0,
    )
    if not ok:
        return False, (
            f"Step 5: GIT.PRL commit on dev failed. "
            f"Buffer: {repr(out_pcm[-350:])}"
        )

    # Exit GIT.PRL (standalone ESC) -> Editor -> Ctrl+Q cleanly back to J>
    drv.drain(0.2)
    drv.write(b"\x1b")
    _, p_edr, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok:
        return False, (
            f"Step 5: ESC from GIT.PRL failed. Buffer: {repr(p_edr[-300:])}"
        )
    drv.drain(0.2)
    drv.write(b"\x11")  # Ctrl+Q
    _, p_jq, ok = read_plain_until(drv, b"J>", timeout=18.0)
    if not ok:
        return False, (
            f"Step 5: Ctrl+Q exit SE.COM on J1: failed. "
            f"Buffer: {repr(p_jq[-250:])}"
        )

    # Verify J0: host checkout is STILL untouched V1 (complete isolation!)
    with open(os.path.join(repo_dir, "MAIN.ASM"), "rb") as fp:
        j0_host_main = fp.read()
    if b"V2 DEV ON J1:" in j0_host_main:
        return False, "Step 5: J0: primary repo was mutated by J1: dev commit!"
    print(f"[+] Step 5: {tag} J1: SE.COM + GIT.PRL V2/DEVONLY commit, arrow "
          "hygiene, Ctrl+R Option A, and J0: isolation passed.", flush=True)

    # ------------------------------------------------------------------
    # Step 6: Switch to USER 0 (J0:), diff main..dev, merge dev -> main,
    #         SE.COM + GIT.PRL worktree add/list/remove on J2:
    # ------------------------------------------------------------------
    print(f"[*] Step 6: {tag} Promoting dev -> main on J0: and testing "
          "GIT.PRL worktree add/list/remove on J2:...", flush=True)
    out_u0, ok = send_cpm_cmd(drv, "USER 0", timeout=15.0)
    if not ok:
        return False, f"Step 6: USER 0 failed. Buffer: {repr(out_u0[-200:])}"

    out_df, ok = run_git_cmd(drv, "GIT DIFF main..dev", username, password)
    if not ok or b"V2 DEV ON J1:" not in out_df:
        return False, (
            f"Step 6: GIT DIFF main..dev missing V2 delta. "
            f"Buffer: {repr(out_df[-350:])}"
        )

    out_mg, ok = run_git_cmd(
        drv, 'GIT MERGE --no-ff dev -m "Promote dev to main"',
        username, password, timeout=55.0,
    )
    if (not ok or b"[SYNC] Updated MAIN.ASM" not in out_mg
            or b"[SYNC] Updated DEVONLY.ASM" not in out_mg):
        return False, (
            f"Step 6: Promotion merge/post-sync on J0: failed. "
            f"Buffer: {repr(out_mg[-350:])}"
        )

    # Launch SE.COM + GIT.PRL on J0: to test worktree add/list/remove (J2:)
    drv.drain(0.2)
    send_slow(drv, b"SE MAIN.ASM\r", delay=0.03)
    _, p_se0, ok = read_plain_until(drv, b"^K: Editor keys", timeout=35.0)
    if not ok or b"V2 DEV ON J1:" not in p_se0:
        return False, (
            f"Step 6: SE MAIN.ASM on J0: missing promoted V2 content. "
            f"Buffer: {repr(p_se0[-350:])}"
        )

    out_gp0, ok = open_git_prl(drv, username, password)
    if not ok or b"WTAPP" not in out_gp0 or b"Drive:J0:" not in out_gp0:
        return False, (
            f"Step 6: GIT.PRL on J0: failed. Buffer: {repr(out_gp0[-350:])}"
        )

    out_hadd, ok = run_git_prl_cmd(
        drv, "worktree add WTAPP_HOT hotfix --drive J2:",
        b"WTAPP_HOT", timeout=35.0,
    )
    if not ok or b"J2:" not in out_hadd:
        return False, (
            f"Step 6: GIT.PRL worktree add WTAPP_HOT failed. "
            f"Buffer: {repr(out_hadd[-350:])}"
        )

    out_hlst, ok = run_git_prl_cmd(
        drv, "worktree list", b"WTAPP_HOT", timeout=25.0
    )
    if not ok or b"WTAPP_DEV" not in out_hlst or b"J2:" not in out_hlst:
        return False, (
            f"Step 6: GIT.PRL worktree list missing 3 worktrees. "
            f"Buffer: {repr(out_hlst[-350:])}"
        )

    out_hrm, ok = run_git_prl_cmd(
        drv, "worktree remove WTAPP_HOT", b"Removed", timeout=30.0
    )
    if not ok or b"WTAPP_HOT" not in out_hrm:
        return False, (
            f"Step 6: GIT.PRL worktree remove WTAPP_HOT failed. "
            f"Buffer: {repr(out_hrm[-350:])}"
        )

    drv.drain(0.2)
    drv.write(b"\x1b")
    read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    drv.drain(0.2)
    drv.write(b"\x11")
    _, p_jq0, ok = read_plain_until(drv, b"J>", timeout=18.0)
    if not ok:
        return False, (
            f"Step 6: Ctrl+Q exit SE.COM on J0: failed. "
            f"Buffer: {repr(p_jq0[-250:])}"
        )
    print(f"[+] Step 6: {tag} Promotion merge to J0: and GIT.PRL J2: "
          "worktree add/list/remove passed.", flush=True)

    # ------------------------------------------------------------------
    # Step 7: Primary removal refusal, remove WTAPP_DEV, host & SHA-256
    # ------------------------------------------------------------------
    print(f"[*] Step 7: {tag} Verifying primary removal guard, WTAPP_DEV "
          "cleanup/prune, User 0, and J0: XMODEM SHA-256...", flush=True)
    out_pr, ok = run_git_cmd(
        drv, "GIT WORKTREE REMOVE WTAPP", username, password
    )
    if not ok or b"Cannot remove primary repo" not in out_pr:
        return False, (
            f"Step 7: Primary repo removal was not refused! "
            f"Buffer: {repr(out_pr[-300:])}"
        )

    out_rm, ok = run_git_cmd(
        drv, "GIT WORKTREE REMOVE WTAPP_DEV", username, password
    )
    if not ok or b"Removed" not in out_rm:
        return False, (
            f"Step 7: GIT WORKTREE REMOVE WTAPP_DEV failed. "
            f"Buffer: {repr(out_rm[-300:])}"
        )

    out_wl2, ok = run_git_cmd(drv, "GIT WORKTREE LIST", username, password)
    if not ok or b"WTAPP_DEV" in out_wl2 or b"[primary]" not in out_wl2:
        return False, (
            f"Step 7: Stale worktree left in LIST. "
            f"Buffer: {repr(out_wl2[-300:])}"
        )

    # Verify host git worktree list & clean working tree
    host_wt = git_host(repo_dir, "worktree", "list", "--porcelain")
    if host_wt.count("worktree ") != 1:
        return False, f"Step 7: Host worktree list not pruned:\n{host_wt}"
    if os.path.exists(os.path.join(git_root, "wtapp_dev")):
        return False, "Step 7: Host directory wtapp_dev still exists!"
    if git_host(repo_dir, "status", "--porcelain").strip() != "":
        return False, "Step 7: Host primary repo dirty after merge/remove!"

    # Verify User 0 active and Port A XMODEM-CRC SHA-256 of promoted files
    out_dir, ok = send_cpm_cmd(drv, "DIR MAIN.ORG", timeout=15.0)
    if not ok or b"MAIN     ORG" not in out_dir.upper():
        return False, (
            f"Step 7: User 0 not active at cycle end. "
            f"Buffer: {repr(out_dir[-250:])}"
        )

    deployer = XModemDeployer(
        serial_driver=drv, target_drive="J:", xm_drive="A:"
    )
    with tempfile.TemporaryDirectory(prefix="hil_wt_xm_") as xtmp:
        for fname, exp_bytes in (
            ("MAIN.ASM", MAIN_V2_EXPECTED),
            ("DEVONLY.ASM", DEVONLY_TEXT),
        ):
            dest = os.path.join(xtmp, fname)
            if not receive_file_xmodem(deployer, fname, dest):
                return False, f"Step 7: XMODEM pull of J0:{fname} failed."
            with open(dest, "rb") as fp:
                got = fp.read().split(b"\x1a")[0]
            exp_sha = hashlib.sha256(exp_bytes).hexdigest()
            got_sha = hashlib.sha256(got).hexdigest()
            if got_sha != exp_sha or got != exp_bytes:
                return False, (
                    f"Step 7: {fname} SHA-256 mismatch! "
                    f"exp={exp_sha[:12]} got={got_sha[:12]} "
                    f"got_bytes={repr(got)}"
                )

    print(f"[+] Step 7: {tag} Primary guard, WTAPP_DEV prune, clean host "
          "state, and 100% XMODEM SHA-256 verified.", flush=True)
    return True, "OK"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL 1-Hour Soak: GIT.COM & GIT.PRL Worktrees."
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
        help="Skip CP/NET deployment (assume J0: and J1: already staged).",
    )
    parser.add_argument(
        "--deploy-git-only", action="store_true",
        help="Deploy only GIT.COM and GIT.PRL to J0: and mirror to J1:.",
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
    git_prl = os.path.join(REPO_ROOT, "plugins", "GIT.PRL")
    git_com = os.path.join(REPO_ROOT, "GIT.COM")
    for path in (se_bin, plug_bin, git_prl, git_com):
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing binary: {path}", flush=True)
            return 1

    username = pwd.getpwuid(os.getuid()).pw_name
    password = "git_wt_soak_pw9"

    t_start = time.monotonic()
    pdu = PDUManager()
    drv_a = SerialDriver(
        endpoint=args.port_a, baudrate=115200, rtscts=True, timeout=2.0
    )

    report = {
        "suite": "git_worktree_soak_hil",
        "duration_target_s": args.duration_seconds,
        "cycles_passed": 0,
        "cycles_failed": 0,
        "cycles": [],
        "failures": [],
    }

    print("=" * 72, flush=True)
    print("  RC2014 HIL SOAK: GIT.COM & GIT.PRL WORKTREE SUPPORT (v1.3)",
          flush=True)
    print(f"  Duration Target : {args.duration_seconds}s | "
          f"Max Cycles : {args.max_cycles or 'unlimited'}", flush=True)
    print("=" * 72, flush=True)

    try:
        print("[*] Step 1: Powering ON RC2014, cold-booting to Drive J:, and "
              "staging J0:/J1: assets...", flush=True)
        drv_a.open()
        ctrl = RC2014Controller(serial_driver=drv_a, pdu_manager=pdu)
        if not ctrl.cold_boot(timeout=45.0):
            print("[-] Step 1: Initial cold boot failed.", flush=True)
            return 1

        with tempfile.TemporaryDirectory(prefix="hil_git_wt_") as tmp:
            cfg_path = os.path.join(tmp, "PLUGIN.CFG")
            cfg_data = (
                b"SLOT0=GIT.PRL,DYNAMIC\r\n"
                b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
                b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
            )
            cfg_data += b"\x1a" * (256 - len(cfg_data))
            with open(cfg_path, "wb") as fp:
                fp.write(cfg_data)

            main_org = os.path.join(tmp, "MAIN.ORG")
            with open(main_org, "wb") as fp:
                fp.write(MAIN_V1)

            if not args.skip_deploy:
                deployer = CpnetDeployer(
                    console_driver=drv_a,
                    aux_endpoint=args.port_b,
                    aux_baudrate=115200,
                    target_drive="J:",
                    virtual_drive="K:",
                    cpnet_drive="A:",
                )
                if args.deploy_git_only:
                    payload = [(git_prl, "GIT.PRL"), (git_com, "GIT.COM")]
                else:
                    payload = [
                        (se_bin, "SE.COM"),
                        (plug_bin, "PLUGIN.PRL"),
                        (git_prl, "GIT.PRL"),
                        (git_com, "GIT.COM"),
                        (cfg_path, "PLUGIN.CFG"),
                        (main_org, "MAIN.ORG"),
                    ]
                if not deployer.deploy_files(
                    payload, verify=True, unmount_after=True
                ):
                    print("[-] Step 1: CP/NET deploy to J0: failed.",
                          flush=True)
                    return 1
                if not ctrl.cold_boot(timeout=45.0):
                    print("[-] Step 1: Post-deploy cold boot failed.",
                          flush=True)
                    return 1
                if not mirror_tools_to_user1(drv_a):
                    print("[-] Step 1: Mirroring tools to J1: failed.",
                          flush=True)
                    return 1
                print("[+] Step 1: J0: deployed & J1: mirrored cleanly.",
                      flush=True)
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
                cycle_num = 0
                while True:
                    if args.max_cycles > 0 and cycle_num >= args.max_cycles:
                        break
                    elapsed_soak = time.monotonic() - soak_start
                    if cycle_num > 0 and elapsed_soak >= args.duration_seconds:
                        break
                    cycle_num += 1
                    t_cyc = time.monotonic()

                    ok, detail = run_single_cycle(
                        drv_a, git_root, username, password, cycle_num
                    )
                    dur = time.monotonic() - t_cyc
                    elapsed_now = time.monotonic() - soak_start
                    if ok:
                        report["cycles_passed"] += 1
                        report["cycles"].append({
                            "cycle": cycle_num,
                            "status": "PASS",
                            "duration_s": round(dur, 2),
                        })
                        print(
                            f"[+] Cycle {cycle_num} PASSED in {dur:.2f}s "
                            f"(elapsed={elapsed_now:.1f}s / "
                            f"{args.duration_seconds}s)",
                            flush=True,
                        )
                    else:
                        report["cycles_failed"] += 1
                        report["cycles"].append({
                            "cycle": cycle_num,
                            "status": "FAIL",
                            "duration_s": round(dur, 2),
                        })
                        report["failures"].append({
                            "cycle": cycle_num,
                            "elapsed_s": round(elapsed_now, 2),
                            "detail": detail,
                        })
                        print(
                            f"[-] Cycle {cycle_num} FAILED in {dur:.2f}s: "
                            f"{detail}",
                            flush=True,
                        )
                        if args.max_cycles == 1:
                            break
                        print(f"[*] Recovering RC2014 via cold boot after "
                              f"Cycle {cycle_num} failure...", flush=True)
                        if not ctrl.cold_boot(timeout=45.0):
                            print("[-] Recovery cold boot failed.", flush=True)
                            break

                    if args.report_json:
                        report["elapsed_s"] = round(
                            time.monotonic() - t_start, 2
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

    elapsed = time.monotonic() - t_start
    report["elapsed_s"] = round(elapsed, 2)
    if args.report_json:
        os.makedirs(
            os.path.dirname(os.path.abspath(args.report_json)), exist_ok=True
        )
        with open(args.report_json, "w", encoding="utf-8") as fp:
            json.dump(report, fp, indent=2)

    if report["cycles_failed"] > 0 or report["cycles_passed"] == 0:
        print(
            f"[-] Git Worktree Soak FAILED ({report['cycles_passed']} passed, "
            f"{report['cycles_failed']} failed) in {elapsed:.2f}s!",
            flush=True,
        )
        return 1

    print(
        f"[+] All Git Worktree Soak ({report['cycles_passed']}/"
        f"{report['cycles_passed']} cycles) tests PASSED in {elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
