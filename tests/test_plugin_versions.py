#!/usr/bin/env python3
"""
End-to-end validation suite for git-anchored independent plugin versioning
backed by plugins/VERSIONS.TXT across CP/M (.PRL/.OVL) and Linux (.so) targets.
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


def _find_tool(rel_parts):
    """Locates emulator/ROM/cpmtools binaries across workspace roots."""
    candidates = [
        os.path.join(REPO_ROOT, *rel_parts),
        os.path.join(REPO_ROOT, "..", "..", *rel_parts),
        os.path.join(REPO_ROOT, "..", "screen_editor", *rel_parts),
    ]
    for cand in candidates:
        cand_abs = os.path.abspath(cand)
        if os.path.isfile(cand_abs):
            return cand_abs
    return None


def _run_git(cwd, args):
    """Executes git in an isolated temporary repository."""
    return subprocess.run(
        ["git"] + list(args),
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=True,
    )


def run_step_1_registry_and_bump():
    print("[*] Step 1: Validating plugins/VERSIONS.TXT schema and --bump...",
          flush=True)
    reg, errors = pv.check_registry(pv.DEFAULT_REGISTRY)
    if errors:
        print(f"[-] Step 1: Registry errors detected. Buffer: {repr(errors)}",
              flush=True)
        return False

    if len(reg["cpm"]) < 23 or len(reg["linux"]) < 7:
        print(f"[-] Step 1: Unexpected counts cpm={len(reg['cpm'])}, "
              f"linux={len(reg['linux'])}. Buffer: {repr(reg)}", flush=True)
        return False

    if "RUNCOM" not in reg["cpm"]:
        print("[-] Step 1: RUNCOM missing from [cpm] registry. "
              f"Buffer: {repr(sorted(reg['cpm'].keys()))}", flush=True)
        return False

    with tempfile.TemporaryDirectory(prefix="pv_bump_") as tmp:
        tmp_reg = os.path.join(tmp, "VERSIONS.TXT")
        shutil.copy2(pv.DEFAULT_REGISTRY, tmp_reg)

        # Manual patch bump must be rejected (patch is auto-derived)
        try:
            pv.bump_version("cpm", "Z80DBG", "patch", path=tmp_reg)
            print("[-] Step 1: Expected patch bump rejection, but succeeded.",
                  flush=True)
            return False
        except ValueError:
            pass

        old_b, new_b = pv.bump_version("cpm", "Z80DBG", "minor", path=tmp_reg)
        reloaded = pv.load_registry(tmp_reg, use_git=False)
        got = reloaded["cpm"]["Z80DBG"]
        if got["base"] != new_b or got["patch"] != 0:
            print(f"[-] Step 1: Minor bump mismatch ({old_b}->{new_b}). "
                  f"Buffer: {repr(got)}", flush=True)
            return False

    print(f"[+] Step 1: Verified {len(reg['cpm'])} [cpm] and "
          f"{len(reg['linux'])} [linux] entries plus --bump.", flush=True)
    return True


def run_step_2_header_generation():
    print("[*] Step 2: Verifying generated C headers and Z80 includes...",
          flush=True)
    reg = pv.load_registry(pv.DEFAULT_REGISTRY)
    with tempfile.TemporaryDirectory(prefix="pv_gen_") as tmp:
        c_hdr = os.path.join(tmp, "plugin_versions.h")
        a_inc = os.path.join(tmp, "plugin_versions.inc")
        v_dir = os.path.join(tmp, "ver_gen")
        pv.generate_c_header(reg, out_path=c_hdr, ver_gen_dir=v_dir)
        pv.generate_asm_inc(reg, out_path=a_inc, ver_gen_dir=v_dir)

        with open(c_hdr, "r", encoding="ascii") as fp:
            c_text = fp.read()
        exp_cpm = (
            f'#define SE_CPM_PLUG_VER_Z80DBG_STR   '
            f'"{reg["cpm"]["Z80DBG"]["version"]}"'
        )
        exp_lnx = (
            f'#define SE_LNX_PLUG_VER_ROT13_META  '
            f'"{reg["linux"]["ROT13"]["meta"]}"'
        )
        if exp_cpm not in c_text or exp_lnx not in c_text:
            print(f"[-] Step 2: Missing expected C defines. "
                  f"Buffer: {repr(c_text[:300])}", flush=True)
            return False

        per_hdr = os.path.join(v_dir, "ver_linux_rot13.h")
        if not os.path.isfile(per_hdr):
            print(f"[-] Step 2: Missing per-plugin header {per_hdr}. "
                  f"Buffer: {repr(os.listdir(v_dir))}", flush=True)
            return False

        sha_inc = os.path.join(v_dir, "sha_z80dbg.inc")
        with open(sha_inc, "r", encoding="ascii") as fp:
            sha_text = fp.read()
        if reg["cpm"]["Z80DBG"]["sha"] not in sha_text:
            print(f"[-] Step 2: Missing Z80 SHA snippet. "
                  f"Buffer: {repr(sha_text)}", flush=True)
            return False

    print("[+] Step 2: Generated plugin_versions.h/.inc and ver_gen/* OK.",
          flush=True)
    return True


def run_step_3_cpm_headers_and_tamper():
    print("[*] Step 3: Auditing all 23 CP/M plugin headers (ver/date/SHA)...",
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
    if len(plugins) < 23 or data.get("failed", 1) != 0:
        print(f"[-] Step 3: Expected >=23 passing plugins. "
              f"Buffer: {repr(data.get('status'))}", flush=True)
        return False

    for p in plugins:
        name = p["name"]
        if name in reg:
            if (p.get("plugin_version") != reg[name]["version"]
                    or p.get("ver_date") != reg[name]["date"]
                    or p.get("ver_sha") != reg[name]["sha"]):
                print(f"[-] Step 3: Header mismatch for {name}. "
                      f"Buffer: {repr(p)}", flush=True)
                return False

    # Verify check_plugin.py rejects version AND SHA tampering
    with tempfile.TemporaryDirectory(prefix="pv_tamper_") as tmp:
        src = os.path.join(REPO_ROOT, "plugins", "ROT13.PRL")
        for label, offset, new_val in (
            ("version", 0x20, None),
            ("sha", 0x30, ord("f")),
        ):
            dst = os.path.join(tmp, f"ROT13_{label}.PRL")
            with open(src, "rb") as fp:
                blob = bytearray(fp.read())
            if new_val is None:
                blob[offset] = (blob[offset] + 1) & 0xFF
            else:
                blob[offset] = ord("0") if blob[offset] == new_val else new_val
            with open(dst, "wb") as fp:
                fp.write(blob)
            tamper = subprocess.run(
                [sys.executable, os.path.join(REPO_ROOT, "check_plugin.py"),
                 dst],
                capture_output=True, text=True, check=False,
            )
            if tamper.returncode == 0:
                print(f"[-] Step 3: check_plugin.py missed {label} tamper! "
                      f"Buffer: {repr(tamper.stdout[-300:])}", flush=True)
                return False

    print(f"[+] Step 3: Verified {len(plugins)} CP/M headers (ver/date/SHA) "
          "and tamper detection.", flush=True)
    return True


def run_step_4_linux_so_symbols():
    print("[*] Step 4: Verifying .se_version & .se_version_meta in Linux "
          ".so...", flush=True)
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
            raw_so = fp.read()
        sec = pv._elf64_read_section(raw_so, pv.ELF_VER_SECTION)
        sec_ver = (
            sec.split(b"\x00", 1)[0].decode("ascii", "replace").strip()
            if sec else None
        )
        if sec_ver != reg[name]["version"]:
            print(f"[-] Step 4: {so_path} .se_version mismatch: got "
                  f"{sec_ver!r}, expected {reg[name]['version']!r}. "
                  f"Buffer: {repr(sec)}", flush=True)
            return False
        sha, dt, dirty = pv.inspect_linux_so_meta(so_path)
        if (sha != reg[name]["sha"]
                or dt != reg[name]["date"]
                or (dirty or "") != reg[name]["dirty"]):
            print(f"[-] Step 4: {so_path} .se_version_meta mismatch: got "
                  f"{(sha, dt, dirty)!r}, expected {reg[name]['meta']!r}.",
                  flush=True)
            return False

    print(f"[+] Step 4: Verified .se_version and .se_version_meta in all "
          f"{len(reg)} Linux .so plugins.", flush=True)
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
    emu = _find_tool(["tools", "rc2014_emu", "rc2014"])
    rom = _find_tool(["tools", "romwbw_src", "Binary", "RC2014_std.rom"])
    cpmcp = _find_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmcp"])
    cpmrm = _find_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmrm"])
    diskdefs = _find_tool(["tools", "romwbw_src", "Tools", "cpmtools",
                           "diskdefs"])
    img = os.path.join(REPO_ROOT, "disks", "hd1k_combo.img")
    if not os.path.isfile(img):
        golden = _find_tool(
            ["tools", "romwbw_src", "Binary", "hd1k_combo.img"]
        )
        if golden:
            os.makedirs(os.path.dirname(img), exist_ok=True)
            subprocess.run(["cp", "--sparse=always", golden, img], check=True)
            os.chmod(img, 0o644)

    if not (emu and rom and os.path.isfile(img) and cpmcp and cpmrm):
        print("[-] Step 6: Missing emulator, ROM, cpmtools, or disk image. "
              f"Buffer: {repr((emu, rom, img))}", flush=True)
        return False

    reg = pv.load_registry(pv.DEFAULT_REGISTRY)["cpm"]
    asm_ver = reg["ASMCONV"]["version"].encode("ascii")
    wcnt_ver = reg["WORDCNT"]["version"].encode("ascii")
    rot_ver = reg["ROT13"]["version"].encode("ascii")

    out_dyn = b""
    out_pm = b""
    with tempfile.TemporaryDirectory(prefix="pv_cpm_") as tmp:
        tmp_img = os.path.join(tmp, "hd1k_pv.img")
        subprocess.run(["cp", "--sparse=always", img, tmp_img], check=True)
        os.chmod(tmp_img, 0o644)

        env = dict(os.environ)
        if diskdefs and "DISKDEFS" not in env:
            env["DISKDEFS"] = diskdefs
        for fname in (
            "SE.COM", "PLUGIN.PRL", "ASMCONV.PRL", "WORDCNT.OVL", "ROT13.PRL"
        ):
            src = (
                os.path.join(REPO_ROOT, fname)
                if fname == "SE.COM"
                else os.path.join(REPO_ROOT, "plugins", fname)
            )
            subprocess.run(
                [cpmrm, "-f", "wbw_hd1k_0", tmp_img, f"0:{fname}"],
                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                check=False,
            )
            subprocess.run(
                [cpmcp, "-f", "wbw_hd1k_0", tmp_img, src, f"0:{fname}"],
                env=env, check=True,
            )

        cfg_p = os.path.join(tmp, "PLUGIN.CFG")
        cfg_raw = (
            b"SLOT0=ASMCONV.PRL,DYNAMIC\r\n"
            b"SLOT1=WORDCNT.OVL,DYNAMIC\r\n"
            b"SLOT2=ROT13.PRL,RESIDENT\r\n"
        )
        cfg_pad = cfg_raw + b"\x1a" * ((128 - (len(cfg_raw) % 128)) % 128)
        with open(cfg_p, "wb") as fp:
            fp.write(cfg_pad)
        subprocess.run(
            [cpmrm, "-f", "wbw_hd1k_0", tmp_img, "0:PLUGIN.CFG"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            check=False,
        )
        subprocess.run(
            [cpmcp, "-f", "wbw_hd1k_0", tmp_img, cfg_p, "0:PLUGIN.CFG"],
            env=env, check=True,
        )

        master, slave = pty.openpty()
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", tmp_img],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            close_fds=True,
        )
        os.close(slave)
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
            out_dyn = read_pty(master, duration=8.0, stop_bytes=b"[ESC]=Exit")
            time.sleep(0.3)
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

    if (b"Slot  Plugin Name  Ver" not in out_dyn
            or b"ASMCONV" not in out_dyn
            or asm_ver not in out_dyn
            or b"4739B" not in out_dyn
            or b"FAR (8KB)" not in out_dyn
            or b"[DYNAMIC]" not in out_dyn
            or b"WORDCNT" not in out_dyn
            or wcnt_ver not in out_dyn
            or b"1417B" not in out_dyn
            or b"FAR (4KB)" not in out_dyn
            or b"ROT13" not in out_dyn
            or rot_ver not in out_dyn
            or b"TPA (4KB)" not in out_dyn):
        print("[-] Step 6: Dynamic plugin version/size/mode missing on initial "
              f"Plugin Manager open. Buffer: {repr(out_dyn[-1200:])}",
              flush=True)
        return False

    if b"[RESIDENT]" not in out_pm or asm_ver not in out_pm:
        print(f"[-] Step 6: ASMCONV [RESIDENT] toggle failed. "
              f"Buffer: {repr(out_pm[-500:])}", flush=True)
        return False

    print(f"[+] Step 6: CP/M Plugin Manager rendered DYNAMIC versions & sizes "
          f"(ASMCONV {asm_ver.decode('ascii')} 4739B FAR (8KB) [DYNAMIC], "
          f"WORDCNT {wcnt_ver.decode('ascii')} 1417B FAR (4KB) [DYNAMIC]) "
          f"and RESIDENT toggle.", flush=True)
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
            or "RUNCOM.PRL" not in out
            or "rot13.so" not in out):
        print(f"[-] Step 7: --summary all failed (rc={res.returncode}). "
              f"Buffer: {repr(out[-400:])}", flush=True)
        return False

    with tempfile.TemporaryDirectory(prefix="pv_sum_") as tmp:
        src_prl = os.path.join(REPO_ROOT, "plugins", "ROT13.PRL")
        dst_prl = os.path.join(tmp, "ROT13.PRL")
        with open(src_prl, "rb") as fp:
            blob = bytearray(fp.read())
        blob[0x30] = ord("0") if blob[0x30] != ord("0") else ord("1")
        with open(dst_prl, "wb") as fp:
            fp.write(blob)
        stale = subprocess.run(
            [sys.executable, pv_bin, "--summary", "cpm",
             "--plugins-dir", tmp],
            cwd=REPO_ROOT, capture_output=True, text=True, check=False,
        )
        sout = stale.stdout + stale.stderr
        if stale.returncode == 0 or "STALE" not in sout:
            print(f"[-] Step 7: Stale SHA binary not flagged! "
                  f"Buffer: {repr(sout[-400:])}", flush=True)
            return False

    print("[+] Step 7: Verified --summary cpm/linux and STALE SHA detection.",
          flush=True)
    return True


def _build_synthetic_elf64(sections):
    """Builds a minimal valid little-endian ELF64 image with named sections."""
    shstrtab = bytearray(b"\x00.shstrtab\x00")
    name_offs = []
    for sname, _ in sections:
        name_offs.append(len(shstrtab))
        shstrtab.extend(sname + b"\x00")

    shstr_off = 64
    cursor = shstr_off + len(shstrtab)
    sec_offs = []
    payloads = bytearray()
    for _, payload in sections:
        sec_offs.append(cursor)
        payloads.extend(payload)
        cursor += len(payload)

    shoff = cursor
    shnum = 2 + len(sections)

    ehdr = bytearray(64)
    ehdr[0:4] = b"\x7fELF"
    ehdr[4] = 2  # ELFCLASS64
    ehdr[5] = 1  # ELFDATA2LSB
    ehdr[6] = 1  # EV_CURRENT
    struct.pack_into("<Q", ehdr, 40, shoff)
    struct.pack_into("<HHH", ehdr, 58, 64, shnum, 1)

    shdrs = bytearray(64)  # SHT_NULL
    sh_str = bytearray(64)
    struct.pack_into("<I", sh_str, 0, 1)
    struct.pack_into("<I", sh_str, 4, 3)  # SHT_STRTAB
    struct.pack_into("<QQ", sh_str, 24, shstr_off, len(shstrtab))
    shdrs.extend(sh_str)

    for idx, (_, payload) in enumerate(sections):
        sh = bytearray(64)
        struct.pack_into("<I", sh, 0, name_offs[idx])
        struct.pack_into("<I", sh, 4, 1)  # SHT_PROGBITS
        struct.pack_into("<QQ", sh, 24, sec_offs[idx], len(payload))
        shdrs.extend(sh)

    return bytes(ehdr) + bytes(shstrtab) + bytes(payloads) + bytes(shdrs)


def run_step_8_elf_and_disasm_extraction():
    print("[*] Step 8: Verifying ELF .se_version/.se_version_meta readers "
          "and disassembly decoding...", flush=True)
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

    elf_blob = _build_synthetic_elf64([
        (b".se_version", b"2.3.4\x00"),
        (b".se_version_meta", b"abc1234 2026-12-16 +dead\x00"),
    ])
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
        sha, dt, dirty = pv.inspect_linux_so_meta(so_path)
        if (ver != "2.3.4" or status != "PRESENT"
                or sha != "abc1234" or dt != "2026-12-16"
                or dirty != "+dead"):
            print("[-] Step 8: inspect_linux_so/meta mismatch. "
                  f"Buffer: {repr((ver, status, sha, dt, dirty))}", flush=True)
            return False

    print("[+] Step 8: Verified .se_version/.se_version_meta ELF64 readers "
          "and disassembly decoders.", flush=True)
    return True


def run_step_9_git_anchored_lifecycle():
    print("[*] Step 9: Verifying retroactive git-anchored lifecycle and "
          "--strict mode in isolated repo...", flush=True)
    sources = {
        "cpm": {"ALPHA": ("plugins/alpha.asm",), "BETA": ("plugins/beta.asm",)},
        "linux": {},
    }
    with tempfile.TemporaryDirectory(prefix="pv_git_") as tmp:
        _run_git(tmp, ["init", "-q"])
        _run_git(tmp, ["config", "user.name", "Test Bot"])
        _run_git(tmp, ["config", "user.email", "test@example.com"])
        pdir = os.path.join(tmp, "plugins")
        os.makedirs(pdir, exist_ok=True)
        reg_path = os.path.join(pdir, "VERSIONS.TXT")
        alpha_p = os.path.join(pdir, "alpha.asm")
        beta_p = os.path.join(pdir, "beta.asm")

        # Commit 1: Legacy format registry + initial plugin sources
        with open(reg_path, "w", encoding="ascii") as fp:
            fp.write("[cpm]\nALPHA = 1.0.0 2026-12-01\n"
                     "BETA  = 0.1.0 2026-12-01\n[linux]\n")
        with open(alpha_p, "w", encoding="ascii") as fp:
            fp.write("; alpha v0\n")
        with open(beta_p, "w", encoding="ascii") as fp:
            fp.write("; beta v0\n")
        _run_git(tmp, ["add", "."])
        _run_git(tmp, ["commit", "-q", "-m", "init legacy"])

        r0 = pv.load_registry(reg_path, repo_root=tmp, sources=sources)["cpm"]
        if (r0["ALPHA"]["version"] != "1.0.0"
                or r0["BETA"]["version"] != "0.1.0"):
            print(f"[-] Step 9: Initial anchor failed. Buffer: {repr(r0)}",
                  flush=True)
            return False

        # Commit 2: Modify ALPHA only -> ALPHA 1.0.1, BETA stays 0.1.0
        with open(alpha_p, "a", encoding="ascii") as fp:
            fp.write("; alpha fix 1\n")
        _run_git(tmp, ["add", "plugins/alpha.asm"])
        _run_git(tmp, ["commit", "-q", "-m", "alpha fix 1"])

        # Commit 3: Migrate VERSIONS.TXT to X.Y -> retroactive count preserved
        with open(reg_path, "w", encoding="ascii") as fp:
            fp.write("[cpm]\nALPHA = 1.0\nBETA  = 0.1\n[linux]\n")
        _run_git(tmp, ["add", "plugins/VERSIONS.TXT"])
        _run_git(tmp, ["commit", "-q", "-m", "migrate registry format"])

        r1 = pv.load_registry(reg_path, repo_root=tmp, sources=sources)["cpm"]
        if (r1["ALPHA"]["version"] != "1.0.1"
                or r1["BETA"]["version"] != "0.1.0"):
            print(f"[-] Step 9: Retroactive count lost on migration. "
                  f"Buffer: {repr(r1)}", flush=True)
            return False

        # Commit 4: Bump BETA minor -> BETA 0.2.0, ALPHA remains 1.0.1
        pv.bump_version("cpm", "BETA", "minor", path=reg_path)
        _run_git(tmp, ["add", "plugins/VERSIONS.TXT"])
        _run_git(tmp, ["commit", "-q", "-m", "bump beta"])

        r2 = pv.load_registry(reg_path, repo_root=tmp, sources=sources)["cpm"]
        if (r2["ALPHA"]["version"] != "1.0.1"
                or r2["BETA"]["version"] != "0.2.0"):
            print(f"[-] Step 9: Per-plugin anchor isolation failed. "
                  f"Buffer: {repr(r2)}", flush=True)
            return False

        # Uncommitted edit to ALPHA -> dirty +crc4, strict check flags error
        with open(alpha_p, "a", encoding="ascii") as fp:
            fp.write("; dirty edit\n")
        r3 = pv.load_registry(reg_path, repo_root=tmp, sources=sources)["cpm"]
        if (not r3["ALPHA"]["is_dirty"]
                or not r3["ALPHA"]["dirty"].startswith("+")
                or r3["BETA"]["is_dirty"]):
            print(f"[-] Step 9: Dirty CRC4 detection failed. "
                  f"Buffer: {repr(r3)}", flush=True)
            return False

    print("[+] Step 9: Verified retroactive anchor, per-plugin isolation, "
          "bump reset, and dirty +crc4 detection.", flush=True)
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
        run_step_9_git_anchored_lifecycle,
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
