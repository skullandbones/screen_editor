#!/usr/bin/env python3
"""
test_se_version.py - Verify SE.COM v1.5.<rev> auto-versioning and About screen.

Validates:
  1. Isolated git repository behavior of tools/gen_se_version.py:
     - Initial version-bump commit (src/SE_VERSION = 1.5) -> version 1.5.0
     - Unrelated commit (docs/) leaves rev and commit metadata unchanged
     - SE.COM source commits auto-increment rev (1.5.1, 1.5.2)
     - Local uncommitted edits append +<crc4> suffix
     - Subsequent bump of src/SE_VERSION (1.6) resets rev to 1.6.0
  2. Live src/include/se_version.inc format and SE.COM binary embedding
     plus PLUGIN_HOST_API version word (0x0150).
  3. Live SE.COM About screen ('A' from Splash) on RomWBW RC2014 emulator
     renders the auto-generated version, commit SHA, and date cleanly.
"""

import os
import pty
import re
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import tty

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
WORKSPACE_ROOT = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))

import gen_se_version  # noqa: E402


def git_run(repo, args, env=None):
    res = subprocess.run(
        ["git"] + args,
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="ascii", newline="\n") as fp:
        fp.write(text)


def parse_map_symbol(map_path, sym_name):
    with open(map_path, "r", encoding="ascii", errors="ignore") as fp:
        for line in fp:
            parts = line.strip().split()
            if (
                len(parts) >= 3
                and parts[0] == sym_name
                and parts[1] == "="
                and parts[2].startswith("$")
            ):
                return int(parts[2][1:], 16)
    return None


def read_until(fd, needle, timeout=15.0):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                buf += chunk
                if needle in buf:
                    return True, buf
            except OSError:
                break
    return False, buf


def drain(fd, quiet=0.15):
    time.sleep(0.05)
    while True:
        r, _, _ = select.select([fd], [], [], quiet)
        if not r:
            break
        try:
            if not os.read(fd, 4096):
                break
        except OSError:
            break


