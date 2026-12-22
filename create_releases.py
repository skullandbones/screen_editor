#!/usr/bin/env python3
"""create_releases.py - Build and populate the top-level RELEASES/ snapshot.

Populates RELEASES/ under the repository root with a structured, runnable
snapshot of all latest build artifacts grouped by OS/CPU first, then
programming language, plus a DOCS/ directory with technical reports and
documentation:

  RELEASES/
    MANIFEST.txt
    SHA256SUMS
    DOCS/
      RELEASE_NOTES.md
      TPA_REPORT.txt
      PLUGIN_ABI_REPORT.txt
      PLUGIN_VERSIONS.txt
      *.md / LICENSE
      cpm_txt/*.TXT
    CPM-80/
      Z80-Assembly/       (SE.COM, plugins, PLUGIN.CFG, GIT.COM, CRC32.COM)
      C/                  (SEC.COM, GREP.COM, plugins, SECZ80/ toolchain)
    CPM-86/               (included automatically if SE.CMD is present)
    CPM-NEXT/
      Z80-Assembly/       (SE_NEXT.COM, HELPNEXT.OVL, NEXTFS.PRL, 4K/8K PRLs)
    NEXT/
      Z80-Assembly/       (SE.NEX, .se, SE, HELPNEXT.OVL)
    Linux-<ARCH>/         (auto-detected: Linux-x86-64 or Linux-ARM64)
      C/ C++/ Rust/ Pascal/ Ada/ Algol68/ Go/ CommonLisp/ Perl/ Fortran/
      Java/ Python/       (each self-contained with its runtime + plugins/*.so)

By default, refreshing RELEASES/ preserves any sibling Linux-<other-arch>/
directory so running on both x86-64 and ARM64 hosts accumulates a combined
multi-architecture snapshot. Pass --clean to rebuild RELEASES/ from scratch.
"""

from __future__ import annotations

import argparse
import datetime
import glob
import hashlib
import os
import platform
import shutil
import stat
import subprocess
import sys

# CP/M plugins restricted to ZX Spectrum Next (excluded from RomWBW CPM-80)
NEXT_ONLY_PLUGINS = {"HELPNEXT.OVL", "NEXTFS.PRL"}

# CP/M plugins compatible with ZX Spectrum Next NextCPM (4K/8K Slot 3 <= 8 KB)
NEXT_CPM_PLUGINS = [
    "HELPNEXT.OVL",
    "NEXTFS.PRL",
    "PLUGIN.PRL",
    "ASMCONV.PRL",
    "BEAUTIFY.PRL",
    "CPNET.PRL",
    "MARKDOWN.PRL",
    "MIDPLUG.PRL",
    "ROT13.PRL",
    "RUNCOM.PRL",
    "WORDCNT.OVL",
]

# SECZ80 native CP/M-80 compiler toolchain binaries
SECZ80_CPM_BINS = [
    "SECZ80.COM",
    "SEZCPP.COM",
    "SEZP1.COM",
    "SEZCG.COM",
    "SEZOPT.COM",
    "SEZAS.COM",
    "SEZLD.COM",
    "SEZAR.COM",
    "SEZPRL.COM",
]

# SECZ80 native CP/M-80 runtime objects and libraries
SECZ80_CPM_LIBS = [
    "tools/secz80/lib/CRT0.OBJ",
    "tools/secz80/lib/CRT0_PRL.OBJ",
    "tools/secz80/lib/LIBC.LIB",
    "tools/secz80/lib/LIBFLOAT.LIB",
]

# Standard compiled Linux ports: (language_dir, binary_name)
LINUX_COMPILED_PORTS = [
    ("C", "se-linux"),
    ("C++", "se-cpp"),
    ("Rust", "se-rs"),
    ("Pascal", "se-pas"),
    ("Ada", "se-ada"),
    ("Go", "se-go"),
    ("CommonLisp", "se-lisp"),
    ("Fortran", "se-for"),
]

# Curated technical docs copied into RELEASES/DOCS/
RELEASE_DOC_FILES = [
    "README.md",
    "LICENSE",
    "docs/ARCHITECTURE.md",
    "docs/BUILD_SETUP.md",
    "docs/CPNET_GIT_DESIGN.md",
    "docs/CPNET_SECURITY_DESIGN.md",
    "docs/HARDWARE_COMPATIBILITY.md",
    "docs/KEYBINDINGS.md",
    "docs/README_LINUX.md",
    "docs/REPLICATION_GUIDE.md",
    "docs/SECZ80_USER_GUIDE.md",
    "docs/TROUBLESHOOTING.md",
    "docs/UI_UX_DESIGN.md",
    "docs/USER_GUIDE.md",
    "docs/Z80DBG_USER_GUIDE.md",
    "plugins/PLUGIN_ABI.md",
]

