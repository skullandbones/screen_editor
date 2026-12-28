#!/usr/bin/env python3
"""test_next_native_plugins.py - Headless ZEsarUX E2E test for SE.NEX plugins.

Validates the native ZX Spectrum Next (NextZXOS) SE.NEX Plugin Manager and
dynamic/resident plugin execution across 4K/8K/32K TPA and Far RAM classes:

  1. Stage workspace-local MMC image with SE.NEX, PLUGIN.PRL, PLUGIN.CFG,
     HELPNEXT.OVL, WORDCNT.OVL, ROT13.PRL, BEAUTIFY.PRL, MARKDOWN.PRL,
     ASMCONV.PRL, DIFF.PRL, FILEMGR.PRL, Z80ASM.PRL, Z80DBG.PRL, SECZ80.PRL,
     and SAMPLE.TXT under C:/SE/NATIVE/.
  2. Boot ZEsarUX TBBlue via NextZXOS autoexec.bas into SE.NEX Splash Screen;
     verify 'Plugin System : [Operational]' (PLUGIN.PRL autoloaded cleanly).
  3. Open Plugin Manager ('P'); verify all 5 DYNAMIC slots display real peeked
     metadata (version, byte size, exec mode) from PEEK_DEFERRED_HEADER.
  4. Toggle Slot 0 (WORDCNT.OVL) DYNAMIC -> RESIDENT ('M'), verify About ('A'),
     and save PLUGIN.CFG ('S').
  5. Load ASMCONV.PRL into Slot 5 via interactive Load Plugin browser ('L'),
     then unload Slot 5 ('U' + 'Y') and verify '[Free]'.
  6. Exit Plugin Manager (ESC) and open SAMPLE.TXT in editor ('O').
  7. Execute WORDCNT.OVL from Ctrl+P popup and verify document statistics.
  8. Execute ROT13.PRL (4K TPA) from Ctrl+P and verify document mutation.
  9. Execute BEAUTIFY.PRL (8K TPA) from Ctrl+P and verify clean return.
  10. Execute MARKDOWN.PRL (8K Far) from Ctrl+P and verify Markdown view.
  11. Execute FILEMGR.PRL (32K Far) from Ctrl+P and verify real KB file sizes.
  12. Verify HELPNEXT.OVL (Ctrl+K) and host-side PLUGIN.CFG persistence.

Adheres strictly to AGENTS.md Rules 1, 9, and 10.
"""

import argparse
import os
import struct
import subprocess
import sys
import tempfile
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, SCRIPT_DIR)
sys.path.insert(0, os.path.join(PROJECT_DIR, "tools"))

import next_cpm_setup as ns  # noqa: E402
from test_nextcpm_regression import NextCpmEmulator  # noqa: E402

TEMPLATE = os.path.join(
    PROJECT_DIR, "..", "..", "tools", "zesarux", "tbblue.mmc"
)
MMC_DEFAULT = os.path.join(PROJECT_DIR, "disks", "tbblue_nex_plug.mmc")
SE_NEX = os.path.join(PROJECT_DIR, "SE.NEX")
PLUGINS_DIR = os.path.join(PROJECT_DIR, "plugins")
DEFAULT_PORT = 10095

# TBBlue Zone 0 offset for Bank 5 high 8KB page (Page 11 tilemap VRAM):
# 0x40000 (256 KB ROM/sys) + 11 * 8192 (0x16000) = 0x56000 (352,256).
TILEMAP_ZONE0_OFFSET = 352256
TILEMAP_BYTES = 24 * 80 * 2

KEY_CAPS_SHIFT = 133
KEY_SYM_SHIFT = 137

STAGED_PLUGINS = [
    "PLUGIN.PRL",
    "HELPNEXT.OVL",
    "WORDCNT.OVL",
    "ROT13.PRL",
    "BEAUTIFY.PRL",
    "MARKDOWN.PRL",
    "ASMCONV.PRL",
    "DIFF.PRL",
    "FILEMGR.PRL",
    "Z80ASM.PRL",
    "Z80DBG.PRL",
    "SECZ80.PRL",
]


