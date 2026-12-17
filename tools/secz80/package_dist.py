#!/usr/bin/env python3
"""
tools/secz80/package_dist.py - SECZ80 CP/M-80 Release Bundle Packager

Assembles a self-contained CP/M-80 distribution tree (strict uppercase 8.3
filenames and native CRLF text files) containing:
  - All 9 native CP/M toolchain binaries (SECZ80..SEZPRL) with CCP audit
  - CRT0.OBJ, CRT0_PRL.OBJ, LIBC.LIB, LIBFLOAT.LIB
  - All 21 CP/M 8.3 ANSI C89/Z80/SE headers (including SEPLUGIN.H)
  - SE.COM + PLUGIN.PRL, SECZ80.PRL, Z80ASM.PRL, Z80DBG.PRL, CASEFLIP.PRL,
    and a preconfigured PLUGIN.CFG
  - Sample C programs (HELLO.C, F32DEMO.C, CASEFLIP.C), SAMPLES.SUB,
    README.TXT, and SHA-256 MANIFEST.TXT

Optionally injects the entire bundle into a fresh sparse RomWBW disk image
(--image <path>) cloned copy-on-write from the immutable vendor golden base.
"""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import check_ccp  # noqa: E402

CPM_83_RE = re.compile(r"^[A-Z0-9_$-]{1,8}(\.[A-Z0-9_$-]{1,3})?$")

CPM_TOOLS = (
    "SECZ80.COM",
    "SEZCPP.COM",
    "SEZP1.COM",
    "SEZCG.COM",
    "SEZOPT.COM",
    "SEZAS.COM",
    "SEZLD.COM",
    "SEZAR.COM",
    "SEZPRL.COM",
)

CPM_LIBS = (
    "CRT0.OBJ",
    "CRT0_PRL.OBJ",
    "SECTRM.OBJ",
    "LIBC.LIB",
    "LIBFLOAT.LIB",
)

SE_PLUGINS = (
    "PLUGIN.PRL",
    "SECZ80.PRL",
    "Z80ASM.PRL",
    "Z80DBG.PRL",
)

EXAMPLE_SRCS = (
    ("hello.c", "HELLO.C"),
    ("f32demo.c", "F32DEMO.C"),
    ("caseflip.c", "CASEFLIP.C"),
)

README_TEXT = """\
==============================================================================
  SECZ80 Native CP/M-80 ANSI C89 Toolchain & SE.COM Plugin Distribution
==============================================================================

Contents on this drive:
  Toolchain : SECZ80.COM, SEZCPP.COM, SEZP1.COM, SEZCG.COM, SEZOPT.COM,
              SEZAS.COM, SEZLD.COM, SEZAR.COM, SEZPRL.COM
  Libraries : CRT0.OBJ, CRT0_PRL.OBJ, SECTRM.OBJ, LIBC.LIB, LIBFLOAT.LIB
  Headers   : STDIO.H, STDLIB.H, STRING.H, MATH.H, FLOAT32.H, SEPLUGIN.H, ...
  Editor    : SE.COM, PLUGIN.PRL, SECZ80.PRL, Z80ASM.PRL, Z80DBG.PRL,
              CASEFLIP.PRL, PLUGIN.CFG
  Samples   : HELLO.C, F32DEMO.C, CASEFLIP.C, SAMPLES.SUB

Quick-Start Native CP/M Commands (use -T A: if RAM disk A: is available):
  1. Compile ANSI C89 CLI sample:
       SECZ80 -O2 -CPP -T A: -O HELLO.COM HELLO.C
       HELLO CP/M Z80

  2. Compile IEEE-754 floating-point sample (-LFLOAT):
       SECZ80 -O2 -CPP -LFLOAT -T A: -O F32DEMO.COM F32DEMO.C
       F32DEMO

  3. Compile C-authored SE.COM -mprl plugin natively on CP/M:
       SECZ80 -O2 -CPP -MPRL -T A: -O CASEFLIP.PRL CASEFLIP.C

  4. Build all three samples in one batch:
       SUBMIT SAMPLES

  5. Run CASEFLIP.PRL inside SE.COM:
       SE HELLO.C   (press Ctrl+P -> select CASEFLIP -> Enter)

  Note: Pass -Z180 to SECZ80 on Z180/SC131 hardware for hardware MLT speedups.
  See MANIFEST.TXT for exact file sizes, CCP headroom, and SHA-256 digests.
"""

