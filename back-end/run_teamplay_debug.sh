#!/usr/bin/env bash
# Team Play debug runner for Ubuntu local test server.
# Location: back-end/run_teamplay_debug.sh
#
# Usage:
#   chmod +x run_teamplay_debug.sh
#   ./run_teamplay_debug.sh
#
# Optional:
#   PS3_IP=192.168.1.35 ./run_teamplay_debug.sh
#   PUBLIC_IP=192.168.1.10 ./run_teamplay_debug.sh
#   NO_CAPTURE=1 ./run_teamplay_debug.sh
#
# Output files:
#   logs/teamplay_try_<RUN_TAG>.txt
#   logs/teamplay_debug_summary_<RUN_TAG>.txt
#   logs/teamplay_local_try_<RUN_TAG>.pcap (only when tcpdump available + root)

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

mkdir -p logs

while :; do
  RUN_TAG="$(date -u +%Y%m%d_%H%M%S)"
  if [[ ! -e "logs/teamplay_try_${RUN_TAG}.txt" && \
        ! -e "logs/teamplay_debug_summary_${RUN_TAG}.txt" && \
        ! -e "logs/teamplay_local_try_${RUN_TAG}.pcap" ]] && \
     mkdir "logs/.teamplay_run_${RUN_TAG}" 2>/dev/null; then
    break
  fi
  sleep 1
done
SERVER_LOG="logs/teamplay_try_${RUN_TAG}.txt"
SUMMARY_LOG="logs/teamplay_debug_summary_${RUN_TAG}.txt"
PCAP_FILE="logs/teamplay_local_try_${RUN_TAG}.pcap"

PY_BIN="${PY_BIN:-python3}"
PUBLIC_IP_ARG=()
if [[ -n "${PUBLIC_IP:-}" ]]; then
  PUBLIC_IP_ARG=(--public-ip "$PUBLIC_IP")
fi

CAPTURE_PID=""

cleanup() {
  if [[ -n "$CAPTURE_PID" ]] && kill -0 "$CAPTURE_PID" 2>/dev/null; then
    echo "[$(date -Is)] Stopping tcpdump PID=$CAPTURE_PID" | tee -a "$SERVER_LOG"
    kill "$CAPTURE_PID" 2>/dev/null || true
    wait "$CAPTURE_PID" 2>/dev/null || true
  fi
  rmdir "logs/.teamplay_run_${RUN_TAG}" 2>/dev/null || true
}
trap cleanup EXIT

{
  echo "============================================================"
  echo "TEAMPLAY DEBUG RUN $RUN_TAG"
  echo "cwd: $(pwd)"
  echo "date: $(date -Is)"
  echo "python: $($PY_BIN --version 2>&1)"
  echo "public ip arg: ${PUBLIC_IP:-<auto-detect>}"
  echo "PS3_IP filter: ${PS3_IP:-<none>}"
  echo "NOTE: normal STUN mode is used. --gamerelay-diag is NOT enabled."
  echo "============================================================"
} | tee "$SERVER_LOG"

# Optional pcap capture. Requires root and tcpdump.
if [[ "${NO_CAPTURE:-0}" != "1" ]] && command -v tcpdump >/dev/null 2>&1; then
  if [[ "$(id -u)" -eq 0 ]]; then
    if [[ -n "${PS3_IP:-}" ]]; then
      FILTER="host ${PS3_IP} and (tcp port 12000 or tcp port 80 or udp port 3478 or udp port 3479 or udp port 5740)"
    else
      FILTER="tcp port 12000 or tcp port 80 or udp port 3478 or udp port 3479 or udp port 5740"
    fi

    echo "[$(date -Is)] Starting tcpdump -> $PCAP_FILE" | tee -a "$SERVER_LOG"
    echo "[$(date -Is)] filter: $FILTER" | tee -a "$SERVER_LOG"
    tcpdump -i any -s 0 -w "$PCAP_FILE" $FILTER >/dev/null 2>&1 &
    CAPTURE_PID=$!
  else
    echo "[$(date -Is)] tcpdump skipped: run with sudo to capture pcap" | tee -a "$SERVER_LOG"
  fi
else
  echo "[$(date -Is)] tcpdump skipped: NO_CAPTURE=1 or tcpdump not installed" | tee -a "$SERVER_LOG"
fi

echo "[$(date -Is)] Starting PES server. Reproduce the Team Play issue now." | tee -a "$SERVER_LOG"
echo "[$(date -Is)] Press Ctrl+C after reproducing the error." | tee -a "$SERVER_LOG"

# tee keeps console output and writes the exact runtime log.
"$PY_BIN" core/server.py "${PUBLIC_IP_ARG[@]}" 2>&1 | tee -a "$SERVER_LOG"

SERVER_EXIT=${PIPESTATUS[0]}

{
  echo "============================================================"
  echo "RUN FINISHED $RUN_TAG"
  echo "exit_code: $SERVER_EXIT"
  echo "time: $(date -Is)"
  echo
  echo "Files collected:"
  ls -lt logs | head -30
  echo
  echo "Recent error_tracker.log:"
  if [[ -f logs/error_tracker.log ]]; then
    tail -120 logs/error_tracker.log
  else
    echo "(no error_tracker.log)"
  fi
  echo
  echo "Recent ntl_http_requests.jsonl:"
  if [[ -f logs/ntl_http_requests.jsonl ]]; then
    tail -30 logs/ntl_http_requests.jsonl
  else
    echo "(no ntl_http_requests.jsonl)"
  fi
  echo
  echo "Recent gate packet logs:"
  for f in logs/gate_12000_packets.jsonl logs/gamerelay_3479_packets.jsonl logs/stun_requests.jsonl; do
    if [[ -f "$f" ]]; then
      echo "--- $f ---"
      tail -30 "$f"
    else
      echo "--- $f (not present) ---"
    fi
  done
} > "$SUMMARY_LOG" 2>&1

echo "Run files:"
echo "  server log: $SCRIPT_DIR/$SERVER_LOG"
echo "  summary:    $SCRIPT_DIR/$SUMMARY_LOG"
echo "  gate log:   $SCRIPT_DIR/logs/gate_12000_packets.jsonl (server-owned shared log)"
if [[ -f "$PCAP_FILE" ]]; then
  echo "  pcap:       $SCRIPT_DIR/$PCAP_FILE"
else
  echo "  pcap:       $SCRIPT_DIR/$PCAP_FILE (not created)"
fi
exit "$SERVER_EXIT"