def mtools_run(*args, check=False):
    """Run an mtools command with MTOOLS_SKIP_CHECK=1."""
    ns._ensure_mtools_path()
    env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
    return subprocess.run(
        list(args),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=check,
    )


def make_autoexec_lines(path, lines):
    """Write a PLUS3DOS NextBASIC autoexec.bas with numbered command lines."""
    body = bytearray()
    for idx, text in enumerate(lines, 1):
        line_num = idx * 10
        raw = (" " + text + "\r").encode("latin1")
        body += struct.pack(">H", line_num) + struct.pack("<H", len(raw)) + raw
    hdr = bytearray(128)
    hdr[0:8] = b"PLUS3DOS"
    hdr[8] = 0x1A
    hdr[9] = 1
    struct.pack_into("<I", hdr, 11, 128 + len(body))
    struct.pack_into("<H", hdr, 16, len(body))
    struct.pack_into("<H", hdr, 18, 10)
    struct.pack_into("<H", hdr, 20, len(body))
    hdr[127] = sum(hdr[:127]) & 0xFF
    with open(path, "wb") as fp:
        fp.write(bytes(hdr) + bytes(body))


class NextNativeEmulator(NextCpmEmulator):
    """Headless ZEsarUX TBBlue harness reading SE.NEX tilemap VRAM directly."""

    def __init__(self, mmc, port=DEFAULT_PORT):
        super().__init__(mmc, port=port)
        self.tm_bin = os.path.join(
            tempfile.gettempdir(), f"se_nex_tm_{port}.bin"
        )
        # Synchronize ZRCP stream after initial banner + hard-reset-cpu
        ns.zrcp(self.sock, "get-version", timeout=2.0)

    def screen_rows(self):
        """Read 80x24 characters directly from TBBlue SRAM Page 11."""
        if os.path.exists(self.tm_bin):
            os.remove(self.tm_bin)
        ns.zrcp(self.sock, "set-memory-zone 0", timeout=2.0)
        ns.zrcp(
            self.sock,
            f"save-binary {self.tm_bin} {TILEMAP_ZONE0_OFFSET} "
            f"{TILEMAP_BYTES}",
            timeout=3.0,
        )
        ns.zrcp(self.sock, "set-memory-zone -1", timeout=2.0)
        if not os.path.exists(self.tm_bin):
            return []
        with open(self.tm_bin, "rb") as fp:
            data = fp.read()
        rows = []
        for r in range(24):
            chars = []
            for c in range(80):
                idx = (r * 80 + c) * 2
                if idx < len(data):
                    ch = data[idx]
                    chars.append(chr(ch) if 32 <= ch < 127 else " ")
                else:
                    chars.append(" ")
            rows.append("".join(chars).rstrip())
        return rows

    def screen(self):
        """Return full 80x24 tilemap text joined by newlines."""
        return "\n".join(self.screen_rows())

    def wait_for(self, needles, timeout=30, poll=0.7, abort_on=None):
        """Poll tilemap until all needle strings appear."""
        if isinstance(needles, str):
            needles = [needles]
        deadline = time.time() + timeout
        text = ""
        while time.time() < deadline:
            text = self.screen()
            if all(n in text for n in needles):
                return True, text
            time.sleep(poll)
        return False, text

    def press_key(self, ch, wait=1.2):
        """Send a single ASCII keystroke via ZRCP."""
        code = ord(ch) if isinstance(ch, str) else ch
        ns.zrcp(self.sock, f"send-keys-ascii 150 {code}")
        time.sleep(wait)

    def type_text(self, text, step_wait=0.35):
        """Type printable ASCII characters cleanly."""
        for ch in text:
            self.press_key(ch, wait=step_wait)

    def press_chord(self, keys, hold=0.25, wait=1.4):
        """Press and release a modifier+key chord."""
        for k in keys[:-1]:
            ns.zrcp(self.sock, f"send-keys-event {k} 1 1")
        time.sleep(0.15)
        ns.zrcp(self.sock, f"send-keys-event {keys[-1]} 1 1")
        time.sleep(hold)
        ns.zrcp(self.sock, f"send-keys-event {keys[-1]} 0 1")
        time.sleep(0.1)
        for k in reversed(keys[:-1]):
            ns.zrcp(self.sock, f"send-keys-event {k} 0 1")
        time.sleep(wait)

    def press_esc(self, wait=1.5):
        """Send BREAK/ESC (Caps Shift + Space)."""
        self.press_chord([KEY_CAPS_SHIFT, 32], wait=wait)

    def press_down(self, wait=0.7):
        """Send Down Arrow (Caps Shift + '6')."""
        self.press_chord([KEY_CAPS_SHIFT, 54], wait=wait)

    def press_ctrl(self, letter, wait=1.8):
        """Send EXTEND+<letter> (Caps Shift + Symbol Shift + letter)."""
        self.press_chord(
            [KEY_CAPS_SHIFT, KEY_SYM_SHIFT, ord(letter.lower())], wait=wait
        )

    def stop(self):
        """Shut down ZEsarUX and remove temporary tilemap file."""
        super().stop()
        if os.path.exists(self.tm_bin):
            try:
                os.remove(self.tm_bin)
            except OSError:
                pass


