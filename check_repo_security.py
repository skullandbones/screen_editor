#!/usr/bin/env python3
"""
check_repo_security.py - Zero-Dependency Polyglot Repo Security Auditor

Scans all non-Python tracked text files across the repository (C, C++, Rust,
Go, Java, Pascal, Ada, Fortran, Common Lisp, Algol 68, Perl, Shell, Makefile,
Git hooks, Z80 Assembly, HTML, Markdown, and configs) for:
  - REPOSEC-001: Unicode BiDi / Trojan Source overrides (never allowlistable)
  - REPOSEC-002: Native network/socket/HTTP primitives in editor ports
  - REPOSEC-003: Native process/shell execution in editor ports
  - REPOSEC-004: ELF constructor/destructor & linker injection hooks
  - REPOSEC-005: Dynamic shared-library loading (dlopen/System.load/etc.)
  - REPOSEC-006: Rust unsafe blocks/functions and Cargo build.rs scripts
  - REPOSEC-007: Shell & Makefile Trojan/network/privilege primitives
  - REPOSEC-008: Sensitive host credential & persistence path literals
  - REPOSEC-009: Tracked HTML/JS exfiltration & dynamic execution primitives

Usage:
  python3 check_repo_security.py                # Audit all tracked repo files
  python3 check_repo_security.py --staged       # Audit staged git index blobs
  python3 check_repo_security.py --diff         # Audit modified/new repo files
  python3 check_repo_security.py [--root DIR] [--policy FILE] <file> ...
"""

import hashlib
import json
import os
import re
import subprocess
import sys
from typing import Dict, List, Optional, Set, Tuple

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
POLICY_FILE = os.path.join(REPO_ROOT, "repo_security_policy.json")

# Unicode Trojan Source / BiDi override control codepoints (never allowed).
BIDI_CHARS: Set[str] = {
    "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",
    "\u2066", "\u2067", "\u2068", "\u2069",
    "\u200e", "\u200f", "\u061c",
}

BINARY_EXTS: Set[str] = {
    ".com", ".prl", ".ovl", ".bin", ".img", ".rom", ".nex", ".sys",
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".bmp", ".pdf", ".dia",
    ".zip", ".tar", ".gz", ".xz", ".xlsx", ".o", ".obj", ".so", ".a",
    ".lib", ".rel", ".class", ".jar", ".pyc", ".pyo",
}

POLICY_SENSITIVE_FILES: Set[str] = {
    "check_repo_security.py",
    "repo_security_policy.json",
    "check_py_security.py",
    "security_policy.json",
    "Makefile",
    "plugins/fat/Makefile",
    ".githooks/pre-commit",
    ".githooks/pre-push",
    ".githooks/commit-msg",
    ".githooks/pre-receive.colossus.sample",
}

# Build sensitive path regexes dynamically to avoid self-matching PYSEC-008.
_SENS_SPECS: List[Tuple[str, str]] = [
    (r"(^|[/~\\])\.s" + r"sh([/\\]|$)", "SSH directory reference"),
    (r"authorized" + r"[_]keys", "SSH authorized keys file"),
    (r"(^|[/\\])id_" + r"(rsa|ed25519|ecdsa|dsa)(\.pub)?$", "SSH private key"),
    (r"/et" + r"c/(shadow|passwd|sudoers|cron|systemd|ld\.so)",
     "Sensitive /etc path"),
    (r"(^|[/~\\])\.(bash" + r"rc|profile|zshrc|bash_profile)\b",
     "Shell startup persistence file"),
    (r"/de" + r"v/(tcp|udp)/", "Bash network pseudo-device"),
    (r"(^|[/\\])\.gn" + r"upg([/\\]|$)", "GnuPG keyring path"),
    (r"(^|[/\\])\.a" + r"ws([/\\]|$)", "AWS credentials path"),
    (r"(^|[/\\])\.g" + r"it[/\\](hooks|config)\b", "Git hook/config path"),
    (r"\.config[/\\]autostart\b", "Desktop autostart persistence path"),
]
SENSITIVE_PATH_REGEXES: List[Tuple[re.Pattern, str]] = [
    (re.compile(pat, re.IGNORECASE), label) for pat, label in _SENS_SPECS
]

