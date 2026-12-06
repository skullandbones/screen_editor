#!/usr/bin/env python3
"""
check_py_security.py - Zero-Dependency Python AST Security & Backdoor Auditor

Scans Python source files for backdoor primitives, reverse shells, dynamic
code execution, obfuscation, privilege escalation, Trojan Source Unicode
BiDi controls, and host persistence/credential access.

Usage:
  python3 check_py_security.py                # Audit all repo .py files
  python3 check_py_security.py --staged       # Audit staged git index blobs
  python3 check_py_security.py --diff         # Audit modified/new .py files
  python3 check_py_security.py [--root DIR] [--policy FILE] <file.py> ...
"""

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from typing import Dict, List, Optional, Set, Tuple

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
POLICY_FILE = os.path.join(REPO_ROOT, "security_policy.json")

# Unicode Trojan Source / BiDi override control codepoints (never allowed).
BIDI_CHARS = {
    "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",
    "\u2066", "\u2067", "\u2068", "\u2069",
    "\u200e", "\u200f", "\u061c",
}

NETWORK_MODULES = {
    "socket", "socketserver", "http.client", "http.server",
    "urllib", "urllib.request", "urllib3", "requests", "httpx",
    "aiohttp", "ftplib", "smtplib", "poplib", "imaplib",
    "telnetlib", "xmlrpc", "xmlrpc.client", "xmlrpc.server",
    "paramiko", "asyncore", "asynchat", "webbrowser", "ssl",
}

# Pure string/exception submodules under urllib that perform no network I/O.
SAFE_NON_NET_SUBMODULES = {"urllib.parse", "urllib.error"}

NETWORK_ATTR_CALLS = {
    ("asyncio", "start_server"),
    ("asyncio", "open_connection"),
    ("asyncio", "create_server"),
    ("asyncio", "create_connection"),
}

DYNAMIC_EXEC_FUNCS = {"eval", "exec", "compile", "__import__"}

UNSAFE_DESER_CALLS = {
    ("pickle", "load"), ("pickle", "loads"),
    ("_pickle", "load"), ("_pickle", "loads"),
    ("marshal", "load"), ("marshal", "loads"),
    ("shelve", "open"), ("dill", "load"), ("dill", "loads"),
}

SHELL_OS_CALLS = {"system", "popen"}

EXEC_OS_CALLS = {
    "spawnl", "spawnle", "spawnlp", "spawnlpe",
    "spawnv", "spawnve", "spawnvp", "spawnvpe",
    "execl", "execle", "execlp", "execlpe",
    "execv", "execve", "execvp", "execvpe",
}

PRIV_ESC_OS_CALLS = {
    "setuid", "setgid", "seteuid", "setegid", "setreuid", "setregid",
    "setresuid", "setresgid", "chroot",
}

DANGEROUS_BINARIES = {
    "curl", "wget", "nc", "ncat", "netcat", "socat",
    "ssh", "scp", "sftp", "rsync", "telnet", "ftp",
    "sudo", "su", "passwd", "chpasswd", "useradd", "usermod",
    "crontab", "systemctl", "iptables", "nft",
}

SENSITIVE_PATH_PATTERNS = [
    re.compile(r"(^|[/~\\])\.ssh([/\\]|$)", re.IGNORECASE),
    re.compile(r"authorized[_]keys", re.IGNORECASE),
    re.compile(r"(^|[/\\])id_(rsa|ed25519|ecdsa|dsa)(\.pub)?$"),
    re.compile(r"/etc/(shadow|passwd|sudoers|cron|systemd|ld\.so)", re.I),
    re.compile(r"(^|[/~\\])\.(bashrc|profile|zshrc|bash_profile)$"),
    re.compile(r"/dev/(tcp|udp)/", re.IGNORECASE),
    re.compile(r"(^|[/\\])\.gnupg([/\\]|$)", re.IGNORECASE),
    re.compile(r"(^|[/\\])\.aws([/\\]|$)", re.IGNORECASE),
    re.compile(r"(^|[/\\])\.git[/\\]hooks([/\\]|$)", re.IGNORECASE),
]

NATIVE_FFI_MODULES = {"ctypes", "cffi"}

