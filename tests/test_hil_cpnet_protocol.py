#!/usr/bin/env python3
"""Unit and loopback integration tests for HIL CP/NET 1.2 serial server.

Verifies DRI CP/NET 1.2 wire framing, checksum/NAK recovery, 8.3 FCB
sanitization, multi-sector sequential/random file I/O, and CpnetDeployer
orchestration without touching physical RC2014 HIL hardware.
"""

import hashlib
import os
import queue
import sys
import tempfile
import threading
import time
from typing import List, Optional, Tuple

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_deployer import CpnetDeployer
from tests.hil.cpnet_server import (
    ACK,
    CpnetHostBdos,
    ENQ,
    EOT,
    ETX,
    FCB_SIZE,
    FMT_REQUEST,
    FMT_RESPONSE,
    FNC_CLOSE_FILE,
    FNC_DELETE_FILE,
    FNC_EXT_CHDIR,
    FNC_EXT_GETCWD,
    FNC_EXT_LIST_DIRS,
    FNC_EXT_PROBE,
    FNC_FILE_SIZE,
    FNC_GET_DPB,
    FNC_LOGIN,
    FNC_LOGOFF,
    FNC_MAKE_FILE,
    FNC_OPEN_FILE,
    FNC_READ_RAND,
    FNC_READ_SEQ,
    FNC_RENAME_FILE,
    FNC_SEARCH_FIRST,
    FNC_SEARCH_NEXT,
    FNC_WRITE_RAND,
    FNC_WRITE_SEQ,
    NAK,
    RECORD_SIZE,
    SOH,
    STX,
    CpnetPacket,
    CpnetSerialServer,
    compute_checksum,
    encode_body,
    encode_header,
    fcb_to_filename,
    filename_to_fcb_11,
    recv_packet,
    send_packet,
    verify_checksum,
)


class LoopbackEnd:
    """One side of an in-memory full-duplex byte stream."""

    def __init__(
        self,
        rx_q: "queue.Queue[int]",
        tx_q: "queue.Queue[int]",
    ) -> None:
        self._rx = rx_q
        self._tx = tx_q

    def read_exact(self, size: int, timeout: float) -> Optional[bytes]:
        out = bytearray()
        deadline = time.monotonic() + timeout
        while len(out) < size:
            rem = deadline - time.monotonic()
            if rem <= 0:
                return None
            try:
                b = self._rx.get(timeout=min(rem, 0.05))
                out.append(b)
            except queue.Empty:
                continue
        return bytes(out)

    def write_all(self, data: bytes) -> None:
        for b in data:
            self._tx.put(b)


def make_loopback_pair() -> Tuple[LoopbackEnd, LoopbackEnd]:
    """Creates a connected (client_end, server_end) loopback pair."""
    c2s: "queue.Queue[int]" = queue.Queue()
    s2c: "queue.Queue[int]" = queue.Queue()
    return LoopbackEnd(s2c, c2s), LoopbackEnd(c2s, s2c)


def make_fcb(filename: str) -> bytearray:
    """Constructs a 36-byte CP/M FCB for an 8.3 filename or wildcard."""
    fcb = bytearray(FCB_SIZE)
    fcb[0] = 0x00
    if "." in filename:
        name, ext = filename.split(".", 1)
    else:
        name, ext = filename, ""
    name = name.upper().ljust(8)[:8]
    ext = ext.upper().ljust(3)[:3]
    fcb[1:9] = name.encode("ascii")
    fcb[9:12] = ext.encode("ascii")
    return fcb


def rpc(
    client_end: LoopbackEnd,
    fnc: int,
    payload: bytes,
    sid: int = 0x01,
    did: int = 0x00,
) -> Optional[CpnetPacket]:
    """Sends a CP/NET request and receives the server response packet."""
    req = CpnetPacket(
        fmt=FMT_REQUEST, did=did, sid=sid, fnc=fnc, payload=payload
    )
    if not send_packet(client_end, req, timeout=2.0):
        return None
    return recv_packet(client_end, poll_timeout=2.0, byte_timeout=2.0)