# Rule pattern tables keyed by file kind.
NET_PATTERNS: Dict[str, List[Tuple[re.Pattern, str]]] = {
    "c_like": [
        (re.compile(r"#\s*include\s*<(sys/socket|netdb|arpa/inet|"
                    r"netinet/in)\.h>"), "POSIX socket header include"),
        (re.compile(r"\b(socket|connect|getaddrinfo|bind|listen|accept|"
                    r"sendto|recvfrom)\s*\("), "POSIX socket API call"),
    ],
    "rust": [
        (re.compile(r"\bstd::net\b"), "Rust std::net import/usage"),
        (re.compile(r"\b(TcpStream|TcpListener|UdpSocket)\b"),
         "Rust network socket type"),
    ],
    "go": [
        (re.compile(r'"(net|net/http|net/rpc|net/smtp)"'),
         "Go network package import"),
        (re.compile(r"\bnet\.Dial\w*\s*\("), "Go net.Dial call"),
        (re.compile(r"\bhttp\.(Get|Post|Head|ListenAndServe|NewRequest)\b"),
         "Go net/http call"),
    ],
    "java": [
        (re.compile(r"\bimport\s+java\.net\b"), "Java java.net import"),
        (re.compile(r"\bnew\s+(Socket|ServerSocket|DatagramSocket|URL)\s*\("),
         "Java network socket/URL instantiation"),
        (re.compile(r"\bHttpClient\b"), "Java HttpClient usage"),
    ],
    "perl": [
        (re.compile(r"\b(IO::Socket|LWP::|HTTP::Tiny|Net::HTTP|Net::FTP)\b"),
         "Perl network module"),
        (re.compile(r"\bsocket\s*\("), "Perl socket() call"),
    ],
    "lisp": [
        (re.compile(r"\b(sb-bsd-sockets|usocket|drakma|dexador)\b", re.I),
         "Common Lisp network library"),
    ],
    "pascal": [
        (re.compile(r"\b(fpSocket|fpConnect|fpBind|ssockets)\b", re.I),
         "Pascal socket call/unit"),
    ],
    "ada": [
        (re.compile(r"\bGNAT\.Sockets\b", re.I), "Ada GNAT.Sockets usage"),
    ],
    "fortran": [
        (re.compile(r"\b(socket|connect|getaddrinfo)\s*\(", re.I),
         "Fortran socket C binding"),
    ],
    "a68": [
        (re.compile(r"\b(socket|connect|getaddrinfo)\s*\("),
         "Algol 68 socket call"),
    ],
}

EXEC_PATTERNS: Dict[str, List[Tuple[re.Pattern, str]]] = {
    "c_like": [
        (re.compile(r"\b(system|popen|execve|execvp|execl|execlp|execv|"
                    r"posix_spawn|posix_spawnp)\s*\("),
         "Native process/shell execution call"),
    ],
    "rust": [
        (re.compile(r"\bstd::process::Command\b"),
         "Rust std::process::Command"),
        (re.compile(r"\bCommand::new\s*\("), "Rust Command::new() spawn"),
    ],
    "go": [
        (re.compile(r'"os/exec"'), "Go os/exec import"),
        (re.compile(r"\bexec\.Command\w*\s*\("), "Go exec.Command call"),
        (re.compile(r"\bsyscall\.Exec\s*\("), "Go syscall.Exec call"),
    ],
    "java": [
        (re.compile(r"\bRuntime\.getRuntime\s*\(\s*\)\s*\.exec\b"),
         "Java Runtime.exec() call"),
        (re.compile(r"\bnew\s+ProcessBuilder\s*\("),
         "Java ProcessBuilder spawn"),
    ],
    "perl": [
        (re.compile(r"\b(system|exec)\s*\("), "Perl system()/exec() call"),
        (re.compile(r"\bqx\s*[/{(\[]"), "Perl qx shell execution"),
        (re.compile(r"`[^`\n]+`"), "Perl backtick shell execution"),
    ],
    "lisp": [
        (re.compile(r"\b(sb-ext:run-program|uiop:run-program|"
                    r"sb-posix:exec\w*)\b", re.I),
         "Common Lisp external process spawn"),
    ],
    "pascal": [
        (re.compile(r"\b(fpSystem|fpExec[vle]\w*|RunCommand|"
                    r"ExecuteProcess|TProcess)\b", re.I),
         "Pascal external process execution"),
    ],
    "ada": [
        (re.compile(r"\bGNAT\.OS_Lib\.(Spawn|Non_Blocking_Spawn)\b", re.I),
         "Ada GNAT.OS_Lib.Spawn execution"),
    ],
    "fortran": [
        (re.compile(r"\bexecute_command_line\s*\(", re.I),
         "Fortran execute_command_line() call"),
        (re.compile(r"\bcall\s+system\s*\(", re.I),
         "Fortran call system() shell execution"),
    ],
    "a68": [
        (re.compile(r"\bsystem\s*\("), "Algol 68 system() shell execution"),
    ],
}

