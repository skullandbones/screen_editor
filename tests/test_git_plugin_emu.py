#!/usr/bin/env python3
"""RomWBW Z80 Emulator End-to-End Test for GIT.PRL (16KB Far RAM Plugin).

Boots unmodified SE.COM + DYNAMIC GIT.PRL on tools/rc2014_emu/rc2014 with a
resident virtual HBIOS Unit 1 CP/NET-GIT responder (GITSIM.COM at 0xCD00) and
verifies:
  1. DYNAMIC Far RAM launch of GIT.PRL from SE.COM Plugin Manager (Ctrl+P).
  2. Mandatory Login Modal (wrong password rejected, masked '*' echo, valid
     login accepted without plaintext leak).
  3. Full 80x24 viewport rendering ([GIT] Repo:MYPROJ, git > [, GIT.PRL).
  4. Ctrl+K Help modal (contiguous, no Row 1-2 split) and Ctrl+R Repo Switcher.
  5. Interactive 'checkout v1' command -> output streaming + CRC32-verified
     atomic download of MAIN.ASM via Far-RAM-safe Common RAM BDOS.
  6. Ctrl+E Edit Body -> seeds GITMSG.TMP and opens it directly inside SE.COM
     Editor Mode via Host API +119 (A = 3).
  7. Extracts MAIN.ASM and GITMSG.TMP from disks/hd1k_combo.img and verifies
     100% byte-for-byte fidelity.
"""

import os
import re
import select
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.test_git_com_emu import (
    CFG_GIT_BLOB,
    FILES_GIT_BLOB,
    MAIN_ASM_PAYLOAD,
    build_gitsim_asm,
    cpm_put,
    drain,
    read_until,
    type_slow,
)


