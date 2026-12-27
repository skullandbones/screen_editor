#!/usr/bin/env bash
# Launch dual-channel host serial TCP bridge for RC2014 (Z80 SIO0/SIO1):
#   Port A (Console, RTS/CTS): /dev/ttyACM0 <-> TCP 7001
#   Port B (CP/NET, RTS/CTS):  /dev/ttyACM1 <-> TCP 7002
#
# By default, also starts the CP/NET 1.2 virtual disk server on Port B
# serving the current working directory (pass --no-cpnet for raw HIL bridge).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="python3"
if [[ -x "${SCRIPT_DIR}/.venv/bin/python3" ]]; then
    PYTHON_BIN="${SCRIPT_DIR}/.venv/bin/python3"
elif [[ -x "${SCRIPT_DIR}/../../screen_editor/.venv/bin/python3" ]]; then
    PYTHON_BIN="${SCRIPT_DIR}/../../screen_editor/.venv/bin/python3"
fi

ENABLE_CPNET=1
ENABLE_SHELL=0
ENABLE_GIT=0
VERBOSE=0
GIT_ROOT=""
GIT_SESSION_TTL=""
GIT_MACHINE="RC2014"
SHELL_USER=""
SHELL_AUTH_FILE=""
SHELL_HISTFILE=""
PSK_FILE=""
HOST_ID_FILE=""
ALLOW_INSECURE_AUTH=0
CPNET_DIR="${PWD}"
NO_PORT_B=0
NO_RTSCTS_B=0
CUSTOM_HOST=0
TCP_B="7002"
BAUD="115200"
SANDBOX_BIN="${SCRIPT_DIR}/tools/py_sandbox_run.py"
BRIDGE_ARGS=()

