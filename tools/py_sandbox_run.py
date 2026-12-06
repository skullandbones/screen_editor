#!/usr/bin/env python3
"""
tools/py_sandbox_run.py - Sandboxed Runtime Launcher for Python Scripts

Executes a Python script inside a defense-in-depth runtime sandbox combining:
  1. Static AST preflight via check_py_security.py (unless --skip-static).
  2. Optional Linux kernel network namespace isolation (bwrap --unshare-net
     or unshare -rn when permitted by the host kernel).
  3. Python 3 sys.addaudithook() runtime enforcement blocking network access,
     os.system(), native FFI dlopen, dangerous subprocesses, sensitive host
     paths, and writes outside the workspace or system temp directory.

Usage:
  python3 tools/py_sandbox_run.py [options] <script.py> [script_args...]
  python3 tools/py_sandbox_run.py [options] -m <module> [script_args...]

Options:
  --allow-net         Permit outbound/inbound network audit events
  --allow-loopback    Permit 127.0.0.1 / ::1 / localhost network events only
  --allow-ffi         Permit ctypes.dlopen native library loads
  --allow-write DIR   Permit filesystem writes under DIR (repeatable)
  --no-unshare        Skip kernel network namespace isolation (bwrap/unshare)
  --skip-static       Skip static AST preflight (runtime containment only)
  -m MODULE           Execute a Python module via runpy.run_module()
"""

import importlib.util
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
from typing import Any, List, Optional, Tuple

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import check_py_security as sec  # noqa: E402

SANDBOX_ENV_KEY = "SE_PY_SANDBOX_ACTIVE"

NET_BLOCKED_EVENTS = {
    "socket.connect",
    "socket.bind",
    "socket.getaddrinfo",
    "socket.getnameinfo",
    "socket.gethostbyname",
    "socket.sendto",
    "socket.sendmsg",
    "urllib.Request",
    "http.client.connect",
    "ftplib.connect",
    "smtplib.connect",
    "telnetlib.Telnet",
    "webbrowser.open",
}

LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}

SAFE_DEV_WRITE_PREFIXES = (
    "/dev/null",
    "/dev/tty",
    "/dev/ptmx",
    "/dev/pts/",
)


def _is_loopback_event(event: str, args: Tuple[Any, ...]) -> bool:
    if event in ("socket.connect", "socket.bind") and len(args) >= 2:
        addr = args[1]
        if isinstance(addr, tuple) and addr:
            return str(addr[0]) in LOOPBACK_HOSTS
    if event == "socket.getaddrinfo" and args:
        return str(args[0]) in LOOPBACK_HOSTS
    return False


def _is_write_open(mode: Any, flags: Any) -> bool:
    if isinstance(mode, str):
        for ch in ("w", "a", "x", "+"):
            if ch in mode:
                return True
    if isinstance(flags, int):
        write_mask = (
            os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
        )
        if flags & write_mask:
            return True
    return False


def _path_within_roots(real_path: str, roots: List[str]) -> bool:
    for prefix in SAFE_DEV_WRITE_PREFIXES:
        if real_path == prefix or real_path.startswith(prefix):
            return True
    for root in roots:
        if real_path == root or real_path.startswith(root + os.sep):
            return True
    return False


def _check_sensitive(path_str: str) -> Optional[str]:
    for pat in sec.SENSITIVE_PATH_PATTERNS:
        if pat.search(path_str):
            return pat.pattern
    return None


