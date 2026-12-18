#!/bin/bash
# ==========================================================================
#  KYT API - installer / updater  (REST API + web panel untuk autoscript VPN)
#
#  Dipanggil otomatis dari setup.sh (instalasi baru) dan update.sh.
#  Aman dijalankan berulang kali:
#    - API key dan port yang sudah ada TIDAK diubah
#    - kalau API sengaja dimatikan lewat menu (perintah: api), tetap mati
#      setelah update
#    - bila gagal, tidak menyentuh layanan VPN yang lain
#
#  Pemakaian :  bash install.sh                  (unduh dari REPO)
#               KYT_API_SRC=/folder bash install.sh   (pakai file lokal)
#  Env       :  REPO          alamat raw repo (default repo DINSTORE99)
#               KYT_ROOT      awalan path, khusus pengujian (kosong di server)
# ==========================================================================
R="${KYT_ROOT:-}"
REPO="${REPO:-https://raw.githubusercontent.com/DINSTORE99/VPN/main}"
REPO="${REPO%/}"
SVC="kyt-api"
APP_DIR="$R/usr/local/kyt/api"
CONF_DIR="$R/etc/kyt"
STATE_DIR="$R/etc/kyt/api"
KEY_FILE="$CONF_DIR/api.key"
PORT_FILE="$CONF_DIR/api.port"
UNIT="$R/etc/systemd/system/$SVC.service"
export DEBIAN_FRONTEND=noninteractive

fail() { echo "$1" >&2; exit 1; }

[ -n "$R" ] || [ "$(id -u)" = 0 ] || fail "harus dijalankan sebagai root"

# ---- 1. Python 3.7+ ------------------------------------------------------
py_ok() {
  command -v python3 >/dev/null 2>&1 &&
    python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 7) else 1)' 2>/dev/null
}
if ! py_ok; then
  [ -n "$R" ] || apt-get install -y python3 >/dev/null 2>&1
  py_ok || fail "butuh Python 3.7 atau lebih baru (python3 tidak ditemukan atau terlalu lama)"
fi

# ---- 2. ambil file -------------------------------------------------------
TMP=$(mktemp -d) || fail "gagal membuat folder sementara"
trap 'rm -rf "$TMP"' EXIT
if [ -n "$KYT_API_SRC" ]; then
  cp -f "$KYT_API_SRC/api.py" "$TMP/api.py" 2>/dev/null &&
    cp -f "$KYT_API_SRC/index.html" "$TMP/index.html" 2>/dev/null ||
    fail "file api.py / index.html tidak ditemukan di $KYT_API_SRC"
else
  for f in api.py index.html; do
    wget -q -T 30 -t 3 -O "$TMP/$f" "$REPO/Api/$f" 2>/dev/null ||
      curl -fsSL --max-time 60 -o "$TMP/$f" "$REPO/Api/$f" 2>/dev/null ||
      fail "gagal mengunduh $REPO/Api/$f"
    [ -s "$TMP/$f" ] || fail "file kosong: $REPO/Api/$f"
  done
fi
head -n 1 "$TMP/api.py" | grep -q '^#!.*python' || fail "api.py tidak valid (bukan skrip Python)"
python3 - "$TMP/api.py" <<'PY' || fail "api.py tidak valid (kesalahan sintaks)"
import ast, sys
ast.parse(open(sys.argv[1], encoding="utf-8").read())
PY
grep -q '</html>' "$TMP/index.html" || fail "index.html tidak valid"

# ---- 3. pasang file ------------------------------------------------------
mkdir -p "$APP_DIR" "$CONF_DIR" "$STATE_DIR" "$(dirname "$UNIT")" || fail "gagal membuat folder"
chmod 700 "$STATE_DIR"
install -m 755 "$TMP/api.py" "$APP_DIR/api.py.new" && mv -f "$APP_DIR/api.py.new" "$APP_DIR/api.py" ||
  fail "gagal memasang api.py"
install -m 644 "$TMP/index.html" "$APP_DIR/index.html.new" && mv -f "$APP_DIR/index.html.new" "$APP_DIR/index.html" ||
  fail "gagal memasang index.html"

# ---- 4. API key (dibuat sekali, tidak pernah ditimpa) --------------------
if [ ! -s "$KEY_FILE" ]; then
  KEY="din$(LC_ALL=C tr -dc 'a-z0-9' </dev/urandom | head -c 24)"
  [ "${#KEY}" -eq 27 ] || fail "gagal membuat API key"
  ( umask 077; printf '%s\n' "$KEY" > "$KEY_FILE.tmp" && mv -f "$KEY_FILE.tmp" "$KEY_FILE" ) ||
    fail "gagal menulis API key"
fi
chmod 600 "$KEY_FILE"

# ---- 5. port internal API -------------------------------------------------
# Reverse proxy Nginx diarahkan ke 127.0.0.1:2096; port harus tetap ini.
port_busy() { ss -ltn "sport = :$1" 2>/dev/null | tail -n +2 | grep -q .; }
PORT=2096
if port_busy "$PORT"; then
  OLD_PORT=$(tr -d ' \r\n' < "$PORT_FILE" 2>/dev/null || true)
  if [ "$OLD_PORT" != "$PORT" ] || ! systemctl is-active --quiet "$SVC" 2>/dev/null; then
    fail "port 2096 sedang dipakai layanan lain; kosongkan port tersebut sebelum memasang KYT API"
  fi
fi
printf '%s\n' "$PORT" > "$PORT_FILE"

# ---- 6. service systemd --------------------------------------------------
EXISTED=0
[ -f "$UNIT" ] && EXISTED=1
cat > "$UNIT.new" <<'UNITEOF'
[Unit]
Description=KYT API (REST API dan web panel autoscript VPN)
After=network-online.target xray.service
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=/usr/local/kyt/api
ExecStart=__PY__ -u /usr/local/kyt/api/api.py
Restart=always
RestartSec=3
LimitNOFILE=65535

[Install]
WantedBy=multi-user.target
UNITEOF
PYBIN=$(command -v python3)
sed -i "s#__PY__#$PYBIN#" "$UNIT.new" || fail "gagal menulis service $SVC"
chmod 644 "$UNIT.new" && mv -f "$UNIT.new" "$UNIT" || fail "gagal menulis service $SVC"
systemctl daemon-reload >/dev/null 2>&1

if [ "$EXISTED" = 0 ]; then
  systemctl enable --now "$SVC" >/dev/null 2>&1          # instalasi baru: langsung aktif
elif systemctl is-enabled --quiet "$SVC" 2>/dev/null; then
  systemctl restart "$SVC" >/dev/null 2>&1               # update: muat kode baru
fi                                                       # kalau dimatikan lewat menu: tetap mati

# ---- 7. pastikan jalan ---------------------------------------------------
if systemctl is-enabled --quiet "$SVC" 2>/dev/null; then
  ok=0
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    sleep 1
    if ss -ltn "sport = :$PORT" 2>/dev/null | tail -n +2 | grep -q LISTEN; then ok=1; break; fi
  done
  [ "$ok" = 1 ] || fail "service $SVC belum aktif di port $PORT. Cek: journalctl -u $SVC -n 30 --no-pager"
fi

# ---- 8. validasi dan muat ulang Nginx ------------------------------------
if command -v nginx >/dev/null 2>&1; then
  nginx -t || fail "konfigurasi Nginx tidak valid; periksa file konfigurasi sebelum reload"
  systemctl reload nginx || fail "gagal reload Nginx"
else
  echo "PERINGATAN: Nginx tidak ditemukan; reverse proxy API belum dapat diaktifkan" >&2
fi
exit 0
