#!/usr/bin/env python3
"""
tools/plugin_versions.py - SE Plugin Version Registry Resolver & Generator

Resolves git-anchored semantic versions from plugins/VERSIONS.TXT across
separate [cpm] and [linux] sections:
  - MAJOR.MINOR is curated manually in plugins/VERSIONS.TXT.
  - PATCH auto-increments from commits touching each plugin's source paths
    since the commit that set that plugin's current MAJOR.MINOR base
    (supporting retroactive history across legacy X.Y.Z YYYY-MM-DD entries).
  - DATE (YYYY-MM-DD) and SHA (7-char short hash) are derived from git.
  - Uncommitted source edits produce a +<crc4> diagnostic suffix and fail
    validation under --strict mode.
"""

import argparse
import datetime
import os
import re
import struct
import subprocess
import sys
import zlib

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PLUGINS_DIR = os.path.join(REPO_ROOT, "plugins")
DEFAULT_REGISTRY = os.path.join(DEFAULT_PLUGINS_DIR, "VERSIONS.TXT")
DEFAULT_C_HEADER = os.path.join(DEFAULT_PLUGINS_DIR, "plugin_versions.h")
DEFAULT_ASM_INC = os.path.join(DEFAULT_PLUGINS_DIR, "plugin_versions.inc")
DEFAULT_VER_GEN_DIR = os.path.join(DEFAULT_PLUGINS_DIR, "ver_gen")

HDR_MIN_SIZE = 256
HDR_VER_OFFSET = 0x20
HDR_VER_DATE_OFFSET = 0x24
HDR_VER_DATE_LEN = 12
HDR_VER_SHA_OFFSET = 0x30
HDR_VER_SHA_LEN = 8
VER_FLAG_PRESENT = 0x01
ELF_VER_SECTION = b".se_version"
ELF_VER_META_SECTION = b".se_version_meta"

LEA_RIP_RE = re.compile(
    r"lea\s+0x[0-9a-fA-F]+\(%rip\),%rax\s+#\s+([0-9a-fA-F]+)"
)
AARCH64_ADRP_RE = re.compile(r"\badrp\s+x0,\s*(?:0x)?([0-9a-fA-F]+)")
AARCH64_ADD_RE = re.compile(r"\badd\s+x0,\s*x0,\s*#0x([0-9a-fA-F]+)")
AARCH64_ADR_RE = re.compile(r"\badr\s+x0,\s*(?:0x)?([0-9a-fA-F]+)")

VALID_SECTIONS = ("cpm", "linux")
PLUGIN_ID_RE = re.compile(r"^[A-Z0-9_$-]{1,8}$")
BASE_VER_RE = re.compile(r"^([0-9]{1,3})\.([0-9]{1,3})$")
SEMVER_RE = re.compile(r"^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$")
DATE_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})$")
SHA_RE = re.compile(r"^[0-9a-f]{7}$")
META_RE = re.compile(
    r"^([0-9a-f]{7})\s+([0-9]{4}-[0-9]{2}-[0-9]{2})(?:\s+(\+[0-9a-f]{4}))?$"
)

EXPECTED_CPM_PLUGINS = (
    "ASMCONV", "BEAUTIFY", "BIGPLUG", "CPNET", "CPNETW", "DIFF", "FATFS",
    "FILEMGR", "GIT", "HALFPLUG", "HELP", "HELPNEXT", "HIBERN", "MARKDOWN",
    "MIDPLUG", "NEXTFS", "PLUGIN", "ROT13", "RUNCOM", "SECZ80", "TERM",
    "WORDCNT", "Z80ASM", "Z80DBG",
)

EXPECTED_LINUX_PLUGINS = (
    "ASMCONV", "BEAUTIFY", "FILEMGR", "MARKDOWN", "ROT13", "WORDCNT",
    "Z80ASM",
)

