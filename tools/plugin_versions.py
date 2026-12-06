#!/usr/bin/env python3
"""
tools/plugin_versions.py - SE Plugin Version Registry Parser & Generator

Reads and validates plugins/VERSIONS.TXT (separate [cpm] and [linux] sections),
generates C/Z80 build-time version headers, and provides version bump helpers.
"""

import argparse
import datetime
import os
import re
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_REGISTRY = os.path.join(REPO_ROOT, "plugins", "VERSIONS.TXT")
DEFAULT_C_HEADER = os.path.join(REPO_ROOT, "plugins", "plugin_versions.h")
DEFAULT_ASM_INC = os.path.join(REPO_ROOT, "plugins", "plugin_versions.inc")
DEFAULT_VER_GEN_DIR = os.path.join(REPO_ROOT, "plugins", "ver_gen")

VALID_SECTIONS = ("cpm", "linux")
PLUGIN_ID_RE = re.compile(r"^[A-Z0-9_$-]{1,8}$")
SEMVER_RE = re.compile(r"^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$")
DATE_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})$")

EXPECTED_CPM_PLUGINS = (
    "ASMCONV", "BEAUTIFY", "BIGPLUG", "CPNET", "DIFF", "FATFS", "FILEMGR",
    "GIT", "HALFPLUG", "HELP", "HELPNEXT", "HIBERN", "MARKDOWN", "MIDPLUG",
    "NEXTFS", "PLUGIN", "ROT13", "SECZ80", "TERM", "WORDCNT", "Z80ASM",
    "Z80DBG",
)

EXPECTED_LINUX_PLUGINS = (
    "ASMCONV", "BEAUTIFY", "FILEMGR", "MARKDOWN", "ROT13", "WORDCNT",
    "Z80ASM",
)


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


def load_registry(path=DEFAULT_REGISTRY):
    """
    Loads plugins/VERSIONS.TXT and returns:
      {
        "cpm":   { "NAME": { "major": int, "minor": int, "patch": int,
                             "version": "X.Y.Z", "date": "YYYY-MM-DD" }, ... },
        "linux": { ... },
      }
    """
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Plugin version registry not found: {path}")

    reg = {sec: {} for sec in VALID_SECTIONS}
    cur_sec = None

    with open(path, "r", encoding="ascii") as fp:
        for lineno, raw_line in enumerate(fp, 1):
            line = raw_line.strip()
            if not line or line.startswith("#") or line.startswith(";"):
                continue
            if line.startswith("[") and line.endswith("]"):
                sec = line[1:-1].strip().lower()
                if sec not in VALID_SECTIONS:
                    raise ValueError(
                        f"{path}:{lineno}: unknown section [{sec}] "
                        f"(expected [cpm] or [linux])"
                    )
                cur_sec = sec
                continue
            if cur_sec is None:
                raise ValueError(
                    f"{path}:{lineno}: entry outside [cpm]/[linux] section: "
                    f"{line!r}"
                )
            if "=" not in line:
                raise ValueError(
                    f"{path}:{lineno}: expected 'NAME = X.Y.Z YYYY-MM-DD', "
                    f"got {line!r}"
                )
            lhs, rhs = line.split("=", 1)
            name = lhs.strip().upper()
            if not PLUGIN_ID_RE.match(name):
                raise ValueError(
                    f"{path}:{lineno}: invalid plugin ID {name!r}"
                )
            if name in reg[cur_sec]:
                raise ValueError(
                    f"{path}:{lineno}: duplicate [{cur_sec}] entry {name!r}"
                )
            tokens = rhs.split()
            if len(tokens) != 2:
                raise ValueError(
                    f"{path}:{lineno}: expected '<X.Y.Z> <YYYY-MM-DD>', "
                    f"got {rhs.strip()!r}"
                )
            maj, mn, pat = parse_semver(tokens[0])
            date_str = validate_date(tokens[1])
            reg[cur_sec][name] = {
                "major": maj,
                "minor": mn,
                "patch": pat,
                "version": f"{maj}.{mn}.{pat}",
                "date": date_str,
            }

    return reg


def lookup_version(name, section="cpm", path=DEFAULT_REGISTRY):
    """Returns version dict for plugin `name` in section 'cpm' or 'linux'."""
    reg = load_registry(path)
    sec = section.lower()
    if sec not in reg:
        raise ValueError(f"Unknown section: {section!r}")
    key = name.strip().upper()
    if key not in reg[sec]:
        raise KeyError(
            f"Plugin {key!r} not registered under [{sec}] in {path}"
        )
    return reg[sec][key]


def check_registry(path=DEFAULT_REGISTRY):
    """Validates registry structure and completeness against known plugins."""
    reg = load_registry(path)
    errors = []

    for name in EXPECTED_CPM_PLUGINS:
        if name not in reg["cpm"]:
            errors.append(f"Missing [cpm] plugin entry: {name}")
    for name in EXPECTED_LINUX_PLUGINS:
        if name not in reg["linux"]:
            errors.append(f"Missing [linux] plugin entry: {name}")

    return reg, errors


