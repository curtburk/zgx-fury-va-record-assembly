#!/usr/bin/env bash
set -euo pipefail
MODE="${MODE:-mock}"

# Preflight 1: refuse to start if a real IP leaked into a tracked file.
# Bind addresses (0.0.0.0, 127.0.0.1) and version-like strings are excluded —
# an earlier version of this guard matched 0.0.0.0 in the Dockerfile and
# blocked every launch.
if git ls-files 2>/dev/null | xargs grep -nE '([0-9]{1,3}\.){3}[0-9]{1,3}' 2>/dev/null \
   | grep -vE '0\.0\.0\.0|127\.0\.0\.1|255\.255|\.lock' ; then
  echo "FATAL: real IP address found in tracked files. Fix before starting." >&2
  exit 1
fi

case "$MODE" in
  mock)
    docker compose up -d backend frontend ;;
  nano)
    # One-vLLM rule: verify the EXISTING instance. Never launch one here.
    : "${VLLM_BASE_URL:?Set VLLM_BASE_URL to the existing vLLM instance}"
    echo "Checking existing vLLM at ${VLLM_BASE_URL} ..."
    until curl -sf "${VLLM_BASE_URL%/v1}/health" > /dev/null; do
      echo "  waiting for vLLM..."; sleep 3
    done
    docker compose up -d backend frontend ;;
  fury)
    docker compose --profile fury up -d
    echo "Polling Fury vLLM (235B load + graph compile is slow on first run)..."
    until curl -sf "http://localhost:8001/health" > /dev/null; do sleep 10; done ;;
  *)
    echo "Unknown MODE: $MODE (mock|nano|fury)" >&2; exit 1 ;;
esac

until curl -sf "http://localhost:8420/health" > /dev/null; do sleep 2; done

echo ""
echo "=============================================="
echo " fury-pact-adjudication  [$MODE]"
echo " Frontend:  http://<YOUR_HOST>:8421"
echo " Backend:   http://<YOUR_HOST>:8420"
[ "$MODE" != "fury" ] && echo " NOTE: metrics shown in the UI are illustrative in this mode."
echo "=============================================="