PLUGIN_SOURCES = {
    "cpm": {
        "ASMCONV": ("plugins/asmconv.asm",),
        "BEAUTIFY": ("plugins/beautify.asm",),
        "BIGPLUG": ("plugins/bigplug.asm",),
        "CPNET": ("plugins/cpnet.asm",),
        "CPNETW": (
            "plugins/cpnetw.asm",
            "tools/next_wifi/next_uart.inc",
            "tools/cpnet_crypto/cpnet_crypto.inc",
        ),
        "DIFF": ("plugins/diff.asm",),
        "FATFS": (
            "plugins/fat/fat_plugin.c",
            "plugins/fat/fat_plugin.h",
            "plugins/fat/fat_entry.asm",
            "plugins/fat/fat_entry_200.asm",
            "plugins/fat/mkfatprl.py",
            "plugins/fat/source",
        ),
        "FILEMGR": ("plugins/filemgr.asm",),
        "GIT": (
            "plugins/git.asm",
            "tools/cpnet_crypto/cpnet_crypto.inc",
        ),
        "HALFPLUG": ("plugins/halfplug.asm",),
        "HELP": ("plugins/help.asm",),
        "HELPNEXT": ("plugins/helpnext.asm",),
        "HIBERN": ("plugins/hibern.asm",),
        "MARKDOWN": ("plugins/markdown.asm",),
        "MIDPLUG": ("plugins/midplug.asm",),
        "NEXTFS": ("plugins/nextfs.asm",),
        "PLUGIN": ("plugins/plugin.asm",),
        "ROT13": ("plugins/rot13.asm",),
        "RUNCOM": ("plugins/runcom.asm",),
        "SECZ80": ("plugins/secz80.asm",),
        "TERM": (
            "plugins/term.asm",
            "tools/cpnet_crypto/cpnet_crypto.inc",
        ),
        "WORDCNT": ("plugins/wordcnt.asm",),
        "Z80ASM": ("plugins/z80asm.asm",),
        "Z80DBG": ("plugins/z80dbg.asm",),
    },
    "linux": {
        "ASMCONV": ("plugins/asmconv",),
        "BEAUTIFY": ("plugins/beautify",),
        "FILEMGR": ("plugins/filemgr",),
        "MARKDOWN": ("plugins/markdown",),
        "ROT13": ("plugins/rot13",),
        "WORDCNT": ("plugins/wordcnt",),
        "Z80ASM": ("plugins/z80asm",),
    },
}


def _git(repo_root, args, strip_ws=True):
    """Runs a read-only git command in repo_root and returns stdout."""
    try:
        res = subprocess.run(
            ["git"] + list(args),
            cwd=repo_root,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            return res.stdout.strip() if strip_ws else res.stdout.rstrip("\r\n")
    except OSError:
        pass
    return ""


def _detect_git_root(path):
    """Returns git top-level directory containing path, or None."""
    probe_dir = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(probe_dir):
        return None
    top = _git(probe_dir, ["rev-parse", "--show-toplevel"])
    return os.path.abspath(top) if top else None


def parse_base_version(ver_str):
    """Parses 'MAJOR.MINOR' into (major, minor) ints in 0..255."""
    m = BASE_VER_RE.match(ver_str.strip())
    if not m:
        raise ValueError(f"Invalid base version (expected X.Y): {ver_str!r}")
    parts = tuple(int(x) for x in m.groups())
    for val in parts:
        if not (0 <= val <= 255):
            raise ValueError(
                f"Version component {val} out of uint8 range (0..255) "
                f"in {ver_str!r}"
            )
    return parts


def parse_semver(ver_str):
    """Parses 'MAJOR.MINOR.PATCH' into (major, minor, patch) ints in 0..255."""
    m = SEMVER_RE.match(ver_str.strip())
    if not m:
        raise ValueError(f"Invalid semantic version: {ver_str!r}")
    parts = tuple(int(x) for x in m.groups())
    for val in parts:
        if not (0 <= val <= 255):
            raise ValueError(
                f"Version component {val} out of uint8 range (0..255) "
                f"in {ver_str!r}"
            )
    return parts


def validate_date(date_str):
    """Validates ISO-8601 date string YYYY-MM-DD."""
    m = DATE_RE.match(date_str.strip())
    if not m:
        raise ValueError(f"Invalid ISO-8601 date: {date_str!r}")
    year, month, day = (int(x) for x in m.groups())
    datetime.date(year, month, day)
    return date_str.strip()


def parse_registry_text(text, source_label="<memory>"):
    """
    Parses VERSIONS.TXT content accepting both:
      - Auto-anchored format: NAME = MAJOR.MINOR
      - Legacy format:        NAME = MAJOR.MINOR.PATCH  YYYY-MM-DD
    """
    reg = {sec: {} for sec in VALID_SECTIONS}
    cur_sec = None

    for lineno, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            sec = line[1:-1].strip().lower()
            if sec not in VALID_SECTIONS:
                raise ValueError(
                    f"{source_label}:{lineno}: unknown section [{sec}] "
                    "(expected [cpm] or [linux])"
                )
            cur_sec = sec
            continue
        if cur_sec is None:
            raise ValueError(
                f"{source_label}:{lineno}: entry outside [cpm]/[linux]: "
                f"{line!r}"
            )
        if "=" not in line:
            raise ValueError(
                f"{source_label}:{lineno}: expected 'NAME = X.Y', "
                f"got {line!r}"
            )
        lhs, rhs = line.split("=", 1)
        name = lhs.strip().upper()
        if not PLUGIN_ID_RE.match(name):
            raise ValueError(
                f"{source_label}:{lineno}: invalid plugin ID {name!r}"
            )
        if name in reg[cur_sec]:
            raise ValueError(
                f"{source_label}:{lineno}: duplicate [{cur_sec}] {name!r}"
            )
        tokens = rhs.split()
        if len(tokens) == 1:
            maj, mn = parse_base_version(tokens[0])
            pat = None
            date_str = None
        elif len(tokens) == 2:
            maj, mn, pat = parse_semver(tokens[0])
            date_str = validate_date(tokens[1])
        else:
            raise ValueError(
                f"{source_label}:{lineno}: expected '<X.Y>' or "
                f"'<X.Y.Z> <YYYY-MM-DD>', got {rhs.strip()!r}"
            )
        reg[cur_sec][name] = {
            "major": maj,
            "minor": mn,
            "base": f"{maj}.{mn}",
            "patch": pat,
            "date": date_str,
        }

    return reg


def _dirty_crc4(repo_root, src_specs):
    """Returns '+xxxx' CRC32 suffix if any path in src_specs has edits."""
    if not src_specs:
        return ""
    status = _git(
        repo_root, ["status", "--porcelain", "--"] + list(src_specs),
        strip_ws=False,
    )
    if not status:
        return ""
    paths = []
    for line in status.splitlines():
        if len(line) < 4:
            continue
        rel = line[3:].strip()
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1].strip()
        if rel:
            paths.append(rel)
    crc = 0
    for rel in sorted(set(paths)):
        full = os.path.join(repo_root, rel)
        if os.path.isfile(full):
            with open(full, "rb") as fp:
                crc = zlib.crc32(fp.read(), crc)
    return f"+{(crc & 0xFFFF):04x}"


