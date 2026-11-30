#!/usr/bin/env python3
"""Validation unit test suite for RC2014 HIL modules.

Verifies PDUManager, SerialDriver, RC2014Controller, and XModemDeployer
using simulated serial streams and command mock fixtures.
"""

import os
import sys
import time
from unittest.mock import MagicMock, patch

# Ensure tests/hil package is accessible
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.hil.pdu_manager import PDUManager
from tests.hil.serial_driver import SerialDriver
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.xmodem_transfer import XModemDeployer, is_cpm_83_compliant


def test_pdu_manager() -> bool:
    """Verifies PDUManager command execution and JSON status parsing."""
    print("[*] Step 1: Testing PDUManager interface...", flush=True)
    pdu = PDUManager(host="192.168.1.105", outlet="1")

    mock_json = (
        '{"device": {"host": "192.168.1.105"}, "outlets": ['
        '{"number": 1, "name": "RC2014 CP/M", "state": "on"}'
        ']}'
    )

    with patch.object(pdu, "_run_cli") as mock_cli:
        mock_cli.return_value = MagicMock(returncode=0, stdout=mock_json,
                                          stderr="")
        status = pdu.get_status()
        host_val = status.get("device", {}).get("host") if status else None
        if not status or host_val != "192.168.1.105":
            print("[-] Step 1: PDU status parsing failed.", flush=True)
            return False

        if not pdu.is_outlet_on("1"):
            print("[-] Step 1: Expected outlet 1 to report ON.", flush=True)
            return False

    with patch.object(pdu, "_run_cli") as mock_cli:
        mock_cli.return_value = MagicMock(returncode=0, stdout="OK", stderr="")
        if not pdu.power_on("1"):
            print("[-] Step 1: PDU power_on failed.", flush=True)
            return False
        if not pdu.power_off("1"):
            print("[-] Step 1: PDU power_off failed.", flush=True)
            return False
        if not pdu.reboot("1", settle_delay=0.01):
            print("[-] Step 1: PDU reboot failed.", flush=True)
            return False

    print("[+] Step 1: PDUManager interface verified.", flush=True)
    return True


def test_serial_driver_configuration() -> bool:
    """Verifies SerialDriver flow control enforcement and URL resolution."""
    print("[*] Step 2: Testing SerialDriver flow control...", flush=True)

    try:
        SerialDriver("/dev/ttyACM0", rtscts=False)
        print("[-] Step 2: Failed to reject rtscts=False.", flush=True)
        return False
    except ValueError:
        pass

    drv = SerialDriver("tcp://localhost:7001", baudrate=115200, rtscts=True)
    if drv.endpoint != "tcp://localhost:7001":
        print("[-] Step 2: Endpoint initialization failed.", flush=True)
        return False

    print("[+] Step 2: SerialDriver flow control rules verified.", flush=True)
    return True


def test_rc2014_controller_boot_sequence() -> bool:
    """Verifies RC2014Controller RomWBW boot selection and SUBMIT SE.SUB."""
    print("[*] Step 3: Testing RC2014Controller boot sequence...", flush=True)

    mock_ser = MagicMock()
    mock_pdu = MagicMock()
    mock_pdu.reboot.return_value = True

    chunks = [
        b"RomWBW HBIOS v3.6.0\r\nBoot [H=Help]: ",
        b"2\r\nLoading CP/M 2.2...\r\nC>",
        b"A:\r\nA>",
        b"SUBMIT SE.SUB\r\nJ>",
    ]
    chunk_iter = iter(chunks)

    def fake_read_all():
        try:
            return next(chunk_iter)
        except StopIteration:
            return b""

    mock_ser.read_all.side_effect = fake_read_all
    mock_ser.read_until.side_effect = lambda exp, timeout=5.0: exp
    mock_ser.is_open = True

    ctl = RC2014Controller(mock_ser, mock_pdu, target_drive="J:")
    ok = ctl.cold_boot(timeout=2.0)
    if not ok:
        print("[-] Step 3: cold_boot sequence failed.", flush=True)
        return False

    # Verify write invocations
    writes = [c[0][0] for c in mock_ser.write.call_args_list]
    if b"2\r" not in writes:
        print("[-] Step 3: Expected '2\\r' sent to select CP/M 2.2.",
              flush=True)
        return False
    if b"A:\r" not in writes:
        print("[-] Step 3: Expected 'A:\\r' switch.", flush=True)
        return False
    if b"SUBMIT SE.SUB\r" not in writes:
        print("[-] Step 3: Expected 'SUBMIT SE.SUB\\r'.", flush=True)
        return False

    print("[+] Step 3: RC2014Controller boot sequence verified.", flush=True)
    return True


def test_xmodem_deployer_naming_and_commands() -> bool:
    """Verifies CP/M 8:3 filename validation and XM receiver invocation."""
    print("[*] Step 4: Testing XModemDeployer conventions...", flush=True)

    if not is_cpm_83_compliant("SE.COM"):
        print("[-] Step 4: SE.COM rejected as non-compliant.", flush=True)
        return False
    if not is_cpm_83_compliant("DIFF.PRL"):
        print("[-] Step 4: DIFF.PRL rejected as non-compliant.", flush=True)
        return False
    if is_cpm_83_compliant("lower.com"):
        print("[-] Step 4: Lowercase file erroneously accepted.", flush=True)
        return False
    if is_cpm_83_compliant("TOOLONGNAME.COM"):
        print("[-] Step 4: Name exceeding 8 chars accepted.", flush=True)
        return False

    mock_ser = MagicMock()
    mock_ser.read_all.return_value = b"J>"
    deployer = XModemDeployer(mock_ser, target_drive="J:", xm_drive="A:")

    deployer.erase_file("TEST.COM")
    erase_calls = [c[0][0] for c in mock_ser.write.call_args_list]
    if b"ERA TEST.COM\r" not in erase_calls:
        print("[-] Step 4: Expected ERA command not dispatched.", flush=True)
        return False

    print("[+] Step 4: XModemDeployer conventions verified.", flush=True)
    return True


def main() -> int:
    t0 = time.time()
    steps = [
        test_pdu_manager,
        test_serial_driver_configuration,
        test_rc2014_controller_boot_sequence,
        test_xmodem_deployer_naming_and_commands,
    ]

    for step in steps:
        if not step():
            print("[-] Test suite encountered errors.", flush=True)
            return 1

    elapsed = time.time() - t0
    print(f"[+] All RC2014 HIL Module tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
