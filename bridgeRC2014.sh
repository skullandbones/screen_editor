#!/usr/bin/env bash
# Launch dual-channel host serial TCP bridge for RC2014 (SIO0/SIO1):
#   Port A (Console, RTS/CTS): /dev/ttyACM0 <-> TCP 7001
#   Port B (CP/NET, RTS/CTS):  /dev/ttyACM1 <-> TCP 7002
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="python3"
if [[ -x "${SCRIPT_DIR}/.venv/bin/python3" ]]; then
    PYTHON_BIN="${SCRIPT_DIR}/.venv/bin/python3"
fi

exec "${PYTHON_BIN}" "${SCRIPT_DIR}/tools/hil_serial_bridge.py" \
    --port-a /dev/ttyACM0 --tcp-a 7001 \
    --port-b /dev/ttyACM1 --tcp-b 7002 "$@"