def _resolve_git_entry(git_root, sec, name, cur_entry, hist_shas, snapshots,
                       sources_map):
    """Computes auto-generated patch, sha, date, dirty for one plugin."""
    maj = cur_entry["major"]
    mn = cur_entry["minor"]
    base_pair = (maj, mn)
    src_specs = list(sources_map.get(sec, {}).get(name, ()))

    anchor_sha = None
    uncommitted_bump = False
    if not hist_shas:
        uncommitted_bump = True
    else:
        head_snap = snapshots[hist_shas[0]]
        head_ent = head_snap[sec].get(name)
        if (head_ent is None
                or (head_ent["major"], head_ent["minor"]) != base_pair):
            uncommitted_bump = True
        else:
            anchor_sha = hist_shas[0]
            for sha in hist_shas[1:]:
                snap_ent = snapshots[sha][sec].get(name)
                if (snap_ent is not None
                        and (snap_ent["major"], snap_ent["minor"])
                        == base_pair):
                    anchor_sha = sha
                else:
                    break

    dirty = _dirty_crc4(git_root, src_specs)

    if uncommitted_bump:
        patch = 0
        meta = _git(git_root, ["log", "-1", "--format=%h %cs", "HEAD"])
    else:
        if src_specs and anchor_sha:
            rev_s = _git(
                git_root,
                ["rev-list", "--count", f"{anchor_sha}..HEAD", "--"]
                + src_specs,
            )
            patch = int(rev_s) if rev_s.isdigit() else 0
            if patch > 255:
                raise ValueError(
                    f"[{sec}] {name}: auto patch {patch} exceeds uint8 max "
                    "(255); bump MINOR in plugins/VERSIONS.TXT"
                )
            meta = _git(
                git_root,
                ["log", "-1", "--format=%h %cs", "--"] + src_specs,
            )
            if not meta:
                meta = _git(
                    git_root, ["log", "-1", "--format=%h %cs", anchor_sha]
                )
        else:
            patch = cur_entry["patch"] if cur_entry["patch"] is not None else 0
            ref = anchor_sha or "HEAD"
            meta = _git(git_root, ["log", "-1", "--format=%h %cs", ref])

    parts = meta.split() if meta else []
    sha_short = parts[0][:7] if parts else "0000000"
    date_str = (
        parts[1]
        if len(parts) > 1
        else (cur_entry["date"] or "1970-01-01")
    )
    ver_str = f"{maj}.{mn}.{patch}"
    meta_str = f"{sha_short} {date_str}" + (f" {dirty}" if dirty else "")
    full_str = f"{ver_str}{dirty} ({sha_short}, {date_str})"

    return {
        "major": maj,
        "minor": mn,
        "patch": patch,
        "base": f"{maj}.{mn}",
        "version": ver_str,
        "date": date_str,
        "sha": sha_short,
        "dirty": dirty,
        "is_dirty": bool(dirty),
        "meta": meta_str,
        "full": full_str,
        "anchor": anchor_sha[:7] if anchor_sha else "HEAD*",
    }


