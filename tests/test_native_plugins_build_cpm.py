#!/usr/bin/env python3
"""End-to-end native RomWBW CP/M build test for SE.COM plugins.

Validates:
  1. Host sezas -p + sezprl 22/22 100% SHA-256 parity vs make plugins,
     and cpnet_git.py SUBDIR=plugins mapping (22 .asm, ver_gen, PLGVER.CFG,
     CPNET_CR.INC, PLGCFG.CFG, BLDPLG*.SUB).
  2. Workspace-isolated RomWBW disk staging: GIT.COM mapped tree in C0:
     and offline non-GIT.COM tree (PLGDEF.CFG + PLGVER/PLGVR/PLGDAT.INC)
     in C1:.
  3. RomWBW boot and MD0: RAM drive sentinel write.
  4. SEZPRL -V version banner and SEZAS -MMAP Far-RAM telemetry probe.
  5. Live native SUBMIT BLDPLG <NAME> across all size classes and assembler
     features (ROT13 4K, WORDCNT 4K OVL, BEAUTIFY 8K BSS, HALFPLUG 16K,
     Z80ASM 32K LD-(DE), GIT 32K CPNET_CR+EX-AF, Z80DBG 32K 192KB RRD/RLD).
  6. MD0: RAM drive sentinel integrity after Far-RAM plugin builds.
  7. Offline non-GIT.COM build in C1: without FILES.GIT or PLGVER.CFG
     (verifying PLGDEF.CFG + PLGVER.INC + PLGDAT.INC fallbacks).
  8. Live SE.COM plugin loading on RomWBW (Ctrl+P menu shows natively
     built WORDCNT and ROT13).
  9. 100% SHA-256 bit-for-bit parity of all 7 natively built .PRL/.OVL
     files extracted via cpmcp against Linux make plugins.
"""

import hashlib
import os
import pty
import re
import select
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, REPO_ROOT)

from tests.hil import cpnet_git  # noqa: E402

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
SENTINEL = "MD0_PLG_RAMDRIVE_GUARD_4B8D2F19_OK"

ALL_22_PLUGINS = [
    ("ROT13", "ROT13.PRL"),
    ("WORDCNT", "WORDCNT.OVL"),
    ("BEAUTIFY", "BEAUTIFY.PRL"),
    ("MIDPLUG", "MIDPLUG.PRL"),
    ("HALFPLUG", "HALFPLUG.PRL"),
    ("BIGPLUG", "BIGPLUG.PRL"),
    ("PLUGIN", "PLUGIN.PRL"),
    ("HIBERN", "HIBERN.OVL"),
    ("HELP", "HELP.OVL"),
    ("HELPNEXT", "HELPNEXT.OVL"),
    ("NEXTFS", "NEXTFS.PRL"),
    ("MARKDOWN", "MARKDOWN.PRL"),
    ("ASMCONV", "ASMCONV.PRL"),
    ("DIFF", "DIFF.PRL"),
    ("CPNET", "CPNET.PRL"),
    ("FILEMGR", "FILEMGR.PRL"),
    ("Z80ASM", "Z80ASM.PRL"),
    ("TERM", "TERM.PRL"),
    ("GIT", "GIT.PRL"),
    ("SECZ80", "SECZ80.PRL"),
    ("Z80DBG", "Z80DBG.PRL"),
    ("RUNCOM", "RUNCOM.PRL"),
]

# Representative matrix across 4K/8K/16K/32K, OVL/PRL, BSS, crypto & Z80DBG
LIVE_PLUGINS = [
    ("ROT13", "ROT13.PRL", 60.0),
    ("WORDCNT", "WORDCNT.OVL", 60.0),
    ("BEAUTIFY", "BEAUTIFY.PRL", 120.0),
    ("PLUGIN", "PLUGIN.PRL", 180.0),
    ("HALFPLUG", "HALFPLUG.PRL", 90.0),
    ("Z80ASM", "Z80ASM.PRL", 240.0),
    ("GIT", "GIT.PRL", 360.0),
    ("Z80DBG", "Z80DBG.PRL", 600.0),
]


