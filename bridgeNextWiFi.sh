#!/usr/bin/env bash
# Launch CP/NET-SEC v2.0 encrypted TCP listener for ZX Spectrum Next WiFi:
#   Listens on TCP 7005 (configurable) for inbound ESP-01 connections.
#   Rejects plaintext FMT=0x00 BDOS packets by default (CP/NET-SEC v2.0
#   X25519 + ChaCha20 + HMAC-SHA256 required; optional PSK mutual auth).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="python3"
if [[ -x "${SCRIPT_DIR}/.venv/bin/python3" ]]; then
    PYTHON_BIN="${SCRIPT_DIR}/.venv/bin/python3"
elif [[ -x "${SCRIPT_DIR}/../../screen_editor/.venv/bin/python3" ]]; then
    PYTHON_BIN="${SCRIPT_DIR}/../../screen_editor/.venv/bin/python3"
fi

BIND_HOST="0.0.0.0"
TCP_PORT="7005"
CPNET_DIR="${PWD}"
ENABLE_GIT=0
ENABLE_SHELL=0
GIT_ROOT=""
GIT_SESSION_TTL=""
GIT_MACHINE="NEXT"
SHELL_USER=""
SHELL_AUTH_FILE=""
SHELL_HISTFILE=""
PSK_FILE=""
HOST_ID_FILE=""
ALLOW_INSECURE_WIFI=0
VERBOSE=0

usage() {
    cat <<'EOF'
Usage: ./bridgeNextWiFi.sh [OPTIONS]

ZX Spectrum Next CP/M encrypted WiFi CP/NET-SEC v2.0 TCP server.

Options:
  --host IP           Bind IP address (default: 0.0.0.0)
  --port PORT         TCP listening port (default: 7005)
  --root DIR          Directory served as CP/NET virtual disk (default: PWD)
  --cpnet-dir DIR     Alias for --root
  --enable-git        Enable authenticated CP/NET-GIT service (GITNEXT.COM)
  --git-root DIR      Root directory for CP/NET-GIT repos (default: --root)
  --git-session-ttl S Idle seconds for GITNEXT session cache (default: 1800)
  --machine NAME      Machine tag for CP/NET-GIT filtering (default: NEXT;
                      use ANY to disable filtering)
  --git-machine NAME  Alias for --machine
  --enable-shell      Enable authenticated CP/NET-TERM remote shell
  --shell-user USER   Allowed Linux username for TERM/GIT (default: current)
  --shell-auth-file F 0600 scrypt/SHA-256 auth file (default: PAM)
  --shell-histfile F  Isolated shell history file
  --psk-file F        0600 32-byte PSK file for CP/NET-SEC v2.0 mutual auth
  --host-id-file F    0600 32-byte Host ID seed for TOFU fingerprint
  --allow-insecure-wifi Permit plaintext FMT=0x00 BDOS over TCP (NOT rec.)
  -v, --verbose       Log every CP/NET packet, RX error, and TX retry
  -h, --help          Show this help message and exit
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -h|--help)
            usage
            exit 0
            ;;
        --host)
            BIND_HOST="$2"
            shift 2
            ;;
        --port)
            TCP_PORT="$2"
            shift 2
            ;;
        --root|--cpnet-dir)
            CPNET_DIR="$2"
            shift 2
            ;;
        --enable-git)
            ENABLE_GIT=1
            shift
            ;;
        --git-root)
            GIT_ROOT="$2"
            shift 2
            ;;
        --git-session-ttl)
            GIT_SESSION_TTL="$2"
            shift 2
            ;;
        --machine|--git-machine)
            if [[ $# -lt 2 ]]; then
                echo "[-] Error: $1 requires a machine name." >&2
                exit 2
            fi
            GIT_MACHINE="$2"
            shift 2
            ;;
        --machine=*|--git-machine=*)
            GIT_MACHINE="${1#*=}"
            shift
            ;;
        --enable-shell)
            ENABLE_SHELL=1
            shift
            ;;
        --shell-user)
            SHELL_USER="$2"
            shift 2
            ;;
        --shell-auth-file)
            SHELL_AUTH_FILE="$2"
            shift 2
            ;;
        --shell-histfile)
            SHELL_HISTFILE="$2"
            shift 2
            ;;
        --psk-file)
            PSK_FILE="$2"
            shift 2
            ;;
        --host-id-file)
            HOST_ID_FILE="$2"
            shift 2
            ;;
        --allow-insecure-wifi)
            ALLOW_INSECURE_WIFI=1
            shift
            ;;
        -v|--verbose)
            VERBOSE=1
            shift
            ;;
        *)
            echo "[-] Unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

ENDPOINT="listen://${BIND_HOST}:${TCP_PORT}"
CMD=(
    "${PYTHON_BIN}" -m tests.hil.cpnet_server
    --root "${CPNET_DIR}"
    --endpoint "${ENDPOINT}"
)
if [[ ${ENABLE_GIT} -eq 1 ]]; then
    CMD+=(--enable-git)
    if [[ -n "${GIT_ROOT}" ]]; then
        CMD+=(--git-root "${GIT_ROOT}")
    fi
    if [[ -n "${GIT_SESSION_TTL}" ]]; then
        CMD+=(--git-session-ttl "${GIT_SESSION_TTL}")
    fi
    if [[ -n "${GIT_MACHINE}" ]]; then
        CMD+=(--git-machine "${GIT_MACHINE}")
    fi
fi
if [[ ${ENABLE_SHELL} -eq 1 ]]; then
    CMD+=(--enable-shell)
fi
if [[ -n "${SHELL_USER}" ]]; then
    CMD+=(--shell-user "${SHELL_USER}")
fi
if [[ -n "${SHELL_AUTH_FILE}" ]]; then
    CMD+=(--shell-auth-file "${SHELL_AUTH_FILE}")
fi
if [[ -n "${SHELL_HISTFILE}" ]]; then
    CMD+=(--shell-histfile "${SHELL_HISTFILE}")
fi
if [[ -n "${PSK_FILE}" ]]; then
    CMD+=(--psk-file "${PSK_FILE}")
fi
if [[ -n "${HOST_ID_FILE}" ]]; then
    CMD+=(--host-id-file "${HOST_ID_FILE}")
fi
if [[ ${ALLOW_INSECURE_WIFI} -eq 1 ]]; then
    CMD+=(--allow-insecure-wifi)
fi
if [[ ${VERBOSE} -eq 1 ]]; then
    CMD+=(-v)
fi

cd "${SCRIPT_DIR}"
exec "${CMD[@]}"