def step1_framing_and_checksum() -> bool:
    print("[*] Step 1: Testing DRI CP/NET serial framing and NAK recovery...",
          flush=True)
    pkt = CpnetPacket(
        fmt=FMT_REQUEST, did=0x00, sid=0x01, fnc=FNC_LOGIN,
        payload=b"PASSWORD",
    )
    hdr = encode_header(pkt)
    body = encode_body(pkt.payload)
    if (len(hdr) != 7 or hdr[0] != SOH
            or not verify_checksum(hdr[:6], hdr[6])):
        print(f"[-] Step 1: Invalid header encoding. Buffer: {repr(hdr)}",
              flush=True)
        return False
    if (body[0] != STX or body[-3] != ETX or body[-1] != EOT
            or not verify_checksum(body[:-2], body[-2])):
        print(f"[-] Step 1: Invalid body encoding. Buffer: {repr(body)}",
              flush=True)
        return False

    # Verify NAK on corrupted header checksum
    client_end, server_end = make_loopback_pair()
    bad_hdr = bytearray(hdr)
    bad_hdr[6] ^= 0xFF
    rx_result: List[Optional[CpnetPacket]] = []

    def _rx_worker() -> None:
        rx_result.append(recv_packet(server_end, poll_timeout=1.0))

    th = threading.Thread(target=_rx_worker)
    th.start()
    client_end.write_all(bytes([ENQ]))
    ack1 = client_end.read_exact(1, 1.0)
    client_end.write_all(bytes(bad_hdr))
    nak1 = client_end.read_exact(1, 1.0)
    th.join(timeout=2.0)

    if ack1 != bytes([ACK]) or nak1 != bytes([NAK]) or rx_result != [None]:
        print(f"[-] Step 1: NAK recovery mismatch. "
              f"Buffer: ack={ack1!r} nak={nak1!r} rx={rx_result!r}",
              flush=True)
        return False

    print("[+] Step 1: CP/NET framing, checksum, and NAK rejection verified.",
          flush=True)
    return True


def step2_fcb_sanitization() -> bool:
    print("[*] Step 2: Testing CP/M 8.3 FCB sanitization and traversal "
          "guards...", flush=True)
    good = fcb_to_filename(bytes(make_fcb("SE.COM")))
    if good != "SE.COM":
        print(f"[-] Step 2: Expected SE.COM, got {good!r}.", flush=True)
        return False

    bad_fcb = bytearray(FCB_SIZE)
    bad_fcb[1:12] = b"../PASSW   "
    if fcb_to_filename(bytes(bad_fcb)) is not None:
        print(f"[-] Step 2: Path traversal FCB was not rejected. "
              f"Buffer: {repr(bad_fcb)}", flush=True)
        return False

    if filename_to_fcb_11("ROT13.PRL") != b"ROT13   PRL":
        print("[-] Step 2: filename_to_fcb_11 mismatch for ROT13.PRL.",
              flush=True)
        return False

    if filename_to_fcb_11("TOOLONGNAME.TXT") is not None:
        print("[-] Step 2: Overlong filename not rejected.", flush=True)
        return False

    print("[+] Step 2: FCB 8.3 sanitization and traversal guards verified.",
          flush=True)
    return True