NEXT_PLUGIN_CFG = (
    "SLOT0=WORDCNT.OVL,DYNAMIC\r\n"
    "SLOT1=ROT13.PRL,DYNAMIC\r\n"
    "SLOT2=NEXTFS.PRL,DYNAMIC\r\n"
    "SLOT3=\r\n"
    "SLOT4=\r\n"
    "SLOT5=\r\n"
    "SLOT6=\r\n"
    "SLOT7=\r\n"
)

PY_LAUNCHER = (
    "#!/bin/sh\n"
    'DIR="$(cd "$(dirname "$0")" && pwd)"\n'
    'exec python3 "$DIR/bin/se" "$@"\n'
)

JAVA_LAUNCHER = (
    "#!/bin/sh\n"
    'DIR="$(cd "$(dirname "$0")" && pwd)"\n'
    'BUILD_DIR="$DIR/ports/java/build"\n'
    'JAVA_CMD=""\n'
    'for cand in "$JAVA" "${JAVA_HOME:+${JAVA_HOME%/}/bin/java}" '
    '"${TOOLS_DIR:+${TOOLS_DIR%/}/jdk/bin/java}" '
    '"$(command -v java 2>/dev/null)"; do\n'
    '    if [ -n "$cand" ] && [ -x "$cand" ]; then\n'
    '        JAVA_CMD="$cand"\n'
    "        break\n"
    "    fi\n"
    "done\n"
    'if [ -z "$JAVA_CMD" ]; then\n'
    '    CUR="$DIR"\n'
    "    for _i in 1 2 3 4 5 6; do\n"
    '        if [ -x "$CUR/tools/jdk/bin/java" ]; then\n'
    '            JAVA_CMD="$CUR/tools/jdk/bin/java"\n'
    "            break\n"
    "        fi\n"
    '        CUR="$(dirname "$CUR")"\n'
    "    done\n"
    "fi\n"
    'if [ -z "$JAVA_CMD" ]; then\n'
    '    echo "se-java: error: java runtime not found." >&2\n'
    "    exit 127\n"
    "fi\n"
    'export LD_LIBRARY_PATH="$BUILD_DIR:${LD_LIBRARY_PATH:-}"\n'
    'exec "$JAVA_CMD" -Djava.library.path="$BUILD_DIR" -cp "$BUILD_DIR" '
    'se.Main "$@"\n'
)


def detect_linux_arch() -> str:
    """Return canonical Linux OS-CPU directory label for the host."""
    mach = platform.machine().lower()
    if mach in ("x86_64", "amd64"):
        return "Linux-x86-64"
    if mach in ("aarch64", "arm64"):
        return "Linux-ARM64"
    return f"Linux-{mach}"


def run_cmd_capture(cmd: list[str], cwd: str) -> tuple[int, str]:
    """Run a subprocess without shell and capture combined stdout/stderr."""
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=300,
        )
        return proc.returncode, proc.stdout
    except Exception as exc:
        return 1, f"Command failed ({' '.join(cmd)}): {exc}\n"


def git_info(repo_root: str) -> dict[str, str]:
    """Collect git branch, short SHA, commit date, and dirty state."""
    rc_sha, sha = run_cmd_capture(
        ["git", "rev-parse", "--short", "HEAD"], repo_root
    )
    rc_br, branch = run_cmd_capture(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"], repo_root
    )
    rc_dt, cdate = run_cmd_capture(
        ["git", "log", "-1", "--format=%cs"], repo_root
    )
    rc_st, st = run_cmd_capture(["git", "status", "--porcelain"], repo_root)
    return {
        "sha": sha.strip() if rc_sha == 0 else "unknown",
        "branch": branch.strip() if rc_br == 0 else "unknown",
        "commit_date": cdate.strip() if rc_dt == 0 else "unknown",
        "dirty": "yes" if (rc_st == 0 and st.strip()) else "no",
    }


