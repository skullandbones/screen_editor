#!/usr/bin/env python3
"""
End-to-end validation suite for independent plugin versioning backed by
plugins/VERSIONS.TXT across CP/M (.PRL/.OVL) and Linux (.so) targets.
"""

import json
import os
import pty
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS_DIR = os.path.join(REPO_ROOT, "tools")
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import plugin_versions as pv


def read_pty(fd, duration=1.0, stop_bytes=None):
    """Reads PTY output until duration expires or stop_bytes appears."""
    buf = b""
    deadline = time.time() + duration
    while time.time() < deadline:
        rem = max(0.02, deadline - time.time())
        r, _, _ = select.select([fd], [], [], min(0.1, rem))
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            if stop_bytes and stop_bytes in buf:
                break
    return buf


def run_step_1_registry_and_bump():
    print("[*] Step 1: Validating plugins/VERSIONS.TXT schema and --bump...",
          flush=True)
    reg, errors = pv.check_registry(pv.DEFAULT_REGISTRY)
    if errors:
        print(f"[-] Step 1: Registry errors detected. Buffer: {repr(errors)}",
              flush=True)
        return False

    if len(reg["cpm"]) < 22 or len(reg["linux"]) < 7:
        print(f"[-] Step 1: Unexpected counts cpm={len(reg['cpm'])}, "
              f"linux={len(reg['linux'])}. Buffer: {repr(reg)}", flush=True)
        return False

    with tempfile.TemporaryDirectory(prefix="pv_bump_") as tmp:
        tmp_reg = os.path.join(tmp, "VERSIONS.TXT")
        shutil.copy2(pv.DEFAULT_REGISTRY, tmp_reg)
        old_v, new_v, new_d = pv.bump_version(
            "cpm", "Z80DBG", "patch", path=tmp_reg, date_str="2026-12-31"
        )
        reloaded = pv.load_registry(tmp_reg)
        got = reloaded["cpm"]["Z80DBG"]
        if got["version"] != new_v or got["date"] != new_d:
            print(f"[-] Step 1: Bump mismatch ({old_v}->{new_v}). "
                  f"Buffer: {repr(got)}", flush=True)
            return False

    print(f"[+] Step 1: Verified {len(reg['cpm'])} [cpm] and "
          f"{len(reg['linux'])} [linux] entries plus --bump.", flush=True)
    return True


def run_step_2_header_generation():
    print("[*] Step 2: Verifying generated C header and Z80 includes...",
          flush=True)
    reg = pv.load_registry(pv.DEFAULT_REGISTRY)
    with tempfile.TemporaryDirectory(prefix="pv_gen_") as tmp:
        c_hdr = os.path.join(tmp, "plugin_versions.h")
        a_inc = os.path.join(tmp, "plugin_versions.inc")
        v_dir = os.path.join(tmp, "ver_gen")
        pv.generate_c_header(reg, out_path=c_hdr)
        pv.generate_asm_inc(reg, out_path=a_inc, ver_gen_dir=v_dir)

        with open(c_hdr, "r", encoding="ascii") as fp:
            c_text = fp.read()
        exp_cpm = (
            f'#define SE_CPM_PLUG_VER_Z80DBG_STR  '
            f'"{reg["cpm"]["Z80DBG"]["version"]}"'
        )
        exp_lnx = (
            f'#define SE_LNX_PLUG_VER_ROT13_STR  '
            f'"{reg["linux"]["ROT13"]["version"]}"'
        )
        if exp_cpm not in c_text or exp_lnx not in c_text:
            print(f"[-] Step 2: Missing expected C defines. "
                  f"Buffer: {repr(c_text[:300])}", flush=True)
            return False

        raw_inc = os.path.join(v_dir, "ver_z80dbg_raw.inc")
        with open(raw_inc, "r", encoding="ascii") as fp:
            inc_text = fp.read()
        if reg["cpm"]["Z80DBG"]["version"] not in inc_text:
            print(f"[-] Step 2: Missing Z80 version snippet. "
                  f"Buffer: {repr(inc_text)}", flush=True)
            return False

    print("[+] Step 2: Generated plugin_versions.h/.inc and ver_gen/ OK.",
          flush=True)
    return True


