#!/usr/bin/env bash
set -euo pipefail

IFACE="${1:-enp2s0}"
OUT_FILE="competition_komunitas.pcap"
FILTER="host 192.168.1.35 or host 192.168.1.48"

if [ "$(id -u)" -ne 0 ]; then
  echo "Jalankan dengan sudo: sudo bash $0"
  exit 1
fi

ORIG_FWD=$(cat /proc/sys/net/ipv4/ip_forward)
ADDED_NAT=0

cleanup() {
  echo ""
  echo "Mengembalikan konfigurasi jaringan..."
  if [ "$ADDED_NAT" -eq 1 ]; then
    iptables -t nat -D POSTROUTING -o "$IFACE" -j MASQUERADE 2>/dev/null || true
  fi
  sysctl -w "net.ipv4.ip_forward=$ORIG_FWD" >/dev/null 2>&1 || true
  if [ -f "$OUT_FILE" ]; then
    echo "Capture tersimpan di: $(pwd)/$OUT_FILE"
    ls -lh "$OUT_FILE"
  fi
}
trap cleanup EXIT INT TERM

sysctl -w net.ipv4.ip_forward=1 >/dev/null
if ! iptables -t nat -C POSTROUTING -o "$IFACE" -j MASQUERADE 2>/dev/null; then
  iptables -t nat -A POSTROUTING -o "$IFACE" -j MASQUERADE
  ADDED_NAT=1
fi

echo "=== Capture Traffic Komunitas PES 2018 (Online Competition) ==="
echo "Interface : $IFACE"
echo "Filter    : $FILTER"
echo "Output    : $OUT_FILE"
echo "Pastikan server PES lokal mati dan Default Router PS3 mengarah ke IP Ubuntu ini."
echo "Tekan Ctrl+C setelah selesai mencoba masuk / bertanding di Online Competition."
echo ""

tcpdump -i "$IFACE" -s 0 -w "$OUT_FILE" "$FILTER"