def step3_server_bdos_roundtrip() -> bool:
    print("[*] Step 3: Testing CpnetSerialServer BDOS file I/O over "
          "loopback...", flush=True)
    client_end, server_end = make_loopback_pair()
    payload_bytes = bytes((i * 37 + 11) & 0xFF for i in range(18048))
    expected_sha = hashlib.sha256(payload_bytes).hexdigest()

    with tempfile.TemporaryDirectory(prefix="cpnet_ut_") as root:
        with open(os.path.join(root, "SE.COM"), "wb") as fp:
            fp.write(payload_bytes)
        with open(os.path.join(root, "ROT13.PRL"), "wb") as fp:
            fp.write(b"PRL_DATA_TEST")
        with open(os.path.join(root, "DIFF.PRL"), "wb") as fp:
            fp.write(b"DIFF_DATA_TEST")

        with CpnetSerialServer(root_dir=root, transport=server_end) as srv:
            # Login + DPB
            r_login = rpc(client_end, FNC_LOGIN, b"PASSWORD")
            r_dpb = rpc(client_end, FNC_GET_DPB, bytes([0x00]))
            if (not r_login or r_login.fmt != FMT_RESPONSE
                    or r_login.payload != bytes([0x00])
                    or not r_dpb or len(r_dpb.payload) != 15):
                print(f"[-] Step 3: Login/DPB failed. "
                      f"Buffer: login={r_login!r} dpb={r_dpb!r}", flush=True)
                return False

            # Search First / Next with *.PRL wildcard
            wild_fcb = make_fcb("????????.PRL")
            r_sf = rpc(
                client_end, FNC_SEARCH_FIRST,
                bytes([0x00, 0x00]) + bytes(wild_fcb),
            )
            found: List[str] = []
            while r_sf and r_sf.payload[0] == 0x00:
                name = r_sf.payload[1 + 1:1 + 9].decode("ascii").strip()
                ext = r_sf.payload[1 + 9:1 + 12].decode("ascii").strip()
                found.append(f"{name}.{ext}")
                r_sf = rpc(client_end, FNC_SEARCH_NEXT, bytes([0x00]))

            if sorted(found) != ["DIFF.PRL", "ROT13.PRL"]:
                print(f"[-] Step 3: Wildcard search mismatch. "
                      f"Buffer: {found!r}", flush=True)
                return False

            # Multi-sector sequential read of 18,048-byte SE.COM
            se_fcb = make_fcb("SE.COM")
            r_open = rpc(
                client_end, FNC_OPEN_FILE, bytes([0x00]) + bytes(se_fcb)
            )
            if not r_open or r_open.payload[0] != 0x00:
                print(f"[-] Step 3: Open SE.COM failed. Buffer: {r_open!r}",
                      flush=True)
                return False
            cur_fcb = bytearray(r_open.payload[1:1 + FCB_SIZE])
            read_buf = bytearray()
            while True:
                r_rd = rpc(
                    client_end, FNC_READ_SEQ, bytes([0x00]) + bytes(cur_fcb)
                )
                if not r_rd:
                    print("[-] Step 3: ReadSeq transport error.", flush=True)
                    return False
                if r_rd.payload[0] != 0x00:
                    break
                cur_fcb = bytearray(r_rd.payload[1:1 + FCB_SIZE])
                read_buf.extend(r_rd.payload[1 + FCB_SIZE:])

            actual_sha = hashlib.sha256(bytes(read_buf)).hexdigest()
            if actual_sha != expected_sha:
                print(f"[-] Step 3: Multi-sector read SHA mismatch "
                      f"({len(read_buf)} B vs {len(payload_bytes)} B).",
                      flush=True)
                return False

            # Make + Write Sequential + Close + Compute File Size
            out_fcb = make_fcb("OUT.TXT")
            r_mk = rpc(
                client_end, FNC_MAKE_FILE, bytes([0x00]) + bytes(out_fcb)
            )
            if not r_mk or r_mk.payload[0] != 0x00:
                print(f"[-] Step 3: Make OUT.TXT failed. Buffer: {r_mk!r}",
                      flush=True)
                return False
            cur_fcb = bytearray(r_mk.payload[1:1 + FCB_SIZE])
            rec0 = b"HELLO FROM RC2014 CP/NET!".ljust(RECORD_SIZE, b"\x1a")
            rec1 = b"SECOND RECORD LINE 2\r\n".ljust(RECORD_SIZE, b"\x1a")
            for rec in (rec0, rec1):
                r_wr = rpc(
                    client_end, FNC_WRITE_SEQ,
                    bytes([0x00]) + bytes(cur_fcb) + rec,
                )
                if not r_wr or r_wr.payload[0] != 0x00:
                    print(f"[-] Step 3: WriteSeq failed. Buffer: {r_wr!r}",
                          flush=True)
                    return False
                cur_fcb = bytearray(r_wr.payload[1:1 + FCB_SIZE])

            r_cl = rpc(
                client_end, FNC_CLOSE_FILE, bytes([0x00]) + bytes(cur_fcb)
            )
            r_sz = rpc(
                client_end, FNC_FILE_SIZE, bytes([0x00]) + bytes(out_fcb)
            )
            if (not r_cl or r_cl.payload[0] != 0x00
                    or not r_sz or r_sz.payload[1 + 33] != 2):
                print(f"[-] Step 3: Close/FileSize failed. "
                      f"Buffer: cl={r_cl!r} sz={r_sz!r}", flush=True)
                return False

            # Random Write + Random Read + Rename + Delete + Logoff
            cur_fcb = make_fcb("OUT.TXT")
            cur_fcb[33] = 1
            rec1_new = b"RANDOM OVERWRITE REC1!".ljust(RECORD_SIZE, b"\x1a")
            r_wrand = rpc(
                client_end, FNC_WRITE_RAND,
                bytes([0x00]) + bytes(cur_fcb) + rec1_new,
            )
            r_rrand = rpc(
                client_end, FNC_READ_RAND, bytes([0x00]) + bytes(cur_fcb)
            )
            if (not r_wrand or r_wrand.payload[0] != 0x00
                    or not r_rrand
                    or r_rrand.payload[1 + FCB_SIZE:] != rec1_new):
                print(f"[-] Step 3: Random R/W failed. "
                      f"Buffer: {r_rrand!r}", flush=True)
                return False

            ren_fcb = make_fcb("OUT.TXT")
            ren_fcb[17:28] = b"RENAMED TXT"
            r_ren = rpc(
                client_end, FNC_RENAME_FILE, bytes([0x00]) + bytes(ren_fcb)
            )
            del_fcb = make_fcb("RENAMED.TXT")
            r_del = rpc(
                client_end, FNC_DELETE_FILE, bytes([0x00]) + bytes(del_fcb)
            )
            r_lo = rpc(client_end, FNC_LOGOFF, bytes([0x00]))
            if (not r_ren or r_ren.payload[0] != 0x00
                    or not r_del or r_del.payload[0] != 0x00
                    or not r_lo or r_lo.payload[0] != 0x00
                    or srv.packets_served < 10):
                print(f"[-] Step 3: Rename/Delete/Logoff failed. "
                      f"Buffer: ren={r_ren!r} del={r_del!r} lo={r_lo!r}",
                      flush=True)
                return False

    print("[+] Step 3: CpnetSerialServer BDOS file I/O (18 KB SHA-256 + "
          "random/rename/delete) verified.", flush=True)
    return True


