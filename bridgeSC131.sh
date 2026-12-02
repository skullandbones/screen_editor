#!/usr/bin/env bash
# Launch dual-channel host serial TCP bridge for SC131 (Z180 ASCI0/ASCI1):
#   Port A (Console, RTS/CTS):     /dev/ttyUSB0 <-> TCP 7003
#   Port B (CP/NET, no RTS/CTS):   /dev/ttyUSB1 <-> TCP 7004
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="python3"
if [[ -x "${SCRIPT_DIR}/.venv/bin/python3" ]]; then
    PYTHON_BIN="${SCRIPT_DIR}/.venv/bin/python3"
fi

exec "${PYTHON_BIN}" "${SCRIPT_DIR}/tools/hil_serial_bridge.py" \
    --port-a /dev/ttyUSB0 --tcp-a 7003 \
    --port-b /dev/ttyUSB1 --tcp-b 7004 --no-rtscts-b "$@"
