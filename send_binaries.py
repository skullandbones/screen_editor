#!/usr/bin/env python3
"""
send_binaries.py - Automated Serial Binary & Plugin Uploader for RomWBW CP/M 2.2
Specifically designed for SC131 / RC2014 systems communicating over serial UART.

Strategy:
  0. Optional Pre-Transfer Console Operations:
     - (--exit-se): Exit running SE.COM session via multiple ESCs then 'Q'
     - (--boot): At SC131 power-up, start CP/M 2.2 (option 2) and execute
       'SUBMIT SE.SUB' on A: drive to assign and cd to target drive (J:)
  1. Ping CP/M console with CR / drive switch command to confirm prompt is at J:
  2. For each binary (including SE.COM, SEC.COM, and plugins/*.{OVL,PRL}):
     - Send command: A:XM R <FILENAME>
     - Consume the command echo and XM.COM banner text for 3 seconds
     - Start Python XMODEM-1K transfer over serial with hardware flow control
     - Wait for CP/M to return to the J: prompt before initiating next file
"""

import os
import sys
import time
import argparse
import glob
import re
import tempfile
import zlib

# Auto re-exec with virtual environment python if available and not already
# in venv
script_dir = os.path.dirname(os.path.abspath(__file__))
venv_python = os.path.join(script_dir, ".venv", "bin", "python3")
if (__name__ == "__main__" and os.path.isfile(venv_python) and
        sys.prefix == sys.base_prefix):
    os.execv(venv_python, [venv_python] + sys.argv)


# CP/M 8:3 naming pattern:
# - Base name: 1 to 8 uppercase characters (A-Z, 0-9, and allowed symbols)
# - Optional extension: dot followed by 1 to 3 uppercase characters
CPM_83_PATTERN = re.compile(
    r"^[A-Z0-9_$#@!%&'()~^-]{1,8}(\.[A-Z0-9_$#@!%&'()~^-]{1,3})?$"
)


def is_cpm_83_compliant(filepath_or_name):
    """
    Validates if a filename complies with CP/M 8:3 naming conventions:
      - Strictly uppercase (no lowercase characters allowed)
      - Base filename: 1 to 8 characters
      - Optional extension: 1 to 3 characters
      - Valid characters: uppercase letters, digits, legal CP/M symbols
      - No spaces, wildcards (*, ?), control characters, or invalid delimiters
    """
    basename = os.path.basename(filepath_or_name)
    if not basename:
        return False
    if any(c.islower() for c in basename):
        return False
    return bool(CPM_83_PATTERN.match(basename))


CPM_DRIVE_SPEC_RE = re.compile(r"^([A-P])(?:([0-9]|1[0-5]))?:?$")


def parse_target_drive(drive_spec, user_override=None, default_user=0):
    """
    Parses a CP/M drive/user specification such as 'J:', 'J', or 'J1:'.
    Returns (normalized_drive, user_area) where normalized_drive is e.g. 'J:'
    and user_area is an int in 0..15.
    Precedence: explicit user_override > embedded user in drive_spec > default.
    """
    spec = (drive_spec or "").strip().upper()
    m = CPM_DRIVE_SPEC_RE.match(spec)
    if not m:
        raise ValueError(
            f"Invalid CP/M target drive specification: {drive_spec!r} "
            "(expected A:..P: or A0:..P15:)"
        )
    drv = f"{m.group(1)}:"
    embedded_user = int(m.group(2)) if m.group(2) is not None else None
    if user_override is not None:
        user_area = int(user_override)
    elif embedded_user is not None:
        user_area = embedded_user
    else:
        user_area = int(default_user)

    if not (0 <= user_area <= 15):
        raise ValueError(
            f"Invalid CP/M user area: {user_area} (must be 0..15)"
        )
    return drv, user_area


def format_cpm_dest(target_drive, user_area=0):
    """Formats CP/M drive/user destination (e.g. 'J:' or 'J1:')."""
    drv = target_drive.upper().rstrip(":")
    if user_area > 0:
        return f"{drv}{user_area}:"
    return f"{drv}:"


try:
    import serial
except ImportError:
    serial = None

try:
    from xmodem import XMODEM
except ImportError:
    XMODEM = None


def progress_callback(total_packets, success_count, error_count):
    """Live XMODEM-1K progress display."""
    kb_sent = success_count  # 1K packets = 1 KB per packet
    sys.stdout.write(
        f"\r    -> {kb_sent} KB sent (packets: {success_count}, "
        f"errors: {error_count})"
    )
    sys.stdout.flush()


# Binaries targeting non-RomWBW platforms (e.g. ZX Spectrum Next CP/M)
EXCLUDED_BINARIES = {"SE_NEXT.COM", "HELPNEXT.OVL", "NEXTFS.PRL"}

# Config files that must not be blindly overwritten during batch transfers
EXCLUDED_ALL_FILES = EXCLUDED_BINARIES | {"PLUGIN.CFG"}

# Curated CP/M Z80 assembly examples (CRLF-staged when transferred)
ASM_EXAMPLE_FILES = ("HELLO.ASM",)

# SECZ80 native C toolchain artifacts: excluded from default SE transfers and
# transferred exclusively when --secz80-only (or --all) is specified.
SECZ80_COM_FILES = (
    "SECZ80.COM", "SEZCPP.COM", "SEZP1.COM", "SEZCG.COM",
    "SEZOPT.COM", "SEZAS.COM", "SEZLD.COM", "SEZAR.COM",
)
# Superseded monolithic Pass 1 binary: excluded from default & --secz80-only
SECZ80_LEGACY_COM_FILES = ("SEZCC1.COM",)
SECZ80_PLUGIN_FILES = ("SECZ80.PRL",)
SECZ80_LIB_FILES = ("CRT0.OBJ", "CRT0_PRL.OBJ", "LIBC.LIB", "LIBFLOAT.LIB")
SECZ80_DOC_FILES = ("SEZGUIDE.TXT",)
SECZ80_EXAMPLE_FILES = ("C89TEST.C",)
SECZ80_EXCLUDED_DEFAULT = (
    set(SECZ80_COM_FILES)
    | set(SECZ80_LEGACY_COM_FILES)
    | set(SECZ80_PLUGIN_FILES)
    | set(SECZ80_LIB_FILES)
    | set(SECZ80_DOC_FILES)
    | set(SECZ80_EXAMPLE_FILES)
)


_STAGED_ORIGINS = {}


class NamespaceClashError(ValueError):
    """Raised when distinct source files map to the same CP/M 8.3 name."""


def _canonical_origin(path):
    """Returns canonical realpath of a file or its pre-staged source origin."""
    abs_p = os.path.abspath(path)
    return os.path.realpath(_STAGED_ORIGINS.get(abs_p, abs_p))


def _files_identical(path_a, path_b):
    """Returns True if two existing files have identical byte contents."""
    try:
        if os.path.getsize(path_a) != os.path.getsize(path_b):
            return False
        with open(path_a, "rb") as fa, open(path_b, "rb") as fb:
            return fa.read() == fb.read()
    except OSError:
        return False


def _format_clash_error(clashes):
    """Formats a human-readable error listing all clashing CP/M filenames."""
    lines = ["CP/M filename namespace clash detected:"]
    for key in sorted(clashes.keys()):
        lines.append(f"  {key}:")
        for orig in clashes[key]:
            lines.append(f"    - {orig}")
    return "\n".join(lines)


def _record_unique(mapping, key, path, clashes, origin=None):
    """Registers key -> (path, origin); records clash on distinct origin."""
    upper_key = key.upper()
    new_orig = _canonical_origin(origin or path)
    if upper_key in mapping:
        _, old_orig = mapping[upper_key]
        if old_orig != new_orig:
            bucket = clashes.setdefault(upper_key, [old_orig])
            if new_orig not in bucket:
                bucket.append(new_orig)
        return False
    mapping[upper_key] = (path, new_orig)
    return True


