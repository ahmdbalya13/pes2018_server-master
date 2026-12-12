#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Auto-Setup Systemd, Firewall Port, & Sudoers Tombol Daya Web
# Cara pakai:
#   1. Langsung di VPS (IP publik terdeteksi otomatis):
#        sudo bash back-end/setup_power_ubuntu.sh
#   2. Menentukan IP Publik VPS secara eksplisit (mis. 103.127.133.14):
#        sudo bash back-end/setup_power_ubuntu.sh 103.127.133.14
# ==============================================================================

if [[ "${EUID}" -ne 0 ]]; then
    echo "[ERROR] Jalankan skrip ini menggunakan sudo:"
    echo "        sudo bash back-end/setup_power_ubuntu.sh [IP_PUBLIK_VPS_OPSIONAL]"
    exit 1
fi

BACKEND_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRONTEND_DIR="$(cd "${BACKEND_DIR}/.." && pwd)/front-end"
PYTHON_BIN="$(command -v python3 || true)"

if [[ -z "${PYTHON_BIN}" ]]; then
    echo "[ERROR] python3 tidak ditemukan di sistem ini."
    exit 1
fi

PUBLIC_IP_ARG=""
PANEL_USER="${SUDO_USER:-www-data}"

for arg in "$@"; do
    if [[ "${arg}" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
        PUBLIC_IP_ARG="${arg}"
    elif [[ "${arg}" == --public-ip=* ]]; then
        PUBLIC_IP_ARG="${arg#*=}"
    else
        PANEL_USER="${arg}"
    fi
done

SERVICE_NAME="pes2018"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
SUDOERS_TMP="/tmp/pes2018-panel.sudoers"
SUDOERS_FILE="/etc/sudoers.d/pes2018-panel"

if [[ -f "${FRONTEND_DIR}/.env" ]]; then
    sed -i "s/^PES_DASHBOARD_DATA_MODE=.*/PES_DASHBOARD_DATA_MODE=live/" "${FRONTEND_DIR}/.env" || true
fi

ENV_LINE=""
DETECTED_IP="$("${PYTHON_BIN}" -c "import sys; sys.path.insert(0, '${BACKEND_DIR}'); from config.config import get_local_lan_ip; print(get_local_lan_ip())" 2>/dev/null || true)"
if [[ -n "${PUBLIC_IP_ARG}" ]]; then
    ENV_LINE="Environment=\"PES_PUBLIC_IP=${PUBLIC_IP_ARG}\""
    echo "[INFO] Menggunakan IP Publik VPS untuk pemain luar: ${PUBLIC_IP_ARG}"
    if [[ -f "${FRONTEND_DIR}/.env" ]]; then
        sed -i "s/^PES_SERVER_LAN_IP=.*/PES_SERVER_LAN_IP=${PUBLIC_IP_ARG}/" "${FRONTEND_DIR}/.env" || true
    fi
elif [[ -n "${DETECTED_IP}" && "${DETECTED_IP}" != "127.0.0.1" ]]; then
    echo "[INFO] Menggunakan IP Server terdeteksi otomatis: ${DETECTED_IP}"
    if [[ -f "${FRONTEND_DIR}/.env" ]]; then
        sed -i "s/^PES_SERVER_LAN_IP=.*/PES_SERVER_LAN_IP=${DETECTED_IP}/" "${FRONTEND_DIR}/.env" || true
    fi
fi

echo "[1/6] Menghentikan proses server.py non-root lama & membebaskan Port 53 (systemd-resolved)..."
pkill -f "core/server.py" >/dev/null 2>&1 || true
sleep 1

if systemctl is-active --quiet systemd-resolved 2>/dev/null; then
    mkdir -p /etc/systemd/resolved.conf.d
    cat > /etc/systemd/resolved.conf.d/pes2018-dns.conf <<'RESEOF'
[Resolve]
DNS=8.8.8.8 1.1.1.1
DNSStubListener=no
RESEOF
    systemctl restart systemd-resolved || true
    if [[ -f /run/systemd/resolve/resolv.conf ]]; then
        ln -sf /run/systemd/resolve/resolv.conf /etc/resolv.conf
    fi
fi

echo "[2/6] Membuat systemd unit ${SERVICE_FILE}..."
cat > "${SERVICE_FILE}" <<EOF
[Unit]
Description=PES 2018 (PS3) Local & Community Server - PES PS3 INDONESIA
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=${BACKEND_DIR}
${ENV_LINE}
ExecStart=${PYTHON_BIN} ${BACKEND_DIR}/core/server.py
Restart=on-failure
RestartSec=3
StandardOutput=append:${BACKEND_DIR}/logs/power_stdout.log
StandardError=append:${BACKEND_DIR}/logs/power_stdout.log

[Install]
WantedBy=multi-user.target
EOF

mkdir -p "${BACKEND_DIR}/logs" "${BACKEND_DIR}/data"
if id "${PANEL_USER}" >/dev/null 2>&1; then
    chown -R "${PANEL_USER}:${PANEL_USER}" "${BACKEND_DIR}/logs" "${BACKEND_DIR}/data" || true
fi

echo "[3/6] Membuka port firewall (UFW) jika UFW aktif..."
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
    ufw allow 53/udp >/dev/null || true
    ufw allow 53/tcp >/dev/null || true
    ufw allow 80/tcp >/dev/null || true
    ufw allow 443/tcp >/dev/null || true
    ufw allow 12000/tcp >/dev/null || true
    ufw allow 3478/udp >/dev/null || true
    ufw allow 3479/udp >/dev/null || true
    ufw allow 5740/udp >/dev/null || true
    ufw allow 8080/tcp >/dev/null || true
    echo "       Port UFW (53, 80, 443, 12000, 3478, 3479, 5740, 8080) telah diizinkan."
fi

SYSTEMCTL_BIN="$(command -v systemctl)"

echo "[4/6] Menyiapkan izin tombol Nyala/Mati tanpa password untuk user '${PANEL_USER}' & 'www-data'..."
{
    echo "# Izin terbatas khusus kontrol service pes2018 dari Dashboard Laravel"
    if id "${PANEL_USER}" >/dev/null 2>&1; then
        echo "${PANEL_USER} ALL=(root) NOPASSWD: ${SYSTEMCTL_BIN} start ${SERVICE_NAME}, ${SYSTEMCTL_BIN} stop ${SERVICE_NAME}, ${SYSTEMCTL_BIN} restart ${SERVICE_NAME}, ${SYSTEMCTL_BIN} status ${SERVICE_NAME}"
    fi
    if [[ "${PANEL_USER}" != "www-data" ]] && id "www-data" >/dev/null 2>&1; then
        echo "www-data ALL=(root) NOPASSWD: ${SYSTEMCTL_BIN} start ${SERVICE_NAME}, ${SYSTEMCTL_BIN} stop ${SERVICE_NAME}, ${SYSTEMCTL_BIN} restart ${SERVICE_NAME}, ${SYSTEMCTL_BIN} status ${SERVICE_NAME}"
    fi
} > "${SUDOERS_TMP}"

chmod 0440 "${SUDOERS_TMP}"
visudo -cf "${SUDOERS_TMP}"
mv "${SUDOERS_TMP}" "${SUDOERS_FILE}"

echo "[5/6] Memuat ulang systemd dan mengaktifkan ${SERVICE_NAME}.service..."
systemctl daemon-reload
systemctl enable "${SERVICE_NAME}"
systemctl restart "${SERVICE_NAME}"

echo "[6/6] Selesai! Status layanan saat ini:"
systemctl --no-pager --full status "${SERVICE_NAME}" | head -n 12 || true
echo ""
echo "Server PES 2018 & kontrol tombol daya Dashboard (Port 8080) sudah aktif!"