SAMPLES_SUB = """\
SECZ80 -O2 -CPP -T A: -O HELLO.COM HELLO.C
SECZ80 -O2 -CPP -LFLOAT -T A: -O F32DEMO.COM F32DEMO.C
SECZ80 -O2 -CPP -MPRL -T A: -O CASEFLIP.PRL CASEFLIP.C
"""

PLUGIN_CFG = (
    "SLOT0=SECZ80.PRL,DYNAMIC\r\n"
    "SLOT1=Z80ASM.PRL,DYNAMIC\r\n"
    "SLOT2=Z80DBG.PRL,DYNAMIC\r\n"
    "SLOT3=CASEFLIP.PRL,DYNAMIC\r\n"
    "SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
)


def to_cpm_crlf(text: str) -> bytes:
    return text.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")


def assert_cpm_83(name: str) -> None:
    if not CPM_83_RE.match(name):
        raise ValueError(f"Non-8.3 CP/M filename rejected: {name}")


def write_cpm_text(dst_dir: str, cpm_name: str, text: str) -> str:
    assert_cpm_83(cpm_name)
    out_p = os.path.join(dst_dir, cpm_name)
    with open(out_p, "wb") as fp:
        fp.write(to_cpm_crlf(text))
    return out_p


def copy_cpm_bin(src_path: str, dst_dir: str, cpm_name: str) -> str:
    assert_cpm_83(cpm_name)
    if not os.path.isfile(src_path):
        raise FileNotFoundError(f"Missing required artifact: {src_path}")
    out_p = os.path.join(dst_dir, cpm_name)
    shutil.copy2(src_path, out_p)
    return out_p


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_romwbw_tools():
    tools_dir = os.path.abspath(os.path.join(REPO_ROOT, "..", "..", "tools"))
    wbw = os.path.join(tools_dir, "romwbw_src")
    golden = os.path.join(wbw, "Binary", "hd1k_combo.img")
    cpmcp = os.path.join(wbw, "Tools", "Linux", "cpmcp")
    cpmrm = os.path.join(wbw, "Tools", "Linux", "cpmrm")
    return golden, cpmcp, cpmrm


def build_caseflip_prl(dst_dir: str, verify: bool) -> str:
    sezcc = os.path.join(REPO_ROOT, "sezcc")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    src = os.path.join(REPO_ROOT, "tools", "secz80", "examples", "caseflip.c")
    out_prl = os.path.join(dst_dir, "CASEFLIP.PRL")
    res = subprocess.run(
        [sezcc, "-O2", "-mprl", "-I", inc_dir, "-L", lib_dir,
         "-o", out_prl, src],
        cwd=REPO_ROOT, capture_output=True, text=True,
    )
    if res.returncode != 0 or not os.path.isfile(out_prl):
        raise RuntimeError(
            f"CASEFLIP.PRL build failed: {(res.stdout + res.stderr)[-400:]}"
        )
    if verify:
        chk = subprocess.run(
            [sys.executable, os.path.join(REPO_ROOT, "check_plugin.py"),
             out_prl],
            cwd=REPO_ROOT, capture_output=True, text=True,
        )
        if chk.returncode != 0 or "WARNING" in chk.stdout:
            raise RuntimeError(
                f"check_plugin.py failed on CASEFLIP.PRL: "
                f"{(chk.stdout + chk.stderr)[-400:]}"
            )
    return out_prl


