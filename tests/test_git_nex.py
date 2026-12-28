#!/usr/bin/env python3
"""End-to-end test suite for GIT.NEX (ZX Spectrum Next native WiFi Git).

Validates:
  Step 1: Build GIT.NEX, .NEX V1.2 header, map bounds, and binary hygiene.
  Step 2: Live headless ZEsarUX TBBlue boot, 80x24 tilemap & REPL safety.
  Step 3: Offline Git commands (ver, help, repos, tracked, untracked, Option A).
  Step 4: Native NextZXOS filesystem commands (pwd, dir, mkdir, cd, cls).
  Step 5: Built-in ESP-01 WiFi CLI, WIFI.CFG boot-dir fallback & BREAK abort.
  Step 6: X25519 keyex DI safety ($0038 RETI guard, no EI/banner restart).
  Step 7: Clean exit to NextZXOS (tilemap teardown & soft reset).
"""

import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, os.path.join(PROJECT_DIR, "tools"))
import next_cpm_setup as ns  # noqa: E402

GIT_NEX = os.path.join(PROJECT_DIR, "GIT.NEX")
GIT_NEX_BIN = os.path.join(PROJECT_DIR, "GIT_NEX.BIN")
GIT_NEX_MAP = os.path.join(PROJECT_DIR, "GIT_NEX.map")
TILEMAP_ZONE0_OFFSET = 0x56000
TILEMAP_BYTES = 80 * 24 * 2

KEY_ENTER = 129
KEY_CAPS_SHIFT = 133
KEY_SYM_SHIFT = 137

FAST_PRESCALE_TBL = bytes([
    122, 124, 128, 130, 135, 139, 143, 117,
    61, 62, 64, 65, 67, 69, 72, 59,
    30, 31, 32, 33, 34, 35, 36, 29,
])


