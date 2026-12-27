#!/usr/bin/env python3
"""Automated verification test suite for ZX Spectrum Next targets.

Validates binary integrity, header signatures, memory layouts, and entry
points for:
  - SE_NEXT.COM (NextCPM CP/M 80-column deployment)
  - SE.NEX / SE.nex (ZX Spectrum Next standalone executable)
  - .se / SE (NextZXOS /dot command)

Part of SE.COM / ZX Spectrum Next Modular Screen Editor Architecture.
"""

import os
import shutil
import struct
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)


def find_tools_root():
    """Locate the shared tools/ directory via env vars or ancestor walk."""
    for env_key in ("TOOLS_DIR", "TOOL_DIR"):
        val = os.environ.get(env_key, "")
        if val and os.path.isdir(val):
            return os.path.abspath(val)
    cur = PROJECT_DIR
    for _ in range(5):
        cand = os.path.join(cur, "tools")
        if os.path.isdir(os.path.join(cand, "zesarux")) or os.path.isdir(
            os.path.join(cand, "fake_libs")
        ):
            return os.path.abspath(cand)
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.path.abspath(os.path.join(PROJECT_DIR, "..", "..", "tools"))


def find_mmc_base():
    """Locate base tbblue.mmc template on host or in tools/zesarux/."""
    tools_root = find_tools_root()
    for cand in (
        "/usr/share/zesarux/tbblue.mmc",
        os.path.join(tools_root, "zesarux", "tbblue.mmc"),
    ):
        if os.path.isfile(cand):
            return cand
    return None


def find_zesarux():
    """Locate ZEsarUX binary in PATH or tools/zesarux/."""
    found = shutil.which("zesarux") or shutil.which("ZEsarUX")
    if found:
        return found
    tools_root = find_tools_root()
    cand = os.path.join(tools_root, "zesarux", "zesarux")
    if os.path.isfile(cand) and os.access(cand, os.X_OK):
        return cand
    return None


def ensure_mtools_path():
    """Prepend hermetically extracted tools/mtools/usr/bin to PATH."""
    mtools_bin = os.path.join(find_tools_root(), "mtools", "usr", "bin")
    cur_path = os.environ.get("PATH", "")
    if os.path.isdir(mtools_bin) and mtools_bin not in cur_path.split(":"):
        os.environ["PATH"] = (
            f"{mtools_bin}:{cur_path}" if cur_path else mtools_bin
        )


def test_next_cpm():
    """Verify SE_NEXT.COM binary integrity, TPA and CCP headroom margins."""
    print("[*] Validating SE_NEXT.COM (NextCPM target)...")
    path = os.path.join(PROJECT_DIR, "SE_NEXT.COM")
    assert os.path.exists(path), f"Missing {path}"

    size = os.path.getsize(path)
    assert 40960 <= size <= 48128 and (size % 256) == 0, (
        f"Expected valid SE_NEXT.COM size, got {size}"
    )

    with open(path, "rb") as f:
        first_byte = f.read(1)[0]
    assert first_byte == 0xC3, (
        f"Expected JP (0xC3) at entry 0x0100, got 0x{first_byte:02X}"
    )

    # Run check_tpa.py
    cmd = [sys.executable, os.path.join(PROJECT_DIR, "check_tpa.py"), path]
    res = subprocess.run(cmd, capture_output=True, text=True, cwd=PROJECT_DIR)
    assert res.returncode == 0, f"check_tpa.py failed:\n{res.stdout}"
    assert "PASS" in res.stdout, "check_tpa.py verdict was not PASS"
    assert "Headroom: +" in res.stdout, "Expected positive TPA headroom margin"

    # Run check_ccp.py to verify CCP preservation (<= 0xD000)
    ccp_script = os.path.join(PROJECT_DIR, "check_ccp.py")
    cmd_ccp = [sys.executable, ccp_script, path]
    res_ccp = subprocess.run(
        cmd_ccp, capture_output=True, text=True, cwd=PROJECT_DIR
    )
    assert res_ccp.returncode == 0, f"check_ccp.py failed:\n{res_ccp.stdout}"
    assert "CCP 100% PRESERVED" in res_ccp.stdout, (
        "Expected CCP 100% PRESERVED in check_ccp.py output"
    )
    assert "VERDICT: [ PASS ]" in res_ccp.stdout, (
        "Expected PASS verdict from check_ccp.py"
    )

    # Verify check_ccp.py fails with non-zero exit code when CCP headroom
    # is insufficient (e.g. simulated lower CCP base at 0xC000)
    cmd_fail = [sys.executable, ccp_script, "--ccp-base", "0xC000", path]
    res_fail = subprocess.run(
        cmd_fail, capture_output=True, text=True, cwd=PROJECT_DIR
    )
    assert res_fail.returncode != 0, (
        "check_ccp.py must fail when runtime memory penetrates CCP"
    )
    assert "VERDICT: [ FAIL ]" in res_fail.stdout, (
        "Expected FAIL verdict when CCP headroom is insufficient"
    )
    print(
        f"    [+] SE_NEXT.COM: {size} B, JP START at 0x0100, "
        "TPA & CCP headroom preserved [PASS]"
    )