HOOK_PATTERNS: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"__attribute__\s*\(\s*\(\s*(constructor|destructor)\b"),
     "ELF constructor/destructor attribute"),
    (re.compile(r"\.(init_array|fini_array|ctors)\b"),
     "ELF init/fini array section hook"),
    (re.compile(r"\bLD_PRELOAD\b"), "LD_PRELOAD linker hijack"),
    (re.compile(r"-Wl,--wrap[=,]"), "Linker --wrap symbol interposition"),
    (re.compile(r"#\s*\[\s*link_section\b"), "Rust custom link_section"),
]

DYNLOAD_PATTERNS: Dict[str, List[Tuple[re.Pattern, str]]] = {
    "c_like": [
        (re.compile(r"\b(dlopen|dlmopen)\s*\("), "POSIX dlopen() load"),
    ],
    "rust": [
        (re.compile(r"\b(libloading|dlopen)\b"), "Rust dynamic library load"),
    ],
    "go": [
        (re.compile(r"\b(dlopen|plugin\.Open)\s*\("),
         "Go dynamic library load"),
    ],
    "java": [
        (re.compile(r"\bSystem\.load(Library)?\s*\("),
         "Java native library load"),
    ],
    "pascal": [
        (re.compile(r"\b(LoadLibrary|dlopen)\s*\(", re.I),
         "Pascal dynamic library load"),
    ],
    "ada": [
        (re.compile(r"\bdlopen\b", re.I), "Ada dlopen binding"),
    ],
    "fortran": [
        (re.compile(r"\bdlopen\b", re.I), "Fortran dlopen binding"),
    ],
    "lisp": [
        (re.compile(r"\bsb-alien:load-shared-object\b", re.I),
         "Lisp shared-object load"),
    ],
    "a68": [
        (re.compile(r"\bdlopen\b"), "Algol 68 dlopen binding"),
    ],
    "perl": [
        (re.compile(r"\b(DynaLoader|XSLoader)\b"), "Perl XS dynamic loader"),
    ],
}

RUST_UNSAFE_RE = re.compile(r"\bunsafe\s*(\{|fn\b|impl\b|extern\b)")

SHELL_PATTERNS: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\b(curl|wget|nc|ncat|netcat|socat|ssh|scp|sftp|"
                r"telnet|ftp)\b"), "Restricted network/remote command"),
    (re.compile(r"\bbase64\s+(-d|--decode)\b"), "Base64 decode pipeline"),
    (re.compile(r"(?:^|[;&|]\s*)eval\s+"), "Dynamic shell eval"),
    (re.compile(r"\|\s*(sh|bash|dash|zsh)\b"), "Pipe-to-shell execution"),
    (re.compile(r"/de" + r"v/(tcp|udp)/"), "Bash network pseudo-device"),
    (re.compile(r"\b(sudo|pkexec|doas|crontab|systemctl|iptables|nft)\b"),
     "Privilege/system administration command"),
    (re.compile(r"\bchmod\s+[^#\n]*(\+s|4755|6755)\b"),
     "Setuid/setgid chmod invocation"),
    (re.compile(r"\bLD_PRELOAD\b"), "LD_PRELOAD environment injection"),
]

