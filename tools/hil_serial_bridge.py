#!/usr/bin/env python3
"""Host-side dual-channel UART TCP bridge for RC2014 HIL testing.

Bridges physical USB-to-UART serial adapters on the host to TCP sockets:
  - Port A (Console): /dev/ttyACM0 <--> TCP 0.0.0.0:7001 (115200 8N1, RTR/CTS)
  - Port B (Aux / IO): /dev/ttyACM1 <--> TCP 0.0.0.0:7002 (115200 8N1, RTR/CTS)

Enforces mandatory hardware flow control (RTR/CTS) across all serial sessions.
Allows containerized test runners or remote clients to control physical
RC2014 hardware over the local network without direct device node access.
"""

import argparse
import os
import select
import signal
import socket
import sys
import threading
import time

try:
    import serial
except ImportError:
    serial = None


DEFAULT_PORT_A = "/dev/ttyACM0"
DEFAULT_TCP_A = 7001
DEFAULT_PORT_B = "/dev/ttyACM1"
DEFAULT_TCP_B = 7002
DEFAULT_BAUD = 115200
DEFAULT_HOST = "127.0.0.1"


class SerialBridgeChannel(threading.Thread):
    """Bidirectional bridge between a local serial port and a TCP client."""

    def __init__(
        self,
        name: str,
        serial_dev: str,
        tcp_port: int,
        bind_host: str = DEFAULT_HOST,
        baudrate: int = DEFAULT_BAUD,
        rtscts: bool = True,
    ) -> None:
        super().__init__(name=f"Bridge-{name}", daemon=True)
        self.channel_name = name
        self.serial_dev = serial_dev
        self.tcp_port = tcp_port
        self.bind_host = bind_host
        self.baudrate = baudrate
        self.rtscts = rtscts
        self.running = True
        self._server_sock: socket.socket | None = None

    def stop(self) -> None:
        """Signals worker thread to terminate."""
        self.running = False
        if self._server_sock:
            try:
                self._server_sock.close()
            except Exception:
                pass

    def run(self) -> None:
        """Main loop listening for TCP connections and bridging data."""
        if serial is None:
            print(f"[-] [{self.channel_name}] Error: pyserial not installed. "
                  "Run: pip install pyserial", flush=True)
            return

        self._server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

        try:
            self._server_sock.bind((self.bind_host, self.tcp_port))
            self._server_sock.listen(1)
            fc_label = "RTR/CTS" if self.rtscts else "no-flow-ctrl"
            print(f"[+] [{self.channel_name}] Listening on "
                  f"{self.bind_host}:{self.tcp_port} -> {self.serial_dev} "
                  f"({self.baudrate} bps, {fc_label})", flush=True)
        except Exception as exc:
            print(f"[-] [{self.channel_name}] Failed to bind socket on port "
                  f"{self.tcp_port}: {exc}", flush=True)
            return

        while self.running:
            try:
                self._server_sock.settimeout(1.0)
                try:
                    client_sock, client_addr = self._server_sock.accept()
                except socket.timeout:
                    continue

                print(f"[*] [{self.channel_name}] Client connected from "
                      f"{client_addr[0]}:{client_addr[1]}", flush=True)
                try:
                    client_sock.setsockopt(
                        socket.IPPROTO_TCP, socket.TCP_NODELAY, 1
                    )
                except OSError:
                    pass
                self._handle_client(client_sock)
            except Exception as exc:
                if self.running:
                    print(f"[-] [{self.channel_name}] Accept error: {exc}",
                          flush=True)
                    time.sleep(1.0)

        if self._server_sock:
            self._server_sock.close()

    def _handle_client(self, client_sock: socket.socket) -> None:
        """Manages bidirectional I/O between open client socket and serial."""
        ser = None
        try:
            ser = serial.Serial(
                port=self.serial_dev,
                baudrate=self.baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=0.05,
                rtscts=self.rtscts,
                xonxoff=False,
                dsrdtr=False,
            )
            ser.reset_input_buffer()
            ser.reset_output_buffer()
            ser.rts = True
            ser.dtr = True
            client_sock.setblocking(False)
            fc_label = "RTR/CTS" if self.rtscts else "no-flow-ctrl"
            print(f"[+] [{self.channel_name}] Opened {self.serial_dev} "
                  f"({fc_label}).", flush=True)

            ser_fd = ser.fileno()
            while self.running:
                # Event-driven wait on both TCP socket and serial fd
                readable, _, exceptional = select.select(
                    [client_sock, ser_fd], [], [client_sock], 0.05
                )

                if exceptional:
                    break

                # TCP -> Serial
                if client_sock in readable:
                    try:
                        data = client_sock.recv(4096)
                        if not data:
                            print(f"[*] [{self.channel_name}] Client closed "
                                  f"connection.", flush=True)
                            break
                        ser.write(data)
                        ser.flush()
                    except (BlockingIOError, socket.error):
                        pass

                # Serial -> TCP
                waiting = ser.in_waiting
                if waiting > 0:
                    ser_data = ser.read(min(waiting, 4096))
                    if ser_data:
                        client_sock.sendall(ser_data)

        except serial.SerialException as exc:
            print(f"[-] [{self.channel_name}] Serial port error on "
                  f"{self.serial_dev}: {exc}", flush=True)
        except Exception as exc:
            print(f"[-] [{self.channel_name}] Session error: {exc}",
                  flush=True)
        finally:
            if ser and ser.is_open:
                try:
                    ser.close()
                except Exception:
                    pass
            try:
                client_sock.close()
            except Exception:
                pass
            print(f"[*] [{self.channel_name}] Client session ended. "
                  f"Ready for reconnect.", flush=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Host UART TCP bridge for RC2014 HIL testing."
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"IP address to bind TCP listener (default: {DEFAULT_HOST})",
    )
    parser.add_argument(
        "--baud",
        type=int,
        default=DEFAULT_BAUD,
        help=f"Serial baud rate (default: {DEFAULT_BAUD})",
    )
    parser.add_argument(
        "--port-a",
        default=DEFAULT_PORT_A,
        help=f"Serial device for Port A Console (default: {DEFAULT_PORT_A})",
    )
    parser.add_argument(
        "--tcp-a",
        type=int,
        default=DEFAULT_TCP_A,
        help=f"TCP port for Port A Console (default: {DEFAULT_TCP_A})",
    )
    parser.add_argument(
        "--port-b",
        default=DEFAULT_PORT_B,
        help=f"Serial device for Port B Aux/IO (default: {DEFAULT_PORT_B})",
    )
    parser.add_argument(
        "--tcp-b",
        type=int,
        default=DEFAULT_TCP_B,
        help=f"TCP port for Port B Aux/IO (default: {DEFAULT_TCP_B})",
    )
    parser.add_argument(
        "--no-rtscts-a",
        action="store_true",
        help="Disable RTS/CTS on Port A",
    )
    parser.add_argument(
        "--no-rtscts-b",
        action="store_true",
        help="Disable RTS/CTS on Port B (required for SC131 Z180 ASCI1)",
    )
    parser.add_argument(
        "--no-port-a",
        action="store_true",
        help="Do not bridge Port A (leave console serial free for minicom)",
    )
    parser.add_argument(
        "--no-port-b",
        action="store_true",
        help="Do not bridge Port B",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.host == "0.0.0.0":
        print(
            "[!] WARNING: Bridging raw unencrypted UART to 0.0.0.0 (LAN)! "
            "Use 127.0.0.1 + SSH tunnel for remote access.",
            flush=True,
        )
    if args.no_port_a and args.no_port_b:
        print("[-] Error: both --no-port-a and --no-port-b were specified; "
              "nothing to bridge.", file=sys.stderr, flush=True)
        return 1

    fc_a = "RTR/CTS" if not args.no_rtscts_a else "no-flow-ctrl"
    fc_b = "RTR/CTS" if not args.no_rtscts_b else "no-flow-ctrl"
    ch_a_desc = (
        "disabled (--no-port-a; free for minicom)"
        if args.no_port_a
        else f"{args.port_a} <-> TCP {args.tcp_a} ({fc_a})"
    )
    ch_b_desc = (
        "disabled (--no-port-b)"
        if args.no_port_b
        else f"{args.port_b} <-> TCP {args.tcp_b} ({fc_b})"
    )

    print("============================================================")
    print("   RC2014 / SC131 Dual-Channel Host Serial TCP Bridge")
    print("============================================================")
    print(f"[*] Bind Host       : {args.host}")
    print(f"[*] Baud Rate       : {args.baud} bps 8N1")
    print(f"[*] Channel A       : {ch_a_desc}")
    print(f"[*] Channel B       : {ch_b_desc}")
    print("============================================================\n")

    channels = []
    # Start Channel A unless disabled
    if not args.no_port_a:
        chan_a = SerialBridgeChannel(
            name="Port-A",
            serial_dev=args.port_a,
            tcp_port=args.tcp_a,
            bind_host=args.host,
            baudrate=args.baud,
            rtscts=not args.no_rtscts_a,
        )
        chan_a.start()
        channels.append(chan_a)

    # Start Channel B unless disabled
    if not args.no_port_b:
        chan_b = SerialBridgeChannel(
            name="Port-B",
            serial_dev=args.port_b,
            tcp_port=args.tcp_b,
            bind_host=args.host,
            baudrate=args.baud,
            rtscts=not args.no_rtscts_b,
        )
        chan_b.start()
        channels.append(chan_b)

    def sig_handler(sig, frame):
        print("\n[*] Shutdown signal received. Stopping bridge channels...",
              flush=True)
        for ch in channels:
            ch.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, sig_handler)
    signal.signal(signal.SIGTERM, sig_handler)

    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        sig_handler(None, None)

    return 0


if __name__ == "__main__":
    sys.exit(main())