def generate_c_header(reg, out_path=DEFAULT_C_HEADER):
    """Generates plugins/plugin_versions.h with separate CPM & LINUX macros."""
    lines = [
        "/* Auto-generated from plugins/VERSIONS.TXT - do not edit manually */",
        "#ifndef SE_PLUGIN_VERSIONS_H",
        "#define SE_PLUGIN_VERSIONS_H",
        "",
    ]
    for sec, pfx in (("cpm", "SE_CPM_PLUG_VER"), ("linux", "SE_LNX_PLUG_VER")):
        lines.append(f"/* [{sec}] plugin versions */")
        for name in sorted(reg[sec].keys()):
            e = reg[sec][name]
            lines.append(f"#define {pfx}_{name}_MAJ  {e['major']}")
            lines.append(f"#define {pfx}_{name}_MIN  {e['minor']}")
            lines.append(f"#define {pfx}_{name}_PAT  {e['patch']}")
            lines.append(
                f"#define {pfx}_{name}_STR  \"{e['version']}\""
            )
            lines.append(
                f"#define {pfx}_{name}_DATE \"{e['date']}\""
            )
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
        "; Auto-generated from plugins/VERSIONS.TXT - do not edit manually",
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


def bump_version(section, name, part, path=DEFAULT_REGISTRY, date_str=None):
    """Bumps major/minor/patch for a plugin entry and updates its date."""
    sec = section.lower()
    if sec not in VALID_SECTIONS:
        raise ValueError(f"Invalid section {section!r} (use cpm or linux)")
    key = name.strip().upper()
    if part not in ("major", "minor", "patch"):
        raise ValueError(f"Invalid bump part {part!r}")
    reg = load_registry(path)
    if key not in reg[sec]:
        raise KeyError(f"Plugin {key!r} not found under [{sec}] in {path}")

    entry = reg[sec][key]
    maj, mn, pat = entry["major"], entry["minor"], entry["patch"]
    if part == "major":
        maj, mn, pat = maj + 1, 0, 0
    elif part == "minor":
        mn, pat = mn + 1, 0
    else:
        pat = pat + 1
    if max(maj, mn, pat) > 255:
        raise ValueError("Bumped version component exceeds uint8 limit (255)")

    new_ver = f"{maj}.{mn}.{pat}"
    new_date = validate_date(
        date_str or datetime.date.today().isoformat()
    )

    with open(path, "r", encoding="ascii") as fp:
        src_lines = fp.readlines()

    out_lines = []
    cur_sec = None
    replaced = False
    for raw_line in src_lines:
        stripped = raw_line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            cur_sec = stripped[1:-1].strip().lower()
            out_lines.append(raw_line)
            continue
        if (cur_sec == sec and "=" in stripped
                and not stripped.startswith("#")):
            lhs = stripped.split("=", 1)[0].strip().upper()
            if lhs == key:
                out_lines.append(f"{key:<8} = {new_ver:<6} {new_date}\n")
                replaced = True
                continue
        out_lines.append(raw_line)

    if not replaced:
        raise RuntimeError(f"Failed to locate [{sec}] {key} in {path}")

    with open(path, "wb") as fp:
        fp.write("".join(out_lines).encode("ascii"))
    return entry["version"], new_ver, new_date


def print_table(reg):
    """Prints formatted 80-column registry tables for [cpm] and [linux]."""
    for sec in VALID_SECTIONS:
        title = "CP/M (.PRL/.OVL)" if sec == "cpm" else "Linux (.so)"
        print(f"=== Plugin Versions: {title} ({len(reg[sec])}) ===")
        print("+----------+----------+------------+")
        print("| Plugin   | Version  | Date       |")
        print("+----------+----------+------------+")
        for name in sorted(reg[sec].keys()):
            e = reg[sec][name]
            print(f"| {name:<8} | {e['version']:<8} | {e['date']:<10} |")
        print("+----------+----------+------------+")


def main():
    parser = argparse.ArgumentParser(
        description="SE Plugin Version Registry validator and generator."
    )
    parser.add_argument(
        "-r", "--registry", default=DEFAULT_REGISTRY,
        help="Path to VERSIONS.TXT registry"
    )
    parser.add_argument(
        "--list", action="store_true",
        help="Print formatted tables of registered plugin versions"
    )
    parser.add_argument(
        "--check", action="store_true",
        help="Validate registry syntax and completeness"
    )
    parser.add_argument(
        "--gen-headers", action="store_true",
        help="Generate plugins/plugin_versions.h and .inc"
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
        "--bump", nargs=3, metavar=("SECTION", "PLUGIN", "PART"),
        help="Bump version: <cpm|linux> <PLUGIN> <major|minor|patch>"
    )
    parser.add_argument(
        "--date", default=None,
        help="Explicit YYYY-MM-DD date for --bump (default: today)"
    )

    args = parser.parse_args()

    if args.bump:
        sec, plugin, part = args.bump
        old_v, new_v, new_d = bump_version(
            sec, plugin, part, path=args.registry, date_str=args.date
        )
        print(f"[+] Bumped [{sec}] {plugin.upper()}: "
              f"{old_v} -> {new_v} ({new_d})")
        return 0

    reg, errors = check_registry(args.registry)
    if args.check:
        if errors:
            for err in errors:
                print(f"[-] {err}", file=sys.stderr)
            return 1
        print(f"[+] Registry check PASSED: {len(reg['cpm'])} [cpm] and "
              f"{len(reg['linux'])} [linux] plugins verified.")

    if args.gen_headers:
        c_p = generate_c_header(reg, out_path=args.c_header)
        a_p = generate_asm_inc(reg, out_path=args.asm_inc)
        print(f"[+] Generated {c_p}")
        print(f"[+] Generated {a_p}")

    if args.list or not (args.check or args.gen_headers):
        print_table(reg)

    return 0


if __name__ == "__main__":
    sys.exit(main())