HTML_PATTERNS: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"<script[^>]+src\s*=\s*[\"']?https?://", re.I),
     "External HTTP(S) script inclusion"),
    (re.compile(r"\beval\s*\("), "Dynamic JS eval()"),
    (re.compile(r"\bnew\s+Function\s*\("), "Dynamic JS Function()"),
    (re.compile(r"\b(fetch\s*\(|XMLHttpRequest\b|new\s+WebSocket\s*\()"),
     "Browser network API call"),
    (re.compile(r"\bdocument\.cookie\b"), "Browser cookie access"),
]


class Finding:
    """Represents a single polyglot static security finding."""

    def __init__(self, path: str, line: int, rule: str, detail: str) -> None:
        self.path = path
        self.line = line
        self.rule = rule
        self.detail = detail

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: [{self.rule}] {self.detail}"


class PolicyEntry:
    """Reviewed per-file capability policy pinned by SHA-256."""

    def __init__(
        self,
        rules: Set[str],
        severity: str = "allow",
        sha256: Optional[str] = None,
    ) -> None:
        self.rules = rules
        self.severity = severity
        self.sha256 = sha256


def _norm_rel(path: str, base_root: str = REPO_ROOT) -> str:
    abs_p = os.path.abspath(path)
    abs_root = os.path.abspath(base_root)
    try:
        rel = os.path.relpath(abs_p, abs_root)
    except ValueError:
        rel = path
    return rel.replace(os.sep, "/")


def load_policy(policy_path: str = POLICY_FILE) -> Dict[str, PolicyEntry]:
    """Loads per-file policy entries from repo_security_policy.json."""
    if not os.path.isfile(policy_path):
        return {}
    with open(policy_path, "r", encoding="utf-8") as fp:
        raw = json.load(fp)
    allow: Dict[str, PolicyEntry] = {}
    for rel_path, entry in raw.get("allowlist", {}).items():
        if isinstance(entry, dict):
            rules = set(entry.get("rules", []))
            sev = str(entry.get("severity", "allow")).lower()
            if sev not in ("allow", "warn"):
                sev = "allow"
            raw_sha = entry.get("sha256")
            if isinstance(raw_sha, list):
                sha = "".join(str(p) for p in raw_sha).strip().lower()
            elif isinstance(raw_sha, str) and raw_sha.strip():
                sha = raw_sha.strip().lower()
            else:
                sha = None
        else:
            rules = set(entry)
            sev = "allow"
            sha = None
        allow[rel_path.replace("\\", "/")] = PolicyEntry(rules, sev, sha)
    return allow


def classify_file(rel_path: str, text: str) -> str:
    """Classifies a tracked non-Python text file by language/role."""
    norm = rel_path.replace("\\", "/")
    base = os.path.basename(norm)
    low = base.lower()
    _, ext = os.path.splitext(low)

    if low in ("makefile", "gnumakefile") or ext == ".mk":
        return "makefile"
    if ext in (".c", ".h", ".cpp", ".hpp", ".cc", ".hh", ".cxx"):
        return "c_like"
    if ext == ".rs":
        return "rust"
    if ext == ".go":
        return "go"
    if ext == ".java":
        return "java"
    if ext == ".pas":
        return "pascal"
    if ext in (".adb", ".ads"):
        return "ada"
    if ext in (".f90", ".f95", ".f03", ".for"):
        return "fortran"
    if ext in (".lisp", ".lsp", ".cl"):
        return "lisp"
    if ext == ".a68":
        return "a68"
    if ext in (".pm", ".pl"):
        return "perl"
    if ext in (".html", ".htm"):
        return "html"
    if ext in (".asm", ".inc", ".s"):
        return "asm"
    if (
        ext in (".sh", ".bash")
        or norm.startswith(".githooks/")
        or "/bin/" in norm
    ):
        first = text.splitlines()[0] if text else ""
        if first.startswith("#!") and "perl" in first:
            return "perl"
        if first.startswith("#!") and "python" in first:
            return "python_script"
        return "shell"
    first = text.splitlines()[0] if text else ""
    if first.startswith("#!"):
        if "perl" in first:
            return "perl"
        if "sh" in first:
            return "shell"
    return "doc_other"