def stage_mmc(mmc_path):
    """Prepare isolated workspace-local MMC with SE.NEX, plugins & fixtures."""
    if not os.path.isfile(TEMPLATE):
        return False, f"Golden tbblue.mmc missing: {TEMPLATE}"
    if not os.path.isfile(SE_NEX):
        return False, f"SE.NEX missing: {SE_NEX}"
    for name in STAGED_PLUGINS:
        p = os.path.join(PLUGINS_DIR, name)
        if not os.path.isfile(p):
            return False, f"Missing plugin binary: {p}"

    os.makedirs(os.path.dirname(mmc_path), exist_ok=True)
    if os.path.exists(mmc_path):
        os.remove(mmc_path)
    subprocess.run(["cp", "--sparse=always", TEMPLATE, mmc_path], check=True)
    os.chmod(mmc_path, 0o644)

    target = f"{mmc_path}@@1M"
    with tempfile.TemporaryDirectory() as tmp:
        ini = os.path.join(tmp, "config.ini")
        with open(ini, "wb") as fp:
            fp.write(ns.CONFIG_INI)
        mtools_run(
            "mcopy", "-o", "-i", target, ini, "::/machines/next/config.ini",
            check=True,
        )

        bas = os.path.join(tmp, "autoexec.bas")
        make_autoexec_lines(bas, [".cd /SE/NATIVE", ".nexload SE.NEX"])
        mtools_run(
            "mcopy", "-o", "-i", target, bas, "::/nextzxos/autoexec.bas",
            check=True,
        )

        cfg = os.path.join(tmp, "PLUGIN.CFG")
        with open(cfg, "wb") as fp:
            fp.write(
                b"SLOT0=WORDCNT.OVL,DYNAMIC\r\n"
                b"SLOT1=ROT13.PRL,DYNAMIC\r\n"
                b"SLOT2=BEAUTIFY.PRL,DYNAMIC\r\n"
                b"SLOT3=MARKDOWN.PRL,DYNAMIC\r\n"
                b"SLOT4=FILEMGR.PRL,DYNAMIC\r\n"
                b"SLOT5=\r\n"
                b"SLOT6=\r\n"
                b"SLOT7=\r\n"
            )

        sample = os.path.join(tmp, "SAMPLE.TXT")
        with open(sample, "wb") as fp:
            fp.write(b"# Hello Next Native\r\nAlpha beta gamma\r\n")

        mtools_run("mmd", "-D", "s", "-i", target, "::/SE")
        mtools_run("mmd", "-D", "s", "-i", target, "::/SE/NATIVE")

        files = [SE_NEX, cfg, sample] + [
            os.path.join(PLUGINS_DIR, n) for n in STAGED_PLUGINS
        ]
        for src in files:
            mtools_run(
                "mcopy", "-o", "-i", target, src, "::/SE/NATIVE/", check=True
            )
    return True, ""


