#!/usr/bin/env python3
"""End-to-end native RomWBW CP/M build test for SE.COM via SEZAS.COM.

Validates:
  1. cpnet_git.py --MAX-KB 0 mapping and SE_VERSI.INC synthesis.
  2. SEZAS -MMAP real RomWBW HBIOS Far-RAM auto-detection telemetry.
  3. SEZAS -MTPA rejection without activating Far RAM.
  4. Native RomWBW SEZAS -B -MAUTO -O SE_NEW.COM SE.ASM (FILES.GIT mode).
  5. MD0: RAM drive integrity before and after Far-RAM assembly.
  6. 100% SHA-256 bit-for-bit parity between native SE_NEW.COM and SE.COM.
  7. Live RomWBW execution of SE_NEW.COM (Splash + About screens).
  8. Offline non-GIT.COM build using HAL_MEM/HAL_STOR/HAL_CON + SE_VER.INC
     with -MFAR -MBANKS 3 and live About-screen verification.
"""

import hashlib
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, REPO_ROOT)

from tests.hil import cpnet_git  # noqa: E402

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
SENTINEL = "MD0_RAMDRIVE_GUARD_9A7C5E31_OK"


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


def sha256_file(path):
    with open(path, "rb") as fp:
        return hashlib.sha256(fp.read()).hexdigest()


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
    # Normalize to CRLF and pad final 128-byte sector with 0x1A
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
    sezas_com = os.path.join(REPO_ROOT, "SEZAS.COM")
    se_ref_com = os.path.join(REPO_ROOT, "SE.COM")
    for p in (emu_bin, rom_bin, cpmcp_bin, cpmrm_bin, sezas_com, se_ref_com):
        if not os.path.exists(p):
            print(f"[-] Step 1: Missing required file: {p}", flush=True)
            return 1

    print("[*] Step 1: Verifying cpnet_git.py mapping & SE_VERSI.INC...",
          flush=True)
    with tempfile.TemporaryDirectory(prefix="se_nat_build_") as tmpdir:
        svc = cpnet_git.CpnetGitService(git_root=tmpdir)
        cfg = cpnet_git.RepoConfig(
            tag="SE",
            repo_dir=REPO_ROOT,
            subdir="src",
            eol="CRLF",
            autosync=True,
            map_names=True,
            max_file_kb=0,
        )
        cpm_to_rel, skipped = svc._resolve_repo_files(cfg)
        required_rels = {
            "se.asm",
            "core/ui_browser.asm",
            "core/plugin_mgr.asm",
            "include/se_version.inc",
            "hal/cpm/hal_cpm_memory.asm",
            "hal/cpm/hal_cpm_storage.asm",
            "hal/cpm/hal_cpm_console.asm",
        }
        rel_to_cpm = {v: k for k, v in cpm_to_rel.items()}
        missing = [r for r in sorted(required_rels) if r not in rel_to_cpm]
        if missing:
            print(f"[-] Step 1: Missing mapped files: {missing}. "
                  f"Buffer: {repr(sorted(cpm_to_rel.items())[:20])}",
                  flush=True)
            return 1
        print(f"[+] Step 1: Mapped {len(cpm_to_rel)} files (skipped={skipped})"
              f", SE_VERSI.INC={rel_to_cpm['include/se_version.inc']}.",
              flush=True)

        print("[*] Step 2: Staging isolated RomWBW disk image...", flush=True)
        ws_img = ensure_workspace_image()
        tmp_img = os.path.join(tmpdir, "hd1k_test.img")
        subprocess.run(["cp", "--sparse=always", ws_img, tmp_img], check=True)
        os.chmod(tmp_img, 0o644)

        # Erase any pre-existing SE.COM on tmp_img so SENEW/SEOFF execute alone
        subprocess.run(
            [cpmrm_bin, "-f", "wbw_hd1k_0", tmp_img, "0:SE.COM"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        # Stage SEZAS.COM in C0: and C1:
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, sezas_com, "SEZAS.COM", user=0)
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, sezas_com, "SEZAS.COM", user=1)

        # Stage GIT.COM-style FILES.GIT + all SE.COM sources into C0:
        files_git_lines = ["; Auto-generated by CP/NET-GIT", "[SE]"]
        se_asm_needed = [
            "se.asm",
            "include/config.inc",
            "include/hal.inc",
            "include/buffer.inc",
            "include/editor.inc",
            "include/block.inc",
            "include/search.inc",
            "include/ui.inc",
            "include/file_io.inc",
            "include/plugin.inc",
            "include/se_version.inc",
            "hal/cpm/hal_cpm_memory.asm",
            "hal/cpm/hal_cpm_storage.asm",
            "hal/cpm/hal_cpm_console.asm",
            "core/block.asm",
            "core/ui_render.asm",
            "core/buffer.asm",
            "core/memory.asm",
            "core/editor.asm",
            "core/search.asm",
            "core/config.asm",
            "core/ui_browser.asm",
            "core/plugin_mgr.asm",
            "core/plugin_tramp.asm",
        ]
        for rel in se_asm_needed:
            cpm_name = rel_to_cpm[rel]
            files_git_lines.append(f"{cpm_name}={rel}")
            src_fp = os.path.join(REPO_ROOT, "src", rel)
            st_fp = os.path.join(tmpdir, "u0_" + cpm_name)
            stage_cpm_text(open(src_fp, "rb").read(), st_fp)
            cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, st_fp, cpm_name, user=0)

        fgit_fp = os.path.join(tmpdir, "FILES.GIT")
        stage_cpm_text(
            ("\n".join(files_git_lines) + "\n").encode("ascii"), fgit_fp
        )
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, fgit_fp, "FILES.GIT", user=0)
        bsub_src = os.path.join(REPO_ROOT, "src", "BUILDSE.SUB")
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, bsub_src, "BUILDSE.SUB", user=0)

        # Stage offline non-GIT.COM sources into C1: (no FILES.GIT/SE_VERSI)
        offline_aliases = {
            "hal/cpm/hal_cpm_memory.asm": "HAL_MEM.ASM",
            "hal/cpm/hal_cpm_storage.asm": "HAL_STOR.ASM",
            "hal/cpm/hal_cpm_console.asm": "HAL_CON.ASM",
        }
        for rel in se_asm_needed:
            if rel == "include/se_version.inc":
                continue
            if rel in offline_aliases:
                cpm_name = offline_aliases[rel]
            else:
                base = os.path.basename(rel).upper()
                stem, ext = os.path.splitext(base)
                cpm_name = stem[:8] + ext[:4]
            src_fp = os.path.join(REPO_ROOT, "src", rel)
            st_fp = os.path.join(tmpdir, "u1_" + cpm_name)
            stage_cpm_text(open(src_fp, "rb").read(), st_fp)
            cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, st_fp, cpm_name, user=1)
        sver_fp = os.path.join(tmpdir, "u1_SE_VER.INC")
        stage_cpm_text(
            open(os.path.join(REPO_ROOT, "src", "SE_VER.INC"), "rb").read(),
            sver_fp,
        )
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, sver_fp, "SE_VER.INC", user=1)
        print("[+] Step 2: Staged GIT.COM tree (C0:) and offline tree (C1:).",
              flush=True)

        print("[*] Step 3: Booting RomWBW and writing MD0: sentinel...",
              flush=True)
        proc, fd = boot_romwbw(emu_bin, rom_bin, tmp_img)
        try:
            # Create sentinel file on MD0: (A:) via PIP CON:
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

            print("[*] Step 4: Running SEZAS -MMAP hardware probe...",
                  flush=True)
            out_m, ok_m = run_cpm_cmd(
                fd, "SEZAS -MMAP", b"Mem policy=AUTO", timeout=20.0
            )
            if (not ok_m or b"HBIOS=yes" not in out_m
                    or b"Safe AppFar:" not in out_m
                    or b"protected)" not in out_m):
                print(f"[-] Step 4: SEZAS -MMAP probe failed. "
                      f"Buffer: {repr(out_m[-400:])}", flush=True)
                return 1
            print("[+] Step 4: SEZAS -MMAP HBIOS Far-RAM probe verified.",
                  flush=True)

            print("[*] Step 5: Verifying SEZAS -MTPA rejection...", flush=True)
            out_tpa, ok_tpa = run_cpm_cmd(
                fd, "SEZAS -B -MTPA -O SE_BAD.COM SE.ASM",
                b"sym table full (-MTPA)", timeout=45.0,
            )
            if not ok_tpa or b"Activating Far RAM" in out_tpa:
                print(f"[-] Step 5: SEZAS -MTPA check failed. "
                      f"Buffer: {repr(out_tpa[-400:])}", flush=True)
                return 1
            print("[+] Step 5: SEZAS -MTPA rejected cleanly without Far RAM.",
                  flush=True)

            print("[*] Step 6: Building SENEW.COM natively on RomWBW "
                  "(SEZAS -B -MAUTO)...", flush=True)
            t_asm = time.time()
            out_b, ok_b = run_cpm_cmd(
                fd, "SEZAS -B -MAUTO -O SENEW.COM SE.ASM",
                b"SEZAS: OK -> SENEW.COM", timeout=480.0,
            )
            dt_asm = time.time() - t_asm
            if (not ok_b
                    or b"Mem probe: HBIOS=yes" not in out_b
                    or b"Activating Far RAM" not in out_b
                    or b"(MD0 untouched)" not in out_b
                    or b"(C:44800 D:0 B:0)" not in out_b):
                print(f"[-] Step 6: Native SENEW.COM assembly failed. "
                      f"Buffer: {repr(out_b[-500:])}", flush=True)
                return 1
            print(f"[+] Step 6: Native SENEW.COM built in {dt_asm:.1f}s "
                  f"(C:44800, pre-use Far telemetry verified).", flush=True)

            print("[*] Step 7: Verifying MD0: integrity and booting "
                  "SENEW.COM...", flush=True)
            out_md, ok_md = run_cpm_cmd(
                fd, "TYPE A:MD0GUARD.TXT", SENTINEL.encode("ascii"),
                timeout=15.0,
            )
            if not ok_md:
                print(f"[-] Step 7: MD0: sentinel corrupted after Far build! "
                      f"Buffer: {repr(out_md[-300:])}", flush=True)
                return 1
            os.write(fd, b"SENEW\r")
            out_sp = read_until(fd, b"Active Screen :", timeout=20.0)
            if b"Active Screen :" not in out_sp:
                print(f"[-] Step 7: SENEW.COM splash screen missing. "
                      f"Buffer: {repr(out_sp[-400:])}", flush=True)
                return 1
            time.sleep(0.2)
            os.write(fd, b"a")
            out_ab = read_until(fd, b"Antigravity", timeout=15.0)
            if b"version 1.5." not in out_ab or b"Antigravity" not in out_ab:
                print(f"[-] Step 7: SENEW.COM About screen mismatch. "
                      f"Buffer: {repr(out_ab[-400:])}", flush=True)
                return 1
            time.sleep(0.2)
            os.write(fd, b" ")
            read_until(fd, b"Active Screen :", timeout=15.0)
            time.sleep(0.2)
            os.write(fd, b"q")
            out_q = read_until(fd, b"C>", timeout=15.0)
            if b"C>" not in out_q:
                print(f"[-] Step 7: SENEW.COM failed clean exit. "
                      f"Buffer: {repr(out_q[-300:])}", flush=True)
                return 1
            drain_pty(fd, idle_s=0.1, max_s=0.4)
            print("[+] Step 7: MD0: 100% intact and SENEW.COM Splash/About "
                  "verified.", flush=True)

            print("[*] Step 8: Verifying offline non-GIT.COM build "
                  "(-MFAR -MBANKS 3, SE_VER.INC)...", flush=True)
            out_u1, ok_u1 = run_cpm_cmd(
                fd, "USER 1", b"USER 1", prompt=b"C>", timeout=10.0
            )
            if not ok_u1:
                print(f"[-] Step 8: Failed switching to USER 1. "
                      f"Buffer: {repr(out_u1[-300:])}", flush=True)
                return 1
            out_off, ok_off = run_cpm_cmd(
                fd, "SEZAS -B -MFAR -MBANKS 3 -O SEOFF.COM SE.ASM",
                b"SEZAS: OK -> SEOFF.COM", timeout=480.0,
            )
            if (not ok_off
                    or b"Mem policy=FAR" not in out_off
                    or b"banks=3/3 [96K]" not in out_off):
                print(f"[-] Step 8: Offline SEOFF.COM build failed. "
                      f"Buffer: {repr(out_off[-500:])}", flush=True)
                return 1
            os.write(fd, b"SEOFF\r")
            out_osp = read_until(fd, b"Active Screen :", timeout=20.0)
            if b"Active Screen :" not in out_osp:
                print(f"[-] Step 8: SEOFF.COM splash missing. "
                      f"Buffer: {repr(out_osp[-400:])}", flush=True)
                return 1
            time.sleep(0.2)
            os.write(fd, b"a")
            out_oab = read_until(fd, b"CP/M Native)", timeout=15.0)
            if b"version 1.5.x (CP/M Native)" not in out_oab:
                print(f"[-] Step 8: SEOFF.COM About fallback mismatch. "
                      f"Buffer: {repr(out_oab[-400:])}", flush=True)
                return 1
            time.sleep(0.2)
            os.write(fd, b" ")
            read_until(fd, b"Active Screen :", timeout=15.0)
            time.sleep(0.2)
            os.write(fd, b"q")
            read_until(fd, b"C>", timeout=15.0)
            print("[+] Step 8: Offline non-GIT.COM build & SE_VER.INC "
                  "verified.", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(fd)

        print("[*] Step 9: Verifying SHA-256 bit-for-bit parity "
              "(SENEW.COM == SE.COM)...", flush=True)
        extracted = os.path.join(tmpdir, "SENEW.COM")
        cpm_get(cpmcp_bin, tmp_img, "SENEW.COM", extracted, user=0)
        h_ref = sha256_file(se_ref_com)
        h_new = sha256_file(extracted)
        if h_ref != h_new:
            print(f"[-] Step 9: SHA-256 mismatch! ref={h_ref} new={h_new} "
                  f"sizes=({os.path.getsize(se_ref_com)}, "
                  f"{os.path.getsize(extracted)})", flush=True)
            return 1
        print(f"[+] Step 9: 100% SHA-256 parity verified ({h_new[:16]}..., "
              f"{os.path.getsize(extracted)} B).", flush=True)

    elapsed = time.time() - t0
    print(f"[+] All Native RomWBW SE.COM Build tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