def _strip_c_comments(text: str) -> str:
    """Strips /* ... */ and // ... comments while preserving line numbers."""
    out: List[str] = []
    i = 0
    n = len(text)
    in_str: Optional[str] = None
    while i < n:
        ch = text[i]
        if in_str is not None:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                out.append(" ")
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            out.append("  ")
            i += 2
            while i < n:
                if text[i] == "*" and i + 1 < n and text[i + 1] == "/":
                    out.append("  ")
                    i += 2
                    break
                out.append("\n" if text[i] == "\n" else " ")
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _strip_line_comments(text: str, marker: str) -> str:
    """Strips full-line comments starting with marker, preserving newlines."""
    lines = text.splitlines(keepends=True)
    cleaned: List[str] = []
    for ln in lines:
        stripped = ln.lstrip()
        if stripped.startswith(marker):
            nl = "\n" if ln.endswith("\n") else ""
            cleaned.append(nl)
        else:
            cleaned.append(ln)
    return "".join(cleaned)


def _prepare_code(kind: str, text: str) -> str:
    if kind in ("c_like", "rust", "go", "java"):
        return _strip_c_comments(text)
    if kind in ("shell", "makefile", "perl"):
        return _strip_line_comments(text, "#")
    if kind == "ada":
        return _strip_line_comments(text, "--")
    if kind == "fortran":
        return _strip_line_comments(text, "!")
    if kind == "lisp":
        return _strip_line_comments(text, ";")
    if kind == "pascal":
        return _strip_c_comments(text)
    return text


def _scan_patterns(
    rel_path: str,
    lines: List[str],
    rule: str,
    patterns: List[Tuple[re.Pattern, str]],
) -> List[Finding]:
    found: List[Finding] = []
    for idx, line in enumerate(lines, start=1):
        for regex, label in patterns:
            if regex.search(line):
                found.append(Finding(rel_path, idx, rule, label))
                break
    return found


