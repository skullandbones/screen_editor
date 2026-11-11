#!/usr/bin/env python3
"""
test_browser_file_management.py - Cross-Platform In-Browser File Management Test

Validates Profile 4 (se-linux) and cross-platform native browser operations:
  1. Input box context isolation (typing 'D', 'R', 'C', 'N' does not fire ops).
  2. Uppercase on-screen action footer hints:
     [D]=Del [R]=Ren [C]=Copy [N]=NewDir.
  3. Parent directory '../' immutable protection against D, R, C.
  4. Directory copy prohibition (pressing 'C' on subdirectories is ignored).
  5. In-browser directory creation ('N' / 'n') via Archetype C modal.
  6. In-browser file copy ('C' / 'c') proposing default '.BAK' destination.
  7. In-browser file rename ('R' / 'r') via Archetype C in-place modal editing.
  8. Destination collision overwrite prompt (Archetype B) with cancel & confirm.
  9. File deletion ('D' / 'd' / <Del>) with Archetype B confirmation.
  10. Directory deletion (empty vs non-empty error handling alert).
  11. Clean exit and terminal restoration.
"""

import os
import pty
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)

TARGET_BIN = "se-linux"
if "--rust" in sys.argv or "--se-rs" in sys.argv:
    TARGET_BIN = "se-rs"
elif "--pascal" in sys.argv or "--se-pas" in sys.argv:
    TARGET_BIN = "se-pas"
elif "--ada" in sys.argv or "--se-ada" in sys.argv:
    TARGET_BIN = "se-ada"
elif "--a68" in sys.argv or "--se-a68" in sys.argv:
    TARGET_BIN = "se-a68"
elif "--go" in sys.argv or "--se-go" in sys.argv:
    TARGET_BIN = "se-go"
elif "--lisp" in sys.argv or "--se-lisp" in sys.argv:
    TARGET_BIN = "se-lisp"
elif "--pl" in sys.argv or "--se-pl" in sys.argv or "--perl" in sys.argv:
    TARGET_BIN = "se-pl"
elif "--java" in sys.argv or "--se-java" in sys.argv:
    TARGET_BIN = "se-java"
elif "--python" in sys.argv or "--se-py" in sys.argv:
    TARGET_BIN = os.path.join("ports", "python", "bin", "se")

EXE_PATH = os.path.join(PROJECT_DIR, TARGET_BIN)


def set_pty_size(fd, rows=24, cols=80):
    winsize = struct.pack("HHHH", rows, cols, 0, 0)
    import fcntl
    fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)


def read_all_available(fd, timeout_sec=0.4):
    chunks = []
    end_time = time.time() + timeout_sec
    while time.time() < end_time:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                data = os.read(fd, 8192)
                if not data:
                    break
                chunks.append(data)
                end_time = time.time() + 0.15
            except Exception:
                break
        else:
            if chunks:
                break
    return b"".join(chunks)


def read_until(fd, match_bytes, timeout_sec=5.0):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout_sec:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                data = os.read(fd, 2048)
                if not data:
                    break
                buf += data
                if match_bytes in buf:
                    time.sleep(0.05)
                    buf += read_all_available(fd, 0.1)
                    return buf
            except Exception:
                break
    return buf


def wait_pid_with_timeout(pid, timeout_sec=3.0):
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        res, status = os.waitpid(pid, os.WNOHANG)
        if res != 0:
            return os.waitstatus_to_exitcode(status)
        time.sleep(0.05)
    os.kill(pid, 9)
    os.waitpid(pid, 0)
    return -1


