#!/bin/bash
set -e
[ "$(id -u)" = 0 ] || { echo 'Run as root'; exit 1; }
mkdir -p /etc/din-vpn /usr/local/lib/din-vpn-api /usr/local/share/din-vpn-api/web
install -m 700 -d /etc/din-vpn
if [ ! -s /etc/din-vpn/api.key ]; then
  printf 'din%srendem\n' "$(tr -dc 'A-Za-z0-9' </dev/urandom | head -c 28)" >/etc/din-vpn/api.key
  chmod 600 /etc/din-vpn/api.key
fi
install -m 755 server.py /usr/local/lib/din-vpn-api/server.py
install -m 644 web/* /usr/local/share/din-vpn-api/web/
install -m 644 din-vpn-api.service /etc/systemd/system/din-vpn-api.service
systemctl daemon-reload
systemctl enable --now din-vpn-api
cat >/usr/local/bin/api <<'CMD'
#!/bin/bash
case "${1:-menu}" in
 on) systemctl enable --now din-vpn-api;;
 off) systemctl disable --now din-vpn-api;;
 restart) systemctl restart din-vpn-api;;
 status) systemctl status din-vpn-api --no-pager;;
 key) cat /etc/din-vpn/api.key;;
 logs) journalctl -u din-vpn-api -n 50 --no-pager;;
 menu|*)
  echo '=== DIN API MANAGER ==='
  echo '1) ON API'; echo '2) OFF API'; echo '3) RESTART API'; echo '4) STATUS'; echo '5) SHOW AUTH KEY'; echo '6) LOGS'; echo '0) BACK'
  read -rp 'Pilih: ' n
  case "$n" in 1) systemctl enable --now din-vpn-api;; 2) systemctl disable --now din-vpn-api;; 3) systemctl restart din-vpn-api;; 4) systemctl status din-vpn-api --no-pager;; 5) cat /etc/din-vpn/api.key;; 6) journalctl -u din-vpn-api -n 50 --no-pager;; esac;;
esac
CMD
chmod 755 /usr/local/bin/api
echo 'DIN VPN API installed. Open http://YOUR-VPS-IP:8080'
echo 'Auth key:'; cat /etc/din-vpn/api.key
