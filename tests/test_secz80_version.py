#!/usr/bin/env python3
"""Validation test for git-anchored SECZ80 toolchain auto-versioning.

Verifies:
  1. tools/secz80/gen_secz80_version.py anchor, auto-increment, unrelated-
     commit invariance, dirty +<crc4>, and version-bump reset in an isolated
     temporary git repository.
  2. All 9 Linux host SECZ80 binaries accept -V, -v, and --version and print
     exact '<tool> v<X.Y.Z>[+<crc4>] (<sha>, <YYYY-MM-DD>)'.
  3. All 9 CP/M SECZ80 .COM binaries embed the exact version string and pass
     check_ccp.py CCP headroom validation.
  4. All 9 CP/M SECZ80 .COM binaries run '-V' (and SECZ80 '--VERSION') live
     on the RomWBW RC2014 emulator and print matching version output.
"""

import os
import pty
import select
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECZ80_DIR = os.path.join(REPO_ROOT, "tools", "secz80")
if SECZ80_DIR not in sys.path:
    sys.path.insert(0, SECZ80_DIR)

import gen_secz80_version as gsv

HOST_TOOLS = (
    "sezcc", "sezcpp", "sezp1", "sezcg", "sezopt", "sezas", "sezld", "sezar",
    "sezprl",
)
CPM_TOOLS = (
    "SECZ80", "SEZCPP", "SEZP1", "SEZCG", "SEZOPT", "SEZAS", "SEZLD", "SEZAR",
    "SEZPRL",
)


def _run_git(cwd, args):
    """Run git in an isolated temporary repository."""
    return subprocess.run(
        ["git"] + list(args),
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=True,
    )


def _find_tool(rel_parts):
    """Locate emulator/ROM/cpmtools binaries across workspace roots."""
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


def _read_until(fd, needle, timeout=10.0):
    """Read PTY bytes until needle appears or timeout expires."""
    buf = b""
    deadline = time.time() + timeout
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
            if needle in buf:
                return buf
    return buf


def step_1_isolated_git_lifecycle():
    print("[*] Step 1: Testing gen_secz80_version.py anchor/increment/reset "
          "lifecycle in isolated git repo...", flush=True)
    with tempfile.TemporaryDirectory(prefix="secz80_ver_") as tmp:
        _run_git(tmp, ["init", "-q"])
        _run_git(tmp, ["config", "user.name", "Test Bot"])
        _run_git(tmp, ["config", "user.email", "test@example.com"])
        src_dir = os.path.join(tmp, "tools", "secz80", "src")
        os.makedirs(src_dir, exist_ok=True)
        ver_file = os.path.join(tmp, "tools", "secz80", "SECZ80_VERSION")
        c_file = os.path.join(src_dir, "cz80_drv.c")
        other_file = os.path.join(tmp, "README.md")

        with open(ver_file, "w", encoding="ascii") as fp:
            fp.write("1.0\n")
        with open(c_file, "w", encoding="ascii") as fp:
            fp.write("/* v1.0.0 */\n")
        with open(other_file, "w", encoding="ascii") as fp:
            fp.write("hello\n")
        _run_git(tmp, ["add", "."])
        _run_git(tmp, ["commit", "-q", "-m", "anchor 1.0"])

        vnum0, _, _, vstr0 = gsv.compute_version(tmp)
        if vnum0 != "1.0.0" or "+" in vstr0:
            print(f"[-] Step 1: Expected 1.0.0 clean. Buffer: {repr(vstr0)}",
                  flush=True)
            return False

        # Unrelated commit outside tools/secz80/ must not bump rev
        with open(other_file, "a", encoding="ascii") as fp:
            fp.write("docs edit\n")
        _run_git(tmp, ["add", "README.md"])
        _run_git(tmp, ["commit", "-q", "-m", "unrelated"])
        vnum_u, _, _, vstr_u = gsv.compute_version(tmp)
        if vnum_u != "1.0.0" or vstr_u != vstr0:
            print(f"[-] Step 1: Unrelated commit changed version. "
                  f"Buffer: {repr((vstr0, vstr_u))}", flush=True)
            return False

        # Two SECZ80 source commits -> 1.0.1, 1.0.2
        for idx in (1, 2):
            with open(c_file, "a", encoding="ascii") as fp:
                fp.write(f"/* fix {idx} */\n")
            _run_git(tmp, ["add", "tools/secz80/src/cz80_drv.c"])
            _run_git(tmp, ["commit", "-q", "-m", f"secz80 fix {idx}"])
            vnum_i, _, _, vstr_i = gsv.compute_version(tmp)
            if vnum_i != f"1.0.{idx}" or "+" in vstr_i:
                print(f"[-] Step 1: Expected 1.0.{idx}. Buffer: {repr(vstr_i)}",
                      flush=True)
                return False

        # Uncommitted edit -> +<crc4>
        with open(c_file, "a", encoding="ascii") as fp:
            fp.write("/* dirty */\n")
        _, _, _, vstr_d = gsv.compute_version(tmp)
        if "+" not in vstr_d or "+0000" in vstr_d:
            print(f"[-] Step 1: Missing non-zero +crc4. Buffer: {repr(vstr_d)}",
                  flush=True)
            return False

        # Bump SECZ80_VERSION to 1.1 -> resets to 1.1.0
        with open(ver_file, "w", encoding="ascii") as fp:
            fp.write("1.1\n")
        _run_git(tmp, ["add", "."])
        _run_git(tmp, ["commit", "-q", "-m", "bump 1.1"])
        vnum_b, _, _, vstr_b = gsv.compute_version(tmp)
        if vnum_b != "1.1.0" or "+" in vstr_b:
            print(f"[-] Step 1: Expected 1.1.0 reset. Buffer: {repr(vstr_b)}",
                  flush=True)
            return False

    print("[+] Step 1: Anchor (1.0.0), unrelated invariance, auto-increment "
          "(1.0.1/1.0.2), dirty +crc4, and bump reset (1.1.0) verified.",
          flush=True)
    return True


