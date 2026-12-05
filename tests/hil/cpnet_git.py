"""CP/NET-GIT v1.0 Host Service (DRI Extension Format FMT 0x80 / 0x81).

Provides authenticated host-offloaded Git execution, strict uppercase 8.3
file eligibility filtering, per-repo CONFIG.GIT -> hybrid CONFIG.GIT
synthesis, auto-generated FILES.GIT allowlists, collision detection, and
CRC32 delta synchronization over the CP/NET 1.2 serial link.
"""

from __future__ import annotations

import os
import re
import shlex
import struct
import subprocess
import tempfile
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

MAX_CHUNK_BYTES = 108
MAX_OUT_BYTES = 32768
MAX_BODY_BYTES = 8192

# Strict uppercase CP/M 8.3 filename eligibility rule (flat, no subdirs).
CPM_UPPER_83_RE = re.compile(r"^[A-Z0-9_$-]{1,8}(\.[A-Z0-9_$-]{1,3})?$")
TAG_RE = re.compile(r"^[A-Z0-9_-]{1,12}$")
REPO_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,48}$")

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
            padded = host_raw + (b"\x00" * (128 - rem))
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


@dataclass
class RepoConfig:
    """Single-repo binding loaded from <repo>/CONFIG.GIT."""

    tag: str
    repo_dir: str
    subdir: str = ""
    eol: str = "CRLF"
    autosync: bool = True

    @property
    def sync_dir(self) -> str:
        if self.subdir:
            return os.path.join(self.repo_dir, self.subdir)
        return self.repo_dir


@dataclass
class _ClientGitState:
    """Per-SID transient upload/download/plan/output state."""

    active_tag: str = ""
    allow_tools: bool = False
    local_hashes: Dict[str, Tuple[int, int]] = field(default_factory=dict)
    plan_upload: List[str] = field(default_factory=list)
    plan_download: List[str] = field(default_factory=list)
    plan_delete: List[str] = field(default_factory=list)
    skipped_host: int = 0
    put_tag: str = ""
    put_name: str = ""
    put_buf: bytearray = field(default_factory=bytearray)
    get_buf: bytes = b""
    body_buf: bytearray = field(default_factory=bytearray)
    out_buf: bytes = b""


