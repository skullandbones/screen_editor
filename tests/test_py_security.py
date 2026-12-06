#!/usr/bin/env python3
"""
tests/test_py_security.py - Automated Python Security & Sandbox Test Suite

Validates check_py_security.py static AST / BiDi rules (PYSEC-000..PYSEC-011),
policy allowlist and --root resolution, non-overrideable BiDi enforcement,
and tools/py_sandbox_run.py runtime sys.addaudithook() containment.
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCANNER = os.path.join(REPO_ROOT, "check_py_security.py")
SANDBOX = os.path.join(REPO_ROOT, "tools", "py_sandbox_run.py")


def run_cmd(cmd):
    return subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def write_text(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fp:
        fp.write(content)


def step1_repo_baseline():
    print(
        "[*] Step 1: Running full repository security baseline audit...",
        flush=True,
    )
    res = run_cmd([sys.executable, SCANNER])
    out = res.stdout + res.stderr
    if res.returncode != 0 or "PASSED" not in out:
        print(
            f"[-] Step 1: Repository baseline audit failed "
            f"(rc={res.returncode}). Buffer: {repr(out[-300:])}",
            flush=True,
        )
        return False
    print(
        f"[+] Step 1: Baseline audit passed ({out.strip()}).",
        flush=True,
    )
    return True


def step2_static_rule_detection(tmpdir):
    print(
        "[*] Step 2: Verifying PYSEC-000..PYSEC-011 static rule detection...",
        flush=True,
    )
    bidi_ch = chr(0x202E)
    ssh_lit = "~/.ss" + "h/authorized" + "_keys"
    shadow_lit = "/etc/" + "shadow"
    hooks_lit = ".gi" + "t/hooks/post-commit"
    b64_blob = "A" * 80

    cases = [
        ("PYSEC-000", "bad_syntax.py", "def broken(:\n    pass\n"),
        (
            "PYSEC-001",
            "bidi_trojan.py",
            f"# comment {bidi_ch} hidden\nx = 1\n",
        ),
        ("PYSEC-002", "dyn_eval.py", "eval('1 + 1')\n"),
        (
            "PYSEC-002",
            "dyn_getattr.py",
            "import builtins\ngetattr(builtins, 'ev' + 'al')('1')\n",
        ),
        (
            "PYSEC-002",
            "dyn_importlib.py",
            "import importlib\nname = 'os'\nimportlib.import_module(name)\n",
        ),
        (
            "PYSEC-003",
            "bad_pickle.py",
            "import pickle\npickle.loads(b'abc')\n",
        ),
        (
            "PYSEC-003",
            "bad_yaml.py",
            "import yaml\nyaml.load('a: 1')\n",
        ),
        ("PYSEC-004", "net_sock.py", "import socket\n"),
        ("PYSEC-004", "net_urllib.py", "import urllib\n"),
        ("PYSEC-004", "net_urllib_req.py", "import urllib.request\n"),
        ("PYSEC-004", "net_urllib_from.py", "from urllib import request\n"),
        (
            "PYSEC-004",
            "net_urllib_mixed.py",
            "from urllib import parse, request\n",
        ),
        (
            "PYSEC-005",
            "shell_sys.py",
            "import os\nos.system('id')\n",
        ),
        (
            "PYSEC-005",
            "shell_true.py",
            "import subprocess\nsubprocess.run('id', shell=True)\n",
        ),
        (
            "PYSEC-006",
            "bad_curl.py",
            "import subprocess\nsubprocess.run(['curl', 'http://x'])\n",
        ),
        (
            "PYSEC-006",
            "bad_py_c.py",
            "import subprocess\nsubprocess.run(['python3', '-c', 'x=1'])\n",
        ),
        ("PYSEC-007", "bad_ctypes.py", "import ctypes\n"),
        (
            "PYSEC-008",
            "bad_ssh.py",
            f"p = '{ssh_lit}'\n",
        ),
        (
            "PYSEC-008",
            "bad_shadow.py",
            f"p = '{shadow_lit}'\n",
        ),
        (
            "PYSEC-008",
            "bad_hooks.py",
            f"p = '{hooks_lit}'\n",
        ),
        (
            "PYSEC-009",
            "bad_b64_blob.py",
            f"import base64\nbase64.b64decode('{b64_blob}')\n",
        ),
        (
            "PYSEC-009",
            "bad_b64_exec.py",
            "import base64\nexec('x=1')\n",
        ),
        (
            "PYSEC-010",
            "bad_setuid.py",
            "import os\nos.setuid(0)\n",
        ),
        (
            "PYSEC-010",
            "bad_suid_chmod.py",
            "import subprocess\nsubprocess.run(['chmod', '+s', '/tmp/x'])\n",
        ),
        (
            "PYSEC-011",
            "bad_exec.py",
            "import os\nos.execl('/bin/sh', 'sh')\n",
        ),
    ]

    empty_pol = os.path.join(tmpdir, "empty_policy.json")
    write_text(empty_pol, json.dumps({"allowlist": {}}))

    for expected_rule, fname, code in cases:
        fpath = os.path.join(tmpdir, "fixtures", fname)
        write_text(fpath, code)
        res = run_cmd([
            sys.executable,
            SCANNER,
            "--root",
            os.path.join(tmpdir, "fixtures"),
            "--policy",
            empty_pol,
            fpath,
        ])
        out = res.stdout + res.stderr
        if res.returncode == 0 or f"[{expected_rule}]" not in out:
            print(
                f"[-] Step 2: Expected {expected_rule} for {fname} "
                f"(rc={res.returncode}). Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return False

    print(
        f"[+] Step 2: All {len(cases)} malicious fixtures detected across "
        f"PYSEC-000..PYSEC-011.",
        flush=True,
    )
    return True


def step3_policy_and_bidi_immutability(tmpdir):
    print(
        "[*] Step 3: Verifying --root/--policy allowlisting and BiDi lock...",
        flush=True,
    )
    proj_root = os.path.join(tmpdir, "fake_repo")
    net_file = os.path.join(proj_root, "tools", "local_net.py")
    bidi_file = os.path.join(proj_root, "tools", "bidi_try.py")
    write_text(net_file, "import socket\n")
    write_text(bidi_file, f"# {chr(0x202E)} hidden\nx = 1\n")

    pol_path = os.path.join(tmpdir, "custom_policy.json")
    write_text(
        pol_path,
        json.dumps(
            {
                "allowlist": {
                    "tools/local_net.py": {"rules": ["PYSEC-004"]},
                    "tools/bidi_try.py": {"rules": ["PYSEC-001"]},
                }
            }
        ),
    )

    res_allow = run_cmd([
        sys.executable,
        SCANNER,
        "--root",
        proj_root,
        "--policy",
        pol_path,
        net_file,
    ])
    out_allow = res_allow.stdout + res_allow.stderr
    if res_allow.returncode != 0 or "1 allowlisted" not in out_allow:
        print(
            f"[-] Step 3: Allowlisted --root scan failed. "
            f"Buffer: {repr(out_allow[-300:])}",
            flush=True,
        )
        return False

    res_bidi = run_cmd([
        sys.executable,
        SCANNER,
        "--root",
        proj_root,
        "--policy",
        pol_path,
        bidi_file,
    ])
    out_bidi = res_bidi.stdout + res_bidi.stderr
    if res_bidi.returncode == 0 or "[PYSEC-001]" not in out_bidi:
        print(
            f"[-] Step 3: PYSEC-001 BiDi was improperly allowlisted! "
            f"Buffer: {repr(out_bidi[-300:])}",
            flush=True,
        )
        return False

    parse_file = os.path.join(proj_root, "tools", "url_parser.py")
    write_text(
        parse_file,
        "import urllib.parse\n"
        "from urllib.parse import urlparse\n"
        "from urllib import parse\n"
        "import urllib.error\n",
    )
    res_parse = run_cmd([
        sys.executable,
        SCANNER,
        "--root",
        proj_root,
        "--policy",
        pol_path,
        parse_file,
    ])
    out_parse = res_parse.stdout + res_parse.stderr
    if res_parse.returncode != 0 or "0 allowlisted" not in out_parse:
        print(
            f"[-] Step 3: Safe urllib.parse/urllib.error flagged as network! "
            f"Buffer: {repr(out_parse[-300:])}",
            flush=True,
        )
        return False

    # Verify SHA-256-pinned 'warn' severity and tamper re-blocking
    warn_file = os.path.join(proj_root, "tests", "loopback_fixture.py")
    warn_src = "import http.server\n"
    write_text(warn_file, warn_src)
    warn_sha = hashlib.sha256(warn_src.encode("utf-8")).hexdigest()
    pin_pol = os.path.join(tmpdir, "pinned_policy.json")
    write_text(
        pin_pol,
        json.dumps(
            {
                "allowlist": {
                    "tests/loopback_fixture.py": {
                        "rules": ["PYSEC-004"],
                        "severity": "warn",
                        "sha256": warn_sha,
                    }
                }
            }
        ),
    )

    res_warn = run_cmd([
        sys.executable,
        SCANNER,
        "--root",
        proj_root,
        "--policy",
        pin_pol,
        warn_file,
    ])
    out_warn = res_warn.stdout + res_warn.stderr
    if (
        res_warn.returncode != 0
        or "[WARN]" not in out_warn
        or "1 warned" not in out_warn
    ):
        print(
            f"[-] Step 3: SHA-256-pinned warn entry failed. "
            f"Buffer: {repr(out_warn[-300:])}",
            flush=True,
        )
        return False

    # Modify 1 byte: pin must break and revert immediately to hard BLOCK
    write_text(warn_file, warn_src + "# tampered\n")
    res_tamper = run_cmd([
        sys.executable,
        SCANNER,
        "--root",
        proj_root,
        "--policy",
        pin_pol,
        warn_file,
    ])
    out_tamper = res_tamper.stdout + res_tamper.stderr
    if (
        res_tamper.returncode == 0
        or "SHA-256 pin mismatch" not in out_tamper
    ):
        print(
            f"[-] Step 3: Tampered SHA-256-pinned file was not re-blocked! "
            f"Buffer: {repr(out_tamper[-300:])}",
            flush=True,
        )
        return False

    print(
        "[+] Step 3: Allowlist --root resolution, safe urllib.parse, "
        "SHA-256 warn pinning/tamper-block, and immutable PYSEC-001 verified.",
        flush=True,
    )
    return True


def step4_sandbox_benign_and_preflight(tmpdir):
    print(
        "[*] Step 4: Testing py_sandbox_run.py benign run & AST preflight...",
        flush=True,
    )
    marker = os.path.join(tmpdir, "benign_out.txt")
    benign = os.path.join(tmpdir, "benign.py")
    write_text(
        benign,
        "import sys\n"
        "with open(sys.argv[1], 'w', encoding='utf-8') as f:\n"
        "    f.write('SANDBOX_OK')\n"
        "print('BENIGN_DONE')\n",
    )

    res_ok = run_cmd([
        sys.executable,
        SANDBOX,
        benign,
        marker,
    ])
    out_ok = res_ok.stdout + res_ok.stderr
    if (
        res_ok.returncode != 0
        or "BENIGN_DONE" not in out_ok
        or not os.path.isfile(marker)
    ):
        print(
            f"[-] Step 4: Benign sandbox script failed "
            f"(rc={res_ok.returncode}). Buffer: {repr(out_ok[-300:])}",
            flush=True,
        )
        return False

    bad_static = os.path.join(tmpdir, "bad_static.py")
    write_text(bad_static, "import socket\nprint('SHOULD_NOT_RUN')\n")
    res_blk = run_cmd([
        sys.executable,
        SANDBOX,
        "--no-unshare",
        bad_static,
    ])
    out_blk = res_blk.stdout + res_blk.stderr
    if (
        res_blk.returncode == 0
        or "SHOULD_NOT_RUN" in out_blk
        or "[PYSEC-004]" not in out_blk
    ):
        print(
            f"[-] Step 4: Static preflight failed to block script. "
            f"Buffer: {repr(out_blk[-300:])}",
            flush=True,
        )
        return False

    print(
        "[+] Step 4: Sandbox executed benign script and blocked static "
        "violation prior to execution.",
        flush=True,
    )
    return True


def step5_sandbox_runtime_audit_hooks(tmpdir):
    print(
        "[*] Step 5: Testing py_sandbox_run.py runtime sys.addaudithook...",
        flush=True,
    )
    shadow_expr = "'/etc/' + 'shadow'"
    home_probe = os.path.expanduser("~/.se_py_sandbox_probe_must_fail")

    runtime_cases = [
        (
            "obfuscated_socket.py",
            "import importlib\n"
            "s = importlib.import_module('sock' + 'et')\n"
            "c = s.socket(s.AF_INET, s.SOCK_STREAM)\n"
            "c.connect(('1.1.1.1', 80))\n",
            "Sandbox blocked network event",
        ),
        (
            "obfuscated_os_system.py",
            "import importlib\n"
            "m = importlib.import_module('o' + 's')\n"
            "getattr(m, 'sys' + 'tem')('true')\n",
            "Sandbox blocked os.system()",
        ),
        (
            "obfuscated_sensitive_read.py",
            f"open({shadow_expr}, 'r')\n",
            "Sandbox blocked access to sensitive path",
        ),
        (
            "outside_workspace_write.py",
            f"open({home_probe!r}, 'w').write('x')\n",
            "Sandbox blocked write outside allowed roots",
        ),
        (
            "obfuscated_curl_subproc.py",
            "import subprocess\n"
            "subprocess.run(['cur' + 'l', '--version'])\n",
            "Sandbox blocked restricted binary",
        ),
    ]

    for fname, code, expected_msg in runtime_cases:
        fpath = os.path.join(tmpdir, "runtime", fname)
        write_text(fpath, code)
        res = run_cmd([
            sys.executable,
            SANDBOX,
            "--skip-static",
            "--no-unshare",
            fpath,
        ])
        out = res.stdout + res.stderr
        if res.returncode != 126 or expected_msg not in out:
            print(
                f"[-] Step 5: Runtime hook failed for {fname} "
                f"(rc={res.returncode}). Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return False

    if os.path.exists(home_probe):
        print(
            f"[-] Step 5: Sandbox failed to prevent file creation at "
            f"{home_probe}!",
            flush=True,
        )
        return False

    print(
        f"[+] Step 5: Runtime audit hook blocked all {len(runtime_cases)} "
        f"obfuscated backdoor behaviors.",
        flush=True,
    )
    return True


def main():
    t0 = time.time()
    skip_baseline = "--skip-baseline" in sys.argv[1:]
    with tempfile.TemporaryDirectory(prefix="se_pysec_test_") as tmpdir:
        steps = []
        if not skip_baseline:
            steps.append(step1_repo_baseline)
        steps.extend([
            lambda: step2_static_rule_detection(tmpdir),
            lambda: step3_policy_and_bidi_immutability(tmpdir),
            lambda: step4_sandbox_benign_and_preflight(tmpdir),
            lambda: step5_sandbox_runtime_audit_hooks(tmpdir),
        ])
        for fn in steps:
            if not fn():
                return 1

    elapsed = time.time() - t0
    print(
        f"[+] All Python Security Verification tests PASSED in {elapsed:.2f}s!",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