def step1_isolated_git_lifecycle():
    print(
        "[*] Step 1: Testing gen_se_version.py anchor/increment/reset "
        "lifecycle in isolated git repo...",
        flush=True,
    )
    tmp = tempfile.mkdtemp(prefix="se_ver_test_")
    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = "Test User"
    env["GIT_AUTHOR_EMAIL"] = "test@example.com"
    env["GIT_COMMITTER_NAME"] = "Test User"
    env["GIT_COMMITTER_EMAIL"] = "test@example.com"
    try:
        git_run(tmp, ["init", "-q"], env=env)
        write_text(os.path.join(tmp, "src", "SE_VERSION"), "1.5\n")
        write_text(os.path.join(tmp, "src", "se.asm"), "; base\n")
        write_text(os.path.join(tmp, "src", "core", "editor.asm"), "; ed\n")
        git_run(tmp, ["add", "."], env=env)
        env["GIT_AUTHOR_DATE"] = "2026-12-16T10:00:00Z"
        env["GIT_COMMITTER_DATE"] = "2026-12-16T10:00:00Z"
        git_run(tmp, ["commit", "-q", "-m", "bump 1.5"], env=env)
        sha0 = git_run(tmp, ["rev-parse", "--short", "HEAD"], env=env)

        v0 = gen_se_version.compute_version(tmp)
        exp0 = f"version 1.5.0 ({sha0}, 2026-12-16)"
        if v0 != exp0:
            print(
                f"[-] Step 1: Bump commit mismatch. Expected {exp0!r}, "
                f"got {v0!r}",
                flush=True,
            )
            return False

        # Unrelated docs commit must NOT increment rev or change sha/date
        write_text(os.path.join(tmp, "docs", "note.md"), "unrelated\n")
        git_run(tmp, ["add", "."], env=env)
        env["GIT_AUTHOR_DATE"] = "2026-12-17T10:00:00Z"
        env["GIT_COMMITTER_DATE"] = "2026-12-17T10:00:00Z"
        git_run(tmp, ["commit", "-q", "-m", "unrelated docs"], env=env)
        v_unrel = gen_se_version.compute_version(tmp)
        if v_unrel != exp0:
            print(
                f"[-] Step 1: Unrelated commit altered version. Expected "
                f"{exp0!r}, got {v_unrel!r}",
                flush=True,
            )
            return False

        # First SE.COM source commit -> 1.5.1
        write_text(os.path.join(tmp, "src", "se.asm"), "; change 1\n")
        git_run(tmp, ["add", "."], env=env)
        env["GIT_AUTHOR_DATE"] = "2026-12-18T10:00:00Z"
        env["GIT_COMMITTER_DATE"] = "2026-12-18T10:00:00Z"
        git_run(tmp, ["commit", "-q", "-m", "se change 1"], env=env)
        sha1 = git_run(tmp, ["rev-parse", "--short", "HEAD"], env=env)
        v1 = gen_se_version.compute_version(tmp)
        exp1 = f"version 1.5.1 ({sha1}, 2026-12-18)"
        if v1 != exp1:
            print(
                f"[-] Step 1: First SE.COM change mismatch. Expected "
                f"{exp1!r}, got {v1!r}",
                flush=True,
            )
            return False

        # Second SE.COM source commit (core/editor.asm) -> 1.5.2
        write_text(
            os.path.join(tmp, "src", "core", "editor.asm"), "; ed 2\n"
        )
        git_run(tmp, ["add", "."], env=env)
        env["GIT_AUTHOR_DATE"] = "2026-12-19T10:00:00Z"
        env["GIT_COMMITTER_DATE"] = "2026-12-19T10:00:00Z"
        git_run(tmp, ["commit", "-q", "-m", "se change 2"], env=env)
        sha2 = git_run(tmp, ["rev-parse", "--short", "HEAD"], env=env)
        v2 = gen_se_version.compute_version(tmp)
        exp2 = f"version 1.5.2 ({sha2}, 2026-12-19)"
        if v2 != exp2:
            print(
                f"[-] Step 1: Second SE.COM change mismatch. Expected "
                f"{exp2!r}, got {v2!r}",
                flush=True,
            )
            return False

        # Local uncommitted edit appends +<4hex>
        write_text(os.path.join(tmp, "src", "se.asm"), "; dirty local\n")
        v_dirty = gen_se_version.compute_version(tmp)
        pat_dirty = (
            rf"^version 1\.5\.2\+[0-9a-f]{{4}} \({re.escape(sha2)}, "
            r"2026-12-19\)$"
        )
        if not re.match(pat_dirty, v_dirty):
            print(
                f"[-] Step 1: Dirty CRC4 suffix invalid. Got {v_dirty!r}",
                flush=True,
            )
            return False

        # Clean revert + bump src/SE_VERSION to 1.6 -> resets to 1.6.0
        git_run(tmp, ["checkout", "--", "src/se.asm"], env=env)
        write_text(os.path.join(tmp, "src", "SE_VERSION"), "1.6\n")
        git_run(tmp, ["add", "."], env=env)
        env["GIT_AUTHOR_DATE"] = "2026-12-20T10:00:00Z"
        env["GIT_COMMITTER_DATE"] = "2026-12-20T10:00:00Z"
        git_run(tmp, ["commit", "-q", "-m", "bump 1.6"], env=env)
        sha3 = git_run(tmp, ["rev-parse", "--short", "HEAD"], env=env)
        v3 = gen_se_version.compute_version(tmp)
        exp3 = f"version 1.6.0 ({sha3}, 2026-12-20)"
        if v3 != exp3:
            print(
                f"[-] Step 1: Bump reset mismatch. Expected {exp3!r}, "
                f"got {v3!r}",
                flush=True,
            )
            return False

        print(
            "[+] Step 1: Anchor (1.5.0), unrelated invariance, auto-increment "
            "(1.5.1/1.5.2), dirty +crc4, and bump reset (1.6.0) verified.",
            flush=True,
        )
        return True
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def step2_binary_and_abi_check():
    print(
        "[*] Step 2: Verifying generated se_version.inc, SE.COM binary, "
        "and Host API 0x0150...",
        flush=True,
    )
    ver, about_str = gen_se_version.write_include(REPO_ROOT)
    pat = (
        r"^version 1\.5\.\d+(\+[0-9a-f]{4})? "
        r"\([0-9a-f]{7,12}, \d{4}-\d{2}-\d{2}\) \(Z80 Assembly\)$"
    )
    if not re.match(pat, about_str):
        print(
            f"[-] Step 2: Generated About string malformed: {about_str!r}",
            flush=True,
        )
        return None
    if len(about_str) > 76:
        print(
            f"[-] Step 2: About string too wide ({len(about_str)} chars): "
            f"{about_str!r}",
            flush=True,
        )
        return None

    se_path = os.path.join(REPO_ROOT, "SE.COM")
    map_path = os.path.join(REPO_ROOT, "SE.map")
    with open(se_path, "rb") as fp:
        se_bin = fp.read()
    expected_bytes = about_str.encode("ascii") + b"$"
    if expected_bytes not in se_bin:
        print(
            f"[-] Step 2: SE.COM missing expected STR_ABOUT_VERSION "
            f"{expected_bytes!r}",
            flush=True,
        )
        return None

    api_addr = parse_map_symbol(map_path, "PLUGIN_HOST_API")
    if api_addr is None:
        print("[-] Step 2: PLUGIN_HOST_API missing in SE.map.", flush=True)
        return None
    off = api_addr - 0x0100
    magic = se_bin[off:off + 2]
    abi_ver = struct.unpack_from("<H", se_bin, off + 2)[0]
    if magic != b"SE" or abi_ver != 0x0150:
        print(
            f"[-] Step 2: Host API header mismatch: magic={magic!r}, "
            f"ver=0x{abi_ver:04X}",
            flush=True,
        )
        return None

    print(
        f"[+] Step 2: SE.COM verified with {about_str!r} and Host API "
        f"0x{abi_ver:04X}.",
        flush=True,
    )
    return about_str


