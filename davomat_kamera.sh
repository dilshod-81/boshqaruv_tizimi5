#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

DEFAULT_PORT=8001
PUBLIC_URL="https://davomat-kamera.shares.zrok.io"

OPEN_BROWSER=1
LOCAL_ONLY=0
FORWARD_ARGS=()

for arg in "$@"; do
    case "$arg" in
        --no-browser)
            OPEN_BROWSER=0
            ;;
        --local)
            LOCAL_ONLY=1
            FORWARD_ARGS+=("$arg")
            ;;
        *)
            FORWARD_ARGS+=("$arg")
            ;;
    esac
done

resolve_port() {
    local skip_next=0
    for arg in "$@"; do
        if [[ "$skip_next" -eq 1 ]]; then
            skip_next=0
            continue
        fi
        case "$arg" in
            --settings|--pythonpath|-v|--verbosity)
                skip_next=1
                continue
                ;;
            -*)
                continue
                ;;
        esac
        local port_part="${arg##*:}"
        if [[ "$port_part" =~ ^[0-9]+$ ]]; then
            echo "$port_part"
            return
        fi
        break
    done
    echo "$DEFAULT_PORT"
}

PORT="$(resolve_port ${FORWARD_ARGS[@]+"${FORWARD_ARGS[@]}"})"
LOCAL_URL="http://127.0.0.1:$PORT"

PYTHON_BIN=""
for candidate in "$SCRIPT_DIR/.venv/bin/python" "$SCRIPT_DIR/.venv/bin/python3" "$SCRIPT_DIR/venv/bin/python" "python3" "python"; do
    if [[ "$candidate" == /* ]]; then
        if [[ -x "$candidate" ]]; then
            PYTHON_BIN="$candidate"
            break
        fi
    elif command -v "$candidate" >/dev/null 2>&1; then
        PYTHON_BIN="$(command -v "$candidate")"
        break
    fi
done

if [[ -z "$PYTHON_BIN" ]]; then
    echo "Xato: python3 topilmadi." >&2
    exit 1
fi

is_url_ready() {
    local url="$1"
    if command -v curl >/dev/null 2>&1; then
        local code
        code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 "$url" || true)"
        [[ "$code" =~ ^[23][0-9][0-9]$ ]]
        return $?
    fi
    "$PYTHON_BIN" -c "import urllib.request, sys; r=urllib.request.urlopen(sys.argv[1], timeout=2); sys.exit(0 if 200 <= r.status < 400 else 1)" "$url" >/dev/null 2>&1
}

open_browser() {
    local url="$1"
    if command -v wslview >/dev/null 2>&1; then
        wslview "$url" >/dev/null 2>&1 &
    elif command -v xdg-open >/dev/null 2>&1; then
        xdg-open "$url" >/dev/null 2>&1 &
    elif command -v cmd.exe >/dev/null 2>&1; then
        cmd.exe /c start "" "$url" >/dev/null 2>&1 &
    fi
}

wait_and_open_browser() {
    local server_pid="$1"
    local primary_url="$LOCAL_URL"
    if [[ "$LOCAL_ONLY" -eq 0 ]]; then
        primary_url="$PUBLIC_URL"
    fi

    for _ in $(seq 1 30); do
        if ! kill -0 "$server_pid" 2>/dev/null; then
            return
        fi
        if is_url_ready "$primary_url"; then
            open_browser "$primary_url"
            return
        fi
        sleep 1
    done

    if [[ "$LOCAL_ONLY" -eq 0 ]] && kill -0 "$server_pid" 2>/dev/null && is_url_ready "$LOCAL_URL"; then
        open_browser "$LOCAL_URL"
    fi
}

"$PYTHON_BIN" manage.py runserver ${FORWARD_ARGS[@]+"${FORWARD_ARGS[@]}"} &
SERVER_PID=$!

cleanup() {
    if kill -0 "$SERVER_PID" 2>/dev/null; then
        kill -INT "$SERVER_PID" 2>/dev/null || true
        wait "$SERVER_PID" 2>/dev/null || true
    fi
}
trap cleanup INT TERM

if [[ "$OPEN_BROWSER" -eq 1 ]]; then
    wait_and_open_browser "$SERVER_PID" &
fi

wait "$SERVER_PID"
