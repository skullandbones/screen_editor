#!/usr/bin/env python3
"""Prepare and launch a ZEsarUX ZX Spectrum Next MMC image for NextCPM.

Reaching the CP/M "A>" prompt on the emulated Next needs four things:

  1. A valid video timing in /machines/next/config.ini. The stock image
     has "timing=8", which makes the firmware wait forever on a monitor
     test card.
  2. The Digital Research CP/M 3 system files (cpm3bin_unix.zip) in
     C:/NEXTZXOS/CPM. They cannot be bundled and must be downloaded
     from http://www.cpm.z80.de/download/cpm3bin_unix.zip.
  3. An optional /nextzxos/autoexec.bas holding the single line ".cpm"
     so that boot skips the welcome pages and menu and starts CP/M.
  4. A hard reset after the MMC is attached, otherwise the emulated CPU
     executes empty memory. The "run" command sends it over ZRCP.

Usage:
  python3 tools/next_cpm_setup.py prepare --zip cpm3bin_unix.zip
  python3 tools/next_cpm_setup.py run [--headless --seconds 120]

The first CP/M start imports the system files (about 100 s emulated);
press SPACE when "Press SPACE to exit to NextZXOS" is shown, or simply
close and run again. Later starts reach "A>" directly.

Part of SE.COM / ZX Spectrum Next Modular Screen Editor Architecture.
"""

import argparse
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bmp_console_ocr  # noqa: E402

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
DEFAULT_MMC = os.path.join(PROJECT_DIR, "disks", "tbblue.mmc")
FAT_OFFSET = 1048576  # partition 1 starts at sector 2048
EMU_CANDIDATES = [
    os.path.join(PROJECT_DIR, "..", "..", "tools", "zesarux", "zesarux"),
    os.path.join(PROJECT_DIR, "tools", "zesarux", "zesarux"),
]
CONFIG_INI = b"ps2=0\r\ntiming=1\r\ndefault=0\r\n"
ZRCP_PORT = 10050


def find_emulator():
    """Locate the ZEsarUX binary in PATH or the bundled tools folder."""
    for base in [os.path.join(PROJECT_DIR, "..", "..", "tools", "fake_libs"),
                 os.path.join(PROJECT_DIR, "tools", "fake_libs")]:
        fl = os.path.abspath(base)
        if os.path.isdir(fl):
            cur = os.environ.get("LD_LIBRARY_PATH", "")
            if fl not in cur:
                os.environ["LD_LIBRARY_PATH"] = f"{fl}:{cur}" if cur else fl
            break
    found = shutil.which("zesarux") or shutil.which("ZEsarUX")
    if found:
        return found
    for cand in EMU_CANDIDATES:
        if os.path.isfile(cand):
            return os.path.abspath(cand)
    return None


def _ensure_mtools_path():
    for c in ["/home/ai_user/projects/yocto_agy/build/tmp-glibc/"
              "sysroots-components/x86_64/mtools-native/usr/bin"]:
        if os.path.isdir(c) and c not in os.environ.get("PATH", ""):
            os.environ["PATH"] = f"{c}:{os.environ.get('PATH', '')}"


def mtools(*args):
    """Run an mtools command against the MMC FAT partition."""
    _ensure_mtools_path()
    env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
    subprocess.run(list(args), check=True, env=env)


def make_autoexec(path, dot_cmd=".cpm"):
    """Write a PLUS3DOS NextBASIC file with one line: 10 <dot_cmd>."""
    line = (" " + dot_cmd + "\r").encode("latin1")
    body = struct.pack(">H", 10) + struct.pack("<H", len(line)) + line
    hdr = bytearray(128)
    hdr[0:8] = b"PLUS3DOS"
    hdr[8] = 0x1A
    hdr[9] = 1
    struct.pack_into("<I", hdr, 11, 128 + len(body))
    struct.pack_into("<H", hdr, 16, len(body))
    struct.pack_into("<H", hdr, 18, 10)
    struct.pack_into("<H", hdr, 20, len(body))
    hdr[127] = sum(hdr[:127]) & 0xFF
    with open(path, "wb") as f:
        f.write(bytes(hdr) + body)


def prepare(args):
    """Fix config.ini, install CP/M files and the autoexec.bas."""
    for c in ["/home/ai_user/projects/yocto_agy/build/tmp-glibc/"
              "sysroots-components/x86_64/mtools-native/usr/bin"]:
        if os.path.isdir(c) and c not in os.environ.get("PATH", ""):
            os.environ["PATH"] = f"{c}:{os.environ.get('PATH', '')}"
    if not (shutil.which("mcopy") and shutil.which("mdir")):
        print("[-] mtools (mcopy/mdir) not found in PATH.", flush=True)
        return 1
    mmc = args.mmc
    if not os.path.exists(mmc):
        base = args.base
        if not os.path.exists(base):
            print(f"[-] No MMC at {mmc} and no template {base}.",
                  flush=True)
            return 1
        os.makedirs(os.path.dirname(mmc), exist_ok=True)
        print(f"[*] Creating {mmc} from {base}...", flush=True)
        subprocess.run(["cp", "--sparse=always", base, mmc], check=True)
    target = f"{mmc}@@{FAT_OFFSET}"
    with tempfile.TemporaryDirectory() as tmp:
        ini = os.path.join(tmp, "config.ini")
        with open(ini, "wb") as f:
            f.write(CONFIG_INI)
        mtools("mcopy", "-o", "-i", target, ini,
               "::/machines/next/config.ini")
        print("[+] config.ini set to timing=1 (no test card).", flush=True)
        if args.zip:
            outdir = os.path.join(tmp, "cpm")
            with zipfile.ZipFile(args.zip) as z:
                z.extractall(outdir)
            names = sorted(os.listdir(outdir))
            for name in names:
                mtools("mcopy", "-o", "-i", target,
                       os.path.join(outdir, name), "::/nextzxos/cpm/")
            print(f"[+] Installed {len(names)} CP/M files into "
                  "C:/NEXTZXOS/CPM.", flush=True)
        else:
            print("[!] No --zip given: CP/M system files not installed.",
                  flush=True)
        for extra in args.add_file or []:
            mtools("mcopy", "-o", "-i", target, extra, "::/")
            print(f"[+] Copied {os.path.basename(extra)} to C:/ "
                  "(use IMPORT in CP/M).", flush=True)
        if args.autoexec == "cpm":
            bas = os.path.join(tmp, "autoexec.bas")
            make_autoexec(bas, ".cpm")
            mtools("mcopy", "-o", "-i", target, bas,
                   "::/nextzxos/autoexec.bas")
            print("[+] autoexec.bas set to '.cpm' (boot straight to "
                  "CP/M).", flush=True)
    return 0