def step3_romwbw_about_screen(expected_about):
    print(
        "[*] Step 3: Verifying live SE.COM About screen on RomWBW emulator...",
        flush=True,
    )
    emu_bin = os.path.join(WORKSPACE_ROOT, "tools", "rc2014_emu", "rc2014")
    rom_file = os.path.join(
        WORKSPACE_ROOT, "tools", "romwbw_src", "Binary", "RC2014_std.rom"
    )
    golden_img = os.path.join(
        WORKSPACE_ROOT, "tools", "romwbw_src", "Binary", "hd1k_combo.img"
    )
    cpmcp = os.path.join(
        WORKSPACE_ROOT, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm = os.path.join(
        WORKSPACE_ROOT, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )
    img_dir = os.path.join(REPO_ROOT, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    if not os.path.isfile(img_file):
        os.makedirs(img_dir, exist_ok=True)
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    subprocess.run(
        [cpmrm, "-f", "wbw_hd1k_0", img_file, "0:SE.COM"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        [
            cpmcp,
            "-f",
            "wbw_hd1k_0",
            img_file,
            os.path.join(REPO_ROOT, "SE.COM"),
            "0:SE.COM",
        ],
        check=True,
    )

    master, slave = pty.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)
    proc = subprocess.Popen(
        [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)

    try:
        ok, out = read_until(master, b"Boot [H=Help]:", timeout=15.0)
        if not ok:
            print(
                f"[-] Step 3: Boot prompt timeout. Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return False
        time.sleep(0.3)
        os.write(master, b"c\r")
        ok, out = read_until(master, b"B>", timeout=12.0)
        if not ok:
            print(
                f"[-] Step 3: B> prompt timeout. Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return False
        time.sleep(0.3)
        os.write(master, b"c:\r")
        ok, out = read_until(master, b"C>", timeout=10.0)
        if not ok:
            print(
                f"[-] Step 3: C> prompt timeout. Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return False
        drain(master)

        os.write(master, b"se\r")
        ok, out = read_until(master, b"for about", timeout=30.0)
        if not ok:
            print(
                f"[-] Step 3: Splash screen timeout. "
                f"Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return False
        drain(master)

        os.write(master, b"a")
        ok, out_abt = read_until(
            master, b"Press any key to continue", timeout=10.0
        )
        want = expected_about.encode("ascii")
        if not ok or want not in out_abt:
            print(
                f"[-] Step 3: About screen missing {want!r}. "
                f"Buffer: {repr(out_abt[-400:])}",
                flush=True,
            )
            return False

        time.sleep(0.2)
        os.write(master, b" ")
        ok, out_sp = read_until(master, b"for about", timeout=8.0)
        if not ok:
            print(
                f"[-] Step 3: Failed returning to splash. "
                f"Buffer: {repr(out_sp[-300:])}",
                flush=True,
            )
            return False
        drain(master)

        os.write(master, b"q")
        ok, out_q = read_until(master, b"C>", timeout=10.0)
        if not ok:
            print(
                f"[-] Step 3: Clean exit to C> failed. "
                f"Buffer: {repr(out_q[-300:])}",
                flush=True,
            )
            return False

        print(
            f"[+] Step 3: Live SE.COM About screen rendered "
            f"{expected_about!r} cleanly.",
            flush=True,
        )
        return True
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
        os.close(master)


def main():
    t0 = time.time()
    if not step1_isolated_git_lifecycle():
        return 1
    expected_about = step2_binary_and_abi_check()
    if not expected_about:
        return 1
    if not step3_romwbw_about_screen(expected_about):
        return 1
    elapsed = time.time() - t0
    print(
        f"[+] All SE.COM Auto-Version tests PASSED in {elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