class _MockConsole:
    """Simulates RC2014 CP/M 2.2 console driving CP/NET PIP over loopback."""

    def __init__(self, client_end: LoopbackEnd) -> None:
        self._client = client_end
        self._buf = bytearray()
        self.commands: List[str] = []
        self.local_files: dict[str, bytes] = {}
        self._drive = "A"

    def reset_buffers(self) -> None:
        self._buf.clear()

    def write(self, data: bytes) -> int:
        cmd = data.decode("ascii", errors="replace").strip()
        self.commands.append(cmd)
        if cmd in ("A:", "J:"):
            self._drive = cmd[0]
        elif cmd.startswith("A:PIP "):
            spec = cmd[6:].replace("[V]", "")
            dst, src = spec.split("=", 1)
            if src.startswith("K:") and dst.startswith("J:"):
                fname = src[2:]
                self.local_files[fname] = self._pull_from_server(fname)
            elif dst.startswith("K:") and src.startswith("J:"):
                fname = dst[2:]
                self._push_to_server(fname, self.local_files[fname])
        self._buf.extend(f"{self._drive}>".encode("ascii"))
        return len(data)

    def read_until(self, marker: bytes, timeout: float = 5.0) -> bytes:
        return bytes(self._buf)

    def _pull_from_server(self, fname: str) -> bytes:
        fcb = make_fcb(fname)
        r_op = rpc(self._client, FNC_OPEN_FILE, bytes([0x00]) + bytes(fcb))
        assert r_op and r_op.payload[0] == 0x00
        cur = bytearray(r_op.payload[1:1 + FCB_SIZE])
        out = bytearray()
        while True:
            r_rd = rpc(self._client, FNC_READ_SEQ, bytes([0x00]) + bytes(cur))
            assert r_rd is not None
            if r_rd.payload[0] != 0x00:
                break
            cur = bytearray(r_rd.payload[1:1 + FCB_SIZE])
            out.extend(r_rd.payload[1 + FCB_SIZE:])
        return bytes(out)

    def _push_to_server(self, fname: str, data: bytes) -> None:
        fcb = make_fcb(fname)
        r_mk = rpc(self._client, FNC_MAKE_FILE, bytes([0x00]) + bytes(fcb))
        assert r_mk and r_mk.payload[0] == 0x00
        cur = bytearray(r_mk.payload[1:1 + FCB_SIZE])
        for off in range(0, len(data), RECORD_SIZE):
            rec = data[off:off + RECORD_SIZE].ljust(RECORD_SIZE, b"\x1a")
            r_wr = rpc(
                self._client, FNC_WRITE_SEQ, bytes([0x00]) + bytes(cur) + rec
            )
            assert r_wr and r_wr.payload[0] == 0x00
            cur = bytearray(r_wr.payload[1:1 + FCB_SIZE])
        rpc(self._client, FNC_CLOSE_FILE, bytes([0x00]) + bytes(cur))


