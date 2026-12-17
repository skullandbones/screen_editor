#!/usr/bin/env python3
"""End-to-end native RomWBW CP/M build test for SEC.COM via SECZ80 toolchain.

Validates:
  1. cpnet_git.py mapping of all 17 SEC.COM C sources, 14 headers,
     BUILDSEC.SUB, and SECLNK.CFG, plus host SEC_CZ80.COM reference build.
  2. Real RomWBW HBIOS -MMAP Far-RAM auto-detection across all 6 tools
     (SEZCPP, SEZP1, SEZCG, SEZOPT, SEZAS, SEZLD).
  3. SEZP1 -MTPA rejection on UI_BROWS.C without activating Far RAM.
  4. Full native RomWBW compilation & linking via SUBMIT BUILDSEC
     (17 C TUs + SECTRM.OBJ + CRT0.OBJ + LIBC.LIB -> SECNEW.COM).
  5. MD0: RAM drive sentinel integrity before and after Far-RAM build.
  6. Live RomWBW execution of SECNEW.COM (Splash, About, Editor, clean exit).
  7. Offline non-GIT.COM HAL_CON.C alias resolution without FILES.GIT.
  8. 100% SHA-256 bit-for-bit parity between native SECNEW.COM and host
     SEC_CZ80.COM (accounting for CP/M 128-byte sector zero padding).
"""

import glob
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
SENTINEL = "MD0_SEC_FAR_GUARD_4B8D2F19_OK"

SEC_C_RELS = [
    "sec_cpm.c",
    "core/buffer.c",
    "core/memory.c",
    "core/editor.c",
    "core/block.c",
    "core/search.c",
    "core/ui_render.c",
    "core/ui_modal.c",
    "core/ui_browser.c",
    "core/config.c",
    "core/plugin_mgr.c",
    "core/beautify.c",
    "core/file_io.c",
    "hal/cpm/hal_cpm_console.c",
    "hal/cpm/hal_cpm_keyboard.c",
    "hal/cpm/hal_cpm_memory.c",
    "hal/cpm/hal_cpm_storage.c",
]

SEC_H_RELS = [
    "include/beautify.h",
    "include/block.h",
    "include/buffer.h",
    "include/config.h",
    "include/editor.h",
    "include/file_io.h",
    "include/hal.h",
    "include/memory.h",
    "include/plugin.h",
    "include/se_plugin_abi.h",
    "include/search.h",
    "include/ui.h",
    "include/ui_browser.h",
    "include/ui_modal.h",
]

FAR_TOOLS = (
    "SEZCPP.COM",
    "SEZP1.COM",
    "SEZCG.COM",
    "SEZOPT.COM",
    "SEZAS.COM",
    "SEZLD.COM",
)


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


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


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