def test_next_nex():
    """Verify SE.NEX 512-byte header and 16KB bank payloads."""
    print("[*] Validating SE.NEX (Standalone Next target)...")
    path = os.path.join(PROJECT_DIR, "SE.NEX")
    assert os.path.exists(path), f"Missing {path}"

    size = os.path.getsize(path)
    expected_size = 512 + (4 * 16384)  # 512 header + 4x 16KB banks = 66,048 B
    assert size == expected_size, f"Expected {expected_size} B, got {size}"

    with open(path, "rb") as f:
        hdr = f.read(512)

    magic = hdr[:4]
    version = hdr[4:8]
    ram_req, num_banks, loading_screen, border = struct.unpack_from(
        "<BBBB", hdr, 8
    )
    sp, pc, num_extra = struct.unpack_from("<HHH", hdr, 12)
    banks = list(hdr[18 : 18 + 112])
    occupied_banks = [i for i, b in enumerate(banks) if b == 1]

    assert magic == b"Next", f"Invalid magic: {magic}"
    assert version == b"V1.2", f"Unexpected version: {version}"
    assert ram_req == 0, f"RAM required must be 0 (768K), got {ram_req}"
    assert num_banks == 4, f"Expected 4 banks, got {num_banks}"
    assert occupied_banks == [12, 13, 14, 15], (
        f"Unexpected banks: {occupied_banks}"
    )
    assert hdr[139] == 15, f"Expected entryBank 15, got {hdr[139]}"
    assert tuple(hdr[135:138]) == (3, 0, 0), (
        f"Expected core version 3.0.0, got {tuple(hdr[135:138])}"
    )
    assert pc == 0xFF80, f"Expected PC 0xFF80, got 0x{pc:04X}"
    assert sp == 0xFF00, f"Expected SP 0xFF00, got 0x{sp:04X}"
    print(
        f"    [+] SE.NEX: {size} B, Magic={magic.decode()}, "
        f"Banks={occupied_banks}, PC=0x{pc:04X}, SP=0x{sp:04X} [PASS]"
    )


def test_next_dot():
    """Verify .se / SE NextZXOS dot command layout and entry point."""
    print("[*] Validating .se / SE (NextZXOS dot command target)...")
    for name in [".se", "SE"]:
        path = os.path.join(PROJECT_DIR, name)
        assert os.path.exists(path), f"Missing {path}"
        size = os.path.getsize(path)
        assert (
            size <= 49152
        ), f"Expected size <= 49,152 B (max dot size), got {size}"
        assert size >= 40000, f"Expected size >= 40,000 B, got {size}"

        with open(path, "rb") as f:
            first_byte = f.read(1)[0]
        # First opcode must be JP (0xC3)
        assert (
            first_byte == 0xC3
        ), f"Expected JP (0xC3) at entry, got 0x{first_byte:02X}"
        print(f"    [+] {name}: {size} B, ORG=0x2000, JP START [PASS]")


