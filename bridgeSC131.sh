#!/usr/bin/env bash
# Launch dual-channel host serial TCP bridge for SC131 (Z180 ASCI0/ASCI1):
#   Port A (Console, RTS/CTS):     /dev/ttyUSB0 <-> TCP 7003
#   Port B (CP/NET, no RTS/CTS):   /dev/ttyUSB1 <-> TCP 7004
#
# By default, also starts the CP/NET 1.2 virtual disk server on Port B
# serving the current working directory.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="python3"
if [[ -x "${SCRIPT_DIR}/.venv/bin/python3" ]]; then
    PYTHON_BIN="${SCRIPT_DIR}/.venv/bin/python3"
fi

ENABLE_CPNET=1
CPNET_DIR="${PWD}"
NO_PORT_B=0
TCP_B="7004"
BAUD="115200"
BRIDGE_ARGS=()

usage() {
    cat <<'EOF'
Usage: ./bridgeSC131.sh [OPTIONS]

SC131 host serial TCP bridge + CP/NET 1.2 virtual disk server.

Options:
  --no-port-a         Do not bridge Port A (leave /dev/ttyUSB0 for minicom)
  --no-port-b         Do not bridge Port B (also disables CP/NET service)
  --no-cpnet          Disable CP/NET virtual disk server on Port B
  --cpnet-dir DIR     Directory served by CP/NET (default: current directory)
  --root DIR          Alias for --cpnet-dir
  -h, --help          Show this help message and exit

All other options (e.g. --host, --baud, --port-a, --tcp-a, --port-b,
--tcp-b, --no-rtscts-a, --no-rtscts-b) are forwarded to hil_serial_bridge.py.
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -h|--help)
            usage
            exit 0
            ;;
        --no-cpnet)
            ENABLE_CPNET=0
            shift
            ;;
        --cpnet-dir|--root)
            if [[ $# -lt 2 ]]; then
                echo "[-] Error: $1 requires a directory argument." >&2
                exit 1
            fi
            CPNET_DIR="$2"
            shift 2
            ;;
        --cpnet-dir=*|--root=*)
            CPNET_DIR="${1#*=}"
            shift
            ;;
        --no-port-b)
            NO_PORT_B=1
            BRIDGE_ARGS+=("$1")
            shift
            ;;
        --tcp-b)
            if [[ $# -lt 2 ]]; then
                echo "[-] Error: --tcp-b requires a port argument." >&2
                exit 1
            fi
            TCP_B="$2"
            BRIDGE_ARGS+=("$1" "$2")
            shift 2
            ;;
        --tcp-b=*)
            TCP_B="${1#*=}"
            BRIDGE_ARGS+=("$1")
            shift
            ;;
        --baud)
            if [[ $# -lt 2 ]]; then
                echo "[-] Error: --baud requires a value." >&2
                exit 1
            fi
            BAUD="$2"
            BRIDGE_ARGS+=("$1" "$2")
            shift 2
            ;;
        --baud=*)
            BAUD="${1#*=}"
            BRIDGE_ARGS+=("$1")
            shift
            ;;
        *)
            BRIDGE_ARGS+=("$1")
            shift
            ;;
    esac
done

if [[ "${NO_PORT_B}" -eq 1 && "${ENABLE_CPNET}" -eq 1 ]]; then
    echo "[*] Port B disabled (--no-port-b); skipping CP/NET service."
    ENABLE_CPNET=0
fi

BRIDGE_CMD=(
    "${PYTHON_BIN}" "${SCRIPT_DIR}/tools/hil_serial_bridge.py"
    --port-a /dev/ttyUSB0 --tcp-a 7003
    --port-b /dev/ttyUSB1 --tcp-b 7004 --no-rtscts-b
    "${BRIDGE_ARGS[@]}"
)

if [[ "${ENABLE_CPNET}" -eq 0 ]]; then
    exec "${BRIDGE_CMD[@]}"
fi

if [[ ! -d "${CPNET_DIR}" ]]; then
    echo "[-] Error: CP/NET directory not found: ${CPNET_DIR}" >&2
    exit 1
fi
CPNET_DIR="$(cd "${CPNET_DIR}" && pwd)"

BRIDGE_PID=""
CPNET_PID=""
cleanup() {
    if [[ -n "${CPNET_PID}" ]] && kill -0 "${CPNET_PID}" 2>/dev/null; then
        kill "${CPNET_PID}" 2>/dev/null || true
    fi
    if [[ -n "${BRIDGE_PID}" ]] && kill -0 "${BRIDGE_PID}" 2>/dev/null; then
        kill "${BRIDGE_PID}" 2>/dev/null || true
    fi
    wait 2>/dev/null || true
}
trap cleanup INT TERM EXIT

"${BRIDGE_CMD[@]}" &
BRIDGE_PID=$!

# Wait for Port B TCP listener to come up before attaching CP/NET server
if command -v ss >/dev/null 2>&1; then
    for _ in $(seq 1 30); do
        if ! kill -0 "${BRIDGE_PID}" 2>/dev/null; then
            echo "[-] Error: serial bridge exited unexpectedly." >&2
            exit 1
        fi
        if ss -ltn "sport = :${TCP_B}" 2>/dev/null | grep -q ":${TCP_B}"; then
            break
        fi
        sleep 0.1
    done
else
    sleep 0.5
fi

if ! kill -0 "${BRIDGE_PID}" 2>/dev/null; then
    echo "[-] Error: serial bridge exited unexpectedly." >&2
    exit 1
fi

echo "[*] Starting CP/NET 1.2 service on tcp://127.0.0.1:${TCP_B}"
echo "[*] CP/NET Root Dir : ${CPNET_DIR}"
PYTHONPATH="${SCRIPT_DIR}" "${PYTHON_BIN}" -m tests.hil.cpnet_server \
    --root "${CPNET_DIR}" \
    --endpoint "tcp://127.0.0.1:${TCP_B}" \
    --baud "${BAUD}" \
    --no-rtscts &
CPNET_PID=$!

wait -n "${BRIDGE_PID}" "${CPNET_PID}"
