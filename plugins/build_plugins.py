#!/usr/bin/env python3
"""
build_plugins.py - Assembles and packages SE.COM reference plugins.
Generates:
  - plugins/ROT13.PRL (CP/M 3 Page-Relocatable format)
  - plugins/WORDCNT.OVL (CP/M 3 Overlay format)
"""

import os
import shutil
import subprocess
import sys


def find_z80asm(repo_root):
    """Locate z88dk-z80asm binary honoring environment variables and paths."""
    # 1. Direct environment variable Z80ASM_BIN
    env_z80asm = os.environ.get("Z80ASM_BIN", "").strip()
    if env_z80asm:
        if not os.path.isabs(env_z80asm):
            for base in [os.getcwd(), repo_root]:
                cand = os.path.abspath(os.path.join(base, env_z80asm))
                if os.path.isfile(cand) and os.access(cand, os.X_OK):
                    return cand
        elif os.path.isfile(env_z80asm) and os.access(env_z80asm, os.X_OK):
            return env_z80asm

    # 2. Determine tools directory from TOOLS_DIR, TOOL_DIR, or WORKSPACE_ROOT
    tools_roots = []
    env_tools_dir = (
        os.environ.get("TOOLS_DIR", "").strip()
        or os.environ.get("TOOL_DIR", "").strip()
    )
    if env_tools_dir:
        if os.path.isabs(env_tools_dir):
            tools_roots.append(env_tools_dir)
        else:
            tools_roots.append(os.path.abspath(env_tools_dir))
            tools_roots.append(
                os.path.abspath(os.path.join(repo_root, env_tools_dir))
            )

    env_ws = os.environ.get("WORKSPACE_ROOT", "").strip()
    if env_ws:
        if os.path.isabs(env_ws):
            tools_roots.append(os.path.join(env_ws, "tools"))
        else:
            tools_roots.append(
                os.path.abspath(os.path.join(env_ws, "tools"))
            )
            tools_roots.append(
                os.path.abspath(os.path.join(repo_root, env_ws, "tools"))
            )

    # Default fallback search locations relative to repo_root
    home_dir = os.path.expanduser("~")
    tools_roots.extend([
        os.path.abspath(os.path.join(repo_root, "..", "se_tools")),
        os.path.abspath(os.path.join(repo_root, "..", "tools")),
        os.path.abspath(os.path.join(repo_root, "..", "..", "se_tools")),
        os.path.abspath(os.path.join(repo_root, "..", "..", "tools")),
        os.path.abspath(os.path.join(repo_root, "..", "..", "..", "se_tools")),
        os.path.abspath(os.path.join(repo_root, "..", "..", "..", "tools")),
        os.path.abspath(os.path.join(repo_root, "se_tools")),
        os.path.abspath(os.path.join(repo_root, "tools")),
        os.path.join(home_dir, "projects", "se_tools"),
        os.path.join(home_dir, "projects", "tools"),
        os.path.join(home_dir, "se_tools"),
        os.path.join(home_dir, "tools"),
    ])

    for tr in tools_roots:
        candidates = [
            os.path.join(tr, "z88dk", "bin", "z88dk-z80asm"),
            os.path.join(tr, "bin", "z88dk-z80asm"),
            os.path.join(tr, "z88dk-z80asm"),
            os.path.abspath(
                os.path.join(tr, "..", "..", "z88dk", "bin", "z88dk-z80asm")
            ),
        ]
        for c in candidates:
            if os.path.isfile(c) and os.access(c, os.X_OK):
                return c

    # 3. Check system PATH
    sys_z80asm = shutil.which("z88dk-z80asm")
    if sys_z80asm:
        return sys_z80asm

    raise FileNotFoundError(
        "Could not locate 'z88dk-z80asm'. Please set TOOLS_DIR, TOOL_DIR, "
        "or Z80ASM_BIN environment variable or pass TOOLS_DIR to make."
    )