def zrcp(sock, cmd, timeout=1.5):
    """Send one ZRCP command and return the text reply."""
    sock.sendall((cmd + "\n").encode())
    sock.settimeout(timeout)
    data = b""
    try:
        while not data.endswith(b"command> "):
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
    except OSError:
        pass
    return data.decode("latin1", "replace")


def type_line(sock, text):
    """Type text plus Enter with send-keys-ascii, in chunks of 8 keys.

    ZRCP drops keys beyond roughly 19 per command, so long lines are
    split and each chunk is allowed to finish before the next starts.
    """
    print(f"[*] Typing: {text!r}", flush=True)
    codes = [str(ord(c)) for c in text] + ["13"]
    for i in range(0, len(codes), 8):
        chunk = codes[i:i + 8]
        zrcp(sock, "send-keys-ascii 250 " + " ".join(chunk))
        time.sleep(0.9 * len(chunk) + 1.5)


def run(args):
    """Launch ZEsarUX on the MMC and hard reset so the firmware boots."""
    emu = find_emulator()
    if not emu:
        print("[-] ZEsarUX not found (PATH or tools/zesarux).", flush=True)
        return 1
    cmd = [emu, "--noconfigfile", "--machine", "TBBlue", "--enable-mmc",
           "--enable-divmmc", "--mmc-file", args.mmc,
           "--tbblue-autoconfigure-sd-already-asked",
           "--enable-remoteprotocol", "--remoteprotocol-port",
           str(ZRCP_PORT)]
    if args.headless:
        cmd += ["--vo", "null", "--ao", "null"]
    print("[*] Launching:", " ".join(cmd), flush=True)
    proc = subprocess.Popen(cmd)
    try:
        sock = None
        for _ in range(40):
            try:
                sock = socket.create_connection(("127.0.0.1", ZRCP_PORT),
                                                timeout=1)
                break
            except OSError:
                time.sleep(0.5)
        if sock is None:
            print("[-] ZRCP port did not open.", flush=True)
            return 1
        zrcp(sock, "")
        zrcp(sock, "hard-reset-cpu")
        print("[+] Hard reset sent; Next firmware booting.", flush=True)
        if args.headless:
            time.sleep(args.seconds)
            for n, line in enumerate(args.type or [], 1):
                type_line(sock, line)
                time.sleep(args.type_wait)
                if args.screen and args.shots:
                    shot = f"{args.screen}.{n}.bmp"
                    zrcp(sock, "save-screen " + shot, 3.0)
                    time.sleep(2)
                    rom = os.path.join(os.path.dirname(emu), "48.rom")
                    print(f"[+] Console after line {n} ({shot}):",
                          flush=True)
                    for row, text in bmp_console_ocr.ocr_bmp(shot, rom):
                        print(f"    {row:2d}| {text}", flush=True)
            if args.screen:
                zrcp(sock, "save-screen " + args.screen, 3.0)
                time.sleep(2)  # let the emulator finish writing
                print(f"[+] Screen saved to {args.screen}", flush=True)
                rom = os.path.join(os.path.dirname(emu), "48.rom")
                print("[+] Console text:", flush=True)
                for row, text in bmp_console_ocr.ocr_bmp(args.screen, rom):
                    print(f"    {row:2d}| {text}", flush=True)
        else:
            proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    pp = sub.add_parser("prepare", help="prepare the MMC image")
    pp.add_argument("--mmc", default=DEFAULT_MMC)
    pp.add_argument("--base", default=os.path.join(
        PROJECT_DIR, "..", "..", "tools", "zesarux", "tbblue.mmc"))
    pp.add_argument("--zip", help="path to cpm3bin_unix.zip")
    pp.add_argument("--autoexec", choices=["cpm", "keep"], default="cpm")
    pp.add_argument("--add-file", action="append",
                    help="copy a file to the card root (repeatable)")
    rp = sub.add_parser("run", help="launch the emulator")
    rp.add_argument("--mmc", default=DEFAULT_MMC)
    rp.add_argument("--headless", action="store_true")
    rp.add_argument("--seconds", type=int, default=120)
    rp.add_argument("--screen", help="save a BMP screenshot (headless)")
    rp.add_argument("--type", action="append",
                    help="type a line at the prompt (headless, repeatable)")
    rp.add_argument("--shots", action="store_true",
                    help="save and decode the screen after each typed line")
    rp.add_argument("--type-wait", type=int, default=10,
                    help="seconds to wait after each typed line")
    args = ap.parse_args()
    return prepare(args) if args.cmd == "prepare" else run(args)


if __name__ == "__main__":
    sys.exit(main())