POLICY_SENSITIVE_FILES = {
    "check_py_security.py",
    "security_policy.json",
    ".githooks/pre-commit",
    ".githooks/pre-push",
    ".githooks/commit-msg",
}


class Finding:
    """Represents a single static security finding."""

    def __init__(self, path: str, line: int, rule: str, detail: str) -> None:
        self.path = path
        self.line = line
        self.rule = rule
        self.detail = detail

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: [{self.rule}] {self.detail}"


class PolicyEntry:
    """Represents a reviewed per-file policy entry with optional SHA-256."""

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
    """Loads per-file policy entries from security_policy.json."""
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


def _const_str(node: Optional[ast.AST]) -> Optional[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _const_bool_true(node: Optional[ast.AST]) -> bool:
    return isinstance(node, ast.Constant) and node.value is True


def _full_attr_name(node: ast.AST) -> Optional[str]:
    parts: List[str] = []
    cur: ast.AST = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        parts.reverse()
        return ".".join(parts)
    return None


def _is_sensitive_path(text: str) -> Optional[str]:
    if len(text) > 512:
        return None
    for pat in SENSITIVE_PATH_PATTERNS:
        if pat.search(text):
            return pat.pattern
    return None


class SecurityVisitor(ast.NodeVisitor):
    """AST visitor detecting backdoors, network C2, and host escapes."""

    def __init__(self, rel_path: str) -> None:
        self.rel_path = rel_path
        self.findings: List[Finding] = []
        self.aliases: Dict[str, str] = {}
        self.has_decode_import = False
        self.has_dyn_exec = False

    def add(self, node: ast.AST, rule: str, detail: str) -> None:
        lineno = getattr(node, "lineno", 1)
        self.findings.append(Finding(self.rel_path, lineno, rule, detail))

    def _resolve_root(self, name: str) -> str:
        return self.aliases.get(name, name)

    def _check_module_import(self, node: ast.AST, mod_name: str) -> None:
        top = mod_name.split(".")[0]
        if (
            mod_name not in SAFE_NON_NET_SUBMODULES
            and (mod_name in NETWORK_MODULES or top in NETWORK_MODULES)
        ):
            self.add(node, "PYSEC-004", f"Network module import '{mod_name}'")
        if mod_name in NATIVE_FFI_MODULES or top in NATIVE_FFI_MODULES:
            self.add(node, "PYSEC-007", f"Native FFI import '{mod_name}'")
        if top in ("base64", "codecs", "zlib"):
            self.has_decode_import = True

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            mod = alias.name
            local = alias.asname or mod.split(".")[0]
            self.aliases[local] = mod
            self._check_module_import(node, mod)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        mod = node.module or ""
        if mod:
            all_safe_sub = bool(node.names) and all(
                f"{mod}.{a.name}" in SAFE_NON_NET_SUBMODULES
                for a in node.names
            )
            if not all_safe_sub:
                self._check_module_import(node, mod)
        for alias in node.names:
            full = f"{mod}.{alias.name}" if mod else alias.name
            local = alias.asname or alias.name
            self.aliases[local] = full
            if (mod, alias.name) in UNSAFE_DESER_CALLS:
                self.add(node, "PYSEC-003", f"Unsafe deserializer '{full}'")
            if mod == "os" and alias.name in SHELL_OS_CALLS:
                self.add(node, "PYSEC-005", f"Direct shell '{full}'")
            if mod == "os" and alias.name in EXEC_OS_CALLS:
                self.add(node, "PYSEC-011", f"Direct process exec '{full}'")
            if mod == "os" and alias.name in PRIV_ESC_OS_CALLS:
                self.add(node, "PYSEC-010", f"Privilege call '{full}'")
            if mod == "pty" and alias.name == "spawn":
                self.add(node, "PYSEC-005", "Direct pty.spawn import")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        self._check_call(node)
        self.generic_visit(node)

    def _check_call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Name):
            resolved = self._resolve_root(func.id)
            if func.id in DYNAMIC_EXEC_FUNCS or resolved in DYNAMIC_EXEC_FUNCS:
                self.has_dyn_exec = True
                self.add(node, "PYSEC-002", f"Dynamic execution '{func.id}()'")
                return
            if "." in resolved:
                mod, attr = resolved.rsplit(".", 1)
                self._check_mod_attr_call(node, mod, attr)
                return

        if isinstance(func, ast.Attribute):
            full = _full_attr_name(func)
            if full:
                parts = full.split(".")
                root_mod = self._resolve_root(parts[0])
                attr = parts[-1]
                mod = (
                    f"{root_mod}.{'.'.join(parts[1:-1])}"
                    if len(parts) > 2
                    else root_mod
                )
                self._check_mod_attr_call(node, mod, attr)

        # Detect getattr(__builtins__/builtins, ...) dynamic lookup
        if isinstance(func, ast.Name) and func.id == "getattr":
            if node.args:
                arg0 = _full_attr_name(node.args[0])
                if arg0 in ("builtins", "__builtins__"):
                    self.has_dyn_exec = True
                    self.add(
                        node,
                        "PYSEC-002",
                        "Dynamic builtin lookup via getattr()",
                    )

    def _check_mod_attr_call(
        self, node: ast.Call, mod: str, attr: str
    ) -> None:
        top = mod.split(".")[0]
        if mod in ("builtins", "__builtins__") and attr in DYNAMIC_EXEC_FUNCS:
            self.has_dyn_exec = True
            self.add(node, "PYSEC-002", f"Dynamic execution '{mod}.{attr}()'")
        elif mod == "importlib" and attr == "import_module":
            if not node.args or _const_str(node.args[0]) is None:
                self.has_dyn_exec = True
                self.add(
                    node,
                    "PYSEC-002",
                    "Dynamic importlib.import_module() with non-literal arg",
                )
        elif (top, attr) in UNSAFE_DESER_CALLS:
            self.add(node, "PYSEC-003", f"Unsafe deserializer '{top}.{attr}()'")
        elif top == "yaml" and attr == "load":
            has_safe = any(
                kw.arg == "Loader"
                and _full_attr_name(kw.value)
                in ("SafeLoader", "yaml.SafeLoader")
                for kw in node.keywords
            )
            if not has_safe:
                self.add(
                    node, "PYSEC-003", "Unsafe yaml.load() without SafeLoader"
                )
        elif (top, attr) in NETWORK_ATTR_CALLS:
            self.add(node, "PYSEC-004", f"Network call '{top}.{attr}()'")
        elif top == "os" and attr in SHELL_OS_CALLS:
            self.add(node, "PYSEC-005", f"Direct shell 'os.{attr}()'")
        elif top == "os" and attr in EXEC_OS_CALLS:
            self.add(node, "PYSEC-011", f"Direct process exec 'os.{attr}()'")
        elif top == "os" and attr in PRIV_ESC_OS_CALLS:
            self.add(node, "PYSEC-010", f"Privilege escalation 'os.{attr}()'")
        elif top == "pty" and attr == "spawn":
            self.add(node, "PYSEC-005", "Direct 'pty.spawn()' call")
        elif top == "subprocess" and attr in (
            "run", "Popen", "call", "check_call", "check_output",
        ):
            self._check_subprocess_call(node, attr)
        elif top == "base64" and attr in (
            "b64decode", "b85decode", "b32decode",
        ):
            if node.args and isinstance(node.args[0], ast.Constant):
                val = node.args[0].value
                if isinstance(val, (str, bytes)) and len(val) > 64:
                    self.add(
                        node,
                        "PYSEC-009",
                        f"Large encoded blob ({len(val)} chars) in "
                        f"base64.{attr}()",
                    )

    def _check_subprocess_call(self, node: ast.Call, attr: str) -> None:
        for kw in node.keywords:
            if kw.arg == "shell" and _const_bool_true(kw.value):
                self.add(
                    node,
                    "PYSEC-005",
                    f"subprocess.{attr}(..., shell=True) prohibited",
                )
        if not node.args:
            return
        cmd_arg = node.args[0]
        if isinstance(cmd_arg, (ast.List, ast.Tuple)) and cmd_arg.elts:
            first = _const_str(cmd_arg.elts[0])
            if first:
                base = os.path.basename(first).lower()
                if base in DANGEROUS_BINARIES:
                    self.add(
                        node,
                        "PYSEC-006",
                        f"Restricted binary '{first}' in subprocess.{attr}()",
                    )
                if base in ("python", "python3") and len(cmd_arg.elts) >= 2:
                    arg1 = _const_str(cmd_arg.elts[1])
                    if arg1 == "-c":
                        self.add(
                            node,
                            "PYSEC-006",
                            f"Inline '{first} -c' in subprocess.{attr}()",
                        )
                if base == "chmod":
                    for elt in cmd_arg.elts[1:]:
                        s = _const_str(elt)
                        if s and ("+s" in s or "4755" in s or "6755" in s):
                            self.add(
                                node,
                                "PYSEC-010",
                                "Setuid chmod invocation in subprocess",
                            )
        elif isinstance(cmd_arg, ast.Constant) and isinstance(
            cmd_arg.value, str
        ):
            tok0 = cmd_arg.value.strip().split(" ", 1)[0]
            base = os.path.basename(tok0).lower()
            if base in DANGEROUS_BINARIES:
                self.add(
                    node,
                    "PYSEC-006",
                    f"Restricted command '{tok0}' in subprocess.{attr}()",
                )

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str):
            hit = _is_sensitive_path(node.value)
            if hit:
                self.add(
                    node,
                    "PYSEC-008",
                    f"Sensitive host path literal matching '{hit}'",
                )
        self.generic_visit(node)