def step4_deployer_stage_and_pull() -> bool:
    print("[*] Step 4: Testing CpnetDeployer stage-and-drop and pull_file...",
          flush=True)
    client_end, server_end = make_loopback_pair()
    console = _MockConsole(client_end)
    deployer = CpnetDeployer(
        console_driver=console,  # type: ignore[arg-type]
        aux_transport=server_end,
    )

    sample = (b"SE.COM BINARY PAYLOAD" * 20).ljust(512, b"\x00")
    with tempfile.TemporaryDirectory(prefix="cpnet_dep_") as tmp:
        src_path = os.path.join(tmp, "sample.bin")
        pulled_path = os.path.join(tmp, "pulled.bin")
        with open(src_path, "wb") as fp:
            fp.write(sample)

        if not deployer.deploy_files([(src_path, "TESTBIN.COM")]):
            print(f"[-] Step 4: deploy_files failed. "
                  f"Buffer: {console.commands!r}", flush=True)
            return False

        if console.local_files.get("TESTBIN.COM") != sample:
            print("[-] Step 4: Deployed file content mismatch on J:.",
                  flush=True)
            return False

        if not deployer.pull_file("TESTBIN.COM", pulled_path):
            print(f"[-] Step 4: pull_file failed. "
                  f"Buffer: {console.commands!r}", flush=True)
            return False

        with open(pulled_path, "rb") as fp:
            pulled = fp.read()
        if pulled != sample:
            print(f"[-] Step 4: Pulled file content mismatch "
                  f"({len(pulled)} B vs {len(sample)} B).", flush=True)
            return False

    print("[+] Step 4: CpnetDeployer deploy_files and pull_file verified.",
          flush=True)
    return True