class CpnetGitService:
    """Handles DRI FMT=0x80/0x81 CP/NET-GIT v1.0 RPCs (FNC=0x20..0x27)."""

    def __init__(
        self,
        enabled: bool = False,
        git_root: Optional[str] = None,
        auth_checker: Optional[Callable[[int, int], bool]] = None,
        term_service: Optional[CpnetTermService] = None,
        session_ttl: float = DEFAULT_GIT_SESSION_TTL,
    ) -> None:
        self.enabled = enabled
        self.git_root = os.path.abspath(git_root) if git_root else ""
        self._term_service = term_service
        self._auth_checker = auth_checker
        self.session_ttl = max(0.0, float(session_ttl))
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
        )

    def discover_repos(self) -> Dict[str, RepoConfig]:
        """Scans git_root for directories containing .git and CONFIG.GIT."""
        repos: Dict[str, RepoConfig] = {}
        if not self.git_root or not os.path.isdir(self.git_root):
            return repos
        # Support either git_root itself being a repo or containing child repos
        candidates: List[str] = []
        if os.path.isdir(os.path.join(self.git_root, ".git")):
            candidates.append(self.git_root)
        try:
            for entry in sorted(os.listdir(self.git_root)):
                full = os.path.join(self.git_root, entry)
                if os.path.isdir(full) and os.path.isdir(
                    os.path.join(full, ".git")
                ):
                    candidates.append(full)
        except OSError:
            pass
        for path in candidates:
            cfg = self._parse_repo_config(path)
            if cfg is not None and cfg.tag not in repos:
                repos[cfg.tag] = cfg
        return repos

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

    def _disk_eligible_map(
        self, cfg: RepoConfig, allow_tools: bool = False
    ) -> Tuple[Dict[str, Tuple[int, int]], int]:
        """Maps eligible working-tree 8.3 files -> (cpm_size, cpm_crc32)."""
        tracked, skipped = self._git_ls_eligible(cfg, allow_tools=allow_tools)
        out: Dict[str, Tuple[int, int]] = {}
        sdir = cfg.sync_dir
        for name in tracked:
            fpath = os.path.join(sdir, name)
            if os.path.isfile(fpath):
                try:
                    with open(fpath, "rb") as fp:
                        cpm_data = host_to_cpm_bytes(
                            fp.read(), cfg.eol, filename=name
                        )
                    out[name] = (len(cpm_data), crc32_u32(cpm_data))
                except OSError:
                    pass
        return out, skipped

    def detect_collisions(
        self, repos: Dict[str, RepoConfig]
    ) -> Dict[str, List[str]]:
        """Returns filename -> [tags...] for any cross-repo 8.3 collision."""
        owners: Dict[str, List[str]] = {}
        for tag, cfg in sorted(repos.items()):
            files, _ = self._git_ls_eligible(
                cfg, allow_tools=(cfg.tag == CPMTOOLS_TAG)
            )
            for name in files:
                owners.setdefault(name, []).append(tag)
        return {k: v for k, v in owners.items() if len(v) > 1}

    def synthesize_hybrid_config(
        self, active_tag: str = ""
    ) -> Tuple[bytes, bool]:
        """Builds merged hybrid CONFIG.GIT bytes for CP/M Drive J:."""
        repos = self.discover_repos()
        collisions = self.detect_collisions(repos)
        chosen = active_tag.upper() if active_tag.upper() in repos else ""
        if not chosen and repos:
            chosen = sorted(repos.keys())[0]
        lines = [
            "; Auto-synthesized by CP/NET-GIT (do not commit hybrid copy)",
            f"ACTIVE={chosen}",
            "",
        ]
        for tag in sorted(repos.keys()):
            cfg = repos[tag]
            lines.append(f"[{cfg.tag}]")
            if cfg.subdir:
                lines.append(f"SUBDIR={cfg.subdir}")
            lines.append(f"EOL={cfg.eol}")
            lines.append(f"AUTOSYNC={'1' if cfg.autosync else '0'}")
            lines.append("")
        return "\r\n".join(lines).encode("ascii"), bool(collisions)

    def synthesize_files_manifest(self) -> Tuple[bytes, bool]:
        """Builds auto-generated FILES.GIT allowlist from git ls-files."""
        repos = self.discover_repos()
        collisions = self.detect_collisions(repos)
        lines = [
            "; Auto-generated by CP/NET-GIT from git ls-files",
        ]
        for tag in sorted(repos.keys()):
            cfg = repos[tag]
            files, _ = self._git_ls_eligible(
                cfg, allow_tools=(cfg.tag == CPMTOOLS_TAG)
            )
            lines.append(f"[{cfg.tag}]")
            for fname in files:
                lines.append(fname)
            lines.append("")
        return "\r\n".join(lines).encode("ascii"), bool(collisions)

    def synthesize_collision_report(self) -> Tuple[bytes, bool]:
        """Returns human-readable collision report bytes."""
        repos = self.discover_repos()
        collisions = self.detect_collisions(repos)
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

        # Reject -C directory override before any case normalization
        for tok in tokens:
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
        while i < len(tokens):
            tok = tokens[i]
            low = tok.lower()
            for bad in BLOCKED_GIT_FLAGS:
                if low == bad or low.startswith(bad + "="):
                    return None
            if tok == "-c":
                if i + 1 >= len(tokens):
                    return None
                kv = tokens[i + 1].lower()
                for pfx in BLOCKED_GIT_CONFIG_PREFIXES:
                    if kv.startswith(pfx):
                        return None
                i += 2
                continue
            if low.startswith("-c"):
                kv = low[2:]
                for pfx in BLOCKED_GIT_CONFIG_PREFIXES:
                    if kv.startswith(pfx):
                        return None
            if tok == "-C":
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
        remotes_exact: Set[str] = set()
        remotes_map: Dict[str, str] = {}

        try:
            r1 = subprocess.run(
                [
                    "git", "for-each-ref",
                    "--format=%(refname:short)",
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
                    ref = line.strip()
                    if ref:
                        refs_exact.add(ref)
                        refs_map.setdefault(ref.lower(), ref)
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
                return f"{pfx}{l_res}:{r_res}"
            return resolve_one(tok)

        val_flags = {
            "-m", "-n", "--message", "--file", "--max-count", "--author",
            "--grep", "--format", "--pretty", "--since", "--until",
        }
        out = [sub]
        after_dd = False
        skip_next = False
        new_branch_next = False
        branch_is_del = any(
            t in ("-d", "-D", "--delete") for t in argv[1:]
        )
        branch_is_move = any(
            t in ("-m", "-M", "--move") for t in argv[1:]
        )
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
                out.append(tok)
                low = tok.lower()
                if (sub == "checkout" and low in ("-b", "--orphan")) or (
                    sub == "switch" and low in ("-c", "--orphan")
                ):
                    new_branch_next = True
                elif low in val_flags and not (
                    sub == "branch" and low == "-m"
                ):
                    skip_next = True
                continue
            if new_branch_next:
                new_branch_next = False
                if tok.isupper() and tok not in refs_exact:
                    out.append(tok.lower())
                else:
                    out.append(tok)
                continue
            if sub == "branch":
                branch_pos_seen += 1
                if branch_is_move:
                    if tok in refs_exact:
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
                    and branch_pos_seen == 1
                    and tok.isupper()
                    and tok not in refs_exact
                    and tok.lower() not in refs_map
                ):
                    out.append(tok.lower())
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
            out.append(resolve_expr(tok))
        return out

    # -----------------------------------------------------------------
    # Main FMT=0x80 Dispatcher (FNC 0x20..0x27)
    # -----------------------------------------------------------------
    def handle_payload(self, sid: int, fnc: int, payload: bytes) -> bytes:
        """Handles a CP/NET-GIT FMT=0x80 request and returns response bytes."""
        if fnc == FNC_GIT_PROBE:
            sub = payload[0] if payload else 0
            if sub == 2:
                # Bind CP/M 50Hz boot ticks: [2, sess, token(8), ticks(4)]
                if (self.enabled and self._term_service is not None
                        and len(payload) >= 14):
                    s_id = payload[1]
                    tok = payload[2:10]
                    ticks = struct.unpack_from("<I", payload, 10)[0]
                    self._term_service.bind_cpm_ticks(sid, s_id, tok, ticks)
                return bytes([GIT_OK])
            if sub == 3:
                # Explicit logout: [3, sess, token(8)]
                if (self.enabled and self._term_service is not None
                        and len(payload) >= 10):
                    s_id = payload[1]
                    tok = payload[2:10]
                    if self._term_service.revoke_session(sid, s_id, tok):
                        print(f"[*] [CP/NET-GIT] Logged out sess={s_id} "
                              f"(sid=0x{sid:02X}).", flush=True)
                return bytes([GIT_OK])

            repos = self.discover_repos() if self.enabled else {}
            caps = self._caps_byte()
            if (sub == 1 and self.enabled and self._term_service is not None
                    and len(payload) >= 14):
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
        return bytes([GIT_ERR_GENERAL])

    def _handle_sync_meta(self, sid: int, data: bytes) -> bytes:
        if len(data) < 3:
            return bytes([GIT_ERR_BAD_CMD])
        which = data[0]
        offset = struct.unpack_from("<H", data, 1)[0]
        active_tag = (
            data[3:].split(b"\x00", 1)[0].decode("ascii", errors="ignore")
        )
        if which == 0:
            blob, has_col = self.synthesize_hybrid_config(active_tag)
        elif which == 1:
            blob, has_col = self.synthesize_files_manifest()
        elif which == 2:
            blob, has_col = self.synthesize_collision_report()
        else:
            return bytes([GIT_ERR_BAD_CMD])

        total = len(blob)
        chunk = blob[offset:offset + MAX_CHUNK_BYTES]
        flags = 0
        if offset + len(chunk) < total:
            flags |= FLAG_MORE_DATA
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

            req_tools = bool(seq_flag & FLAG_HASH_ALLOW_TOOLS)
            if req_tools and tag != CPMTOOLS_TAG:
                return bytes([GIT_ERR_BAD_CMD])

            if seq_flag & 0x01:
                st.local_hashes.clear()
                st.active_tag = tag
                st.allow_tools = req_tools

            allow_tools = st.allow_tools and (tag == CPMTOOLS_TAG)
            for _ in range(count):
                if pos + 19 > len(data):
                    return bytes([GIT_ERR_BAD_CMD])
                fname = fcb11_to_name(data[pos:pos + 11])
                sz, crc = struct.unpack_from("<II", data, pos + 11)
                pos += 19
                if is_eligible_cpm_83(fname, allow_tools=allow_tools):
                    st.local_hashes[fname] = (sz, crc)

            if not (seq_flag & 0x02):
                return bytes([GIT_OK, 0, 0, 0, 0, 0])

            repos = self.discover_repos()
            cfg = repos.get(tag)
            if cfg is None:
                return bytes([GIT_ERR_BAD_REPO])
            collisions = self.detect_collisions(repos)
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

            # Cache raw host bytes for 128B binary record match comparison
            host_raw: Dict[str, bytes] = {}
            for fname in host_map:
                fpath = os.path.join(cfg.sync_dir, fname)
                if os.path.isfile(fpath):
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

            return bytes([
                GIT_OK,
                min(255, len(st.plan_upload)),
                min(255, len(st.plan_download)),
                min(255, len(st.plan_delete)),
                min(255, skipped),
                min(255, len(colliding)),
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
            else:
                return bytes([GIT_ERR_BAD_CMD])
            if idx >= len(plist):
                return bytes([GIT_OK, 0]) + (b" " * 11)
            return bytes([GIT_OK, 1]) + name_to_fcb11(plist[idx])

        return bytes([GIT_ERR_BAD_CMD])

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
            repos = self.discover_repos()
            if tag not in repos:
                return bytes([GIT_ERR_BAD_REPO])
            allow_tools = st.allow_tools and (tag == CPMTOOLS_TAG)
            if not is_eligible_cpm_83(fname, allow_tools=allow_tools):
                return bytes([GIT_ERR_NOT_FOUND])
            collisions = self.detect_collisions(repos)
            if fname in collisions and tag in collisions[fname]:
                return bytes([GIT_ERR_COLLISION])
            st.put_tag = tag
            st.put_name = fname
            st.put_buf.clear()
            return bytes([GIT_OK])

        if sub == 1:
            st.put_buf.extend(data[1:])
            return bytes([GIT_OK])

        if sub == 2:
            if len(data) < 5:
                return bytes([GIT_ERR_BAD_CMD])
            expected_crc = struct.unpack_from("<I", data, 1)[0]
            got_crc = crc32_u32(bytes(st.put_buf))
            if got_crc != expected_crc:
                st.put_buf.clear()
                return bytes([GIT_ERR_CRC])
            repos = self.discover_repos()
            cfg = repos.get(st.put_tag)
            allow_tools = st.allow_tools and (st.put_tag == CPMTOOLS_TAG)
            if cfg is None or not is_eligible_cpm_83(
                st.put_name, allow_tools=allow_tools
            ):
                return bytes([GIT_ERR_BAD_REPO])
            os.makedirs(cfg.sync_dir, exist_ok=True)
            dst = os.path.join(cfg.sync_dir, st.put_name)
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
            repos = self.discover_repos()
            cfg = repos.get(tag)
            if cfg is None:
                return bytes([GIT_ERR_BAD_REPO])
            allow_tools = st.allow_tools and (tag == CPMTOOLS_TAG)
            if not is_eligible_cpm_83(fname, allow_tools=allow_tools):
                return bytes([GIT_ERR_NOT_FOUND])
            collisions = self.detect_collisions(repos)
            if fname in collisions and tag in collisions[fname]:
                return bytes([GIT_ERR_COLLISION])
            fpath = os.path.join(cfg.sync_dir, fname)
            if not os.path.isfile(fpath):
                return bytes([GIT_ERR_NOT_FOUND])
            try:
                with open(fpath, "rb") as fp:
                    st.get_buf = host_to_cpm_bytes(
                        fp.read(), cfg.eol, filename=fname
                    )
            except OSError:
                return bytes([GIT_ERR_GENERAL])
            return bytes([GIT_OK]) + struct.pack(
                "<II", len(st.get_buf), crc32_u32(st.get_buf)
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

        return bytes([GIT_ERR_BAD_CMD])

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

            repos = self.discover_repos()
            cfg = repos.get(tag)
            if cfg is None:
                return bytes([GIT_ERR_BAD_REPO])
            ccp_upper = bool(cflags & 0x04)
            argv = self._validate_git_args(cmd_str, ccp_upper=ccp_upper)
            if argv is None:
                return bytes([GIT_ERR_BAD_CMD])
            if ccp_upper:
                argv = self._resolve_ccp_refs(cfg, argv)

            req_tools = bool(cflags & FLAG_EXEC_ALLOW_TOOLS)
            branch = self._current_branch(cfg).encode("ascii", errors="ignore")
            if req_tools and tag != CPMTOOLS_TAG:
                st.out_buf = (
                    b"Error: --TOOLS requires active repo CPMTOOLS "
                    b"(run GIT USE CPMTOOLS).\r\n"
                )
                return bytes([
                    GIT_OK, 1, FLAG_MORE_DATA, len(branch)
                ]) + branch

            allow_tools = req_tools and (tag == CPMTOOLS_TAG)

            # Fail fast with clear Option A diagnostics for protected files
            if argv[0] == "add":
                for tok in argv[1:]:
                    if tok.startswith("-") or tok in (".", "*"):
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
                            f"(use GIT --TOOLS with active repo "
                            f"CPMTOOLS).\r\n"
                        ).encode("ascii")
                        return bytes([
                            GIT_OK, 1, FLAG_MORE_DATA, len(branch)
                        ]) + branch

            pre_map, _ = self._disk_eligible_map(cfg, allow_tools=allow_tools)
            msg_tmp_path: Optional[str] = None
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
                    clean_body = "\n".join(kept).strip() + "\n"
                    fd, msg_tmp_path = tempfile.mkstemp(prefix="cpnet_gitmsg_")
                    with os.fdopen(fd, "w", encoding="utf-8") as fp:
                        fp.write(clean_body)
                    if argv[0] in ("commit", "tag") and "-F" not in argv:
                        argv = [argv[0], "-F", msg_tmp_path] + argv[1:]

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
                combined = combined.replace(b"\r\n", b"\n").replace(
                    b"\n", b"\r\n"
                )
                st.out_buf = combined[:MAX_OUT_BYTES]
                exit_rc = res.returncode & 0xFF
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
                and argv[0] in ("checkout", "switch", "restore", "reset",
                                "pull")
                and post_map != st.local_hashes
            ):
                mutated = True
            if mutated:
                out_flags |= FLAG_EXEC_MUTATED
            collisions = self.detect_collisions(self.discover_repos())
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
        rname = data[2 + tlen:2 + tlen + nlen].decode("ascii", errors="ignore")
        if not TAG_RE.match(tag) or not REPO_NAME_RE.match(rname):
            return bytes([GIT_ERR_BAD_REPO])
        if rname in (".", "..") or "/" in rname or "\\" in rname:
            return bytes([GIT_ERR_BAD_REPO])

        os.makedirs(self.git_root, exist_ok=True)
        target = self._safe_join_root(rname)
        if target is None:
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
            cfg_path = os.path.join(target, "CONFIG.GIT")
            if not os.path.exists(cfg_path):
                with open(cfg_path, "w", encoding="ascii") as fp:
                    fp.write(f"[{tag}]\nEOL=CRLF\nAUTOSYNC=1\n")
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