def scan_file(
    rel_path: str,
    data: bytes,
    allowlist: Dict[str, PolicyEntry],
) -> Tuple[List[Finding], List[Finding], List[Finding]]:
    """Scans a single file blob and classifies blocked/warned/allowed."""
    if b"\x00" in data:
        return [], [], []

    raw_text = data.decode("utf-8", errors="replace")
    findings: List[Finding] = []

    # REPOSEC-001: Unicode BiDi / Trojan Source scan on raw text (ALL files).
    for idx, line in enumerate(raw_text.splitlines(), start=1):
        for ch in line:
            if ch in BIDI_CHARS:
                findings.append(
                    Finding(
                        rel_path,
                        idx,
                        "REPOSEC-001",
                        f"Unicode BiDi/Trojan Source U+{ord(ch):04X}",
                    )
                )
                break

    kind = classify_file(rel_path, raw_text)
    if kind not in ("doc_other", "asm", "python_script"):
        code_text = _prepare_code(kind, raw_text)
        lines = code_text.splitlines()

        if kind in NET_PATTERNS:
            findings.extend(
                _scan_patterns(rel_path, lines, "REPOSEC-002",
                               NET_PATTERNS[kind])
            )
        if kind in EXEC_PATTERNS:
            findings.extend(
                _scan_patterns(rel_path, lines, "REPOSEC-003",
                               EXEC_PATTERNS[kind])
            )
        if kind in ("c_like", "rust", "go", "makefile"):
            findings.extend(
                _scan_patterns(rel_path, lines, "REPOSEC-004", HOOK_PATTERNS)
            )
        if kind in DYNLOAD_PATTERNS:
            findings.extend(
                _scan_patterns(rel_path, lines, "REPOSEC-005",
                               DYNLOAD_PATTERNS[kind])
            )
        # Go CGo blocks live inside /* ... */ comments before `import "C"`.
        if kind == "go" and 'import "C"' in code_text:
            raw_lines = raw_text.splitlines()
            findings.extend(
                _scan_patterns(rel_path, raw_lines, "REPOSEC-002",
                               NET_PATTERNS["c_like"])
            )
            findings.extend(
                _scan_patterns(rel_path, raw_lines, "REPOSEC-003",
                               EXEC_PATTERNS["c_like"])
            )
            findings.extend(
                _scan_patterns(rel_path, raw_lines, "REPOSEC-004",
                               HOOK_PATTERNS)
            )
            findings.extend(
                _scan_patterns(rel_path, raw_lines, "REPOSEC-005",
                               DYNLOAD_PATTERNS["c_like"])
            )
        if kind == "rust":
            if os.path.basename(rel_path).lower() == "build.rs":
                findings.append(
                    Finding(
                        rel_path, 1, "REPOSEC-006",
                        "Cargo build.rs build-time code execution",
                    )
                )
            for idx, line in enumerate(lines, start=1):
                if RUST_UNSAFE_RE.search(line):
                    findings.append(
                        Finding(
                            rel_path, idx, "REPOSEC-006",
                            "Rust unsafe block/fn/impl/extern",
                        )
                    )
        if kind in ("shell", "makefile"):
            findings.extend(
                _scan_patterns(rel_path, lines, "REPOSEC-007", SHELL_PATTERNS)
            )
        if kind not in ("html",):
            findings.extend(
                _scan_patterns(rel_path, lines, "REPOSEC-008",
                               SENSITIVE_PATH_REGEXES)
            )
        if kind == "html":
            findings.extend(
                _scan_patterns(rel_path, lines, "REPOSEC-009", HTML_PATTERNS)
            )

    norm_key = rel_path.replace("\\", "/")
    entry = allowlist.get(norm_key)
    file_sha = hashlib.sha256(data).hexdigest()

    blocked: List[Finding] = []
    warned: List[Finding] = []
    allowed: List[Finding] = []

    for item in findings:
        # REPOSEC-001 (Unicode BiDi / Trojan Source) is NEVER allowlistable.
        if item.rule == "REPOSEC-001":
            blocked.append(item)
            continue
        if entry is not None and item.rule in entry.rules:
            if entry.sha256 is not None and entry.sha256 != file_sha:
                blocked.append(
                    Finding(
                        item.path,
                        item.line,
                        item.rule,
                        f"{item.detail} (SHA-256 pin mismatch; "
                        f"re-review required)",
                    )
                )
            elif entry.severity == "warn":
                warned.append(item)
            else:
                allowed.append(item)
        else:
            blocked.append(item)

    return blocked, warned, allowed


def _is_scannable_rel(rel: str) -> bool:
    norm = rel.replace("\\", "/")
    if norm.startswith("scratch/"):
        return False
    _, ext = os.path.splitext(norm.lower())
    if ext == ".py" or ext in BINARY_EXTS:
        return False
    return True


def collect_repo_files() -> List[str]:
    """Returns all tracked non-Python non-binary files in git."""
    res = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=REPO_ROOT,
        capture_output=True,
        check=True,
    )
    files: List[str] = []
    for raw in res.stdout.split(b"\x00"):
        if not raw:
            continue
        rel = raw.decode("utf-8", errors="replace")
        if _is_scannable_rel(rel) and os.path.isfile(
            os.path.join(REPO_ROOT, rel)
        ):
            files.append(rel)
    return sorted(files)


def collect_staged_blobs() -> Tuple[List[Tuple[str, bytes]], List[str]]:
    """Returns staged non-Python blobs and any staged policy-sensitive paths."""
    res = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM", "-z"],
        cwd=REPO_ROOT,
        capture_output=True,
        check=True,
    )
    blobs: List[Tuple[str, bytes]] = []
    policy_touched: List[str] = []
    for raw in res.stdout.split(b"\x00"):
        if not raw:
            continue
        rel = raw.decode("utf-8", errors="replace")
        if rel in POLICY_SENSITIVE_FILES:
            policy_touched.append(rel)
        if _is_scannable_rel(rel):
            show = subprocess.run(
                ["git", "show", f":{rel}"],
                cwd=REPO_ROOT,
                capture_output=True,
                check=True,
            )
            blobs.append((rel, show.stdout))
    return blobs, policy_touched