def load_registry(path=DEFAULT_REGISTRY, repo_root=None, use_git=True,
                  sources=None):
    """
    Loads plugins/VERSIONS.TXT and resolves per-plugin version metadata:
      {
        "cpm":   { "NAME": { major, minor, patch, base, version, date,
                             sha, dirty, is_dirty, meta, full, anchor } },
        "linux": { ... },
      }
    """
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Plugin version registry not found: {path}")

    with open(path, "r", encoding="ascii") as fp:
        raw_text = fp.read()

    parsed = parse_registry_text(raw_text, source_label=path)
    sources_map = sources if sources is not None else PLUGIN_SOURCES

    git_root = None
    if use_git:
        if repo_root is not None:
            cand = os.path.abspath(repo_root)
            if _git(cand, ["rev-parse", "--is-inside-work-tree"]) == "true":
                git_root = cand
        else:
            git_root = _detect_git_root(path)

    reg = {sec: {} for sec in VALID_SECTIONS}

    if git_root:
        abs_path = os.path.abspath(path)
        reg_rel = os.path.relpath(abs_path, git_root).replace(os.sep, "/")
        hist_raw = _git(git_root, ["log", "--format=%H", "--", reg_rel])
        hist_shas = [h for h in hist_raw.splitlines() if h]
        snapshots = {}
        for h in hist_shas:
            blob = _git(git_root, ["show", f"{h}:{reg_rel}"])
            if blob:
                try:
                    snapshots[h] = parse_registry_text(
                        blob, source_label=f"{h[:7]}:{reg_rel}"
                    )
                except ValueError:
                    snapshots[h] = {sec: {} for sec in VALID_SECTIONS}
            else:
                snapshots[h] = {sec: {} for sec in VALID_SECTIONS}

        for sec in VALID_SECTIONS:
            for name, cur_entry in parsed[sec].items():
                reg[sec][name] = _resolve_git_entry(
                    git_root, sec, name, cur_entry, hist_shas, snapshots,
                    sources_map,
                )
        return reg

    # Non-git fallback (tarball export or synthetic isolated test)
    for sec in VALID_SECTIONS:
        for name, cur_entry in parsed[sec].items():
            maj = cur_entry["major"]
            mn = cur_entry["minor"]
            pat = cur_entry["patch"] if cur_entry["patch"] is not None else 0
            dt = cur_entry["date"] or "1970-01-01"
            ver_str = f"{maj}.{mn}.{pat}"
            sha_short = "0000000"
            reg[sec][name] = {
                "major": maj,
                "minor": mn,
                "patch": pat,
                "base": f"{maj}.{mn}",
                "version": ver_str,
                "date": dt,
                "sha": sha_short,
                "dirty": "",
                "is_dirty": False,
                "meta": f"{sha_short} {dt}",
                "full": f"{ver_str} ({sha_short}, {dt})",
                "anchor": "local",
            }
    return reg


def lookup_version(name, section="cpm", path=DEFAULT_REGISTRY,
                   repo_root=None, use_git=True):
    """Returns resolved version dict for plugin `name` in cpm or linux."""
    reg = load_registry(path, repo_root=repo_root, use_git=use_git)
    sec = section.lower()
    if sec not in reg:
        raise ValueError(f"Unknown section: {section!r}")
    key = name.strip().upper()
    if key not in reg[sec]:
        raise KeyError(
            f"Plugin {key!r} not registered under [{sec}] in {path}"
        )
    return reg[sec][key]


def check_registry(path=DEFAULT_REGISTRY, repo_root=None, use_git=True,
                   strict=False):
    """Validates registry completeness, width bounds, and strict cleanliness."""
    reg = load_registry(path, repo_root=repo_root, use_git=use_git)
    errors = []

    for name in EXPECTED_CPM_PLUGINS:
        if name not in reg["cpm"]:
            errors.append(f"Missing [cpm] plugin entry: {name}")
    for name in EXPECTED_LINUX_PLUGINS:
        if name not in reg["linux"]:
            errors.append(f"Missing [linux] plugin entry: {name}")

    for sec in VALID_SECTIONS:
        for name in sorted(reg[sec].keys()):
            e = reg[sec][name]
            if len(e["version"]) > 6:
                errors.append(
                    f"[{sec}] {name}: version {e['version']!r} exceeds 6-char "
                    "Plugin Manager column budget (bump MINOR in VERSIONS.TXT)"
                )
            if strict and e["is_dirty"]:
                errors.append(
                    f"[{sec}] {name}: uncommitted source edits detected "
                    f"({e['dirty']}); commit or revert for --strict mode"
                )

    return reg, errors


def _format_plugin_c_macros(pfx, name, e):
    """Returns list of #define lines for one plugin entry."""
    return [
        f"#ifndef {pfx}_{name}_STR",
        f"#define {pfx}_{name}_MAJ   {e['major']}",
        f"#define {pfx}_{name}_MIN   {e['minor']}",
        f"#define {pfx}_{name}_PAT   {e['patch']}",
        f"#define {pfx}_{name}_STR   \"{e['version']}\"",
        f"#define {pfx}_{name}_DATE  \"{e['date']}\"",
        f"#define {pfx}_{name}_SHA   \"{e['sha']}\"",
        f"#define {pfx}_{name}_DIRTY \"{e['dirty']}\"",
        f"#define {pfx}_{name}_META  \"{e['meta']}\"",
        f"#define {pfx}_{name}_FULL  \"{e['full']}\"",
        "#endif",
    ]