def _classify_finding(
    finding: Finding,
    entry: Optional[PolicyEntry],
    actual_sha: str,
    blocked: List[Finding],
    warned: List[Finding],
    allowed: List[Finding],
) -> None:
    if finding.rule == "PYSEC-001" or entry is None:
        blocked.append(finding)
        return
    if finding.rule not in entry.rules:
        blocked.append(finding)
        return
    if entry.sha256 is not None and actual_sha != entry.sha256:
        blocked.append(
            Finding(
                finding.path,
                finding.line,
                finding.rule,
                f"{finding.detail} (SHA-256 pin mismatch: got "
                f"{actual_sha[:12]}..)",
            )
        )
        return
    if entry.severity == "warn":
        warned.append(finding)
    else:
        allowed.append(finding)


def scan_source(
    rel_path: str,
    source_bytes: bytes,
    allowlist: Dict[str, PolicyEntry],
) -> Tuple[List[Finding], List[Finding], List[Finding]]:
    """Scans Python bytes; returns (blocked, warned, allowed) findings."""
    blocked: List[Finding] = []
    warned: List[Finding] = []
    allowed: List[Finding] = []
    entry = allowlist.get(rel_path)
    actual_sha = hashlib.sha256(source_bytes).hexdigest()

    try:
        text = source_bytes.decode("utf-8")
    except UnicodeDecodeError:
        text = source_bytes.decode("latin-1")

    # 1. Unicode Trojan Source / BiDi check (never allowlistable)
    for idx, line in enumerate(text.splitlines(), 1):
        for ch in line:
            if ch in BIDI_CHARS:
                blocked.append(
                    Finding(
                        rel_path,
                        idx,
                        "PYSEC-001",
                        f"Unicode BiDi control U+{ord(ch):04X} detected",
                    )
                )
                break

    # 2. AST structural analysis
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        fnd = Finding(
            rel_path,
            exc.lineno or 1,
            "PYSEC-000",
            f"Python syntax error prevents audit: {exc.msg}",
        )
        _classify_finding(fnd, entry, actual_sha, blocked, warned, allowed)
        return blocked, warned, allowed

    visitor = SecurityVisitor(rel_path)
    visitor.visit(tree)

    if visitor.has_decode_import and visitor.has_dyn_exec:
        visitor.findings.append(
            Finding(
                rel_path,
                1,
                "PYSEC-009",
                "Combined base64/zlib/codecs import with dynamic execution",
            )
        )

    for finding in visitor.findings:
        _classify_finding(
            finding, entry, actual_sha, blocked, warned, allowed
        )

    return blocked, warned, allowed