usage() {
    cat <<'EOF'
Usage: ./bridgeRC2014.sh [OPTIONS]

RC2014 host serial TCP bridge + CP/NET 1.2 virtual disk server.
Defaults: Port A=/dev/ttyACM0 (:7001, RTS/CTS),
          Port B=/dev/ttyACM1 (:7002, RTS/CTS).

Options:
  --no-port-a         Do not bridge Port A (leave /dev/ttyACM0 for minicom)
  --no-port-b         Do not bridge Port B (also disables CP/NET service)
  --no-cpnet          Disable CP/NET virtual disk server on Port B
                      (use for raw HIL test suites that run their own server)
  --cpnet-dir DIR     Directory served by CP/NET (default: current directory)
  --root DIR          Alias for --cpnet-dir
  --enable-shell      Enable authenticated CP/NET-TERM remote BASH shell
                      (automatically binds bridge to 127.0.0.1)
  --enable-git        Enable authenticated CP/NET-GIT service (GIT.PRL/GIT.COM)
                      (automatically binds bridge to 127.0.0.1)
  --git-root DIR      Root directory for CP/NET-GIT repos (default: --root)
  --git-session-ttl S Idle seconds for GIT.COM session cache (default: 1800)
  --machine NAME      Machine tag for CP/NET-GIT filtering (default: RC2014;
                      use ANY to disable filtering)
  --git-machine NAME  Alias for --machine
  --shell-user USER   Allowed Linux username for TERM/GIT (default: current)
  --shell-auth-file F 0600 scrypt/SHA-256 auth file for TERM/GIT (default: PAM)
  --shell-histfile F  Isolated history file for TERM.PRL
                      (default: ~/.cpnet_term_history)
  --psk-file F        0600 32-byte PSK file for CP/NET-SEC v2.0 mutual auth
  --host-id-file F    0600 8-byte Host ID fingerprint file for CP/NET-SEC v2.0
  --allow-insecure-auth Allow legacy unencrypted FMT=0x80 auth (NOT recommended)
  --no-rtscts-b       Disable RTS/CTS on Port B (both bridge and CP/NET)
  -v, --verbose       Log every CP/NET packet, RX error, and TX retry
  -h, --help          Show this help message and exit

All other options (e.g. --host, --baud, --port-a, --tcp-a, --port-b,
--tcp-b, --no-rtscts-a) are forwarded to hil_serial_bridge.py.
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
        --enable-shell)
            ENABLE_SHELL=1
            shift
            ;;
        --enable-git)
            ENABLE_GIT=1
            shift
            ;;
        -v|--verbose)
            VERBOSE=1
            shift
            ;;
        --git-root)
            if [[ $# -lt 2 ]]; then
                echo "[-] Error: --git-root requires a directory." >&2
                exit 1
            fi
            GIT_ROOT="$2"
            shift 2
            ;;
        --git-root=*)
            GIT_ROOT="${1#*=}"
            shift
            ;;
        --git-session-ttl)
            if [[ $# -lt 2 ]]; then
                echo "[-] Error: --git-session-ttl requires seconds." >&2
                exit 1
            fi
            GIT_SESSION_TTL="$2"
            shift 2
            ;;
        --git-session-ttl=*)
            GIT_SESSION_TTL="${1#*=}"
            shift
            ;;
        --machine|--git-machine)
            if [[ $# -lt 2 ]]; then
                echo "[-] Error: $1 requires a machine name." >&2
                exit 1
            fi
            GIT_MACHINE="$2"
            shift 2
            ;;
        --machine=*|--git-machine=*)
            GIT_MACHINE="${1#*=}"
            shift
            ;;
        --shell-user)
            if [[ $# -lt 2 ]]; then
                echo "[-] Error: --shell-user requires a username." >&2
                exit 1
            fi
            SHELL_USER="$2"
            shift 2
            ;;
        --shell-user=*)
            SHELL_USER="${1#*=}"
            shift
            ;;
        --shell-auth-file)
            if [[ $# -lt 2 ]]; then
                echo "[-] Error: --shell-auth-file requires a file path." >&2
                exit 1
            fi
            SHELL_AUTH_FILE="$2"
            shift 2
            ;;
        --shell-auth-file=*)
            SHELL_AUTH_FILE="${1#*=}"
            shift
            ;;
        --shell-histfile)
            if [[ $# -lt 2 ]]; then
                echo "[-] Error: --shell-histfile requires a file path." >&2
                exit 1
            fi
            SHELL_HISTFILE="$2"
            shift 2
            ;;
        --shell-histfile=*)
            SHELL_HISTFILE="${1#*=}"
            shift
            ;;
        --psk-file)
            if [[ $# -lt 2 ]]; then
                echo "[-] Error: --psk-file requires a file path." >&2
                exit 1
            fi
            PSK_FILE="$2"
            shift 2
            ;;
        --psk-file=*)
            PSK_FILE="${1#*=}"
            shift
            ;;
        --host-id-file)
            if [[ $# -lt 2 ]]; then
                echo "[-] Error: --host-id-file requires a file path." >&2
                exit 1
            fi
            HOST_ID_FILE="$2"
            shift 2
            ;;
        --host-id-file=*)
            HOST_ID_FILE="${1#*=}"
            shift
            ;;
        --allow-insecure-auth)
            ALLOW_INSECURE_AUTH=1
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
        --no-rtscts-b)
            NO_RTSCTS_B=1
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
        --host)
            if [[ $# -lt 2 ]]; then
                echo "[-] Error: --host requires a bind address." >&2
                exit 1
            fi
            CUSTOM_HOST=1
            BRIDGE_ARGS+=("$1" "$2")
            shift 2
            ;;
        --host=*)
            CUSTOM_HOST=1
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

BRIDGE_SANDBOX_ARGS=(--allow-net)
if [[ "${ENABLE_SHELL}" -eq 1 || "${ENABLE_GIT}" -eq 1 ]]; then
    BRIDGE_ARGS+=(--host 127.0.0.1)
    if [[ "${CUSTOM_HOST}" -eq 0 ]]; then
        BRIDGE_SANDBOX_ARGS=(--allow-loopback)
    fi
fi

BRIDGE_CMD=(
    "${PYTHON_BIN}" "${SANDBOX_BIN}" "${BRIDGE_SANDBOX_ARGS[@]}"
    "${SCRIPT_DIR}/tools/hil_serial_bridge.py"
    --port-a /dev/ttyACM0 --tcp-a 7001
    --port-b /dev/ttyACM1 --tcp-b 7002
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

if [[ "${ENABLE_GIT}" -eq 1 ]]; then
    if [[ -z "${GIT_ROOT}" ]]; then
        GIT_ROOT="${CPNET_DIR}"
    fi
    if [[ ! -d "${GIT_ROOT}" ]]; then
        echo "[-] Error: CP/NET-GIT root not found: ${GIT_ROOT}" >&2
        exit 1
    fi
    GIT_ROOT="$(cd "${GIT_ROOT}" && pwd)"
fi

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

CPNET_EXTRA_ARGS=()
if [[ "${VERBOSE}" -eq 1 ]]; then
    CPNET_EXTRA_ARGS+=(--verbose)
    echo "[*] CP/NET Verbose  : ENABLED"
fi
if [[ "${NO_RTSCTS_B}" -eq 1 ]]; then
    CPNET_EXTRA_ARGS+=(--no-rtscts)
fi
if [[ "${ENABLE_SHELL}" -eq 1 ]]; then
    CPNET_EXTRA_ARGS+=(--enable-shell)
    if [[ -n "${SHELL_HISTFILE}" ]]; then
        CPNET_EXTRA_ARGS+=(--shell-histfile "${SHELL_HISTFILE}")
    fi
    echo "[*] Remote BASH     : ENABLED (bridge bound to 127.0.0.1)"
fi
if [[ "${ENABLE_GIT}" -eq 1 ]]; then
    CPNET_EXTRA_ARGS+=(--enable-git --git-root "${GIT_ROOT}")
    if [[ -n "${GIT_SESSION_TTL}" ]]; then
        CPNET_EXTRA_ARGS+=(--git-session-ttl "${GIT_SESSION_TTL}")
    fi
    if [[ -n "${GIT_MACHINE}" ]]; then
        CPNET_EXTRA_ARGS+=(--git-machine "${GIT_MACHINE}")
    fi
    echo "[*] CP/NET-GIT      : ENABLED (bridge bound to 127.0.0.1)"
    echo "[*] CP/NET-GIT Root : ${GIT_ROOT}"
    echo "[*] CP/NET-GIT Mach : ${GIT_MACHINE:-ANY}"
fi
if [[ "${ENABLE_SHELL}" -eq 1 || "${ENABLE_GIT}" -eq 1 ]]; then
    if [[ -n "${SHELL_USER}" ]]; then
        CPNET_EXTRA_ARGS+=(--shell-user "${SHELL_USER}")
    fi
    if [[ -n "${SHELL_AUTH_FILE}" ]]; then
        CPNET_EXTRA_ARGS+=(--shell-auth-file "${SHELL_AUTH_FILE}")
    fi
    if [[ -n "${PSK_FILE}" ]]; then
        CPNET_EXTRA_ARGS+=(--psk-file "${PSK_FILE}")
    fi
    if [[ -n "${HOST_ID_FILE}" ]]; then
        CPNET_EXTRA_ARGS+=(--host-id-file "${HOST_ID_FILE}")
    fi
    if [[ "${ALLOW_INSECURE_AUTH}" -eq 1 ]]; then
        CPNET_EXTRA_ARGS+=(--allow-insecure-auth)
    fi
fi

CPNET_SANDBOX_ARGS=(--allow-loopback --allow-write "${CPNET_DIR}")
if [[ "${ENABLE_GIT}" -eq 1 ]]; then
    CPNET_SANDBOX_ARGS+=(--allow-write "${GIT_ROOT}")
fi
if [[ ( "${ENABLE_SHELL}" -eq 1 || "${ENABLE_GIT}" -eq 1 ) \
      && -z "${SHELL_AUTH_FILE}" ]]; then
    CPNET_SANDBOX_ARGS+=(--allow-ffi)
fi

echo "[*] Starting CP/NET 1.2 service on tcp://127.0.0.1:${TCP_B}"
echo "[*] CP/NET Root Dir : ${CPNET_DIR}"
PYTHONPATH="${SCRIPT_DIR}" "${PYTHON_BIN}" "${SANDBOX_BIN}" \
    "${CPNET_SANDBOX_ARGS[@]}" \
    -m tests.hil.cpnet_server \
    --root "${CPNET_DIR}" \
    --endpoint "tcp://127.0.0.1:${TCP_B}" \
    --baud "${BAUD}" \
    "${CPNET_EXTRA_ARGS[@]}" &
CPNET_PID=$!

wait -n "${BRIDGE_PID}" "${CPNET_PID}"
