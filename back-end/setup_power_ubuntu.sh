#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Auto-Setup Systemd & Sudoers Terbatas untuk Kontrol Tombol Nyala/Mati Web
# Jalankan satu kali di Ubuntu / Debian VPS:
#   sudo bash back-end/setup_power_ubuntu.sh [nama_user_web_opsional]
# ==============================================================================

if [[ "${EUID}" -ne 0 ]]; then
    echo "[ERROR] Jalankan skrip ini menggunakan sudo:"
    echo "        sudo bash back-end/setup_power_ubuntu.sh"
    exit 1
fi

BACKEND_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="$(command -v python3 || true)"

if [[ -z "${PYTHON_BIN}" ]]; then
    echo "[ERROR] python3 tidak ditemukan di sistem ini."
    exit 1
fi

PANEL_USER="${1:-${SUDO_USER:-www-data}}"
SERVICE_NAME="pes2018"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
SUDOERS_TMP="/tmp/pes2018-panel.sudoers"
SUDOERS_FILE="/etc/sudoers.d/pes2018-panel"

echo "[1/4] Membuat systemd unit ${SERVICE_FILE}..."
cat > "${SERVICE_FILE}" <<EOF
[Unit]
Description=PES 2018 (PS3) Local & Community Server - G442 Playstation
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=${BACKEND_DIR}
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

SYSTEMCTL_BIN="$(command -v systemctl)"

echo "[2/4] Menyiapkan izin tombol Nyala/Mati tanpa password untuk user '${PANEL_USER}' & 'www-data'..."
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

echo "[3/4] Memuat ulang systemd dan mengaktifkan ${SERVICE_NAME}.service..."
systemctl daemon-reload
systemctl enable "${SERVICE_NAME}"
systemctl restart "${SERVICE_NAME}"

echo "[4/4] Selesai! Status layanan saat ini:"
systemctl --no-pager --full status "${SERVICE_NAME}" | head -n 12 || true
echo ""
echo "Tombol Nyalakan / Restart / Matikan Server di Dashboard Laravel (Port 8080) kini sudah aktif!"