def install_audit_hook(
    allow_net: bool,
    allow_loopback: bool,
    allow_ffi: bool,
    write_roots: List[str],
) -> None:
    """Installs a permanent Python 3 sys.addaudithook() runtime guard."""
    real_roots = [os.path.realpath(r) for r in write_roots]

    def audit_hook(event: str, args: Tuple[Any, ...]) -> None:
        if event == "os.system":
            raise PermissionError("Sandbox blocked os.system() execution")

        if event == "ctypes.dlopen" and not allow_ffi:
            raise PermissionError(
                f"Sandbox blocked ctypes.dlopen({args!r})"
            )

        if event in NET_BLOCKED_EVENTS and not allow_net:
            if not (allow_loopback and _is_loopback_event(event, args)):
                raise PermissionError(
                    f"Sandbox blocked network event '{event}' ({args!r})"
                )

        if event == "subprocess.Popen" and len(args) >= 2:
            executable, argv = args[0], args[1]
            cmd0 = ""
            if isinstance(executable, (str, bytes)):
                cmd0 = os.fsdecode(executable)
            elif isinstance(argv, (list, tuple)) and argv:
                cmd0 = os.fsdecode(argv[0])
            base = os.path.basename(cmd0).lower()
            if base in sec.DANGEROUS_BINARIES:
                raise PermissionError(
                    f"Sandbox blocked restricted binary '{cmd0}'"
                )
            if (
                base in ("python", "python3")
                and isinstance(argv, (list, tuple))
                and len(argv) >= 2
                and os.fsdecode(argv[1]) == "-c"
            ):
                raise PermissionError(
                    f"Sandbox blocked inline '{cmd0} -c' invocation"
                )

        if event == "os.chmod" and len(args) >= 2:
            mode = args[1]
            if isinstance(mode, int) and (mode & 0o6000):
                raise PermissionError(
                    f"Sandbox blocked setuid/setgid chmod ({oct(mode)})"
                )

        if event in ("os.remove", "os.rmdir") and args:
            path_str = os.fsdecode(args[0])
            real_p = os.path.realpath(path_str)
            if _check_sensitive(path_str) or not _path_within_roots(
                real_p, real_roots
            ):
                raise PermissionError(
                    f"Sandbox blocked '{event}' on '{real_p}'"
                )

        if event == "os.rename" and len(args) >= 2:
            for raw_p in (args[0], args[1]):
                path_str = os.fsdecode(raw_p)
                real_p = os.path.realpath(path_str)
                if _check_sensitive(path_str) or not _path_within_roots(
                    real_p, real_roots
                ):
                    raise PermissionError(
                        f"Sandbox blocked os.rename involving '{real_p}'"
                    )

        if event == "open" and len(args) >= 3:
            raw_path, mode, flags = args[0], args[1], args[2]
            if isinstance(raw_path, int):
                return
            try:
                path_str = os.fsdecode(raw_path)
            except TypeError:
                return
            hit = _check_sensitive(path_str)
            if hit:
                raise PermissionError(
                    f"Sandbox blocked access to sensitive path '{path_str}'"
                )
            if _is_write_open(mode, flags):
                real_p = os.path.realpath(path_str)
                if not _path_within_roots(real_p, real_roots):
                    raise PermissionError(
                        f"Sandbox blocked write outside allowed roots: "
                        f"'{real_p}'"
                    )

    sys.addaudithook(audit_hook)


def _try_kernel_net_isolation(orig_args: List[str]) -> Optional[int]:
    """Re-executes launcher in an isolated network namespace if available."""
    child_env = os.environ.copy()
    child_env[SANDBOX_ENV_KEY] = "1"
    self_path = os.path.abspath(__file__)

    bwrap_bin = shutil.which("bwrap")
    if bwrap_bin:
        probe = subprocess.run(
            [bwrap_bin, "--unshare-net", "--dev-bind", "/", "/", "true"],
            capture_output=True,
            check=False,
        )
        if probe.returncode == 0:
            res = subprocess.run(
                [
                    bwrap_bin,
                    "--unshare-net",
                    "--dev-bind",
                    "/",
                    "/",
                    sys.executable,
                    self_path,
                    *orig_args,
                ],
                env=child_env,
                check=False,
            )
            return res.returncode

    unshare_bin = shutil.which("unshare")
    if unshare_bin:
        probe = subprocess.run(
            [unshare_bin, "-rn", "true"],
            capture_output=True,
            check=False,
        )
        if probe.returncode == 0:
            res = subprocess.run(
                [
                    unshare_bin,
                    "-rn",
                    sys.executable,
                    self_path,
                    *orig_args,
                ],
                env=child_env,
                check=False,
            )
            return res.returncode

    return None