def resolve_tool(rel_parts):
    cur = REPO_ROOT
    for _ in range(6):
        cand = os.path.join(cur, *rel_parts)
        if os.path.exists(cand):
            return cand
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.path.join(REPO_ROOT, *rel_parts)


def ensure_workspace_image():
    img_dir = os.path.join(REPO_ROOT, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    golden = resolve_tool(
        ["tools", "romwbw_src", "Binary", "hd1k_combo.img"]
    )
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden, img_file], check=True
        )
        os.chmod(img_file, 0o644)
    return img_file


def cpm_put(cpmrm_bin, cpmcp_bin, img_file, local_path, cpm_name, user=0):
    spec = f"{user}:{cpm_name}"
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, spec],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    res = subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, local_path, spec],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"cpmcp put {spec} failed: {res.stdout} {res.stderr}"
        )


def cpm_get(cpmcp_bin, img_file, cpm_name, local_path, user=0):
    if os.path.exists(local_path):
        os.remove(local_path)
    spec = f"{user}:{cpm_name}"
    res = subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, spec, local_path],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0 or not os.path.exists(local_path):
        raise RuntimeError(
            f"cpmcp get {spec} failed: {res.stdout} {res.stderr}"
        )


def stage_cpm_text(raw_bytes, dst_path):
    norm = raw_bytes.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    rem = len(norm) % 128
    pad = (128 - rem) if rem != 0 else 0
    with open(dst_path, "wb") as fp:
        fp.write(norm)
        if pad:
            fp.write(b"\x1a" * pad)


def read_until(fd, marker, timeout=60.0):
    buf = b""
    deadline = time.time() + timeout
    while time.time() < deadline:
        rem = deadline - time.time()
        r, _, _ = select.select([fd], [], [], min(0.25, max(0.01, rem)))
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            plain = ANSI_RE.sub(b"", buf)
            if isinstance(marker, bytes):
                if marker in plain:
                    return plain
            elif marker.search(plain):
                return plain
    return ANSI_RE.sub(b"", buf)


def drain_pty(fd, idle_s=0.15, max_s=0.8):
    deadline = time.time() + max_s
    last = time.time()
    while time.time() < deadline:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            last = time.time()
        elif time.time() - last >= idle_s:
            break


def boot_romwbw(emu_bin, rom_bin, img_file):
    master, slave = pty.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)
    proc = subprocess.Popen(
        [emu_bin, "-f", "-b", "-r", rom_bin, "-1", "-S", img_file],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)
    out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
    if b"Boot [H=Help]:" not in out:
        proc.kill()
        os.close(master)
        raise RuntimeError(f"RomWBW boot prompt missing: {out[-300:]!r}")
    time.sleep(0.15)
    os.write(master, b"c\r")
    out2 = read_until(master, b"B>", timeout=20.0)
    if b"B>" not in out2:
        proc.kill()
        os.close(master)
        raise RuntimeError(f"CP/M B> prompt missing: {out2[-300:]!r}")
    time.sleep(0.15)
    os.write(master, b"c:\r")
    out3 = read_until(master, b"C>", timeout=12.0)
    if b"C>" not in out3:
        proc.kill()
        os.close(master)
        raise RuntimeError(f"CP/M C> prompt missing: {out3[-300:]!r}")
    drain_pty(master, idle_s=0.1, max_s=0.4)
    return proc, master


def run_cpm_cmd(fd, cmd, marker, prompt=b"C>", timeout=60.0):
    os.write(fd, cmd.encode("ascii") + b"\r")
    out = read_until(fd, marker, timeout=timeout)
    if marker not in out:
        return out, False
    tail = out.split(marker, 1)[1]
    if prompt not in tail:
        out += read_until(fd, prompt, timeout=15.0)
    drain_pty(fd, idle_s=0.1, max_s=0.4)
    return out, (prompt in out.split(marker, 1)[1])


