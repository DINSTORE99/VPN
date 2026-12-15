#!/bin/bash

# =========================================================
# DIN STORE VPN - UPDATE SCRIPT
# Repository: https://github.com/DINSTORE99/VPN
# =========================================================

REPO="https://raw.githubusercontent.com/DINSTORE99/VPN/main"

clear

echo -e "\033[1;36m━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\033[0m"
echo -e " \e[1;97;101m          UPDATE SCRIPT        \e[0m"
echo -e "\033[1;36m━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\033[0m"
echo

# Cek koneksi repository
echo -e "\033[1;33m[•] Mengecek repository...\033[0m"

if ! curl -fsI "$REPO/README.md" >/dev/null 2>&1; then
    echo -e "\033[1;31m[✘] Repository tidak dapat diakses!\033[0m"
    echo
    echo "Repository:"
    echo "$REPO"
    echo
    read -n 1 -s -r -p "Tekan tombol untuk kembali..."
    menu
    exit 1
fi

echo -e "\033[1;32m[✓] Repository OK\033[0m"
echo

# Backup menu lama
BACKUP="/root/vpn-update-backup/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BACKUP"

if [ -d /usr/local/sbin ]; then
    echo -e "\033[1;33m[•] Membuat backup...\033[0m"
    cp -a /usr/local/sbin/. "$BACKUP/" 2>/dev/null
    echo -e "\033[1;32m[✓] Backup: $BACKUP\033[0m"
fi

echo
echo -e "\033[1;33m[•] Mengunduh menu terbaru...\033[0m"

cd /root || exit 1

rm -f menu.zip

if ! wget -q --show-progress "$REPO/Cdy/menu.zip" -O menu.zip; then
    echo -e "\033[1;31m[✘] Gagal mengunduh Cdy/menu.zip\033[0m"
    read -n 1 -s -r -p "Tekan tombol untuk kembali..."
    menu
    exit 1
fi

echo -e "\033[1;32m[✓] menu.zip berhasil diunduh\033[0m"
echo

# Pastikan 7zip tersedia
if ! command -v 7z >/dev/null 2>&1; then
    echo -e "\033[1;33m[•] Menginstall p7zip-full...\033[0m"
    apt-get update -y >/dev/null 2>&1
    apt-get install -y p7zip-full >/dev/null 2>&1
fi

rm -rf /root/menu

echo -e "\033[1;33m[•] Mengekstrak menu...\033[0m"

# Password sesuai sumber asli
7z x -y -p'pas123@Newbie' menu.zip >/dev/null 2>&1

if [ ! -d /root/menu ]; then
    echo -e "\033[1;31m[✘] Gagal mengekstrak menu.zip\033[0m"
    rm -f /root/menu.zip
    read -n 1 -s -r -p "Tekan tombol untuk kembali..."
    menu
    exit 1
fi

chmod +x /root/menu/* 2>/dev/null

# Install encrypt
echo -e "\033[1;33m[•] Mengunduh encrypt...\033[0m"

wget -q "$REPO/Enc/encrypt" -O /usr/bin/enc

if [ -f /usr/bin/enc ]; then
    chmod +x /usr/bin/enc
    echo -e "\033[1;32m[✓] encrypt OK\033[0m"
fi

# Encrypt menu jika tersedia
if [ -x /usr/bin/enc ]; then
    echo -e "\033[1;33m[•] Memproses menu...\033[0m"
    /usr/bin/enc /root/menu/* >/dev/null 2>&1 || true
fi

# Install menu
echo -e "\033[1;33m[•] Memasang menu...\033[0m"

mkdir -p /usr/local/sbin

cp -af /root/menu/* /usr/local/sbin/ 2>/dev/null

# Update m-noobz
echo -e "\033[1;33m[•] Mengupdate m-noobz...\033[0m"

wget -q "$REPO/Cfg/m-noobz" -O /tmp/m-noobz

if [ -s /tmp/m-noobz ]; then
    chmod +x /tmp/m-noobz
    cp -af /tmp/m-noobz /usr/local/sbin/m-noobz
    echo -e "\033[1;32m[✓] m-noobz OK\033[0m"
fi

# Permission
chmod +x /usr/local/sbin/* 2>/dev/null

# Bersihkan file sementara
rm -rf /root/menu
rm -f /root/menu.zip
rm -f /tmp/m-noobz

echo
echo -e "\033[1;36m━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\033[0m"
echo -e "\033[1;32m             UPDATE BERHASIL\033[0m"
echo -e "\033[1;36m━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\033[0m"
echo
echo -e "\033[1;37mRepository :\033[0m DINSTORE99/VPN"
echo -e "\033[1;37mBackup     :\033[0m $BACKUP"
echo

read -n 1 -s -r -p "Tekan tombol untuk kembali ke menu..."
menu
