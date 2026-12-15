#!/bin/bash

Green="\e[92;1m"
RED="\033[1;31m"
YELLOW="\033[33m"
BLUE="\033[36m"
FONT="\033[0m"
NC='\e[0m'

REPOS="https://raw.githubusercontent.com/diah082/newbie/main/"

ns_domain_cloudflare() {
    DOMAIN_PATH=$(cat /etc/xray/domain 2>/dev/null)

    if [ -z "$DOMAIN_PATH" ]; then
        echo -e "${RED}Domain /etc/xray/domain tidak ditemukan.${NC}"
        echo "Buat file tersebut terlebih dahulu."
        exit 1
    fi

    echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo -e "           KONFIGURASI SLOWDNS"
    echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo ""

    read -p "Domain Cloudflare utama : " DOMAIN
    [ -z "$DOMAIN" ] && exit 1

    read -p "Subdomain : " SUB
    [ -z "$SUB" ] && exit 1

    read -p "Cloudflare API Token : " CF_TOKEN
    [ -z "$CF_TOKEN" ] && exit 1

    SUB_DOMAIN="${SUB}.${DOMAIN}"
    NS_DOMAIN="dns.${SUB_DOMAIN}"

    echo ""
    echo "Checking Cloudflare zone..."

    set -euo pipefail

    IP=$(wget -qO- https://ipinfo.io/ip)

    ZONE=$(
        curl -fsSL \
        "https://api.cloudflare.com/client/v4/zones?name=${DOMAIN}&status=active" \
        -H "Authorization: Bearer ${CF_TOKEN}" \
        -H "Content-Type: application/json" |
        jq -r '.result[0].id // empty'
    )

    if [ -z "$ZONE" ]; then
        echo -e "${RED}Cloudflare zone tidak ditemukan.${NC}"
        echo "Pastikan:"
        echo "1. Domain sudah ada di Cloudflare"
        echo "2. API Token mempunyai Zone Read + DNS Edit"
        echo "3. Domain yang dimasukkan adalah zone utama"
        exit 1
    fi

    echo "Cloudflare Zone : $ZONE"
    echo "DNS Server      : $NS_DOMAIN"
    echo "Target          : $DOMAIN_PATH"
    echo ""

    echo "Updating DNS NS for ${NS_DOMAIN}..."

    RECORD=$(
        curl -fsSL \
        "https://api.cloudflare.com/client/v4/zones/${ZONE}/dns_records?name=${NS_DOMAIN}&type=NS" \
        -H "Authorization: Bearer ${CF_TOKEN}" \
        -H "Content-Type: application/json" |
        jq -r '.result[0].id // empty'
    )

    DATA=$(jq -n \
        --arg name "$NS_DOMAIN" \
        --arg content "$DOMAIN_PATH" \
        '{
            type: "NS",
            name: $name,
            content: $content,
            ttl: 60
        }'
    )

    if [ -z "$RECORD" ]; then

        curl -fsSL \
        -X POST \
        "https://api.cloudflare.com/client/v4/zones/${ZONE}/dns_records" \
        -H "Authorization: Bearer ${CF_TOKEN}" \
        -H "Content-Type: application/json" \
        --data "$DATA" >/dev/null

    else

        curl -fsSL \
        -X PUT \
        "https://api.cloudflare.com/client/v4/zones/${ZONE}/dns_records/${RECORD}" \
        -H "Authorization: Bearer ${CF_TOKEN}" \
        -H "Content-Type: application/json" \
        --data "$DATA" >/dev/null

    fi

    echo "$NS_DOMAIN" > /etc/xray/dns

    echo -e "${Green}DNS NS berhasil diperbarui.${NC}"
}

setup_dnstt() {

    mkdir -p /etc/slowdns
    cd /etc/slowdns

    echo "Downloading dnstt-server..."

    wget -q -O dnstt-server "${REPOS}slowdns/dnstt-server"

    if [ ! -s dnstt-server ]; then
        echo -e "${RED}Gagal download dnstt-server.${NC}"
        exit 1
    fi

    chmod +x dnstt-server

    echo "Downloading dnstt-client..."

    wget -q -O dnstt-client "${REPOS}slowdns/dnstt-client"

    if [ ! -s dnstt-client ]; then
        echo -e "${RED}Gagal download dnstt-client.${NC}"
        exit 1
    fi

    chmod +x dnstt-client

    echo "Generating keys..."

    ./dnstt-server \
        -gen-key \
        -privkey-file server.key \
        -pubkey-file server.pub

    if [ ! -s server.key ] || [ ! -s server.pub ]; then
        echo -e "${RED}Gagal membuat key SlowDNS.${NC}"
        exit 1
    fi

    chmod 600 server.key
    chmod 644 server.pub

    echo "Downloading systemd services..."

    wget -q -O /etc/systemd/system/client.service \
        "${REPOS}slowdns/client"

    wget -q -O /etc/systemd/system/server.service \
        "${REPOS}slowdns/server"

    if [ ! -s /etc/systemd/system/client.service ]; then
        echo -e "${RED}client.service gagal didownload.${NC}"
        exit 1
    fi

    if [ ! -s /etc/systemd/system/server.service ]; then
        echo -e "${RED}server.service gagal didownload.${NC}"
        exit 1
    fi

    sed -i "s|xxxx|${NS_DOMAIN}|g" \
        /etc/systemd/system/client.service

    sed -i "s|xxxx|${NS_DOMAIN}|g" \
        /etc/systemd/system/server.service

    systemctl daemon-reload

    systemctl enable server
    systemctl enable client

    systemctl restart server
    systemctl restart client

    echo ""
    systemctl --no-pager --full status server || true
    systemctl --no-pager --full status client || true
}

setup() {

    clear

    echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo -e "          WELCOME TO SLOWDNS SETUP"
    echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo ""

    ns_domain_cloudflare
    setup_dnstt

    echo ""
    echo -e "${Green}SLOWDNS BERHASIL DIPASANG.${NC}"
}

setup