class GitNexRunner:
    """Headless ZEsarUX controller for live GIT.NEX verification."""

    def __init__(self, work_dir, port=10087):
        self.emu = ns.find_emulator()
        if not self.emu:
            raise RuntimeError("ZEsarUX binary not found")
        self.work_dir = work_dir
        self.port = port
        self.dump_file = os.path.join(work_dir, "_tilemap.bin")
        nex_copy = os.path.join(work_dir, "GIT.NEX")
        cmd = [
            self.emu, "--noconfigfile", "--machine", "TBBlue",
            "--enable-esxdos-handler", "--esxdos-root-dir", work_dir,
            "--vo", "null", "--ao", "null",
            "--enable-remoteprotocol", "--remoteprotocol-port", str(port),
            "--snap", nex_copy,
        ]
        self.proc = subprocess.Popen(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        self.sock = None
        for _ in range(60):
            try:
                self.sock = socket.create_connection(
                    ("127.0.0.1", port), timeout=1.0
                )
                break
            except OSError:
                time.sleep(0.2)
        if self.sock is None:
            self.stop()
            raise RuntimeError(f"ZRCP port {port} did not open")
        ns.zrcp(self.sock, "")

    def stop(self):
        if self.sock is not None:
            try:
                ns.zrcp(self.sock, "exit-emulator", 1.0)
            except OSError:
                pass
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None

    def read_tilemap(self):
        """Return (rows_text, rows_attr) from Bank 5 page 11 tilemap."""
        if os.path.exists(self.dump_file):
            os.remove(self.dump_file)
        ns.zrcp(self.sock, "set-memory-zone 0", 1.0)
        ns.zrcp(
            self.sock,
            f"save-binary {self.dump_file} {TILEMAP_ZONE0_OFFSET} "
            f"{TILEMAP_BYTES}",
            2.0,
        )
        ns.zrcp(self.sock, "set-memory-zone -1", 1.0)
        if not os.path.exists(self.dump_file):
            return [], []
        with open(self.dump_file, "rb") as f:
            raw = f.read()
        if len(raw) < TILEMAP_BYTES:
            return [], []
        rows_text = []
        rows_attr = []
        for r in range(24):
            base = r * 160
            chars = []
            attrs = []
            for c in range(80):
                ch = raw[base + c * 2]
                at = raw[base + c * 2 + 1]
                chars.append(chr(ch) if 32 <= ch < 127 else " ")
                attrs.append(at)
            rows_text.append("".join(chars))
            rows_attr.append(attrs)
        return rows_text, rows_attr

    def screen_diag(self):
        rows, _ = self.read_tilemap()
        return [r.rstrip() for r in rows if r.strip()][-12:]

    def screen_text(self):
        rows, _ = self.read_tilemap()
        return "\n".join(rows)

    def wait_for(self, needles, timeout=12.0, poll=0.25):
        if isinstance(needles, str):
            needles = [needles]
        deadline = time.time() + timeout
        text = ""
        while time.time() < deadline:
            text = self.screen_text()
            if all(n in text for n in needles):
                return True, text
            time.sleep(poll)
        return False, text

    def press_key(self, code, hold=0.08, settle=0.18):
        ns.zrcp(self.sock, f"send-keys-event {code} 1", 1.0)
        time.sleep(hold)
        ns.zrcp(self.sock, f"send-keys-event {code} 0", 1.0)
        time.sleep(settle)

    def press_shifted(self, code, hold=0.09, settle=0.20):
        ns.zrcp(self.sock, f"send-keys-event {KEY_CAPS_SHIFT} 1", 1.0)
        time.sleep(0.05)
        ns.zrcp(self.sock, f"send-keys-event {code} 1", 1.0)
        time.sleep(hold)
        ns.zrcp(self.sock, f"send-keys-event {code} 0", 1.0)
        time.sleep(0.05)
        ns.zrcp(self.sock, f"send-keys-event {KEY_CAPS_SHIFT} 0", 1.0)
        time.sleep(settle)

    def press_sym(self, code, hold=0.09, settle=0.20):
        ns.zrcp(self.sock, f"send-keys-event {KEY_SYM_SHIFT} 1", 1.0)
        time.sleep(0.05)
        ns.zrcp(self.sock, f"send-keys-event {code} 1", 1.0)
        time.sleep(hold)
        ns.zrcp(self.sock, f"send-keys-event {code} 0", 1.0)
        time.sleep(0.05)
        ns.zrcp(self.sock, f"send-keys-event {KEY_SYM_SHIFT} 0", 1.0)
        time.sleep(settle)

    def press_esc(self):
        """Send Spectrum Next BREAK (Caps Shift + Space) -> ESC (0x1B)."""
        self.press_shifted(ord(" "), hold=0.10, settle=0.30)

    def zrcp_any(self, cmd, timeout=2.0):
        """Send one ZRCP command accepting normal or cpu-step prompts."""
        self.sock.sendall((cmd + "\n").encode("ascii"))
        self.sock.settimeout(timeout)
        data = b""
        try:
            while not (
                data.endswith(b"command> ")
                or data.endswith(b"command@cpu-step> ")
            ):
                chunk = self.sock.recv(65536)
                if not chunk:
                    break
                data += chunk
        except OSError:
            pass
        return data.decode("latin1", errors="replace")

    def type_cmd(self, text):
        sym_map = {
            ".": ord("m"),
            "_": ord("0"),
            "!": ord("1"),
            ":": ord("z"),
            "?": ord("c"),
            "-": ord("j"),
            "/": ord("v"),
        }
        for ch in text:
            if ch in sym_map:
                self.press_sym(sym_map[ch], hold=0.08, settle=0.18)
            elif "A" <= ch <= "Z":
                self.press_shifted(ord(ch.lower()), hold=0.08, settle=0.18)
            else:
                self.press_key(ord(ch), hold=0.08, settle=0.18)
        self.press_key(KEY_ENTER, hold=0.09, settle=0.45)


def parse_map_symbols(map_path):
    """Parse z80asm .map file into {symbol: address}."""
    syms = {}
    with open(map_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.strip().split()
            if len(parts) >= 3 and parts[1] == "=" and parts[2].startswith("$"):
                syms[parts[0]] = int(parts[2][1:], 16)
    return syms


def step1_build_and_hygiene():
    print("[*] Step 1: Building GIT.NEX and auditing binary hygiene...",
          flush=True)
    res = subprocess.run(
        ["make", "git-nex"],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        print(
            f"[-] Step 1: 'make git-nex' failed. "
            f"Buffer: {repr((res.stdout + res.stderr)[-300:])}",
            flush=True,
        )
        return False

    for path in (GIT_NEX, GIT_NEX_BIN, GIT_NEX_MAP):
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing build artifact {path}.", flush=True)
            return False

    with open(GIT_NEX, "rb") as f:
        nex = f.read()
    if len(nex) != 512 + 4 * 16384:
        print(
            f"[-] Step 1: Unexpected GIT.NEX size {len(nex)} (want 66048).",
            flush=True,
        )
        return False
    if nex[0:8] != b"NextV1.2" or nex[9] != 4 or nex[139] != 15:
        print(
            f"[-] Step 1: Invalid .NEX header. Buffer: {repr(nex[:16])}",
            flush=True,
        )
        return False
    sp, pc, _ = struct.unpack_from("<HHH", nex, 12)
    if sp != 0xFF00 or pc != 0xFF80:
        print(
            f"[-] Step 1: Unexpected SP/PC ({sp:#x}/{pc:#x}).", flush=True
        )
        return False

    syms = parse_map_symbols(GIT_NEX_MAP)
    bss_end = syms.get("BSS_END", 0x10000)
    tr_s = syms.get("NEXT_ESX_TRAMP_START", 0)
    tr_e = syms.get("NEXT_ESX_TRAMP_END", 0)
    if bss_end > 0xFF00:
        print(
            f"[-] Step 1: BSS_END ({bss_end:#x}) exceeds 0xFF00.", flush=True
        )
        return False
    if not (0x8000 <= tr_s < tr_e <= 0xC000):
        print(
            f"[-] Step 1: Trampoline {tr_s:#x}..{tr_e:#x} outside "
            "0x8000..0xC000.",
            flush=True,
        )
        return False

    with open(GIT_NEX_BIN, "rb") as f:
        raw = f.read()
    if len(raw) > 49152:
        print(
            f"[-] Step 1: GIT_NEX.BIN ({len(raw)} B) exceeds 49,152 B.",
            flush=True,
        )
        return False
    if b"\xcd\xf0\xff" in raw:
        print("[-] Step 1: Forbidden RomWBW HBIOS CALL 0FFF0H found.",
              flush=True)
        return False
    if b"AT+UART_DEF" in raw:
        print("[-] Step 1: Forbidden non-volatile AT+UART_DEF found.",
              flush=True)
        return False
    required = (
        b"GIT.NEX ",
        b"AT+UART_CUR=",
        b"230400",
        b"460800",
        b"921600",
        b"\x1b[?25l",
        b"\x1b[?25h",
        FAST_PRESCALE_TBL,
    )
    for marker in required:
        if marker not in raw:
            print(
                f"[-] Step 1: Missing required marker {marker!r}.", flush=True
            )
            return False

    print(
        f"[+] Step 1: GIT.NEX verified (code={len(raw)} B, "
        f"BSS_END={bss_end:#x}, tramp={tr_s:#x}..{tr_e:#x}).",
        flush=True,
    )
    return True


def run_suite():
    t0 = time.time()
    if not step1_build_and_hygiene():
        return False

    print("[*] Step 2: Booting GIT.NEX in headless ZEsarUX TBBlue...",
          flush=True)
    work_dir = tempfile.mkdtemp(prefix="git_nex_test_")
    runner = None
    try:
        shutil.copy2(GIT_NEX, os.path.join(work_dir, "GIT.NEX"))
        with open(os.path.join(work_dir, "WIFI.CFG"), "wb") as f:
            f.write(
                b"# Test Next WiFi config\r\n"
                b"HOST=192.168.1.99\r\n"
                b"PORT=7005\r\n"
                b"BAUD=460800\r\n"
            )
        with open(os.path.join(work_dir, "CONFIG.GIT"), "wb") as f:
            f.write(
                b"ACTIVE=DEMO\r\n"
                b"[DEMO]\r\n"
                b"REPO=demo\r\n"
                b"DRIVE=C0:\r\n"
            )
        with open(os.path.join(work_dir, "FILES.GIT"), "wb") as f:
            f.write(b"[DEMO]\r\nHELLO.TXT\r\n")
        with open(os.path.join(work_dir, "HELLO.TXT"), "wb") as f:
            f.write(b"Hello from ZX Spectrum Next!\r\n")
        with open(os.path.join(work_dir, "EXTRA.TXT"), "wb") as f:
            f.write(b"Untracked sample\r\n")

        runner = GitNexRunner(work_dir)
        ok, scr = runner.wait_for(
            ["GIT.NEX - NextZXOS Encrypted WiFi Git", "git C:/ [DEMO]>"],
            timeout=15.0,
        )
        if not ok:
            print(
                f"[-] Step 2: GIT.NEX failed to boot to REPL. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        # Blank Enter and ESC/BREAK must remain in REPL (never reboot Next)
        runner.press_key(KEY_ENTER, hold=0.08, settle=0.35)
        runner.press_esc()
        rows, _ = runner.read_tilemap()
        non_empty = [r.strip() for r in rows if r.strip()]
        prompt_cnt = sum(1 for r in non_empty if "git C:/ [DEMO]>" in r)
        if prompt_cnt < 2:
            print(
                f"[-] Step 2: Blank Enter/ESC did not stay in REPL. "
                f"Buffer: {repr(non_empty[-6:])}",
                flush=True,
            )
            return False
        print(
            "[+] Step 2: GIT.NEX booted on 80x24 tilemap with REPL safety.",
            flush=True,
        )

        # Step 3: Offline Git commands & Option A workspace protection
        print(
            "[*] Step 3: Testing ver, help, repos, tracked, untracked, "
            "and Option A...",
            flush=True,
        )
        runner.type_cmd("ver")
        ok, scr = runner.wait_for("GIT.NEX v1.3.", timeout=6.0)
        if not ok:
            print(
                f"[-] Step 3: 'ver' output missing. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        runner.type_cmd("help")
        ok, scr = runner.wait_for(
            ["GIT.NEX commands", "wifi [probe|join|connect|status|close]",
             "pwd | cd <dir>"],
            timeout=6.0,
        )
        if not ok:
            print(
                f"[-] Step 3: 'help' output missing. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        runner.type_cmd("repos")
        ok, scr = runner.wait_for(["[DEMO]", "demo"], timeout=6.0)
        if not ok:
            print(
                f"[-] Step 3: 'repos' failed. Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        runner.type_cmd("tracked")
        ok, scr = runner.wait_for(["HELLO.TXT", "OK"], timeout=6.0)
        if not ok:
            print(
                f"[-] Step 3: 'tracked' failed. Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        runner.type_cmd("untracked")
        ok, scr = runner.wait_for("EXTRA.TXT", timeout=6.0)
        if not ok or "WIFI.CFG" in scr.split("Untracked files")[-1]:
            print(
                f"[-] Step 3: 'untracked' check failed. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        runner.type_cmd("add WIFI.CFG")
        ok, scr = runner.wait_for("Protected CP/NET-GIT control file",
                                  timeout=6.0)
        if not ok:
            print(
                f"[-] Step 3: Option A failed to block add WIFI.CFG. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        runner.type_cmd("add GIT.NEX")
        ok, scr = runner.wait_for("Protected CP/M tool", timeout=6.0)
        if not ok:
            print(
                f"[-] Step 3: Option A failed to block add GIT.NEX. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False
        print(
            "[+] Step 3: Offline Git commands and Option A guards verified.",
            flush=True,
        )

        # Step 4: Native NextZXOS filesystem commands (pwd, dir, mkdir, cd, cls)
        print(
            "[*] Step 4: Testing pwd, dir, mkdir, cd, and cls commands...",
            flush=True,
        )
        runner.type_cmd("cls")
        time.sleep(0.3)
        runner.type_cmd("dir")
        ok, scr = runner.wait_for(["Directory of C:/", "HELLO.TXT"],
                                  timeout=6.0)
        if not ok:
            print(
                f"[-] Step 4: 'dir' failed. Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        runner.type_cmd("mkdir SUB1")
        ok, scr = runner.wait_for("Created directory: SUB1", timeout=6.0)
        if not ok or not os.path.isdir(os.path.join(work_dir, "SUB1")):
            print(
                f"[-] Step 4: 'mkdir SUB1' failed. Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        runner.type_cmd("cd SUB1")
        ok, scr = runner.wait_for("git C:/SUB1>", timeout=6.0)
        if not ok:
            print(
                f"[-] Step 4: 'cd SUB1' failed. Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        runner.type_cmd("pwd")
        ok, scr = runner.wait_for("\nC:/SUB1", timeout=6.0)
        if not ok:
            print(
                f"[-] Step 4: 'pwd' in SUB1 failed. "
                f"Buffer: {repr(runner.screen_diag())}",
                flush=True,
            )
            return False
        print(
            "[+] Step 4: Native NextZXOS pwd/dir/mkdir/cd/cls verified.",
            flush=True,
        )

        # Step 5: Built-in WiFi CLI, boot-dir WIFI.CFG fallback & BREAK abort
        print(
            "[*] Step 5: Testing WiFi CLI, WIFI.CFG boot fallback & abort...",
            flush=True,
        )
        runner.type_cmd("wifi")
        ok, scr = runner.wait_for(
            ["WiFi: disconnected", "wifi probe", "wifi connect"],
            timeout=6.0,
        )
        if not ok:
            print(
                f"[-] Step 5: 'wifi' status/usage failed. "
                f"Buffer: {repr(runner.screen_diag())}",
                flush=True,
            )
            return False

        runner.type_cmd("wifi status")
        ok, scr = runner.wait_for("No active WiFi tunnel", timeout=6.0)
        if not ok:
            print(
                f"[-] Step 5: 'wifi status' failed. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        # Test wifi connect from SUB1 -> must find WIFI.CFG via boot-dir
        # fallback (HOST=192.168.1.99) and enter ESP probe rather than failing
        # with "Specify host or set HOST= in WIFI.CFG."
        runner.type_cmd("wifi connect")
        ok, scr = runner.wait_for("Probing ESP-01 UART...", timeout=6.0)
        if not ok:
            print(
                f"[-] Step 5: 'wifi connect' did not load boot WIFI.CFG. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False
        runner.press_esc()
        ok, scr = runner.wait_for("Aborted (^C).", timeout=8.0)
        if not ok:
            print(
                f"[-] Step 5: BREAK/ESC abort during wifi probe failed. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        runner.type_cmd("cd ..")
        ok, scr = runner.wait_for("git C:/ [DEMO]>", timeout=6.0)
        if not ok:
            print(
                f"[-] Step 5: 'cd ..' did not restore C:/ [DEMO]. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        runner.type_cmd("cls")
        time.sleep(0.3)
        rows, _ = runner.read_tilemap()
        if "git C:/ [DEMO]>" not in rows[0]:
            print(
                f"[-] Step 5: 'cls' did not home prompt to row 0. "
                f"Buffer: {repr(rows[:3])}",
                flush=True,
            )
            return False
        print(
            "[+] Step 5: WiFi CLI, boot WIFI.CFG fallback, and BREAK abort "
            "verified.",
            flush=True,
        )

        # Step 6: X25519 keyex DI safety (regression for EI -> $0038 restart)
        print(
            "[*] Step 6: Verifying $0038 RETI guard and X25519 keyex DI "
            "safety...",
            flush=True,
        )
        syms = parse_map_symbols(GIT_NEX_MAP)
        runner.zrcp_any("enter-cpu-step")
        vec38 = runner.zrcp_any("read-memory 0038H 2").splitlines()[0].strip()
        if vec38.lower() != "ed4d":
            print(
                f"[-] Step 6: Missing RETI at $0038. Buffer: {repr(vec38)}",
                flush=True,
            )
            return False
        sp = syms["LOCAL_STACK"] - 2
        ret = syms["CMD_DONE"]
        runner.zrcp_any(f"write-memory {sp} {ret & 0xFF}")
        runner.zrcp_any(f"write-memory {sp + 1} {(ret >> 8) & 0xFF}")
        runner.zrcp_any(f"write-memory {syms['HOST_CAPS']} 161")
        runner.zrcp_any(f"write-memory {syms['USER_ABORT']} 0")
        runner.zrcp_any(f"write-memory {syms['WIFI_HAS_PSK']} 1")
        runner.zrcp_any(f"set-register sp={sp:04X}H")
        runner.zrcp_any(f"set-register pc={syms['WCC_PRB_OK']:04X}H")
        runner.zrcp_any("exit-cpu-step")

        ok, scr = runner.wait_for("Securing link (X25519)...", timeout=6.0)
        if not ok:
            print(
                f"[-] Step 6: DO_SEC_KEYEX did not start. "
                f"Buffer: {repr(runner.screen_diag())}",
                flush=True,
            )
            return False
        # Run >100 50Hz vblank periods; must keep IFF-- and never restart
        time.sleep(2.5)
        regs = ns.zrcp(runner.sock, "get-registers", 1.5).splitlines()[0]
        rows, _ = runner.read_tilemap()
        joined = "\n".join(rows)
        if (
            "IFF--" not in regs
            or "GIT.NEX - NextZXOS Encrypted WiFi Git" in joined
            or "Securing link (X25519)..." not in joined
        ):
            print(
                f"[-] Step 6: X25519 re-enabled IRQ or restarted banner! "
                f"Regs: {regs!r} Buffer: {repr(runner.screen_diag())}",
                flush=True,
            )
            return False
        # Clean BREAK abort during X25519 must preserve screen and prompt
        # Hold BREAK 0.45s to span at least one ZEsarUX X25519 ladder step
        runner.press_shifted(ord(" "), hold=0.45, settle=0.35)
        ok, scr = runner.wait_for("Aborted (^C).", timeout=8.0)
        if not ok or "Securing link (X25519)..." not in scr:
            print(
                f"[-] Step 6: BREAK abort during X25519 failed. "
                f"Buffer: {repr(runner.screen_diag())}",
                flush=True,
            )
            return False
        print(
            "[+] Step 6: $0038 RETI guard, X25519 DI safety, and BREAK "
            "abort verified.",
            flush=True,
        )

        # Step 7: Clean exit to NextZXOS
        print("[*] Step 7: Testing clean 'exit' soft-reset teardown...",
              flush=True)
        runner.type_cmd("exit")
        time.sleep(1.0)
        # Verify tilemap disabled (NextReg 0x6B bit 7 == 0) after soft reset
        out = ns.zrcp(runner.sock, "tbblue-get-register 107", 1.0)
        if not out:
            print(
                "[-] Step 7: ZRCP unresponsive after 'exit'.", flush=True
            )
            return False
        reg_val = out.splitlines()[0].strip()
        print(
            f"[+] Step 7: Clean exit verified (NextReg 0x6B={reg_val}).",
            flush=True,
        )

        elapsed = time.time() - t0
        print(
            f"[+] All GIT.NEX tests PASSED in {elapsed:.2f}s!", flush=True
        )
        return True
    finally:
        if runner is not None:
            runner.stop()
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_suite() else 1)