def run_step_3_cpm_headers_and_tamper():
    print("[*] Step 3: Auditing all 22 CP/M plugin headers vs VERSIONS.TXT...",
          flush=True)
    res = subprocess.run(
        [sys.executable, os.path.join(REPO_ROOT, "check_plugin.py"),
         "--all", "--json"],
        capture_output=True, text=True, check=False,
    )
    if res.returncode != 0:
        print(f"[-] Step 3: check_plugin.py --all --json failed. "
              f"Buffer: {repr((res.stdout + res.stderr)[-400:])}", flush=True)
        return False

    data = json.loads(res.stdout)
    reg = pv.load_registry(pv.DEFAULT_REGISTRY)["cpm"]
    plugins = data.get("plugins", [])
    if len(plugins) < 22 or data.get("failed", 1) != 0:
        print(f"[-] Step 3: Expected >=22 passing plugins. "
              f"Buffer: {repr(data.get('status'))}", flush=True)
        return False

    for p in plugins:
        name = p["name"]
        if name in reg:
            if (p.get("plugin_version") != reg[name]["version"]
                    or p.get("ver_date") != reg[name]["date"]):
                print(f"[-] Step 3: Header mismatch for {name}. "
                      f"Buffer: {repr(p)}", flush=True)
                return False

    # Verify check_plugin.py rejects a version mismatch against registry
    with tempfile.TemporaryDirectory(prefix="pv_tamper_") as tmp:
        src = os.path.join(REPO_ROOT, "plugins", "ROT13.PRL")
        dst = os.path.join(tmp, "ROT13.PRL")
        with open(src, "rb") as fp:
            blob = bytearray(fp.read())
        blob[0x20] = (blob[0x20] + 1) & 0xFF
        with open(dst, "wb") as fp:
            fp.write(blob)
        tamper = subprocess.run(
            [sys.executable, os.path.join(REPO_ROOT, "check_plugin.py"), dst],
            capture_output=True, text=True, check=False,
        )
        if tamper.returncode == 0:
            print("[-] Step 3: check_plugin.py failed to catch version "
                  f"mismatch! Buffer: {repr(tamper.stdout[-300:])}",
                  flush=True)
            return False

    print(f"[+] Step 3: Verified {len(plugins)} CP/M plugin headers and "
          "tamper detection.", flush=True)
    return True


def run_step_4_linux_so_symbols():
    print("[*] Step 4: Verifying se_plugin_get_version exports in Linux .so...",
          flush=True)
    reg = pv.load_registry(pv.DEFAULT_REGISTRY)["linux"]
    for name in sorted(reg.keys()):
        so_path = os.path.join(REPO_ROOT, "plugins", f"{name.lower()}.so")
        if not os.path.isfile(so_path):
            print(f"[-] Step 4: Missing Linux plugin {so_path}. "
                  f"Buffer: {repr(so_path)}", flush=True)
            return False
        nm = subprocess.run(
            ["nm", "-D", "--defined-only", so_path],
            capture_output=True, text=True, check=False,
        )
        if nm.returncode != 0 or "se_plugin_get_version" not in nm.stdout:
            print(f"[-] Step 4: {so_path} missing se_plugin_get_version! "
                  f"Buffer: {repr(nm.stdout + nm.stderr)}", flush=True)
            return False
        with open(so_path, "rb") as fp:
            sec = pv._elf64_read_section(fp.read(), pv.ELF_VER_SECTION)
        sec_ver = (
            sec.split(b"\x00", 1)[0].decode("ascii", "replace").strip()
            if sec else None
        )
        if sec_ver != reg[name]["version"]:
            print(f"[-] Step 4: {so_path} .se_version mismatch: got "
                  f"{sec_ver!r}, expected {reg[name]['version']!r}. "
                  f"Buffer: {repr(sec)}", flush=True)
            return False

    print(f"[+] Step 4: Verified se_plugin_get_version and .se_version in "
          f"all {len(reg)} Linux .so plugins.", flush=True)
    return True