def generate_c_header(reg, out_path=DEFAULT_C_HEADER,
                      ver_gen_dir=DEFAULT_VER_GEN_DIR):
    """Generates aggregate plugins/plugin_versions.h and per-plugin headers."""
    lines = [
        "/* Auto-generated by tools/plugin_versions.py - do not edit */",
        "#ifndef SE_PLUGIN_VERSIONS_H",
        "#define SE_PLUGIN_VERSIONS_H",
        "",
    ]
    os.makedirs(ver_gen_dir, exist_ok=True)
    for sec, pfx in (("cpm", "SE_CPM_PLUG_VER"), ("linux", "SE_LNX_PLUG_VER")):
        lines.append(f"/* [{sec}] plugin versions */")
        for name in sorted(reg[sec].keys()):
            e = reg[sec][name]
            macros = _format_plugin_c_macros(pfx, name, e)
            lines.extend(macros)
            guard = f"SE_VER_{sec.upper()}_{name}_H"
            per_lines = [
                "/* Auto-generated by tools/plugin_versions.py */",
                f"#ifndef {guard}",
                f"#define {guard}",
            ] + macros + [f"#endif /* {guard} */"]
            per_path = os.path.join(
                ver_gen_dir, f"ver_{sec}_{name.lower()}.h"
            )
            _write_if_changed(per_path, "\n".join(per_lines) + "\n")
        lines.append("")
    lines.append("#endif /* SE_PLUGIN_VERSIONS_H */")
    content = "\n".join(lines) + "\n"
    _write_if_changed(out_path, content)
    return out_path


def generate_asm_inc(reg, out_path=DEFAULT_ASM_INC,
                     ver_gen_dir=DEFAULT_VER_GEN_DIR):
    """
    Generates plugins/plugin_versions.inc (EQU constants) and per-plugin
    inline Z80 string snippets under plugins/ver_gen/ for About dialogs.
    """
    lines = [
        "; Auto-generated by tools/plugin_versions.py - do not edit manually",
        "",
    ]
    os.makedirs(ver_gen_dir, exist_ok=True)
    for name in sorted(reg["cpm"].keys()):
        e = reg["cpm"][name]
        lines.append(f"VER_{name}_MAJ\tEQU\t{e['major']}")
        lines.append(f"VER_{name}_MIN\tEQU\t{e['minor']}")
        lines.append(f"VER_{name}_PAT\tEQU\t{e['patch']}")
        low = name.lower()
        ver_raw = e["version"]
        ver_pad6 = f"{ver_raw:<6}"[:6]
        _write_if_changed(
            os.path.join(ver_gen_dir, f"ver_{low}.inc"),
            f"\tDB\t\"{ver_pad6}\"\n",
        )
        _write_if_changed(
            os.path.join(ver_gen_dir, f"ver_{low}_raw.inc"),
            f"\tDB\t\"{ver_raw}\"\n",
        )
        _write_if_changed(
            os.path.join(ver_gen_dir, f"date_{low}.inc"),
            f"\tDB\t\"{e['date']}\"\n",
        )
        _write_if_changed(
            os.path.join(ver_gen_dir, f"sha_{low}.inc"),
            f"\tDB\t\"{e['sha']}\"\n",
        )
        _write_if_changed(
            os.path.join(ver_gen_dir, f"full_{low}.inc"),
            f"\tDB\t\"{e['full']}\"\n",
        )
    content = "\n".join(lines) + "\n"
    _write_if_changed(out_path, content)
    return out_path


def _write_if_changed(path, content):
    """Writes UTF-8/ASCII LF file only when contents differ (make-friendly)."""
    raw = content.encode("ascii")
    if os.path.isfile(path):
        with open(path, "rb") as fp:
            if fp.read() == raw:
                return
    with open(path, "wb") as fp:
        fp.write(raw)


def bump_version(section, name, part, path=DEFAULT_REGISTRY):
    """Bumps major or minor base in VERSIONS.TXT (patch is auto-derived)."""
    sec = section.lower()
    if sec not in VALID_SECTIONS:
        raise ValueError(f"Invalid section {section!r} (use cpm or linux)")
    key = name.strip().upper()
    if part == "patch":
        raise ValueError(
            "Patch versions are auto-generated from git commits since the "
            "MAJOR.MINOR anchor; bump 'major' or 'minor' instead."
        )
    if part not in ("major", "minor"):
        raise ValueError(f"Invalid bump part {part!r} (use major or minor)")

    with open(path, "r", encoding="ascii") as fp:
        raw_text = fp.read()
    parsed = parse_registry_text(raw_text, source_label=path)
    if key not in parsed[sec]:
        raise KeyError(f"Plugin {key!r} not found under [{sec}] in {path}")

    entry = parsed[sec][key]
    maj, mn = entry["major"], entry["minor"]
    old_base = f"{maj}.{mn}"
    if part == "major":
        maj, mn = maj + 1, 0
    else:
        mn = mn + 1
    if max(maj, mn) > 255:
        raise ValueError("Bumped version component exceeds uint8 limit (255)")
    new_base = f"{maj}.{mn}"

    out_lines = []
    cur_sec = None
    replaced = False
    for raw_line in raw_text.splitlines(keepends=True):
        stripped = raw_line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            cur_sec = stripped[1:-1].strip().lower()
            out_lines.append(raw_line)
            continue
        if (cur_sec == sec and "=" in stripped
                and not stripped.startswith("#")):
            lhs = stripped.split("=", 1)[0].strip().upper()
            if lhs == key:
                out_lines.append(f"{key:<8} = {new_base}\n")
                replaced = True
                continue
        out_lines.append(raw_line)

    if not replaced:
        raise RuntimeError(f"Failed to locate [{sec}] {key} in {path}")

    with open(path, "wb") as fp:
        fp.write("".join(out_lines).encode("ascii"))
    return old_base, new_base