def check_namespace_clashes(paths):
    """
    Checks a list of transfer paths for case-insensitive CP/M 8.3 basename
    collisions originating from distinct files. Raises NamespaceClashError if
    any clash is detected.
    """
    seen = {}
    clashes = {}
    for path in paths:
        _record_unique(seen, os.path.basename(path), path, clashes)
    if clashes:
        raise NamespaceClashError(_format_clash_error(clashes))


def _resolve_git_com(base_dir):
    """Returns absolute path to GIT.COM under base_dir if built, else None."""
    cand = os.path.abspath(os.path.join(base_dir, "GIT.COM"))
    if os.path.isfile(cand) and is_cpm_83_compliant(cand):
        return cand
    return None


def _resolve_crc32_com(base_dir):
    """Returns absolute path to CRC32.COM under base_dir if built."""
    cand = os.path.abspath(os.path.join(base_dir, "CRC32.COM"))
    if os.path.isfile(cand) and is_cpm_83_compliant(cand):
        return cand
    return None


def _pad_payload(raw, block_size, pad_byte):
    """Pads non-empty payload up to a multiple of block_size with pad_byte."""
    if not raw:
        return b""
    rem = len(raw) % block_size
    if rem == 0:
        return raw
    return raw + bytes([pad_byte]) * (block_size - rem)


