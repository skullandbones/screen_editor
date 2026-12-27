"""CP/NET-GIT v1.3 Host Service (DRI Extension Format FMT 0x80 / 0x81).

Provides authenticated host-offloaded Git execution, strict uppercase 8.3
file eligibility filtering, optional on-the-fly MAP_NAMES=1 filename mapping,
async remote GIT_CLONE (FNC 0x28), drive/user-scoped repositories and
transparent linked Git worktrees (FNC 0x29), per-repo CONFIG.GIT -> hybrid
CONFIG.GIT synthesis, auto-generated FILES.GIT allowlists, per-drive collision
detection, and CRC32 delta synchronization over the CP/NET 1.2 serial link.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import zlib
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set, Tuple

from .cpnet_term import (
    CAP_AUTH_FILE,
    CAP_ENABLED,
    CAP_PAM,
    CpnetTermService,
    pam_available,
)

# Function codes under FMT=0x80 (req) / FMT=0x81 (resp), disjoint from
# CP/NET-TERM (0x10..0x16) and standard CP/M BDOS (FMT=0x00).
FNC_GIT_PROBE = 0x20
FNC_GIT_SYNC_META = 0x21
FNC_GIT_HASH_LIST = 0x22
FNC_GIT_PUT_FILE = 0x23
FNC_GIT_GET_FILE = 0x24
FNC_GIT_EXEC = 0x25
FNC_GIT_READ_OUT = 0x26
FNC_GIT_INIT_REPO = 0x27
FNC_GIT_CLONE = 0x28
FNC_GIT_WORKTREE = 0x29

# Status / error codes
GIT_OK = 0x00
GIT_ERR_AUTH = 0x01
GIT_ERR_LOCKED = 0x02
GIT_ERR_DISABLED = 0x03
GIT_ERR_BAD_REPO = 0x04
GIT_ERR_BAD_CMD = 0x05
GIT_ERR_COLLISION = 0x06
GIT_ERR_CRC = 0x07
GIT_ERR_NOT_FOUND = 0x08
GIT_ERR_WRONG_DRIVE = 0x09
GIT_ERR_GENERAL = 0xFF

CAP_AUTH_MANDATORY = 0x08
CAP_RESUMED = 0x10

DEFAULT_GIT_SESSION_TTL = 1800.0

FLAG_MORE_DATA = 0x01
FLAG_HAS_COLLISIONS = 0x02
FLAG_EXEC_MUTATED = 0x02
FLAG_EXEC_COLLISIONS = 0x04
FLAG_HASH_ALLOW_TOOLS = 0x04
FLAG_EXEC_ALLOW_TOOLS = 0x08

# FNC_GIT_CLONE (0x28) flags & state constants
CLONE_MAP_NAMES = 0x01
CLONE_CONVERT_BRANCH = 0x02
CLONE_FULL_HISTORY = 0x04
CLONE_CRLF_COMMIT = 0x08
CLONE_URL_CCP_UPPER = 0x10
CLONE_ALLOW_TOOLS = 0x20
CLONE_NO_DIRS = 0x40

CLONE_STATE_RUNNING = 0x00
CLONE_STATE_DONE_OK = 0x01
CLONE_STATE_DONE_ERR = 0x02

CLONE_STAGE_CLONING = 0x00
CLONE_STAGE_MAPPING = 0x01
CLONE_STAGE_CONVERTING = 0x02
CLONE_STAGE_DONE = 0x03

# FNC_GIT_WORKTREE (0x29) flags & limits
WT_CREATE_BRANCH = 0x01
WT_AUTO_BRANCH = 0x02
WT_CCP_UPPER = 0x04
WT_FORCE = 0x01
DEFAULT_MAX_WORKTREES = 16

MAX_CHUNK_BYTES = 220
BULK_2K_CAP = 0x01
BULK_BLOCK_SIZE = 2048
BULK_STX = 0x02
BULK_ACK = 0x06
BULK_NAK = 0x15
BULK_CAN = 0x18
BULK_MAX_RETRIES = 5
MAX_OUT_BYTES = 32768
MAX_BODY_BYTES = 8192
MAX_CLONE_URL_BYTES = 512
DEFAULT_MAX_FILE_KB = 64
DEFAULT_MAPPED_MAX_FILES = 128
DEFAULT_CLONE_TIMEOUT_S = 120.0
DEFAULT_CLONE_MAX_BYTES = 50 * 1024 * 1024
DEFAULT_CLONE_MAX_ENTRIES = 2000

MAP_EXCLUDED_DIRS: Set[str] = {
    ".git",
    ".github",
    ".gitlab",
    ".vscode",
    ".idea",
    "node_modules",
    "__pycache__",
}

_SAFE_HTTP_SSH_URL_RE = re.compile(
    r"^(https?|ssh)://[A-Za-z0-9._:@\[\]-]+(:[0-9]+)?/[^\s\x00-\x1f\x7f]+$"
)
_SAFE_SCP_URL_RE = re.compile(
    r"^git@[A-Za-z0-9._-]+:[A-Za-z0-9._/@~-]+$"
)

# Strict uppercase CP/M 8.3 filename eligibility rule (flat, no subdirs).
CPM_UPPER_83_RE = re.compile(r"^[A-Z0-9_$-]{1,8}(\.[A-Z0-9_$-]{1,3})?$")
TAG_RE = re.compile(r"^[A-Z0-9_-]{1,12}$")
REPO_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,48}$")
DRIVE_DU_RE = re.compile(r"^[A-P]([0-9]|1[0-5]):$")
MACHINE_RE = re.compile(r"^[A-Z0-9_-]{1,16}$")


def normalize_drive_du(raw: str) -> Optional[str]:
    """Validates CP/M drive+user string ('J0:'..'P15:', '' or 'ANY')."""
    val = raw.strip().upper()
    if not val or val == "ANY":
        return ""
    if DRIVE_DU_RE.match(val):
        return val
    return None


def normalize_machine_tag(raw: str) -> str:
    """Normalizes a bridge machine ID ('NEXT', 'SC131', 'RC2014', etc.).

    Returns '' for empty, 'ANY', or '*' (unfiltered). Raises ValueError on
    invalid characters or length.
    """
    val = raw.strip().upper()
    if not val or val in ("ANY", "*"):
        return ""
    if not MACHINE_RE.match(val):
        raise ValueError(
            f"Invalid machine tag '{raw}' "
            f"(use 1-16 chars A-Z/0-9/_/- or ANY)."
        )
    return val


def parse_machines_value(raw: str) -> Tuple[str, ...]:
    """Parses comma/space-separated MACHINES= tags into normalized tuple."""
    out: List[str] = []
    for tok in re.split(r"[,\s]+", raw.strip()):
        val = tok.strip().upper()
        if not val:
            continue
        if val in ("ANY", "*"):
            return ("ANY",)
        if MACHINE_RE.match(val) and val not in out:
            out.append(val)
    return tuple(out)

# Dedicated repository tag permitted to version and sync CP/M system tools.
CPMTOOLS_TAG = "CPMTOOLS"

# Always-protected CP/NET-GIT control & scratch files (never synced/added).
ALWAYS_PROTECTED_FILES: Set[str] = {
    "CONFIG.GIT",
    "FILES.GIT",
    "GITMSG.TMP",
    "GIT.$$$",
}

# Protected CP/M workspace tool files (syncable only via --TOOLS on CPMTOOLS).
PROTECTED_TOOL_FILES: Set[str] = {
    "SE.COM",
    "PLUGIN.CFG",
    "GIT.COM",
}

# Default-protected CP/M workspace files excluded from normal repo sync.
PROTECTED_CPM_FILES: Set[str] = ALWAYS_PROTECTED_FILES | PROTECTED_TOOL_FILES

# Binary CP/M extensions (never CRLF-converted or 0x1A-truncated).
BINARY_EXTS = (
    ".COM", ".PRL", ".OVL", ".OBJ", ".LIB",
    ".BIN", ".REL", ".SYS", ".SPR", ".NEX", ".DAT",
)

# Dangerous git -c keys blocked for security containment.
BLOCKED_GIT_CONFIG_PREFIXES = (
    "core.sshcommand",
    "core.fsmonitor",
    "core.pager",
    "core.editor",
    "core.askpass",
    "core.hookspath",
    "credential.",
    "alias.",
    "diff.external",
    "filter.",
    "protocol.",
    "uploadpack.",
    "receivepack.",
)

BLOCKED_GIT_FLAGS = {
    "--exec-path",
    "--git-dir",
    "--work-tree",
    "--upload-pack",
    "--receive-pack",
    "--config-env",
}


def is_always_protected(filename: str) -> bool:
    """Returns True for CP/NET-GIT control/scratch files never synced."""
    return filename.upper() in ALWAYS_PROTECTED_FILES


def is_protected_tool_file(filename: str) -> bool:
    """Returns True for CP/M system/tool binaries gated by --TOOLS."""
    up = filename.upper()
    if up in PROTECTED_TOOL_FILES:
        return True
    return up.endswith(".PRL") or up.endswith(".OVL")


def is_eligible_cpm_83(filename: str, allow_tools: bool = False) -> bool:
    """Returns True iff filename is strict uppercase CP/M 8.3 and allowed."""
    if not filename or "/" in filename or "\\" in filename:
        return False
    if filename in ALWAYS_PROTECTED_FILES:
        return False
    if not allow_tools:
        if filename in PROTECTED_TOOL_FILES:
            return False
        if filename.endswith(".PRL") or filename.endswith(".OVL"):
            return False
    return bool(CPM_UPPER_83_RE.match(filename))


def fcb11_to_name(raw11: bytes) -> str:
    """Converts 11-byte CP/M FCB name (8+3 space-padded) to 'NAME.EXT'."""
    if len(raw11) != 11:
        return ""
    stem = raw11[:8].decode("ascii", errors="ignore").rstrip(" ")
    ext = raw11[8:11].decode("ascii", errors="ignore").rstrip(" ")
    if not stem:
        return ""
    return f"{stem}.{ext}" if ext else stem


def name_to_fcb11(filename: str) -> bytes:
    """Converts uppercase 8.3 filename to 11-byte CP/M FCB format."""
    if "." in filename:
        stem, ext = filename.split(".", 1)
    else:
        stem, ext = filename, ""
    s8 = stem[:8].ljust(8, " ").encode("ascii")
    e3 = ext[:3].ljust(3, " ").encode("ascii")
    return s8 + e3


def _cpm_wildcard_match(pattern: str, cpm_name: str) -> bool:
    """Matches uppercase CP/M 8.3 name against CP/M or glob wildcard."""
    pat = pattern.upper()
    name = cpm_name.upper()
    if pat in ("*", "*.*"):
        return True
    if "." in pat:
        pstem, pext = pat.split(".", 1)
    else:
        pstem, pext = pat, ""
    if "." in pext:
        return fnmatch.fnmatchcase(name, pat)
    stem_star = pstem.find("*")
    ext_star = pext.find("*")
    if (stem_star != -1 and stem_star != len(pstem) - 1) or (
        ext_star != -1 and ext_star != len(pext) - 1
    ):
        return fnmatch.fnmatchcase(name, pat)
    pfcb = bytearray(b" " * 11)
    for i, ch in enumerate(pstem[:8]):
        if ch == "*":
            for j in range(i, 8):
                pfcb[j] = ord("?")
            break
        pfcb[i] = ord(ch)
    for i, ch in enumerate(pext[:3]):
        if ch == "*":
            for j in range(i, 3):
                pfcb[8 + j] = ord("?")
            break
        pfcb[8 + i] = ord(ch)
    nfcb = name_to_fcb11(name)
    for i in range(11):
        if pfcb[i] != ord("?") and pfcb[i] != nfcb[i]:
            return False
    return True


def is_binary_bytes(data: bytes) -> bool:
    """Heuristic binary detector (NUL byte in first 4096 bytes)."""
    return b"\x00" in data[:4096]


def is_binary_file(data: bytes, filename: str = "") -> bool:
    """Returns True if filename has a binary extension or contains NULs."""
    if filename and filename.upper().endswith(BINARY_EXTS):
        return True
    return is_binary_bytes(data)


def host_to_cpm_bytes(
    raw: bytes, eol: str = "CRLF", filename: str = ""
) -> bytes:
    """Normalizes Linux file bytes for CP/M transfer & CRC comparison."""
    if is_binary_file(raw, filename):
        return raw
    if eol.upper() == "CRLF":
        # Normalize any CRLF -> LF first, then LF -> CRLF
        return raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return raw


def _cpm_record_matches(
    local_pair: Tuple[int, int],
    host_pair: Tuple[int, int],
    host_raw: Optional[bytes],
    filename: str,
) -> bool:
    """True if local (size, crc) matches host or 128B zero-padded binary."""
    if local_pair == host_pair:
        return True
    if host_raw is not None and is_binary_file(host_raw, filename):
        rem = len(host_raw) % 128
        if rem:
            pad_len = 128 - rem
            for pad_b in (b"\x00", b"\x1a"):
                padded = host_raw + (pad_b * pad_len)
                if local_pair == (len(padded), crc32_u32(padded)):
                    return True
    return False


def cpm_to_host_bytes(raw: bytes, filename: str = "") -> bytes:
    """Normalizes CP/M file bytes for Linux working tree storage."""
    if is_binary_file(raw, filename):
        return raw
    # Strip CP/M trailing 0x1A EOF padding and convert CRLF -> LF
    cleaned = raw.rstrip(b"\x1a")
    return cleaned.replace(b"\r\n", b"\n")


def crc32_u32(data: bytes) -> int:
    """Unsigned 32-bit CRC32 matching standard IEEE 802.3 polynomial."""
    return zlib.crc32(data) & 0xFFFFFFFF


def validate_clone_url(
    raw_url: str, ccp_upper: bool = False
) -> Optional[str]:
    """Validates remote Git URL against strict scheme allowlist."""
    url = raw_url.strip()
    if not url or len(url) > MAX_CLONE_URL_BYTES:
        return None
    if url.startswith("-"):
        return None
    for ch in url:
        oc = ord(ch)
        if oc < 0x21 or oc >= 0x7F:
            return None
    low = url.lower()
    for bad in ("file:", "ext::", "fd::", "git-remote-"):
        if low.startswith(bad):
            return None
    if ccp_upper:
        if "://" in url:
            parsed = urllib.parse.urlsplit(url)
            scheme = parsed.scheme.lower()
            netloc = parsed.netloc
            if "@" in netloc:
                user_part, host_part = netloc.rsplit("@", 1)
                netloc = f"{user_part}@{host_part.lower()}"
            else:
                netloc = netloc.lower()
            url = urllib.parse.urlunsplit(
                (scheme, netloc, parsed.path, parsed.query, parsed.fragment)
            )
        elif low.startswith("git@") and ":" in url:
            lhs, rhs = url.split(":", 1)
            url = lhs.lower() + ":" + rhs
    if _SAFE_HTTP_SSH_URL_RE.match(url):
        parsed = urllib.parse.urlsplit(url)
        if not parsed.hostname:
            return None
        return url
    if _SAFE_SCP_URL_RE.match(url):
        if ".." in url:
            return None
        return url
    return None


def _is_map_excluded_rel(rel: str, allow_tools: bool = False) -> bool:
    """Returns True if relative path is excluded under MAP_NAMES=1."""
    if not rel or rel.startswith("/") or rel.startswith("\\"):
        return True
    norm = rel.replace("\\", "/")
    parts = norm.split("/")
    for seg in parts[:-1]:
        if not seg or seg in (".", ".."):
            return True
        if seg.startswith(".") or seg.lower() in MAP_EXCLUDED_DIRS:
            return True
    base = parts[-1]
    if not base or base.startswith("."):
        return True
    if is_always_protected(base):
        return True
    if not allow_tools and is_protected_tool_file(base):
        return True
    return False


def _sanitize_cpm_part(text: str) -> str:
    """Sanitizes string to uppercase CP/M 8.3 safe charset."""
    up = text.upper()
    cleaned = re.sub(r"[^A-Z0-9_$-]", "_", up)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned


def _make_cpm83_base(rel: str) -> Tuple[str, str]:
    """Derives candidate uppercase (stem<=8, ext<=3) from relative path."""
    base = os.path.basename(rel.replace("\\", "/"))
    if "." in base:
        stem_raw, ext_raw = base.rsplit(".", 1)
    else:
        stem_raw, ext_raw = base, ""
    stem = _sanitize_cpm_part(stem_raw)[:8]
    ext = _sanitize_cpm_part(ext_raw)[:3]
    if not stem:
        stem = "FILE"
    return stem, ext


def _alloc_cpm83(
    rel: str, used: Set[str], allow_tools: bool = False
) -> str:
    """Deterministically allocates a unique uppercase 8.3 name for rel."""
    if is_eligible_cpm_83(rel, allow_tools=allow_tools) and rel not in used:
        return rel
    stem, ext = _make_cpm83_base(rel)
    cand = f"{stem}.{ext}" if ext else stem
    if cand not in used and is_eligible_cpm_83(cand, allow_tools=allow_tools):
        return cand
    idx = 1
    while True:
        sfx = f"_{idx}"
        base_len = max(1, 8 - len(sfx))
        s = stem[:base_len].rstrip("_") or "F"
        cand = f"{s}{sfx}.{ext}" if ext else f"{s}{sfx}"
        if (
            cand not in used
            and is_eligible_cpm_83(cand, allow_tools=allow_tools)
        ):
            return cand
        idx += 1


@dataclass
class RepoConfig:
    """Single-repo or linked-worktree binding loaded from CONFIG.GIT."""

    tag: str
    repo_dir: str
    subdir: str = ""
    eol: str = "CRLF"
    autosync: bool = True
    map_names: bool = False
    max_file_kb: int = DEFAULT_MAX_FILE_KB
    clone_mode: str = ""
    allow_tools: bool = False
    no_dirs: bool = False
    machines: Tuple[str, ...] = ()
    drive: str = ""
    parent_tag: str = ""
    is_worktree: bool = False
    git_dir: str = ""

    @property
    def is_tools_repo(self) -> bool:
        return self.allow_tools or self.tag == CPMTOOLS_TAG

    def matches_machine(self, machine: str) -> bool:
        """Returns True if this repo is eligible for the bridge machine."""
        bridge = machine.strip().upper()
        if not bridge or bridge in ("ANY", "*"):
            return True
        if not self.machines:
            return False
        return "ANY" in self.machines or bridge in self.machines

    @property
    def sync_dir(self) -> str:
        if self.subdir:
            return os.path.join(self.repo_dir, self.subdir)
        return self.repo_dir


@dataclass
class _CloneJob:
    """Background remote git clone job state for FNC_GIT_CLONE (0x28)."""

    job_id: int
    tag: str
    rname: str
    url: str
    subdir: str
    flags: int
    depth: int
    target_dir: str
    drive: str = ""
    max_file_kb: int = DEFAULT_MAX_FILE_KB
    state: int = CLONE_STATE_RUNNING
    stage: int = CLONE_STAGE_CLONING
    message: str = "Cloning..."
    output: bytes = b""
    proc: Optional[subprocess.Popen] = None
    cancelled: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)


@dataclass
class _ClientGitState:
    """Per-SID transient upload/download/plan/output state."""

    active_tag: str = ""
    cur_du: str = ""
    allow_tools: bool = False
    local_hashes: Dict[str, Tuple[int, int]] = field(default_factory=dict)
    prot_local_hashes: Dict[str, Tuple[int, int]] = field(
        default_factory=dict
    )
    plan_upload: List[str] = field(default_factory=list)
    plan_download: List[str] = field(default_factory=list)
    plan_delete: List[str] = field(default_factory=list)
    plan_prot_pending: List[str] = field(default_factory=list)
    plan_dirty: List[Tuple[str, int]] = field(default_factory=list)
    skipped_host: int = 0
    put_tag: str = ""
    put_name: str = ""
    put_buf: bytearray = field(default_factory=bytearray)
    get_buf: bytes = b""
    body_buf: bytearray = field(default_factory=bytearray)
    out_buf: bytes = b""
    wt_list_buf: bytes = b""
    clone_url_buf: bytearray = field(default_factory=bytearray)
    clone_jobs: Dict[int, _CloneJob] = field(default_factory=dict)
    next_job_id: int = 1
    fast_plain: bool = False
    fast_plain_sess: int = 0
    encrypt_cfg: int = 0
    meta_cache: Dict[int, Tuple[bytes, bool]] = field(default_factory=dict)


class CpnetGitService:
    """Handles DRI FMT=0x80/0x81 CP/NET-GIT v1.3 RPCs (FNC=0x20..0x29)."""

    def __init__(
        self,
        enabled: bool = False,
        git_root: Optional[str] = None,
        auth_checker: Optional[Callable[[int, int], bool]] = None,
        term_service: Optional[CpnetTermService] = None,
        session_ttl: float = DEFAULT_GIT_SESSION_TTL,
        clone_timeout: float = DEFAULT_CLONE_TIMEOUT_S,
        clone_max_bytes: int = DEFAULT_CLONE_MAX_BYTES,
        clone_max_entries: int = DEFAULT_CLONE_MAX_ENTRIES,
        mapped_max_files: int = DEFAULT_MAPPED_MAX_FILES,
        max_worktrees: int = DEFAULT_MAX_WORKTREES,
        require_crypto: bool = False,
        machine: str = "",
    ) -> None:
        self.enabled = enabled
        self.require_crypto = bool(require_crypto)
        self.machine = normalize_machine_tag(machine)
        self._warned_untagged: Set[str] = set()
        self.git_root = os.path.abspath(git_root) if git_root else ""
        self._term_service = term_service
        self._auth_checker = auth_checker
        self.session_ttl = max(0.0, float(session_ttl))
        self.clone_timeout = max(5.0, float(clone_timeout))
        self.clone_max_bytes = max(1024, int(clone_max_bytes))
        self.clone_max_entries = max(1, int(clone_max_entries))
        self.mapped_max_files = max(1, int(mapped_max_files))
        self.max_worktrees = max(1, int(max_worktrees))
        self._pending_bulk: Optional[Tuple[str, int]] = None
        self._clients: Dict[int, _ClientGitState] = {}

    def _get_client(self, sid: int) -> _ClientGitState:
        st = self._clients.get(sid)
        if st is None:
            st = _ClientGitState()
            self._clients[sid] = st
        return st

    def _is_authenticated(self, sid: int, sess_id: int) -> bool:
        if self._auth_checker is not None:
            return bool(self._auth_checker(sid, sess_id))
        if self._term_service is not None:
            return self._term_service.is_authenticated(sid, sess_id)
        return False

    def _caps_byte(self) -> int:
        if not self.enabled or not self.git_root:
            return 0
        caps = CAP_ENABLED | CAP_AUTH_MANDATORY
        if self._term_service is not None:
            caps |= self._term_service.crypto_caps_bits()
            if self._term_service.auth_file:
                caps |= CAP_AUTH_FILE
            elif (
                pam_available()
                or self._term_service._auth_verifier is not None
            ):
                caps |= CAP_PAM
        return caps

    # -----------------------------------------------------------------
    # Repository Discovery, CONFIG.GIT Parsing & FILES.GIT Synthesis
    # -----------------------------------------------------------------
    def _safe_join_root(self, rel: str) -> Optional[str]:
        if not self.git_root or not rel:
            return None
        cand = os.path.realpath(os.path.join(self.git_root, rel))
        root_real = os.path.realpath(self.git_root)
        if cand == root_real or not cand.startswith(root_real + os.sep):
            return None
        return cand

    def _parse_repo_config(self, repo_dir: str) -> Optional[RepoConfig]:
        cfg_path = os.path.join(repo_dir, "CONFIG.GIT")
        if not os.path.isfile(cfg_path):
            return None
        tag = ""
        subdir = ""
        eol = "CRLF"
        autosync = True
        map_names = False
        max_file_kb = DEFAULT_MAX_FILE_KB
        clone_mode = ""
        allow_tools = False
        no_dirs = False
        machines: Tuple[str, ...] = ()
        try:
            with open(cfg_path, "r", encoding="utf-8", errors="ignore") as fp:
                for raw in fp:
                    line = raw.strip()
                    if not line or line.startswith(";") or line.startswith("#"):
                        continue
                    if line.startswith("[") and line.endswith("]"):
                        cand = line[1:-1].strip().upper()
                        if TAG_RE.match(cand) and not tag:
                            tag = cand
                    elif "=" in line and tag:
                        k, v = line.split("=", 1)
                        k = k.strip().upper()
                        v = v.strip()
                        if k == "SUBDIR":
                            # Block path traversal in SUBDIR
                            norm = os.path.normpath(v).replace("\\", "/")
                            if (
                                norm not in (".", "")
                                and not norm.startswith("/")
                                and not norm.startswith("..")
                            ):
                                subdir = norm
                        elif k == "EOL" and v.upper() in ("CRLF", "LF"):
                            eol = v.upper()
                        elif k == "AUTOSYNC":
                            autosync = v not in ("0", "false", "FALSE", "no")
                        elif k == "MAP_NAMES":
                            map_names = v.lower() in ("1", "true", "yes")
                        elif k == "MAX_FILE_KB":
                            try:
                                max_file_kb = max(0, int(v))
                            except ValueError:
                                pass
                        elif k == "CLONE_MODE" and v.upper() in (
                            "MAP", "CONVERT"
                        ):
                            clone_mode = v.upper()
                        elif k == "ALLOW_TOOLS":
                            allow_tools = v.lower() in ("1", "true", "yes")
                        elif k == "NO_DIRS":
                            no_dirs = v.lower() in ("1", "true", "yes")
                        elif k in ("MACHINE", "MACHINES"):
                            parsed_m = parse_machines_value(v)
                            if parsed_m:
                                if "ANY" in parsed_m or "ANY" in machines:
                                    machines = ("ANY",)
                                else:
                                    merged_m = list(machines)
                                    for tok in parsed_m:
                                        if tok not in merged_m:
                                            merged_m.append(tok)
                                    machines = tuple(merged_m)
        except OSError:
            return None
        if not tag:
            return None
        return RepoConfig(
            tag=tag,
            repo_dir=repo_dir,
            subdir=subdir,
            eol=eol,
            autosync=autosync,
            map_names=map_names,
            max_file_kb=max_file_kb,
            clone_mode=clone_mode,
            allow_tools=allow_tools,
            no_dirs=no_dirs,
            machines=machines,
        )

    def _resolve_git_dir(self, repo_dir: str) -> str:
        """Resolves real Git metadata directory for primary or worktree."""
        dot_git = os.path.join(repo_dir, ".git")
        if os.path.isdir(dot_git):
            return os.path.realpath(dot_git)
        if os.path.isfile(dot_git):
            try:
                with open(
                    dot_git, "r", encoding="utf-8", errors="ignore"
                ) as fp:
                    first = fp.readline().strip()
                if first.lower().startswith("gitdir:"):
                    raw_gd = first.split(":", 1)[1].strip()
                    if raw_gd:
                        cand = (
                            raw_gd
                            if os.path.isabs(raw_gd)
                            else os.path.join(repo_dir, raw_gd)
                        )
                        real = os.path.realpath(cand)
                        if os.path.isdir(real):
                            return real
            except OSError:
                pass
            try:
                res = subprocess.run(
                    ["git", "rev-parse", "--git-dir"],
                    cwd=repo_dir,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                    check=False,
                )
                if res.returncode == 0 and res.stdout.strip():
                    out = res.stdout.strip()
                    cand = (
                        out
                        if os.path.isabs(out)
                        else os.path.join(repo_dir, out)
                    )
                    real = os.path.realpath(cand)
                    if os.path.isdir(real):
                        return real
            except (OSError, subprocess.TimeoutExpired):
                pass
        return ""

    def _resolve_common_git_dir(self, repo_dir: str, git_dir: str = "") -> str:
        """Resolves common .git directory shared across linked worktrees."""
        gd = git_dir or self._resolve_git_dir(repo_dir)
        if not gd:
            return ""
        cmn_file = os.path.join(gd, "commondir")
        if os.path.isfile(cmn_file):
            try:
                with open(
                    cmn_file, "r", encoding="utf-8", errors="ignore"
                ) as fp:
                    rel = fp.readline().strip()
                if rel:
                    cand = (
                        rel if os.path.isabs(rel) else os.path.join(gd, rel)
                    )
                    real = os.path.realpath(cand)
                    if os.path.isdir(real):
                        return real
            except OSError:
                pass
        return gd

    def _load_bind_json(self, git_dir: str) -> Dict[str, str]:
        """Reads non-tracked per-worktree binding from cpnet_bind.json."""
        if not git_dir:
            return {}
        bpath = os.path.join(git_dir, "cpnet_bind.json")
        if not os.path.isfile(bpath):
            return {}
        try:
            with open(bpath, "r", encoding="utf-8") as fp:
                obj = json.load(fp)
            if not isinstance(obj, dict):
                return {}
            out: Dict[str, str] = {}
            raw_tag = str(obj.get("tag", "")).strip().upper()
            if TAG_RE.match(raw_tag):
                out["tag"] = raw_tag
            raw_drv = str(obj.get("drive", "")).strip()
            drv = normalize_drive_du(raw_drv)
            if drv is not None:
                out["drive"] = drv
            raw_par = str(obj.get("parent_tag", "")).strip().upper()
            if TAG_RE.match(raw_par):
                out["parent_tag"] = raw_par
            return out
        except (OSError, ValueError):
            return {}

    def _save_bind_json(
        self,
        git_dir: str,
        tag: str,
        drive: str,
        parent_tag: str = "",
    ) -> bool:
        """Atomically persists per-worktree binding into cpnet_bind.json."""
        if not git_dir or not os.path.isdir(git_dir):
            return False
        bpath = os.path.join(git_dir, "cpnet_bind.json")
        payload = {
            "version": 1,
            "tag": tag.upper(),
            "drive": drive,
            "parent_tag": parent_tag.upper() if parent_tag else "",
        }
        tmp = bpath + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fp:
                json.dump(payload, fp, indent=2, sort_keys=True)
                fp.write("\n")
            os.replace(tmp, bpath)
            return True
        except OSError:
            return False

    def _machine_allows(self, cfg: RepoConfig) -> bool:
        """Checks repo compatibility against self.machine with host log."""
        if cfg.matches_machine(self.machine):
            return True
        if not cfg.machines and cfg.repo_dir not in self._warned_untagged:
            self._warned_untagged.add(cfg.repo_dir)
            bname = os.path.basename(cfg.repo_dir) or cfg.repo_dir
            print(
                f"[*] [CP/NET-GIT] Skipping untagged repo [{cfg.tag}] "
                f"({bname}) for machine '{self.machine}'; add "
                f"MACHINES={self.machine} or MACHINES=ANY to CONFIG.GIT.",
                flush=True,
            )
        return False

    def discover_all_repos(self) -> List[RepoConfig]:
        """Scans git_root for all (TAG, DRIVE) primary repos & worktrees."""
        found: List[RepoConfig] = []
        seen_keys: Set[Tuple[str, str]] = set()
        if not self.git_root or not os.path.isdir(self.git_root):
            return found
        primaries: List[str] = []
        worktrees: List[str] = []

        def _classify(path: str) -> None:
            dg = os.path.join(path, ".git")
            if os.path.isdir(dg):
                primaries.append(path)
            elif os.path.isfile(dg):
                worktrees.append(path)

        _classify(self.git_root)
        try:
            for entry in sorted(os.listdir(self.git_root)):
                full = os.path.join(self.git_root, entry)
                if os.path.isdir(full):
                    _classify(full)
        except OSError:
            pass

        primary_by_common: Dict[str, RepoConfig] = {}
        for path in primaries:
            git_dir = self._resolve_git_dir(path)
            if not git_dir:
                continue
            cfg = self._parse_repo_config(path)
            if cfg is None:
                continue
            bind = self._load_bind_json(git_dir)
            cfg.git_dir = git_dir
            cfg.is_worktree = False
            cfg.drive = bind.get("drive", "")
            cfg.parent_tag = ""
            primary_by_common[git_dir] = cfg
            if not self._machine_allows(cfg):
                continue
            key = (cfg.tag, cfg.drive)
            if key not in seen_keys:
                seen_keys.add(key)
                found.append(cfg)

        for path in worktrees:
            git_dir = self._resolve_git_dir(path)
            if not git_dir:
                continue
            common_dir = self._resolve_common_git_dir(path, git_dir)
            parent_cfg = primary_by_common.get(common_dir)
            if parent_cfg is None and common_dir:
                parent_cfg = self._parse_repo_config(
                    os.path.dirname(common_dir)
                )
            bind = self._load_bind_json(git_dir)
            cfg = self._parse_repo_config(path)
            if cfg is None:
                tag = bind.get("tag", "") or (
                    parent_cfg.tag if parent_cfg else ""
                )
                if not tag:
                    cand = os.path.basename(path).upper()
                    if TAG_RE.match(cand):
                        tag = cand
                if not tag:
                    continue
                cfg = RepoConfig(
                    tag=tag,
                    repo_dir=path,
                    subdir=parent_cfg.subdir if parent_cfg else "",
                    eol=parent_cfg.eol if parent_cfg else "CRLF",
                    autosync=parent_cfg.autosync if parent_cfg else True,
                    map_names=parent_cfg.map_names if parent_cfg else False,
                    max_file_kb=(
                        parent_cfg.max_file_kb
                        if parent_cfg
                        else DEFAULT_MAX_FILE_KB
                    ),
                    clone_mode=parent_cfg.clone_mode if parent_cfg else "",
                    allow_tools=(
                        parent_cfg.allow_tools if parent_cfg else False
                    ),
                    no_dirs=(
                        parent_cfg.no_dirs if parent_cfg else False
                    ),
                    machines=(
                        parent_cfg.machines if parent_cfg else ()
                    ),
                )
            else:
                if bind.get("tag"):
                    cfg.tag = bind["tag"]
                if not cfg.machines and parent_cfg and parent_cfg.machines:
                    cfg.machines = parent_cfg.machines
            cfg.git_dir = git_dir
            cfg.is_worktree = True
            cfg.drive = bind.get("drive", "")
            cfg.parent_tag = bind.get("parent_tag", "") or (
                parent_cfg.tag if parent_cfg else cfg.tag
            )
            if not self._machine_allows(cfg):
                continue
            key = (cfg.tag, cfg.drive)
            if key not in seen_keys:
                seen_keys.add(key)
                found.append(cfg)

        found.sort(
            key=lambda c: (
                c.tag,
                1 if c.is_worktree else 0,
                c.drive,
                c.repo_dir,
            )
        )
        return found

    def discover_repos(self, cur_du: str = "") -> Dict[str, RepoConfig]:
        """Returns tag -> RepoConfig visible for cur_du (or all primaries)."""
        all_repos = self.discover_all_repos()
        du = normalize_drive_du(cur_du) or ""
        repos: Dict[str, RepoConfig] = {}
        if du:
            for cfg in all_repos:
                if cfg.drive == du:
                    repos[cfg.tag] = cfg
            for cfg in all_repos:
                if cfg.drive == "" and cfg.tag not in repos:
                    repos[cfg.tag] = cfg
            return repos
        for cfg in all_repos:
            if not cfg.is_worktree and cfg.tag not in repos:
                repos[cfg.tag] = cfg
        for cfg in all_repos:
            if cfg.tag not in repos:
                repos[cfg.tag] = cfg
        return repos

    def _resolve_repo_for_client(
        self, sid: int, tag: str
    ) -> Tuple[Optional[RepoConfig], int, str]:
        """Authoritatively resolves (tag, st.cur_du) and enforces binding."""
        st = self._get_client(sid)
        all_repos = self.discover_all_repos()
        matches = [c for c in all_repos if c.tag == tag]
        if not matches:
            return None, GIT_ERR_BAD_REPO, f"Repo [{tag}] not found."
        if st.cur_du:
            for cfg in matches:
                if cfg.drive == st.cur_du:
                    return cfg, GIT_OK, ""
            for cfg in matches:
                if cfg.drive == "":
                    return cfg, GIT_OK, ""
            drives = ", ".join(c.drive for c in matches if c.drive)
            return (
                None,
                GIT_ERR_WRONG_DRIVE,
                f"Error: [{tag}] is bound to {drives} "
                f"(currently on {st.cur_du}).",
            )
        for cfg in matches:
            if cfg.drive == "":
                return cfg, GIT_OK, ""
        drives = ", ".join(c.drive for c in matches if c.drive)
        return (
            None,
            GIT_ERR_WRONG_DRIVE,
            f"Error: [{tag}] is bound to {drives} (client drive unset).",
        )

    def _git_ls_eligible(
        self, cfg: RepoConfig, allow_tools: bool = False
    ) -> Tuple[List[str], int]:
        """Returns (sorted eligible 8.3 filenames, skipped host-only count)."""
        try:
            res = subprocess.run(
                ["git", "ls-files"],
                cwd=cfg.repo_dir,
                capture_output=True,
                text=True,
                timeout=15.0,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return [], 0
        if res.returncode != 0:
            return [], 0
        prefix = f"{cfg.subdir}/" if cfg.subdir else ""
        eligible: Set[str] = set()
        skipped = 0
        for raw_line in res.stdout.splitlines():
            rel = raw_line.strip()
            if not rel:
                continue
            if prefix:
                if not rel.startswith(prefix):
                    continue
                rel = rel[len(prefix):]
            if is_eligible_cpm_83(rel, allow_tools=allow_tools):
                eligible.add(rel)
            else:
                skipped += 1
        return sorted(eligible), skipped

    def _map_file_path(self, cfg: RepoConfig) -> str:
        git_dir = cfg.git_dir or self._resolve_git_dir(cfg.repo_dir)
        if not git_dir:
            git_dir = os.path.join(cfg.repo_dir, ".git")
        if cfg.subdir:
            safe_sub = re.sub(r"[^A-Za-z0-9._-]", "_", cfg.subdir)
            return os.path.join(git_dir, f"cpnet_map_{safe_sub}.json")
        return os.path.join(git_dir, "cpnet_map.json")

    def _load_persisted_map(self, cfg: RepoConfig) -> Dict[str, str]:
        """Loads persisted rel_path -> cpm83 map from .git/cpnet_map.json."""
        mpath = self._map_file_path(cfg)
        if not os.path.isfile(mpath):
            return {}
        try:
            with open(mpath, "r", encoding="utf-8") as fp:
                obj = json.load(fp)
            if (
                isinstance(obj, dict)
                and isinstance(obj.get("rel_to_cpm"), dict)
            ):
                return {
                    str(k): str(v).upper()
                    for k, v in obj["rel_to_cpm"].items()
                }
        except (OSError, ValueError):
            pass
        return {}

    def _save_persisted_map(
        self, cfg: RepoConfig, rel_to_cpm: Dict[str, str]
    ) -> None:
        """Atomically writes rel_to_cpm & cpm_to_rel to cpnet_map.json."""
        git_dir = cfg.git_dir or self._resolve_git_dir(cfg.repo_dir)
        if not git_dir or not os.path.isdir(git_dir):
            return
        mpath = self._map_file_path(cfg)
        cpm_to_rel: Dict[str, str] = {}
        for rel in sorted(rel_to_cpm.keys()):
            cpm = rel_to_cpm[rel]
            if cpm not in cpm_to_rel:
                cpm_to_rel[cpm] = rel
        payload = {
            "version": 1,
            "cpm_to_rel": cpm_to_rel,
            "rel_to_cpm": {k: rel_to_cpm[k] for k in sorted(rel_to_cpm)},
        }
        tmp = mpath + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fp:
                json.dump(payload, fp, indent=2, sort_keys=True)
                fp.write("\n")
            os.replace(tmp, mpath)
        except OSError:
            pass

    def _safe_sync_path(self, cfg: RepoConfig, rel: str) -> Optional[str]:
        """Resolves rel strictly inside cfg.sync_dir (no symlink escape)."""
        if not rel or rel.startswith("/") or rel.startswith("\\"):
            return None
        sdir = os.path.realpath(cfg.sync_dir)
        raw_full = os.path.join(sdir, rel)
        if os.path.islink(raw_full):
            return None
        cand = os.path.realpath(raw_full)
        if cand == sdir or not cand.startswith(sdir + os.sep):
            return None
        return cand

    def _ensure_se_version_inc(self, cfg: RepoConfig) -> Optional[str]:
        """Materialize git-anchored se_version.inc if repo is SE.COM."""
        if cfg.subdir not in ("", "src"):
            return None
        ver_file = os.path.join(cfg.repo_dir, "src", "SE_VERSION")
        if not os.path.isfile(ver_file):
            return None
        try:
            with open(ver_file, "r", encoding="ascii", errors="ignore") as fp:
                base_ver = fp.readline().strip() or "1.5"
        except OSError:
            return None

        src_specs = [
            "src/se.asm",
            "src/core/*.asm",
            "src/include/*.inc",
            "src/hal/cpm/*.asm",
        ]

        def _g(args: List[str], strip_ws: bool = True) -> str:
            try:
                r = subprocess.run(
                    ["git"] + args,
                    cwd=cfg.repo_dir,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=10.0,
                    check=False,
                )
                if r.returncode == 0:
                    return (
                        r.stdout.strip()
                        if strip_ws
                        else r.stdout.rstrip("\r\n")
                    )
            except (OSError, subprocess.TimeoutExpired):
                pass
            return ""

        dirty = ""
        st_out = _g(
            ["status", "--porcelain", "--"] + src_specs, strip_ws=False
        )
        if st_out:
            dpaths: List[str] = []
            for ln in st_out.splitlines():
                if len(ln) < 4:
                    continue
                rp = ln[3:].strip()
                if " -> " in rp:
                    rp = rp.split(" -> ", 1)[1].strip()
                if rp:
                    dpaths.append(rp)
            crc = 0
            for rp in sorted(set(dpaths)):
                fp_full = os.path.join(cfg.repo_dir, rp)
                if os.path.isfile(fp_full):
                    try:
                        with open(fp_full, "rb") as fp:
                            crc = zlib.crc32(fp.read(), crc)
                    except OSError:
                        pass
            if dpaths:
                dirty = f"+{(crc & 0xFFFF):04x}"

        ver_dirty = _g(["status", "--porcelain", "--", "src/SE_VERSION"])
        if ver_dirty:
            rev = "0"
            meta = _g(["log", "-1", "--format=%h %cs", "HEAD"])
        else:
            bsha = _g(["log", "-1", "--format=%H", "--", "src/SE_VERSION"])
            if bsha:
                rev = _g(
                    ["rev-list", "--count", f"{bsha}..HEAD", "--"] + src_specs
                )
                meta = _g(
                    ["log", "-1", "--format=%h %cs", "--", "src/SE_VERSION"]
                    + src_specs
                )
            else:
                rev = "0"
                meta = _g(["log", "-1", "--format=%h %cs", "HEAD"])
        if not rev:
            rev = "0"
        if meta:
            parts = meta.split()
            sha = parts[0]
            date_s = parts[1] if len(parts) > 1 else "unknown"
            ver_str = f"version {base_ver}.{rev}{dirty} ({sha}, {date_s})"
        else:
            ver_str = f"version {base_ver}.{rev}{dirty} (local)"

        content = (
            "; Auto-generated by tools/gen_se_version.py - do not edit\n"
            "STR_ABOUT_VERSION:\n"
            f'\tDB\t"{ver_str} (Z80 Assembly)", "$"\n'
        )
        inc_path = os.path.join(
            cfg.repo_dir, "src", "include", "se_version.inc"
        )
        try:
            old = ""
            if os.path.isfile(inc_path):
                with open(
                    inc_path, "r", encoding="ascii", errors="ignore"
                ) as fp:
                    old = fp.read()
            if old != content:
                os.makedirs(os.path.dirname(inc_path), exist_ok=True)
                with open(inc_path, "w", encoding="ascii", newline="\n") as fp:
                    fp.write(content)
        except OSError:
            return None
        return (
            "include/se_version.inc"
            if cfg.subdir == "src"
            else "src/include/se_version.inc"
        )

    def _ensure_plugin_build_files(self, cfg: RepoConfig) -> List[str]:
        """Materialize ver_gen/*.inc, PLGVER.CFG & crypto inc for plugins/."""
        if cfg.subdir not in ("", "plugins"):
            return []
        plg_dir = os.path.join(cfg.repo_dir, "plugins")
        reg_path = os.path.join(plg_dir, "VERSIONS.TXT")
        if not os.path.isfile(reg_path):
            return []

        repo_tools = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__)
            ))),
            "tools",
        )
        if repo_tools not in sys.path:
            sys.path.insert(0, repo_tools)
        try:
            import plugin_versions as pv  # type: ignore
        except ImportError:
            return []

        ver_gen_dir = os.path.join(plg_dir, "ver_gen")
        try:
            reg = pv.load_registry(
                path=reg_path, repo_root=cfg.repo_dir, use_git=True
            )
            pv.generate_asm_inc(
                reg,
                out_path=os.path.join(plg_dir, "plugin_versions.inc"),
                ver_gen_dir=ver_gen_dir,
            )
        except Exception:
            return []

        # Collect only ver_gen/*.inc files actually included by plugins/*.asm
        inc_re = re.compile(
            r'INCLUDE\s+"ver_gen/([^"]+)"', re.IGNORECASE
        )
        needed: Set[str] = set()
        try:
            for fn in sorted(os.listdir(plg_dir)):
                if not fn.lower().endswith(".asm"):
                    continue
                fp = os.path.join(plg_dir, fn)
                if not os.path.isfile(fp):
                    continue
                with open(fp, "r", encoding="ascii", errors="ignore") as f:
                    for m in inc_re.finditer(f.read()):
                        needed.add(m.group(1))
        except OSError:
            pass

        rel_pfx = "ver_gen/" if cfg.subdir == "plugins" else "plugins/ver_gen/"
        out_rels: List[str] = []
        for fn in sorted(needed):
            if os.path.isfile(os.path.join(ver_gen_dir, fn)):
                out_rels.append(rel_pfx + fn)

        # Synthesize ver_gen/PLGVER.CFG for SEZPRL.COM header stamping
        vlines = ["; Auto-generated by cpnet_git.py for SEZPRL.COM"]
        for name in sorted(reg["cpm"].keys()):
            e = reg["cpm"][name]
            vlines.append(
                f"{name} {e['version']} {e['date']} {e['sha']}"
            )
        vtxt = "\r\n".join(vlines) + "\r\n"
        vpath = os.path.join(ver_gen_dir, "PLGVER.CFG")
        try:
            old_b = open(vpath, "rb").read() if os.path.isfile(vpath) else b""
            new_b = vtxt.encode("ascii")
            if old_b != new_b:
                with open(vpath, "wb") as f:
                    f.write(new_b)
            out_rels.append(rel_pfx + "PLGVER.CFG")
        except OSError:
            pass

        # Mirror tools/cpnet_crypto/cpnet_crypto.inc inside plugins/ver_gen/
        csrc = os.path.join(
            cfg.repo_dir, "tools", "cpnet_crypto", "cpnet_crypto.inc"
        )
        cdst = os.path.join(ver_gen_dir, "cpnet_crypto.inc")
        if os.path.isfile(csrc):
            try:
                sb = open(csrc, "rb").read()
                db = open(cdst, "rb").read() if os.path.isfile(cdst) else b""
                if sb != db:
                    with open(cdst, "wb") as f:
                        f.write(sb)
                out_rels.append(rel_pfx + "cpnet_crypto.inc")
            except OSError:
                pass
        return out_rels

    def _git_ls_mapped(
        self, cfg: RepoConfig, allow_tools: bool = False
    ) -> Tuple[Dict[str, str], int]:
        """Maps tracked git files to deterministic CP/M 8.3 names."""
        try:
            res = subprocess.run(
                ["git", "ls-files", "-z"],
                cwd=cfg.repo_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=False,
                timeout=15.0,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return {}, 0
        if res.returncode != 0:
            return {}, 0

        prefix = f"{cfg.subdir}/" if cfg.subdir else ""
        candidates: List[str] = []
        skipped = 0
        max_bytes = cfg.max_file_kb * 1024 if cfg.max_file_kb > 0 else 0
        for raw_entry in res.stdout.split(b"\x00"):
            if not raw_entry:
                continue
            rel = raw_entry.decode("utf-8", errors="surrogateescape").strip()
            if not rel:
                continue
            if prefix:
                if not rel.startswith(prefix):
                    continue
                rel = rel[len(prefix):]
            if cfg.no_dirs and ("/" in rel or "\\" in rel):
                skipped += 1
                continue
            if _is_map_excluded_rel(rel, allow_tools=allow_tools):
                skipped += 1
                continue
            fpath = self._safe_sync_path(cfg, rel)
            if fpath is None:
                skipped += 1
                continue
            if os.path.isfile(fpath):
                try:
                    if max_bytes and os.path.getsize(fpath) > max_bytes:
                        skipped += 1
                        continue
                except OSError:
                    skipped += 1
                    continue
            candidates.append(rel)

        if not cfg.no_dirs:
            ver_rel = self._ensure_se_version_inc(cfg)
            if ver_rel and ver_rel not in candidates:
                candidates.append(ver_rel)
            for prel in self._ensure_plugin_build_files(cfg):
                if prel not in candidates:
                    candidates.append(prel)

        def _map_prio(rel_path: str) -> Tuple[int, str]:
            if "/" not in rel_path:
                return (0, rel_path)
            if rel_path.startswith("ver_gen/"):
                return (1, rel_path)
            return (rel_path.count("/") + 1, rel_path)

        candidates = sorted(set(candidates), key=_map_prio)
        persisted = self._load_persisted_map(cfg)
        dirty = False
        active_cpm_to_rel: Dict[str, str] = {}
        used_active: Set[str] = set()
        remaining: List[str] = []

        # Preserve previously assigned mappings first for stability
        for rel in candidates:
            prev = persisted.get(rel)
            if (
                prev
                and prev not in used_active
                and is_eligible_cpm_83(prev, allow_tools=allow_tools)
            ):
                active_cpm_to_rel[prev] = rel
                used_active.add(prev)
            else:
                remaining.append(rel)

        # Avoid reusing names currently reserved in persisted map if possible
        reserved_elsewhere = {
            cpm for r, cpm in persisted.items() if r not in set(candidates)
        }
        for rel in remaining:
            cpm = _alloc_cpm83(
                rel, used_active | reserved_elsewhere, allow_tools=allow_tools
            )
            active_cpm_to_rel[cpm] = rel
            used_active.add(cpm)
            if persisted.get(rel) != cpm:
                persisted[rel] = cpm
                dirty = True

        if dirty:
            self._save_persisted_map(cfg, persisted)

        if len(active_cpm_to_rel) > self.mapped_max_files:
            kept_keys = sorted(
                active_cpm_to_rel.keys(),
                key=lambda k: (_map_prio(active_cpm_to_rel[k])[0], k),
            )[:self.mapped_max_files]
            skipped += len(active_cpm_to_rel) - len(kept_keys)
            active_cpm_to_rel = {k: active_cpm_to_rel[k] for k in kept_keys}

        return active_cpm_to_rel, skipped

    def _resolve_repo_files(
        self, cfg: RepoConfig, allow_tools: bool = False
    ) -> Tuple[Dict[str, str], int]:
        """Returns (cpm83 -> rel_path dict, skipped_count) for cfg."""
        if cfg.map_names:
            return self._git_ls_mapped(cfg, allow_tools=allow_tools)
        files, skipped = self._git_ls_eligible(cfg, allow_tools=allow_tools)
        return {name: name for name in files}, skipped

    def _resolve_cpm_to_rel(
        self, cfg: RepoConfig, cpm_name: str, allow_tools: bool = False
    ) -> Optional[str]:
        """Maps a CP/M 8.3 name to its host relative path under sync_dir."""
        if not is_eligible_cpm_83(cpm_name, allow_tools=allow_tools):
            return None
        if not cfg.map_names:
            return cpm_name
        active_map, _ = self._git_ls_mapped(cfg, allow_tools=allow_tools)
        if cpm_name in active_map:
            return active_map[cpm_name]
        persisted = self._load_persisted_map(cfg)
        for rel, mapped in persisted.items():
            if mapped == cpm_name:
                return rel
        return cpm_name

    def _disk_eligible_map(
        self, cfg: RepoConfig, allow_tools: bool = False
    ) -> Tuple[Dict[str, Tuple[int, int]], int]:
        """Maps eligible working-tree 8.3 files -> (cpm_size, cpm_crc32)."""
        cpm_to_rel, skipped = self._resolve_repo_files(
            cfg, allow_tools=allow_tools
        )
        out: Dict[str, Tuple[int, int]] = {}
        for cpm_name, rel in sorted(cpm_to_rel.items()):
            fpath = self._safe_sync_path(cfg, rel)
            if fpath and os.path.isfile(fpath):
                try:
                    with open(fpath, "rb") as fp:
                        cpm_data = host_to_cpm_bytes(
                            fp.read(), cfg.eol, filename=cpm_name
                        )
                    out[cpm_name] = (len(cpm_data), crc32_u32(cpm_data))
                except OSError:
                    pass
        return out, skipped

    def _detect_bucket_collisions(
        self, repo_list: List[RepoConfig]
    ) -> Dict[str, List[str]]:
        """Returns filename -> [tags...] for repos sharing one drive bucket."""
        owners: Dict[str, List[str]] = {}
        for cfg in sorted(repo_list, key=lambda c: (c.tag, c.drive)):
            cpm_to_rel, _ = self._resolve_repo_files(
                cfg, allow_tools=cfg.is_tools_repo
            )
            for name in sorted(cpm_to_rel.keys()):
                owners.setdefault(name, []).append(cfg.tag)
        return {k: v for k, v in owners.items() if len(v) > 1}

    def detect_collisions(
        self,
        repos: object = None,
        cur_du: str = "",
    ) -> Dict[str, List[str]]:
        """Returns filename -> [tags...] for cross-repo 8.3 collisions.

        Collisions are scoped per CP/M (drive, user) bucket: repositories
        bound to distinct drives/users (e.g. J0: vs J1:) never collide, while
        legacy unbound repos ('') participate in every bucket unless shadowed
        by a drive-bound repo of the same tag.
        """
        if repos is None:
            repo_list = self.discover_all_repos()
        elif isinstance(repos, dict):
            repo_list = list(repos.values())
        else:
            repo_list = list(repos)  # type: ignore[arg-type]

        du = normalize_drive_du(cur_du) or ""
        if du:
            bound_tags = {c.tag for c in repo_list if c.drive == du}
            scoped = [
                c for c in repo_list
                if c.drive == du
                or (c.drive == "" and c.tag not in bound_tags)
            ]
            return self._detect_bucket_collisions(scoped)
        buckets = sorted({c.drive for c in repo_list if c.drive})
        if not buckets:
            return self._detect_bucket_collisions(repo_list)
        merged: Dict[str, Set[str]] = {}
        for bkt in buckets:
            bound_tags = {c.tag for c in repo_list if c.drive == bkt}
            scoped = [
                c for c in repo_list
                if c.drive == bkt
                or (c.drive == "" and c.tag not in bound_tags)
            ]
            for fname, tags in self._detect_bucket_collisions(scoped).items():
                merged.setdefault(fname, set()).update(tags)
        return {k: sorted(v) for k, v in merged.items()}

    def synthesize_hybrid_config(
        self,
        active_tag: str = "",
        cur_du: str = "",
        encrypt_cfg: int = 0,
    ) -> Tuple[bytes, bool]:
        """Builds cur_du-scoped hybrid CONFIG.GIT with unique [TAG] blocks."""
        du = normalize_drive_du(cur_du) or ""
        all_repos = self.discover_all_repos()
        visible = self.discover_repos(cur_du=du)
        collisions = self.detect_collisions(all_repos, cur_du=du)
        req_tag = active_tag.upper()
        if du:
            eligible = sorted(visible.keys())
            strict = [t for t, c in sorted(visible.items()) if c.drive == du]
            if req_tag in eligible:
                chosen = req_tag
            elif strict:
                chosen = strict[0]
            elif eligible:
                chosen = eligible[0]
            else:
                chosen = ""
        else:
            chosen = req_tag if req_tag in visible else ""
            if not chosen and visible:
                chosen = sorted(visible.keys())[0]
        lines = [
            "; Auto-synthesized by CP/NET-GIT (do not commit hybrid copy)",
            f"ACTIVE={chosen}",
            f"ENCRYPT={1 if encrypt_cfg else 0}",
            "",
        ]
        for tag in sorted(visible.keys()):
            cfg = visible[tag]
            lines.append(f"[{cfg.tag}]")
            if cfg.subdir:
                lines.append(f"SUBDIR={cfg.subdir}")
            lines.append(f"EOL={cfg.eol}")
            lines.append(f"AUTOSYNC={'1' if cfg.autosync else '0'}")
            if cfg.map_names:
                lines.append("MAP_NAMES=1")
                if cfg.max_file_kb != DEFAULT_MAX_FILE_KB:
                    lines.append(f"MAX_FILE_KB={cfg.max_file_kb}")
            if cfg.clone_mode:
                lines.append(f"CLONE_MODE={cfg.clone_mode}")
            if cfg.allow_tools:
                lines.append("ALLOW_TOOLS=1")
            if cfg.no_dirs:
                lines.append("NO_DIRS=1")
            if cfg.machines:
                lines.append(f"MACHINES={','.join(cfg.machines)}")
            if cfg.drive:
                lines.append(f"DRIVE={cfg.drive}")
            br = self._current_branch(cfg)
            if br:
                lines.append(f"BRANCH={br}")
            if cfg.is_worktree:
                lines.append(f"WORKTREE_OF={cfg.parent_tag or cfg.tag}")
            lines.append("")
        return "\r\n".join(lines).encode("ascii", errors="ignore"), bool(
            collisions
        )

    def synthesize_files_manifest(
        self, cur_du: str = ""
    ) -> Tuple[bytes, bool]:
        """Builds auto-generated FILES.GIT allowlist scoped to cur_du."""
        du = normalize_drive_du(cur_du) or ""
        all_repos = self.discover_all_repos()
        visible = self.discover_repos(cur_du=du)
        collisions = self.detect_collisions(all_repos, cur_du=du)
        lines = [
            "; Auto-generated by CP/NET-GIT from git ls-files",
        ]
        for tag in sorted(visible.keys()):
            cfg = visible[tag]
            cpm_to_rel, _ = self._resolve_repo_files(
                cfg, allow_tools=cfg.is_tools_repo
            )
            lines.append(f"[{cfg.tag}]")
            for fname in sorted(cpm_to_rel.keys()):
                rel = cpm_to_rel[fname]
                if cfg.map_names and rel != fname:
                    lines.append(f"{fname}={rel}")
                else:
                    lines.append(fname)
            lines.append("")
        return "\r\n".join(lines).encode("utf-8", errors="replace"), bool(
            collisions
        )

    def synthesize_collision_report(
        self, cur_du: str = ""
    ) -> Tuple[bytes, bool]:
        """Returns human-readable collision report bytes."""
        du = normalize_drive_du(cur_du) or ""
        all_repos = self.discover_all_repos()
        collisions = self.detect_collisions(all_repos, cur_du=du)
        if not collisions:
            return b"", False
        lines = ["Cross-repo 8.3 filename collisions detected:"]
        for fname, tags in sorted(collisions.items()):
            lines.append(f"  {fname}: {', '.join(tags)}")
        return ("\r\n".join(lines) + "\r\n").encode("ascii"), True

    # -----------------------------------------------------------------
    # Security Validation for Git Arguments
    # -----------------------------------------------------------------
    def _validate_git_args(
        self, cmd_str: str, ccp_upper: bool = False
    ) -> Optional[List[str]]:
        """Parses and validates git argv tokens; returns None if unsafe."""
        raw = cmd_str.strip()
        if not raw:
            return None
        try:
            tokens = shlex.split(raw)
        except ValueError:
            return None
        if not tokens:
            return None
        if tokens[0].lower() == "git":
            tokens = tokens[1:]
        if not tokens:
            return None

        # Reject global -C directory override before the subcommand
        for tok in tokens:
            if not tok.startswith("-"):
                break
            if tok == "-C" or tok.startswith("-C"):
                return None

        # Git subcommands are always lowercase (handles CP/M CCP uppercasing)
        if not tokens[0].startswith("-"):
            tokens[0] = tokens[0].lower()
        if ccp_upper:
            nested_subcmds = {
                "stash": {
                    "list", "show", "drop", "pop", "apply", "branch",
                    "push", "save", "clear", "create", "store",
                },
                "remote": {
                    "add", "rename", "remove", "rm", "set-head",
                    "set-branches", "get-url", "set-url", "show",
                    "prune", "update",
                },
                "bisect": {
                    "start", "bad", "new", "good", "old", "terms",
                    "skip", "reset", "visualize", "view", "replay",
                    "log", "run", "help",
                },
                "reflog": {"show", "list", "expire", "delete", "exists"},
                "notes": {
                    "list", "add", "copy", "append", "edit", "show",
                    "merge", "remove", "prune", "get-ref",
                },
                "worktree": {
                    "add", "list", "lock", "move", "prune", "remove",
                    "repair", "unlock",
                },
                "submodule": {
                    "add", "status", "init", "deinit", "update",
                    "set-branch", "set-url", "summary", "foreach",
                    "sync", "absorbgitdirs",
                },
            }
            # Normalize CP/M CCP uppercased nested subcommands and flags
            norm_toks = [tokens[0]]
            sub_set = nested_subcmds.get(tokens[0])
            nested_done = False
            for tok in tokens[1:]:
                if (
                    sub_set is not None
                    and not nested_done
                    and not tok.startswith("-")
                ):
                    nested_done = True
                    if tok.lower() in sub_set:
                        norm_toks.append(tok.lower())
                        continue
                if tok.startswith("--"):
                    norm_toks.append(tok.lower())
                elif (tok.startswith("-") and len(tok) >= 2
                        and tok[1:].isalpha()):
                    norm_toks.append(tok.lower())
                else:
                    norm_toks.append(tok)
            tokens = norm_toks

        i = 0
        in_global = True
        while i < len(tokens):
            tok = tokens[i]
            low = tok.lower()
            if in_global and not tok.startswith("-"):
                in_global = False
            for bad in BLOCKED_GIT_FLAGS:
                if low == bad or low.startswith(bad + "="):
                    return None
            if in_global and tok == "-c":
                if i + 1 >= len(tokens):
                    return None
                kv = tokens[i + 1].lower()
                for pfx in BLOCKED_GIT_CONFIG_PREFIXES:
                    if kv.startswith(pfx):
                        return None
                i += 2
                continue
            if in_global and low.startswith("-c"):
                kv = low[2:]
                for pfx in BLOCKED_GIT_CONFIG_PREFIXES:
                    if kv.startswith(pfx):
                        return None
            if in_global and tok == "-C":
                return None
            i += 1
        return tokens

    def _current_branch(self, cfg: RepoConfig) -> str:
        try:
            res = subprocess.run(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                cwd=cfg.repo_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
            if res.returncode == 0:
                br = res.stdout.strip()
                if br:
                    return br[:20]
        except (OSError, subprocess.TimeoutExpired):
            pass
        return "(unborn)"

    def _resolve_ccp_refs(
        self, cfg: RepoConfig, argv: List[str]
    ) -> List[str]:
        """Resolves CP/M CCP uppercased branches, tags, and remotes."""
        if len(argv) < 2:
            return argv
        sub = argv[0]
        if sub in ("add", "rm", "mv", "status"):
            return argv

        refs_exact: Set[str] = set()
        refs_map: Dict[str, str] = {}
        remote_br_map: Dict[str, str] = {}
        remotes_exact: Set[str] = set()
        remotes_map: Dict[str, str] = {}

        try:
            r1 = subprocess.run(
                [
                    "git", "for-each-ref",
                    "--format=%(refname) %(refname:short)",
                    "refs/heads", "refs/tags", "refs/remotes",
                ],
                cwd=cfg.repo_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
            if r1.returncode == 0:
                for line in r1.stdout.splitlines():
                    parts = line.strip().split(None, 1)
                    if len(parts) != 2:
                        continue
                    full_ref, ref = parts[0], parts[1]
                    if ref:
                        refs_exact.add(ref)
                        refs_map.setdefault(ref.lower(), ref)
                        if full_ref.startswith("refs/remotes/") and "/" in ref:
                            rbr = ref.split("/", 1)[1]
                            if rbr and rbr != "HEAD":
                                remote_br_map.setdefault(rbr.lower(), rbr)
        except (OSError, subprocess.TimeoutExpired):
            pass

        try:
            r2 = subprocess.run(
                ["git", "symbolic-ref", "--short", "HEAD"],
                cwd=cfg.repo_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
            if r2.returncode == 0:
                hb = r2.stdout.strip()
                if hb:
                    refs_exact.add(hb)
                    refs_map.setdefault(hb.lower(), hb)
        except (OSError, subprocess.TimeoutExpired):
            pass

        if sub in ("push", "pull", "fetch", "remote", "ls-remote"):
            try:
                r3 = subprocess.run(
                    ["git", "remote"],
                    cwd=cfg.repo_dir,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                    check=False,
                )
                if r3.returncode == 0:
                    for line in r3.stdout.splitlines():
                        rem = line.strip()
                        if rem:
                            remotes_exact.add(rem)
                            remotes_map.setdefault(rem.lower(), rem)
            except (OSError, subprocess.TimeoutExpired):
                pass

        special = {
            "HEAD", "FETCH_HEAD", "ORIG_HEAD",
            "MERGE_HEAD", "CHERRY_PICK_HEAD",
        }
        ref_sfx_re = re.compile(r"^([^~^]+)([~^].*)?$")

        def resolve_one(tok: str) -> str:
            m = ref_sfx_re.match(tok)
            if not m:
                return tok
            base, sfx = m.group(1), m.group(2) or ""
            if base.upper().startswith("REFS/HEADS/"):
                bname = base[11:]
                hit = refs_map.get(bname.lower())
                return "refs/heads/" + (hit if hit else bname.lower()) + sfx
            if base in special or base in refs_exact:
                return tok
            hit = refs_map.get(base.lower())
            return (hit + sfx) if hit else tok

        def resolve_expr(tok: str) -> str:
            if "://" in tok or "@" in tok:
                return tok
            for sep in ("...", ".."):
                if sep in tok:
                    parts = tok.split(sep)
                    return sep.join(
                        resolve_one(p) if p else "" for p in parts
                    )
            if ":" in tok and sub in ("push", "fetch", "pull"):
                parts = tok.split(":", 1)
                lhs, rhs = parts[0], parts[1]
                pfx = "+" if lhs.startswith("+") else ""
                lhs_body = lhs[1:] if pfx else lhs
                l_res = resolve_one(lhs_body) if lhs_body else ""
                r_res = resolve_one(rhs) if rhs else ""
                if (
                    sub == "push"
                    and rhs
                    and r_res == rhs
                    and rhs.isupper()
                    and rhs not in special
                    and rhs not in refs_exact
                ):
                    r_res = remote_br_map.get(rhs.lower(), rhs.lower())
                return f"{pfx}{l_res}:{r_res}"
            return resolve_one(tok)

        val_flags = {
            "-m", "-n", "--message", "--file", "--max-count", "--author",
            "--grep", "--format", "--pretty", "--since", "--until",
        }
        branch_ref_flags = {"-u", "--set-upstream-to"}
        branch_query_flags = {
            "-l", "--list", "--contains", "--no-contains", "--merged",
            "--no-merged", "--points-at", "--unset-upstream",
            "--edit-description",
        }
        out = [sub]
        after_dd = False
        skip_next = False
        new_branch_next = False
        branch_ref_next = False
        stash_br_done = False
        branch_is_del = any(
            t in ("-d", "-D", "--delete") for t in argv[1:]
        )
        branch_is_move = any(
            t in ("-m", "-M", "--move", "-c", "-C", "--copy")
            for t in argv[1:]
        )
        branch_is_query = any(
            t.lower() in branch_query_flags for t in argv[1:]
        )
        branch_pos_total = 0
        if sub == "branch":
            skip_cnt = False
            for t in argv[1:]:
                if t == "--":
                    break
                if skip_cnt:
                    skip_cnt = False
                    continue
                if t.startswith("-"):
                    tl = t.lower()
                    if tl in branch_ref_flags or (
                        tl in val_flags and tl != "-m"
                    ):
                        skip_cnt = True
                    continue
                branch_pos_total += 1
        branch_pos_seen = 0

        for tok in argv[1:]:
            if after_dd:
                out.append(tok)
                continue
            if tok == "--":
                after_dd = True
                out.append(tok)
                continue
            if skip_next:
                skip_next = False
                out.append(tok)
                continue
            if tok.startswith("-"):
                low = tok.lower()
                if sub == "init" and low.startswith("--initial-branch="):
                    val = tok.split("=", 1)[1]
                    out.append(
                        "--initial-branch="
                        + (val.lower() if val.isupper() else val)
                    )
                    continue
                if sub == "branch" and low.startswith("--set-upstream-to="):
                    val = tok.split("=", 1)[1]
                    out.append("--set-upstream-to=" + resolve_expr(val))
                    continue
                out.append(tok)
                if (
                    (sub == "checkout" and low in ("-b", "--orphan"))
                    or (sub == "switch" and low in ("-c", "--orphan"))
                    or (sub == "init" and low in ("-b", "--initial-branch"))
                    or (sub == "worktree" and low == "-b")
                ):
                    new_branch_next = True
                elif sub == "branch" and low in branch_ref_flags:
                    branch_ref_next = True
                elif low in val_flags and not (
                    sub == "branch" and low == "-m"
                ):
                    skip_next = True
                continue
            if branch_ref_next:
                branch_ref_next = False
                out.append(resolve_expr(tok))
                continue
            if new_branch_next:
                new_branch_next = False
                out.append(tok.lower() if tok.isupper() else tok)
                continue
            if (
                sub == "stash"
                and len(out) >= 2
                and out[1] == "branch"
                and not stash_br_done
            ):
                stash_br_done = True
                out.append(tok.lower() if tok.isupper() else tok)
                continue
            if sub == "branch":
                branch_pos_seen += 1
                if branch_is_move:
                    if branch_pos_total == 1 or branch_pos_seen >= 2:
                        out.append(tok.lower() if tok.isupper() else tok)
                    elif tok in refs_exact:
                        out.append(tok)
                    elif tok.lower() in refs_map:
                        out.append(refs_map[tok.lower()])
                    elif tok.isupper():
                        out.append(tok.lower())
                    else:
                        out.append(tok)
                    continue
                if (
                    not branch_is_del
                    and not branch_is_query
                    and branch_pos_seen == 1
                ):
                    out.append(tok.lower() if tok.isupper() else tok)
                    continue
            if sub == "stash" and tok.lower().startswith("stash@{"):
                out.append("stash@" + tok[6:])
                continue
            if sub in ("push", "pull", "fetch", "remote", "ls-remote"):
                if tok in remotes_exact:
                    out.append(tok)
                    continue
                rhit = remotes_map.get(tok.lower())
                if rhit:
                    out.append(rhit)
                    continue
                if (
                    sub == "remote"
                    and len(out) >= 2
                    and out[1] in ("add", "rename")
                    and tok.isupper()
                    and "://" not in tok
                    and "/" not in tok
                ):
                    out.append(tok.lower())
                    continue
            if (
                os.path.exists(os.path.join(cfg.sync_dir, tok))
                or os.path.exists(os.path.join(cfg.repo_dir, tok))
            ):
                out.append(tok)
                continue
            res = resolve_expr(tok)
            if (
                sub in ("checkout", "switch")
                and res == tok
                and tok.isupper()
                and tok not in special
                and tok not in refs_exact
            ):
                if tok.lower() in remote_br_map:
                    res = remote_br_map[tok.lower()]
                elif sub == "switch":
                    res = tok.lower()
            out.append(res)
        return out

    # -----------------------------------------------------------------
    # Main FMT=0x80 Dispatcher (FNC 0x20..0x27)
    # -----------------------------------------------------------------
    def handle_payload(
        self,
        sid: int,
        fnc: int,
        payload: bytes,
        encrypted: bool = False,
    ) -> bytes:
        """Handles a CP/NET-GIT FMT=0x80/0x82 request and returns response."""
        require_enc = (
            self._term_service is not None
            and not self._term_service.allow_insecure_auth
        )
        if fnc == FNC_GIT_PROBE:
            sub = payload[0] if payload else 0
            if sub == 2:
                # Bind CP/M 50Hz boot ticks: [2, sess, token(8), ticks(4)]
                if (
                    self.enabled
                    and self._term_service is not None
                    and (encrypted or not require_enc)
                    and len(payload) >= 14
                ):
                    s_id = payload[1]
                    tok = payload[2:10]
                    ticks = struct.unpack_from("<I", payload, 10)[0]
                    self._term_service.bind_cpm_ticks(sid, s_id, tok, ticks)
                return bytes([GIT_OK])
            if sub == 3:
                # Explicit logout: [3, sess, token(8)]
                if (
                    self.enabled
                    and self._term_service is not None
                    and (encrypted or not require_enc)
                    and len(payload) >= 10
                ):
                    s_id = payload[1]
                    tok = payload[2:10]
                    if self._term_service.revoke_session(sid, s_id, tok):
                        st_lo = self._get_client(sid)
                        st_lo.cur_du = ""
                        st_lo.fast_plain = False
                        st_lo.fast_plain_sess = 0
                        print(f"[*] [CP/NET-GIT] Logged out sess={s_id} "
                              f"(sid=0x{sid:02X}).", flush=True)
                return bytes([GIT_OK])

            if sub == 4:
                # Encrypted-only I/O mode negotiation:
                # [4, sess_id, enc_flag] (0=login-only/fast-plain, 1=full enc)
                if require_enc and not encrypted:
                    return bytes([GIT_ERR_AUTH])
                if not self.enabled or len(payload) < 3:
                    return bytes([GIT_ERR_BAD_CMD])
                s_id = payload[1]
                enc_flag = 1 if (payload[2] or self.require_crypto) else 0
                if not self._is_authenticated(sid, s_id):
                    return bytes([GIT_ERR_AUTH])
                st_io = self._get_client(sid)
                st_io.encrypt_cfg = enc_flag
                st_io.fast_plain = (enc_flag == 0)
                st_io.fast_plain_sess = s_id if st_io.fast_plain else 0
                return bytes([GIT_OK, enc_flag])

            repos = self.discover_all_repos() if self.enabled else []
            caps = self._caps_byte()
            if (
                sub == 1
                and self.enabled
                and self._term_service is not None
                and (encrypted or not require_enc)
                and len(payload) >= 14
            ):
                s_id = payload[1]
                tok = payload[2:10]
                ticks = struct.unpack_from("<I", payload, 10)[0]
                if self._term_service.verify_session_token(
                    sid, s_id, tok, self.session_ttl, ticks
                ):
                    caps |= CAP_RESUMED
            return bytes([
                GIT_OK,
                ord("G"),
                ord("T"),
                0x01,
                0x00,
                caps,
                min(255, len(repos)),
            ])

        if not self.enabled or not self.git_root:
            return bytes([GIT_ERR_DISABLED])

        if require_enc and not encrypted:
            st_fp = self._get_client(sid)
            allow_fp = (
                len(payload) >= 1
                and st_fp.fast_plain
                and st_fp.fast_plain_sess == payload[0]
                and self._is_authenticated(sid, payload[0])
            )
            if not allow_fp:
                print(
                    f"[-] [CP/NET-SEC] Rejected unencrypted GIT RPC "
                    f"0x{fnc:02X} from sid=0x{sid:02X} "
                    f"(upgrade client GIT.COM/GIT.PRL to v2.0).",
                    flush=True,
                )
                return bytes([GIT_ERR_AUTH])

        if len(payload) < 1:
            return bytes([GIT_ERR_AUTH])
        sess_id = payload[0]
        if not self._is_authenticated(sid, sess_id):
            return bytes([GIT_ERR_AUTH])

        rest = payload[1:]
        if fnc == FNC_GIT_SYNC_META:
            return self._handle_sync_meta(sid, rest)
        if fnc == FNC_GIT_HASH_LIST:
            return self._handle_hash_list(sid, rest)
        if fnc == FNC_GIT_PUT_FILE:
            return self._handle_put_file(sid, rest)
        if fnc == FNC_GIT_GET_FILE:
            return self._handle_get_file(sid, rest)
        if fnc == FNC_GIT_EXEC:
            return self._handle_exec(sid, rest)
        if fnc == FNC_GIT_READ_OUT:
            return self._handle_read_out(sid, rest)
        if fnc == FNC_GIT_INIT_REPO:
            return self._handle_init_repo(sid, rest)
        if fnc == FNC_GIT_CLONE:
            return self._handle_clone(sid, rest)
        if fnc == FNC_GIT_WORKTREE:
            return self._handle_worktree(sid, rest)
        return bytes([GIT_ERR_GENERAL])

    def _handle_sync_meta(self, sid: int, data: bytes) -> bytes:
        if len(data) < 3:
            return bytes([GIT_ERR_BAD_CMD])
        which = data[0]
        offset = struct.unpack_from("<H", data, 1)[0]
        parts = data[3:].split(b"\x00")
        active_tag = parts[0].decode("ascii", errors="ignore").strip()
        raw_du = (
            parts[1].decode("ascii", errors="ignore").strip()
            if len(parts) > 1
            else ""
        )
        cur_du = normalize_drive_du(raw_du) or ""
        st = self._get_client(sid)
        if cur_du:
            st.cur_du = cur_du
        if offset == 0 or which not in st.meta_cache:
            if which == 0:
                blob, has_col = self.synthesize_hybrid_config(
                    active_tag, cur_du, encrypt_cfg=st.encrypt_cfg
                )
            elif which == 1:
                blob, has_col = self.synthesize_files_manifest(cur_du)
            elif which == 2:
                blob, has_col = self.synthesize_collision_report(cur_du)
            else:
                return bytes([GIT_ERR_BAD_CMD])
            st.meta_cache[which] = (blob, has_col)
        else:
            blob, has_col = st.meta_cache[which]

        total = len(blob)
        chunk = blob[offset:offset + MAX_CHUNK_BYTES]
        flags = 0
        if offset + len(chunk) < total:
            flags |= FLAG_MORE_DATA
        else:
            st.meta_cache.pop(which, None)
        if has_col:
            flags |= FLAG_HAS_COLLISIONS
        return bytes([GIT_OK, flags]) + struct.pack("<H", total) + chunk

    def _handle_hash_list(self, sid: int, data: bytes) -> bytes:
        if len(data) < 1:
            return bytes([GIT_ERR_BAD_CMD])
        sub = data[0]
        st = self._get_client(sid)

        if sub == 0:
            # [sub=0, seq_flag, tag_len, tag..., count, (name11,sz4,crc4)...]
            if len(data) < 4:
                return bytes([GIT_ERR_BAD_CMD])
            seq_flag = data[1]
            tlen = data[2]
            if len(data) < 4 + tlen:
                return bytes([GIT_ERR_BAD_CMD])
            tag = data[3:3 + tlen].decode("ascii", errors="ignore").upper()
            count = data[3 + tlen]
            pos = 4 + tlen

            cfg, rc, msg = self._resolve_repo_for_client(sid, tag)
            if cfg is None:
                if rc == GIT_ERR_WRONG_DRIVE:
                    st.out_buf = (msg + "\r\n").encode("ascii", "ignore")
                    return self._wt_msg_resp(GIT_ERR_WRONG_DRIVE, msg)
                return bytes([rc])

            is_tools = cfg.is_tools_repo
            req_tools = bool(seq_flag & FLAG_HASH_ALLOW_TOOLS)
            if req_tools and not is_tools:
                return bytes([GIT_ERR_BAD_CMD])

            if seq_flag & 0x01:
                st.local_hashes.clear()
                st.prot_local_hashes.clear()
                st.active_tag = tag
                st.allow_tools = req_tools

            allow_tools = st.allow_tools and is_tools
            for _ in range(count):
                if pos + 19 > len(data):
                    return bytes([GIT_ERR_BAD_CMD])
                fname = fcb11_to_name(data[pos:pos + 11])
                sz, crc = struct.unpack_from("<II", data, pos + 11)
                pos += 19
                if is_eligible_cpm_83(fname, allow_tools=allow_tools):
                    st.local_hashes[fname] = (sz, crc)
                elif (
                    is_tools
                    and not allow_tools
                    and is_eligible_cpm_83(fname, allow_tools=True)
                ):
                    st.prot_local_hashes[fname] = (sz, crc)

            if not (seq_flag & 0x02):
                return bytes([GIT_OK, 0, 0, 0, 0, 0, 0])

            collisions = self.detect_collisions(
                self.discover_all_repos(), cur_du=cfg.drive or st.cur_du
            )
            colliding = {
                fn for fn, tlist in collisions.items() if tag in tlist
            }

            host_map, skipped = self._disk_eligible_map(
                cfg, allow_tools=allow_tools
            )
            st.skipped_host = skipped
            st.plan_upload = []
            st.plan_download = []
            st.plan_delete = []
            st.plan_prot_pending = []

            # Cache raw host bytes for 128B binary record match comparison
            host_raw: Dict[str, bytes] = {}
            cpm_to_rel, _ = self._resolve_repo_files(
                cfg, allow_tools=allow_tools
            )
            for fname in host_map:
                rel = cpm_to_rel.get(fname, fname)
                fpath = self._safe_sync_path(cfg, rel)
                if fpath and os.path.isfile(fpath):
                    try:
                        with open(fpath, "rb") as fp:
                            host_raw[fname] = fp.read()
                    except OSError:
                        pass

            # Upload local files differing from host (or new locally)
            for fname, (lsz, lcrc) in sorted(st.local_hashes.items()):
                if fname in colliding:
                    continue
                if fname not in host_map or not _cpm_record_matches(
                    (lsz, lcrc), host_map[fname], host_raw.get(fname), fname
                ):
                    st.plan_upload.append(fname)

            # Download host tracked files missing/different locally
            for fname, (hsz, hcrc) in sorted(host_map.items()):
                if fname in colliding:
                    continue
                if fname not in st.local_hashes or not _cpm_record_matches(
                    st.local_hashes[fname],
                    (hsz, hcrc),
                    host_raw.get(fname),
                    fname,
                ):
                    st.plan_download.append(fname)

            # Delete files present locally (in active tag) but absent on host
            for fname in sorted(st.local_hashes.keys()):
                if fname in colliding or fname == "GIT.COM":
                    continue
                if fname not in host_map:
                    st.plan_delete.append(fname)

            # Detect protected tool updates skipped because --TOOLS omitted
            if is_tools and not allow_tools:
                all_map, _ = self._disk_eligible_map(cfg, allow_tools=True)
                all_rel, _ = self._resolve_repo_files(cfg, allow_tools=True)
                for fname, (hsz, hcrc) in sorted(all_map.items()):
                    if not is_protected_tool_file(fname):
                        continue
                    if fname in colliding:
                        continue
                    raw_b = None
                    rel = all_rel.get(fname, fname)
                    fpath = self._safe_sync_path(cfg, rel)
                    if fpath and os.path.isfile(fpath):
                        try:
                            with open(fpath, "rb") as fp:
                                raw_b = fp.read()
                        except OSError:
                            pass
                    loc = st.prot_local_hashes.get(fname)
                    if loc is None or not _cpm_record_matches(
                        loc, (hsz, hcrc), raw_b, fname
                    ):
                        st.plan_prot_pending.append(fname)

            return bytes([
                GIT_OK,
                min(255, len(st.plan_upload)),
                min(255, len(st.plan_download)),
                min(255, len(st.plan_delete)),
                min(255, skipped),
                min(255, len(colliding)),
                min(255, len(st.plan_prot_pending)),
            ])

        if sub == 1:
            if len(data) < 3:
                return bytes([GIT_ERR_BAD_CMD])
            kind = data[1]
            idx = data[2]
            if kind == 0:
                plist = st.plan_upload
            elif kind == 1:
                plist = st.plan_download
            elif kind == 2:
                plist = st.plan_delete
            elif kind == 3:
                plist = st.plan_prot_pending
            else:
                return bytes([GIT_ERR_BAD_CMD])
            if idx >= len(plist):
                return bytes([GIT_OK, 0]) + (b" " * 11)
            return bytes([GIT_OK, 1]) + name_to_fcb11(plist[idx])

        if sub == 2:
            # Compute dirty/staged status merging local CRC32 + git HEAD/index
            cfg, rc, msg = self._resolve_repo_for_client(sid, st.active_tag)
            if cfg is None:
                if rc == GIT_ERR_WRONG_DRIVE:
                    st.out_buf = (msg + "\r\n").encode("ascii", "ignore")
                    return self._wt_msg_resp(GIT_ERR_WRONG_DRIVE, msg)
                return bytes([rc])
            allow_tools = st.allow_tools and cfg.is_tools_repo
            collisions = self.detect_collisions(
                self.discover_all_repos(), cur_du=cfg.drive or st.cur_du
            )
            colliding = {
                fn for fn, tlist in collisions.items()
                if st.active_tag in tlist
            }
            cpm_to_rel, _ = self._resolve_repo_files(
                cfg, allow_tools=allow_tools
            )
            porcelain = self._git_porcelain_map(cfg)
            local_diff_set = set(st.plan_upload)
            st.plan_dirty = []
            clean_count = 0
            for fname in sorted(cpm_to_rel.keys()):
                if fname in colliding:
                    continue
                rel = cpm_to_rel[fname]
                xy = porcelain.get(rel, "  ")
                on_drive = fname in st.local_hashes
                local_diff = fname in local_diff_set
                idx_dirty = len(xy) >= 2 and xy[0] not in (" ", "?", "!")
                wt_dirty = len(xy) >= 2 and xy[1] not in (" ", "?", "!")
                flags = (
                    (0x01 if local_diff else 0)
                    | (0x02 if wt_dirty else 0)
                    | (0x04 if idx_dirty else 0)
                )
                if flags:
                    if not on_drive:
                        flags |= 0x08
                    st.plan_dirty.append((fname, flags))
                elif on_drive:
                    clean_count += 1
            return bytes([
                GIT_OK,
                min(255, len(st.plan_dirty)),
                min(255, clean_count),
            ])

        if sub == 3:
            if len(data) < 2:
                return bytes([GIT_ERR_BAD_CMD])
            idx = data[1]
            if idx >= len(st.plan_dirty):
                return bytes([GIT_OK, 0, 0]) + (b" " * 11)
            fname, flags = st.plan_dirty[idx]
            return bytes([GIT_OK, 1, flags]) + name_to_fcb11(fname)

        return bytes([GIT_ERR_BAD_CMD])

    def _git_porcelain_map(self, cfg: RepoConfig) -> Dict[str, str]:
        """Returns {rel_under_sync_dir: XY} from git status --porcelain -z."""
        if not os.path.exists(os.path.join(cfg.repo_dir, ".git")):
            return {}
        try:
            res = subprocess.run(
                ["git", "status", "--porcelain=v1", "-z"],
                cwd=cfg.repo_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=False,
                timeout=15.0,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return {}
        if res.returncode != 0:
            return {}
        prefix = f"{cfg.subdir}/" if cfg.subdir else ""
        tokens = res.stdout.split(b"\x00")
        out: Dict[str, str] = {}
        i = 0
        while i < len(tokens):
            entry = tokens[i]
            i += 1
            if len(entry) < 4:
                continue
            xy = entry[:2].decode("ascii", errors="ignore")
            raw_path = entry[3:].decode("utf-8", errors="surrogateescape")
            # Rename/copy emits a second NUL-terminated source path
            if xy and xy[0] in ("R", "C"):
                i += 1
            if prefix:
                if not raw_path.startswith(prefix):
                    continue
                raw_path = raw_path[len(prefix):]
            out[raw_path] = xy
        return out

    def _handle_put_file(self, sid: int, data: bytes) -> bytes:
        if len(data) < 1:
            return bytes([GIT_ERR_BAD_CMD])
        sub = data[0]
        st = self._get_client(sid)

        if sub == 0:
            if len(data) < 2:
                return bytes([GIT_ERR_BAD_CMD])
            tlen = data[1]
            if len(data) < 2 + tlen + 11:
                return bytes([GIT_ERR_BAD_CMD])
            tag = data[2:2 + tlen].decode("ascii", errors="ignore").upper()
            fname = fcb11_to_name(data[2 + tlen:2 + tlen + 11])
            cfg, rc, msg = self._resolve_repo_for_client(sid, tag)
            if cfg is None:
                if rc == GIT_ERR_WRONG_DRIVE:
                    st.out_buf = (msg + "\r\n").encode("ascii", "ignore")
                    return self._wt_msg_resp(GIT_ERR_WRONG_DRIVE, msg)
                return bytes([rc])
            allow_tools = st.allow_tools and cfg.is_tools_repo
            if not is_eligible_cpm_83(fname, allow_tools=allow_tools):
                return bytes([GIT_ERR_NOT_FOUND])
            collisions = self.detect_collisions(
                self.discover_all_repos(), cur_du=cfg.drive or st.cur_du
            )
            if fname in collisions and tag in collisions[fname]:
                return bytes([GIT_ERR_COLLISION])
            st.put_tag = tag
            st.put_name = fname
            st.put_buf.clear()
            bulk_cap = 0x00 if self.require_crypto else BULK_2K_CAP
            return bytes([GIT_OK, bulk_cap])

        if sub == 1:
            st.put_buf.extend(data[1:])
            return bytes([GIT_OK])

        if sub == 3:
            if self.require_crypto:
                return bytes([GIT_ERR_AUTH])
            if not st.put_name:
                return bytes([GIT_ERR_BAD_CMD])
            self._pending_bulk = ("put", sid)
            return bytes([GIT_OK])

        if sub == 2:
            if len(data) < 5:
                return bytes([GIT_ERR_BAD_CMD])
            expected_crc = struct.unpack_from("<I", data, 1)[0]
            got_crc = crc32_u32(bytes(st.put_buf))
            if got_crc != expected_crc:
                st.put_buf.clear()
                return bytes([GIT_ERR_CRC])
            cfg, rc, msg = self._resolve_repo_for_client(sid, st.put_tag)
            if cfg is None:
                if rc == GIT_ERR_WRONG_DRIVE:
                    st.out_buf = (msg + "\r\n").encode("ascii", "ignore")
                    return self._wt_msg_resp(GIT_ERR_WRONG_DRIVE, msg)
                return bytes([rc])
            allow_tools = st.allow_tools and cfg.is_tools_repo
            if not is_eligible_cpm_83(st.put_name, allow_tools=allow_tools):
                return bytes([GIT_ERR_BAD_REPO])
            rel = self._resolve_cpm_to_rel(
                cfg, st.put_name, allow_tools=allow_tools
            )
            if rel is None:
                return bytes([GIT_ERR_BAD_REPO])
            os.makedirs(cfg.sync_dir, exist_ok=True)
            dst = self._safe_sync_path(cfg, rel)
            if dst is None:
                return bytes([GIT_ERR_BAD_REPO])
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            host_bytes = cpm_to_host_bytes(
                bytes(st.put_buf), filename=st.put_name
            )
            tmp_dst = dst + ".cpnet_tmp"
            try:
                with open(tmp_dst, "wb") as fp:
                    fp.write(host_bytes)
                os.replace(tmp_dst, dst)
            except OSError:
                return bytes([GIT_ERR_GENERAL])
            cpm_norm = host_to_cpm_bytes(
                host_bytes, cfg.eol, filename=st.put_name
            )
            st.local_hashes[st.put_name] = (
                len(cpm_norm), crc32_u32(cpm_norm)
            )
            st.put_buf.clear()
            return bytes([GIT_OK])

        return bytes([GIT_ERR_BAD_CMD])

    def _handle_get_file(self, sid: int, data: bytes) -> bytes:
        if len(data) < 1:
            return bytes([GIT_ERR_BAD_CMD])
        sub = data[0]
        st = self._get_client(sid)

        if sub == 0:
            if len(data) < 2:
                return bytes([GIT_ERR_BAD_CMD])
            tlen = data[1]
            if len(data) < 2 + tlen + 11:
                return bytes([GIT_ERR_BAD_CMD])
            tag = data[2:2 + tlen].decode("ascii", errors="ignore").upper()
            fname = fcb11_to_name(data[2 + tlen:2 + tlen + 11])
            cfg, rc, msg = self._resolve_repo_for_client(sid, tag)
            if cfg is None:
                if rc == GIT_ERR_WRONG_DRIVE:
                    st.out_buf = (msg + "\r\n").encode("ascii", "ignore")
                    return self._wt_msg_resp(GIT_ERR_WRONG_DRIVE, msg)
                return bytes([rc])
            allow_tools = st.allow_tools and cfg.is_tools_repo
            if not is_eligible_cpm_83(fname, allow_tools=allow_tools):
                return bytes([GIT_ERR_NOT_FOUND])
            collisions = self.detect_collisions(
                self.discover_all_repos(), cur_du=cfg.drive or st.cur_du
            )
            if fname in collisions and tag in collisions[fname]:
                return bytes([GIT_ERR_COLLISION])
            rel = self._resolve_cpm_to_rel(
                cfg, fname, allow_tools=allow_tools
            )
            if rel is None:
                return bytes([GIT_ERR_NOT_FOUND])
            fpath = self._safe_sync_path(cfg, rel)
            if fpath is None or not os.path.isfile(fpath):
                return bytes([GIT_ERR_NOT_FOUND])
            try:
                with open(fpath, "rb") as fp:
                    st.get_buf = host_to_cpm_bytes(
                        fp.read(), cfg.eol, filename=fname
                    )
            except OSError:
                return bytes([GIT_ERR_GENERAL])
            bulk_cap = 0x00 if self.require_crypto else BULK_2K_CAP
            return (
                bytes([GIT_OK])
                + struct.pack("<II", len(st.get_buf), crc32_u32(st.get_buf))
                + bytes([bulk_cap])
            )

        if sub == 1:
            if len(data) < 5:
                return bytes([GIT_ERR_BAD_CMD])
            offset = struct.unpack_from("<I", data, 1)[0]
            chunk = st.get_buf[offset:offset + MAX_CHUNK_BYTES]
            flags = (
                FLAG_MORE_DATA
                if (offset + len(chunk) < len(st.get_buf))
                else 0
            )
            return bytes([GIT_OK, flags]) + chunk

        if sub == 2:
            if self.require_crypto:
                return bytes([GIT_ERR_AUTH])
            self._pending_bulk = ("get", sid)
            return bytes([GIT_OK])

        return bytes([GIT_ERR_BAD_CMD])

    def pop_pending_bulk(self) -> Optional[Tuple[str, int]]:
        """Returns and clears any pending raw bulk-transfer handoff."""
        pending = self._pending_bulk
        self._pending_bulk = None
        return pending

    @staticmethod
    def _fletcher16(data: bytes) -> Tuple[int, int]:
        s1 = 0
        s2 = 0
        for b in data:
            s1 = (s1 + b) & 0xFF
            s2 = (s2 + s1) & 0xFF
        return s1, s2

    @staticmethod
    def _read_bulk_ctrl(transport, timeout: float) -> Optional[int]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            rem = max(0.05, deadline - time.monotonic())
            b = transport.read_exact(1, timeout=min(rem, 0.5))
            if b is None:
                continue
            val = b[0]
            if val == 0xFF:
                continue
            return val
        return None

    def run_bulk_get(
        self, transport, sid: int, verbose: bool = False
    ) -> bool:
        """Streams st.get_buf to CP/M in 2 KB Fletcher-16 blocks."""
        st = self._get_client(sid)
        buf = st.get_buf
        ctrl = self._read_bulk_ctrl(transport, timeout=5.0)
        if ctrl != BULK_ACK:
            return False
        offset = 0
        while True:
            chunk = buf[offset:offset + BULK_BLOCK_SIZE]
            hdr = struct.pack("<BH", BULK_STX, len(chunk))
            if not chunk:
                transport.write_all(hdr)
                fin = self._read_bulk_ctrl(transport, timeout=5.0)
                return fin == BULK_ACK
            s1, s2 = self._fletcher16(hdr[1:] + chunk)
            frame = hdr + chunk + bytes([s1, s2])
            ok = False
            write_fn = getattr(transport, "write_bulk", transport.write_all)
            for _ in range(BULK_MAX_RETRIES):
                write_fn(frame)
                ans = self._read_bulk_ctrl(transport, timeout=8.0)
                if ans == BULK_ACK:
                    ok = True
                    break
                if ans == BULK_NAK:
                    if verbose:
                        print("[*] [GIT] BULK_GET NAK retry", flush=True)
                    continue
                return False
            if not ok:
                return False
            offset += len(chunk)

    def run_bulk_put(
        self, transport, sid: int, verbose: bool = False
    ) -> bool:
        """Receives 2 KB Fletcher-16 blocks from CP/M into st.put_buf."""
        st = self._get_client(sid)
        time.sleep(0.004)
        transport.write_all(bytes([BULK_ACK]))
        while True:
            retries = 0
            while retries < BULK_MAX_RETRIES:
                ctrl = self._read_bulk_ctrl(transport, timeout=8.0)
                if ctrl is None or ctrl == BULK_CAN:
                    return False
                if ctrl != BULK_STX:
                    continue
                lh = transport.read_exact(2, timeout=2.0)
                if lh is None:
                    retries += 1
                    transport.write_all(bytes([BULK_NAK]))
                    continue
                blen = lh[0] | (lh[1] << 8)
                if blen == 0:
                    transport.write_all(bytes([BULK_ACK]))
                    return True
                if blen > BULK_BLOCK_SIZE:
                    retries += 1
                    transport.write_all(bytes([BULK_NAK]))
                    continue
                body = transport.read_exact(blen + 2, timeout=5.0)
                if body is None:
                    retries += 1
                    transport.write_all(bytes([BULK_NAK]))
                    continue
                payload = body[:blen]
                s1, s2 = self._fletcher16(lh + payload)
                if body[blen] == s1 and body[blen + 1] == s2:
                    st.put_buf.extend(payload)
                    transport.write_all(bytes([BULK_ACK]))
                    break
                retries += 1
                if verbose:
                    print("[*] [GIT] BULK_PUT bad cks -> NAK", flush=True)
                transport.write_all(bytes([BULK_NAK]))
            else:
                transport.write_all(bytes([BULK_CAN]))
                return False

    def _handle_exec(self, sid: int, data: bytes) -> bytes:
        if len(data) < 1:
            return bytes([GIT_ERR_BAD_CMD])
        sub = data[0]
        st = self._get_client(sid)

        if sub == 0:
            # Body buffer upload: [sub=0, reset_flag, chunk...]
            if len(data) < 2:
                return bytes([GIT_ERR_BAD_CMD])
            if data[1]:
                st.body_buf.clear()
            rem = MAX_BODY_BYTES - len(st.body_buf)
            if rem > 0:
                st.body_buf.extend(data[2:2 + rem])
            return bytes([GIT_OK])

        if sub == 1:
            # Run git command: [sub=1, flags, tag_len, tag..., cmd_ascii...]
            if len(data) < 3:
                return bytes([GIT_ERR_BAD_CMD])
            cflags = data[1]
            tlen = data[2]
            if len(data) < 3 + tlen:
                return bytes([GIT_ERR_BAD_CMD])
            tag = data[3:3 + tlen].decode("ascii", errors="ignore").upper()
            cmd_str = data[3 + tlen:].decode("utf-8", errors="ignore")

            cfg, rc, msg = self._resolve_repo_for_client(sid, tag)
            if cfg is None:
                if rc == GIT_ERR_WRONG_DRIVE:
                    st.out_buf = (msg + "\r\n").encode("ascii", "ignore")
                    return self._wt_msg_resp(GIT_ERR_WRONG_DRIVE, msg)
                return bytes([rc])
            ccp_upper = bool(cflags & 0x04)
            argv = self._validate_git_args(cmd_str, ccp_upper=ccp_upper)
            if argv is None:
                return bytes([GIT_ERR_BAD_CMD])
            if ccp_upper:
                argv = self._resolve_ccp_refs(cfg, argv)

            is_tools = cfg.is_tools_repo
            req_tools = bool(cflags & FLAG_EXEC_ALLOW_TOOLS)
            branch = self._current_branch(cfg).encode("ascii", errors="ignore")
            if req_tools and not is_tools:
                st.out_buf = (
                    b"Error: --TOOLS requires active repo CPMTOOLS "
                    b"(or ALLOW_TOOLS=1).\r\n"
                )
                return bytes([
                    GIT_OK, 1, FLAG_MORE_DATA, len(branch)
                ]) + branch

            allow_tools = req_tools and is_tools

            # Fail fast with clear Option A diagnostics for protected files
            if argv[0] == "add":
                for tok in argv[1:]:
                    if (
                        tok.startswith("-")
                        or tok in (".", "*")
                        or "*" in tok
                        or "?" in tok
                    ):
                        continue
                    bn = os.path.basename(tok).upper()
                    if is_always_protected(bn):
                        st.out_buf = (
                            f"Error: '{bn}' is a protected CP/NET-GIT "
                            f"control file and cannot be added.\r\n"
                        ).encode("ascii")
                        return bytes([
                            GIT_OK, 1, FLAG_MORE_DATA, len(branch)
                        ]) + branch
                    if is_protected_tool_file(bn) and not allow_tools:
                        st.out_buf = (
                            f"Error: '{bn}' is a protected CP/M tool file "
                            f"(use GIT --TOOLS on CPMTOOLS or an "
                            f"ALLOW_TOOLS=1 repo).\r\n"
                        ).encode("ascii")
                        return bytes([
                            GIT_OK, 1, FLAG_MORE_DATA, len(branch)
                        ]) + branch

            argv, path_err = self._expand_cpm_args(
                cfg, argv, allow_tools=allow_tools, ccp_upper=ccp_upper
            )
            if path_err is not None:
                st.out_buf = path_err.encode("ascii", errors="replace")
                return bytes([
                    GIT_OK, 128, FLAG_MORE_DATA, len(branch)
                ]) + branch

            pre_map, _ = self._disk_eligible_map(cfg, allow_tools=allow_tools)
            msg_tmp_path: Optional[str] = None
            revert_amend = False
            try:
                if (cflags & 0x01) and st.body_buf:
                    # Strip '#' comment lines from SE.COM GITMSG.TMP body
                    text = cpm_to_host_bytes(bytes(st.body_buf)).decode(
                        "utf-8", errors="replace"
                    )
                    kept = [
                        ln for ln in text.splitlines()
                        if not ln.lstrip().startswith("#")
                    ]
                    clean_body = "\n".join(kept).strip()
                    has_msg_flag = any(
                        a in ("-F", "-m", "--file", "--message")
                        or a.startswith(
                            ("-F", "-m", "--file=", "--message=")
                        )
                        for a in argv[1:]
                    )
                    has_rev_skip = any(
                        a in (
                            "-n", "--no-commit", "--no-edit", "--abort",
                            "--continue", "--skip", "--quit", "-h", "--help",
                        )
                        for a in argv[1:]
                    )
                    has_mrg_skip = any(
                        a in (
                            "--ff-only", "--no-commit", "--no-edit",
                            "--squash", "--abort", "--continue", "--quit",
                            "-h", "--help",
                        )
                        for a in argv[1:]
                    )
                    if (
                        clean_body
                        and argv[0] in ("commit", "tag")
                        and not has_msg_flag
                    ):
                        fd, msg_tmp_path = tempfile.mkstemp(
                            prefix="cpnet_gitmsg_"
                        )
                        with os.fdopen(fd, "w", encoding="utf-8") as fp:
                            fp.write(clean_body + "\n")
                        argv = [argv[0], "-F", msg_tmp_path] + argv[1:]
                    elif (
                        clean_body
                        and argv[0] == "merge"
                        and not has_msg_flag
                        and not has_mrg_skip
                    ):
                        fd, msg_tmp_path = tempfile.mkstemp(
                            prefix="cpnet_gitmsg_"
                        )
                        with os.fdopen(fd, "w", encoding="utf-8") as fp:
                            fp.write(clean_body + "\n")
                        mrg_args = [
                            a for a in argv[1:] if a not in ("-e", "--edit")
                        ]
                        argv = ["merge", "-F", msg_tmp_path] + mrg_args
                    elif (
                        clean_body
                        and argv[0] == "revert"
                        and not has_rev_skip
                    ):
                        fd, msg_tmp_path = tempfile.mkstemp(
                            prefix="cpnet_gitmsg_"
                        )
                        with os.fdopen(fd, "w", encoding="utf-8") as fp:
                            fp.write(clean_body + "\n")
                        rev_args = [
                            a for a in argv[1:] if a not in ("-e", "--edit")
                        ]
                        argv = ["revert", "--no-edit"] + rev_args
                        revert_amend = True

                git_env = os.environ.copy()
                git_env["GIT_TERMINAL_PROMPT"] = "0"
                git_env["GIT_EDITOR"] = "false"
                git_env["EDITOR"] = "false"
                git_env["VISUAL"] = "false"
                git_env["GIT_PAGER"] = "cat"
                if argv[0] in (
                    "commit", "merge", "tag", "stash", "revert", "cherry-pick"
                ):
                    self._ensure_git_identity(cfg.repo_dir)

                self._ensure_control_files_excluded(cfg.repo_dir)

                res = subprocess.run(
                    ["git"] + argv,
                    cwd=cfg.repo_dir,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=False,
                    env=git_env,
                    timeout=30.0,
                    check=False,
                )
                combined = (res.stdout or b"") + (res.stderr or b"")
                exit_rc = res.returncode & 0xFF
                if revert_amend and res.returncode == 0 and msg_tmp_path:
                    amend_res = subprocess.run(
                        ["git", "commit", "--amend", "-F", msg_tmp_path],
                        cwd=cfg.repo_dir,
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        text=False,
                        env=git_env,
                        timeout=30.0,
                        check=False,
                    )
                    combined = (
                        (amend_res.stdout or b"") + (amend_res.stderr or b"")
                    )
                    exit_rc = amend_res.returncode & 0xFF
                combined = combined.replace(b"\r\n", b"\n").replace(
                    b"\n", b"\r\n"
                )
                st.out_buf = combined[:MAX_OUT_BYTES]
            except subprocess.TimeoutExpired:
                st.out_buf = b"git command timed out (30s)\r\n"
                exit_rc = 124
            except OSError as exc:
                st.out_buf = f"git exec error: {exc}\r\n".encode("ascii")
                exit_rc = 127
            finally:
                if msg_tmp_path and os.path.exists(msg_tmp_path):
                    try:
                        os.remove(msg_tmp_path)
                    except OSError:
                        pass
                if (cflags & 0x02) or (exit_rc == 0 and (cflags & 0x01)):
                    st.body_buf.clear()

            post_map, _ = self._disk_eligible_map(
                cfg, allow_tools=allow_tools
            )
            out_flags = 0
            if len(st.out_buf) > 0:
                out_flags |= FLAG_MORE_DATA
            # git add only stages already-uploaded files; never trigger a
            # redundant post-sync download when working tree bytes match
            # CP/M (Bug 2.1.66).
            mutated = False
            if argv[0] != "add" and post_map != pre_map:
                mutated = True
            elif (
                exit_rc == 0
                and (
                    (argv[0] == "reset" and "--hard" in argv[1:])
                    or (
                        argv[0] == "restore"
                        and "--staged" not in argv[1:]
                        and "-S" not in argv[1:]
                    )
                )
            ):
                mutated = True
            elif (
                exit_rc == 0
                and argv[0] in ("checkout", "switch", "restore", "reset",
                                "pull")
                and post_map != st.local_hashes
            ):
                mutated = True
            if (
                not mutated
                and exit_rc == 0
                and is_tools
                and not allow_tools
                and argv[0] in ("checkout", "switch", "restore", "reset",
                                "pull", "merge")
            ):
                all_post, _ = self._disk_eligible_map(cfg, allow_tools=True)
                for fn, hpair in all_post.items():
                    if not is_protected_tool_file(fn):
                        continue
                    loc = st.prot_local_hashes.get(fn)
                    if loc is None or loc != hpair:
                        mutated = True
                        break
            if mutated:
                out_flags |= FLAG_EXEC_MUTATED
            collisions = self.detect_collisions(
                self.discover_all_repos(), cur_du=cfg.drive or st.cur_du
            )
            if collisions:
                out_flags |= FLAG_EXEC_COLLISIONS

            branch = self._current_branch(cfg).encode("ascii", errors="ignore")
            return bytes([
                GIT_OK, exit_rc, out_flags, len(branch)
            ]) + branch

        return bytes([GIT_ERR_BAD_CMD])

    def _handle_read_out(self, sid: int, data: bytes) -> bytes:
        if len(data) < 2:
            return bytes([GIT_ERR_BAD_CMD])
        offset = struct.unpack_from("<H", data, 0)[0]
        st = self._get_client(sid)
        total = len(st.out_buf)
        chunk = st.out_buf[offset:offset + MAX_CHUNK_BYTES]
        flags = FLAG_MORE_DATA if (offset + len(chunk) < total) else 0
        return bytes([GIT_OK, flags]) + struct.pack("<H", total) + chunk

    def _handle_init_repo(self, sid: int, data: bytes) -> bytes:
        if len(data) < 3:
            return bytes([GIT_ERR_BAD_CMD])
        tlen = data[0]
        if len(data) < 2 + tlen:
            return bytes([GIT_ERR_BAD_CMD])
        tag = data[1:1 + tlen].decode("ascii", errors="ignore").upper()
        nlen = data[1 + tlen]
        if len(data) < 2 + tlen + nlen:
            return bytes([GIT_ERR_BAD_CMD])
        rname = data[2 + tlen:2 + tlen + nlen].decode("ascii", errors="ignore")
        pos = 2 + tlen + nlen
        drive_du = ""
        if pos < len(data):
            dlen = data[pos]
            pos += 1
            if pos + dlen > len(data):
                return bytes([GIT_ERR_BAD_CMD])
            raw_du = data[pos:pos + dlen].decode("ascii", errors="ignore")
            norm_du = normalize_drive_du(raw_du)
            if norm_du is None:
                return bytes([GIT_ERR_BAD_CMD])
            drive_du = norm_du
        if not TAG_RE.match(tag) or not REPO_NAME_RE.match(rname):
            return bytes([GIT_ERR_BAD_REPO])
        if rname in (".", "..") or "/" in rname or "\\" in rname:
            return bytes([GIT_ERR_BAD_REPO])

        os.makedirs(self.git_root, exist_ok=True)
        target = self._safe_join_root(rname)
        if target is None:
            return bytes([GIT_ERR_BAD_REPO])
        existing = self.discover_repos().get(tag)
        if (existing is not None
                and os.path.abspath(existing.repo_dir)
                != os.path.abspath(target)):
            return bytes([GIT_ERR_BAD_REPO])
        cfg_path = os.path.join(target, "CONFIG.GIT")
        if os.path.exists(cfg_path):
            target_cfg = self._parse_repo_config(target)
            if (
                target_cfg is not None
                and not target_cfg.matches_machine(self.machine)
            ):
                return bytes([GIT_ERR_BAD_REPO])
        try:
            os.makedirs(target, exist_ok=True)
            res = subprocess.run(
                ["git", "init", "-b", "main"],
                cwd=target,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=15.0,
                check=False,
            )
            if res.returncode != 0:
                return bytes([GIT_ERR_GENERAL])
            self._ensure_git_identity(target)
            if not os.path.exists(cfg_path):
                init_lines = [f"[{tag}]", "EOL=CRLF", "AUTOSYNC=1"]
                if self.machine:
                    init_lines.append(f"MACHINES={self.machine}")
                with open(cfg_path, "w", encoding="ascii") as fp:
                    fp.write("\n".join(init_lines) + "\n")
            self._ensure_control_files_excluded(target)
            if drive_du:
                gd = self._resolve_git_dir(target)
                if gd:
                    self._save_bind_json(gd, tag, drive_du, "")
        except (OSError, subprocess.TimeoutExpired):
            return bytes([GIT_ERR_GENERAL])
        return bytes([GIT_OK])

    def _ensure_git_identity(self, repo_dir: str) -> None:
        """Seed repo-local user.name/email only if unset in git config."""
        fallback_user = ""
        if self._term_service is not None:
            fallback_user = getattr(self._term_service, "shell_user", "") or ""
        if not fallback_user:
            fallback_user = os.environ.get("USER") or "rc2014"
        defaults = (
            ("user.name", fallback_user),
            ("user.email", f"{fallback_user}@rc2014.local"),
        )
        for key, val in defaults:
            chk = subprocess.run(
                ["git", "config", "--get", key],
                cwd=repo_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
            if chk.returncode != 0 or not chk.stdout.strip():
                subprocess.run(
                    ["git", "config", key, val],
                    cwd=repo_dir,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                    check=False,
                )

    def _expand_cpm_args(
        self,
        cfg: RepoConfig,
        argv: List[str],
        allow_tools: bool = False,
        ccp_upper: bool = False,
    ) -> Tuple[List[str], Optional[str]]:
        """Expands CP/M wildcards and maps 8.3/SUBDIR paths to host paths."""
        if len(argv) < 2:
            return argv, None
        sub = argv[0]
        path_cmds = {
            "add", "diff", "log", "rm", "restore", "blame",
            "show", "mv", "checkout", "reset", "status",
        }
        if sub not in path_cmds:
            return argv, None

        active_map, _ = self._resolve_repo_files(cfg, allow_tools=allow_tools)
        candidates: Dict[str, str] = {}
        if cfg.map_names:
            persisted = self._load_persisted_map(cfg)
            for rel, cpm in persisted.items():
                candidates.setdefault(cpm.upper(), rel)
        for cpm, rel in active_map.items():
            candidates[cpm.upper()] = rel

        # Include newly uploaded eligible 8.3 files in sync_dir for add/status
        if sub in ("add", "status") and os.path.isdir(cfg.sync_dir):
            try:
                for fname in sorted(os.listdir(cfg.sync_dir)):
                    if not is_eligible_cpm_83(fname, allow_tools=allow_tools):
                        continue
                    fpath = os.path.join(cfg.sync_dir, fname)
                    if os.path.isfile(fpath):
                        candidates.setdefault(fname.upper(), fname)
            except OSError:
                pass

        val_flags = {
            "-m", "-n", "--message", "--file", "--max-count", "--author",
            "--grep", "--format", "--pretty", "--since", "--until", "-b", "-c",
        }
        val_flags_cs = {"-S", "-G", "-U", "-F"}
        out = [sub]
        after_dd = False
        skip_next = False
        for tok in argv[1:]:
            if tok == "--":
                after_dd = True
                out.append(tok)
                continue
            if skip_next:
                skip_next = False
                out.append(tok)
                continue
            if not after_dd and tok.startswith("-"):
                out.append(tok)
                if tok.lower() in val_flags or (
                    not ccp_upper and tok in val_flags_cs
                ):
                    skip_next = True
                continue

            if (
                ("*" in tok or "?" in tok)
                and "/" not in tok
                and "\\" not in tok
            ):
                matched: List[str] = []
                seen: Set[str] = set()
                for cpm_k, rel in sorted(candidates.items()):
                    if _cpm_wildcard_match(tok, cpm_k):
                        full_rel = (
                            f"{cfg.subdir}/{rel}" if cfg.subdir else rel
                        )
                        if full_rel not in seen:
                            seen.add(full_rel)
                            matched.append(full_rel)
                if not matched:
                    return (
                        argv,
                        f"fatal: pathspec '{tok}' did not match any "
                        f"eligible CP/M files\r\n",
                    )
                out.extend(matched)
                continue

            if cfg.map_names:
                key = tok.upper() if ccp_upper else tok
                rel = candidates.get(key)
                if rel is None and not ccp_upper:
                    rel = candidates.get(tok.upper())
                if rel is not None:
                    full_rel = f"{cfg.subdir}/{rel}" if cfg.subdir else rel
                    out.append(full_rel)
                    continue
                if (
                    cfg.subdir
                    and is_eligible_cpm_83(
                        tok.upper(), allow_tools=allow_tools
                    )
                    and os.path.isfile(
                        os.path.join(cfg.sync_dir, tok.upper())
                    )
                ):
                    out.append(f"{cfg.subdir}/{tok.upper()}")
                    continue
                out.append(tok)
                continue

            # MAP_NAMES=0: resolve SUBDIR-prefixed or case-folded 8.3 files
            up = tok.upper()
            if cfg.subdir and up in candidates:
                out.append(f"{cfg.subdir}/{candidates[up]}")
                continue
            if (
                not cfg.subdir
                and not ccp_upper
                and up in candidates
                and not os.path.exists(os.path.join(cfg.sync_dir, tok))
            ):
                out.append(candidates[up])
                continue
            out.append(tok)
        return out, None

    def _ensure_git_info_exclude(self, repo_dir: str, entry: str) -> None:
        """Adds an entry to common .git/info/exclude so files stay untracked."""
        common_dir = self._resolve_common_git_dir(repo_dir)
        if not common_dir:
            common_dir = os.path.join(repo_dir, ".git")
        exc_path = os.path.join(common_dir, "info", "exclude")
        try:
            os.makedirs(os.path.dirname(exc_path), exist_ok=True)
            existing = ""
            if os.path.isfile(exc_path):
                with open(
                    exc_path, "r", encoding="utf-8", errors="ignore"
                ) as f:
                    existing = f.read()
            lines = [ln.strip() for ln in existing.splitlines()]
            if entry not in lines:
                with open(exc_path, "a", encoding="utf-8") as f:
                    if existing and not existing.endswith("\n"):
                        f.write("\n")
                    f.write(entry + "\n")
        except OSError:
            pass

    def _ensure_control_files_excluded(self, repo_dir: str) -> None:
        """Excludes CP/NET-GIT control files in .git/info/exclude."""
        for name in sorted(ALWAYS_PROTECTED_FILES):
            self._ensure_git_info_exclude(repo_dir, name)

    def _handle_clone(self, sid: int, data: bytes) -> bytes:
        """Handles FNC_GIT_CLONE (0x28): URL_APPEND, START, POLL, CANCEL."""
        if len(data) < 1:
            return bytes([GIT_ERR_BAD_CMD])
        sub = data[0]
        st = self._get_client(sid)

        if sub == 0:
            # URL_APPEND: [0, reset_flag, chunk...]
            if len(data) < 2:
                return bytes([GIT_ERR_BAD_CMD])
            if data[1]:
                st.clone_url_buf.clear()
            chunk = data[2:]
            if len(st.clone_url_buf) + len(chunk) > MAX_CLONE_URL_BYTES:
                st.clone_url_buf.clear()
                return bytes([GIT_ERR_BAD_CMD])
            st.clone_url_buf.extend(chunk)
            return bytes([GIT_OK])

        if sub == 1:
            # CLONE_START: [1, flags, depth, tlen, tag..., nlen, rname...,
            #               slen, subdir...]
            if len(data) < 6:
                return bytes([GIT_ERR_BAD_CMD])
            flags = data[1]
            depth = data[2]
            pos = 3
            tlen = data[pos]
            pos += 1
            if pos + tlen + 1 > len(data):
                return bytes([GIT_ERR_BAD_CMD])
            tag = data[pos:pos + tlen].decode("ascii", errors="ignore").upper()
            pos += tlen
            nlen = data[pos]
            pos += 1
            if pos + nlen + 1 > len(data):
                return bytes([GIT_ERR_BAD_CMD])
            rname = data[pos:pos + nlen].decode("ascii", errors="ignore")
            pos += nlen
            slen = data[pos]
            pos += 1
            if pos + slen > len(data):
                return bytes([GIT_ERR_BAD_CMD])
            subdir_raw = data[pos:pos + slen].decode("ascii", errors="ignore")
            pos += slen
            drive_du = st.cur_du
            max_file_kb = DEFAULT_MAX_FILE_KB
            if pos < len(data):
                dlen = data[pos]
                pos += 1
                if pos + dlen > len(data):
                    return bytes([GIT_ERR_BAD_CMD])
                raw_du = data[pos:pos + dlen].decode("ascii", errors="ignore")
                pos += dlen
                if raw_du.strip():
                    norm_du = normalize_drive_du(raw_du)
                    if norm_du is None:
                        st.out_buf = (
                            b"Error: invalid --DRIVE value "
                            b"(use e.g. J0:, J1:, or ANY).\r\n"
                        )
                        return bytes([GIT_ERR_BAD_CMD])
                    drive_du = norm_du
            if pos + 2 <= len(data):
                raw_mkb = data[pos] | (data[pos + 1] << 8)
                pos += 2
                if raw_mkb != 0xFFFF:
                    max_file_kb = raw_mkb

            if not TAG_RE.match(tag):
                st.out_buf = b"Error: invalid repository tag.\r\n"
                return bytes([GIT_ERR_BAD_REPO])
            if not rname:
                rname = tag.lower()
            if (
                not REPO_NAME_RE.match(rname)
                or rname in (".", "..")
                or "/" in rname
                or "\\" in rname
            ):
                st.out_buf = b"Error: invalid repository directory name.\r\n"
                return bytes([GIT_ERR_BAD_REPO])

            subdir = ""
            if subdir_raw.strip():
                norm = os.path.normpath(subdir_raw.strip()).replace("\\", "/")
                if (
                    norm in (".", "")
                    or norm.startswith("/")
                    or norm.startswith("..")
                ):
                    st.out_buf = b"Error: invalid --SUBDIR path.\r\n"
                    return bytes([GIT_ERR_BAD_CMD])
                subdir = norm

            raw_url = st.clone_url_buf.decode("utf-8", errors="ignore")
            st.clone_url_buf.clear()
            url = validate_clone_url(
                raw_url, ccp_upper=bool(flags & CLONE_URL_CCP_UPPER)
            )
            if url is None:
                st.out_buf = (
                    b"Error: unsupported or unsafe remote URL "
                    b"(allowed: https://, http://, ssh://, git@).\r\n"
                )
                return bytes([GIT_ERR_BAD_CMD])

            os.makedirs(self.git_root, exist_ok=True)
            target = self._safe_join_root(rname)
            if target is None:
                st.out_buf = b"Error: target path escapes git-root.\r\n"
                return bytes([GIT_ERR_BAD_REPO])
            if os.path.exists(target):
                st.out_buf = (
                    f"Error: repo directory '{rname}' already exists.\r\n"
                ).encode("ascii", errors="ignore")
                return bytes([GIT_ERR_BAD_REPO])

            repos = self.discover_repos()
            if tag in repos:
                st.out_buf = (
                    f"Error: repo tag '[{tag}]' already registered.\r\n"
                ).encode("ascii", errors="ignore")
                return bytes([GIT_ERR_BAD_REPO])

            job_id = st.next_job_id
            st.next_job_id = (st.next_job_id % 250) + 1
            job = _CloneJob(
                job_id=job_id,
                tag=tag,
                rname=rname,
                url=url,
                subdir=subdir,
                flags=flags,
                depth=max(1, depth),
                target_dir=target,
                drive=drive_du,
                max_file_kb=max_file_kb,
            )
            st.clone_jobs[job_id] = job
            t = threading.Thread(
                target=self._run_clone_job,
                args=(st, job),
                name=f"CPNET-Clone-{job_id}",
                daemon=True,
            )
            t.start()
            return bytes([GIT_OK, job_id])

        if sub == 2:
            # CLONE_POLL: [2, job_id]
            if len(data) < 2:
                return bytes([GIT_ERR_BAD_CMD])
            job_id = data[1]
            job = st.clone_jobs.get(job_id)
            if job is None:
                return bytes([GIT_ERR_NOT_FOUND])
            with job.lock:
                state = job.state
                stage = job.stage
                msg_b = job.message.encode("ascii", errors="ignore")[:96]
                out_b = job.output
            if state != CLONE_STATE_RUNNING:
                st.out_buf = out_b[:MAX_OUT_BYTES]
            return bytes([GIT_OK, state, stage, len(msg_b)]) + msg_b

        if sub == 3:
            # CLONE_CANCEL: [3, job_id]
            if len(data) < 2:
                return bytes([GIT_ERR_BAD_CMD])
            job_id = data[1]
            job = st.clone_jobs.get(job_id)
            if job is None:
                return bytes([GIT_OK])
            with job.lock:
                job.cancelled = True
                proc = job.proc
                job.state = CLONE_STATE_DONE_ERR
                job.message = "Clone cancelled."
                job.output = b"Clone cancelled by user.\r\n"
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
            return bytes([GIT_OK])

        return bytes([GIT_ERR_BAD_CMD])

    def _cleanup_clone_dir(self, target_dir: str) -> None:
        """Safely removes an incomplete cloned directory inside git_root."""
        if not target_dir or not self.git_root:
            return
        root_real = os.path.realpath(self.git_root)
        cand = os.path.realpath(target_dir)
        if cand != root_real and cand.startswith(root_real + os.sep):
            shutil.rmtree(cand, ignore_errors=True)

    def _check_checkout_quota(
        self, target_dir: str
    ) -> Tuple[bool, int, int]:
        """Verifies cloned tree stays within file-count and byte quotas."""
        entries = 0
        total_bytes = 0
        for root, dirs, files in os.walk(target_dir):
            if ".git" in dirs:
                dirs.remove(".git")
            for fn in files:
                entries += 1
                if entries > self.clone_max_entries:
                    return False, entries, total_bytes
                fpath = os.path.join(root, fn)
                if not os.path.islink(fpath):
                    try:
                        total_bytes += os.path.getsize(fpath)
                    except OSError:
                        pass
                if total_bytes > self.clone_max_bytes:
                    return False, entries, total_bytes
        return True, entries, total_bytes

    def _convert_repo_to_cpm_branch(
        self, job: _CloneJob, git_env: Dict[str, str]
    ) -> Tuple[bool, str]:
        """Creates local branch 'cpm' with git-mv flattened 8.3 names."""
        r_br = subprocess.run(
            ["git", "checkout", "-b", "cpm"],
            cwd=job.target_dir,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            env=git_env,
            timeout=15.0,
            check=False,
        )
        if r_br.returncode != 0:
            return False, f"git checkout -b cpm failed: {r_br.stderr.strip()}"

        r_ls = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=job.target_dir,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=False,
            env=git_env,
            timeout=15.0,
            check=False,
        )
        if r_ls.returncode != 0:
            return False, "git ls-files failed during convert"

        prefix = f"{job.subdir}/" if job.subdir else ""
        max_bytes = job.max_file_kb * 1024 if job.max_file_kb > 0 else 0
        conv_tools = (
            bool(job.flags & CLONE_ALLOW_TOOLS) or job.tag == CPMTOOLS_TAG
        )
        conv_no_dirs = bool(job.flags & CLONE_NO_DIRS)
        used: Set[str] = set()
        moved = 0
        skipped = 0
        kept_files: List[str] = []

        for raw_entry in sorted(
            e for e in r_ls.stdout.split(b"\x00") if e
        ):
            rel = raw_entry.decode("utf-8", errors="surrogateescape").strip()
            if not rel:
                continue
            sub_rel = rel
            if prefix:
                if not rel.startswith(prefix):
                    continue
                sub_rel = rel[len(prefix):]
            if conv_no_dirs and ("/" in sub_rel or "\\" in sub_rel):
                skipped += 1
                continue
            if _is_map_excluded_rel(sub_rel, allow_tools=conv_tools):
                skipped += 1
                continue
            fpath = os.path.join(job.target_dir, rel)
            if os.path.islink(fpath) or not os.path.isfile(fpath):
                skipped += 1
                continue
            try:
                if os.path.getsize(fpath) > max_bytes:
                    skipped += 1
                    continue
            except OSError:
                skipped += 1
                continue

            cpm_name = _alloc_cpm83(sub_rel, used, allow_tools=conv_tools)
            used.add(cpm_name)
            dst_rel = f"{prefix}{cpm_name}" if prefix else cpm_name
            if rel != dst_rel:
                r_mv = subprocess.run(
                    ["git", "mv", "--", rel, dst_rel],
                    cwd=job.target_dir,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    env=git_env,
                    timeout=15.0,
                    check=False,
                )
                if r_mv.returncode != 0:
                    return False, f"git mv {rel} failed: {r_mv.stderr.strip()}"
                moved += 1
            kept_files.append(dst_rel)

        if job.flags & CLONE_CRLF_COMMIT:
            for dst_rel in kept_files:
                fpath = os.path.join(job.target_dir, dst_rel)
                try:
                    with open(fpath, "rb") as fp:
                        raw = fp.read()
                    bn = os.path.basename(dst_rel)
                    if not is_binary_file(raw, bn):
                        conv = host_to_cpm_bytes(raw, "CRLF", bn)
                        if conv != raw:
                            with open(fpath, "wb") as fp:
                                fp.write(conv)
                            subprocess.run(
                                ["git", "add", "--", dst_rel],
                                cwd=job.target_dir,
                                stdin=subprocess.DEVNULL,
                                capture_output=True,
                                env=git_env,
                                timeout=10.0,
                                check=False,
                            )
                except OSError:
                    pass

        cfg_path = os.path.join(job.target_dir, "CONFIG.GIT")
        subdir_line = f"SUBDIR={job.subdir}\n" if job.subdir else ""
        tools_line = (
            "ALLOW_TOOLS=1\n" if (job.flags & CLONE_ALLOW_TOOLS) else ""
        )
        nodirs_line = "NO_DIRS=1\n" if conv_no_dirs else ""
        machines_line = (
            f"MACHINES={self.machine}\n" if self.machine else ""
        )
        with open(cfg_path, "w", encoding="ascii") as fp:
            fp.write(
                f"[{job.tag}]\nEOL=CRLF\nAUTOSYNC=1\n"
                f"{subdir_line}{tools_line}{nodirs_line}{machines_line}"
                f"MAP_NAMES=0\nCLONE_MODE=CONVERT\n"
            )
        subprocess.run(
            ["git", "add", "CONFIG.GIT"],
            cwd=job.target_dir,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            env=git_env,
            timeout=10.0,
            check=False,
        )
        r_ci = subprocess.run(
            [
                "git", "commit", "-m",
                "chore(cpm): convert filenames to CP/M 8.3",
            ],
            cwd=job.target_dir,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            env=git_env,
            timeout=15.0,
            check=False,
        )
        if r_ci.returncode != 0:
            return False, f"git commit failed: {r_ci.stderr.strip()}"

        msg = (
            f"Cloned {job.url} -> [{job.tag}] (branch cpm): "
            f"{len(kept_files)} files ({moved} renamed), {skipped} skipped.\r\n"
        )
        return True, msg

    def _run_clone_job(self, st: _ClientGitState, job: _CloneJob) -> None:
        """Background thread executing git clone + map/convert pipeline."""
        git_env = os.environ.copy()
        git_env["GIT_TERMINAL_PROMPT"] = "0"
        git_env["GIT_LFS_SKIP_SMUDGE"] = "1"
        git_env["GIT_EDITOR"] = "false"
        git_env["EDITOR"] = "false"
        git_env["VISUAL"] = "false"
        git_env["GIT_PAGER"] = "cat"

        cmd = ["git", "clone", "--progress"]
        if not (job.flags & CLONE_FULL_HISTORY):
            cmd.extend(["--depth", str(max(1, job.depth))])
        cmd.extend(["--", job.url, job.target_dir])

        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=git_env,
            )
            with job.lock:
                job.proc = proc
            deadline = time.monotonic() + self.clone_timeout
            while proc.poll() is None:
                with job.lock:
                    if job.cancelled:
                        proc.terminate()
                        try:
                            proc.wait(timeout=3.0)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                        self._cleanup_clone_dir(job.target_dir)
                        return
                if time.monotonic() > deadline:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    self._cleanup_clone_dir(job.target_dir)
                    with job.lock:
                        job.state = CLONE_STATE_DONE_ERR
                        job.message = "Clone timed out."
                        job.output = (
                            f"Error: git clone timed out "
                            f"({int(self.clone_timeout)}s).\r\n"
                        ).encode("ascii")
                    return
                time.sleep(0.05)

            out_raw, err_raw = proc.communicate(timeout=5.0)
            with job.lock:
                if job.cancelled:
                    self._cleanup_clone_dir(job.target_dir)
                    return

            if proc.returncode != 0:
                raw_err = (out_raw or b"") + (err_raw or b"")
                # Fallback automatically if remote is dumb HTTP without shallow
                if (
                    not (job.flags & CLONE_FULL_HISTORY)
                    and b"does not support shallow" in raw_err.lower()
                ):
                    self._cleanup_clone_dir(job.target_dir)
                    fb_cmd = [
                        "git", "clone", "--progress", "--",
                        job.url, job.target_dir,
                    ]
                    fb_res = subprocess.run(
                        fb_cmd,
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        text=False,
                        env=git_env,
                        timeout=self.clone_timeout,
                        check=False,
                    )
                    if fb_res.returncode == 0:
                        proc = fb_res  # type: ignore[assignment]
                        out_raw = fb_res.stdout
                        err_raw = fb_res.stderr
                    else:
                        raw_err = (fb_res.stdout or b"") + (
                            fb_res.stderr or b""
                        )
                if proc.returncode != 0:
                    self._cleanup_clone_dir(job.target_dir)
                    combined = raw_err.replace(b"\r\n", b"\n").replace(
                        b"\n", b"\r\n"
                    )
                    with job.lock:
                        job.state = CLONE_STATE_DONE_ERR
                        job.message = (
                            f"git clone failed (rc={proc.returncode})."
                        )
                        job.output = combined or b"Error: git clone failed.\r\n"
                    return

            ok_quota, n_ent, n_bytes = self._check_checkout_quota(
                job.target_dir
            )
            if not ok_quota:
                self._cleanup_clone_dir(job.target_dir)
                with job.lock:
                    job.state = CLONE_STATE_DONE_ERR
                    job.message = "Repo exceeds checkout quota."
                    job.output = (
                        f"Error: cloned repo exceeds quota "
                        f"({n_ent} files, {n_bytes} bytes).\r\n"
                    ).encode("ascii")
                return

            if job.subdir:
                sdir = os.path.join(job.target_dir, job.subdir)
                if not os.path.isdir(sdir):
                    # Case-insensitive fallback for CP/M CCP uppercased SUBDIR
                    cur = job.target_dir
                    resolved_parts: List[str] = []
                    matched = True
                    for part in job.subdir.split("/"):
                        try:
                            hits = [
                                e for e in sorted(os.listdir(cur))
                                if e.lower() == part.lower()
                                and os.path.isdir(os.path.join(cur, e))
                            ]
                        except OSError:
                            hits = []
                        if not hits:
                            matched = False
                            break
                        resolved_parts.append(hits[0])
                        cur = os.path.join(cur, hits[0])
                    if matched and resolved_parts:
                        job.subdir = "/".join(resolved_parts)
                        sdir = cur
                if not os.path.isdir(sdir):
                    self._cleanup_clone_dir(job.target_dir)
                    with job.lock:
                        job.state = CLONE_STATE_DONE_ERR
                        job.message = "SUBDIR not found in repo."
                        job.output = (
                            f"Error: SUBDIR '{job.subdir}' not found.\r\n"
                        ).encode("ascii", errors="ignore")
                    return

            self._ensure_git_identity(job.target_dir)

            if job.flags & CLONE_CONVERT_BRANCH:
                with job.lock:
                    job.stage = CLONE_STAGE_CONVERTING
                    job.message = "Converting to CP/M 8.3..."
                ok_cv, summary = self._convert_repo_to_cpm_branch(job, git_env)
                if not ok_cv:
                    self._cleanup_clone_dir(job.target_dir)
                    with job.lock:
                        job.state = CLONE_STATE_DONE_ERR
                        job.message = "Convert failed."
                        job.output = (f"Error: {summary}\r\n").encode(
                            "ascii", errors="ignore"
                        )
                    return
                if job.drive:
                    gd = self._resolve_git_dir(job.target_dir)
                    if gd:
                        self._save_bind_json(gd, job.tag, job.drive, "")
                with job.lock:
                    job.state = CLONE_STATE_DONE_OK
                    job.stage = CLONE_STAGE_DONE
                    job.message = "Clone & convert complete."
                    job.output = summary.encode("ascii", errors="ignore")
                return

            with job.lock:
                job.stage = CLONE_STAGE_MAPPING
                job.message = "Mapping files..."

            map_names = bool(job.flags & CLONE_MAP_NAMES)
            allow_tools_opt = bool(job.flags & CLONE_ALLOW_TOOLS)
            no_dirs_opt = bool(job.flags & CLONE_NO_DIRS)
            cfg_lines = [f"[{job.tag}]"]
            if job.subdir:
                cfg_lines.append(f"SUBDIR={job.subdir}")
            cfg_lines.append("EOL=CRLF")
            cfg_lines.append("AUTOSYNC=1")
            if allow_tools_opt:
                cfg_lines.append("ALLOW_TOOLS=1")
            if no_dirs_opt:
                cfg_lines.append("NO_DIRS=1")
            if self.machine:
                cfg_lines.append(f"MACHINES={self.machine}")
            if map_names:
                cfg_lines.append("MAP_NAMES=1")
                cfg_lines.append(f"MAX_FILE_KB={job.max_file_kb}")
                cfg_lines.append("CLONE_MODE=MAP")
            cfg_path = os.path.join(job.target_dir, "CONFIG.GIT")
            with open(cfg_path, "w", encoding="ascii") as fp:
                fp.write("\n".join(cfg_lines) + "\n")
            self._ensure_git_info_exclude(job.target_dir, "CONFIG.GIT")
            if job.drive:
                gd = self._resolve_git_dir(job.target_dir)
                if gd:
                    self._save_bind_json(gd, job.tag, job.drive, "")

            cfg = self._parse_repo_config(job.target_dir)
            n_mapped = 0
            n_skipped = 0
            if cfg is not None:
                file_map, n_skipped = self._resolve_repo_files(
                    cfg, allow_tools=cfg.is_tools_repo
                )
                n_mapped = len(file_map)
            mode_lbl = "MAP" if map_names else "STRICT-8.3"
            if cfg is not None and cfg.is_tools_repo:
                mode_lbl += "+TOOLS"
            if no_dirs_opt:
                mode_lbl += "+NO-DIRS"
            bind_lbl = (
                f"bound to {job.drive}" if job.drive else "unbound (ANY)"
            )
            summary = (
                f"Cloned {job.url} -> [{job.tag}] ({mode_lbl}, {bind_lbl}): "
                f"{n_mapped} files ready, {n_skipped} skipped.\r\n"
            )
            with job.lock:
                job.state = CLONE_STATE_DONE_OK
                job.stage = CLONE_STAGE_DONE
                job.message = "Clone complete."
                job.output = summary.encode("ascii", errors="ignore")
        except Exception as exc:
            self._cleanup_clone_dir(job.target_dir)
            with job.lock:
                job.state = CLONE_STATE_DONE_ERR
                job.message = "Clone error."
                job.output = f"Error: clone exception: {exc}\r\n".encode(
                    "ascii", errors="ignore"
                )

    # -----------------------------------------------------------------
    # Transparent Worktree & Drive/User Binding (FNC=0x29, v1.3)
    # -----------------------------------------------------------------
    @staticmethod
    def _wt_msg_resp(rc: int, msg: str) -> bytes:
        msg_b = msg.encode("ascii", errors="ignore")[:96]
        return bytes([rc, len(msg_b)]) + msg_b

    @staticmethod
    def _validate_branch_name(repo_dir: str, branch: str) -> bool:
        """Validates branch name via git check-ref-format --branch."""
        if not branch or branch.startswith("-") or len(branch) > 64:
            return False
        for ch in branch:
            oc = ord(ch)
            if oc < 0x21 or oc >= 0x7F:
                return False
        try:
            res = subprocess.run(
                ["git", "check-ref-format", "--branch", branch],
                cwd=repo_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
            return res.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def _resolve_wt_branch(
        self, repo_dir: str, raw_branch: str, flags: int
    ) -> str:
        """Resolves CCP-uppercased branch names for WT_ADD."""
        branch = raw_branch.strip()
        if not branch or not (flags & WT_CCP_UPPER) or not branch.isupper():
            return branch
        if not (flags & WT_CREATE_BRANCH):
            try:
                res = subprocess.run(
                    [
                        "git", "for-each-ref",
                        "--format=%(refname:short)", "refs/heads",
                    ],
                    cwd=repo_dir,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                    check=False,
                )
                if res.returncode == 0:
                    want = branch.lower()
                    for line in res.stdout.splitlines():
                        br = line.strip()
                        if br.lower() == want:
                            return br
            except (OSError, subprocess.TimeoutExpired):
                pass
        return branch.lower()

    @staticmethod
    def _branch_exists_local(repo_dir: str, branch: str) -> bool:
        try:
            res = subprocess.run(
                [
                    "git", "show-ref", "--verify", "--quiet",
                    f"refs/heads/{branch}",
                ],
                cwd=repo_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=5.0,
                check=False,
            )
            return res.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    @staticmethod
    def _first_error_line(raw: bytes, fallback: str) -> str:
        text = raw.decode("ascii", errors="ignore")
        for ln in text.splitlines():
            s = ln.strip()
            if s:
                return s[:96]
        return fallback

    def _handle_worktree(self, sid: int, data: bytes) -> bytes:
        """Handles FNC_GIT_WORKTREE (0x29): ADD, LIST, REMOVE, BIND, SET_DU."""
        if len(data) < 1:
            return self._wt_msg_resp(GIT_ERR_BAD_CMD, "Malformed request.")
        sub = data[0]
        st = self._get_client(sid)

        if sub == 4:
            # WT_SET_DU: [4, dlen, du]
            if len(data) < 2:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD, "Malformed WT_SET_DU request."
                )
            dlen = data[1]
            if len(data) < 2 + dlen:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD, "Truncated WT_SET_DU drive."
                )
            raw_du = data[2:2 + dlen].decode("ascii", errors="ignore")
            norm_du = normalize_drive_du(raw_du)
            if norm_du is None:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD,
                    "Invalid drive/user (use e.g. J0:, J1:, or ANY).",
                )
            st.cur_du = norm_du
            return self._wt_msg_resp(
                GIT_OK, f"Drive set to {norm_du or 'ANY'}."
            )

        if sub == 0:
            # WT_ADD: [0, flags, slen, src, nlen, new, blen, br, dlen, du]
            # Option 1: linked worktrees share the primary tag (TAG, DRIVE).
            if len(data) < 6:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD, "Malformed WT_ADD request."
                )
            flags = data[1]
            pos = 2
            fields: List[str] = []
            for _ in range(4):
                if pos >= len(data):
                    return self._wt_msg_resp(
                        GIT_ERR_BAD_CMD, "Truncated WT_ADD request."
                    )
                flen = data[pos]
                pos += 1
                if pos + flen > len(data):
                    return self._wt_msg_resp(
                        GIT_ERR_BAD_CMD, "Truncated WT_ADD field."
                    )
                fields.append(
                    data[pos:pos + flen].decode("ascii", errors="ignore")
                )
                pos += flen
            src_tag = fields[0].strip().upper()
            new_tag = fields[1].strip().upper()
            raw_branch = fields[2].strip()
            raw_du = fields[3].strip()

            if not TAG_RE.match(src_tag):
                return self._wt_msg_resp(
                    GIT_ERR_BAD_REPO,
                    "Invalid repo tag (1-12 chars A-Z0-9_-).",
                )
            if new_tag and not TAG_RE.match(new_tag):
                return self._wt_msg_resp(
                    GIT_ERR_BAD_REPO,
                    "Invalid worktree tag (1-12 chars A-Z0-9_-).",
                )
            if new_tag and new_tag != src_tag:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_REPO,
                    f"Worktrees share source tag [{src_tag}] "
                    f"(use --DRIVE <DU>).",
                )

            all_repos = self.discover_all_repos()
            src_matches = [c for c in all_repos if c.tag == src_tag]
            src_cfg = next(
                (c for c in src_matches if not c.is_worktree),
                src_matches[0] if src_matches else None,
            )
            if src_cfg is None:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_REPO,
                    f"Source repo [{src_tag}] not found.",
                )

            du_norm = normalize_drive_du(raw_du)
            if du_norm is None:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD,
                    "Invalid drive/user (use e.g. J0:, J1:).",
                )
            if not du_norm:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD,
                    "Worktree requires a drive/user (e.g. --DRIVE J1:).",
                )
            if not src_cfg.drive:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD,
                    f"Bind primary [{src_tag}] first "
                    f"(GIT BIND {src_tag} <DU>).",
                )
            if any(
                c.tag == src_tag and c.drive == du_norm for c in all_repos
            ):
                return self._wt_msg_resp(
                    GIT_ERR_BAD_REPO,
                    f"Repo [{src_tag}] already bound to {du_norm}.",
                )

            wt_count = sum(1 for c in all_repos if c.is_worktree)
            if wt_count >= self.max_worktrees:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD,
                    f"Worktree quota reached (max {self.max_worktrees}).",
                )

            branch = self._resolve_wt_branch(
                src_cfg.repo_dir, raw_branch, flags
            )
            if not self._validate_branch_name(src_cfg.repo_dir, branch):
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD,
                    f"Invalid branch name: {branch}",
                )

            base_rname = f"{src_tag.lower()}__{du_norm[:-1].lower()}"
            rname = base_rname
            target = self._safe_join_root(rname)
            idx = 2
            while target is not None and os.path.exists(target) and idx < 99:
                rname = f"{base_rname}_{idx}"
                target = self._safe_join_root(rname)
                idx += 1
            if target is None:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_REPO, "Worktree path escapes git-root."
                )
            if os.path.exists(target):
                return self._wt_msg_resp(
                    GIT_ERR_BAD_REPO,
                    f"Directory '{rname}' already exists.",
                )

            src_files = set(
                self._resolve_repo_files(
                    src_cfg, allow_tools=src_cfg.is_tools_repo
                )[0].keys()
            )
            for ocfg in all_repos:
                if ocfg.drive not in ("", du_norm):
                    continue
                ofiles = set(
                    self._resolve_repo_files(
                        ocfg, allow_tools=ocfg.is_tools_repo
                    )[0].keys()
                )
                overlap = sorted(src_files & ofiles)
                if overlap:
                    return self._wt_msg_resp(
                        GIT_ERR_COLLISION,
                        f"Collision on {du_norm}: "
                        f"{overlap[0]} (with {ocfg.tag}).",
                    )

            git_env = os.environ.copy()
            git_env["GIT_TERMINAL_PROMPT"] = "0"
            git_env["GIT_EDITOR"] = "false"
            git_env["EDITOR"] = "false"
            git_env["VISUAL"] = "false"
            git_env["GIT_PAGER"] = "cat"

            if flags & WT_CREATE_BRANCH:
                cmd = ["git", "worktree", "add", "-b", branch, target]
            elif flags & WT_AUTO_BRANCH:
                if self._branch_exists_local(src_cfg.repo_dir, branch):
                    cmd = ["git", "worktree", "add", target, branch]
                else:
                    cmd = ["git", "worktree", "add", "-b", branch, target]
            else:
                cmd = ["git", "worktree", "add", target, branch]

            try:
                res = subprocess.run(
                    cmd,
                    cwd=src_cfg.repo_dir,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=False,
                    env=git_env,
                    timeout=30.0,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                self._cleanup_clone_dir(target)
                return self._wt_msg_resp(
                    GIT_ERR_GENERAL, f"git worktree error: {exc}"
                )

            if res.returncode != 0:
                self._cleanup_clone_dir(target)
                err_raw = (res.stderr or b"") + (res.stdout or b"")
                st.out_buf = err_raw.replace(b"\r\n", b"\n").replace(
                    b"\n", b"\r\n"
                )[:MAX_OUT_BYTES]
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD,
                    self._first_error_line(
                        err_raw, "git worktree add failed."
                    ),
                )

            wt_git_dir = self._resolve_git_dir(target)
            parent_tag = (
                src_cfg.parent_tag
                if (src_cfg.is_worktree and src_cfg.parent_tag)
                else src_cfg.tag
            )
            self._save_bind_json(wt_git_dir, src_tag, du_norm, parent_tag)
            self._ensure_control_files_excluded(target)

            msg = f"Worktree [{src_tag}] ({branch}) bound to {du_norm}."
            return self._wt_msg_resp(GIT_OK, msg)

        if sub == 1:
            # WT_LIST: [1, off_lo, off_hi]
            if len(data) < 3:
                return bytes([GIT_ERR_BAD_CMD])
            offset = struct.unpack_from("<H", data, 1)[0]
            if offset == 0 or not st.wt_list_buf:
                all_repos = self.discover_all_repos()
                lines: List[str] = []
                for cfg in all_repos:
                    drv = cfg.drive or "ANY"
                    br = self._current_branch(cfg)
                    role = "worktree" if cfg.is_worktree else "primary"
                    lines.append(
                        f"{cfg.tag:<12} {drv:<4} ({br}) [{role}]"
                    )
                if not lines:
                    lines.append("(no repositories registered)")
                st.wt_list_buf = (
                    "\r\n".join(lines) + "\r\n"
                ).encode("ascii", errors="ignore")
            total = len(st.wt_list_buf)
            chunk = st.wt_list_buf[offset:offset + MAX_CHUNK_BYTES]
            flags = FLAG_MORE_DATA if (offset + len(chunk) < total) else 0
            return (
                bytes([GIT_OK, flags]) + struct.pack("<H", total) + chunk
            )

        if sub == 2:
            # WT_REMOVE: [2, flags, tlen, tag, (optional) dlen, du]
            if len(data) < 3:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD, "Malformed WT_REMOVE request."
                )
            flags = data[1]
            tlen = data[2]
            pos = 3 + tlen
            if len(data) < pos:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD, "Truncated WT_REMOVE tag."
                )
            tag = data[3:pos].decode("ascii", errors="ignore").upper()
            du_req = ""
            if pos < len(data):
                dlen = data[pos]
                pos += 1
                if pos + dlen > len(data):
                    return self._wt_msg_resp(
                        GIT_ERR_BAD_CMD, "Truncated WT_REMOVE drive."
                    )
                raw_du = data[pos:pos + dlen].decode("ascii", errors="ignore")
                du_norm = normalize_drive_du(raw_du)
                if du_norm is None:
                    return self._wt_msg_resp(
                        GIT_ERR_BAD_CMD,
                        "Invalid drive/user (use e.g. J1:).",
                    )
                du_req = du_norm

            all_repos = self.discover_all_repos()
            matches = [c for c in all_repos if c.tag == tag]
            if not matches:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_REPO, f"Repo [{tag}] not found."
                )
            cfg: Optional[RepoConfig] = None
            if du_req:
                cfg = next((c for c in matches if c.drive == du_req), None)
                if cfg is None:
                    return self._wt_msg_resp(
                        GIT_ERR_BAD_REPO,
                        f"Repo [{tag}] not found on {du_req}.",
                    )
            else:
                wt_matches = [c for c in matches if c.is_worktree]
                if not wt_matches:
                    cfg = matches[0]
                elif st.cur_du:
                    cfg = next(
                        (c for c in wt_matches if c.drive == st.cur_du),
                        wt_matches[0] if len(wt_matches) == 1 else None,
                    )
                elif len(wt_matches) == 1:
                    cfg = wt_matches[0]
                if cfg is None:
                    return self._wt_msg_resp(
                        GIT_ERR_BAD_CMD,
                        f"Specify drive: GIT WORKTREE REMOVE {tag} <DU>.",
                    )

            if not cfg.is_worktree:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD,
                    "Cannot remove primary repo (worktrees only).",
                )
            root_real = os.path.realpath(self.git_root)
            wt_real = os.path.realpath(cfg.repo_dir)
            if wt_real == root_real or not wt_real.startswith(
                root_real + os.sep
            ):
                return self._wt_msg_resp(
                    GIT_ERR_BAD_REPO, "Worktree path escapes git-root."
                )
            common_dir = self._resolve_common_git_dir(
                cfg.repo_dir, cfg.git_dir
            )
            primary_dir = (
                os.path.dirname(common_dir) if common_dir else self.git_root
            )
            cmd = ["git", "worktree", "remove"]
            if flags & WT_FORCE:
                cmd.append("--force")
            cmd.append(cfg.repo_dir)
            try:
                res = subprocess.run(
                    cmd,
                    cwd=primary_dir,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=False,
                    timeout=30.0,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                return self._wt_msg_resp(
                    GIT_ERR_GENERAL, f"git worktree remove error: {exc}"
                )
            if res.returncode != 0:
                err_raw = (res.stderr or b"") + (res.stdout or b"")
                st.out_buf = err_raw.replace(b"\r\n", b"\n").replace(
                    b"\n", b"\r\n"
                )[:MAX_OUT_BYTES]
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD,
                    self._first_error_line(
                        err_raw, "git worktree remove failed."
                    ),
                )
            subprocess.run(
                ["git", "worktree", "prune"],
                cwd=primary_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=10.0,
                check=False,
            )
            drv_lbl = f" on {cfg.drive}" if cfg.drive else ""
            return self._wt_msg_resp(
                GIT_OK, f"Removed worktree [{tag}]{drv_lbl}."
            )

        if sub == 3:
            # WT_BIND: [3, tlen, tag, dlen, new_du, (optional) odlen, old_du]
            if len(data) < 3:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD, "Malformed WT_BIND request."
                )
            tlen = data[1]
            pos = 2
            if pos + tlen + 1 > len(data):
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD, "Truncated WT_BIND tag."
                )
            tag = data[pos:pos + tlen].decode("ascii", errors="ignore").upper()
            pos += tlen
            dlen = data[pos]
            pos += 1
            if pos + dlen > len(data):
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD, "Truncated WT_BIND drive."
                )
            raw_du = data[pos:pos + dlen].decode("ascii", errors="ignore")
            pos += dlen
            old_du = ""
            if pos < len(data):
                odlen = data[pos]
                pos += 1
                if pos + odlen > len(data):
                    return self._wt_msg_resp(
                        GIT_ERR_BAD_CMD, "Truncated WT_BIND source drive."
                    )
                raw_old = data[pos:pos + odlen].decode(
                    "ascii", errors="ignore"
                )
                norm_old = normalize_drive_du(raw_old)
                if norm_old is None:
                    return self._wt_msg_resp(
                        GIT_ERR_BAD_CMD,
                        "Invalid source drive/user (use e.g. J0:, J1:).",
                    )
                old_du = norm_old

            du_norm = normalize_drive_du(raw_du)
            if du_norm is None:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_CMD,
                    "Invalid drive/user (use e.g. J0:, J1:, or ANY).",
                )

            all_repos = self.discover_all_repos()
            matches = [c for c in all_repos if c.tag == tag]
            if not matches:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_REPO, f"Repo [{tag}] not found."
                )
            cfg: Optional[RepoConfig] = None
            if old_du:
                cfg = next((c for c in matches if c.drive == old_du), None)
            elif st.cur_du:
                cfg = next((c for c in matches if c.drive == st.cur_du), None)
            if cfg is None and not old_du:
                if len(matches) == 1:
                    cfg = matches[0]
                else:
                    cfg = next((c for c in matches if not c.is_worktree), None)
            if cfg is None:
                return self._wt_msg_resp(
                    GIT_ERR_BAD_REPO, f"Repo [{tag}] not found on {old_du}."
                )

            if du_norm == "":
                if cfg.is_worktree:
                    return self._wt_msg_resp(
                        GIT_ERR_COLLISION,
                        "Worktrees must stay bound to a drive/user.",
                    )
                if any(
                    c.is_worktree and c.tag == tag and c is not cfg
                    for c in all_repos
                ):
                    return self._wt_msg_resp(
                        GIT_ERR_COLLISION,
                        f"Cannot unbind [{tag}] while worktrees exist.",
                    )

            for ocfg in all_repos:
                if ocfg.repo_dir == cfg.repo_dir:
                    continue
                if ocfg.tag == cfg.tag and ocfg.drive == du_norm:
                    return self._wt_msg_resp(
                        GIT_ERR_COLLISION,
                        f"[{tag}] is already bound to {du_norm}.",
                    )

            my_files = set(
                self._resolve_repo_files(
                    cfg, allow_tools=cfg.is_tools_repo
                )[0].keys()
            )
            for ocfg in all_repos:
                if ocfg.repo_dir == cfg.repo_dir:
                    continue
                if (
                    du_norm == ""
                    or ocfg.drive == du_norm
                    or ocfg.drive == ""
                ):
                    ofiles = set(
                        self._resolve_repo_files(
                            ocfg, allow_tools=ocfg.is_tools_repo
                        )[0].keys()
                    )
                    overlap = sorted(my_files & ofiles)
                    if overlap:
                        lbl = du_norm or "ANY"
                        return self._wt_msg_resp(
                            GIT_ERR_COLLISION,
                            f"Collision on {lbl}: "
                            f"{overlap[0]} (with {ocfg.tag}).",
                        )
            git_dir = cfg.git_dir or self._resolve_git_dir(cfg.repo_dir)
            if not self._save_bind_json(
                git_dir, cfg.tag, du_norm, cfg.parent_tag
            ):
                return self._wt_msg_resp(
                    GIT_ERR_GENERAL, "Failed to persist cpnet_bind.json."
                )
            if du_norm:
                return self._wt_msg_resp(
                    GIT_OK, f"Bound [{tag}] to {du_norm}."
                )
            return self._wt_msg_resp(GIT_OK, f"Unbound [{tag}] (ANY).")

        return self._wt_msg_resp(GIT_ERR_BAD_CMD, "Unknown WT subcommand.")
