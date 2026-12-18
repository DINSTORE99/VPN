#!/bin/bash
REPO="https://raw.githubusercontent.com/DINSTORE99/VPN/main"
ERRF="/tmp/update.err"
ERRF2="/tmp/update-api.err"
rm -f "$ERRF" "$ERRF2"
clear
fun_bar() {
    CMD[0]="$1"
    CMD[1]="$2"
    (
        [[ -e $HOME/fim ]] && rm $HOME/fim
        ${CMD[0]} -y >/dev/null 2>&1
        ${CMD[1]} -y >/dev/null 2>&1
        touch $HOME/fim
    ) >/dev/null 2>&1 &
    tput civis
    echo -ne "  \033[38;5;46mPlease Wait Loading \033[1;37m- \033[38;5;46m["
    while true; do
        for ((i = 0; i < 18; i++)); do
            echo -ne "\033[38;5;118m#"
            sleep 0.1s
        done
        [[ -e $HOME/fim ]] && rm $HOME/fim && break
        echo -e "\033[38;5;46m]"
        sleep 1s
        tput cuu1
        tput dl1
        echo -ne "  \033[38;5;46mPlease Wait Loading \033[1;37m- \033[38;5;46m["
    done
    echo -e "\033[38;5;46m]\033[1;37m -\033[1;32m OK !\033[1;37m"
    tput cnorm
}
res1() {
    local TMP
    command -v 7z >/dev/null 2>&1 || apt-get install -y p7zip-full >/dev/null 2>&1
    command -v 7z >/dev/null 2>&1 || { echo "7z belum terpasang (jalankan: apt install p7zip-full)" > "$ERRF"; return 1; }
    TMP=$(mktemp -d) || { echo "gagal membuat folder sementara" > "$ERRF"; return 1; }
    cd "$TMP" || return 1
    wget -q -O menu.zip "$REPO/Cdy/menu.zip"
    if [ ! -s menu.zip ]; then echo "gagal mengunduh $REPO/Cdy/menu.zip" > "$ERRF"; cd /; rm -rf "$TMP"; return 1; fi
    wget -q -O enc.new "$REPO/Enc/encrypt"
    if [ ! -s enc.new ]; then echo "gagal mengunduh $REPO/Enc/encrypt" > "$ERRF"; cd /; rm -rf "$TMP"; return 1; fi
    cp -f enc.new /usr/bin/enc; chmod +x /usr/bin/enc
    7z x -pas123@Newbie -y menu.zip >/dev/null 2>&1
    if [ ! -d menu ]; then echo "gagal membuka menu.zip (password salah atau file rusak)" > "$ERRF"; cd /; rm -rf "$TMP"; return 1; fi
    chmod +x menu/*
    enc menu/*
    mkdir -p /usr/local/sbin
    cp -f menu/* /usr/local/sbin/
    rm -f /usr/local/sbin/*~ /usr/local/sbin/gz* /usr/local/sbin/*.bak
    wget -q -O m-noobz "$REPO/Cfg/m-noobz"
    [ -s m-noobz ] && cp -f m-noobz /usr/local/sbin/m-noobz
    chmod +x /usr/local/sbin/*
    cd /
    rm -rf "$TMP"
}
res2() {
    local TMP
    TMP=$(mktemp -d) || { echo "gagal membuat folder sementara" > "$ERRF2"; return 1; }
    wget -q -O "$TMP/install.sh" "$REPO/Api/install.sh"
    if [ ! -s "$TMP/install.sh" ]; then echo "gagal mengunduh $REPO/Api/install.sh" > "$ERRF2"; rm -rf "$TMP"; return 1; fi
    REPO="$REPO" bash "$TMP/install.sh" 2> "$ERRF2"
    rm -rf "$TMP"
}
clear
echo -e "\033[38;5;46m╭─────────────────────────────────────────────────╮\033[0m"
echo -e "\033[38;5;46m│\033[0m\033[1;97m                 UPDATE SCRIPT                   \033[0m\033[38;5;46m│\033[0m"
echo -e "\033[38;5;46m╰─────────────────────────────────────────────────╯\033[0m"
echo -e ""
echo -e "  \033[1;93m update script service\033[1;37m"
fun_bar 'res1'
if [ -s "$ERRF" ]; then
    echo -e ""
    echo -e "  \033[91;1mUPDATE GAGAL:\033[0m $(cat "$ERRF")"
    echo -e "  \033[0;33mMenu yang lama tidak diubah.\033[0m"
    exit 1
fi
HAD_API=0
[ -f /etc/systemd/system/kyt-api.service ] && HAD_API=1
echo -e "  \033[1;93m update api service\033[1;37m"
fun_bar 'res2'
if [ -s "$ERRF2" ]; then
    echo -e ""
    echo -e "  \033[91;1mAPI GAGAL DIPASANG:\033[0m $(cat "$ERRF2")"
    echo -e "  \033[0;33mMenu sudah diperbarui, layanan VPN tidak terpengaruh.\033[0m"
elif [ "$HAD_API" = 0 ] && command -v apikey >/dev/null 2>&1; then
    echo -e ""
    apikey
fi
echo -e "\033[38;5;46m───────────────────────────────────────────────────\033[0m"
echo -e ""
read -n 1 -s -r -p "Press [ Enter ] to back on menu"
menu