def inspect_cpm_binary(path):
    """Reads version, ISO date, and git SHA from CP/M 256-byte header."""
    if not os.path.isfile(path):
        return None, None, None, "MISSING"
    with open(path, "rb") as fp:
        hdr = fp.read(HDR_MIN_SIZE)
    if len(hdr) < HDR_MIN_SIZE:
        return None, None, None, "UNVER"
    maj, mn, pat, flags = struct.unpack_from("<BBBB", hdr, HDR_VER_OFFSET)
    if not (flags & VER_FLAG_PRESENT):
        return None, None, None, "UNVER"
    raw_date = hdr[HDR_VER_DATE_OFFSET:HDR_VER_DATE_OFFSET + HDR_VER_DATE_LEN]
    date_str = raw_date.split(b"\x00", 1)[0].decode("ascii", "replace").strip()
    raw_sha = hdr[HDR_VER_SHA_OFFSET:HDR_VER_SHA_OFFSET + HDR_VER_SHA_LEN]
    sha_str = raw_sha.split(b"\x00", 1)[0].decode("ascii", "replace").strip()
    return f"{maj}.{mn}.{pat}", date_str, sha_str, "PRESENT"


def _elf64_read_section(data, section_name):
    """Reads raw bytes of a named ELF64 section without executing code."""
    if len(data) < 64 or data[:4] != b"\x7fELF" or data[4] != 2:
        return None
    if data[5] == 1:
        endian = "<"
    elif data[5] == 2:
        endian = ">"
    else:
        return None
    e_shoff = struct.unpack_from(endian + "Q", data, 40)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from(
        endian + "HHH", data, 58
    )
    if (e_shoff == 0 or e_shentsize < 64 or e_shnum == 0
            or e_shstrndx >= e_shnum):
        return None
    if e_shoff + e_shnum * e_shentsize > len(data):
        return None
    str_hdr = e_shoff + e_shstrndx * e_shentsize
    str_off, str_sz = struct.unpack_from(endian + "QQ", data, str_hdr + 24)
    if str_off + str_sz > len(data):
        return None
    shstrtab = data[str_off:str_off + str_sz]
    for idx in range(e_shnum):
        off = e_shoff + idx * e_shentsize
        sh_name = struct.unpack_from(endian + "I", data, off)[0]
        if sh_name >= len(shstrtab):
            continue
        nul = shstrtab.find(b"\x00", sh_name)
        if nul == -1:
            continue
        if shstrtab[sh_name:nul] == section_name:
            sh_off, sh_sz = struct.unpack_from(endian + "QQ", data, off + 24)
            if sh_off + sh_sz <= len(data):
                return data[sh_off:sh_off + sh_sz]
            return None
    return None


def _extract_version_vaddr(disasm_stdout):
    """Extracts version string vaddr from x86-64 or AArch64 disassembly."""
    m = LEA_RIP_RE.search(disasm_stdout)
    if m:
        return int(m.group(1), 16)
    m_adrp = AARCH64_ADRP_RE.search(disasm_stdout)
    if m_adrp:
        page = int(m_adrp.group(1), 16)
        m_add = AARCH64_ADD_RE.search(disasm_stdout, m_adrp.end())
        off = int(m_add.group(1), 16) if m_add else 0
        return page + off
    m_adr = AARCH64_ADR_RE.search(disasm_stdout)
    if m_adr:
        return int(m_adr.group(1), 16)
    return None


def _elf64_vaddr_to_offset(data, vaddr):
    """Maps an ELF64 virtual address to file offset via PT_LOAD headers."""
    if len(data) < 64 or data[:4] != b"\x7fELF" or data[4] != 2:
        return None
    e_phoff = struct.unpack_from("<Q", data, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 54)
    for idx in range(e_phnum):
        off = e_phoff + idx * e_phentsize
        if off + 56 > len(data):
            break
        p_type = struct.unpack_from("<I", data, off)[0]
        if p_type != 1:
            continue
        p_offset, p_vaddr, _, p_filesz = struct.unpack_from(
            "<QQQQ", data, off + 8
        )
        if p_vaddr <= vaddr < p_vaddr + p_filesz:
            return p_offset + (vaddr - p_vaddr)
    return None


def inspect_linux_so_meta(path):
    """Reads .se_version_meta ('<sha> <YYYY-MM-DD>[ +<crc4>]') from ELF64."""
    if not os.path.isfile(path):
        return None, None, None
    with open(path, "rb") as fp:
        data = fp.read()
    sec = _elf64_read_section(data, ELF_VER_META_SECTION)
    if not sec:
        return None, None, None
    text = sec.split(b"\x00", 1)[0].decode("ascii", "replace").strip()
    m = META_RE.match(text)
    if not m:
        return None, None, None
    return m.group(1), m.group(2), m.group(3) or ""