def compute_host_cpm_crcs(filepath):
    """
    Computes the set of valid (records_128, crc32_u32) tuples a CP/M 2.2
    copy of filepath can produce after XMODEM-1K (1024 B, 0x1A-padded) or
    128-byte sector placement (0x1A-padded or 0x00-padded).
    """
    with open(filepath, "rb") as fp:
        raw = fp.read()
    if not raw:
        return {(0, 0)}
    cands = set()
    for blk, pad in ((1024, 0x1A), (128, 0x1A), (128, 0x00)):
        padded = _pad_payload(raw, blk, pad)
        crc = zlib.crc32(padded) & 0xFFFFFFFF
        cands.add((len(padded) // 128, crc))
    return cands


CRC32_LINE_RE = re.compile(
    r"^([A-Z0-9_$#@!%&'()~^-]{1,8}(?:\.[A-Z0-9_$#@!%&'()~^-]{1,3})?)"
    r"\s+(\d+)\s+([0-9A-F]{8})$"
)
CRC32_END_RE = re.compile(
    r"^CRC32_END\s+(\d+)(?:\s+([A-P])(\d{1,2}):)?$"
)


def parse_crc32_output_du(raw_text):
    """
    Parses console output from CRC32.COM.
    Returns (completed, crc_map, reported_du) where completed is True iff the
    'CRC32_END <N> [DU:]' sentinel was observed, crc_map maps uppercase
    filename -> (records_128, crc32_u32), and reported_du is e.g. 'J0:' or
    'J1:' when reported by BDOS 25/32 (else None).
    """
    completed = False
    crc_map = {}
    reported_du = None
    for line in raw_text.replace("\r", "\n").splitlines():
        s = line.strip()
        if not s:
            continue
        me = CRC32_END_RE.match(s)
        if me:
            completed = True
            if me.group(2) is not None and me.group(3) is not None:
                reported_du = f"{me.group(2)}{int(me.group(3))}:"
            continue
        m = CRC32_LINE_RE.match(s)
        if m:
            crc_map[m.group(1).upper()] = (int(m.group(2)), int(m.group(3), 16))
    return completed, crc_map, reported_du


def parse_crc32_output(raw_text):
    """
    Parses console output from CRC32.COM.
    Returns (completed, crc_map) for compatibility with callers that do not
    inspect reported_du.
    """
    completed, crc_map, _ = parse_crc32_output_du(raw_text)
    return completed, crc_map


def build_crc32_commands(filenames, max_len=110):
    """
    Packs filenames into minimal CP/M CCP-safe 'CRC32 <f1> <f2> ...' commands
    (each <= max_len chars) so CRC32.COM hashes only candidate files and
    skips unrelated files on the CP/M drive.
    """
    upper = [f.upper() for f in filenames]
    if not upper:
        return ["CRC32"]
    cmds = []
    cur = "CRC32"
    for name in upper:
        cand = f"{cur} {name}"
        if len(cand) > max_len and cur != "CRC32":
            cmds.append(cur)
            cur = f"CRC32 {name}"
        else:
            cur = cand
    cmds.append(cur)
    return cmds


def select_changed_files(files, cpm_crcs):
    """
    Partitions host file list into (to_send, skipped) using CP/M CRC32 map.
    to_send items are (filepath, reason) with reason in ('missing', 'changed').
    skipped items are (filepath, 'unchanged').
    """
    to_send = []
    skipped = []
    for filepath in files:
        fname = os.path.basename(filepath).upper()
        cpm_entry = cpm_crcs.get(fname)
        if cpm_entry is None:
            to_send.append((filepath, "missing"))
        else:
            host_cands = compute_host_cpm_crcs(filepath)
            if cpm_entry in host_cands:
                skipped.append((filepath, "unchanged"))
            else:
                to_send.append((filepath, "changed"))
    return to_send, skipped


def _stage_crlf_file(src_path, out_dir, upper_name):
    """Normalizes a text source file to CP/M CRLF endings in out_dir."""
    with open(src_path, "rb") as fp:
        raw = fp.read()
    norm = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    crlf = norm.replace(b"\n", b"\r\n")
    dst_path = os.path.abspath(os.path.join(out_dir, upper_name))
    with open(dst_path, "wb") as fp:
        fp.write(crlf)
    _STAGED_ORIGINS[dst_path] = _canonical_origin(src_path)
    return dst_path


def stage_secz80_headers(base_dir):
    """
    Stages SECZ80 C headers from tools/secz80/include/*.h into a temp directory
    using uppercase CP/M 8:3 filenames (matching cz80_bio build_fcb truncation,
    e.g. STDIO.H, SE_PLUGI.H) with native CRLF endings.
    """
    inc_dir = os.path.join(base_dir, "tools", "secz80", "include")
    if not os.path.isdir(inc_dir):
        return []
    out_dir = os.path.join(tempfile.gettempdir(), "se_send_secz80_hdrs")
    os.makedirs(out_dir, exist_ok=True)
    raw_map = {}
    clashes = {}
    for fname in sorted(os.listdir(inc_dir)):
        if not fname.lower().endswith(".h"):
            continue
        stem, ext = os.path.splitext(fname.upper())
        upper_name = f"{stem[:8]}{ext[:4]}"
        if not is_cpm_83_compliant(upper_name):
            continue
        src_path = os.path.join(inc_dir, fname)
        if not os.path.isfile(src_path):
            continue
        _record_unique(raw_map, upper_name, src_path, clashes)
    if clashes:
        raise NamespaceClashError(_format_clash_error(clashes))
    return [
        _stage_crlf_file(raw_map[k][0], out_dir, k)
        for k in sorted(raw_map.keys())
    ]


def stage_secz80_examples(base_dir):
    """
    Stages SECZ80 validation examples (e.g. examples/C89TEST.C) into a temp
    directory with native CP/M CRLF line endings while keeping LF in git.
    """
    ex_dir = os.path.join(base_dir, "examples")
    if not os.path.isdir(ex_dir):
        return []
    out_dir = os.path.join(tempfile.gettempdir(), "se_send_secz80_examples")
    os.makedirs(out_dir, exist_ok=True)
    staged = []
    for fname in SECZ80_EXAMPLE_FILES:
        if not is_cpm_83_compliant(fname):
            continue
        src_path = os.path.join(ex_dir, fname)
        if not os.path.isfile(src_path):
            continue
        staged.append(_stage_crlf_file(src_path, out_dir, fname))
    return staged


def discover_c_test_files(base_dir):
    """
    Discovers and stages CP/M C test/example source files for --c-tests:
      - examples/C89TEST.C (C89 & argc/argv validation sample)
      - examples/c/*.C (curated algorithmic CP/M C programs)
      - examples/c/CEXGUIDE.TXT (CP/M SECZ80 build guide)
      - GIT.COM (always included for cross-user-area file retrieval)
    Text files are staged with CP/M CRLF endings into a temp directory while
    source .C files remain Unix LF in git; GIT.COM is transferred verbatim.
    """
    out_dir = os.path.join(tempfile.gettempdir(), "se_send_c_tests")
    os.makedirs(out_dir, exist_ok=True)
    raw_map = {}
    clashes = {}

    for ex_path in stage_secz80_examples(base_dir):
        bname = os.path.basename(ex_path)
        _record_unique(raw_map, bname, ex_path, clashes)

    c_dir = os.path.join(base_dir, "examples", "c")
    if os.path.isdir(c_dir):
        for fname in sorted(os.listdir(c_dir)):
            if not fname.lower().endswith((".c", ".txt")):
                continue
            upper_name = fname.upper()
            if not is_cpm_83_compliant(upper_name):
                continue
            src_path = os.path.join(c_dir, fname)
            if not os.path.isfile(src_path):
                continue
            _record_unique(raw_map, upper_name, src_path, clashes)

    git_com = _resolve_git_com(base_dir)
    if git_com:
        _record_unique(raw_map, "GIT.COM", git_com, clashes)

    if clashes:
        raise NamespaceClashError(_format_clash_error(clashes))

    result = []
    for k in sorted(raw_map.keys()):
        src_p = raw_map[k][0]
        if k == "GIT.COM":
            result.append(src_p)
        else:
            result.append(_stage_crlf_file(src_p, out_dir, k))
    return result


def discover_secz80_files(base_dir):
    """
    Discovers all SECZ80 C toolchain files for --secz80-only transfer:
      - Standalone .COM passes (SECZ80.COM, SEZ*.COM)
      - GIT.COM (always included for cross-user-area file retrieval)
      - In-editor Far RAM plugin (plugins/SECZ80.PRL)
      - Runtime startup & archives (CRT0.OBJ, CRT0_PRL.OBJ, LIBC.LIB,
        LIBFLOAT.LIB)
      - Uppercase CRLF headers (STDIO.H, STRING.H, ...)
      - CP/M user guide (docs/SEZGUIDE.TXT)
      - C89 & argc/argv validation sample (examples/C89TEST.C, CRLF-staged)
    """
    found_files = {}
    clashes = {}

    for com_name in SECZ80_COM_FILES:
        cand = os.path.abspath(os.path.join(base_dir, com_name))
        if os.path.isfile(cand) and is_cpm_83_compliant(cand):
            _record_unique(found_files, com_name, cand, clashes)

    git_com = _resolve_git_com(base_dir)
    if git_com:
        _record_unique(found_files, "GIT.COM", git_com, clashes)

    for prl_name in SECZ80_PLUGIN_FILES:
        cand = os.path.abspath(os.path.join(base_dir, "plugins", prl_name))
        if os.path.isfile(cand) and is_cpm_83_compliant(cand):
            _record_unique(found_files, prl_name, cand, clashes)

    for lib_name in SECZ80_LIB_FILES:
        cand = os.path.abspath(
            os.path.join(base_dir, "tools", "secz80", "lib", lib_name)
        )
        if os.path.isfile(cand) and is_cpm_83_compliant(cand):
            _record_unique(found_files, lib_name, cand, clashes)

    for hdr_path in stage_secz80_headers(base_dir):
        _record_unique(
            found_files, os.path.basename(hdr_path), hdr_path, clashes
        )

    for ex_path in stage_secz80_examples(base_dir):
        _record_unique(
            found_files, os.path.basename(ex_path), ex_path, clashes
        )

    for doc_name in SECZ80_DOC_FILES:
        cand = os.path.abspath(os.path.join(base_dir, "docs", doc_name))
        if os.path.isfile(cand) and is_cpm_83_compliant(cand):
            _record_unique(found_files, doc_name, cand, clashes)

    if clashes:
        raise NamespaceClashError(_format_clash_error(clashes))
    return [found_files[k][0] for k in sorted(found_files.keys())]


def stage_diff_test_files(base_dir):
    """
    Returns the repository-tracked 50-line variable-length (0..100 chars)
    diff test files (examples/VAR50A.TXT and examples/VAR50B.TXT), stored
    natively with CP/M CRLF endings.
    """
    paths = []
    for name in ("VAR50A.TXT", "VAR50B.TXT"):
        cand = os.path.abspath(os.path.join(base_dir, "examples", name))
        if os.path.isfile(cand) and is_cpm_83_compliant(cand):
            paths.append(cand)
    return paths


def stage_asm_examples(base_dir):
    """
    Stages CP/M Z80 assembly examples (e.g. examples/HELLO.ASM) into a temp
    directory with native CP/M CRLF line endings while keeping LF in git.
    """
    ex_dir = os.path.join(base_dir, "examples")
    if not os.path.isdir(ex_dir):
        return []
    out_dir = os.path.join(tempfile.gettempdir(), "se_send_asm_examples")
    os.makedirs(out_dir, exist_ok=True)
    staged = []
    for fname in ASM_EXAMPLE_FILES:
        if not is_cpm_83_compliant(fname):
            continue
        src_path = os.path.join(ex_dir, fname)
        if not os.path.isfile(src_path):
            continue
        staged.append(_stage_crlf_file(src_path, out_dir, fname))
    return staged


def discover_all_cpm_files(base_dir):
    """
    Discovers all CP/M-80 relevant files for --all transfer to a single
    destination drive/user:
      - Default SE binaries, CP/M-80 plugins, VAR50A/B.TXT, and guides
      - SECZ80 toolchain (.COM passes, SECZ80.PRL, libs, CRLF headers, guide)
      - Curated CP/M C test/example programs & CEXGUIDE.TXT (CRLF-staged)
      - Z80 assembly example (examples/HELLO.ASM, CRLF-staged)
    Excludes ZX Spectrum Next binaries (SE_NEXT.COM, HELPNEXT.OVL, NEXTFS.PRL)
    and PLUGIN.CFG. Raises NamespaceClashError on filename collisions across
    distinct source files.
    """
    combined = {}
    clashes = {}
    sources = (
        discover_binaries(base_dir, com_only=False),
        discover_secz80_files(base_dir),
        discover_c_test_files(base_dir),
        stage_asm_examples(base_dir),
    )
    for group in sources:
        for path in group:
            bname = os.path.basename(path)
            if bname.upper() in EXCLUDED_ALL_FILES:
                continue
            if not is_cpm_83_compliant(bname):
                continue
            _record_unique(combined, bname, path, clashes)
    if clashes:
        raise NamespaceClashError(_format_clash_error(clashes))
    return [combined[k][0] for k in sorted(combined.keys())]


def discover_binaries(base_dir, com_only=False, secz80_only=False,
                      c_tests_only=False, all_cpm=False):
    """
    Discovers CP/M 8:3 files across the repository.
      - all_cpm=True     : Union of default CP/M-80 files, SECZ80 toolchain,
        C test/example programs, and HELLO.ASM (excludes ZX Next files and
        PLUGIN.CFG).
      - c_tests_only=True: ONLY CP/M C test/example programs, CEXGUIDE.TXT,
        and GIT.COM (examples/C89TEST.C + examples/c/*.C + CEXGUIDE.TXT,
        CRLF-staged, plus GIT.COM).
      - secz80_only=True : ONLY SECZ80 toolchain files (.COM, SECZ80.PRL,
        CRT0.OBJ, CRT0_PRL.OBJ, LIBC.LIB, LIBFLOAT.LIB, staged headers,
        SEZGUIDE.TXT, and GIT.COM).
      - Default (False)  : SE.COM, SEC.COM, GIT.COM, non-SECZ80 CP/M-80
        plugins (.OVL/.PRL), VAR50A/B.TXT, GITGUIDE.TXT, and DBGGUIDE.TXT
        (excludes SECZ80 and ZX Next files).
      - com_only=True    : Non-SECZ80 *.COM binaries only.
    """
    if all_cpm:
        return discover_all_cpm_files(base_dir)
    if c_tests_only:
        return discover_c_test_files(base_dir)
    if secz80_only:
        return discover_secz80_files(base_dir)

    # Scan ONLY known top-level build output directories (non-recursive) so
    # untracked local directories (e.g. CPM_REPOS/, disks/, scratch/) and
    # build intermediate subdirectories (e.g. plugins/fat/) are never scanned.
    scan_dirs = [(base_dir, {".COM"})]
    if not com_only:
        scan_dirs.append(
            (os.path.join(base_dir, "plugins"), {".OVL", ".PRL"})
        )

    found_files = {}  # uppercase basename -> (filepath, origin)
    clashes = {}

    for scan_dir, target_exts in scan_dirs:
        if not os.path.isdir(scan_dir):
            continue
        for fname in sorted(os.listdir(scan_dir)):
            full_path = os.path.abspath(os.path.join(scan_dir, fname))
            if not os.path.isfile(full_path):
                continue
            upper_name = fname.upper()
            if (upper_name in EXCLUDED_BINARIES or
                    upper_name in SECZ80_EXCLUDED_DEFAULT):
                continue
            _, ext = os.path.splitext(fname)
            # Only consider uppercase target extensions (case-sensitive)
            if ext not in target_exts:
                continue
            # Must be strictly compliant with CP/M 8:3 naming conventions
            if not is_cpm_83_compliant(fname):
                continue
            _record_unique(found_files, upper_name, full_path, clashes)

    if not com_only:
        for test_path in stage_diff_test_files(base_dir):
            _record_unique(
                found_files, os.path.basename(test_path), test_path, clashes
            )
        for doc_name in ("GITGUIDE.TXT", "DBGGUIDE.TXT"):
            doc_path = os.path.abspath(
                os.path.join(base_dir, "docs", doc_name)
            )
            if os.path.isfile(doc_path) and is_cpm_83_compliant(doc_path):
                _record_unique(found_files, doc_name, doc_path, clashes)

    if clashes:
        raise NamespaceClashError(_format_clash_error(clashes))

    # Return sorted by filename for deterministic transfer order
    return [found_files[k][0] for k in sorted(found_files.keys())]


def exit_running_se(ser, timeout=3.0):
    """
    Step 0 Strategy (Optional):
    Exits a running SE.COM session before file transfer by sending
    multiple standalone ESC key presses followed by 'Q'.
    """
    print("[*] [Exit-SE] Sending multiple ESC keys followed by 'Q' to exit "
          "running SE.COM...")
    ser.reset_input_buffer()
    # Send multiple ESCs with debounce delay to dismiss modals and unwind
    # to splash screen
    for _ in range(3):
        ser.write(b"\x1b")
        time.sleep(0.25)
    time.sleep(0.2)
    ser.write(b"Q\r")

    t0 = time.time()
    buf = b""
    while time.time() - t0 < timeout:
        if ser.in_waiting:
            chunk = ser.read(ser.in_waiting)
            buf += chunk
            if b"Exiting" in buf or b"Returned to CP/M" in buf or b">" in buf:
                time.sleep(0.2)
                if ser.in_waiting:
                    buf += ser.read(ser.in_waiting)
                break
        time.sleep(0.05)

    decoded = buf.decode("ascii", errors="replace").strip()
    if "Exiting" in decoded or "Returned to CP/M" in decoded:
        for line in decoded.splitlines():
            if "Exiting" in line or "Returned to CP/M" in line:
                print(f"[+] [Exit-SE] {line.strip()}")
    else:
        print("[+] [Exit-SE] Sent ESC and Q sequence to exit editor.")
    ser.reset_input_buffer()
    time.sleep(0.3)
    return True


def boot_sc131_cpm(ser, target_drive="J:", timeout=30.0):
    """
    Step 0 Strategy for SC131 at power-up / reset (Optional):
    1. Wait for RomWBW bootloader prompt (e.g. 'Boot [H=Help]:').
    2. Send '2' to boot CP/M 2.2.
    3. Wait for CP/M boot messages and prompt.
    4. Switch to Drive A: ('A:\r') and verify prompt ('A>').
    5. Execute 'SUBMIT SE.SUB' on A: drive to assign and cd to target_drive.
    6. Confirm active prompt is at target_drive (e.g. 'J>').
    """
    drv = target_drive.upper().rstrip(":")
    expected_prompt = f"{drv}>".encode("ascii")

    print("[*] [Boot] Waiting for SC131 RomWBW boot prompt at power-up...")
    ser.reset_input_buffer()
    ser.reset_output_buffer()

    # Step 1: Detect RomWBW bootloader prompt
    t0 = time.time()
    boot_detected = False
    buf = b""
    last_poke = time.time()

    while time.time() - t0 < timeout:
        if ser.in_waiting:
            chunk = ser.read(ser.in_waiting)
            buf += chunk
            if b"Boot [" in buf or b"Boot [H=Help]:" in buf:
                boot_detected = True
                break
        else:
            # If nothing seen after 2 seconds, send CR in case prompt is waiting
            if time.time() - last_poke > 2.0:
                ser.write(b"\r")
                last_poke = time.time()
            time.sleep(0.1)

    if not boot_detected:
        print("[-] [Boot] Error: RomWBW bootloader prompt not detected within "
              f"{timeout:.1f}s.")
        print("    Tip: Ensure SC131 is powered on or press the reset button.")
        return False

    print("[+] [Boot] RomWBW bootloader prompt detected.")
    time.sleep(0.3)

    # Step 2: Send '2' to boot CP/M 2.2
    print("[*] [Boot] Starting CP/M 2.2 (sending '2')...")
    ser.reset_input_buffer()
    ser.write(b"2\r")

    # Step 3: Wait for CP/M 2.2 boot prompt
    t0 = time.time()
    cpm_booted = False
    buf = b""
    while time.time() - t0 < 15.0:
        if ser.in_waiting:
            chunk = ser.read(ser.in_waiting)
            buf += chunk
            # Check for drive prompt like A>, B>, C>, J>
            if re.search(rb"[A-P]>", buf):
                cpm_booted = True
                break
        time.sleep(0.05)

    if not cpm_booted:
        print("[-] [Boot] Error: CP/M 2.2 prompt not detected after "
              "boot selection.")
        return False

    print("[+] [Boot] CP/M 2.2 boot prompt reached.")
    time.sleep(0.3)

    # Step 4: Switch to Drive A:
    print("[*] [Boot] Ensuring Drive A: is active...")
    ser.reset_input_buffer()
    ser.write(b"A:\r")
    t0 = time.time()
    on_a = False
    buf = b""
    while time.time() - t0 < 5.0:
        if ser.in_waiting:
            buf += ser.read(ser.in_waiting)
            if b"A>" in buf:
                on_a = True
                break
        time.sleep(0.05)

    if not on_a:
        print("[-] [Boot] Warning: Drive A> prompt unconfirmed, continuing...")
    else:
        print("[+] [Boot] Drive A: active.")

    # Step 5: Execute SUBMIT SE.SUB on A:
    print(f"[*] [Boot] Executing 'SUBMIT SE.SUB' on A: drive to assign and cd "
          f"to {drv}:...")
    ser.reset_input_buffer()
    ser.write(b"SUBMIT SE.SUB\r")

    # Step 6: Wait for target drive prompt (e.g. J>)
    t0 = time.time()
    buf = b""
    submit_done = False
    while time.time() - t0 < 25.0:
        if ser.in_waiting:
            chunk = ser.read(ser.in_waiting)
            buf += chunk
            if expected_prompt in buf:
                time.sleep(0.1)
                if ser.in_waiting:
                    buf += ser.read(ser.in_waiting)
                submit_done = True
                break
        time.sleep(0.05)

    if not submit_done:
        print(f"[-] [Boot] Error: Did not reach {drv}> prompt after "
              "SUBMIT SE.SUB.")
        if buf:
            out_str = buf.decode("ascii", errors="replace").strip()
            print(f"    Console output: {repr(out_str[-200:])}")
        return False

    print(f"[+] [Boot] SUBMIT SE.SUB completed! Drive {drv}: active.")
    ser.reset_input_buffer()
    return True


def ping_cpm_drive(ser, target_drive="J:", max_retries=3, timeout=3.0):
    """
    Step 1 Strategy:
    Pings the CP/M console with carriage returns, commands it to switch
    to the target drive, and confirms that the prompt (e.g. 'J>') is active.
    """
    drv = target_drive.upper().rstrip(":")
    prompt_re = _cpm_prompt_re(target_drive)

    print(f"[*] [Step 1] Pinging CP/M console to confirm prompt at {drv}: "
          "drive...")

    ser.reset_input_buffer()
    ser.reset_output_buffer()

    for attempt in range(1, max_retries + 1):
        # 1. Send CR to wake up CCP and obtain prompt
        ser.write(b"\r\n")
        time.sleep(0.3)

        # 2. Issue drive switch command (e.g. "J:\r")
        ser.write(f"{drv}:\r".encode("ascii"))

        t0 = time.time()
        buf = b""
        while time.time() - t0 < timeout:
            if ser.in_waiting:
                chunk = ser.read(ser.in_waiting)
                buf += chunk
                if prompt_re.search(buf):
                    time.sleep(0.1)
                    if ser.in_waiting:
                        buf += ser.read(ser.in_waiting)
                    # Extract last line for confirmation display
                    last_line = buf.decode(
                        "ascii", errors="replace"
                    ).strip().splitlines()[-1]
                    print(f"[+] Ping successful! Confirmed CP/M prompt: "
                          f"'{last_line}' (Drive {drv}: active)")
                    ser.reset_input_buffer()
                    return True
            time.sleep(0.05)

        print(f"[-] Ping attempt {attempt}/{max_retries} timed out waiting "
              f"for '{drv}>'. Retrying...")
        ser.reset_input_buffer()

    print(f"[-] Error: Could not confirm CP/M prompt at {drv}: drive after"
          f" {max_retries} attempts.")
    print("    Tip: Check serial cable, speed (115200 bps), and ensure"
          " SBC is powered on and at CP/M prompt.")
    return False


def consume_xm_banner(ser, duration=3.0):
    """
    Step 2 Strategy:
    Consumes the XM command echo and startup banner text for `duration` seconds
    so that the serial receive buffer is completely free of text before Python
    XMODEM starts.

    Returns (banner_text, pre_captured_handshake_byte)
    """
    print(f"    -> Consuming XM banner text for {duration:.1f} seconds...")
    t_end = time.time() + duration
    raw = bytearray()
    while time.time() < t_end:
        if ser.in_waiting:
            chunk = ser.read(ser.in_waiting)
            raw.extend(chunk)
        time.sleep(0.05)

    handshake = None
    # Check if XM emitted handshake byte ('C' or NAK 0x15) at the very end
    # Note: RomWBW XM may emit 'C' (0x43) followed by 'K' (0x4B) for 1K
    if len(raw) >= 2 and raw[-2] == 0x43 and raw[-1] == 0x4B:  # 'CK'
        handshake = b'C'
        raw = raw[:-2]
    elif len(raw) >= 1 and raw[-1] in (0x43, 0x15):            # 'C' or NAK
        handshake = bytes([raw[-1]])
        raw = raw[:-1]

    banner_text = raw.decode("ascii", errors="replace").strip()
    return banner_text, handshake


def _cpm_prompt_re(target_drive="J:"):
    """Matches standard CP/M 2.2 ('J>') and ZCPR/ZSDOS ('J1>') prompts."""
    drv = target_drive.upper().rstrip(":")
    return re.compile(rf"{re.escape(drv)}([0-9]|1[0-5])?>".encode("ascii"))


def _extract_prompt_user(buf, target_drive="J:"):
    """
    Returns (matched, prompt_user) from the last matching CP/M prompt in buf.
    prompt_user is an int 0..15 if the prompt displays a user area (e.g.
    'J1>' -> 1, 'J0>' -> 0), or None for standard CP/M 2.2 ('J>').
    """
    matches = list(_cpm_prompt_re(target_drive).finditer(buf))
    if not matches:
        return False, None
    last = matches[-1]
    u_bytes = last.group(1)
    if u_bytes is None:
        return True, None
    return True, int(u_bytes.decode("ascii"))


def wait_for_cpm_prompt(ser, target_drive="J:", timeout=5.0):
    """
    Waits for CP/M to return to the command prompt (e.g. 'J>' or 'J1>')
    after XM.COM or a CCP command finishes.
    """
    prompt_re = _cpm_prompt_re(target_drive)
    t0 = time.time()
    buf = b""
    while time.time() - t0 < timeout:
        if ser.in_waiting:
            buf += ser.read(ser.in_waiting)
            if prompt_re.search(buf):
                return True
        time.sleep(0.05)

    # Try poking console with CR if prompt not seen yet
    ser.write(b"\r")
    time.sleep(0.3)
    if ser.in_waiting:
        buf += ser.read(ser.in_waiting)
        if prompt_re.search(buf):
            return True
    return False


def set_cpm_user(ser, user_area, target_drive="J:", timeout=3.0):
    """
    Switches the active CP/M CCP user area (0..15) via 'USER <N>', waits for
    the prompt to return, rejects CCP '?' errors, and verifies that any
    prompt-visible user number (e.g. 'J1>' on ZSDOS/ZCPR) matches user_area.
    """
    ser.reset_input_buffer()
    ser.write(f"USER {user_area}\r".encode("ascii"))
    prompt_re = _cpm_prompt_re(target_drive)
    t0 = time.time()
    buf = bytearray()
    while time.time() - t0 < timeout:
        if ser.in_waiting:
            buf.extend(ser.read(ser.in_waiting))
            if prompt_re.search(buf):
                break
        time.sleep(0.05)
    if not prompt_re.search(buf):
        ser.write(b"\r")
        time.sleep(0.3)
        if ser.in_waiting:
            buf.extend(ser.read(ser.in_waiting))
    ser.reset_input_buffer()

    raw = bytes(buf)
    matched, prompt_user = _extract_prompt_user(raw, target_drive=target_drive)
    if not matched:
        return False
    nl_pos = raw.find(b"\n")
    tail = raw[nl_pos + 1:] if nl_pos >= 0 else raw
    if b"?" in tail:
        return False
    if prompt_user is not None and prompt_user != user_area:
        drv = target_drive.upper().rstrip(":")
        print(f"[-] CP/M prompt reported {drv}{prompt_user}> after "
              f"'USER {user_area}' (expected user {user_area})!")
        return False
    return True


def erase_cpm_file(ser, filename, target_drive="J:", timeout=3.0,
                   user_area=0):
    """
    Erases target file on CP/M target drive/user before XM transfer,
    since RomWBW XM.COM will not overwrite existing files.
    """
    dest = format_cpm_dest(target_drive, user_area)
    print(f"    -> Erasing existing {dest}{filename} if present...")
    ser.reset_input_buffer()
    ser.write(f"ERA {filename}\r".encode("ascii"))
    time.sleep(0.3)
    # Wait for CP/M prompt (handles both deletion and 'NO FILE' responses)
    wait_for_cpm_prompt(ser, target_drive=target_drive, timeout=timeout)
    ser.reset_input_buffer()



def _run_one_crc32_cmd(ser, cmd, target_drive="J:", idle_timeout=30.0,
                       max_timeout=300.0):
    """Runs a single CRC32.COM invocation with activity-based timeout."""
    prompt_re = _cpm_prompt_re(target_drive)
    ser.reset_input_buffer()
    ser.write(f"{cmd}\r".encode("ascii"))

    t_start = time.time()
    t_last = t_start
    buf = bytearray()
    saw_end = False
    while (time.time() - t_start < max_timeout and
           time.time() - t_last < idle_timeout):
        if ser.in_waiting:
            chunk = ser.read(ser.in_waiting)
            buf.extend(chunk)
            t_last = time.time()
            if b"CRC32_END" in buf:
                saw_end = True
            nl_pos = buf.find(b"\n")
            if nl_pos >= 0:
                tail = bytes(buf[nl_pos + 1:])
                if saw_end and prompt_re.search(tail):
                    break
                if b"CRC32?" in tail and prompt_re.search(tail):
                    break
                if (not saw_end and b"?" in tail and prompt_re.search(tail)):
                    break
        time.sleep(0.05)

    text = buf.decode("ascii", errors="replace")
    completed, crc_map = parse_crc32_output(text)
    ser.reset_input_buffer()
    return completed, crc_map, text


def query_cpm_crc32(ser, filenames, target_drive="J:", idle_timeout=30.0,
                    max_timeout=300.0, expected_du=None):
    """
    Invokes CRC32.COM on the active CP/M drive/user for candidate filenames
    (chunked into CCP-safe command lines) and merges all parsed results.
    Stops immediately if any chunk reports a mismatched BDOS drive/user.
    Returns (completed, crc_map, raw_text).
    """
    cmds = build_crc32_commands(filenames)
    merged = {}
    texts = []
    for cmd in cmds:
        ok, part_map, part_text = _run_one_crc32_cmd(
            ser, cmd, target_drive=target_drive,
            idle_timeout=idle_timeout, max_timeout=max_timeout,
        )
        texts.append(part_text)
        if not ok:
            return False, merged, "\n".join(texts)
        _, _, part_du = parse_crc32_output_du(part_text)
        if expected_du and part_du is not None and part_du != expected_du:
            return True, merged, "\n".join(texts)
        merged.update(part_map)
    return True, merged, "\n".join(texts)


def _transfer_single_file(ser, filepath, target_drive="J:", xm_drive="A:",
                          user_area=0, erase=True, active_user_box=None,
                          banner_duration=3.0):
    """
    Transfers one CP/M 8:3 file to target_drive/user_area via A:XM R +
    XMODEM-1K. Returns True on success, False on error.
    """
    if active_user_box is None:
        active_user_box = [0]
    drv = target_drive.upper().rstrip(":")
    dest_label = format_cpm_dest(target_drive, user_area)
    filename = os.path.basename(filepath)

    # 1. Erase destination file on CP/M target drive/user
    #    (RomWBW XM will not overwrite existing files)
    if erase:
        if active_user_box[0] != user_area:
            print(f"    -> Switching to USER {user_area} for ERA...")
            if not set_cpm_user(ser, user_area, target_drive=target_drive):
                print(f"[-] Failed to switch to USER {user_area} for ERA!")
                return False
            active_user_box[0] = user_area
        erase_cpm_file(
            ser, filename, target_drive=target_drive, user_area=user_area
        )
        if user_area > 0:
            print("    -> Restoring USER 0 for A:XM...")
            if not set_cpm_user(ser, 0, target_drive=target_drive):
                print("[-] Failed to restore USER 0 for A:XM!")
                return False
            active_user_box[0] = 0
    elif active_user_box[0] != 0:
        print("    -> Restoring USER 0 for A:XM...")
        if not set_cpm_user(ser, 0, target_drive=target_drive):
            print("[-] Failed to restore USER 0 for A:XM!")
            return False
        active_user_box[0] = 0

    # 2. Send command to start XM receiver
    if user_area > 0:
        xm_target = f"{drv}{user_area}:{filename}"
    else:
        xm_target = filename
    xm_cmd = f"{xm_drive}XM R {xm_target}\r".encode("ascii")
    ser.write(xm_cmd)
    print(f"    -> Sent command: {xm_drive}XM R {xm_target}")

    # 3. Consume XM banner text
    banner_text, pre_handshake = consume_xm_banner(
        ser, duration=banner_duration
    )
    if banner_text:
        for bline in banner_text.splitlines():
            print(f"       | {bline}")

    if "++ File exists" in banner_text or "++ Error" in banner_text:
        print("[-] XM reported error: Destination file could not be "
              "created!")
        return False

    # 4. Setup XMODEM stream handlers
    initial_bytes = [pre_handshake] if pre_handshake else []

    def getc(size, timeout=1):
        if initial_bytes:
            return initial_bytes.pop(0)
        ser.timeout = timeout
        c = ser.read(size) or None
        if c == b'C':
            time.sleep(0.04)
            if ser.in_waiting:
                peek = ser.read(1)
                if peek != b'K':
                    initial_bytes.append(peek)
        return c

    def putc(data, timeout=1):
        ser.timeout = timeout
        return ser.write(data)

    print("    -> Starting Python XMODEM transfer (RTS/CTS, 1K blocks)...")
    modem = XMODEM(getc, putc, mode='xmodem1k')

    with open(filepath, "rb") as fp:
        success = modem.send(
            fp, retry=30, timeout=10, callback=progress_callback
        )

    print("")
    if not success:
        print(f"[-] FAILED to transfer {filename}! Aborting batch.")
        return False

    print(f"[+] {dest_label}{filename} successfully transferred and verified.")

    # 5. Wait for CP/M to return to target drive prompt
    print(f"    -> Waiting for CP/M {target_drive} prompt...")
    if not wait_for_cpm_prompt(ser, target_drive=target_drive, timeout=5.0):
        print(f"[-] Warning: Did not detect {target_drive} prompt "
              f"after {filename}, flushing console...")
        ser.reset_input_buffer()
        ser.write(b"\r\n")
        time.sleep(0.5)
    return True


def send_batch(port="/dev/ttyUSB0", baudrate=115200, target_drive="J:",
               xm_drive="A:", files=None, erase=True,
               boot=False, exit_se=False, user_area=0,
               force=False, crc32_helper=None):
    if not files:
        print("[-] No files specified for transfer.")
        return False

    try:
        check_namespace_clashes(files)
    except NamespaceClashError as exc:
        print(f"[-] {exc}")
        print("[-] Aborting: no files transferred.")
        return False

    if serial is None or XMODEM is None:
        print("[-] Error: 'pyserial' and/or 'xmodem' are not installed.")
        print("    Please run: source .venv/bin/activate && "
              "pip install pyserial xmodem")
        return False

    if not (0 <= user_area <= 15):
        print(f"[-] Invalid CP/M user area: {user_area} (must be 0..15)")
        return False

    for f in files:
        if not os.path.isfile(f):
            print(f"[-] File not found: {f}")
            return False
        bname = os.path.basename(f)
        if not is_cpm_83_compliant(bname):
            print(f"[-] Refusing to XMODEM non-compliant CP/M 8:3 file: "
                  f"{bname}")
            return False

    if crc32_helper is None:
        crc32_helper = _resolve_crc32_com(script_dir)

    drv = target_drive.upper().rstrip(":")
    dest_label = format_cpm_dest(target_drive, user_area)
    mode_desc = (
        "FORCE (send all)"
        if force
        else "CHANGED ONLY (CRC32.COM check; --force to override)"
    )

    print("============================================================")
    print("   SC131 / RomWBW CP/M 2.2 Serial Binary Batch Uploader")
    print("============================================================")
    print(f"[*] Serial Port          : {port}")
    print(f"[*] Serial Speed         : {baudrate} bps")
    print(f"[*] Hardware Flow Control: Full-duplex RTR/CTS (RTS/CTS = True)")
    print(f"[*] Target Destination   : {dest_label} "
          f"(Drive {drv}:, User {user_area})")
    print(f"[*] Transfer Mode        : {mode_desc}")
    print(f"[*] XM Utility Drive     : {xm_drive}")
    print(f"[*] Erase Existing Files : {'YES' if erase else 'NO'}")
    print(f"[*] SC131 Power-Up Boot  : "
          f"{'YES (Option 2 + SUBMIT SE.SUB)' if boot else 'NO'}")
    print(f"[*] Exit Running SE.COM  : "
          f"{'YES (ESC*3 + Q)' if exit_se else 'NO'}")
    print(f"[*] Candidate Files      : {len(files)}")
    print("------------------------------------------------------------")
    for idx, f in enumerate(files, 1):
        size = os.path.getsize(f)
        print(f"  {idx:2d}. {os.path.basename(f):<16} ({size:>6d} bytes) [{f}]")
    print("============================================================\n")

    try:
        ser = serial.Serial(
            port=port,
            baudrate=baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=1.0,
            rtscts=True,        # Hardware Flow Control (RTS/CTS)
            dsrdtr=False,
            xonxoff=False
        )
        ser.rts = True
        ser.dtr = True
    except serial.SerialException as e:
        print(f"[-] Failed to open serial port {port}: {e}")
        print("    Tip: Ensure Minicom or other serial terminal app is closed.")
        return False

    time.sleep(0.5)

    active_user_box = [None]
    expected_du = f"{drv}{user_area}:"
    sent_files = []
    skipped_files = []
    helper_uploaded = False
    try:
        # Optional Step 0a: Exit running SE.COM session if requested
        if exit_se:
            exit_running_se(ser)

        # Optional Step 0b: Boot SC131 CP/M 2.2 and run SUBMIT SE.SUB
        if boot:
            if not boot_sc131_cpm(ser, target_drive=target_drive):
                return False

        # Step 1: Ping console and verify target drive prompt
        if not ping_cpm_drive(ser, target_drive=target_drive):
            return False

        # Step 1a: Always explicitly select and verify target CP/M user area
        # (including USER 0 when targeting J0: so a console left on J1: never
        # scans, erases, or writes into the wrong user area).
        print(f"[*] Confirming CP/M user area {expected_du} "
              f"(USER {user_area})...")
        if not set_cpm_user(ser, user_area, target_drive=target_drive):
            print(f"[-] Error: Could not confirm CP/M user area "
                  f"{expected_du}. Aborting: no files transferred.")
            return False
        active_user_box[0] = user_area

        start_time = time.time()
        total_bytes_sent = 0

        # Step 1b: Query CP/M CRC32 values unless --force is specified
        if force:
            to_send = [(f, "forced") for f in files]
            skipped_files = []
        else:
            cand_names = [os.path.basename(f).upper() for f in files]
            print(f"[*] Scanning {dest_label} with CRC32.COM...")
            completed, cpm_crcs, crc_text = query_cpm_crc32(
                ser, cand_names, target_drive=target_drive,
                expected_du=expected_du,
            )

            need_upgrade = False
            if completed:
                _, _, first_du = parse_crc32_output_du(crc_text)
                if first_du is None:
                    need_upgrade = True

            if ((not completed or need_upgrade) and crc32_helper and
                    os.path.isfile(crc32_helper)):
                hsize = os.path.getsize(crc32_helper)
                if need_upgrade:
                    print(f"[*] Upgrading older CRC32.COM on {dest_label} "
                          f"for BDOS drive/user confirmation ({hsize} B)...")
                else:
                    print(f"[*] CRC32.COM not found on {dest_label}; "
                          f"uploading helper ({hsize} bytes)...")
                ok_h = _transfer_single_file(
                    ser, crc32_helper, target_drive=target_drive,
                    xm_drive=xm_drive, user_area=user_area,
                    erase=need_upgrade,
                    active_user_box=active_user_box,
                )
                if not ok_h:
                    return False
                helper_uploaded = True
                total_bytes_sent += hsize
                if active_user_box[0] != user_area:
                    if not set_cpm_user(
                        ser, user_area, target_drive=target_drive
                    ):
                        print(f"[-] Error: Could not re-select {expected_du} "
                              "after uploading CRC32.COM.")
                        return False
                    active_user_box[0] = user_area
                print(f"[*] Re-scanning {dest_label} with CRC32.COM...")
                completed, cpm_crcs, crc_text = query_cpm_crc32(
                    ser, cand_names, target_drive=target_drive,
                    expected_du=expected_du,
                )

            if completed:
                _, _, reported_du = parse_crc32_output_du(crc_text)
                if reported_du is not None:
                    if reported_du != expected_du:
                        print(f"[-] Error: CP/M BDOS reported active area "
                              f"{reported_du}, expected {expected_du}! "
                              "Aborting: no files transferred.")
                        return False
                    print(f"[+] Confirmed CP/M drive/user via CRC32.COM: "
                          f"{reported_du}")
                to_send, skipped_files = select_changed_files(files, cpm_crcs)
                if helper_uploaded:
                    new_skipped = []
                    for fp, reason in skipped_files:
                        if os.path.basename(fp).upper() == "CRC32.COM":
                            sent_files.append(
                                (fp, "bootstrapped", os.path.getsize(fp))
                            )
                        else:
                            new_skipped.append((fp, reason))
                    skipped_files = new_skipped
                print(f"[*] CRC32 check on {dest_label}: "
                      f"{len(to_send)} to send, "
                      f"{len(skipped_files)} unchanged.")
                for fp, reason in to_send:
                    print(f"    [SEND] {os.path.basename(fp):<16} ({reason})")
                for fp, reason in skipped_files:
                    print(f"    [SKIP] {os.path.basename(fp):<16} ({reason})")
            else:
                print(f"[-] Warning: CRC32.COM unavailable on {dest_label}; "
                      "sending all files.")
                to_send = [(f, "fallback") for f in files]
                skipped_files = []

        # When targeting a non-zero user area (e.g. J1:), ensure USER 0 is
        # active so CP/M 2.2 CCP resolves A:XM.COM from A0:, while passing
        # explicit du: destination (e.g. J1:FILE.C) to RomWBW XM v12.5.
        if to_send and user_area > 0 and active_user_box[0] != 0:
            print("[*] Ensuring CP/M USER 0 is active for A:XM lookup...")
            if not set_cpm_user(ser, 0, target_drive=target_drive):
                print("[-] Error: Failed to switch to USER 0 for A:XM.")
                return False
            active_user_box[0] = 0

        # Step 2: Transfer each selected file sequentially
        for idx, (filepath, reason) in enumerate(to_send, 1):
            filename = os.path.basename(filepath)
            if not is_cpm_83_compliant(filename):
                print(f"[-] Refusing to XMODEM non-compliant CP/M 8:3 file: "
                      f"{filename}")
                continue
            filesize = os.path.getsize(filepath)

            print(f"\n[{idx}/{len(to_send)}] Transferring {filename} -> "
                  f"{dest_label} ({filesize} bytes, {reason})...")

            ok = _transfer_single_file(
                ser, filepath, target_drive=target_drive, xm_drive=xm_drive,
                user_area=user_area, erase=erase,
                active_user_box=active_user_box,
            )
            if not ok:
                return False

            sent_files.append((filepath, reason, filesize))
            total_bytes_sent += filesize

        elapsed = time.time() - start_time
    finally:
        if user_area > 0 and active_user_box[0] != 0:
            try:
                print("[*] Restoring CP/M USER 0 before closing serial...")
                set_cpm_user(ser, 0, target_drive=target_drive)
            except Exception:
                pass
        ser.close()

    rate_kbs = (total_bytes_sent / 1024.0) / elapsed if elapsed > 0 else 0
    print("\n============================================================")
    print("[+] Batch upload completed successfully!")
    print(f"[*] Target Destination : {dest_label}")
    if helper_uploaded and crc32_helper:
        print(f"[*] Helper Bootstrapped: CRC32.COM "
              f"({os.path.getsize(crc32_helper)} bytes)")
    print(f"[*] Files Sent         : {len(sent_files)}")
    for fp, reason, fsz in sent_files:
        print(f"  [SENT] {os.path.basename(fp):<16} ({fsz:>6d} bytes) "
              f"[{reason}]")
    print(f"[*] Files Not Sent     : {len(skipped_files)}")
    for fp, reason in skipped_files:
        fsz = os.path.getsize(fp)
        print(f"  [SKIP] {os.path.basename(fp):<16} ({fsz:>6d} bytes) "
              f"[{reason}]")
    print(f"[*] Total Data Sent    : {total_bytes_sent} bytes")
    print(f"[*] Elapsed Time       : {elapsed:.1f} seconds "
          f"(~{rate_kbs:.1f} KB/s)")
    print("============================================================")
    return True


def main():
    parser = argparse.ArgumentParser(
        description="Transfer all *.COM files (including SE.COM, SEC.COM) and "
                    "plugins (.OVL/.PRL) from repo to CP/M drive J:."
    )
    parser.add_argument(
        "files",
        nargs="*",
        help="Optional specific files to transfer (default: auto-discover all "
             "*.COM and plugins in git repo)"
    )
    parser.add_argument(
        "--all",
        action="store_true",
        dest="all_cpm",
        help="Transfer all CP/M-80 relevant files (SE binaries, CP/M-80 "
             "plugins, guides, SECZ80 toolchain, headers, C tests, and "
             "HELLO.ASM; excludes ZX Next files and PLUGIN.CFG) to the "
             "target drive/user"
    )
    parser.add_argument(
        "--com-only",
        action="store_true",
        help="Only transfer non-SECZ80 *.COM files (skip .OVL/.PRL plugins)"
    )
    parser.add_argument(
        "--secz80-only", "--secz80",
        action="store_true",
        dest="secz80_only",
        help="Only transfer SECZ80 toolchain files (.COM, SECZ80.PRL, "
             "CRT0.OBJ, CRT0_PRL.OBJ, LIBC.LIB, LIBFLOAT.LIB, headers, "
             "SEZGUIDE.TXT, and GIT.COM); by default SECZ80 files are skipped"
    )
    parser.add_argument(
        "--c-tests", "--c-examples",
        action="store_true",
        dest="c_tests",
        help="Only transfer curated CP/M C test/example source files "
             "(examples/C89TEST.C + examples/c/*.C + CEXGUIDE.TXT, "
             "CRLF-staged, plus GIT.COM) to user area 1 (J1: by default)"
    )
    parser.add_argument(
        "-p", "--port",
        default="/dev/ttyUSB0",
        help="Serial port device (default: /dev/ttyUSB0)"
    )
    parser.add_argument(
        "-b", "--baud",
        type=int,
        default=115200,
        help="Serial communication speed in bps (default: 115200)"
    )
    parser.add_argument(
        "-d", "--drive",
        default="J:",
        help="Target CP/M destination drive or drive+user "
             "(e.g. J: or J1:, default: J:)"
    )
    parser.add_argument(
        "-u", "--user",
        type=int,
        default=None,
        help="Target CP/M user area 0..15 (default: 1 with --c-tests, "
             "else 0)"
    )
    parser.add_argument(
        "-x", "--xm-drive",
        default="A:",
        help="Drive containing XM.COM on CP/M (default: A:)"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List discovered files to transfer and exit without opening "
             "serial port"
    )
    parser.add_argument(
        "-f", "--force",
        action="store_true",
        default=False,
        help="Transfer all files unconditionally, bypassing CP/M CRC32.COM "
             "change detection"
    )
    parser.add_argument(
        "--no-erase",
        action="store_false",
        dest="erase",
        default=True,
        help="Do not erase destination files on CP/M before transfer "
             "(default: erase existing files)"
    )
    parser.add_argument(
        "--boot", "--sc131-boot", "--power-up",
        action="store_true",
        dest="boot",
        help="Wait for SC131 bootloader at power-up, start CP/M 2.2 "
             "(option 2), and run 'SUBMIT SE.SUB' on A: drive to assign "
             "and cd to target drive"
    )
    parser.add_argument(
        "--exit-se", "--quit-se",
        action="store_true",
        dest="exit_se",
        help="Exit a running SE.COM session using multiple ESC key presses "
             "followed by 'Q' prior to transferring files"
    )

    args = parser.parse_args()

    mode_flags = [
        name for flag, name in (
            (args.all_cpm, "--all"),
            (args.com_only, "--com-only"),
            (args.secz80_only, "--secz80-only"),
            (args.c_tests, "--c-tests"),
        ) if flag
    ]
    if len(mode_flags) > 1:
        print(f"[-] Cannot combine {' and '.join(mode_flags)}.")
        sys.exit(2)

    default_user = 1 if args.c_tests else 0
    try:
        drive, user_area = parse_target_drive(
            args.drive,
            user_override=args.user,
            default_user=default_user,
        )
    except ValueError as exc:
        print(f"[-] {exc}")
        sys.exit(2)

    dest_label = format_cpm_dest(drive, user_area)

    # Determine files to send
    try:
        if args.files:
            raw_files = [os.path.abspath(f) for f in args.files]
            target_files = []
            for f in raw_files:
                bname = os.path.basename(f)
                if bname.upper() in EXCLUDED_BINARIES:
                    print(
                        f"[-] Skipping {bname}: incompatible with RomWBW CP/M"
                    )
                elif not is_cpm_83_compliant(bname):
                    print(
                        f"[-] Refusing non-compliant CP/M 8:3 file: "
                        f"{bname} ({f})"
                    )
                else:
                    target_files.append(f)
            check_namespace_clashes(target_files)
            if target_files and not any(
                os.path.basename(f).upper() == "GIT.COM"
                for f in target_files
            ):
                git_com = _resolve_git_com(script_dir)
                if git_com:
                    target_files.append(git_com)
        else:
            target_files = discover_binaries(
                script_dir,
                com_only=args.com_only,
                secz80_only=args.secz80_only,
                c_tests_only=args.c_tests,
                all_cpm=args.all_cpm,
            )
        check_namespace_clashes(target_files)
    except NamespaceClashError as exc:
        print(f"[-] {exc}")
        print("[-] Aborting: no files transferred.")
        sys.exit(1)

    if not target_files:
        print("[-] No valid CP/M 8:3 files found to transfer!")
        print(f"    Searched under: {script_dir}")
        sys.exit(1)

    if args.dry_run:
        mode_note = (
            "force (send all)"
            if args.force
            else "changed-only via CRC32.COM on live run (--force to override)"
        )
        print(f"[*] Dry run mode (Target: {dest_label}, Mode: {mode_note}). "
              "Candidate files:")
        for idx, f in enumerate(target_files, 1):
            bname = os.path.basename(f)
            sz = os.path.getsize(f)
            print(f"  {idx:2d}. {bname:<16} ({sz:>6d} bytes) [{f}]")
        sys.exit(0)

    xm_drv = args.xm_drive.upper()
    if not xm_drv.endswith(":"):
        xm_drv += ":"

    success = send_batch(
        port=args.port,
        baudrate=args.baud,
        target_drive=drive,
        xm_drive=xm_drv,
        files=target_files,
        erase=args.erase,
        boot=args.boot,
        exit_se=args.exit_se,
        user_area=user_area,
        force=args.force,
    )

    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