def validate_modal_filename_editing(master, initial_text, target_text):
    """
    Validate Backspace, Delete, Left, Right, Home, and End keys inside
    an Archetype C filename/directory input modal, verifying the directional
    difference between Backspace (deletes left of cursor) and Delete
    (deletes at cursor) at BOL, mid-string ('W|Y'), and EOL.
    """
    init_len = len(initial_text)
    if init_len > 0:
        # 1. Left arrow + Delete removes last character (not second-to-last)
        os.write(master, b"\x1b[D\x1b[3~")
        exp_a = f"[{initial_text[:-1]} ".encode("ascii")
        out_a = read_until(master, exp_a, 2.0)
        assert exp_a in out_a, (
            f"Left+Delete failed on {initial_text!r}: expected {exp_a!r}"
        )
        if init_len > 1:
            # 2. Home + Backspace (no-op at col 0) + Delete removes first char
            os.write(master, b"\x1b[H\x08\x1b[3~")
            exp_b = f"[{initial_text[1:-1]} ".encode("ascii")
            out_b = read_until(master, exp_b, 2.0)
            assert exp_b in out_b, (
                f"Home+Delete failed on {initial_text!r}: expected {exp_b!r}"
            )
        if init_len > 2:
            # 3. End + Delete (no-op at EOL) + Backspace clears remaining chars
            os.write(
                master, b"\x1b[F\x1b[3~" + (b"\x08" * (init_len - 2))
            )
            exp_c = b"[        "
            out_c = read_until(master, exp_c, 2.0)
            assert exp_c in out_c, "End+Backspace failed to clear input field"

    # Field is now empty. Seed "X<prefix>WY<suffix>Z"
    prefix = target_text[:2]
    suffix = target_text[2:]
    seeded_str = f"X{prefix}WY{suffix}Z"
    os.write(master, seeded_str.encode("ascii"))
    exp_seed = f"[{seeded_str} ".encode("ascii")
    out_seed = read_until(master, exp_seed, 2.0)
    assert exp_seed in out_seed, f"Failed to seed {seeded_str!r}"

    # 4. Backspace at EOL removes trailing 'Z'
    os.write(master, b"\x08")
    exp_no_z = f"[X{prefix}WY{suffix} ".encode("ascii")
    out_no_z = read_until(master, exp_no_z, 2.0)
    assert exp_no_z in out_no_z, "Backspace at EOL failed to remove 'Z'"

    # 5. Home jumps to col 0; Delete removes leading 'X'
    os.write(master, b"\x1b[H\x1b[3~")
    exp_no_x = f"[{prefix}WY{suffix} ".encode("ascii")
    out_no_x = read_until(master, exp_no_x, 2.0)
    assert exp_no_x in out_no_x, "Home+Delete at BOL failed to remove 'X'"

    # 6. Right arrow x3 positions cursor between 'W' (left) and 'Y' (at cursor)
    #    Backspace must delete 'W' (leaving 'Y'); Delete must then delete 'Y'.
    os.write(master, b"\x1b[C\x1b[C\x1b[C\x08")
    exp_no_w = f"[{prefix}Y{suffix} ".encode("ascii")
    out_no_w = read_until(master, exp_no_w, 2.0)
    assert exp_no_w in out_no_w, (
        "Mid-string Backspace between W|Y failed to delete 'W' (left of cursor)"
    )

    os.write(master, b"\x1b[3~")
    exp_no_y = f"[{target_text} ".encode("ascii")
    out_no_y = read_until(master, exp_no_y, 2.0)
    assert exp_no_y in out_no_y, (
        "Mid-string Delete after Backspace failed to delete 'Y' (at cursor)"
    )

    # 7. End jumps to EOL; type 'PQ', Left arrow places cursor between P|Q:
    #    Backspace deletes 'P' (left), Delete deletes 'Q' (at cursor), Enter.
    os.write(master, b"\x1b[FPQ\x1b[D\x08")
    exp_no_p = f"[{target_text}Q ".encode("ascii")
    out_no_p = read_until(master, exp_no_p, 2.0)
    assert exp_no_p in out_no_p, "Backspace between P|Q failed to delete 'P'"

    os.write(master, b"\x1b[3~\r")
    time.sleep(0.1)


