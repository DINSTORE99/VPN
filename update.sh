#!/bin/bash
# DIN VPN updater: update menu files and API without resetting the per-VPS token.
set -Eeuo pipefail
REPO="https://raw.githubusercontent.com/DINSTORE99/VPN/main"
ERRF="/tmp/din-vpn-update.err"
TMP="$(mktemp -d /tmp/din-vpn-update.XXXXXX)"
cleanup(){ rm -rf "$TMP"; tput cnorm 2>/dev/null || true; }
trap cleanup EXIT
fail(){ printf '%s\n' "$*" | tee "$ERRF" >&2; exit 1; }
fetch(){
  local url="$1" dest="$2"
  if command -v curl >/dev/null 2>&1; then
    curl -fLsS --connect-timeout 10 --max-time 120 "$url" -o "$dest"
  else
    wget -q -O "$dest" "$url"
  fi
  [[ -s "$dest" ]] || return 1
}

[[ $EUID -eq 0 ]] || fail "Jalankan update sebagai root."
rm -f "$ERRF"
command -v 7z >/dev/null 2>&1 || { apt-get update -y >/dev/null 2>&1; apt-get install -y p7zip-full >/dev/null 2>&1; }
command -v 7z >/dev/null 2>&1 || fail "7z belum tersedia. Install p7zip-full lalu ulangi."

printf '\033[1;92m=== DIN VPN UPDATE ===\033[0m\n'
printf 'Mengunduh menu dan komponen API...\n'
fetch "$REPO/Cdy/menu.zip" "$TMP/menu.zip" || fail "Gagal mengunduh Cdy/menu.zip. Menu lama tetap aman."
fetch "$REPO/Enc/encrypt" "$TMP/encrypt" || fail "Gagal mengunduh Enc/encrypt."
fetch "$REPO/api/server.py" "$TMP/server.py" || fail "Gagal mengunduh api/server.py. Pastikan file sudah di-push ke GitHub."
fetch "$REPO/api/din-vpn-api.service" "$TMP/din-vpn-api.service" || fail "Gagal mengunduh unit service API."
fetch "$REPO/api/install-api.sh" "$TMP/install-api.sh" || fail "Gagal mengunduh installer API."

# Validate encrypted menu before replacing installed menu.
7z x -y -pas123@Newbie -o"$TMP/unpacked" "$TMP/menu.zip" >/dev/null 2>&1 || fail "menu.zip gagal dibuka (password/file tidak cocok). Menu lama tidak diubah."
[[ -d "$TMP/unpacked/menu" ]] || fail "Folder menu tidak ditemukan dalam menu.zip. Menu lama tidak diubah."
[[ -n "$(find "$TMP/unpacked/menu" -maxdepth 1 -type f -print -quit)" ]] || fail "Isi menu kosong. Menu lama tidak diubah."

install -m 755 "$TMP/encrypt" /usr/bin/enc
chmod +x "$TMP/unpacked/menu"/*
/usr/bin/enc "$TMP/unpacked/menu"/*
install -d /usr/local/sbin
cp -f "$TMP/unpacked/menu"/* /usr/local/sbin/

# API deployment. Keep /etc/vpn-api/token and local configuration intact.
install -d -m 755 /usr/local/lib/din-vpn-api /usr/local/share/din-vpn-api/web /etc/din-vpn
install -m 755 "$TMP/server.py" /usr/local/lib/din-vpn-api/server.py
install -m 644 "$TMP/din-vpn-api.service" /etc/systemd/system/din-vpn-api.service
install -m 755 "$TMP/install-api.sh" /usr/local/lib/din-vpn-api/install-api.sh
for asset in index.html app.js style.css; do
  if fetch "$REPO/api/web/$asset" "$TMP/$asset"; then
    install -m 644 "$TMP/$asset" "/usr/local/share/din-vpn-api/web/$asset"
  fi
done

# Compatibility launcher used by the systemd unit.
cat > /usr/local/bin/din-vpn-api <<'LAUNCHER'
#!/bin/sh
exec /usr/bin/python3 /usr/local/lib/din-vpn-api/server.py
LAUNCHER
chmod 755 /usr/local/bin/din-vpn-api

# Create a token only on first installation; never overwrite an existing key.
if [[ ! -s /etc/din-vpn/api.key ]]; then
  umask 077
  python3 -c 'import secrets; print("din" + secrets.token_urlsafe(24).replace("-", "").replace("_", "") + "rendem")' > /etc/din-vpn/api.key
fi
chmod 600 /etc/din-vpn/api.key

# Update optional legacy helper, but don't fail if repository doesn't have it.
if fetch "$REPO/Cfg/m-noobz" "$TMP/m-noobz"; then
  install -m 755 "$TMP/m-noobz" /usr/local/sbin/m-noobz
fi

systemctl daemon-reload
if systemctl is-enabled --quiet din-vpn-api 2>/dev/null || systemctl is-active --quiet din-vpn-api 2>/dev/null; then
  systemctl enable din-vpn-api >/dev/null 2>&1 || true
  systemctl restart din-vpn-api || fail "File ter-update, tetapi service API gagal restart. Cek: journalctl -u din-vpn-api -n 50"
else
  # First install: prepare service but leave API disabled until user enables it from API manager.
  systemctl disable din-vpn-api >/dev/null 2>&1 || true
fi

printf '\n\033[1;92mUPDATE BERHASIL\033[0m\n'
printf 'Menu VPN diperbarui. API server dan dashboard diperbarui.\n'
printf 'Auth Key lama dipertahankan: /etc/din-vpn/api.key\n'
printf 'Status API: '
if systemctl is-active --quiet din-vpn-api; then echo 'ON'; else echo 'OFF'; fi
printf '\nJika menu() tersedia, kembali ke menu utama dengan: menu\n'
