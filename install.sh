#!/bin/bash
# Pasang vpn-api di VPS (jalankan sebagai root, di folder yang berisi vpn_api.py)
set -e
[ "$(id -u)" = 0 ] || { echo "Jalankan sebagai root"; exit 1; }
command -v python3 >/dev/null || apt-get install -y python3
install -m 755 vpn_api.py /usr/local/bin/vpn-api
mkdir -p /etc/vpn-api && chmod 700 /etc/vpn-api

cat > /etc/systemd/system/vpn-api.service <<'UNIT'
[Unit]
Description=VPN account API
After=network.target

[Service]
ExecStart=/usr/bin/python3 /usr/local/bin/vpn-api serve --host 127.0.0.1 --port 8787
Restart=always
RestartSec=3
PrivateTmp=true

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable --now vpn-api
sleep 1
curl -s http://127.0.0.1:8787/health && echo
[ -s /etc/vpn-api/keys.json ] || { echo; echo "== API key pertama (simpan, hanya tampil sekali) =="; vpn-api keys new website; }
echo
echo "Selesai. API hanya listen di 127.0.0.1:8787. Lihat README.md untuk membukanya lewat HTTPS."
