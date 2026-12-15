#!/bin/bash

set -euo pipefail

MYIP=$(wget -qO- icanhazip.com)

apt-get update -y
apt-get install -y jq curl

clear

echo -e "\033[96;1m============================\033[0m"
echo -e "\033[95;1m      CLOUDFLARE DNS       \033[0m"
echo -e "\033[96;1m============================\033[0m"
echo ""

read -p "DOMAIN UTAMA       : " DO
read -p "SUBDOMAIN          : " SUB
read -p "IP VPS             : " IP
read -rsp "CLOUDFLARE API TOKEN : " CF_KEY
echo ""
echo ""

if [[ -z "$DO" || -z "$SUB" || -z "$IP" || -z "$CF_KEY" ]]; then
    echo -e "\033[91mSemua input wajib diisi.\033[0m"
    exit 1
fi

SUB_DOMAIN="${SUB}.${DO}"
NS_DOMAIN="*.${SUB_DOMAIN}"

echo "Checking Cloudflare zone..."

ZONE=$(
    curl -fsSL \
    "https://api.cloudflare.com/client/v4/zones?name=${DO}&status=active" \
    -H "Authorization: Bearer ${CF_KEY}" \
    -H "Content-Type: application/json" |
    jq -r '.result[0].id // empty'
)

if [[ -z "$ZONE" ]]; then
    echo -e "\033[91mCloudflare zone tidak ditemukan.\033[0m"
    echo "Pastikan domain ${DO} sudah berada di Cloudflare."
    exit 1
fi

echo "Zone ID : ${ZONE}"
echo "Pointing Domain for ${SUB_DOMAIN}..."

RECORD=$(
    curl -fsSL \
    "https://api.cloudflare.com/client/v4/zones/${ZONE}/dns_records?type=A&name=${SUB_DOMAIN}" \
    -H "Authorization: Bearer ${CF_KEY}" \
    -H "Content-Type: application/json" |
    jq -r '.result[0].id // empty'
)

if [[ -z "$RECORD" ]]; then

    curl -fsSL -X POST \
    "https://api.cloudflare.com/client/v4/zones/${ZONE}/dns_records" \
    -H "Authorization: Bearer ${CF_KEY}" \
    -H "Content-Type: application/json" \
    --data "$(jq -n \
        --arg name "$SUB_DOMAIN" \
        --arg ip "$IP" \
        '{
            type:"A",
            name:$name,
            content:$ip,
            ttl:60,
            proxied:false
        }')" >/dev/null

    echo "A record dibuat."

else

    curl -fsSL -X PUT \
    "https://api.cloudflare.com/client/v4/zones/${ZONE}/dns_records/${RECORD}" \
    -H "Authorization: Bearer ${CF_KEY}" \
    -H "Content-Type: application/json" \
    --data "$(jq -n \
        --arg name "$SUB_DOMAIN" \
        --arg ip "$IP" \
        '{
            type:"A",
            name:$name,
            content:$ip,
            ttl:60,
            proxied:false
        }')" >/dev/null

    echo "A record diperbarui."
fi

echo "$SUB_DOMAIN" > /root/domain
echo "$SUB_DOMAIN" > /root/scdomain
echo "$SUB_DOMAIN" > /etc/xray/domain
echo "$SUB_DOMAIN" > /etc/v2ray/domain
echo "$SUB_DOMAIN" > /etc/xray/scdomain

mkdir -p /var/lib/kyt
echo "IP=$SUB_DOMAIN" > /var/lib/kyt/ipvps.conf

echo ""
echo -e "\033[92;1mDNS CLOUDFLARE BERHASIL.\033[0m"
echo "Domain : $SUB_DOMAIN"
echo "IP     : $IP"