def sha256_file(path: str) -> str:
    """Compute hex SHA-256 digest of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        while True:
            chunk = fp.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def ensure_dir(path: str) -> None:
    """Create directory tree if absent."""
    os.makedirs(path, exist_ok=True)


def reset_dir(path: str) -> None:
    """Remove an existing directory tree and recreate it empty."""
    if os.path.isdir(path):
        shutil.rmtree(path)
    os.makedirs(path, exist_ok=True)


def copy_file(src: str, dst: str) -> bool:
    """Copy a single file if src exists, preserving permissions."""
    if not os.path.isfile(src):
        return False
    ensure_dir(os.path.dirname(dst))
    shutil.copy2(src, dst)
    return True


def copy_tree_clean(src: str, dst: str) -> int:
    """Copy a directory tree excluding __pycache__ and .pyc files."""
    if not os.path.isdir(src):
        return 0
    count = 0
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in sorted(dirs) if d != "__pycache__"]
        rel = os.path.relpath(root, src)
        out_dir = dst if rel == "." else os.path.join(dst, rel)
        ensure_dir(out_dir)
        for fname in sorted(files):
            if fname.endswith(".pyc"):
                continue
            shutil.copy2(
                os.path.join(root, fname), os.path.join(out_dir, fname)
            )
            count += 1
    return count


def copy_linux_plugins(repo_root: str, target_dir: str) -> int:
    """Copy all built Linux .so dynamic plugins into target_dir/plugins/."""
    so_files = sorted(glob.glob(os.path.join(repo_root, "plugins", "*.so")))
    if not so_files:
        return 0
    plug_dir = os.path.join(target_dir, "plugins")
    ensure_dir(plug_dir)
    for src in so_files:
        shutil.copy2(src, os.path.join(plug_dir, os.path.basename(src)))
    return len(so_files)


def copy_cpm80_plugins(repo_root: str, target_dir: str) -> int:
    """Copy RomWBW CP/M-80 .PRL/.OVL plugins and PLUGIN.CFG."""
    plugins_dir = os.path.join(repo_root, "plugins")
    count = 0
    for pat in ("*.PRL", "*.OVL"):
        for src in sorted(glob.glob(os.path.join(plugins_dir, pat))):
            name = os.path.basename(src).upper()
            if name in NEXT_ONLY_PLUGINS:
                continue
            shutil.copy2(src, os.path.join(target_dir, name))
            count += 1
    if copy_file(
        os.path.join(plugins_dir, "PLUGIN.CFG"),
        os.path.join(target_dir, "PLUGIN.CFG"),
    ):
        count += 1
    return count


def is_cpm_83(name: str) -> bool:
    """Return True if filename fits CP/M 8.3 uppercase constraints."""
    base, ext = os.path.splitext(name)
    if ext.startswith("."):
        ext = ext[1:]
    return 1 <= len(base) <= 8 and len(ext) <= 3


def copy_text_crlf(src: str, dst: str) -> bool:
    """Copy ASCII text file converting LF to CP/M CRLF."""
    if not os.path.isfile(src):
        return False
    ensure_dir(os.path.dirname(dst))
    with open(src, "rb") as fp:
        raw = fp.read().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    with open(dst, "wb") as fp:
        fp.write(raw)
    return True


def make_executable(path: str) -> None:
    """Set rwxr-xr-x mode bits on a script or binary."""
    st = os.stat(path)
    os.chmod(path, st.st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def populate_cpm80(
    repo_root: str, rel_root: str, entries: list[dict[str, object]],
    warnings: list[str]
) -> None:
    """Populate RELEASES/CPM-80/{Z80-Assembly,C}/."""
    cpm_root = os.path.join(rel_root, "CPM-80")
    reset_dir(cpm_root)

    # 1. CPM-80/Z80-Assembly
    z80_dir = os.path.join(cpm_root, "Z80-Assembly")
    ensure_dir(z80_dir)
    z80_bins = []
    for fname, req in (
        ("SE.COM", True),
        ("GIT.COM", False),
        ("CRC32.COM", False),
    ):
        if copy_file(os.path.join(repo_root, fname),
                     os.path.join(z80_dir, fname)):
            z80_bins.append(fname)
        elif req:
            warnings.append(f"Missing required binary: {fname}")
    copy_cpm80_plugins(repo_root, z80_dir)
    for guide in ("docs/GITGUIDE.TXT", "docs/DBGGUIDE.TXT"):
        copy_file(
            os.path.join(repo_root, guide),
            os.path.join(z80_dir, os.path.basename(guide)),
        )
    entries.append(record_bundle(rel_root, "CPM-80", "Z80-Assembly",
                                 "Z80 / Z180", z80_dir, z80_bins))

    # 2. CPM-80/C
    c_dir = os.path.join(cpm_root, "C")
    ensure_dir(c_dir)
    c_bins = []
    for fname, req in (
        ("SEC.COM", True),
        ("SEC_CZ80.COM", False),
        ("GREP.COM", False),
    ):
        if copy_file(os.path.join(repo_root, fname),
                     os.path.join(c_dir, fname)):
            c_bins.append(fname)
        elif req:
            warnings.append(f"Missing required binary: {fname}")
    copy_cpm80_plugins(repo_root, c_dir)
    copy_file(
        os.path.join(repo_root, "docs", "GREP.TXT"),
        os.path.join(c_dir, "GREP.TXT"),
    )

    # Optional SECZ80 native C toolchain under CPM-80/C/SECZ80/
    secz_bins = [
        b for b in SECZ80_CPM_BINS
        if os.path.isfile(os.path.join(repo_root, b))
    ]
    if secz_bins:
        secz_dir = os.path.join(c_dir, "SECZ80")
        ensure_dir(secz_dir)
        for b in secz_bins:
            copy_file(os.path.join(repo_root, b), os.path.join(secz_dir, b))
        for lib_rel in SECZ80_CPM_LIBS:
            copy_file(
                os.path.join(repo_root, lib_rel),
                os.path.join(secz_dir, os.path.basename(lib_rel)),
            )
        inc_dir = os.path.join(repo_root, "tools", "secz80", "include")
        for hdr in sorted(glob.glob(os.path.join(inc_dir, "*.h"))):
            up_name = os.path.basename(hdr).upper()
            if is_cpm_83(up_name):
                copy_text_crlf(hdr, os.path.join(secz_dir, up_name))
        copy_file(
            os.path.join(repo_root, "docs", "SEZGUIDE.TXT"),
            os.path.join(secz_dir, "SEZGUIDE.TXT"),
        )
        c_bins.append(f"SECZ80/ ({len(secz_bins)} tools)")

    entries.append(record_bundle(rel_root, "CPM-80", "C",
                                 "Z80 / Z180", c_dir, c_bins))


def populate_cpm86(
    repo_root: str, rel_root: str, entries: list[dict[str, object]]
) -> None:
    """Populate RELEASES/CPM-86/ if CP/M-86 build artifacts are present."""
    candidates = [
        os.path.join(repo_root, "SE.CMD"),
        os.path.join(repo_root, "ports", "cpm86", "SE.CMD"),
    ]
    found = [p for p in candidates if os.path.isfile(p)]
    cpm86_root = os.path.join(rel_root, "CPM-86")
    if not found:
        if os.path.isdir(cpm86_root):
            shutil.rmtree(cpm86_root)
        return
    reset_dir(cpm86_root)
    asm_dir = os.path.join(cpm86_root, "8086-Assembly")
    ensure_dir(asm_dir)
    copy_file(found[0], os.path.join(asm_dir, "SE.CMD"))
    entries.append(record_bundle(rel_root, "CPM-86", "8086-Assembly",
                                 "8086 / 8088", asm_dir, ["SE.CMD"]))


def populate_cpm_next(
    repo_root: str, rel_root: str, entries: list[dict[str, object]],
    warnings: list[str]
) -> None:
    """Populate RELEASES/CPM-NEXT/Z80-Assembly/."""
    ncpm_root = os.path.join(rel_root, "CPM-NEXT")
    reset_dir(ncpm_root)
    z80_dir = os.path.join(ncpm_root, "Z80-Assembly")
    ensure_dir(z80_dir)
    bins = []
    if copy_file(os.path.join(repo_root, "SE_NEXT.COM"),
                 os.path.join(z80_dir, "SE_NEXT.COM")):
        bins.append("SE_NEXT.COM")
    else:
        warnings.append("Missing required binary: SE_NEXT.COM")
    plugins_dir = os.path.join(repo_root, "plugins")
    for pname in NEXT_CPM_PLUGINS:
        copy_file(os.path.join(plugins_dir, pname),
                  os.path.join(z80_dir, pname))
    with open(os.path.join(z80_dir, "PLUGIN.CFG"), "wb") as fp:
        fp.write(NEXT_PLUGIN_CFG.encode("ascii"))
    entries.append(record_bundle(rel_root, "CPM-NEXT", "Z80-Assembly",
                                 "Z80N (Next)", z80_dir, bins))


def populate_next_native(
    repo_root: str, rel_root: str, entries: list[dict[str, object]],
    warnings: list[str]
) -> None:
    """Populate RELEASES/NEXT/Z80-Assembly/ (NextZXOS standalone)."""
    next_root = os.path.join(rel_root, "NEXT")
    reset_dir(next_root)
    z80_dir = os.path.join(next_root, "Z80-Assembly")
    ensure_dir(z80_dir)
    bins = []
    for fname, req in (("SE.NEX", True), (".se", True), ("SE", False)):
        if copy_file(os.path.join(repo_root, fname),
                     os.path.join(z80_dir, fname)):
            bins.append(fname)
        elif req:
            warnings.append(f"Missing required binary: {fname}")
    copy_file(
        os.path.join(repo_root, "plugins", "HELPNEXT.OVL"),
        os.path.join(z80_dir, "HELPNEXT.OVL"),
    )
    entries.append(record_bundle(rel_root, "NEXT", "Z80-Assembly",
                                 "Z80N (Next)", z80_dir, bins))


def populate_linux(
    repo_root: str, rel_root: str, arch_label: str,
    entries: list[dict[str, object]], warnings: list[str]
) -> None:
    """Populate RELEASES/Linux-<ARCH>/<Language>/ for all Linux ports."""
    linux_root = os.path.join(rel_root, arch_label)
    reset_dir(linux_root)
    cpu_desc = arch_label.replace("Linux-", "")

    # 1. Standard compiled native binaries
    for lang, binary in LINUX_COMPILED_PORTS:
        src = os.path.join(repo_root, binary)
        if not os.path.isfile(src):
            warnings.append(f"Missing Linux binary ({lang}): {binary}")
            continue
        ldir = os.path.join(linux_root, lang)
        ensure_dir(ldir)
        copy_file(src, os.path.join(ldir, binary))
        copy_linux_plugins(repo_root, ldir)
        entries.append(record_bundle(rel_root, arch_label, lang,
                                     cpu_desc, ldir, [binary]))

    # 2. Algol 68 (launcher + bridge .so + all .a68 sources/.so + plugins)
    a68_bin = os.path.join(repo_root, "se-a68")
    if os.path.isfile(a68_bin):
        ldir = os.path.join(linux_root, "Algol68")
        ensure_dir(ldir)
        copy_file(a68_bin, os.path.join(ldir, "se-a68"))
        copy_file(
            os.path.join(repo_root, "ports", "a68", "build",
                         "se_plugin_bridge.so"),
            os.path.join(ldir, "ports", "a68", "build",
                         "se_plugin_bridge.so"),
        )
        a68_src_dir = os.path.join(repo_root, "ports", "a68", "src")
        for pat in ("*.a68", "*.so"):
            for fpath in sorted(glob.glob(os.path.join(a68_src_dir, pat))):
                copy_file(
                    fpath,
                    os.path.join(ldir, "ports", "a68", "src",
                                 os.path.basename(fpath)),
                )
        copy_linux_plugins(repo_root, ldir)
        entries.append(record_bundle(rel_root, arch_label, "Algol68",
                                     cpu_desc, ldir, ["se-a68"]))
    else:
        warnings.append("Missing Linux binary (Algol68): se-a68")

    # 3. Perl (launcher + ports/perl/lib/SE/*.pm + bridge .so + plugins)
    pl_bin = os.path.join(repo_root, "se-pl")
    if os.path.isfile(pl_bin):
        ldir = os.path.join(linux_root, "Perl")
        ensure_dir(ldir)
        copy_file(pl_bin, os.path.join(ldir, "se-pl"))
        copy_tree_clean(
            os.path.join(repo_root, "ports", "perl", "lib"),
            os.path.join(ldir, "ports", "perl", "lib"),
        )
        copy_linux_plugins(repo_root, ldir)
        entries.append(record_bundle(rel_root, arch_label, "Perl",
                                     cpu_desc, ldir, ["se-pl"]))
    else:
        warnings.append("Missing Linux binary (Perl): se-pl")

    # 4. Java (launcher + ports/java/build classes & JNI .so + plugins)
    java_bld = os.path.join(repo_root, "ports", "java", "build")
    if os.path.isdir(java_bld) and os.path.isfile(
        os.path.join(java_bld, "se", "Main.class")
    ):
        ldir = os.path.join(linux_root, "Java")
        ensure_dir(ldir)
        jlaunch = os.path.join(ldir, "se-java")
        with open(jlaunch, "w", encoding="utf-8") as fp:
            fp.write(JAVA_LAUNCHER)
        make_executable(jlaunch)
        copy_tree_clean(java_bld, os.path.join(ldir, "ports", "java", "build"))
        copy_linux_plugins(repo_root, ldir)
        entries.append(record_bundle(rel_root, arch_label, "Java",
                                     cpu_desc, ldir, ["se-java"]))
    else:
        warnings.append("Missing Linux binary (Java): ports/java/build")

    # 5. Python (self-contained launcher + bin/se + se/ + plugins/)
    py_pkg = os.path.join(repo_root, "ports", "python", "se")
    if os.path.isdir(py_pkg):
        ldir = os.path.join(linux_root, "Python")
        ensure_dir(ldir)
        copy_file(
            os.path.join(repo_root, "ports", "python", "bin", "se"),
            os.path.join(ldir, "bin", "se"),
        )
        make_executable(os.path.join(ldir, "bin", "se"))
        launcher_path = os.path.join(ldir, "se-py")
        with open(launcher_path, "w", encoding="utf-8") as fp:
            fp.write(PY_LAUNCHER)
        make_executable(launcher_path)
        copy_tree_clean(py_pkg, os.path.join(ldir, "se"))
        copy_tree_clean(
            os.path.join(repo_root, "ports", "python", "plugins"),
            os.path.join(ldir, "plugins"),
        )
        copy_linux_plugins(repo_root, ldir)
        entries.append(record_bundle(rel_root, arch_label, "Python",
                                     cpu_desc, ldir, ["se-py", "bin/se"]))
    else:
        warnings.append("Missing Python package: ports/python/se")


def record_bundle(
    rel_root: str, os_name: str, lang_name: str, cpu_name: str,
    bundle_dir: str, main_bins: list[str]
) -> dict[str, object]:
    """Summarize file count and total byte size of a populated bundle dir."""
    fcount = 0
    total_b = 0
    for root, _, files in os.walk(bundle_dir):
        for fname in files:
            fcount += 1
            total_b += os.path.getsize(os.path.join(root, fname))
    return {
        "os": os_name,
        "language": lang_name,
        "cpu": cpu_name,
        "rel_dir": os.path.relpath(bundle_dir, rel_root),
        "bins": ", ".join(main_bins) if main_bins else "(none)",
        "files": fcount,
        "bytes": total_b,
    }


def read_se_version(repo_root: str) -> str:
    """Resolve current SE.COM version string via tools/gen_se_version.py."""
    tools_dir = os.path.join(repo_root, "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    try:
        import gen_se_version as gsv
        return gsv.compute_version(repo_root)
    except Exception:
        ver_file = os.path.join(repo_root, "src", "SE_VERSION")
        if os.path.isfile(ver_file):
            with open(ver_file, "r", encoding="utf-8") as fp:
                return fp.read().strip()
        return "unknown"


def populate_docs(
    repo_root: str, rel_root: str, ginfo: dict[str, str],
    arch_label: str, entries: list[dict[str, object]], warnings: list[str]
) -> None:
    """Populate RELEASES/DOCS/ with technical guides and generated reports."""
    docs_dir = os.path.join(rel_root, "DOCS")
    reset_dir(docs_dir)

    # Copy curated technical markdown documentation
    for rel_path in RELEASE_DOC_FILES:
        src = os.path.join(repo_root, rel_path)
        copy_file(src, os.path.join(docs_dir, os.path.basename(rel_path)))

    # Copy native CP/M CRLF 8.3 text guides into DOCS/cpm_txt/
    cpm_txt_dir = os.path.join(docs_dir, "cpm_txt")
    ensure_dir(cpm_txt_dir)
    for txt in sorted(glob.glob(os.path.join(repo_root, "docs", "*.TXT"))):
        copy_file(txt, os.path.join(cpm_txt_dir, os.path.basename(txt)))

    # Generate live technical verification reports
    reports = [
        (
            "TPA_REPORT.txt",
            [sys.executable, "check_tpa.py", "SE.COM", "--no-color"],
        ),
        (
            "PLUGIN_ABI_REPORT.txt",
            [sys.executable, "check_plugin.py", "--all", "--no-color"],
        ),
        (
            "PLUGIN_VERSIONS.txt",
            [sys.executable, "tools/plugin_versions.py", "--summary", "all"],
        ),
    ]
    report_status = {}
    for fname, cmd in reports:
        rc, out = run_cmd_capture(cmd, repo_root)
        report_status[fname] = "PASS" if rc == 0 else f"RC={rc}"
        with open(os.path.join(docs_dir, fname), "w", encoding="utf-8") as fp:
            fp.write(out)

    # Generate DOCS/RELEASE_NOTES.md
    se_ver = read_se_version(repo_root)
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S UTC"
    )
    lines = [
        "# Screen Editor (SE) Release Snapshot Technical Summary",
        "",
        "## Snapshot Metadata",
        f"- **Generated (UTC)**: `{now_utc}`",
        f"- **SE Version**: `{se_ver}`",
        f"- **Git Branch / Commit**: `{ginfo['branch']}` @ `{ginfo['sha']}` "
        f"(`{ginfo['commit_date']}`, dirty: `{ginfo['dirty']}`)",
        f"- **Build Host Architecture**: `{arch_label}` "
        f"(`{platform.machine()}`)",
        "",
        "## Included OS / Language / CPU Bundles",
        "",
        "| OS / Platform | Language | CPU | Files | Size | Primary Binaries |",
        "| :--- | :--- | :--- | ---: | ---: | :--- |",
    ]
    for e in entries:
        kb = e["bytes"] / 1024.0
        sz_s = f"{kb:,.1f} KB" if kb < 1024 else f"{kb / 1024.0:,.2f} MB"
        lines.append(
            f"| `{e['os']}` | `{e['language']}` | `{e['cpu']}` | "
            f"{e['files']} | {sz_s} | `{e['bins']}` |"
        )
    lines.extend([
        "",
        "## Technical Verification Reports",
        "- `DOCS/TPA_REPORT.txt` — `SE.COM` TPA & Far RAM headroom "
        f"(`{report_status['TPA_REPORT.txt']}`)",
        "- `DOCS/PLUGIN_ABI_REPORT.txt` — CP/M plugin ABI & slot ceilings "
        f"(`{report_status['PLUGIN_ABI_REPORT.txt']}`)",
        "- `DOCS/PLUGIN_VERSIONS.txt` — Git-anchored CP/M & Linux plugin "
        f"versions (`{report_status['PLUGIN_VERSIONS.txt']}`)",
        "- `SHA256SUMS` — SHA-256 checksums for every file in `RELEASES/`",
        "",
        "## Platform Notes",
        "- **CPM-80**: Runs on RomWBW RC2014 / SC131 / standard 64K CP/M "
        "2.2 and CP/M 3.0 systems. `Z80-Assembly/` holds `SE.COM` + plugins "
        "+ `GIT.COM`; `C/` holds `SEC.COM` + `GREP.COM` + plugins + the "
        "native `SECZ80/` C toolchain.",
        "- **CPM-NEXT**: Runs under NextCPM (CP/M 3.0) on ZX Spectrum Next "
        "with `SE_NEXT.COM`, `HELPNEXT.OVL`, `NEXTFS.PRL`, `PLUGIN.PRL`, "
        "and 4K/8K Slot-3-compatible plugins.",
        "- **NEXT**: Runs natively under NextZXOS (`SE.NEX` or dot command "
        "`.se` / `SE` plus `HELPNEXT.OVL`).",
        f"- **{arch_label}**: Each language directory is self-contained with "
        "its binary/launcher, runtime modules/bridges, and `plugins/*.so`.",
        "- **CPM-86**: Included automatically when `SE.CMD` is present.",
        "",
    ])
    if warnings:
        lines.append("## Snapshot Warnings")
        for w in warnings:
            lines.append(f"- {w}")
        lines.append("")

    with open(
        os.path.join(docs_dir, "RELEASE_NOTES.md"), "w", encoding="utf-8"
    ) as fp:
        fp.write("\n".join(lines))


def write_manifest_and_checksums(
    rel_root: str, ginfo: dict[str, str], arch_label: str,
    entries: list[dict[str, object]]
) -> tuple[int, int]:
    """Generate RELEASES/MANIFEST.txt and RELEASES/SHA256SUMS."""
    manifest_path = os.path.join(rel_root, "MANIFEST.txt")
    sums_path = os.path.join(rel_root, "SHA256SUMS")

    # Collect all files excluding MANIFEST.txt and SHA256SUMS first
    all_files = []
    for root, dirs, files in os.walk(rel_root):
        dirs.sort()
        for fname in sorted(files):
            full = os.path.join(root, fname)
            rel = os.path.relpath(full, rel_root)
            if rel in ("MANIFEST.txt", "SHA256SUMS"):
                continue
            all_files.append((rel, full))

    total_bytes = sum(os.path.getsize(full) for _, full in all_files)
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S UTC"
    )

    m_lines = [
        "=" * 78,
        "  Screen Editor (SE) Release Snapshot Manifest",
        "=" * 78,
        f"  Generated  : {now_utc}",
        f"  Git Commit : {ginfo['branch']} @ {ginfo['sha']} "
        f"({ginfo['commit_date']}, dirty={ginfo['dirty']})",
        f"  Host Arch  : {arch_label} ({platform.machine()})",
        f"  Files      : {len(all_files)} (+ MANIFEST.txt, SHA256SUMS)",
        f"  Total Size : {total_bytes:,d} bytes "
        f"({total_bytes / (1024 * 1024):.2f} MB)",
        "-" * 78,
        f"  {'Directory':<32} {'CPU':<12} {'Files':>6} {'Size':>12}",
        "-" * 78,
    ]
    for e in entries:
        kb = e["bytes"] / 1024.0
        sz_s = f"{kb:,.1f} KB" if kb < 1024 else f"{kb / 1024.0:,.2f} MB"
        m_lines.append(
            f"  {e['rel_dir']:<32} {e['cpu']:<12} {e['files']:>6} {sz_s:>12}"
        )
    m_lines.append("=" * 78)
    m_lines.append("")
    m_lines.append("Complete File Listing:")
    for rel, full in all_files:
        sz = os.path.getsize(full)
        m_lines.append(f"  {sz:>10,d}  {rel}")
    m_lines.append("")

    with open(manifest_path, "w", encoding="utf-8") as fp:
        fp.write("\n".join(m_lines))

    # Write SHA256SUMS covering every file including MANIFEST.txt
    sum_files = sorted(all_files + [("MANIFEST.txt", manifest_path)])
    with open(sums_path, "w", encoding="utf-8") as fp:
        for rel, full in sum_files:
            fp.write(f"{sha256_file(full)}  {rel}\n")

    return len(sum_files), total_bytes


def verify_releases(
    rel_root: str, entries: list[dict[str, object]]
) -> bool:
    """Verify SHA256SUMS integrity and non-empty release bundles."""
    sums_path = os.path.join(rel_root, "SHA256SUMS")
    if not os.path.isfile(sums_path):
        print("[-] Verification failed: SHA256SUMS missing.", flush=True)
        return False

    checked = 0
    with open(sums_path, "r", encoding="utf-8") as fp:
        for line in fp:
            line = line.rstrip("\n")
            if not line:
                continue
            expected, rel = line.split("  ", 1)
            full = os.path.join(rel_root, rel)
            if not os.path.isfile(full):
                print(f"[-] Verification failed: missing {rel}", flush=True)
                return False
            actual = sha256_file(full)
            if actual != expected:
                print(f"[-] Verification failed: SHA-256 mismatch on {rel}",
                      flush=True)
                return False
            checked += 1

    for e in entries:
        if e["files"] == 0:
            print(f"[-] Verification failed: empty bundle {e['rel_dir']}",
                  flush=True)
            return False

    print(f"[+] Verification PASSED: {checked} file checksums and "
          f"{len(entries)} bundles verified.", flush=True)
    return True


def build_all_targets(repo_root: str) -> bool:
    """Build all SE variants and companion CP/M tools prior to snapshotting."""
    print("[*] Running build_all_variants.py (19 core targets)...",
          flush=True)
    rc = subprocess.run(
        [sys.executable, "build_all_variants.py"], cwd=repo_root
    ).returncode
    if rc != 0:
        print("[-] build_all_variants.py failed; aborting release snapshot.",
              flush=True)
        return False
    for extra in ("crc32-com", "grep-com", "secz80"):
        print(f"[*] Building companion target: make {extra}...", flush=True)
        rc_e = subprocess.run(["make", extra], cwd=repo_root).returncode
        if rc_e != 0:
            print(f"[!] Warning: companion target '{extra}' failed (rc={rc_e})",
                  flush=True)
    return True


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(
        description=(
            "Create and populate top-level RELEASES/ directory with latest "
            "build artifacts grouped by OS/CPU and programming language."
        )
    )
    parser.add_argument(
        "--build",
        action="store_true",
        help="Run build_all_variants.py and companion builds before snapshot.",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Remove entire RELEASES/ directory before populating.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Custom output directory (default: <repo_root>/RELEASES).",
    )
    parser.add_argument(
        "--arch",
        default=None,
        help="Override Linux arch label (e.g. Linux-x86-64 or Linux-ARM64).",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify SHA256SUMS and bundle integrity after populating.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Main entry point."""
    args = parse_args(argv)
    repo_root = os.path.dirname(os.path.abspath(__file__))
    rel_root = os.path.abspath(args.output or os.path.join(repo_root,
                                                           "RELEASES"))
    arch_label = args.arch or detect_linux_arch()

    if args.build:
        if not build_all_targets(repo_root):
            return 1

    if args.clean and os.path.isdir(rel_root):
        print(f"[*] Cleaning existing {rel_root}...", flush=True)
        shutil.rmtree(rel_root)
    ensure_dir(rel_root)

    ginfo = git_info(repo_root)
    entries: list[dict[str, object]] = []
    warnings: list[str] = []

    print(f"[*] Populating release snapshot at {rel_root} "
          f"(host: {arch_label})...", flush=True)
    populate_cpm80(repo_root, rel_root, entries, warnings)
    populate_cpm86(repo_root, rel_root, entries)
    populate_cpm_next(repo_root, rel_root, entries, warnings)
    populate_next_native(repo_root, rel_root, entries, warnings)
    populate_linux(repo_root, rel_root, arch_label, entries, warnings)
    populate_docs(repo_root, rel_root, ginfo, arch_label, entries, warnings)
    file_cnt, total_b = write_manifest_and_checksums(
        rel_root, ginfo, arch_label, entries
    )

    print("=" * 80, flush=True)
    print(f"  RELEASES Snapshot Complete ({ginfo['branch']} @ {ginfo['sha']})",
          flush=True)
    print("=" * 80, flush=True)
    print(f"  {'Bundle Path':<32} {'CPU':<12} {'Files':>6} {'Size':>12}",
          flush=True)
    print("-" * 80, flush=True)
    for e in entries:
        kb = e["bytes"] / 1024.0
        sz_s = f"{kb:,.1f} KB" if kb < 1024 else f"{kb / 1024.0:,.2f} MB"
        print(f"  {e['rel_dir']:<32} {e['cpu']:<12} {e['files']:>6} {sz_s:>12}",
              flush=True)
    print("-" * 80, flush=True)
    print(f"  Total: {len(entries)} bundles, {file_cnt} checksummed files, "
          f"{total_b / (1024 * 1024):.2f} MB (+ DOCS/)", flush=True)
    print("=" * 80, flush=True)

    if warnings:
        print("[!] Warnings:", flush=True)
        for w in warnings:
            print(f"    - {w}", flush=True)

    if args.verify:
        if not verify_releases(rel_root, entries):
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