def read_until(fd, marker, timeout=60.0, progress_cb=None):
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
            if progress_cb is not None:
                progress_cb(chunk)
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
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")

    req_files = [emu_bin, rom_bin, cpmcp_bin, cpmrm_bin]
    for tn in FAR_TOOLS:
        req_files.append(os.path.join(REPO_ROOT, tn))
    for ln in ("CRT0.OBJ", "SECTRM.OBJ", "LIBC.LIB"):
        req_files.append(os.path.join(lib_dir, ln))
    for p in req_files:
        if not os.path.exists(p):
            print(f"[-] Step 1: Missing required file: {p}", flush=True)
            return 1

    print("[*] Step 1: Building host SEC_CZ80.COM ref and verifying "
          "cpnet_git.py mapping...", flush=True)
    with tempfile.TemporaryDirectory(prefix="sec_nat_build_") as tmpdir:
        ref_com = os.path.join(tmpdir, "SEC_REF.COM")
        r_ref = subprocess.run(
            [sys.executable,
             os.path.join(REPO_ROOT, "tools", "secz80",
                          "build_sec_secz80.py"),
             "--out", ref_com],
            cwd=REPO_ROOT, capture_output=True, text=True,
        )
        if r_ref.returncode != 0 or not os.path.isfile(ref_com):
            print(f"[-] Step 1: Host SEC_CZ80.COM build failed. "
                  f"Buffer: {repr((r_ref.stdout + r_ref.stderr)[-300:])}",
                  flush=True)
            return 1
        ref_bytes = open(ref_com, "rb").read()

        svc = cpnet_git.CpnetGitService(git_root=tmpdir)
        cfg = cpnet_git.RepoConfig(
            tag="SE", repo_dir=REPO_ROOT, subdir="src",
            eol="CRLF", autosync=True, map_names=True, max_file_kb=0,
        )
        cpm_to_rel, _ = svc._resolve_repo_files(cfg)
        rel_to_cpm = {v: k for k, v in cpm_to_rel.items()}
        missing = [
            r for r in (SEC_C_RELS + SEC_H_RELS) if r not in rel_to_cpm
        ]
        if missing:
            print(f"[-] Step 1: Missing mapped C/H files: {missing}. "
                  f"Buffer: {repr(sorted(cpm_to_rel.items())[:20])}",
                  flush=True)
            return 1
        print(f"[+] Step 1: Host ref={len(ref_bytes)} B, mapped all 17 C "
              f"and 14 H files via cpnet_git.py.", flush=True)

        print("[*] Step 2: Staging isolated RomWBW disk image...", flush=True)
        ws_img = ensure_workspace_image()
        tmp_img = os.path.join(tmpdir, "hd1k_sec_test.img")
        subprocess.run(["cp", "--sparse=always", ws_img, tmp_img], check=True)
        os.chmod(tmp_img, 0o644)

        for tn in FAR_TOOLS:
            cpm_put(cpmrm_bin, cpmcp_bin, tmp_img,
                    os.path.join(REPO_ROOT, tn), tn, user=0)
        for ln in ("CRT0.OBJ", "SECTRM.OBJ", "LIBC.LIB"):
            cpm_put(cpmrm_bin, cpmcp_bin, tmp_img,
                    os.path.join(lib_dir, ln), ln, user=0)

        # Stage SECZ80 standard C headers into C0: and C1:
        for hp in sorted(glob.glob(os.path.join(inc_dir, "*.h"))):
            hbn = os.path.basename(hp).upper()
            stem, ext = os.path.splitext(hbn)
            cpm_h = stem[:8] + ext[:4]
            st_fp = os.path.join(tmpdir, "inc_" + cpm_h)
            stage_cpm_text(open(hp, "rb").read(), st_fp)
            cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, st_fp, cpm_h, user=0)
            cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, st_fp, cpm_h, user=1)

        # Stage GIT.COM tree (17 C + 14 H + FILES.GIT + BUILDSEC + SECLNK)
        fgit_lines = ["; Auto-generated by CP/NET-GIT", "[SE]"]
        for rel in SEC_C_RELS + SEC_H_RELS:
            cpm_name = rel_to_cpm[rel]
            fgit_lines.append(f"{cpm_name}={rel}")
            src_fp = os.path.join(REPO_ROOT, "src", rel)
            st_fp = os.path.join(tmpdir, "u0_" + cpm_name)
            stage_cpm_text(open(src_fp, "rb").read(), st_fp)
            cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, st_fp, cpm_name, user=0)

        fgit_fp = os.path.join(tmpdir, "FILES.GIT")
        stage_cpm_text(
            ("\n".join(fgit_lines) + "\n").encode("ascii"), fgit_fp
        )
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, fgit_fp, "FILES.GIT", user=0)
        bsub_fp = os.path.join(tmpdir, "BUILDSEC.SUB")
        stage_cpm_text(
            open(os.path.join(REPO_ROOT, "src", "BUILDSEC.SUB"), "rb").read(),
            bsub_fp,
        )
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, bsub_fp, "BUILDSEC.SUB", user=0)
        lnk_fp = os.path.join(tmpdir, "SECLNK.CFG")
        stage_cpm_text(
            open(os.path.join(REPO_ROOT, "src", "SECLNK.CFG"), "rb").read(),
            lnk_fp,
        )
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, lnk_fp, "SECLNK.CFG", user=0)

        # Stage offline alias check in C1: (SEZCPP + HAL_CON.C + headers)
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img,
                os.path.join(REPO_ROOT, "SEZCPP.COM"), "SEZCPP.COM", user=1)
        for rel in SEC_H_RELS:
            bn = os.path.basename(rel).upper()
            stem, ext = os.path.splitext(bn)
            cpm_h = stem[:8] + ext[:4]
            st_fp = os.path.join(tmpdir, "u1_" + cpm_h)
            stage_cpm_text(
                open(os.path.join(REPO_ROOT, "src", rel), "rb").read(), st_fp
            )
            cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, st_fp, cpm_h, user=1)
        hal_st = os.path.join(tmpdir, "u1_HAL_CON.C")
        stage_cpm_text(
            open(os.path.join(REPO_ROOT, "src",
                              "hal/cpm/hal_cpm_console.c"), "rb").read(),
            hal_st,
        )
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, hal_st, "HAL_CON.C", user=1)
        print("[+] Step 2: Staged toolchain, libs, GIT.COM tree (C0:), "
              "and offline alias (C1:).", flush=True)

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
                print(f"[-] Step 3: MD0 sentinel verification failed. "
                      f"Buffer: {repr(out_t[-300:])}", flush=True)
                return 1
            print("[+] Step 3: RomWBW booted and MD0: sentinel verified.",
                  flush=True)

            print("[*] Step 4: Running -MMAP probe on all 6 Far-RAM tools...",
                  flush=True)
            for tn in FAR_TOOLS:
                cmd_name = tn[:-4]
                out_m, ok_m = run_cpm_cmd(
                    fd, f"{cmd_name} -MMAP", b"Mem policy=AUTO", timeout=20.0
                )
                if (not ok_m or b"HBIOS=yes" not in out_m
                        or b"Safe AppFar:" not in out_m
                        or b"protected)" not in out_m):
                    print(f"[-] Step 4: {cmd_name} -MMAP failed. "
                          f"Buffer: {repr(out_m[-300:])}", flush=True)
                    return 1
            print("[+] Step 4: All 6 tools passed HBIOS -MMAP probe.",
                  flush=True)

            print("[*] Step 5: Verifying SEZP1 -MTPA rejection on "
                  "SEC_CPM.C...", flush=True)
            out_pp, ok_pp = run_cpm_cmd(
                fd, "SEZCPP SEC_CPM.C MTPA.I",
                b"SEZCPP: OK -> MTPA.I", timeout=90.0,
            )
            if not ok_pp or b"Activating Far RAM" not in out_pp:
                print(f"[-] Step 5: SEZCPP on SEC_CPM.C failed. "
                      f"Buffer: {repr(out_pp[-300:])}", flush=True)
                return 1
            out_tp, ok_tp = run_cpm_cmd(
                fd, "SEZP1 -MTPA MTPA.I MTPA.IR",
                b"SEZP1: compilation failed.", timeout=90.0,
            )
            if (not ok_tp or b"tbl full" not in out_tp
                    or b"Activating Far RAM" in out_tp):
                print(f"[-] Step 5: SEZP1 -MTPA check failed. "
                      f"Buffer: {repr(out_tp[-300:])}", flush=True)
                return 1
            run_cpm_cmd(fd, "ERA MTPA.I", b"C>", timeout=10.0)
            run_cpm_cmd(fd, "ERA MTPA.IR", b"C>", timeout=10.0)
            print("[+] Step 5: SEZP1 -MTPA cleanly rejected overflow "
                  "without activating Far RAM.", flush=True)

            print("[*] Step 6: Running full native 17-TU build via "
                  "SUBMIT BUILDSEC...", flush=True)
            t_bld = time.time()
            os.write(fd, b"SUBMIT BUILDSEC\r")
            seen_objs = [0]
            acc = [b""]

            def _prog(chunk):
                acc[0] += chunk
                while b"\n" in acc[0]:
                    raw_ln, acc[0] = acc[0].split(b"\n", 1)
                    ln = ANSI_RE.sub(b"", raw_ln).decode(
                        "ascii", errors="ignore"
                    ).strip()
                    if not ln:
                        continue
                    if ln.startswith("SEZAS: OK -> "):
                        seen_objs[0] += 1
                        print(f"    [{seen_objs[0]:2d}/17] {ln}", flush=True)
                    elif (ln.endswith("?")
                          or "failed" in ln.lower()
                          or "error" in ln.lower()
                          or "cannot" in ln.lower()
                          or "SEZLD: OK ->" in ln):
                        print(f"    [!] {ln}", flush=True)

            out_b = read_until(
                fd, b"SEZLD: OK -> SECNEW.COM", timeout=4500.0,
                progress_cb=_prog,
            )
            if b"SEZLD: OK -> SECNEW.COM" not in out_b:
                print(f"[-] Step 6: SUBMIT BUILDSEC failed before link. "
                      f"Buffer: {repr(out_b[-500:])}", flush=True)
                return 1
            tail_b = out_b.split(b"SEZLD: OK -> SECNEW.COM", 1)[1]
            if b"C>" not in tail_b:
                out_b += read_until(fd, b"C>", timeout=30.0)
            drain_pty(fd, idle_s=0.1, max_s=0.4)
            dt_bld = time.time() - t_bld
            if (b"Activating Far RAM" not in out_b
                    or b"(MD0 untouched)" not in out_b
                    or b"39 mods, C:44636 D:5850 B:1735" not in out_b):
                print(f"[-] Step 6: Unexpected BUILDSEC link summary. "
                      f"Buffer: {repr(out_b[-500:])}", flush=True)
                return 1
            print(f"[+] Step 6: Native SECNEW.COM built via SUBMIT BUILDSEC "
                  f"in {dt_bld:.1f}s (39 mods, C:44636 D:5850 B:1735).",
                  flush=True)

            print("[*] Step 7: Verifying MD0: sentinel and booting "
                  "SECNEW.COM live...", flush=True)
            out_md, ok_md = run_cpm_cmd(
                fd, "TYPE A:MD0GUARD.TXT", SENTINEL.encode("ascii"),
                timeout=15.0,
            )
            if not ok_md:
                print(f"[-] Step 7: MD0: sentinel corrupted after build! "
                      f"Buffer: {repr(out_md[-300:])}", flush=True)
                return 1
            os.write(fd, b"SECNEW\r")
            out_sp = read_until(fd, b"Active Screen :", timeout=20.0)
            if b"Active Screen :" not in out_sp:
                print(f"[-] Step 7: SECNEW.COM splash missing. "
                      f"Buffer: {repr(out_sp[-400:])}", flush=True)
                return 1
            time.sleep(0.2)
            os.write(fd, b"a")
            out_ab = read_until(fd, b"Antigravity", timeout=15.0)
            if b"Antigravity" not in out_ab:
                print(f"[-] Step 7: SECNEW.COM About screen mismatch. "
                      f"Buffer: {repr(out_ab[-400:])}", flush=True)
                return 1
            time.sleep(0.2)
            os.write(fd, b" ")
            read_until(fd, b"Active Screen :", timeout=15.0)
            time.sleep(0.2)
            os.write(fd, b"e")
            out_ed = read_until(fd, b"Untitled", timeout=15.0)
            if b"Untitled" not in out_ed:
                print(f"[-] Step 7: SECNEW.COM editor entry failed. "
                      f"Buffer: {repr(out_ed[-400:])}", flush=True)
                return 1
            time.sleep(0.2)
            os.write(fd, b"\x11")
            out_q = read_until(fd, b"C>", timeout=15.0)
            if b"C>" not in out_q:
                print(f"[-] Step 7: SECNEW.COM failed clean exit. "
                      f"Buffer: {repr(out_q[-300:])}", flush=True)
                return 1
            drain_pty(fd, idle_s=0.1, max_s=0.4)
            print("[+] Step 7: MD0: intact; SECNEW.COM Splash, About, "
                  "Editor, and clean exit verified.", flush=True)

            print("[*] Step 8: Verifying offline non-GIT.COM HAL_CON.C "
                  "alias in USER 1...", flush=True)
            out_u1, ok_u1 = run_cpm_cmd(
                fd, "USER 1", b"USER 1", prompt=b"C>", timeout=10.0
            )
            if not ok_u1:
                print(f"[-] Step 8: Failed switching to USER 1. "
                      f"Buffer: {repr(out_u1[-300:])}", flush=True)
                return 1
            out_al, ok_al = run_cpm_cmd(
                fd, "SEZCPP -D__CPM__ -D__SECZ80__ -O HAL_CON.I HAL_CPM_.C",
                b"SEZCPP: OK -> HAL_CON.I", timeout=60.0,
            )
            if not ok_al:
                print(f"[-] Step 8: Offline HAL_CON.C alias failed. "
                      f"Buffer: {repr(out_al[-400:])}", flush=True)
                return 1
            print("[+] Step 8: Offline non-GIT.COM HAL_CON.C alias verified.",
                  flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(fd)

        print("[*] Step 9: Verifying 100% SHA-256 bit-for-bit parity "
              "(SECNEW.COM == SEC_CZ80.COM)...", flush=True)
        extracted = os.path.join(tmpdir, "SECNEW.COM")
        cpm_get(cpmcp_bin, tmp_img, "SECNEW.COM", extracted, user=0)
        new_bytes = open(extracted, "rb").read()
        exp_padded = ((len(ref_bytes) + 127) // 128) * 128
        if (len(new_bytes) != exp_padded
                or new_bytes[:len(ref_bytes)] != ref_bytes):
            print(f"[-] Step 9: Parity mismatch! ref={len(ref_bytes)} B "
                  f"new={len(new_bytes)} B (exp {exp_padded} B) "
                  f"h_ref={sha256_bytes(ref_bytes)} "
                  f"h_new={sha256_bytes(new_bytes[:len(ref_bytes)])}",
                  flush=True)
            return 1
        pad_tail = new_bytes[len(ref_bytes):]
        if any(b != 0 for b in pad_tail):
            print(f"[-] Step 9: Non-zero CP/M tail padding: {pad_tail!r}",
                  flush=True)
            return 1
        h_ref = sha256_bytes(ref_bytes)
        print(f"[+] Step 9: 100% SHA-256 bit-for-bit parity verified "
              f"({h_ref[:16]}..., {len(ref_bytes)} B payload).", flush=True)

    elapsed = time.time() - t0
    print(f"[+] All Native RomWBW SEC.COM Build tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