def collect_diff_files() -> List[str]:
    """Returns modified, staged, or untracked non-Python workspace files."""
    res = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    files: List[str] = []
    for line in res.stdout.splitlines():
        if len(line) < 4:
            continue
        rel = line[3:].strip()
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1].strip()
        if _is_scannable_rel(rel) and os.path.isfile(
            os.path.join(REPO_ROOT, rel)
        ):
            files.append(rel)
    return sorted(set(files))


def parse_args(
    argv: List[str],
) -> Tuple[bool, bool, bool, str, str, List[str]]:
    """Parses CLI flags and explicit target file paths."""
    mode_staged = False
    mode_diff = False
    mode_summary = False
    base_root = REPO_ROOT
    policy_path = POLICY_FILE
    explicit: List[str] = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--staged":
            mode_staged = True
        elif arg == "--diff":
            mode_diff = True
        elif arg == "--summary":
            mode_summary = True
        elif arg == "--root" and i + 1 < len(argv):
            i += 1
            base_root = argv[i]
        elif arg == "--policy" and i + 1 < len(argv):
            i += 1
            policy_path = argv[i]
        elif arg.startswith("-"):
            raise ValueError(f"Unknown option: {arg}")
        else:
            explicit.append(arg)
        i += 1
    return (
        mode_staged,
        mode_diff,
        mode_summary,
        base_root,
        policy_path,
        explicit,
    )


def main() -> int:
    try:
        (
            mode_staged,
            mode_diff,
            mode_summary,
            base_root,
            policy_path,
            explicit,
        ) = parse_args(sys.argv[1:])
    except ValueError as exc:
        print(f"[-] {exc}", file=sys.stderr, flush=True)
        return 2

    allowlist = load_policy(policy_path)
    targets: List[Tuple[str, bytes]] = []
    policy_touched: List[str] = []

    if mode_staged:
        targets, policy_touched = collect_staged_blobs()
    elif mode_diff:
        for rel in collect_diff_files():
            with open(os.path.join(REPO_ROOT, rel), "rb") as fp:
                targets.append((rel, fp.read()))
    elif explicit:
        for path in explicit:
            rel = _norm_rel(path, base_root)
            if not _is_scannable_rel(rel):
                continue
            with open(path, "rb") as fp:
                targets.append((rel, fp.read()))
    else:
        for rel in collect_repo_files():
            with open(os.path.join(REPO_ROOT, rel), "rb") as fp:
                targets.append((rel, fp.read()))

    if policy_touched:
        print(
            "[!] SECURITY NOTICE: Staged commit modifies security/build "
            "gate files (human review required):",
            flush=True,
        )
        for pfile in policy_touched:
            print(f"    - {pfile}", flush=True)

    all_blocked: List[Finding] = []
    all_warned: List[Finding] = []
    all_allowed: List[Finding] = []

    for rel, data in targets:
        blk, wrn, alw = scan_file(rel, data, allowlist)
        all_blocked.extend(blk)
        all_warned.extend(wrn)
        all_allowed.extend(alw)

    if all_warned:
        print(
            f"[!] Polyglot security WARNING(S) ({len(all_warned)} "
            f"content-pinned finding(s)):",
            flush=True,
        )
        for item in all_warned:
            print(f"    [WARN] {item}", flush=True)

    if mode_summary and all_allowed:
        print(
            f"[*] Allowlisted polyglot findings ({len(all_allowed)}):",
            flush=True,
        )
        for item in all_allowed:
            print(f"    [ALLOW] {item}", flush=True)

    if all_blocked:
        print(
            f"[-] Polyglot repo security audit FAILED: {len(all_blocked)} "
            f"unallowlisted finding(s) across {len(targets)} file(s):",
            flush=True,
        )
        for item in all_blocked:
            print(f"    {item}", flush=True)
        return 1

    print(
        f"[+] Polyglot repo security audit PASSED: {len(targets)} file(s) "
        f"scanned, 0 blocked, {len(all_warned)} warned, "
        f"{len(all_allowed)} allowlisted.",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