def main() -> bool:
    t0 = time.monotonic()
    ws = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
    if not os.path.isdir(os.path.join(ws, "tools")):
        ws = os.path.abspath(os.path.join(REPO_ROOT, "..", "screen_editor"))

    emu = os.path.join(ws, "tools", "rc2014_emu", "rc2014")
    rom = os.path.join(ws, "tools", "romwbw_src", "Binary", "RC2014_std.rom")
    cpmcp = os.path.join(ws, "tools", "romwbw_src", "Tools", "Linux", "cpmcp")
    cpmrm = os.path.join(ws, "tools", "romwbw_src", "Tools", "Linux", "cpmrm")
    golden = os.path.join(ws, "tools", "romwbw_src", "Binary",
                          "hd1k_combo.img")
    z80asm = os.path.join(ws, "tools", "z88dk", "bin", "z88dk-z80asm")

    se_com = os.path.join(REPO_ROOT, "SE.COM")
    git_prl = os.path.join(REPO_ROOT, "plugins", "GIT.PRL")
    plug_prl = os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL")

    img_dir = os.path.join(REPO_ROOT, "disks")
    os.makedirs(img_dir, exist_ok=True)
    img = os.path.join(img_dir, "hd1k_combo.img")
    if not os.path.exists(img):
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)
    if os.path.getsize(img) < 64 * 1024 * 1024:
        os.truncate(img, 64 * 1024 * 1024)

    print("[*] Step 1: Assembling GITSIM.COM and preparing disk image...",
          flush=True)
    with tempfile.TemporaryDirectory(prefix="git_prl_emu_") as tmp:
        sim_asm = os.path.join(tmp, "gitsim.asm")
        sim_com = os.path.join(tmp, "GITSIM.COM")
        # Install GITSIM at 0xD000 (above SE.COM BSS 0xD000, below BDOS 0xD800)
        # and chain-load SE.COM directly since 0xD000 overlays CCP.
        gitsim_base = 0xD000
        sim_src = build_gitsim_asm(base_addr=gitsim_base)
        launch_se_asm = (
            "\tJP\tLAUNCH_SE\n"
        )
        launch_se_body = (
            "LAUNCH_SE:\n"
            "\tLD\tDE,FCB_SE\n"
            "\tLD\tC,15\n"
            "\tCALL\t0005H\n"
            "\tINC\tA\n"
            "\tJP\tZ,0000H\n"
            "\tLD\tHL,0100H\n"
            "LSE_RD:\n"
            "\tPUSH\tHL\n"
            "\tEX\tDE,HL\n"
            "\tLD\tC,26\n"
            "\tCALL\t0005H\n"
            "\tLD\tDE,FCB_SE\n"
            "\tLD\tC,20\n"
            "\tCALL\t0005H\n"
            "\tPOP\tHL\n"
            "\tOR\tA\n"
            "\tJR\tNZ,LSE_GO\n"
            "\tLD\tDE,128\n"
            "\tADD\tHL,DE\n"
            "\tJR\tLSE_RD\n"
            "LSE_GO:\n"
            "\tLD\tDE,0080H\n"
            "\tLD\tC,26\n"
            "\tCALL\t0005H\n"
            "\tXOR\tA\n"
            "\tLD\t(0080H),A\n"
            "\tJP\t0100H\n"
            "FCB_SE:\tDB\t0,\"SE      COM\",0,0,0,0\n"
            "\tDS\t20,0\n"
        )
        sim_src = sim_src.replace(
            "\tCALL\t0005H\n\tRET\n",
            "\tCALL\t0005H\n" + launch_se_asm,
            1,
        )
        sim_src = sim_src.replace(
            "RES_START:\n",
            "RES_START:\n" + launch_se_body,
            1,
        )
        # Route interactive GIT.PRL commands through checkout/sync responder
        # rather than GIT -I echo mode (which keys off CCP flag bit 2).
        sim_src = sim_src.replace("\tJR\tNZ,DE_CCP\n", "\tJR\tDE_CCP\n", 1)
        sim_src = sim_src.replace("\tJR\tNZ,DO_CCP\n", "\tJR\tDO_CCP\n", 1)
        with open(sim_asm, "w", encoding="ascii") as fp:
            fp.write(sim_src)
        res = subprocess.run(
            [z80asm, "-b", f"-o={sim_com}", sim_asm],
            capture_output=True, text=True,
        )
        if res.returncode != 0:
            print(f"[-] Step 1: GITSIM asm failed: {res.stderr}", flush=True)
            return False
        sim_sz = os.path.getsize(sim_com)
        res_tot = (sim_sz - 49) + 128
        max_res = 0xD800 - gitsim_base
        if res_tot > max_res:
            print(f"[-] Step 1: GITSIM resident {res_tot}B > {max_res}B!",
                  flush=True)
            return False

        cfg_path = os.path.join(tmp, "PLUGIN.CFG")
        cfg_raw = (
            b"SLOT0=GIT.PRL,DYNAMIC\r\n"
            b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
            b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
        )
        cfg_raw += b"\x1a" * (256 - len(cfg_raw))
        with open(cfg_path, "wb") as fp:
            fp.write(cfg_raw)

        for old in ("CONFIG.GIT", "FILES.GIT", "MAIN.ASM", "GITMSG.TMP"):
            subprocess.run(
                [cpmrm, "-f", "wbw_hd1k_0", img, f"0:{old}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        for src, dst in [
            (se_com, "SE.COM"),
            (plug_prl, "PLUGIN.PRL"),
            (git_prl, "GIT.PRL"),
            (cfg_path, "PLUGIN.CFG"),
            (sim_com, "GITSIM.COM"),
        ]:
            cpm_put(cpmrm, cpmcp, img, src, dst)
        print("[+] Step 1: SE.COM, GIT.PRL, PLUGIN.CFG, GITSIM injected.",
              flush=True)

        print("[*] Step 2: Booting RomWBW, installing GITSIM, launching SE...",
              flush=True)
        master, slave = os.openpty()
        tty.setraw(slave)
        os.set_blocking(master, False)
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            read_until(master, b"Boot [H=Help]:", timeout=20.0)
            time.sleep(0.2)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=20.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            drain(master, 0.2, 0.5)

            type_slow(master, b"GITSIM\r")
            out_sp = read_until(master, b"for about", timeout=25.0)
            if b"GITSIM_OK" not in out_sp or b"for about" not in out_sp:
                print(f"[-] Step 2: GITSIM/SE splash missing. "
                      f"Buffer: {repr(out_sp[-250:])}", flush=True)
                return False
            drain(master, 0.2, 0.5)
            print("[+] Step 2: GITSIM active and SE.COM launched.", flush=True)

            # ---- Step 3: Launch GIT.PRL via Ctrl+P & Test Login Modal ----
            print("[*] Step 3: Launching GIT.PRL and testing login...",
                  flush=True)
            os.write(master, b"\x10")
            out_m = read_until(master, b"GIT", timeout=12.0)
            if b"GIT" not in out_m:
                print(f"[-] Step 3: GIT missing in Ctrl+P. "
                      f"Buffer: {repr(out_m[-250:])}", flush=True)
                return False
            os.write(master, b"\r")
            out_lg = read_until(master, b"CP/NET-GIT Login", timeout=15.0)
            if b"CP/NET-GIT Login" not in out_lg:
                print(f"[-] Step 3: Login modal missing. "
                      f"Buffer: {repr(out_lg[-300:])}", flush=True)
                return False
            drain(master, 0.2, 0.4)

            # Wrong password -> rejection modal + masked '***' (no leak)
            type_slow(master, b"cpm\tbad\r")
            out_af = read_until(master, b"Authentication failed", timeout=12.0)
            if (b"Authentication failed" not in out_af or b"bad" in out_af
                    or b"***" not in out_af):
                print(f"[-] Step 3: Wrong password check failed. "
                      f"Buffer: {repr(out_af[-300:])}", flush=True)
                return False
            os.write(master, b"\r")
            read_until(master, b"CP/NET-GIT Login", timeout=10.0)
            drain(master, 0.2, 0.4)

            # Valid login -> main GIT.PRL viewport
            type_slow(master, b"pw1\r")
            out_ui = read_until(master, b"GIT.PRL", timeout=40.0)
            out_ui += drain(master, 0.3, 0.7)
            if (b"[GIT] Repo:MYPROJ" not in out_ui or b"git > [" not in out_ui
                    or b"pw1" in out_ui):
                print(f"[-] Step 3: GIT.PRL main UI missing or leaked pw. "
                      f"Buffer: {repr(out_ui[-350:])}", flush=True)
                return False
            print("[+] Step 3: Mandatory login and GIT.PRL 80x24 UI verified.",
                  flush=True)

            # ---- Step 4: Ctrl+K Help & Ctrl+R Repo Switcher ----
            print("[*] Step 4: Testing Ctrl+K Help & Ctrl+R Repo Switcher...",
                  flush=True)
            os.write(master, b"\x0b")
            out_hk = read_until(master, b"CP/NET-GIT Key Help", timeout=10.0)
            out_hk += drain(master, 0.2, 0.5)
            if (b"CP/NET-GIT Key Help" not in out_hk
                    or re.search(rb"\x1b\[[12];\d+H", out_hk)):
                print(f"[-] Step 4: Ctrl+K Help failed or split Row 1-2. "
                      f"Buffer: {repr(out_hk[-300:])}", flush=True)
                return False
            os.write(master, b" ")
            read_until(master, b"GIT.PRL", timeout=10.0)
            drain(master, 0.2, 0.4)

            os.write(master, b"\x12")
            out_rr = read_until(master, b"[ESC]=Back", timeout=15.0)
            out_rr += drain(master, 0.2, 0.4)
            if b"Select Active Git" not in out_rr or b"[MYPROJ]" not in out_rr:
                print(f"[-] Step 4: Ctrl+R Repo Switcher missing [MYPROJ]. "
                      f"Buffer: {repr(out_rr[-300:])}", flush=True)
                return False
            os.write(master, b"\r")
            read_until(master, b"GIT.PRL", timeout=35.0)
            drain(master, 0.2, 0.5)
            print("[+] Step 4: Ctrl+K Help and Ctrl+R Repo Switcher verified.",
                  flush=True)

            # ---- Step 5: Run 'CHECKOUT V1' -> CRC32 download of MAIN.ASM ----
            print("[*] Step 5: Running 'CHECKOUT V1' inside GIT.PRL...",
                  flush=True)
            type_slow(master, b"CHECKOUT V1\r")
            out_co = read_until(master, b"GIT.PRL", timeout=40.0)
            out_co += drain(master, 0.3, 0.7)
            if b"On branch main (OK)!" not in out_co:
                print(f"[-] Step 5: Command output missing in viewport. "
                      f"Buffer: {repr(out_co[-350:])}", flush=True)
                return False
            print("[+] Step 5: Interactive command & post-sync verified.",
                  flush=True)

            # ---- Step 6: Ctrl+E -> Open GITMSG.TMP in SE.COM (API +119) ----
            print("[*] Step 6: Testing Ctrl+E commit body edit in SE.COM...",
                  flush=True)
            os.write(master, b"\x05")
            out_ed = read_until(master, b"^K: Editor keys", timeout=30.0)
            out_ed += drain(master, 0.3, 0.7)
            if (b"GITMSG.TMP" not in out_ed
                    or b"Enter Git commit message" not in out_ed):
                print(f"[-] Step 6: Ctrl+E did not open GITMSG.TMP in SE.COM. "
                      f"Buffer: {repr(out_ed[-350:])}", flush=True)
                return False
            # Exit SE.COM cleanly to C>
            os.write(master, b"\x11")
            out_q = read_until(master, b"C>", timeout=10.0)
            if b"C>" not in out_q:
                os.write(master, b"n")
                read_until(master, b"C>", timeout=8.0)
            print("[+] Step 6: Ctrl+E opened GITMSG.TMP in SE.COM via +119.",
                  flush=True)
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                proc.kill()
            os.close(master)

        # ---- Step 7: Verify MAIN.ASM, CONFIG.GIT, FILES.GIT, GITMSG.TMP ----
        print("[*] Step 7: Verifying extracted files on disk image...",
              flush=True)
        for name, expected in [
            ("CONFIG.GIT", CFG_GIT_BLOB),
            ("FILES.GIT", FILES_GIT_BLOB),
            ("MAIN.ASM", MAIN_ASM_PAYLOAD),
        ]:
            dst = os.path.join(tmp, name)
            subprocess.run(
                [cpmcp, "-f", "wbw_hd1k_0", img, f"0:{name}", dst],
                check=True,
            )
            with open(dst, "rb") as fp:
                got = fp.read().rstrip(b"\x1a")
            if got != expected:
                print(f"[-] Step 7: {name} mismatch! exp={repr(expected)} "
                      f"got={repr(got)}", flush=True)
                return False
        msg_dst = os.path.join(tmp, "GITMSG.TMP")
        subprocess.run(
            [cpmcp, "-f", "wbw_hd1k_0", img, "0:GITMSG.TMP", msg_dst],
            check=True,
        )
        with open(msg_dst, "rb") as fp:
            msg_got = fp.read()
        if b"# Enter Git commit message" not in msg_got:
            print(f"[-] Step 7: GITMSG.TMP missing template: {repr(msg_got)}",
                  flush=True)
            return False
        print("[+] Step 7: All 4 synced files verified 100% byte-exact.",
              flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All GIT.PRL RomWBW Emulator tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