def run_step_5_linux_pm_ui():
    print("[*] Step 5: Verifying se-linux Plugin Manager Ver column via PTY...",
          flush=True)
    se_bin = os.path.join(REPO_ROOT, "se-linux")
    if not os.path.isfile(se_bin):
        print(f"[-] Step 5: Missing binary {se_bin}. Buffer: ''", flush=True)
        return False

    reg = pv.load_registry(pv.DEFAULT_REGISTRY)["linux"]
    rot_ver = reg["ROT13"]["version"].encode("ascii")

    with tempfile.TemporaryDirectory(prefix="pv_lnx_pm_") as tmp:
        plug_dir = os.path.join(REPO_ROOT, "plugins")
        cfg_path = os.path.join(tmp, "PLUGIN.CFG")
        with open(cfg_path, "w", encoding="ascii") as fp:
            fp.write(f"SEARCH_PATH={plug_dir}\nSLOT0=rot13.so\n")

        master, slave = pty.openpty()
        proc = subprocess.Popen(
            [se_bin],
            cwd=tmp,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            close_fds=True,
        )
        os.close(slave)
        try:
            _ = read_pty(master, duration=1.5, stop_bytes=b"Plugin Manager")
            os.write(master, b"p")
            out_pm = read_pty(master, duration=2.0, stop_bytes=b"[Free]")
            os.write(master, b"qq")
            proc.wait(timeout=3.0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            os.close(master)

    if (b"Slot  Plugin Name  Ver" not in out_pm
            or b"ROT13" not in out_pm
            or rot_ver not in out_pm):
        print(f"[-] Step 5: Plugin Manager missing Ver column or ROT13 "
              f"version {rot_ver!r}. Buffer: {repr(out_pm[-400:])}",
              flush=True)
        return False

    print(f"[+] Step 5: se-linux Plugin Manager rendered Ver column and "
          f"ROT13 {rot_ver.decode('ascii')}.", flush=True)
    return True


def run_step_6_cpm_emulator_pm_ver():
    print("[*] Step 6: Verifying CP/M SE.COM + PLUGIN.PRL Ver column on "
          "RomWBW emulator...", flush=True)
    emu = os.path.join(REPO_ROOT, "tools", "rc2014_emu", "rc2014")
    rom = os.path.join(
        REPO_ROOT, "tools", "romwbw_src", "Binary", "RC2014_std.rom"
    )
    if not os.path.isfile(emu):
        for cand in [
            os.path.join(REPO_ROOT, "..", "..", "tools", "rc2014_emu",
                         "rc2014"),
            "/home/ai_user/projects/experiment/src/tools/rc2014_emu/rc2014",
        ]:
            if os.path.isfile(cand):
                emu = cand
                break
    if not os.path.isfile(rom):
        for cand in [
            os.path.join(REPO_ROOT, "..", "..", "tools", "romwbw_src",
                         "Binary", "RC2014_std.rom"),
            "/home/ai_user/projects/experiment/src/tools/romwbw_src/"
            "Binary/RC2014_std.rom",
        ]:
            if os.path.isfile(cand):
                rom = cand
                break
    img = os.path.join(REPO_ROOT, "disks", "hd1k_combo.img")
    if not (os.path.isfile(emu) and os.path.isfile(rom)
            and os.path.isfile(img)):
        print("[-] Step 6: Missing emulator, ROM, or workspace disk image. "
              f"Buffer: {repr((emu, rom, img))}", flush=True)
        return False

    reg = pv.load_registry(pv.DEFAULT_REGISTRY)["cpm"]
    asm_ver = reg["ASMCONV"]["version"].encode("ascii")

    master, slave = pty.openpty()
    proc = subprocess.Popen(
        [emu, "-b", "-r", rom, "-1", "-S", img],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)
    out_pm = b""
    try:
        _ = read_pty(master, duration=8.0, stop_bytes=b"Boot [H=Help]:")
        time.sleep(0.3)
        os.write(master, b"c\r")
        _ = read_pty(master, duration=8.0, stop_bytes=b"B>")
        time.sleep(0.3)
        os.write(master, b"c:\r")
        _ = read_pty(master, duration=6.0, stop_bytes=b"C>")
        time.sleep(0.3)
        os.write(master, b"SE\r")
        _ = read_pty(master, duration=20.0, stop_bytes=b"Col 0")
        time.sleep(0.4)
        os.write(master, b"p")
        _ = read_pty(master, duration=8.0, stop_bytes=b"[Free]")
        time.sleep(0.3)
        # Toggle slot 0 (ASMCONV) from DYNAMIC -> RESIDENT to load header
        os.write(master, b"m")
        out_pm = read_pty(master, duration=8.0, stop_bytes=b"[RESIDENT]")
        os.write(master, b"\x1b")
        time.sleep(0.3)
        os.write(master, b"q")
        time.sleep(0.3)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        os.close(master)

    if (b"Slot  Plugin Name  Ver" not in out_pm
            or b"ASMCONV" not in out_pm
            or asm_ver not in out_pm):
        print(f"[-] Step 6: CP/M Plugin Manager did not display ASMCONV "
              f"{asm_ver!r}. Buffer: {repr(out_pm[-500:])}", flush=True)
        return False

    print(f"[+] Step 6: CP/M SE.COM + PLUGIN.PRL rendered Ver column and "
          f"ASMCONV {asm_ver.decode('ascii')} [RESIDENT].", flush=True)
    return True


def run_step_7_binary_summary():
    print("[*] Step 7: Verifying plugin_versions.py --summary binary scan...",
          flush=True)
    pv_bin = os.path.join(REPO_ROOT, "tools", "plugin_versions.py")
    res = subprocess.run(
        [sys.executable, pv_bin, "--summary", "all"],
        cwd=REPO_ROOT, capture_output=True, text=True, check=False,
    )
    out = res.stdout + res.stderr
    if (res.returncode != 0
            or "Built CP/M Plugin Versions" not in out
            or "Built Linux Plugin Versions" not in out
            or "GIT.PRL" not in out
            or "rot13.so" not in out):
        print(f"[-] Step 7: --summary all failed (rc={res.returncode}). "
              f"Buffer: {repr(out[-400:])}", flush=True)
        return False

    with tempfile.TemporaryDirectory(prefix="pv_sum_") as tmp:
        src_prl = os.path.join(REPO_ROOT, "plugins", "ROT13.PRL")
        dst_prl = os.path.join(tmp, "ROT13.PRL")
        with open(src_prl, "rb") as fp:
            blob = bytearray(fp.read())
        blob[0x20] = (blob[0x20] + 1) & 0xFF
        with open(dst_prl, "wb") as fp:
            fp.write(blob)
        stale = subprocess.run(
            [sys.executable, pv_bin, "--summary", "cpm",
             "--plugins-dir", tmp],
            cwd=REPO_ROOT, capture_output=True, text=True, check=False,
        )
        sout = stale.stdout + stale.stderr
        if stale.returncode == 0 or "STALE" not in sout:
            print(f"[-] Step 7: Stale binary not flagged! "
                  f"Buffer: {repr(sout[-400:])}", flush=True)
            return False

    print("[+] Step 7: Verified --summary cpm/linux and STALE detection.",
          flush=True)
    return True


def _build_synthetic_elf64(sec_name, sec_payload):
    """Builds a minimal valid little-endian ELF64 image with one section."""
    shstrtab = b"\x00.shstrtab\x00" + sec_name + b"\x00"
    sec_name_off = len(b"\x00.shstrtab\x00")
    shstr_off = 64
    sec_off = shstr_off + len(shstrtab)
    shoff = sec_off + len(sec_payload)

    ehdr = bytearray(64)
    ehdr[0:4] = b"\x7fELF"
    ehdr[4] = 2  # ELFCLASS64
    ehdr[5] = 1  # ELFDATA2LSB
    ehdr[6] = 1  # EV_CURRENT
    struct.pack_into("<Q", ehdr, 40, shoff)
    struct.pack_into("<HHH", ehdr, 58, 64, 3, 1)

    sh_null = bytes(64)
    sh_str = bytearray(64)
    struct.pack_into("<I", sh_str, 0, 1)  # ".shstrtab"
    struct.pack_into("<I", sh_str, 4, 3)  # SHT_STRTAB
    struct.pack_into("<QQ", sh_str, 24, shstr_off, len(shstrtab))

    sh_ver = bytearray(64)
    struct.pack_into("<I", sh_ver, 0, sec_name_off)
    struct.pack_into("<I", sh_ver, 4, 1)  # SHT_PROGBITS
    struct.pack_into("<QQ", sh_ver, 24, sec_off, len(sec_payload))

    return (
        bytes(ehdr) + shstrtab + sec_payload
        + sh_null + bytes(sh_str) + bytes(sh_ver)
    )


def run_step_8_elf_and_disasm_extraction():
    print("[*] Step 8: Verifying ELF .se_version reader and x86-64/AArch64 "
          "disassembly decoding...", flush=True)
    samples = [
        ("x86_64_lea", " 710: lea 0x1234(%rip),%rax # 2008 <str>\n", 0x2008),
        (
            "aarch64_adrp_add",
            " 3400: b0000020 adrp x0, 8000 <sym>\n"
            " 3404: 913b2000 add  x0, x0, #0xec8\n"
            " 3408: d65f03c0 ret\n",
            0x8EC8,
        ),
        (
            "aarch64_adrp_zero",
            " 910: 90000000 adrp x0, 1000 <sym>\n"
            " 914: d65f03c0 ret\n",
            0x1000,
        ),
        ("aarch64_adr", " 910: 100005c0 adr x0, 9c8 <sym>\n", 0x9C8),
    ]
    for label, text, expected in samples:
        got = pv._extract_version_vaddr(text)
        if got != expected:
            print(f"[-] Step 8: {label} expected 0x{expected:x}, got {got!r}. "
                  f"Buffer: {repr(text)}", flush=True)
            return False

    elf_blob = _build_synthetic_elf64(b".se_version", b"2.3.4\x00")
    raw = pv._elf64_read_section(elf_blob, pv.ELF_VER_SECTION)
    if raw != b"2.3.4\x00":
        print(f"[-] Step 8: _elf64_read_section mismatch. Buffer: {repr(raw)}",
              flush=True)
        return False

    with tempfile.TemporaryDirectory(prefix="pv_elf_") as tmp:
        so_path = os.path.join(tmp, "dummy.so")
        with open(so_path, "wb") as fp:
            fp.write(elf_blob)
        ver, status = pv.inspect_linux_so(so_path, "DUMMY")
        if ver != "2.3.4" or status != "PRESENT":
            print(f"[-] Step 8: inspect_linux_so failed on .se_version. "
                  f"Buffer: {repr((ver, status))}", flush=True)
            return False

    print("[+] Step 8: Verified .se_version ELF64 reader and x86-64/AArch64 "
          "disassembly decoders.", flush=True)
    return True


def main():
    t0 = time.time()
    steps = [
        run_step_1_registry_and_bump,
        run_step_2_header_generation,
        run_step_3_cpm_headers_and_tamper,
        run_step_4_linux_so_symbols,
        run_step_5_linux_pm_ui,
        run_step_6_cpm_emulator_pm_ver,
        run_step_7_binary_summary,
        run_step_8_elf_and_disasm_extraction,
    ]
    for fn in steps:
        if not fn():
            return 1
    elapsed = time.time() - t0
    print(f"[+] All plugin version registry tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