def inspect_linux_so(path, plugin_name):
    """Reads version string from a Linux .so without dlopen/execution."""
    if not os.path.isfile(path):
        return None, "MISSING"
    with open(path, "rb") as fp:
        data = fp.read()

    # 1. Primary: architecture-independent ELF .se_version section
    sec_bytes = _elf64_read_section(data, ELF_VER_SECTION)
    if sec_bytes:
        ver = sec_bytes.split(b"\x00", 1)[0].decode("ascii", "replace").strip()
        if SEMVER_RE.match(ver):
            return ver, "PRESENT"

    # 2. Fallback: read-only ELF extraction from se_plugin_get_version()
    res = subprocess.run(
        ["objdump", "-d", "--disassemble=se_plugin_get_version", path],
        capture_output=True, text=True, check=False,
    )
    if res.returncode == 0:
        vaddr = _extract_version_vaddr(res.stdout)
        if vaddr is not None:
            foff = _elf64_vaddr_to_offset(data, vaddr)
            if foff is not None and foff < len(data):
                end = data.find(b"\x00", foff, foff + 32)
                if end != -1:
                    ver = data[foff:end].decode("ascii", "replace").strip()
                    if SEMVER_RE.match(ver):
                        return ver, "PRESENT"

    # 3. Last-resort fallback: exported symbol + About version tag in .rodata
    nm = subprocess.run(
        ["nm", "-D", "--defined-only", path],
        capture_output=True, text=True, check=False,
    )
    if nm.returncode == 0 and "se_plugin_get_version" in nm.stdout:
        pat = re.compile(
            rf"{re.escape(plugin_name)}\.SO\s+v([0-9]+\.[0-9]+\.[0-9]+)"
            .encode("ascii")
        )
        hit = pat.search(data)
        if hit:
            return hit.group(1).decode("ascii"), "PRESENT"
    return None, "UNVER"


def _find_cpm_binary(plugins_dir, name):
    for ext in (".PRL", ".OVL"):
        cand = os.path.join(plugins_dir, f"{name}{ext}")
        if os.path.isfile(cand):
            return cand, f"{name}{ext}"
    return None, f"{name}.PRL"


def print_binary_summary(reg, target="all", plugins_dir=DEFAULT_PLUGINS_DIR,
                         strict=False):
    """Prints 80-column built binary version table(s); returns error count."""
    failures = 0
    dirty_notes = []

    if target in ("cpm", "all"):
        names = sorted(reg["cpm"].keys())
        print(f"=== Built CP/M Plugin Versions ({len(names)}) ===")
        print("+--------------+--------+---------+------------+--------+--------+")
        print("| Binary       | BinVer | SHA     | Date       | Expect | Status |")
        print("+--------------+--------+---------+------------+--------+--------+")
        for name in names:
            exp = reg["cpm"][name]
            fpath, fname = _find_cpm_binary(plugins_dir, name)
            if fpath is None:
                bver, bsha, bdate, state = "--", "--", "--", "MISSING"
                failures += 1
            else:
                ver, dt, sha, st = inspect_cpm_binary(fpath)
                if st != "PRESENT":
                    bver, bsha, bdate, state = "--", "--", "--", st
                    failures += 1
                else:
                    bver = ver
                    bsha = sha or "--"
                    bdate = dt or "--"
                    meta_ok = (
                        ver == exp["version"]
                        and dt == exp["date"]
                        and sha == exp["sha"]
                    )
                    if not meta_ok:
                        state = "STALE"
                        failures += 1
                    elif exp["is_dirty"]:
                        state = "DIRTY"
                        dirty_notes.append(f"[cpm] {fname} ({exp['dirty']})")
                        if strict:
                            failures += 1
                    else:
                        state = "OK"
            print(
                f"| {fname:<12} | {bver:<6} | {bsha:<7} | {bdate:<10} | "
                f"{exp['version']:<6} | {state:<6} |"
            )
        print("+--------------+--------+---------+------------+--------+--------+")

    if target in ("linux", "all"):
        names = sorted(reg["linux"].keys())
        print(f"=== Built Linux Plugin Versions ({len(names)}) ===")
        print("+--------------+--------+---------+------------+--------+--------+")
        print("| Binary       | BinVer | SHA     | Date       | Expect | Status |")
        print("+--------------+--------+---------+------------+--------+--------+")
        for name in names:
            exp = reg["linux"][name]
            fname = f"{name.lower()}.so"
            fpath = os.path.join(plugins_dir, fname)
            ver, st = inspect_linux_so(fpath, name)
            bsha, bdate, bdirty = inspect_linux_so_meta(fpath)
            if st == "MISSING":
                bver, sdisp, ddisp, state = "--", "--", "--", "MISSING"
                failures += 1
            elif st != "PRESENT":
                bver, sdisp, ddisp, state = "--", "--", "--", "UNVER"
                failures += 1
            else:
                bver = ver
                sdisp = bsha or "--"
                ddisp = bdate or "--"
                meta_ok = (
                    ver == exp["version"]
                    and bsha == exp["sha"]
                    and bdate == exp["date"]
                    and (bdirty or "") == exp["dirty"]
                )
                if not meta_ok:
                    state = "STALE"
                    failures += 1
                elif exp["is_dirty"]:
                    state = "DIRTY"
                    dirty_notes.append(f"[linux] {fname} ({exp['dirty']})")
                    if strict:
                        failures += 1
                else:
                    state = "OK"
            print(
                f"| {fname:<12} | {bver:<6} | {sdisp:<7} | {ddisp:<10} | "
                f"{exp['version']:<6} | {state:<6} |"
            )
        print("+--------------+--------+---------+------------+--------+--------+")

    if dirty_notes:
        tag = "[-]" if strict else "[!]"
        print(f"{tag} Uncommitted plugin edits detected:")
        for note in dirty_notes:
            print(f"    {note}")

    return failures