def parse_args(
    argv: List[str],
) -> Tuple[bool, bool, bool, bool, bool, bool, List[str], str, List[str]]:
    """Parses sandbox options and separates target script/module + args."""
    allow_net = False
    allow_loopback = False
    allow_ffi = False
    no_unshare = False
    skip_static = False
    is_module = False
    extra_writes: List[str] = []

    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--allow-net":
            allow_net = True
        elif arg == "--allow-loopback":
            allow_loopback = True
        elif arg == "--allow-ffi":
            allow_ffi = True
        elif arg == "--no-unshare":
            no_unshare = True
        elif arg == "--skip-static":
            skip_static = True
        elif arg == "--allow-write" and i + 1 < len(argv):
            i += 1
            extra_writes.append(argv[i])
        elif arg == "-m" and i + 1 < len(argv):
            is_module = True
            i += 1
            break
        elif arg == "--":
            i += 1
            break
        elif arg.startswith("-"):
            raise ValueError(f"Unknown sandbox option: {arg}")
        else:
            break
        i += 1

    if i >= len(argv):
        raise ValueError(
            "Usage: py_sandbox_run.py [options] [-m module | script.py] "
            "[args...]"
        )

    target = argv[i]
    script_args = argv[i + 1 :]
    return (
        allow_net,
        allow_loopback,
        allow_ffi,
        no_unshare,
        skip_static,
        is_module,
        extra_writes,
        target,
        script_args,
    )


def main() -> int:
    orig_args = sys.argv[1:]
    try:
        (
            allow_net,
            allow_loopback,
            allow_ffi,
            no_unshare,
            skip_static,
            is_module,
            extra_writes,
            target,
            script_args,
        ) = parse_args(orig_args)
    except ValueError as exc:
        print(f"[-] {exc}", file=sys.stderr, flush=True)
        return 2

    if is_module:
        spec = importlib.util.find_spec(target)
        if spec is None or not spec.origin or not os.path.isfile(spec.origin):
            print(
                f"[-] py_sandbox_run: Target module not found: {target}",
                file=sys.stderr,
                flush=True,
            )
            return 2
        target_abs = os.path.abspath(spec.origin)
    else:
        target_abs = os.path.abspath(target)
        if not os.path.isfile(target_abs):
            print(
                f"[-] py_sandbox_run: Target script not found: {target}",
                file=sys.stderr,
                flush=True,
            )
            return 2

    # 1. Static AST security preflight before execution
    if not skip_static:
        allowlist = sec.load_policy()
        rel = sec._norm_rel(target_abs)
        with open(target_abs, "rb") as fp:
            blocked, warned, _ = sec.scan_source(rel, fp.read(), allowlist)
        if warned:
            for item in warned:
                print(
                    f"[!] py_sandbox_run WARNING: {item}",
                    file=sys.stderr,
                    flush=True,
                )
        if blocked:
            print(
                f"[-] py_sandbox_run: Static security preflight FAILED "
                f"for {rel}:",
                file=sys.stderr,
                flush=True,
            )
            for item in blocked:
                print(f"    {item}", file=sys.stderr, flush=True)
            return 1

    # 2. Optional kernel network namespace isolation
    if (
        not allow_net
        and not allow_loopback
        and not no_unshare
        and os.environ.get(SANDBOX_ENV_KEY) != "1"
    ):
        rc = _try_kernel_net_isolation(orig_args)
        if rc is not None:
            return rc

    # 3. Runtime Python 3 audit hook enforcement
    write_roots = [REPO_ROOT, tempfile.gettempdir()] + extra_writes
    install_audit_hook(
        allow_net=allow_net,
        allow_loopback=allow_loopback,
        allow_ffi=allow_ffi,
        write_roots=write_roots,
    )

    # 4. Execute target script or module under active runtime sandbox
    sys.argv = [target_abs] + script_args
    if not is_module:
        target_dir = os.path.dirname(target_abs)
        if target_dir not in sys.path:
            sys.path.insert(0, target_dir)

    try:
        if is_module:
            runpy.run_module(target, run_name="__main__", alter_sys=True)
        else:
            runpy.run_path(target_abs, run_name="__main__")
    except PermissionError as exc:
        print(f"[-] {exc}", file=sys.stderr, flush=True)
        return 126
    return 0


if __name__ == "__main__":
    sys.exit(main())