def step_2_host_binaries():
    print("[*] Step 2: Verifying -V, -v, and --version across all 9 Linux "
          "host SECZ80 binaries...", flush=True)
    _, _, _, exp_ver = gsv.compute_version(REPO_ROOT)
    for tool in HOST_TOOLS:
        bin_path = os.path.join(REPO_ROOT, tool)
        if not os.path.isfile(bin_path):
            print(f"[-] Step 2: Missing host binary {bin_path}. Buffer: ''",
                  flush=True)
            return False
        exp_line = f"{tool} {exp_ver}"
        for flag in ("-V", "-v", "--version"):
            res = subprocess.run(
                [bin_path, flag],
                capture_output=True, text=True, check=False,
            )
            got = (res.stdout + res.stderr).strip()
            if res.returncode != 0 or got != exp_line:
                print(
                    f"[-] Step 2: {tool} {flag} mismatch "
                    f"(rc={res.returncode}). Expected {exp_line!r}, "
                    f"Buffer: {repr(got)}",
                    flush=True,
                )
                return False

    print(f"[+] Step 2: All 9 host binaries emitted '{exp_ver}' for "
          "-V, -v, and --version.", flush=True)
    return True


def step_3_cpm_binaries_and_ccp():
    print("[*] Step 3: Verifying embedded version string and CCP headroom in "
          "all 9 CP/M .COM binaries...", flush=True)
    _, _, _, exp_ver = gsv.compute_version(REPO_ROOT)
    exp_bytes = exp_ver.encode("ascii")
    for name in CPM_TOOLS:
        com_name = f"{name}.COM"
        com_path = os.path.join(REPO_ROOT, com_name)
        if not os.path.isfile(com_path):
            print(f"[-] Step 3: Missing CP/M binary {com_path}. Buffer: ''",
                  flush=True)
            return False
        with open(com_path, "rb") as fp:
            blob = fp.read()
        if exp_bytes not in blob or f"{com_name} ".encode("ascii") not in blob:
            print(f"[-] Step 3: {com_name} missing version string "
                  f"{exp_ver!r}. Buffer: {repr(len(blob))}", flush=True)
            return False
        ccp = subprocess.run(
            [sys.executable, os.path.join(REPO_ROOT, "check_ccp.py"),
             com_name],
            cwd=REPO_ROOT, capture_output=True, text=True, check=False,
        )
        if ccp.returncode != 0:
            print(f"[-] Step 3: check_ccp.py failed for {com_name}. "
                  f"Buffer: {repr((ccp.stdout + ccp.stderr)[-300:])}",
                  flush=True)
            return False

    print(f"[+] Step 3: All 9 CP/M .COM binaries contain '{exp_ver}' and "
          "pass check_ccp.py.", flush=True)
    return True