def step5_subdir_extension() -> bool:
    print("[*] Step 5: Testing FNC 0x80..0x83 subdirectory extension...",
          flush=True)
    with tempfile.TemporaryDirectory(prefix="cpnet_subdir_") as tmp:
        sub1 = os.path.join(tmp, "SUB1")
        sub2 = os.path.join(sub1, "SUB2")
        os.makedirs(sub2, exist_ok=True)
        with open(os.path.join(sub2, "DEEP.TXT"), "wb") as fp:
            fp.write(b"NESTED_OK\r\n")

        bdos = CpnetHostBdos(tmp)

        def call(fnc: int, payload: bytes) -> bytes:
            pkt = CpnetPacket(FMT_REQUEST, 0x00, 0xFF, fnc, payload)
            return bdos.handle_packet(pkt).payload

        if call(FNC_EXT_PROBE, b"\x00")[:2] != b"\x00\x01":
            print("[-] Step 5: EXT_PROBE failed.", flush=True)
            return False
        if call(FNC_EXT_GETCWD, b"\x00") != b"\x00/\x00":
            print("[-] Step 5: Initial EXT_GETCWD not '/'.", flush=True)
            return False

        ld = call(FNC_EXT_LIST_DIRS, b"\x00")
        if ld[0] != 0 or ld[1] != 1 or ld[2:13] != b"SUB1       ":
            print(f"[-] Step 5: EXT_LIST_DIRS mismatch. Buffer: {ld!r}",
                  flush=True)
            return False

        # Reject path traversal outside root_dir
        if call(FNC_EXT_CHDIR, b"../ETC\x00")[0] != 0xFF:
            print("[-] Step 5: Traversal '../ETC' was not rejected.",
                  flush=True)
            return False
        if call(FNC_EXT_CHDIR, b"SUB1\x00")[0] != 0x00:
            print("[-] Step 5: CHDIR SUB1 failed.", flush=True)
            return False
        if call(FNC_EXT_CHDIR, b"SUB2\x00")[0] != 0x00:
            print("[-] Step 5: CHDIR SUB2 failed.", flush=True)
            return False
        cwd = call(FNC_EXT_GETCWD, b"\x00")
        if cwd != b"\x00/SUB1/SUB2\x00":
            print(f"[-] Step 5: CWD mismatch. Buffer: {cwd!r}", flush=True)
            return False

        # Open DEEP.TXT inside /SUB1/SUB2 via standard FNC 15
        fcb = make_fcb("DEEP.TXT")
        r_open = call(FNC_OPEN_FILE, b"\x00" + bytes(fcb))
        if r_open[0] != 0x00:
            print(f"[-] Step 5: Open DEEP.TXT failed. Buffer: {r_open!r}",
                  flush=True)
            return False

        # Parent '..' and root '/'
        if call(FNC_EXT_CHDIR, b"..\x00")[0] != 0x00:
            print("[-] Step 5: CHDIR '..' failed.", flush=True)
            return False
        if call(FNC_EXT_GETCWD, b"\x00") != b"\x00/SUB1\x00":
            print("[-] Step 5: CWD after '..' not '/SUB1'.", flush=True)
            return False
        if call(FNC_EXT_CHDIR, b"/\x00")[0] != 0x00:
            print("[-] Step 5: CHDIR '/' failed.", flush=True)
            return False
        if call(FNC_EXT_GETCWD, b"\x00") != b"\x00/\x00":
            print("[-] Step 5: CWD after '/' not '/'.", flush=True)
            return False

    print("[+] Step 5: FNC 0x80..0x83 subdirectory extension verified.",
          flush=True)
    return True


def main() -> int:
    t0 = time.monotonic()
    steps = [
        step1_framing_and_checksum,
        step2_fcb_sanitization,
        step3_server_bdos_roundtrip,
        step4_deployer_stage_and_pull,
        step5_subdir_extension,
    ]
    for fn in steps:
        if not fn():
            return 1
    elapsed = time.monotonic() - t0
    print(f"[+] All HIL CP/NET 1.2 Protocol tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