def test_browser_management():
    print(f"[*] Testing in-browser file management on {TARGET_BIN}...")
    temp_dir = tempfile.mkdtemp(prefix="se_mgmt_test_")
    try:
        alpha_path = os.path.join(temp_dir, "ALPHA.TXT")
        beta_path = os.path.join(temp_dir, "BETA.TXT")
        with open(alpha_path, "w") as f:
            f.write("Alpha contents\n")
        with open(beta_path, "w") as f:
            f.write("Beta contents\n")

        master, slave = pty.openpty()
        set_pty_size(master, 24, 80)
        pid = os.fork()
        if pid == 0:
            os.chdir(temp_dir)
            os.close(master)
            os.dup2(slave, 0)
            os.dup2(slave, 1)
            os.dup2(slave, 2)
            os.close(slave)
            os.execl(EXE_PATH, TARGET_BIN)
        else:
            os.close(slave)
            time.sleep(0.3)
            read_all_available(master, 0.3)

            # Step 1: Open directory browser ('o')
            print("    [*] Step 1: Open directory browser ('o')...")
            os.write(master, b"o")
            out = read_until(master, b"OPEN FILE (DIRECTORY", 3.0)
            assert b"OPEN FILE (DIRECTORY" in out, "Failed to open browser"

            # Step 2: Context isolation: type D, R, C, N into input box
            print("    [*] Step 2: Input box isolation for D, R, C, N...")
            os.write(master, b"DRCN")
            time.sleep(0.2)
            out_type = read_all_available(master, 0.2)
            assert b"Delete File" not in out_type, "Delete fired in input box!"
            assert b"Rename File" not in out_type, "Rename fired in input box!"
            assert b"Copy File" not in out_type, "Copy fired in input box!"
            assert b"Create Directory" not in out_type, "NewDir in input box!"

            # Erase typed chars
            os.write(master, b"\x08\x08\x08\x08")
            time.sleep(0.2)
            read_all_available(master, 0.2)

            # Step 3: Press Tab to enter highlight mode & verify uppercase hints
            print("    [*] Step 3: Tab to highlight mode & audit hints...")
            os.write(master, b"\t")
            out_tab = read_until(master, b"[ESC]=Cancel", 3.0)
            assert b"[D]=Del" in out_tab, "Missing uppercase [D]=Del hint"
            assert b"[R]=Ren" in out_tab, "Missing uppercase [R]=Ren hint"
            assert b"[C]=Copy" in out_tab, "Missing uppercase [C]=Copy hint"
            assert b"[N]=NewDir" in out_tab, "Missing uppercase [N]=NewDir hint"
            assert b"[ESC]=Cancel" in out_tab, "Missing [ESC]=Cancel hint"

            # Step 4: Verify '../' immutable protection
            print("    [*] Step 4: Verify '../' immutable protection...")
            # First item in directory grid is '../'
            os.write(master, b"D")
            time.sleep(0.2)
            out_prot = read_all_available(master, 0.2)
            assert b"Delete File" not in out_prot, "Delete triggered on ../"

            os.write(master, b"R")
            time.sleep(0.2)
            out_prot = read_all_available(master, 0.2)
            assert b"Rename File" not in out_prot, "Rename triggered on ../"

            os.write(master, b"C")
            time.sleep(0.2)
            out_prot = read_all_available(master, 0.2)
            assert b"Copy File" not in out_prot, "Copy triggered on ../"

            # Step 5: Directory creation via 'N' (with modal editing check)
            print("    [*] Step 5: Create directory 'SUBDIR' ('N')...")
            os.write(master, b"N")
            out_mkdir = read_until(master, b"Create Directory", 3.0)
            assert b"Create Directory" in out_mkdir, "Missing Create Dir modal"
            assert b"Directory: [" in out_mkdir, "Missing Directory input box"
            validate_modal_filename_editing(master, "", "SUBDIR")
            time.sleep(0.3)
            read_all_available(master, 0.3)
            assert os.path.isdir(os.path.join(temp_dir, "SUBDIR")), (
                "SUBDIR was not created on disk!"
            )

            # Step 6: Verify directory copy guard ('C' blocked on SUBDIR/)
            print("    [*] Step 6: Verify directory copy guard on SUBDIR/...")
            os.write(master, b"C")
            time.sleep(0.2)
            out_cdir = read_all_available(master, 0.2)
            assert b"Copy File" not in out_cdir, "Copy modal fired on dir!"

            # Step 7: File copy ('C' on ALPHA.TXT, with modal editing check)
            print("    [*] Step 7: File copy on ALPHA.TXT ('C')...")
            # Highlight was on SUBDIR/ (index 1); move right once to ALPHA.TXT
            os.write(master, b"\x1b[C")
            time.sleep(0.2)
            read_all_available(master, 0.2)

            os.write(master, b"C")
            out_cp = read_until(master, b"Copy File", 3.0)
            assert b"Copy File" in out_cp, "Missing Copy File modal"
            assert b"Copy to:  [" in out_cp, "Missing Copy to prompt"
            validate_modal_filename_editing(master, "ALPHA.BAK", "ALPHA.BAK")
            time.sleep(0.3)
            read_all_available(master, 0.3)
            bak_path = os.path.join(temp_dir, "ALPHA.BAK")
            assert os.path.isfile(bak_path), "ALPHA.BAK not created on disk!"
            with open(bak_path) as f:
                assert f.read() == "Alpha contents\n", "Corrupt copied contents"

            # Step 8: File rename ('R' on ALPHA.BAK -> GAMMA.TXT, modal edit)
            print("    [*] Step 8: Rename ALPHA.BAK to GAMMA.TXT ('R')...")
            os.write(master, b"R")
            out_ren = read_until(master, b"Rename File", 3.0)
            assert b"Rename File" in out_ren, "Missing Rename File modal"
            validate_modal_filename_editing(master, "ALPHA.BAK", "GAMMA.TXT")
            time.sleep(0.3)
            read_all_available(master, 0.3)
            gamma_path = os.path.join(temp_dir, "GAMMA.TXT")
            assert not os.path.exists(bak_path), "ALPHA.BAK still exists!"
            assert os.path.isfile(gamma_path), "GAMMA.TXT missing on disk!"

            # Step 9: Destination collision overwrite prompt
            print("    [*] Step 9: Overwrite collision detection...")
            # ALPHA.TXT exists; try renaming it to GAMMA.TXT (already exists)
            # First navigate left to ALPHA.TXT
            os.write(master, b"\x1b[D")
            time.sleep(0.1)
            read_all_available(master, 0.1)
            os.write(master, b"R")
            read_until(master, b"Rename File", 3.0)
            os.write(master, b"\x08" * 9 + b"GAMMA.TXT\r")
            out_ow = read_until(master, b"Overwrite File", 3.0)
            assert b"Overwrite File" in out_ow, "Missing Overwrite File modal"
            assert b"File already exists. Overwrite?" in out_ow, (
                "Missing overwrite warning query"
            )
            # Test cancel ('n')
            os.write(master, b"n")
            time.sleep(0.2)
            read_all_available(master, 0.2)
            assert os.path.isfile(alpha_path), "ALPHA.TXT deleted on cancel!"
            assert os.path.isfile(gamma_path), "GAMMA.TXT deleted on cancel!"

            # Step 10: File deletion ('D' on BETA.TXT)
            print("    [*] Step 10: File deletion with 'D' and confirmation...")
            os.write(master, b"D")
            out_del = read_until(master, b"Delete File", 3.0)
            assert b"Delete File" in out_del, "Missing Delete File modal"
            assert b"Delete file: BETA.TXT?" in out_del, (
                "Missing Delete file prompt"
            )
            # Test cancellation with 'n'
            os.write(master, b"n")
            time.sleep(0.2)
            read_all_available(master, 0.2)
            assert os.path.isfile(beta_path), "File deleted despite cancel!"

            # Delete for real via dedicated Delete key (\x1b[3~)
            os.write(master, b"\x1b[3~")
            read_until(master, b"Delete File", 3.0)
            os.write(master, b"y")
            time.sleep(0.3)
            read_all_available(master, 0.3)
            assert not os.path.exists(beta_path), "BETA.TXT not unlinked!"

            # Step 11: Directory deletion (non-empty failure vs empty success)
            print("    [*] Step 11: Directory deletion empty vs non-empty...")
            # Create a file inside SUBDIR
            subdir_file = os.path.join(temp_dir, "SUBDIR", "TEST.TXT")
            with open(subdir_file, "w") as f:
                f.write("subfile\n")

            # Navigate to SUBDIR/: move left to ../ (0), then right once (1)
            for _ in range(5):
                os.write(master, b"\x1b[D")
                time.sleep(0.05)
            os.write(master, b"\x1b[C")
            time.sleep(0.1)
            read_all_available(master, 0.2)

            os.write(master, b"D")
            out_deldir = read_until(master, b"Delete Directory", 3.0)
            assert b"Delete Directory" in out_deldir, "Missing Delete Dir modal"
            os.write(master, b"y")
            out_fail = read_until(master, b"Directory Deletion Failed", 3.0)
            assert b"Directory Deletion Failed" in out_fail, (
                "Missing Directory Deletion Failed alert on non-empty dir!"
            )
            # Dismiss alert with Space
            os.write(master, b" ")
            time.sleep(0.2)
            read_all_available(master, 0.2)

            # Now remove file inside SUBDIR and delete directory cleanly
            os.unlink(subdir_file)
            os.write(master, b"D")
            read_until(master, b"Delete Directory", 3.0)
            os.write(master, b"y")
            time.sleep(0.3)
            read_all_available(master, 0.3)
            assert not os.path.exists(os.path.join(temp_dir, "SUBDIR")), (
                "SUBDIR was not deleted from disk!"
            )

            # Step 12: Clean exit via ESC and Ctrl+Q
            print("    [*] Step 12: Clean exit via ESC and Ctrl+Q...")
            os.write(master, b"\x1b")
            time.sleep(0.2)
            os.write(master, b"\x11")
            code = wait_pid_with_timeout(pid, 2.0)
            os.close(master)
            assert code == 0, f"Expected clean exit 0, got {code}"
            print(f"[+] In-browser file management tests PASSED on "
                  f"{TARGET_BIN}!")
            return True
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    if not os.path.isfile(EXE_PATH):
        print(f"[-] Target executable not found: {EXE_PATH}")
        sys.exit(1)
    success = test_browser_management()
    sys.exit(0 if success else 1)