def step_4_live_romwbw_cpm():
    print("[*] Step 4: Running -V across all 9 SECZ80 .COM tools live on "
          "RomWBW RC2014 emulator...", flush=True)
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

    if not (emu and rom and cpmcp and cpmrm and os.path.isfile(img)):
        print("[-] Step 4: Missing emulator, ROM, cpmtools, or disk image. "
              f"Buffer: {repr((emu, rom, cpmcp, img))}", flush=True)
        return False

    env = dict(os.environ)
    if diskdefs and "DISKDEFS" not in env:
        env["DISKDEFS"] = diskdefs

    for name in CPM_TOOLS:
        com_name = f"{name}.COM"
        src = os.path.join(REPO_ROOT, com_name)
        subprocess.run(
            [cpmrm, "-f", "wbw_hd1k_0", img, f"0:{com_name}"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            check=False,
        )
        subprocess.run(
            [cpmcp, "-f", "wbw_hd1k_0", img, src, f"0:{com_name}"],
            env=env, check=True,
        )

    _, _, _, exp_ver = gsv.compute_version(REPO_ROOT)

    master, slave = pty.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)
    proc = subprocess.Popen(
        [emu, "-b", "-r", rom, "-1", "-S", img],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)
    try:
        out_boot = _read_until(master, b"Boot [H=Help]:", timeout=10.0)
        if b"Boot [H=Help]:" not in out_boot:
            print(f"[-] Step 4: Boot prompt timeout. "
                  f"Buffer: {repr(out_boot[-300:])}", flush=True)
            return False
        time.sleep(0.3)
        os.write(master, b"c\r")
        out_b = _read_until(master, b"B>", timeout=10.0)
        if b"B>" not in out_b:
            print(f"[-] Step 4: B> timeout. Buffer: {repr(out_b[-300:])}",
                  flush=True)
            return False
        time.sleep(0.3)
        os.write(master, b"c:\r")
        out_c = _read_until(master, b"C>", timeout=8.0)
        if b"C>" not in out_c:
            print(f"[-] Step 4: C> timeout. Buffer: {repr(out_c[-300:])}",
                  flush=True)
            return False

        cmds = [(name, f"{name} -V\r") for name in CPM_TOOLS]
        cmds.append(("SECZ80", "SECZ80 --VERSION\r"))
        for name, cmd in cmds:
            time.sleep(0.15)
            os.write(master, cmd.encode("ascii"))
            needle = f"{name}.COM {exp_ver}".encode("ascii")
            out = _read_until(master, needle, timeout=12.0)
            if needle not in out:
                print(f"[-] Step 4: Live '{cmd.strip()}' missing {needle!r}. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False
            out_p = _read_until(master, b"C>", timeout=8.0)
            if b"C>" not in out_p:
                print(f"[-] Step 4: Missing C> after '{cmd.strip()}'. "
                      f"Buffer: {repr(out_p[-300:])}", flush=True)
                return False
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill()
        os.close(master)

    print(f"[+] Step 4: All 9 CP/M SECZ80 tools rendered '{exp_ver}' live on "
          "RomWBW.", flush=True)
    return True


def main():
    t0 = time.time()
    for fn in (
        step_1_isolated_git_lifecycle,
        step_2_host_binaries,
        step_3_cpm_binaries_and_ccp,
        step_4_live_romwbw_cpm,
    ):
        if not fn():
            return 1
    elapsed = time.time() - t0
    print(f"[+] All SECZ80 Auto-Version tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