def inject_disk_image(cpm_dir: str, img_path: str) -> int:
    golden, cpmcp, cpmrm = resolve_romwbw_tools()
    for p in (golden, cpmcp, cpmrm):
        if not os.path.isfile(p):
            raise FileNotFoundError(f"Missing RomWBW tool/base image: {p}")
    os.makedirs(os.path.dirname(os.path.abspath(img_path)), exist_ok=True)
    if os.path.exists(img_path):
        os.remove(img_path)
    subprocess.run(["cp", "--sparse=always", golden, img_path], check=True)
    os.chmod(img_path, 0o644)

    names = sorted(os.listdir(cpm_dir))
    for name in names:
        assert_cpm_83(name)
        src = os.path.join(cpm_dir, name)
        subprocess.run(
            [cpmrm, "-f", "wbw_hd1k_0", img_path, f"0:{name}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            [cpmcp, "-f", "wbw_hd1k_0", img_path, src, f"0:{name}"],
            check=True,
        )
    return len(names)


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Package self-contained SECZ80 CP/M-80 release bundle."
    )
    ap.add_argument(
        "--out",
        default=os.path.join(REPO_ROOT, "dist", "secz80"),
        help="Destination directory (default: dist/secz80)",
    )
    ap.add_argument(
        "--stage2-dir",
        default="",
        help="Optional directory with Stage 2 self-hosted SEZ*.COM binaries",
    )
    ap.add_argument(
        "--image",
        default="",
        help="Optional output sparse RomWBW disk image path",
    )
    ap.add_argument(
        "--no-verify",
        action="store_true",
        help="Skip CCP headroom and check_plugin.py validation",
    )
    args = ap.parse_args()
    verify = not args.no_verify

    out_root = os.path.abspath(args.out)
    cpm_dir = os.path.join(out_root, "cpm")
    if os.path.isdir(cpm_dir):
        shutil.rmtree(cpm_dir)
    os.makedirs(cpm_dir, exist_ok=True)

    tool_src_dir = os.path.abspath(args.stage2_dir) if args.stage2_dir \
        else REPO_ROOT
    ccp_notes = {}
    for name in CPM_TOOLS:
        src = os.path.join(tool_src_dir, name)
        dst = copy_cpm_bin(src, cpm_dir, name)
        if verify:
            res = check_ccp.audit_ccp_headroom(src)
            if res["status"] != "PASS" or res["ccp_headroom"] < 256:
                print(f"[-] CCP headroom check failed on {name}: "
                      f"{res['status']} (+{res['ccp_headroom']} B)",
                      flush=True)
                return 1
            ccp_notes[name] = f"CCP +{res['ccp_headroom']} B"

    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    for name in CPM_LIBS:
        copy_cpm_bin(os.path.join(lib_dir, name), cpm_dir, name)

    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    hdr_count = 0
    for fn in sorted(os.listdir(inc_dir)):
        if not fn.endswith(".h") or fn == "se_plugin.h":
            continue
        cpm_name = fn.upper()
        with open(os.path.join(inc_dir, fn), "r", encoding="ascii") as fp:
            write_cpm_text(cpm_dir, cpm_name, fp.read())
        hdr_count += 1

    copy_cpm_bin(os.path.join(REPO_ROOT, "SE.COM"), cpm_dir, "SE.COM")
    plug_dir = os.path.join(REPO_ROOT, "plugins")
    for name in SE_PLUGINS:
        copy_cpm_bin(os.path.join(plug_dir, name), cpm_dir, name)

    build_caseflip_prl(cpm_dir, verify=verify)

    cfg_bytes = PLUGIN_CFG.encode("ascii")
    if len(cfg_bytes) < 128:
        cfg_bytes += b"\x1a" * (128 - len(cfg_bytes))
    with open(os.path.join(cpm_dir, "PLUGIN.CFG"), "wb") as fp:
        fp.write(cfg_bytes)

    ex_dir = os.path.join(REPO_ROOT, "tools", "secz80", "examples")
    for src_fn, cpm_fn in EXAMPLE_SRCS:
        with open(os.path.join(ex_dir, src_fn), "r", encoding="ascii") as fp:
            write_cpm_text(cpm_dir, cpm_fn, fp.read())

    write_cpm_text(cpm_dir, "README.TXT", README_TEXT)
    write_cpm_text(cpm_dir, "SAMPLES.SUB", SAMPLES_SUB)

    manifest_lines = [
        "SECZ80 CP/M-80 Release Bundle Manifest",
        "======================================",
        "",
        f"{'File':12s}  {'Bytes':>7s}  {'SHA-256 (16)':16s}  Notes",
        "-" * 66,
    ]
    total_bytes = 0
    for name in sorted(os.listdir(cpm_dir)):
        assert_cpm_83(name)
        fpath = os.path.join(cpm_dir, name)
        sz = os.path.getsize(fpath)
        total_bytes += sz
        dig = sha256_file(fpath)[:16]
        note = ccp_notes.get(name, "")
        manifest_lines.append(f"{name:12s}  {sz:7d}  {dig}  {note}".rstrip())
    manifest_lines.append("-" * 66)
    manifest_lines.append(
        f"Total: {len(os.listdir(cpm_dir)) + 1} files (incl. MANIFEST.TXT), "
        f"{total_bytes} B payload"
    )
    write_cpm_text(cpm_dir, "MANIFEST.TXT", "\n".join(manifest_lines) + "\n")

    file_cnt = len(os.listdir(cpm_dir))
    print(f"[+] Packaged {file_cnt} CP/M 8.3 files ({hdr_count} headers, "
          f"{len(CPM_TOOLS)} tools, 5 plugins, 3 samples) into {cpm_dir}",
          flush=True)

    if args.image:
        img_out = os.path.abspath(args.image)
        inj = inject_disk_image(cpm_dir, img_out)
        print(f"[+] Created sparse RomWBW CP/M image ({inj} files on C:): "
              f"{img_out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