def main():
    plugin_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(plugin_dir)

    z80asm_bin = find_z80asm(repo_root)
    print(f"[*] Using assembler: {z80asm_bin}")
    mkprl_bin = os.path.join(repo_root, "tools", "mkprl.py")
    pv_bin = os.path.join(repo_root, "tools", "plugin_versions.py")
    subprocess.run(
        [sys.executable, pv_bin, "--check", "--gen-headers"],
        check=True,
    )

    # 1. Build ROT13.PRL
    # Assemble at 0100h
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'rot13_100.bin')}",
                    os.path.join(plugin_dir, "rot13.asm")], check=True)

    # Prepare temporary source at 0200h for relocation bitmap computation
    rot13_200_asm = os.path.join(plugin_dir, "rot13_200.asm")
    with open(os.path.join(plugin_dir, "rot13.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(rot13_200_asm, "w") as f:
        f.write(src)

    # Assemble at 0200h
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'rot13_200.bin')}",
                    rot13_200_asm], check=True)
    if os.path.exists(rot13_200_asm):
        os.remove(rot13_200_asm)

    # Package into ROT13.PRL
    subprocess.run([sys.executable, mkprl_bin, "-n", "ROT13",
                    "-o", os.path.join(plugin_dir, "ROT13.PRL"),
                    "--tpa", "--mutate", "--has-about",
                    os.path.join(plugin_dir, "rot13_100.bin"),
                    os.path.join(plugin_dir, "rot13_200.bin")], check=True)

    # 2. Build WORDCNT.OVL (4KB Page-Relocatable Overlay for Far RAM & TPA)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'wordcnt_100.bin')}",
                    os.path.join(plugin_dir, "wordcnt.asm")], check=True)

    wordcnt_200_asm = os.path.join(plugin_dir, "wordcnt_200.asm")
    with open(os.path.join(plugin_dir, "wordcnt.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(wordcnt_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'wordcnt_200.bin')}",
                    wordcnt_200_asm], check=True)
    if os.path.exists(wordcnt_200_asm):
        os.remove(wordcnt_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "WORDCNT",
                    "-o", os.path.join(plugin_dir, "WORDCNT.OVL"),
                    "--tpa", "--far", "--modal", "--has-about",
                    "--has-config",
                    os.path.join(plugin_dir, "wordcnt_100.bin"),
                    os.path.join(plugin_dir, "wordcnt_200.bin")], check=True)

    # 3. Build BEAUTIFY.PRL (CP/M 3 Page-Relocatable, Far-RAM & TPA executable)
    # Assemble at 0100h
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'beautify_100.bin')}",
                    os.path.join(plugin_dir, "beautify.asm")], check=True)

    # Prepare temporary source at 0200h for relocation bitmap computation
    beautify_200_asm = os.path.join(plugin_dir, "beautify_200.asm")
    with open(os.path.join(plugin_dir, "beautify.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(beautify_200_asm, "w") as f:
        f.write(src)

    # Assemble at 0200h
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'beautify_200.bin')}",
                    beautify_200_asm], check=True)
    if os.path.exists(beautify_200_asm):
        os.remove(beautify_200_asm)

    # Package into BEAUTIFY.PRL (8K Slot Class, Sub-allocated, TPA Exec)
    subprocess.run([sys.executable, mkprl_bin, "-n", "BEAUTIFY",
                    "-o", os.path.join(plugin_dir, "BEAUTIFY.PRL"),
                    "--size", "8k",
                    "--tpa", "--mutate", "--has-about", "--has-config",
                    "--bss", "292",
                    os.path.join(plugin_dir, "beautify_100.bin"),
                    os.path.join(plugin_dir, "beautify_200.bin")], check=True)

    # 4. Build MIDPLUG.PRL (8KB Slot Class)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'midplug_100.bin')}",
                    os.path.join(plugin_dir, "midplug.asm")], check=True)

    midplug_200_asm = os.path.join(plugin_dir, "midplug_200.asm")
    with open(os.path.join(plugin_dir, "midplug.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(midplug_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'midplug_200.bin')}",
                    midplug_200_asm], check=True)
    if os.path.exists(midplug_200_asm):
        os.remove(midplug_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "MIDPLUG",
                    "-o", os.path.join(plugin_dir, "MIDPLUG.PRL"),
                    "--size", "8k", "--far", "--modal", "--has-about",
                    os.path.join(plugin_dir, "midplug_100.bin"),
                    os.path.join(plugin_dir, "midplug_200.bin")], check=True)

    # 5. Build HALFPLUG.PRL (16KB Slot Class)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'halfplug_100.bin')}",
                    os.path.join(plugin_dir, "halfplug.asm")], check=True)

    halfplug_200_asm = os.path.join(plugin_dir, "halfplug_200.asm")
    with open(os.path.join(plugin_dir, "halfplug.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(halfplug_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'halfplug_200.bin')}",
                    halfplug_200_asm], check=True)
    if os.path.exists(halfplug_200_asm):
        os.remove(halfplug_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "HALFPLUG",
                    "-o", os.path.join(plugin_dir, "HALFPLUG.PRL"),
                    "--size", "16k", "--far", "--modal", "--has-about",
                    os.path.join(plugin_dir, "halfplug_100.bin"),
                    os.path.join(plugin_dir, "halfplug_200.bin")], check=True)

    # 6. Build BIGPLUG.PRL (32KB Slot Class)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'bigplug_100.bin')}",
                    os.path.join(plugin_dir, "bigplug.asm")], check=True)

    bigplug_200_asm = os.path.join(plugin_dir, "bigplug_200.asm")
    with open(os.path.join(plugin_dir, "bigplug.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(bigplug_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'bigplug_200.bin')}",
                    bigplug_200_asm], check=True)
    if os.path.exists(bigplug_200_asm):
        os.remove(bigplug_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "BIGPLUG",
                    "-o", os.path.join(plugin_dir, "BIGPLUG.PRL"),
                    "--size", "32k", "--far", "--modal", "--has-about",
                    os.path.join(plugin_dir, "bigplug_100.bin"),
                    os.path.join(plugin_dir, "bigplug_200.bin")], check=True)

    # 7. Build PLUGIN.PRL (8KB Far RAM Plugin Manager & Context Pop-up)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'plugin_100.bin')}",
                    os.path.join(plugin_dir, "plugin.asm")], check=True)

    plugin_200_asm = os.path.join(plugin_dir, "plugin_200.asm")
    with open(os.path.join(plugin_dir, "plugin.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(plugin_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'plugin_200.bin')}",
                    plugin_200_asm], check=True)
    if os.path.exists(plugin_200_asm):
        os.remove(plugin_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "PLUGIN",
                    "-o", os.path.join(plugin_dir, "PLUGIN.PRL"),
                    "--size", "8k", "--far", "--modal", "--has-about",
                    "--bss", "768",
                    os.path.join(plugin_dir, "plugin_100.bin"),
                    os.path.join(plugin_dir, "plugin_200.bin")], check=True)

    # 8. Build HIBERN.OVL (4KB TPA Relocatable Overlay)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'hibern_100.bin')}",
                    os.path.join(plugin_dir, "hibern.asm")], check=True)

    hibern_200_asm = os.path.join(plugin_dir, "hibern_200.asm")
    with open(os.path.join(plugin_dir, "hibern.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(hibern_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'hibern_200.bin')}",
                    hibern_200_asm], check=True)
    if os.path.exists(hibern_200_asm):
        os.remove(hibern_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "HIBERN",
                    "-o", os.path.join(plugin_dir, "HIBERN.OVL"),
                    "--tpa", "--has-about", "--has-config",
                    os.path.join(plugin_dir, "hibern_100.bin"),
                    os.path.join(plugin_dir, "hibern_200.bin")], check=True)

    # 9. Build HELP.OVL (4KB TPA Relocatable Overlay)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'help_100.bin')}",
                    os.path.join(plugin_dir, "help.asm")], check=True)

    help_200_asm = os.path.join(plugin_dir, "help_200.asm")
    with open(os.path.join(plugin_dir, "help.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(help_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'help_200.bin')}",
                    help_200_asm], check=True)
    if os.path.exists(help_200_asm):
        os.remove(help_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "HELP",
                    "-o", os.path.join(plugin_dir, "HELP.OVL"),
                    "--tpa", "--has-about", "--has-config",
                    os.path.join(plugin_dir, "help_100.bin"),
                    os.path.join(plugin_dir, "help_200.bin")], check=True)

    # 10. Build HELPNEXT.OVL (4KB TPA Relocatable Overlay for ZX Spectrum Next)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'helpnext_100.bin')}",
                    os.path.join(plugin_dir, "helpnext.asm")], check=True)

    helpnext_200_asm = os.path.join(plugin_dir, "helpnext_200.asm")
    with open(os.path.join(plugin_dir, "helpnext.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(helpnext_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'helpnext_200.bin')}",
                    helpnext_200_asm], check=True)
    if os.path.exists(helpnext_200_asm):
        os.remove(helpnext_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "HELPNEXT",
                    "-o", os.path.join(plugin_dir, "HELPNEXT.OVL"),
                    "--tpa", "--has-about", "--has-config",
                    os.path.join(plugin_dir, "helpnext_100.bin"),
                    os.path.join(plugin_dir, "helpnext_200.bin")], check=True)

    # 11. Build NEXTFS.PRL (8KB Far RAM NextZXOS VFS Plugin)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'nextfs_100.bin')}",
                    os.path.join(plugin_dir, "nextfs.asm")], check=True)

    nextfs_200_asm = os.path.join(plugin_dir, "nextfs_200.asm")
    with open(os.path.join(plugin_dir, "nextfs.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(nextfs_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'nextfs_200.bin')}",
                    nextfs_200_asm], check=True)
    if os.path.exists(nextfs_200_asm):
        os.remove(nextfs_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "NEXTFS",
                    "-o", os.path.join(plugin_dir, "NEXTFS.PRL"),
                    "--size", "8k", "--far", "--modal", "--has-about",
                    "--has-config", "--has-vfs",
                    os.path.join(plugin_dir, "nextfs_100.bin"),
                    os.path.join(plugin_dir, "nextfs_200.bin")], check=True)

    # 12. Build MARKDOWN.PRL (8KB Far RAM Markdown Viewer & Document Reader)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'markdown_100.bin')}",
                    os.path.join(plugin_dir, "markdown.asm")], check=True)

    markdown_200_asm = os.path.join(plugin_dir, "markdown_200.asm")
    with open(os.path.join(plugin_dir, "markdown.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(markdown_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'markdown_200.bin')}",
                    markdown_200_asm], check=True)
    if os.path.exists(markdown_200_asm):
        os.remove(markdown_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "MARKDOWN",
                    "-o", os.path.join(plugin_dir, "MARKDOWN.PRL"),
                    "--size", "8k", "--far", "--mutate", "--has-about",
                    os.path.join(plugin_dir, "markdown_100.bin"),
                    os.path.join(plugin_dir, "markdown_200.bin")], check=True)

    # 13. Build ASMCONV.PRL (8KB Far RAM Assembler Dialect Converter)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'asmconv_100.bin')}",
                    os.path.join(plugin_dir, "asmconv.asm")], check=True)

    asmconv_200_asm = os.path.join(plugin_dir, "asmconv_200.asm")
    with open(os.path.join(plugin_dir, "asmconv.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(asmconv_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'asmconv_200.bin')}",
                    asmconv_200_asm], check=True)
    if os.path.exists(asmconv_200_asm):
        os.remove(asmconv_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "ASMCONV",
                    "-o", os.path.join(plugin_dir, "ASMCONV.PRL"),
                    "--size", "8k", "--far", "--mutate", "--modal",
                    "--has-about",
                    os.path.join(plugin_dir, "asmconv_100.bin"),
                    os.path.join(plugin_dir, "asmconv_200.bin")], check=True)

    # 14. Build DIFF.PRL (32KB Far RAM Visual Diff & Interactive Merge)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'diff_100.bin')}",
                    os.path.join(plugin_dir, "diff.asm")], check=True)

    diff_200_asm = os.path.join(plugin_dir, "diff_200.asm")
    with open(os.path.join(plugin_dir, "diff.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(diff_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'diff_200.bin')}",
                    diff_200_asm], check=True)
    if os.path.exists(diff_200_asm):
        os.remove(diff_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "DIFF",
                    "-o", os.path.join(plugin_dir, "DIFF.PRL"),
                    "--size", "32k", "--far", "--mutate",
                    "--has-about",
                    os.path.join(plugin_dir, "diff_100.bin"),
                    os.path.join(plugin_dir, "diff_200.bin")], check=True)

    # 15. Build CPNET.PRL (8KB Far RAM Clean-Room CP/NET 1.2 Virtual Disk)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'cpnet_100.bin')}",
                    os.path.join(plugin_dir, "cpnet.asm")], check=True)

    cpnet_200_asm = os.path.join(plugin_dir, "cpnet_200.asm")
    with open(os.path.join(plugin_dir, "cpnet.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(cpnet_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'cpnet_200.bin')}",
                    cpnet_200_asm], check=True)
    if os.path.exists(cpnet_200_asm):
        os.remove(cpnet_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "CPNET",
                    "-o", os.path.join(plugin_dir, "CPNET.PRL"),
                    "--size", "8k", "--far", "--modal", "--mutate",
                    "--has-about", "--has-config", "--bss", "930",
                    os.path.join(plugin_dir, "cpnet_100.bin"),
                    os.path.join(plugin_dir, "cpnet_200.bin")], check=True)

    # 16. Build FILEMGR.PRL (16KB Slot Class, Far RAM, Split-Pane File Manager)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'filemgr_100.bin')}",
                    os.path.join(plugin_dir, "filemgr.asm")], check=True)

    filemgr_200_asm = os.path.join(plugin_dir, "filemgr_200.asm")
    with open(os.path.join(plugin_dir, "filemgr.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(filemgr_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'filemgr_200.bin')}",
                    filemgr_200_asm], check=True)
    if os.path.exists(filemgr_200_asm):
        os.remove(filemgr_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "FILEMGR",
                    "-o", os.path.join(plugin_dir, "FILEMGR.PRL"),
                    "--size", "32k", "--far", "--has-about",
                    "--bss", "10496",
                    os.path.join(plugin_dir, "filemgr_100.bin"),
                    os.path.join(plugin_dir, "filemgr_200.bin")], check=True)

    # 17. Build Z80ASM.PRL (32KB Far RAM 2-Pass Zilog Z80 Assembler)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'z80asm_100.bin')}",
                    os.path.join(plugin_dir, "z80asm.asm")], check=True)

    z80asm_200_asm = os.path.join(plugin_dir, "z80asm_200.asm")
    with open(os.path.join(plugin_dir, "z80asm.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(z80asm_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'z80asm_200.bin')}",
                    z80asm_200_asm], check=True)
    if os.path.exists(z80asm_200_asm):
        os.remove(z80asm_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "Z80ASM",
                    "-o", os.path.join(plugin_dir, "Z80ASM.PRL"),
                    "--size", "32k", "--far", "--has-about",
                    "--bss", "11200",
                    os.path.join(plugin_dir, "z80asm_100.bin"),
                    os.path.join(plugin_dir, "z80asm_200.bin")], check=True)

    # 18. Build TERM.PRL (32KB Far RAM Authenticated Remote BASH Terminal)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'term_100.bin')}",
                    os.path.join(plugin_dir, "term.asm")], check=True)

    term_200_asm = os.path.join(plugin_dir, "term_200.asm")
    with open(os.path.join(plugin_dir, "term.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(term_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'term_200.bin')}",
                    term_200_asm], check=True)
    if os.path.exists(term_200_asm):
        os.remove(term_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "TERM",
                    "-o", os.path.join(plugin_dir, "TERM.PRL"),
                    "--size", "32k", "--far", "--modal",
                    "--has-about", "--has-config", "--bss", "5000",
                    os.path.join(plugin_dir, "term_100.bin"),
                    os.path.join(plugin_dir, "term_200.bin")], check=True)

    # 19. Build GIT.PRL (32KB Far RAM Authenticated CP/NET-GIT Client)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'git_100.bin')}",
                    os.path.join(plugin_dir, "git.asm")], check=True)

    git_200_asm = os.path.join(plugin_dir, "git_200.asm")
    with open(os.path.join(plugin_dir, "git.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(git_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'git_200.bin')}",
                    git_200_asm], check=True)
    if os.path.exists(git_200_asm):
        os.remove(git_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "GIT",
                    "-o", os.path.join(plugin_dir, "GIT.PRL"),
                    "--size", "32k", "--far", "--modal",
                    "--has-about", "--has-config", "--bss", "11200",
                    os.path.join(plugin_dir, "git_100.bin"),
                    os.path.join(plugin_dir, "git_200.bin")], check=True)

    # 20. Build SECZ80.PRL (32KB Far RAM In-Editor C89-Subset Compiler)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'secz80_100.bin')}",
                    os.path.join(plugin_dir, "secz80.asm")], check=True)

    cz80_200_asm = os.path.join(plugin_dir, "secz80_200.asm")
    with open(os.path.join(plugin_dir, "secz80.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(cz80_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'secz80_200.bin')}",
                    cz80_200_asm], check=True)
    if os.path.exists(cz80_200_asm):
        os.remove(cz80_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "SECZ80",
                    "-o", os.path.join(plugin_dir, "SECZ80.PRL"),
                    "--size", "32k", "--far", "--modal",
                    "--has-about", "--has-config", "--bss", "6784",
                    os.path.join(plugin_dir, "secz80_100.bin"),
                    os.path.join(plugin_dir, "secz80_200.bin")], check=True)

    # 21. Build Z80DBG.PRL (32KB Far RAM Sandboxed Z80/Z180 Debugger)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'z80dbg_100.bin')}",
                    os.path.join(plugin_dir, "z80dbg.asm")], check=True)

    z80dbg_200_asm = os.path.join(plugin_dir, "z80dbg_200.asm")
    with open(os.path.join(plugin_dir, "z80dbg.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(z80dbg_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'z80dbg_200.bin')}",
                    z80dbg_200_asm], check=True)
    if os.path.exists(z80dbg_200_asm):
        os.remove(z80dbg_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "Z80DBG",
                    "-o", os.path.join(plugin_dir, "Z80DBG.PRL"),
                    "--size", "32k", "--far", "--modal",
                    "--has-about", "--has-config", "--bss", "8512",
                    os.path.join(plugin_dir, "z80dbg_100.bin"),
                    os.path.join(plugin_dir, "z80dbg_200.bin")], check=True)

    # 22. Build RUNCOM.PRL (4KB Far RAM Sandboxed .COM Quick-Run Launcher)
    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'runcom_100.bin')}",
                    os.path.join(plugin_dir, "runcom.asm")], check=True)

    runcom_200_asm = os.path.join(plugin_dir, "runcom_200.asm")
    with open(os.path.join(plugin_dir, "runcom.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(runcom_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin, "-b",
                    f"-o={os.path.join(plugin_dir, 'runcom_200.bin')}",
                    runcom_200_asm], check=True)
    if os.path.exists(runcom_200_asm):
        os.remove(runcom_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "RUNCOM",
                    "-o", os.path.join(plugin_dir, "RUNCOM.PRL"),
                    "--size", "4k", "--far", "--has-about",
                    os.path.join(plugin_dir, "runcom_100.bin"),
                    os.path.join(plugin_dir, "runcom_200.bin")], check=True)

    # 23. Build CPNETW.PRL (8KB Slot 3 Encrypted WiFi CP/NET for NextCPM)
    cpnetw_flags = ["-DTARGET_NEXT_CPM", "-DCRYPTO_NO_X25519", "-DNW_MINIMAL"]
    subprocess.run([z80asm_bin] + cpnetw_flags + ["-b",
                    f"-o={os.path.join(plugin_dir, 'cpnetw_100.bin')}",
                    os.path.join(plugin_dir, "cpnetw.asm")], check=True)

    cpnetw_200_asm = os.path.join(plugin_dir, "cpnetw_200.asm")
    with open(os.path.join(plugin_dir, "cpnetw.asm"), "r") as f:
        src = f.read().replace("ORG\t0100H", "ORG\t0200H")
    with open(cpnetw_200_asm, "w") as f:
        f.write(src)

    subprocess.run([z80asm_bin] + cpnetw_flags + ["-b",
                    f"-o={os.path.join(plugin_dir, 'cpnetw_200.bin')}",
                    cpnetw_200_asm], check=True)
    if os.path.exists(cpnetw_200_asm):
        os.remove(cpnetw_200_asm)

    subprocess.run([sys.executable, mkprl_bin, "-n", "CPNETW",
                    "-o", os.path.join(plugin_dir, "CPNETW.PRL"),
                    "--size", "8k", "--far", "--modal", "--mutate",
                    "--has-about", "--has-config", "--bss", "1252",
                    os.path.join(plugin_dir, "cpnetw_100.bin"),
                    os.path.join(plugin_dir, "cpnetw_200.bin")], check=True)

    # Clean up temporary binaries
    for tmp in ["rot13_100.bin", "rot13_200.bin",
                "wordcnt_100.bin", "wordcnt_200.bin",
                "beautify_100.bin", "beautify_200.bin",
                "midplug_100.bin", "midplug_200.bin",
                "halfplug_100.bin", "halfplug_200.bin",
                "bigplug_100.bin", "bigplug_200.bin",
                "plugin_100.bin", "plugin_200.bin",
                "hibern_100.bin", "hibern_200.bin",
                "help_100.bin", "help_200.bin",
                "helpnext_100.bin", "helpnext_200.bin",
                "nextfs_100.bin", "nextfs_200.bin",
                "markdown_100.bin", "markdown_200.bin",
                "asmconv_100.bin", "asmconv_200.bin",
                "diff_100.bin", "diff_200.bin",
                "cpnet_100.bin", "cpnet_200.bin",
                "filemgr_100.bin", "filemgr_200.bin",
                "z80asm_100.bin", "z80asm_200.bin",
                "term_100.bin", "term_200.bin",
                "git_100.bin", "git_200.bin",
                "secz80_100.bin", "secz80_200.bin",
                "z80dbg_100.bin", "z80dbg_200.bin",
                "runcom_100.bin", "runcom_200.bin",
                "cpnetw_100.bin", "cpnetw_200.bin"]:
        p = os.path.join(plugin_dir, tmp)
        if os.path.exists(p):
            os.remove(p)

    cfg_path = os.path.join(plugin_dir, "PLUGIN.CFG")
    if not os.path.exists(cfg_path):
        cfg_lines = [
            b"SLOT0=WORDCNT.OVL\r\n",
            b"SLOT1=ROT13.PRL\r\n",
            b"SLOT2=BEAUTIFY.PRL\r\n",
            b"SLOT3=\r\n",
            b"SLOT4=\r\n",
            b"SLOT5=\r\n",
            b"SLOT6=\r\n",
            b"SLOT7=\r\n",
        ]
        cfg_data = b"".join(cfg_lines)
        cfg_data += b"\x1a" * (128 - len(cfg_data))
        with open(cfg_path, "wb") as f:
            f.write(cfg_data)

    print("[+] Plugins built successfully:")
    print(f"    - {os.path.join(plugin_dir, 'ROT13.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'WORDCNT.OVL')}")
    print(f"    - {os.path.join(plugin_dir, 'BEAUTIFY.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'MIDPLUG.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'HALFPLUG.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'BIGPLUG.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'PLUGIN.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'HIBERN.OVL')}")
    print(f"    - {os.path.join(plugin_dir, 'HELP.OVL')}")
    print(f"    - {os.path.join(plugin_dir, 'HELPNEXT.OVL')}")
    print(f"    - {os.path.join(plugin_dir, 'NEXTFS.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'MARKDOWN.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'ASMCONV.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'DIFF.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'CPNET.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'FILEMGR.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'Z80ASM.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'TERM.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'GIT.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'SECZ80.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'Z80DBG.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'RUNCOM.PRL')}")
    print(f"    - {os.path.join(plugin_dir, 'CPNETW.PRL')}")

if __name__ == "__main__":
    main()