def run_suite(mmc_path, port):
    """Execute 12-step headless SE.NEX Plugin Manager E2E verification."""
    t0 = time.time()

    # Step 1: Stage workspace-local MMC image
    print("[*] Step 1: Staging workspace-local Next MMC image...", flush=True)
    ok, err = stage_mmc(mmc_path)
    if not ok:
        print(f"[-] Step 1: MMC staging failed: {err}. Buffer: ''", flush=True)
        return False
    print(f"[+] Step 1: Staged SE.NEX and {len(STAGED_PLUGINS)} plugins on "
          f"{os.path.basename(mmc_path)}.", flush=True)

    emu = None
    try:
        # Step 2: Boot SE.NEX and verify Splash & Plugin System Operational
        print("[*] Step 2: Booting SE.NEX in ZEsarUX TBBlue...", flush=True)
        emu = NextNativeEmulator(mmc_path, port=port)
        ok, scr = emu.wait_for(
            ["SE - Screen Editor", "Plugin System : [Operational]"],
            timeout=45,
        )
        if not ok:
            print(f"[-] Step 2: Splash/Plugin System not operational. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        print("[+] Step 2: SE.NEX booted cleanly with Plugin System "
              "[Operational].", flush=True)

        # Step 3: Open Plugin Manager and verify PEEK_DEFERRED_HEADER metadata
        print("[*] Step 3: Opening Plugin Manager ('P') & checking metadata...",
              flush=True)
        emu.press_key("p", wait=1.5)
        ok, scr = emu.wait_for(
            [
                "SE - Plugin Manager",
                "Loaded: [5/16]",
                "WORDCNT", "1417B",
                "ROT13", "734B",
                "BEAUTIFY", "4048B",
                "MARKDOWN", "6722B",
                "FILEMGR", "15416B",
            ],
            timeout=12,
        )
        if not ok:
            print(f"[-] Step 3: Plugin Manager or peeked metadata missing. "
                  f"Buffer: {repr(scr)}", flush=True)
            return False
        print("[+] Step 3: Plugin Manager displayed real version/size/mode "
              "for all 5 DYNAMIC slots.", flush=True)

        # Step 4: Toggle Mode (M), About (A), Save PLUGIN.CFG (S)
        print("[*] Step 4: Testing [M]ode toggle, [A]bout, and [S]ave CFG...",
              flush=True)
        emu.press_key("m", wait=2.0)
        ok, scr = emu.wait_for(["WORDCNT", "[RESIDENT]", "Bank 0Ah"], timeout=8)
        if not ok:
            print(f"[-] Step 4: Mode toggle DYNAMIC->RESIDENT failed. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        emu.press_key("a", wait=1.5)
        ok, scr = emu.wait_for("Word & Character Count Plugin", timeout=8)
        if not ok:
            print(f"[-] Step 4: WORDCNT About modal failed. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        emu.press_key(" ", wait=1.5)
        emu.press_key("s", wait=2.0)
        ok, scr = emu.wait_for("[Saved to PLUGIN.CFG]", timeout=8)
        if not ok:
            print(f"[-] Step 4: Save PLUGIN.CFG popup failed. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        emu.press_key(" ", wait=1.5)
        print("[+] Step 4: Mode toggle, About modal, and Save PLUGIN.CFG "
              "verified.", flush=True)

        # Step 5: Interactive [L]oad ASMCONV.PRL into Slot 5 & [U]nload
        print("[*] Step 5: Testing interactive [L]oad and [U]nload...",
              flush=True)
        for _ in range(5):
            emu.press_down(wait=0.55)
        emu.press_key("l", wait=1.8)
        ok, scr = emu.wait_for(
            ["LOAD PLUGIN", "ASMCONV.PRL", "C:/SE/NATIVE/"], timeout=10
        )
        if not ok:
            print(f"[-] Step 5: Load Plugin browser failed. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        emu.type_text("ASMCONV.PRL")
        emu.press_key(13, wait=2.5)
        ok, scr = emu.wait_for(
            ["Loaded: [6/16]", "ASMCONV", "4739B", "FAR (8KB)"], timeout=10
        )
        if not ok:
            print(f"[-] Step 5: Loading ASMCONV.PRL failed. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        emu.press_key("u", wait=1.5)
        ok, scr = emu.wait_for(["Unload Plugin", "Unload Slot 05?"], timeout=8)
        if not ok:
            print(f"[-] Step 5: Unload confirmation prompt failed. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        emu.press_key("y", wait=2.0)
        ok, scr = emu.wait_for(
            ["Loaded: [5/16]", "[05] (empty slot)"], timeout=10
        )
        if not ok:
            print(f"[-] Step 5: Unloading Slot 5 failed. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        print("[+] Step 5: Interactive [L]oad and [U]nload verified cleanly.",
              flush=True)

        # Step 6: Exit Plugin Manager & open SAMPLE.TXT in editor
        print("[*] Step 6: Returning to Splash & opening SAMPLE.TXT...",
              flush=True)
        emu.press_esc(wait=1.8)
        ok, scr = emu.wait_for("SE - Screen Editor", timeout=10)
        if not ok:
            print(f"[-] Step 6: Failed to return to Splash. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        emu.press_key("o", wait=1.8)
        ok, scr = emu.wait_for("SAMPLE.TXT", timeout=10)
        if not ok:
            print(f"[-] Step 6: Open browser did not list SAMPLE.TXT. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        emu.type_text("SAMPLE.TXT")
        emu.press_key(13, wait=2.0)
        ok, scr = emu.wait_for(
            ["# Hello Next Native", "C:SAMPLE.TXT"], timeout=10
        )
        if not ok:
            print(f"[-] Step 6: Failed to open SAMPLE.TXT. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        print("[+] Step 6: Opened SAMPLE.TXT in editor.", flush=True)

        # Step 7: Run WORDCNT.OVL (Slot 0 RESIDENT) from Ctrl+P
        print("[*] Step 7: Running WORDCNT.OVL from editor Ctrl+P...",
              flush=True)
        emu.press_ctrl("p", wait=1.8)
        ok, scr = emu.wait_for("Plugins for Editor (Run Plugin)", timeout=10)
        if not ok:
            print(f"[-] Step 7: Editor Ctrl+P popup failed. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        emu.press_key(13, wait=2.0)
        ok, scr = emu.wait_for(
            ["Total Lines      : 00002", "Total Words      : 00007"],
            timeout=10,
        )
        if not ok:
            print(f"[-] Step 7: WORDCNT.OVL statistics mismatch. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        emu.press_key(" ", wait=1.8)
        print("[+] Step 7: WORDCNT.OVL verified (2 lines, 7 words).",
              flush=True)

        # Step 8: Run ROT13.PRL (Slot 1 DYNAMIC 4K TPA) from reopened Ctrl+P
        print("[*] Step 8: Running ROT13.PRL (4K TPA) from Ctrl+P...",
              flush=True)
        emu.press_down(wait=0.7)
        emu.press_key(13, wait=2.0)
        ok, scr = emu.wait_for("ROT13 Cipher Applied", timeout=10)
        if not ok:
            print(f"[-] Step 8: ROT13.PRL popup missing. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        emu.press_key(" ", wait=1.8)
        ok, scr = emu.wait_for("# Uryyb Arkg Angvir", timeout=10)
        if not ok:
            print(f"[-] Step 8: ROT13 document mutation missing. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        print("[+] Step 8: ROT13.PRL mutated document cleanly.", flush=True)

        # Step 9: Run BEAUTIFY.PRL (Slot 2 DYNAMIC 8K TPA) from Ctrl+P
        print("[*] Step 9: Running BEAUTIFY.PRL (8K TPA) from Ctrl+P...",
              flush=True)
        emu.press_ctrl("p", wait=1.8)
        ok, scr = emu.wait_for("Plugins for Editor (Run Plugin)", timeout=10)
        if not ok:
            print(f"[-] Step 9: Ctrl+P popup did not open. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        for _ in range(2):
            emu.press_down(wait=0.55)
        emu.press_key(13, wait=2.2)
        ok, scr = emu.wait_for("Beautification Complete", timeout=10)
        if not ok:
            print(f"[-] Step 9: BEAUTIFY.PRL popup missing. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        emu.press_key(" ", wait=1.8)
        ok, scr = emu.wait_for("C:SAMPLE.TXT*", timeout=10)
        if not ok:
            print(f"[-] Step 9: Failed clean return after BEAUTIFY.PRL. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        print("[+] Step 9: BEAUTIFY.PRL (8K TPA) executed and returned "
              "cleanly.", flush=True)

        # Step 10: Run MARKDOWN.PRL (Slot 3 DYNAMIC 8K Far) from Ctrl+P
        print("[*] Step 10: Running MARKDOWN.PRL (8K Far) from Ctrl+P...",
              flush=True)
        emu.press_ctrl("p", wait=1.8)
        ok, scr = emu.wait_for("Plugins for Editor (Run Plugin)", timeout=10)
        if not ok:
            print(f"[-] Step 10: Ctrl+P popup did not open. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        for _ in range(3):
            emu.press_down(wait=0.55)
        emu.press_key(13, wait=2.2)
        ok, scr = emu.wait_for(["URYYB", "^K: Help screen"], timeout=10)
        if not ok:
            print(f"[-] Step 10: MARKDOWN.PRL did not render document. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        emu.press_key("q", wait=1.8)
        print("[+] Step 10: MARKDOWN.PRL (8K Far) rendered and exited.",
              flush=True)

        # Step 11: Run FILEMGR.PRL (Slot 4 DYNAMIC 32K Far) & verify real KB
        print("[*] Step 11: Running FILEMGR.PRL (32K Far) & checking KB...",
              flush=True)
        emu.press_ctrl("p", wait=1.8)
        ok, scr = emu.wait_for("Plugins for Editor (Run Plugin)", timeout=10)
        if not ok:
            print(f"[-] Step 11: Ctrl+P popup did not open. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        for _ in range(4):
            emu.press_down(wait=0.55)
        emu.press_key(13, wait=3.0)
        ok, scr = emu.wait_for(
            ["[FILEMGR]", "Src:C0:", "SE      .NEX     65 KB",
             "FILEMGR .PRL     18 KB"],
            timeout=12,
        )
        if not ok:
            print(f"[-] Step 11: FILEMGR.PRL or real KB sizes missing. "
                  f"Buffer: {repr(scr)}", flush=True)
            return False
        emu.press_key("q", wait=1.8)
        print("[+] Step 11: FILEMGR.PRL (32K Far) rendered files with real "
              "KB sizes.", flush=True)

        # Step 12: Verify HELPNEXT.OVL (Ctrl+K) & host-side PLUGIN.CFG
        print("[*] Step 12: Checking HELPNEXT.OVL & saved PLUGIN.CFG...",
              flush=True)
        emu.press_ctrl("k", wait=2.2)
        ok, scr = emu.wait_for("EDITOR MODE KEYS", timeout=10)
        if not ok:
            print(f"[-] Step 12: HELPNEXT.OVL failed on Ctrl+K. "
                  f"Buffer: {repr(scr[-400:])}", flush=True)
            return False
        emu.press_key(" ", wait=1.2)
    finally:
        if emu is not None:
            emu.stop()

    target = f"{mmc_path}@@1M"
    res = subprocess.run(
        ["mtype", "-i", target, "::/SE/NATIVE/PLUGIN.CFG"],
        env=dict(os.environ, MTOOLS_SKIP_CHECK="1"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    cfg_raw = res.stdout
    if b"SLOT0=WORDCNT.OVL,RESIDENT\r\n" not in cfg_raw:
        print(f"[-] Step 12: Saved PLUGIN.CFG mismatch. "
              f"Buffer: {repr(cfg_raw)}", flush=True)
        return False
    print("[+] Step 12: HELPNEXT.OVL and CRLF PLUGIN.CFG verified.",
          flush=True)

    elapsed = time.time() - t0
    print(f"[+] All SE.NEX Native Plugin tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mmc", default=MMC_DEFAULT)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    return 0 if run_suite(args.mmc, args.port) else 1


if __name__ == "__main__":
    sys.exit(main())