def print_table(reg):
    """Prints formatted 80-column resolved registry tables."""
    for sec in VALID_SECTIONS:
        title = "CP/M (.PRL/.OVL)" if sec == "cpm" else "Linux (.so)"
        print(f"=== Plugin Versions: {title} ({len(reg[sec])}) ===")
        print("+----------+--------+---------+------------+---------+--------+")
        print("| Plugin   | Ver    | SHA     | Date       | Anchor  | State  |")
        print("+----------+--------+---------+------------+---------+--------+")
        for name in sorted(reg[sec].keys()):
            e = reg[sec][name]
            st = e["dirty"] if e["is_dirty"] else "clean"
            print(
                f"| {name:<8} | {e['version']:<6} | {e['sha']:<7} | "
                f"{e['date']:<10} | {e['anchor']:<7} | {st:<6} |"
            )
        print("+----------+--------+---------+------------+---------+--------+")


def main():
    parser = argparse.ArgumentParser(
        description="SE Plugin Version Registry resolver and generator."
    )
    parser.add_argument(
        "-r", "--registry", default=DEFAULT_REGISTRY,
        help="Path to VERSIONS.TXT registry"
    )
    parser.add_argument(
        "--list", action="store_true",
        help="Print formatted tables of resolved plugin versions"
    )
    parser.add_argument(
        "--check", action="store_true",
        help="Validate registry syntax, completeness, and width bounds"
    )
    parser.add_argument(
        "--strict", action="store_true",
        help="Fail if any plugin has uncommitted source edits (dirty)"
    )
    parser.add_argument(
        "--gen-headers", action="store_true",
        help="Generate plugins/plugin_versions.h, .inc, and ver_gen/*"
    )
    parser.add_argument(
        "--c-header", default=DEFAULT_C_HEADER,
        help="Output path for generated C header"
    )
    parser.add_argument(
        "--asm-inc", default=DEFAULT_ASM_INC,
        help="Output path for generated Z80 assembly include"
    )
    parser.add_argument(
        "--ver-gen-dir", default=DEFAULT_VER_GEN_DIR,
        help="Output directory for per-plugin generated includes/headers"
    )
    parser.add_argument(
        "--bump", nargs=3, metavar=("SECTION", "PLUGIN", "PART"),
        help="Bump base version: <cpm|linux> <PLUGIN> <major|minor>"
    )
    parser.add_argument(
        "--summary", nargs="?", const="all",
        choices=("cpm", "linux", "all"),
        help="Inspect built plugin binaries and print version table"
    )
    parser.add_argument(
        "--plugins-dir", default=DEFAULT_PLUGINS_DIR,
        help="Directory containing built .PRL/.OVL/.so binaries"
    )

    args = parser.parse_args()

    if args.bump:
        sec, plugin, part = args.bump
        old_b, new_b = bump_version(sec, plugin, part, path=args.registry)
        print(f"[+] Bumped [{sec}] {plugin.upper()} base: "
              f"{old_b} -> {new_b} (auto patch resets to .0)")
        return 0

    reg, errors = check_registry(args.registry, strict=args.strict)
    if args.check:
        if errors:
            for err in errors:
                print(f"[-] {err}", file=sys.stderr)
            return 1
        print(f"[+] Registry check PASSED: {len(reg['cpm'])} [cpm] and "
              f"{len(reg['linux'])} [linux] plugins verified.")

    if args.gen_headers:
        c_p = generate_c_header(
            reg, out_path=args.c_header, ver_gen_dir=args.ver_gen_dir
        )
        a_p = generate_asm_inc(
            reg, out_path=args.asm_inc, ver_gen_dir=args.ver_gen_dir
        )
        print(f"[+] Generated {c_p}")
        print(f"[+] Generated {a_p}")

    if args.summary:
        fails = print_binary_summary(
            reg, target=args.summary, plugins_dir=args.plugins_dir,
            strict=args.strict,
        )
        return 1 if fails else 0

    if args.list or not (args.check or args.gen_headers):
        print_table(reg)

    return 0


if __name__ == "__main__":
    sys.exit(main())