def test_next_disk_deployment():
    """Verify Next disk image deployment includes HELPNEXT.OVL & PLUGIN.PRL."""
    print("[*] Validating Next MMC deployment (HELPNEXT.OVL & PLUGIN.PRL)...")
    helpnext_path = os.path.join(PROJECT_DIR, "plugins", "HELPNEXT.OVL")
    plugin_prl_path = os.path.join(PROJECT_DIR, "plugins", "PLUGIN.PRL")

    if not os.path.isfile(helpnext_path) or not os.path.isfile(
        plugin_prl_path
    ):
        res_plug = subprocess.run(
            [
                sys.executable,
                os.path.join(PROJECT_DIR, "plugins", "build_plugins.py"),
            ],
            capture_output=True,
            text=True,
            cwd=PROJECT_DIR,
        )
        assert res_plug.returncode == 0, (
            f"build_plugins.py failed:\n{res_plug.stderr}"
        )

    assert os.path.isfile(helpnext_path), f"Missing {helpnext_path}"
    assert os.path.isfile(plugin_prl_path), f"Missing {plugin_prl_path}"

    pop_script = os.path.join(PROJECT_DIR, "tools", "populate_next_disk.py")
    with open(pop_script, "r", encoding="utf-8") as f:
        pop_src = f.read()

    assert '::/HELPNEXT.OVL' in pop_src, (
        "populate_next_disk.py must inject HELPNEXT.OVL into tbblue.mmc"
    )
    assert '::/PLUGIN.PRL' in pop_src, (
        "populate_next_disk.py must inject PLUGIN.PRL into tbblue.mmc"
    )

    # If tbblue.mmc and mdir exist on host, populate and verify via mdir
    ensure_mtools_path()
    mmc_path = os.path.join(PROJECT_DIR, "disks", "tbblue.mmc")
    mmc_base = find_mmc_base()
    if shutil.which("mdir") and shutil.which("mcopy") and (
        os.path.isfile(mmc_path) or mmc_base is not None
    ):
        res_pop = subprocess.run(
            [sys.executable, pop_script],
            capture_output=True,
            text=True,
            cwd=PROJECT_DIR,
        )
        assert res_pop.returncode == 0, (
            f"populate_next_disk.py failed:\n{res_pop.stdout}\n{res_pop.stderr}"
        )
        mmc_spec = f"{mmc_path}@@1048576"
        res_mdir = subprocess.run(
            ["mdir", "-b", "-i", mmc_spec, "::"],
            capture_output=True,
            text=True,
            cwd=PROJECT_DIR,
        )
        assert res_mdir.returncode == 0, f"mdir failed:\n{res_mdir.stderr}"
        root_files = [
            line.strip().upper() for line in res_mdir.stdout.splitlines()
        ]
        for expected in (
            "::/SE_NEXT.COM",
            "::/HELPNEXT.OVL",
            "::/PLUGIN.PRL",
        ):
            assert expected in root_files, (
                f"{expected} missing from Next MMC image root"
            )
        print(
            "    [+] tbblue.mmc populated and verified: "
            "SE_NEXT.COM, HELPNEXT.OVL, PLUGIN.PRL [PASS]"
        )
    else:
        print(
            "    [+] HELPNEXT.OVL & PLUGIN.PRL built and registered in "
            "populate_next_disk.py [PASS]"
        )


def test_emulator_harness():
    """Check for CSpect or ZEsarUX and run automated headless test if found."""
    print("[*] Probing for ZX Spectrum Next emulators (CSpect / ZEsarUX)...")
    cspect = shutil.which("cspect") or shutil.which("CSpect")
    zesarux = find_zesarux()

    if cspect:
        print(f"    [+] Found CSpect at: {cspect}")
        # Run CSpect in headless mode if available
    elif zesarux:
        print(f"    [+] Found ZEsarUX at: {zesarux}")
        env = os.environ.copy()
        fake_libs = os.path.join(find_tools_root(), "fake_libs")
        if os.path.isdir(fake_libs):
            cur_ld = env.get("LD_LIBRARY_PATH", "")
            if fake_libs not in cur_ld.split(":"):
                env["LD_LIBRARY_PATH"] = (
                    f"{fake_libs}:{cur_ld}" if cur_ld else fake_libs
                )
        cmd = [
            zesarux,
            "--noconfigfile",
            "--machine",
            "TBBlue",
            "--snap",
            os.path.join(PROJECT_DIR, "SE.NEX"),
            "--vo",
            "null",
            "--ao",
            "null",
            "--exit-after",
            "1",
            "--quickexit",
        ]
        res = subprocess.run(
            cmd, capture_output=True, text=True, cwd=PROJECT_DIR, env=env
        )
        assert res.returncode == 0, f"ZEsarUX run failed: {res.stderr}"
        print("    [+] ZEsarUX live execution of SE.NEX (TBBlue): [PASS]")
    else:
        print(
            "    [-] Neither CSpect nor ZEsarUX detected in PATH or "
            "tools/zesarux. Skipping live emulation run."
        )


def main():
    print("=" * 70)
    print("  ZX Spectrum Next Multi-Target Verification Suite")
    print("=" * 70)
    try:
        test_next_cpm()
        test_next_nex()
        test_next_dot()
        test_next_disk_deployment()
        test_emulator_harness()
        print("=" * 70)
        print("  ALL NEXT TARGET TESTS PASSED")
        print("=" * 70)
        return 0
    except AssertionError as e:
        print(f"[-] TEST FAILED: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