def collect_repo_py_files() -> List[str]:
    """Lists all repository .py files excluding scratch/ and .git/."""
    res = subprocess.run(
        ["git", "ls-files", "*.py", "**/*.py"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    seen: Set[str] = set()
    files: List[str] = []
    if res.returncode == 0 and res.stdout.strip():
        for raw in res.stdout.splitlines():
            rel = raw.strip()
            if (
                rel
                and not rel.startswith("scratch/")
                and os.path.isfile(os.path.join(REPO_ROOT, rel))
                and rel not in seen
            ):
                seen.add(rel)
                files.append(rel)
    else:
        for root, dirs, names in os.walk(REPO_ROOT):
            dirs[:] = [
                d for d in dirs if d not in (".git", "scratch", "__pycache__")
            ]
            for name in names:
                if name.endswith(".py"):
                    rel = _norm_rel(os.path.join(root, name))
                    if rel not in seen:
                        seen.add(rel)
                        files.append(rel)
    return sorted(files)


def collect_staged_py_blobs() -> Tuple[List[Tuple[str, bytes]], List[str]]:
    """Returns staged (.py rel_path, blob_bytes) and modified policy files."""
    res = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    blobs: List[Tuple[str, bytes]] = []
    policy_touched: List[str] = []
    for raw in res.stdout.splitlines():
        rel = raw.strip()
        if not rel:
            continue
        if rel in POLICY_SENSITIVE_FILES:
            policy_touched.append(rel)
        if rel.endswith(".py"):
            show = subprocess.run(
                ["git", "show", f":{rel}"],
                cwd=REPO_ROOT,
                capture_output=True,
                check=True,
            )
            blobs.append((rel, show.stdout))
    return blobs, policy_touched


def collect_diff_py_files() -> List[str]:
    """Returns modified, staged, or untracked workspace .py files."""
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
        if (
            rel.endswith(".py")
            and not rel.startswith("scratch/")
            and os.path.isfile(os.path.join(REPO_ROOT, rel))
        ):
            files.append(rel)
    return sorted(set(files))


def parse_args(
    argv: List[str],
) -> Tuple[bool, bool, bool, str, str, List[str]]:
    """Parses CLI flags and target paths."""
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
        targets, policy_touched = collect_staged_py_blobs()
    elif mode_diff:
        for rel in collect_diff_py_files():
            with open(os.path.join(REPO_ROOT, rel), "rb") as fp:
                targets.append((rel, fp.read()))
    elif explicit:
        for path in explicit:
            rel = _norm_rel(path, base_root)
            with open(path, "rb") as fp:
                targets.append((rel, fp.read()))
    else:
        for rel in collect_repo_py_files():
            with open(os.path.join(REPO_ROOT, rel), "rb") as fp:
                targets.append((rel, fp.read()))

    if policy_touched:
        print(
            "[!] SECURITY NOTICE: Staged commit modifies security gate "
            "files (human review required):",
            flush=True,
        )
        for pfile in policy_touched:
            print(f"    - {pfile}", flush=True)

    all_blocked: List[Finding] = []
    all_warned: List[Finding] = []
    all_allowed: List[Finding] = []

    for rel, data in targets:
        blk, wrn, alw = scan_source(rel, data, allowlist)
        all_blocked.extend(blk)
        all_warned.extend(wrn)
        all_allowed.extend(alw)

    if all_warned:
        print(
            f"[!] Python security WARNING(S) ({len(all_warned)} "
            f"content-pinned finding(s)):",
            flush=True,
        )
        for item in all_warned:
            print(f"    [WARN] {item}", flush=True)

    if mode_summary and all_allowed:
        print(
            f"[*] Allowlisted capability findings ({len(all_allowed)}):",
            flush=True,
        )
        for item in all_allowed:
            print(f"    [ALLOW] {item}", flush=True)

    if all_blocked:
        print(
            f"[-] Python security audit FAILED: {len(all_blocked)} "
            f"unallowlisted finding(s) across {len(targets)} file(s):",
            flush=True,
        )
        for item in all_blocked:
            print(f"    {item}", flush=True)
        return 1

    print(
        f"[+] Python security audit PASSED: {len(targets)} file(s) scanned, "
        f"0 blocked, {len(all_warned)} warned, {len(all_allowed)} "
        f"allowlisted.",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