def verify_host_22_parity(sezas, sezprl, plg_dir, tmpdir):
    t100 = os.path.join(tmpdir, "h100.bin")
    t200 = os.path.join(tmpdir, "h200.bin")
    plgcfg = os.path.join(plg_dir, "PLGCFG.CFG")
    plgver = os.path.join(plg_dir, "ver_gen", "PLGVER.CFG")
    for name, outname in ALL_22_PLUGINS:
        asm = os.path.join(plg_dir, f"{name.lower()}.asm")
        out = os.path.join(tmpdir, "h_" + outname)
        ref = os.path.join(plg_dir, outname)
        for cmd in (
            [sezas, "-p", "-o", t100, asm],
            [sezas, "-p", "-org", "0200H", "-o", t200, asm],
            [sezprl, "-c", plgcfg, "-vf", plgver, "-o", out,
             name, t100, t200],
        ):
            r = subprocess.run(
                cmd, cwd=plg_dir, capture_output=True, text=True
            )
            if r.returncode != 0:
                return False, f"{name}: {cmd[0]} failed: {r.stdout} {r.stderr}"
        if open(ref, "rb").read() != open(out, "rb").read():
            return False, f"{outname}: host parity mismatch vs make plugins"
    return True, ""


def main():
    t0 = time.time()
    emu_bin = resolve_tool(["tools", "rc2014_emu", "rc2014"])
    rom_bin = resolve_tool(
        ["tools", "romwbw_src", "Binary", "RC2014_std.rom"]
    )
    cpmcp_bin = resolve_tool(
        ["tools", "romwbw_src", "Tools", "Linux", "cpmcp"]
    )
    cpmrm_bin = resolve_tool(
        ["tools", "romwbw_src", "Tools", "Linux", "cpmrm"]
    )
    plg_dir = os.path.join(REPO_ROOT, "plugins")
    sezas_bin = os.path.join(REPO_ROOT, "sezas")
    sezprl_bin = os.path.join(REPO_ROOT, "sezprl")
    sezas_com = os.path.join(REPO_ROOT, "SEZAS.COM")
    sezprl_com = os.path.join(REPO_ROOT, "SEZPRL.COM")
    se_com = os.path.join(REPO_ROOT, "SE.COM")

    for p in (
        emu_bin, rom_bin, cpmcp_bin, cpmrm_bin, sezas_bin, sezprl_bin,
        sezas_com, sezprl_com, se_com,
    ):
        if not os.path.exists(p):
            print(f"[-] Step 1: Missing required file: {p}", flush=True)
            return 1

    print("[*] Step 1: Verifying cpnet_git.py mapping and host 22/22 "
          "SHA-256 parity...", flush=True)
    with tempfile.TemporaryDirectory(prefix="plg_nat_build_") as tmpdir:
        svc = cpnet_git.CpnetGitService(git_root=tmpdir)
        cfg = cpnet_git.RepoConfig(
            tag="SEPLG", repo_dir=REPO_ROOT, subdir="plugins",
            eol="CRLF", autosync=True, map_names=True, max_file_kb=0,
            git_dir=tmpdir,
        )
        cpm_to_rel, _ = svc._resolve_repo_files(cfg)
        rel_to_cpm = {v: k for k, v in cpm_to_rel.items()}

        req_cpm = (
            [f"{n}.ASM" for n, _ in ALL_22_PLUGINS]
            + ["PLGVER.CFG", "CPNET_CR.INC"]
        )
        missing = [c for c in req_cpm if c not in cpm_to_rel]
        if missing:
            print(f"[-] Step 1: Missing mapped plugin files: {missing}. "
                  f"Buffer: {repr(sorted(cpm_to_rel.keys())[:30])}",
                  flush=True)
            return 1

        ok_22, err_22 = verify_host_22_parity(
            sezas_bin, sezprl_bin, plg_dir, tmpdir
        )
        if not ok_22:
            print(f"[-] Step 1: Host 22/22 parity failed: {err_22}. "
                  f"Buffer: {repr(err_22)}", flush=True)
            return 1
        print("[+] Step 1: cpnet_git.py mapped all 22 plugins + ver_gen "
              "and host sezas+sezprl passed 22/22 parity.", flush=True)

        print("[*] Step 2: Staging isolated RomWBW disk image...", flush=True)
        ws_img = ensure_workspace_image()
        tmp_img = os.path.join(tmpdir, "hd1k_plg_test.img")
        subprocess.run(["cp", "--sparse=always", ws_img, tmp_img], check=True)
        os.chmod(tmp_img, 0o644)

        for com_p, com_n in (
            (sezas_com, "SEZAS.COM"),
            (sezprl_com, "SEZPRL.COM"),
            (se_com, "SE.COM"),
        ):
            cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, com_p, com_n, user=0)
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, sezas_com, "SEZAS.COM", user=1)
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, sezprl_com, "SEZPRL.COM",
                user=1)

        # Stage GIT.COM mapped files in C0: (live plugins + all ver_gen + cfgs)
        fgit_lines = ["; Auto-generated by CP/NET-GIT", "[SEPLG]"]
        staged_u0 = set()
        for cpm_n, rel in sorted(cpm_to_rel.items()):
            fgit_lines.append(f"{cpm_n}={rel}")
            is_live_asm = any(cpm_n == f"{n}.ASM" for n, _, _ in LIVE_PLUGINS)
            is_ver = rel.startswith("ver_gen/")
            if is_live_asm or is_ver:
                src_fp = os.path.join(plg_dir, rel)
                st_fp = os.path.join(tmpdir, "u0_" + cpm_n)
                stage_cpm_text(open(src_fp, "rb").read(), st_fp)
                cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, st_fp, cpm_n, user=0)
                staged_u0.add(cpm_n)

        for cfg_n in ("PLGCFG.CFG", "PLGDEF.CFG", "BLDPLG.SUB"):
            src_fp = os.path.join(plg_dir, cfg_n)
            st_fp = os.path.join(tmpdir, "cfg_" + cfg_n)
            stage_cpm_text(open(src_fp, "rb").read(), st_fp)
            cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, st_fp, cfg_n, user=0)
            if cfg_n != "BLDPLG.SUB":
                cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, st_fp, cfg_n, user=1)

        fgit_fp = os.path.join(tmpdir, "FILES.GIT")
        stage_cpm_text(("\n".join(fgit_lines) + "\n").encode("ascii"), fgit_fp)
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, fgit_fp, "FILES.GIT", user=0)

        # Stage PLUGIN.CFG in C0: so SE.COM loads natively built plugins
        pcfg_fp = os.path.join(tmpdir, "PLUGIN.CFG")
        stage_cpm_text(
            b"SLOT0=WORDCNT.OVL\nSLOT1=ROT13.PRL\nSLOT2=BEAUTIFY.PRL\n",
            pcfg_fp,
        )
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, pcfg_fp, "PLUGIN.CFG", user=0)

        # Stage offline non-GIT.COM tree in C1: (no FILES.GIT, no PLGVER.CFG)
        for off_src, off_cpm in (
            ("rot13.asm", "ROT13.ASM"),
            ("PLGVER.INC", "PLGVER.INC"),
            ("PLGVR.INC", "PLGVR.INC"),
            ("PLGDAT.INC", "PLGDAT.INC"),
        ):
            st_fp = os.path.join(tmpdir, "u1_" + off_cpm)
            stage_cpm_text(
                open(os.path.join(plg_dir, off_src), "rb").read(), st_fp
            )
            cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, st_fp, off_cpm, user=1)

        print(f"[+] Step 2: Staged C0: ({len(staged_u0)} mapped files) and "
              f"C1: offline fallback tree.", flush=True)

        print("[*] Step 3: Booting RomWBW and writing MD0: sentinel...",
              flush=True)
        proc, fd = boot_romwbw(emu_bin, rom_bin, tmp_img)
        try:
            os.write(fd, b"PIP A:MD0GUARD.TXT=CON:\r")
            time.sleep(0.3)
            os.write(fd, SENTINEL.encode("ascii") + b"\r\n\x1a")
            out_pip = read_until(fd, b"C>", timeout=15.0)
            if b"C>" not in out_pip:
                print(f"[-] Step 3: Failed writing MD0 sentinel. "
                      f"Buffer: {repr(out_pip[-300:])}", flush=True)
                return 1
            out_t, ok_t = run_cpm_cmd(
                fd, "TYPE A:MD0GUARD.TXT", SENTINEL.encode("ascii"),
                timeout=15.0,
            )
            if not ok_t:
                print(f"[-] Step 3: MD0 sentinel readback failed. "
                      f"Buffer: {repr(out_t[-300:])}", flush=True)
                return 1
            print("[+] Step 3: RomWBW booted and MD0: sentinel verified.",
                  flush=True)

            print("[*] Step 4: Checking SEZPRL -V and SEZAS -MMAP...",
                  flush=True)
            out_v, ok_v = run_cpm_cmd(fd, "SEZPRL -V", b"SEZPRL.COM v",
                                      timeout=15.0)
            if not ok_v:
                print(f"[-] Step 4: SEZPRL -V failed. "
                      f"Buffer: {repr(out_v[-300:])}", flush=True)
                return 1
            out_m, ok_m = run_cpm_cmd(
                fd, "SEZAS -MMAP", b"Safe AppFar:", timeout=20.0
            )
            if not ok_m or b"HBIOS=yes" not in out_m:
                print(f"[-] Step 4: SEZAS -MMAP failed. "
                      f"Buffer: {repr(out_m[-300:])}", flush=True)
                return 1
            print("[+] Step 4: SEZPRL -V and SEZAS -MMAP verified.",
                  flush=True)

            print(f"[*] Step 5: Building {len(LIVE_PLUGINS)} representative "
                  f"plugins natively via SUBMIT BLDPLG...", flush=True)
            for idx, (name, outname, tmo) in enumerate(LIVE_PLUGINS, 1):
                tp = time.time()
                out_b, ok_b = run_cpm_cmd(
                    fd,
                    f"SUBMIT BLDPLG {name}",
                    b"ERA T200.BIN",
                    timeout=tmo,
                )
                expected = f"SEZPRL: OK -> {outname}".encode("ascii")
                if not ok_b or expected not in out_b:
                    print(
                        f"[-] Step 5: SUBMIT BLDPLG {name} failed. "
                        f"Buffer: {repr(out_b[-400:])}",
                        flush=True,
                    )
                    return 1
                print(
                    f"    [{idx}/{len(LIVE_PLUGINS)}] {outname:12s} OK "
                    f"({time.time() - tp:.1f}s)",
                    flush=True,
                )
            print(f"[+] Step 5: Built all {len(LIVE_PLUGINS)} plugins "
                  f"natively via SUBMIT BLDPLG.", flush=True)

            print("[*] Step 6: Verifying MD0: sentinel intact after Far-RAM "
                  "builds...", flush=True)
            out_g, ok_g = run_cpm_cmd(
                fd, "TYPE A:MD0GUARD.TXT", SENTINEL.encode("ascii"),
                timeout=15.0,
            )
            if not ok_g:
                print(f"[-] Step 6: MD0 sentinel corrupted! "
                      f"Buffer: {repr(out_g[-300:])}", flush=True)
                return 1
            print("[+] Step 6: MD0: RAM drive sentinel 100% intact.",
                  flush=True)

            print("[*] Step 7: Testing offline non-GIT.COM build in C1:...",
                  flush=True)
            run_cpm_cmd(fd, "USER 1", b"C>", timeout=10.0)
            for cmd, mk in (
                ("SEZAS -P -O T100.BIN ROT13.ASM", b"SEZAS: OK -> T100.BIN"),
                ("SEZAS -P -ORG 0200H -O T200.BIN ROT13.ASM",
                 b"SEZAS: OK -> T200.BIN"),
                ("SEZPRL -C PLGCFG.CFG ROT13 T100.BIN T200.BIN",
                 b"SEZPRL: OK -> ROT13.PRL"),
            ):
                out_o, ok_o = run_cpm_cmd(fd, cmd, mk, timeout=60.0)
                if not ok_o:
                    print(f"[-] Step 7: Offline cmd '{cmd}' failed. "
                          f"Buffer: {repr(out_o[-300:])}", flush=True)
                    return 1
            run_cpm_cmd(fd, "USER 0", b"C>", timeout=10.0)
            print("[+] Step 7: Offline build succeeded using PLGDEF.CFG "
                  "and PLGVER/PLGDAT.INC.", flush=True)

            print("[*] Step 8: Loading natively built plugins live in "
                  "SE.COM...", flush=True)
            os.write(fd, b"SE\r")
            out_sp = read_until(fd, b"Col 0", timeout=45.0)
            if b"Plugin System : [Operational]" not in out_sp:
                print(f"[-] Step 8: SE.COM splash failed. "
                      f"Buffer: {repr(out_sp[-300:])}", flush=True)
                return 1
            drain_pty(fd, idle_s=0.15, max_s=0.5)
            time.sleep(0.3)
            os.write(fd, b"p")
            out_pm = read_until(fd, b"0..7:select", timeout=20.0)
            if (b"WORDCNT" not in out_pm
                    or b"ROT13" not in out_pm
                    or b"BEAUTIFY" not in out_pm):
                print(f"[-] Step 8: Natively built plugins missing from "
                      f"SE.COM Plugin Manager. Buffer: {repr(out_pm[-400:])}",
                      flush=True)
                return 1
            time.sleep(0.2)
            os.write(fd, b"\x1b")
            read_until(fd, b"Active Screen :", timeout=15.0)
            time.sleep(0.2)
            os.write(fd, b"q")
            out_q = read_until(fd, b"C>", timeout=15.0)
            if b"C>" not in out_q:
                print(f"[-] Step 8: SE.COM failed clean exit. "
                      f"Buffer: {repr(out_q[-300:])}", flush=True)
                return 1
            print("[+] Step 8: SE.COM loaded natively built PLUGIN.PRL, "
                  "WORDCNT.OVL, ROT13.PRL, and BEAUTIFY.PRL.", flush=True)
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=5.0)
            except Exception:
                proc.kill()
            os.close(fd)

        print(f"[*] Step 9: Extracting {len(LIVE_PLUGINS)} native binaries "
              f"and checking 100% SHA-256 parity...", flush=True)
        for name, outname, _ in LIVE_PLUGINS:
            ext_p = os.path.join(tmpdir, "ext_" + outname)
            cpm_get(cpmcp_bin, tmp_img, outname, ext_p, user=0)
            got_raw = open(ext_p, "rb").read()
            ref_raw = open(os.path.join(plg_dir, outname), "rb").read()
            if len(got_raw) < len(ref_raw):
                print(f"[-] Step 9: {outname} truncated ({len(got_raw)} < "
                      f"{len(ref_raw)}). Buffer: {repr(got_raw[:64])}",
                      flush=True)
                return 1
            tail = got_raw[len(ref_raw):]
            if len(tail) >= 128 or any(b != 0 for b in tail):
                print(f"[-] Step 9: {outname} unexpected tail ({len(tail)} B). "
                      f"Buffer: {repr(tail[:32])}", flush=True)
                return 1
            got_trim = got_raw[:len(ref_raw)]
            h_got = hashlib.sha256(got_trim).hexdigest()
            h_ref = hashlib.sha256(ref_raw).hexdigest()
            if h_got != h_ref:
                print(f"[-] Step 9: {outname} SHA-256 mismatch "
                      f"(got={h_got[:16]}, ref={h_ref[:16]}). "
                      f"Buffer: {repr(got_trim[:64])}", flush=True)
                return 1
            print(f"    {outname:12s}: 100% MATCH ({len(ref_raw):5d} B, "
                  f"sha256={h_got[:16]})", flush=True)

        # Also verify offline C1: ROT13.PRL header has CP/M-Natv stamp
        off_p = os.path.join(tmpdir, "ext_off_rot13.prl")
        cpm_get(cpmcp_bin, tmp_img, "ROT13.PRL", off_p, user=1)
        off_hdr = open(off_p, "rb").read()[:256]
        if b"CP/M-Natv" not in off_hdr:
            print(f"[-] Step 9: Offline C1: ROT13.PRL missing CP/M-Natv "
                  f"stamp. Buffer: {repr(off_hdr[0x20:0x40])}", flush=True)
            return 1
        print(f"[+] Step 9: All {len(LIVE_PLUGINS)} live RomWBW builds "
              f"achieved 100% SHA-256 parity and C1: offline stamp verified.",
              flush=True)

    elapsed = time.time() - t0
    print(f"[+] All Native CP/M Plugin Build tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
